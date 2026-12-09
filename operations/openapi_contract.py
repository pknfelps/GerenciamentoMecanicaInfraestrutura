"""Validate the public route map and the revision of an OpenAPI contract."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory


MAP_FILE = Path(__file__).resolve().parents[1] / "config" / "public-routes.json"
DOCUMENT = "openapi.json"
CHECKSUM = "openapi.json.sha256"
METHODS = {"get", "put", "post", "delete", "options", "head", "patch", "trace"}


def read_json(path):
    def unique_object(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"Duplicate JSON key {key} in {path}.")
            result[key] = value
        return result

    return json.loads(path.read_bytes(), object_pairs_hook=unique_object)


def validate_sha(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{40}", value):
        raise ValueError(f"Expected a full git SHA, got {value!r}.")


def ensure_public_path(path):
    root = path.casefold().split("/")[1:2]
    if not path.startswith("/") or "?" in path or root in (["internal"], ["health"], ["openapi"]):
        raise ValueError(f"Invalid public route {path}.")


def validate_route_map(route_map):
    owned = {}
    for component, entry in route_map.items():
        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", component) or not entry["routes"]:
            raise ValueError(f"Invalid route map component {component}.")
        for operation, roles in entry["routes"].items():
            method, path = operation.split(" ", 1)
            ensure_public_path(path)
            if method != method.upper() or method.lower() not in METHODS:
                raise ValueError(f"Invalid HTTP method in {operation}.")
            if not isinstance(roles, list) or any(role not in ("Admin", "Mechanic", "Customer") for role in roles):
                raise ValueError(f"Invalid profiles for {operation}.")
            shape = (method, re.sub(r"\{[^{}]+\}", "{}", path))
            if shape in owned:
                raise ValueError(f"Route collision between {owned[shape]} and {component}: {operation}.")
            owned[shape] = component


def validate_routes(document, routes):
    if not re.fullmatch(r"3\.0\.\d+", document["openapi"]):
        raise ValueError("The contract must be OpenAPI 3.0.")
    actual = {}
    for path, item in document["paths"].items():
        ensure_public_path(path)
        for method, operation in item.items():
            if method in METHODS:
                actual[f"{method.upper()} {path}"] = operation.get("security", document.get("security", []))

    missing = sorted(routes.keys() - actual.keys())
    extra = sorted(actual.keys() - routes.keys())
    if missing or extra:
        raise ValueError(f"Public route mismatch. Missing: {missing}. Unexpected: {extra}.")

    bearer = document.get("components", {}).get("securitySchemes", {}).get("Bearer", {})
    for operation, roles in routes.items():
        if roles:
            if actual[operation] != [{"Bearer": []}] or (bearer.get("type"), bearer.get("scheme")) != ("http", "bearer"):
                raise ValueError(f"{operation} must require Bearer.")
        elif actual[operation] not in ([], [{}]):
            raise ValueError(f"{operation} must accept requests without a JWT.")


def verify_local(directory, route_entry, commit, map_revision):
    document = directory / DOCUMENT
    digest = hashlib.sha256(document.read_bytes()).hexdigest()
    # The existing Auth publisher stores the raw checksum. The .NET services use sha256sum format.
    checksum = (directory / CHECKSUM).read_text(encoding="ascii").split()
    if checksum not in ([digest], [digest, DOCUMENT]):
        raise ValueError(f"SHA-256 mismatch for {document}.")
    validate_routes(read_json(document), route_entry["routes"])
    return {"commit": commit, "mapCommit": map_revision, "sha256": digest, "routes": len(route_entry["routes"])}


class ContractBucket:
    def __init__(self, bucket, owner, component, repository, revision):
        self.command = ["aws", "s3api"]
        self.parameters = ["--bucket", bucket, "--expected-bucket-owner", owner, "--output", "json"]
        self.prefix = f"contracts/{component}/{revision}"
        self.metadata = {"commit": revision, "repository": repository}

    def run(self, operation, path, *args):
        return subprocess.run(
            [*self.command, operation, *self.parameters, "--key", f"{self.prefix}/{path.name}", *args],
            text=True, capture_output=True, check=False,
        )

    def download(self, path):
        response = self.run("get-object", path, "--checksum-mode", "ENABLED", str(path))
        if response.returncode:
            raise ValueError(response.stderr.strip())
        if json.loads(response.stdout).get("Metadata") != self.metadata:
            raise ValueError(f"Unexpected source metadata for {self.prefix}/{path.name}.")

    def publish(self, path, content_type):
        response = self.run(
            "put-object", path, "--body", str(path), "--content-type", content_type,
            "--if-none-match", "*", "--checksum-algorithm", "SHA256", "--metadata", json.dumps(self.metadata),
        )
        if not response.returncode:
            return
        if "(PreconditionFailed)" not in response.stderr:
            raise ValueError(response.stderr.strip())
        with TemporaryDirectory() as directory:
            existing = Path(directory) / path.name
            self.download(existing)
            if existing.read_bytes() != path.read_bytes():
                raise ValueError(f"Existing immutable artifact differs: {self.prefix}/{path.name}.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("package", "publish", "download", "download-release"))
    parser.add_argument("--component")
    parser.add_argument("--revision")
    parser.add_argument("--repository", help="Expected caller repository when running service CI or deploy")
    parser.add_argument("--revisions", type=Path, help="JSON object with the deployed SHAs for the full release or Hom pilot")
    parser.add_argument("--environment", choices=("hom", "prd"), help="Deployment environment when selecting the pilot")
    parser.add_argument("--directory", required=True, type=Path)
    parser.add_argument("--map-revision", required=True)
    parser.add_argument("--bucket", default="mecanica-artifacts-121754142617-us-east-1")
    parser.add_argument("--owner", default="121754142617")
    args = parser.parse_args()

    validate_sha(args.map_revision)
    route_map = read_json(MAP_FILE)
    validate_route_map(route_map)
    if args.command == "download-release":
        targets = read_json(args.revisions)
        pilot = {component for component, entry in route_map.items() if entry.get("homPilot")}
        if not isinstance(targets, dict) or (
            targets.keys() != route_map.keys() and not (args.environment == "hom" and targets.keys() == pilot)
        ):
            raise ValueError("The release must contain the full route map or its Hom pilot.")
    else:
        targets = {args.component: args.revision}

    for component, revision in targets.items():
        validate_sha(revision)
        route_entry = route_map[component]
        repository = route_entry["repository"]
        if args.repository is not None and args.repository != repository:
            raise ValueError(f"{args.repository} does not own the contract for {component}.")
        directory = args.directory / component if args.command == "download-release" else args.directory
        directory.mkdir(parents=True, exist_ok=True)
        bucket = ContractBucket(args.bucket, args.owner, component, repository, revision)

        if args.command == "package":
            digest = hashlib.sha256((directory / DOCUMENT).read_bytes()).hexdigest()
            (directory / CHECKSUM).write_bytes(f"{digest}  {DOCUMENT}\n".encode("ascii"))
        elif args.command in ("download", "download-release"):
            bucket.download(directory / DOCUMENT)
            bucket.download(directory / CHECKSUM)
        evidence = verify_local(directory, route_entry, revision, args.map_revision)
        if args.command == "publish":
            bucket.publish(directory / DOCUMENT, "application/json")
            bucket.publish(directory / CHECKSUM, "text/plain")
        evidence.update(component=component, repository=repository, key=f"{bucket.prefix}/{DOCUMENT}")
        print(json.dumps(evidence))


if __name__ == "__main__":
    try:
        main()
    except (KeyError, TypeError, ValueError, OSError) as error:
        raise SystemExit(str(error))
