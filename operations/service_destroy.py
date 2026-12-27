"""Remove only the selected owner's Kubernetes workload; data has a separate phase."""

import argparse
import json
import os
from pathlib import Path
import sys

from environment_removal import Commands, COMPONENTS, QueryError, rows


REPOSITORIES = {"atendimento": "GerenciamentoMecanicaAtendimento", "os": "GerenciamentoMecanicaOS",
                "catalogo-estoque": "GerenciamentoMecanicaCatalogoEstoque", "pagamento": "GerenciamentoMecanicaPagamento",
                "compositor": "GerenciamentoMecanicaOS"}
KINDS = {"Deployment", "Service", "ServiceAccount", "ConfigMap", "Secret", "HorizontalPodAutoscaler", "NetworkPolicy", "PodDisruptionBudget"}


def selection(component, phase, environment, repository, ref):
    if component not in COMPONENTS or phase not in ("workload", "resources") or environment not in ("hom", "prd"):
        raise ValueError("Componente, fase ou ambiente invalido.")
    if repository != f"pknfelps/{REPOSITORIES[component]}" or ref != f"refs/heads/{'develop' if environment == 'hom' else 'main'}":
        raise ValueError("O descarte exige o repositorio proprietario e a branch do ambiente.")
    if phase == "resources" and component not in ("os", "catalogo-estoque", "pagamento"):
        raise ValueError("Este workload nao possui unidade Terraform de dados.")
    overlay = ("deploy/kubernetes/compositor" if component == "compositor" else "deploy/kubernetes") + f"/overlays/{environment}"
    return {"component": component, "phase": phase, "overlay": overlay}


def remove_workload(component, root, commands):
    overlay = root / os.environ["REMOVAL_OVERLAY"]
    if not overlay.resolve().is_relative_to(root.resolve()):
        raise ValueError("Overlay fora do checkout proprietario.")
    rendered = commands.text(["kubectl", "create", "--dry-run=client", "--validate=false", "-k", str(overlay), "-o", "json"])
    objects, decoder, offset = [], json.JSONDecoder(), 0
    while rendered[offset:].strip():
        offset += len(rendered[offset:]) - len(rendered[offset:].lstrip())
        obj, offset = decoder.raw_decode(rendered, offset)
        objects.extend(rows(obj, "items") if obj.get("kind") == "List" else [obj])
    if not objects or any(obj.get("kind") not in KINDS or obj.get("metadata", {}).get("namespace") != component for obj in objects):
        raise ValueError("O overlay pode remover somente recursos da aplicacao no proprio namespace.")
    # The dry-run and actual delete consume the same immutable checked-out overlay.
    commands.text(["kubectl", "-n", component, "delete", "-k", str(overlay), "--ignore-not-found=true",
                   "--cascade=foreground", "--wait=true", "--timeout=300s"])
    commands.text(["kubectl", "-n", component, "delete", "job/postgresql-init", "--ignore-not-found=true",
                   "--cascade=foreground", "--wait=true", "--timeout=60s"])
    commands.text(["kubectl", "-n", component, "delete", "secret/postgresql-init", "configmap/postgresql-init", "configmap/schema-readiness", "--ignore-not-found=true"])
    remaining = rows(json.loads(commands.text(["kubectl", "-n", component, "get",
        "deployments,statefulsets,daemonsets,replicasets,pods,services,serviceaccounts,hpa,jobs,cronjobs", "-o", "json"])), "items")
    blockers = [f"{obj['kind']}/{obj['metadata']['name']}" for obj in remaining
                if not (obj.get("kind") == "ServiceAccount" and obj["metadata"]["name"] == "default")]
    if blockers:
        raise ValueError("Recursos ainda presentes no namespace: " + ", ".join(blockers))
    return {"component": component, "result": "removed", "namespacePreserved": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["select", "connect", "remove"])
    parser.add_argument("--component", required=True)
    parser.add_argument("--phase", required=True)
    parser.add_argument("--environment", required=True)
    args = parser.parse_args()
    try:
        result = selection(args.component, args.phase, args.environment, os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_REF"])
        if args.command == "select":
            with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output:
                output.write(f"overlay={result['overlay']}\n")
        elif args.command == "connect":
            commands = Commands()
            try:
                cluster = commands.aws("eks", "describe-cluster", "--name", f"mecanica-{args.environment}-eks")["cluster"]
                if cluster.get("status") != "ACTIVE":
                    raise QueryError("ClusterNotActive")
                present = True
            except QueryError as error:
                if error.code != "ResourceNotFoundException":
                    raise
                present = False
            if present:
                kubeconfig = str(Path(os.environ["RUNNER_TEMP"]) / "destroy-kubeconfig")
                commands.text(["aws", "eks", "update-kubeconfig", "--name", f"mecanica-{args.environment}-eks",
                               "--region", "us-east-1", "--kubeconfig", kubeconfig])
                with Path(os.environ["GITHUB_ENV"]).open("a", encoding="utf-8") as output:
                    output.write(f"KUBECONFIG={kubeconfig}\n")
            with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output:
                output.write(f"cluster_present={str(present).lower()}\n")
            result["clusterPresent"] = present
        else:
            if args.phase != "workload":
                raise ValueError("A remocao Kubernetes exige a fase workload.")
            os.environ["REMOVAL_OVERLAY"] = result["overlay"]
            result = remove_workload(args.component, Path(os.environ["GITHUB_WORKSPACE"]), Commands())
        print(json.dumps(result))
    except (ValueError, KeyError, TypeError, OSError) as error:
        print(json.dumps({"component": args.component, "result": "blocked", "reason": str(error)}))
        print(f"::error::{str(error) if isinstance(error, ValueError) else 'Falha ao confirmar a remocao.'}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
