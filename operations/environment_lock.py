"""Serialize deployment operations with an S3 conditional lock per environment."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from uuid import UUID, uuid4


OPERATIONS = ("provision", "deploy", "destroy")
RUN_URL = re.compile(r"https://github\.com/[\w.-]+/[\w.-]+/actions/runs/[1-9]\d*(?:/attempts/[1-9]\d*)?")
ETAG = re.compile(r'"[^"*,\\\s]{1,128}"')


class S3Error(ValueError):
    def __init__(self, operation, stderr):
        found = re.search(r"An error occurred \(([^)]+)\)", stderr)
        self.code = found[1] if found else None
        super().__init__(f"{operation} falhou no S3 ({self.code or 'erro da AWS CLI'}).")


def validate_revisions(revisions):
    if not isinstance(revisions, dict) or not revisions or any(
        not isinstance(component, str) or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", component)
        or not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{40}", sha)
        for component, sha in revisions.items()
    ):
        raise ValueError("Informe um objeto com os componentes e seus SHAs completos.")


def validate_receipt(receipt):
    try:
        operation_id, etag = receipt["operation_id"], receipt["etag"]
        if str(UUID(operation_id)) == operation_id and ETAG.fullmatch(etag):
            return
    except (KeyError, TypeError, ValueError, AttributeError):
        pass
    raise ValueError("Informe o identificador da operação e seu ETag exato retornado pelo S3.")


class EnvironmentLock:
    def __init__(self, environment, bucket, owner, run=subprocess.run):
        if environment not in ("hom", "prd"):
            raise ValueError("Use hom ou prd para selecionar a trava.")
        if not re.fullmatch(r"[0-9]{12}", owner) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,61}[a-z0-9]", bucket):
            raise ValueError("Informe o nome do bucket e o ID da conta proprietária.")
        self.environment = environment
        self.s3_object = [
            "--bucket", bucket, "--key", f"locks/{environment}.json", "--expected-bucket-owner", owner,
            "--output", "json", "--no-cli-pager",
        ]
        self.run = run

    def request(self, operation, *options):
        response = self.run(
            ["aws", "s3api", operation, *self.s3_object, *options],
            check=False, capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        if response.returncode:
            raise S3Error(operation, response.stderr)
        return json.loads(response.stdout) if response.stdout.strip() else {}

    def inspect(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "lock.json"
            reply = self.request("get-object", str(path))
            record = json.loads(path.read_bytes())

        if not isinstance(record, dict) or record.get("environment") != self.environment:
            raise ValueError("O objeto de trava está inválido para este ambiente.")
        record["etag"] = reply.get("ETag")
        validate_receipt(record)
        run_url = record.get("run_url")
        if record.get("operation") not in OPERATIONS or not isinstance(run_url, str) or not RUN_URL.fullmatch(run_url):
            raise ValueError("O objeto de trava não identifica uma execução válida.")
        validate_revisions(record.get("revisions"))
        return record

    def acquire(self, operation, run_url, revisions):
        if operation not in OPERATIONS or not RUN_URL.fullmatch(run_url):
            raise ValueError("Informe uma operação válida e o link da execução no GitHub Actions.")
        validate_revisions(revisions)
        record = {
            "environment": self.environment,
            "operation_id": str(uuid4()),
            "operation": operation,
            "run_url": run_url,
            "revisions": revisions,
            "acquired_at": datetime.now(timezone.utc).isoformat(),
        }
        with TemporaryDirectory() as directory:
            path = Path(directory) / "lock.json"
            path.write_bytes(json.dumps(record, sort_keys=True).encode("utf-8"))
            try:
                response = self.request("put-object", "--body", str(path), "--content-type", "application/json",
                                        "--if-none-match", "*")
            except S3Error as error:
                if error.code not in ("PreconditionFailed", "ConditionalRequestConflict"):
                    raise
                try:
                    holder = self.inspect()
                except S3Error as read_error:
                    if read_error.code in ("NoSuchKey", "NotFound", "AccessDenied"):
                        raise ValueError(
                            "A aquisição encontrou um conflito e a trava atual não pôde ser lida. "
                            "Confira o ambiente antes de repetir a operação."
                        ) from read_error
                    raise
                if holder["operation_id"] == record["operation_id"]:
                    return holder  # The upload can succeed before a CLI retry receives a 412.
                raise ValueError(
                    f"{self.environment} ocupado pela operação {holder['operation']} {holder['operation_id']}. "
                    f"Execução detentora: {holder['run_url']}"
                ) from error

        record["etag"] = response.get("ETag")
        validate_receipt(record)
        return record

    def verify(self, receipt, required_revision=None):
        validate_receipt(receipt)
        current = self.inspect()
        if current["operation_id"] != receipt["operation_id"] or current["etag"] != receipt["etag"]:
            raise ValueError(f"A trava de {self.environment} pertence a outra operação.")
        if required_revision is not None:
            component, sha = required_revision
            if current["revisions"].get(component) != sha:
                raise ValueError(f"A revisão de {component} diverge da revisão fixada na trava.")
        return current

    def release(self, receipt):
        self.verify(receipt)
        try:
            self.request("delete-object", "--if-match", receipt["etag"])
        except S3Error as error:
            if error.code not in ("PreconditionFailed", "ConditionalRequestConflict", "NoSuchKey", "NotFound"):
                raise
            raise ValueError(f"A trava de {self.environment} mudou durante a liberação.") from error


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--environment", choices=("hom", "prd"), required=True)
    parser.add_argument("--bucket", default="mecanica-artifacts-121754142617-us-east-1")
    parser.add_argument("--owner", default="121754142617")
    commands = parser.add_subparsers(dest="command", required=True)
    acquire = commands.add_parser("acquire")
    acquire.add_argument("--operation", choices=OPERATIONS, required=True)
    acquire.add_argument("--run-url", required=True)
    acquire.add_argument("--revisions", type=json.loads, required=True)
    commands.add_parser("inspect")
    verify = commands.add_parser("verify")
    verify.add_argument("--receipt", type=json.loads, required=True)
    verify.add_argument("--require-revision", nargs=2, metavar=("COMPONENT", "SHA"))
    release = commands.add_parser("release")
    release.add_argument("--receipt", type=json.loads, required=True)
    args = parser.parse_args()

    try:
        lock = EnvironmentLock(args.environment, args.bucket, args.owner)
        if args.command == "acquire":
            result = lock.acquire(args.operation, args.run_url, args.revisions)
        elif args.command == "inspect":
            result = lock.inspect()
        elif args.command == "verify":
            result = lock.verify(args.receipt, args.require_revision)
        else:
            lock.release(args.receipt)
            result = {"environment": args.environment, "released": True}
        print(json.dumps(result, separators=(",", ":")))
    except (OSError, ValueError) as error:
        print(f"Trava de {args.environment}: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
