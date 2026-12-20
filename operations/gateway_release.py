"""Resolve the selected Gateway release and freeze both live alias versions."""

import json
import os
from pathlib import Path
import re
import subprocess
import sys


ROUTE_MAP = Path(__file__).resolve().parents[1] / "config/public-routes.json"
SHA = re.compile(r"[0-9a-f]{40}")
VERSION = re.compile(r"[1-9][0-9]*")


def aws_json(*arguments):
    result = subprocess.run(
        ["aws", *arguments, "--region", "us-east-1", "--output", "json", "--no-cli-pager"],
        capture_output=True, text=True, timeout=60,
    )
    if result.returncode:
        raise ValueError("Nao foi possivel consultar os metadados ou aliases do Gateway.")
    return json.loads(result.stdout)


def selected_revisions(raw, environment):
    if not raw:
        return None
    revisions = json.loads(raw)
    route_map = json.loads(ROUTE_MAP.read_text(encoding="utf-8"))
    pilot = {key for key, value in route_map.items() if value.get("homPilot") is True}
    if not isinstance(revisions, dict) or not (
        set(revisions) == set(route_map) or environment == "hom" and set(revisions) == pilot
    ) or not all(isinstance(value, str) and SHA.fullmatch(value) for value in revisions.values()):
        raise ValueError("Informe os SHAs completos do mapa ou, somente em Hom, do piloto.")
    return revisions


def resolve(environment, raw_revisions="", event="", aws=aws_json):
    if environment not in ("hom", "prd"):
        raise ValueError("Use hom ou prd para resolver o Gateway.")
    revisions = selected_revisions(raw_revisions, environment)
    if event == "push" and revisions is None:
        raise ValueError("Configure GATEWAY_COMPONENT_REVISIONS_HOM/PRD antes do deploy automatico do Gateway.")
    prefix = f"/mecanica/{environment}"
    fields = ["openapi-key", "function-version", "invocation-arn", "api-sync-version", "authorizer-arn"]
    names = [f"{prefix}/base/v2/vpc-id", *[f"{prefix}/auth/v2/{field}" for field in fields]]
    if revisions is None:
        names.append(f"{prefix}/api/v2/deployment")
    response = aws("ssm", "get-parameters", "--no-with-decryption", "--names", *names)
    rows = response.get("Parameters", [])
    if response.get("InvalidParameters") != [] or len(rows) != len(names) or {
        row.get("Name") for row in rows
    } != set(names) or any(row.get("Type") != "String" or not isinstance(row.get("Value"), str) for row in rows):
        raise ValueError("Catalogo incompleto ou incompativel com o ambiente selecionado.")
    metadata = {row["Name"].rsplit("/", 1)[1]: row["Value"] for row in rows}
    contract = re.fullmatch(r"contracts/auth/([0-9a-f]{40})/openapi\.json", metadata["openapi-key"])
    auth_name = f"mecanica-{environment}-auth"
    auth_arn = f"arn:aws:lambda:us-east-1:121754142617:function:{auth_name}:live"
    authorizer_name = f"mecanica-{environment}-jwt-authorizer"
    authorizer_arn = f"arn:aws:lambda:us-east-1:121754142617:function:{authorizer_name}:live"
    if not contract or not re.fullmatch(r"vpc-[0-9a-f]+", metadata["vpc-id"]) or not (
        VERSION.fullmatch(metadata["function-version"])
        and metadata["api-sync-version"] == f"1:{metadata['function-version']}"
        and metadata["invocation-arn"] == auth_arn and metadata["authorizer-arn"] == authorizer_arn
    ):
        raise ValueError("Confirme o contrato e os aliases live publicados para o ambiente.")

    def alias_version(name, arn):
        alias = aws("lambda", "get-alias", "--function-name", name, "--name", "live")
        version = alias.get("FunctionVersion", "")
        if alias.get("AliasArn") != arn or not isinstance(version, str) or not VERSION.fullmatch(version) or (
            alias.get("RoutingConfig", {}).get("AdditionalVersionWeights")
        ):
            raise ValueError("O alias live deve apontar somente para uma versao numerica do ambiente.")
        return version

    auth_version = alias_version(auth_name, auth_arn)
    authorizer_version = alias_version(authorizer_name, authorizer_arn)
    if auth_version != metadata["function-version"]:
        raise ValueError("O alias Auth e o catalogo de sincronizacao divergiram; aguarde o deploy e gere novo plano.")
    release = {
        "vpc": metadata["vpc-id"], "authCommit": contract[1], "authInvocationArn": auth_arn,
        "authVersion": auth_version, "authorizerArn": authorizer_arn, "authorizerVersion": authorizer_version,
    }
    if revisions is not None:
        if revisions["auth"] != contract[1]:
            raise ValueError("O SHA de auth selecionado deve corresponder ao contrato implantado.")
        release["serviceRevisions"] = revisions
    else:
        api = json.loads(metadata["deployment"])
        if api.get("environment") != environment or api.get("vpc") != release["vpc"] or not (
            isinstance(api.get("commit"), str) and SHA.fullmatch(api["commit"])
            and isinstance(api.get("imageDigest"), str) and re.fullmatch(r"sha256:[0-9a-f]{64}", api["imageDigest"])
        ):
            raise ValueError("O registro da API deve corresponder ao ambiente, VPC, commit e digest implantados.")
        release.update(apiCommit=api["commit"], apiDigest=api["imageDigest"])
    return release


def main():
    try:
        release = resolve(os.environ.get("TARGET_ENVIRONMENT", ""),
                          os.environ.get("GATEWAY_COMPONENT_REVISIONS", ""), os.environ.get("GITHUB_EVENT_NAME", ""))
        print(json.dumps(release, sort_keys=True, separators=(",", ":")))
    except (ValueError, KeyError, TypeError, AttributeError, OSError, subprocess.SubprocessError) as error:
        message = str(error) if isinstance(error, ValueError) and not isinstance(error, json.JSONDecodeError) else "Resposta invalida ao resolver a release do Gateway."
        print(f"::error::{message}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
