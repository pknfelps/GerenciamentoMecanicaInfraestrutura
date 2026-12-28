"""Prove namespace authorization with the deploy identity, using server dry-run only."""

import argparse
import base64
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import ssl
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, HTTPSHandler, ProxyHandler, Request, build_opener


ACCOUNT = "121754142617"
REGION = "us-east-1"
REPOSITORIES = {"atendimento": "GerenciamentoMecanicaAtendimento", "os": "GerenciamentoMecanicaOS",
                "catalogo-estoque": "GerenciamentoMecanicaCatalogoEstoque", "pagamento": "GerenciamentoMecanicaPagamento",
                "compositor": "GerenciamentoMecanicaOS"}


def selection(context):
    component = context["OPENAPI_COMPONENT"]
    if (component not in REPOSITORIES or context["DEPLOY_ENVIRONMENT"] != "hom"
            or context["GITHUB_REF"] != "refs/heads/develop"
            or context["GITHUB_EVENT_NAME"] != "workflow_dispatch"
            or context["GITHUB_REPOSITORY"] != f"pknfelps/{REPOSITORIES[component]}"
            or context["NAMESPACE"] != component or context["ECR_REPOSITORY"] != f"mecanica/{component}"
            or context["AWS_ROLE_VARIABLE"] != ("COMPOSITOR_AWS_ROLE_ARN" if component == "compositor" else "AWS_ROLE_ARN")):
        raise ValueError("Validacao exige Hom/develop manual e o repositorio, namespace e role do proprietario.")
    for name in ("GITHUB_SHA", "INFRASTRUCTURE_REVISION"):
        if not re.fullmatch(r"[a-f0-9]{40}", context[name]):
            raise ValueError("Revisao de origem invalida.")
    for name in ("GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT"):
        if not re.fullmatch(r"[1-9][0-9]{0,19}", context[name]):
            raise ValueError("Identificacao da execucao invalida.")
    return component


def aws_json(*args):
    result = subprocess.run(["aws", *args, "--region", REGION, "--output", "json", "--no-cli-pager"],
                            capture_output=True, text=True, encoding="utf-8", timeout=60)
    if result.returncode:
        # Never propagate CLI stderr, credential/plugin output or token material to evidence.
        raise ValueError(f"Falha na consulta AWS {args[0]} {args[1]}.")
    return json.loads(result.stdout)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *_args, **_kwargs):
        return None


class Kubernetes:
    def __init__(self, endpoint, certificate, token):
        parsed = urlsplit(endpoint)
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
                or parsed.port not in (None, 443) or parsed.path not in ("", "/") or parsed.query or parsed.fragment):
            raise ValueError("Endpoint EKS invalido.")
        self.endpoint = endpoint.rstrip("/")
        self.token = token
        self.opener = build_opener(ProxyHandler({}), NoRedirect(),
                                  HTTPSHandler(context=ssl.create_default_context(cafile=str(certificate))))

    def request(self, method, namespace, name, payload=None):
        # No caller-supplied URL, method or query string can enable persistence.
        if namespace not in REPOSITORIES or not re.fullmatch(r"req-09-02-access-[0-9]+-[0-9]+", name):
            raise ValueError("Alvo da prova invalido.")
        path = f"/api/v1/namespaces/{namespace}/configmaps"
        if method == "POST":
            path += "?dryRun=All&fieldValidation=Strict"
            if payload != configmap(namespace, name):
                raise ValueError("Payload da prova invalido.")
        elif method == "GET" and payload is None:
            path += f"/{name}"
        else:
            raise ValueError("A prova permite apenas GET e POST com dryRun=All.")
        request = Request(self.endpoint + path, method=method,
                          data=json.dumps(payload).encode() if payload is not None else None,
                          headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"})
        try:
            response = self.opener.open(request, timeout=20)
        except HTTPError as error:
            response = error
        with response:
            raw = response.read(1024 * 1024 + 1)
            if len(raw) > 1024 * 1024:
                raise ValueError("Resposta Kubernetes excede o limite da prova.")
            return response.code, json.loads(raw)


def configmap(namespace, name):
    return {"apiVersion": "v1", "kind": "ConfigMap", "metadata": {"name": name, "namespace": namespace},
            "data": {"purpose": "REQ-09-02 authorization server dry-run"}}


def status_is(body, code, reason, name, *, allow_missing_name=False):
    if not isinstance(body, dict) or not isinstance(body.get("details"), dict):
        return False
    details = body["details"]
    # A collection POST can be forbidden before the server resolves the object name.
    unnamed_forbidden = allow_missing_name and code == 403 and reason == "Forbidden" and "name" not in details
    return (body.get("apiVersion") == "v1" and body.get("kind") == "Status"
            and body.get("status") == "Failure" and body.get("code") == code and body.get("reason") == reason
            and details.get("kind") == "configmaps" and (details.get("name") == name or unnamed_forbidden))


def prove(api, component, name, caller, report):
    def absent():
        code, body = api.request("GET", component, name)
        if code != 404 or not status_is(body, 404, "NotFound", name):
            raise ValueError("Nao foi comprovada a ausencia do ConfigMap de prova no namespace proprio.")

    absent()
    # The successful own-namespace request also proves authentication before testing denials.
    payload = configmap(component, name)
    code, body = api.request("POST", component, name, payload)
    if (code != 201 or not isinstance(body, dict) or body.get("apiVersion") != "v1"
            or body.get("kind") != "ConfigMap" or body.get("metadata", {}).get("namespace") != component
            or body["metadata"].get("name") != name or body.get("data") != payload["data"]):
        raise ValueError("Criacao dry-run nao foi aceita no namespace proprio.")
    absent()
    report["checks"].append({"namespace": component, "expected": "allowed", "httpStatus": 201,
                             "result": "passed", "absenceBeforeAndAfter": True})
    for namespace in REPOSITORIES:
        if namespace == component:
            continue
        code, body = api.request("POST", namespace, name, configmap(namespace, name))
        message = body.get("message") if isinstance(body, dict) else None
        authorization = f'User "{caller}" cannot create resource "configmaps" in API group "" in the namespace "{namespace}"'
        denied = (code == 403 and status_is(body, 403, "Forbidden", name, allow_missing_name=True)
                  and isinstance(message, str) and authorization in message)
        report["checks"].append({"namespace": namespace, "expected": "forbidden", "httpStatus": code,
                                 "reason": "Forbidden" if denied else "UnexpectedResponse",
                                 "result": "passed" if denied else "blocked"})
        if not denied:
            raise ValueError(f"Acesso negado por autorizacao nao comprovado no namespace {namespace}.")


def validate(context, report, aws=aws_json, client=Kubernetes):
    component = selection(context)
    role_name = f"mecanica-hom-{component}-github"
    role = f"arn:aws:iam::{ACCOUNT}:role/mecanica/pipelines/{role_name}"
    if context["ROLE_ARN"] != role:
        raise ValueError("A variavel do Environment nao aponta para a role proprietaria de Hom.")
    identity = aws("sts", "get-caller-identity")
    caller = identity.get("Arn", "")
    if (identity.get("Account") != ACCOUNT
            or not re.fullmatch(rf"arn:aws:sts::{ACCOUNT}:assumed-role/{role_name}/[A-Za-z0-9_+=,.@-]+", caller)):
        raise ValueError("Identidade AWS nao corresponde a role real do componente.")
    report.update({"component": component, "roleArn": role, "callerArn": caller})
    cluster_name = "mecanica-hom-eks"
    cluster = aws("eks", "describe-cluster", "--name", cluster_name)["cluster"]
    if cluster.get("arn") != f"arn:aws:eks:{REGION}:{ACCOUNT}:cluster/{cluster_name}" or cluster.get("status") != "ACTIVE":
        raise ValueError("Cluster Hom ausente, inativo ou fora da fronteira esperada.")
    report["clusterArn"] = cluster["arn"]
    token = aws("eks", "get-token", "--cluster-name", cluster_name)["status"]["token"]
    if not isinstance(token, str) or not token.startswith("k8s-aws-v1."):
        raise ValueError("Token EKS invalido.")
    with TemporaryDirectory(prefix="req-09-02-") as directory:
        certificate = Path(directory) / "cluster-ca.crt"
        certificate.write_bytes(base64.b64decode(cluster["certificateAuthority"]["data"], validate=True))
        api = client(cluster["endpoint"], certificate, token)
        name = f"req-09-02-access-{context['GITHUB_RUN_ID']}-{context['GITHUB_RUN_ATTEMPT']}"
        prove(api, component, name, caller, report)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["select", "run"])
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    if args.command == "run" and args.report is None:
        parser.error("run requires --report")
    report = {"schemaVersion": 1, "requirement": "REQ-09-02", "operation": "validate-access",
              "environment": "hom", "result": "blocked", "serverDryRun": True, "checks": [],
              "startedAt": datetime.now(timezone.utc).isoformat()}
    try:
        component = selection(os.environ)
        report.update({"component": component, "repository": os.environ["GITHUB_REPOSITORY"],
                       "serviceRevision": os.environ["GITHUB_SHA"],
                       "infrastructureRevision": os.environ["INFRASTRUCTURE_REVISION"],
                       "workflowRun": f"https://github.com/{os.environ['GITHUB_REPOSITORY']}/actions/runs/{os.environ['GITHUB_RUN_ID']}/attempts/{os.environ['GITHUB_RUN_ATTEMPT']}"})
        if args.command == "run":
            validate(os.environ, report)
        report["result"] = "passed"
    except Exception as error:
        # Evidence contains only known validation messages; never tokens, CLI output, API bodies or headers.
        report["reason"] = str(error) if type(error) is ValueError else "Consulta inconclusiva; verificar configuracao, conectividade e autenticacao."
        # JSONDecodeError and third-party exceptions may contain input. Do not expose them.
    report["finishedAt"] = datetime.now(timezone.utc).isoformat()
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a", encoding="utf-8") as summary:
            summary.write(f"### REQ-09-02 — {args.command}: {report['result']}\n\n")
            for check in report["checks"]:
                summary.write(f"- `{check['namespace']}`: {check['expected']}, HTTP {check['httpStatus']}, {check['result']}\n")
    print(json.dumps(report))
    return 0 if report["result"] == "passed" else 1


if __name__ == "__main__":
    sys.exit(main())
