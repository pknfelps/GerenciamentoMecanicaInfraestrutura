"""Validate and dispatch the approved one-off Saga recovery commands."""
import argparse
from copy import deepcopy
from dataclasses import dataclass
import json
import os
import re
import subprocess
import sys
import time
from uuid import UUID


ENVIRONMENT_REFS = {"hom": "refs/heads/develop", "prd": "refs/heads/main"}
SERVICES = {"os", "catalogo-estoque", "pagamento"}
EVENT_KEY = re.compile(
    r"mercado-pago:(?:event:[A-Za-z0-9_.-]+|order:[A-Za-z0-9_.-]+:[A-Za-z0-9_.-]+:[A-Za-z0-9_.-]+)",
    re.ASCII,
)
ACTIVE_DEADLINE = 180


@dataclass(frozen=True)
class Action:
    flag: str
    services: set[str]
    pending_requirement: str | None = None


ACTIONS = {
    "resume-outbox": Action("--resume-outbox", SERVICES),
    "resume-notification": Action("--resume-notification", {"pagamento"}),
    "cancel-charge": Action("--cancel-charge", {"pagamento"}, "REQ-04"),
    "replace-charge": Action("--replace-charge", {"pagamento"}, "REQ-04"),
    "refund-charge": Action("--refund-charge", {"pagamento"}, "REQ-04"),
    "compensate-quote": Action("--compensate-quote", {"pagamento"}, "REQ-05"),
}


class RecoveryError(Exception):
    pass


def uuid_arg(value: str, name: str) -> str:
    try:
        result = UUID(value)
    except ValueError:
        raise RecoveryError(f"{name} deve ser um UUID.") from None
    if not result.int or str(result) != value.lower():
        raise RecoveryError(f"{name} deve ser um UUID no formato canônico.")
    return str(result)


@dataclass(frozen=True)
class Request:
    environment: str
    service: str
    action: str
    identifier: str
    operation_id: str | None
    actor: str
    actor_id: str
    run_id: str
    run_attempt: str

    @classmethod
    def from_environment(cls, config):
        environment = config.get("TARGET_ENVIRONMENT", "")
        service = config.get("TARGET_SERVICE", "")
        action = config.get("RECOVERY_ACTION", "")
        identifier = config.get("RECOVERY_IDENTIFIER", "")
        operation_id = config.get("RECOVERY_OPERATION_ID", "")
        actor = config.get("GITHUB_ACTOR", "")
        actor_id = config.get("GITHUB_ACTOR_ID", "")
        run_id = config.get("GITHUB_RUN_ID", "")
        run_attempt = config.get("GITHUB_RUN_ATTEMPT", "")
        if environment not in ENVIRONMENT_REFS or config.get("GITHUB_REF") != ENVIRONMENT_REFS[environment]:
            raise RecoveryError("Use develop para hom ou main para prd.")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}", actor) or actor != config.get("GITHUB_TRIGGERING_ACTOR"):
            raise RecoveryError("O solicitante deve ser o ator original da execução.")
        if not all(re.fullmatch(r"[1-9][0-9]{0,19}", value) for value in (actor_id, run_id, run_attempt)):
            raise RecoveryError("Identidade ou referência de execução do GitHub inválida.")
        definition = ACTIONS.get(action)
        if definition is None or service not in definition.services:
            raise RecoveryError("A ação não é prevista para esse serviço.")
        if action == "resume-notification":
            if len(identifier) > 2048 or not EVENT_KEY.fullmatch(identifier):
                raise RecoveryError("Informe uma event_key do Mercado Pago.")
        else:
            identifier = uuid_arg(identifier, "Identificador")
        if action == "compensate-quote":
            operation_id = uuid_arg(operation_id, "operation_id")
        elif operation_id:
            raise RecoveryError("operation_id aplica-se à compensação de orçamento.")
        return cls(environment, service, action, identifier, operation_id or None, actor, actor_id, run_id, run_attempt)

    @property
    def job_name(self):
        return f"recovery-{self.run_id}-{self.run_attempt}"

    def command_args(self):
        args = [ACTIONS[self.action].flag, self.identifier]
        if self.operation_id:
            args.append(self.operation_id)
        return args

    def ensure_available(self):
        if requirement := ACTIONS[self.action].pending_requirement:
            raise RecoveryError(f"A execução desta ação depende da {requirement}.")

    def audit(self):
        return {
            "requested_by": self.actor, "actor_id": self.actor_id, "environment": self.environment,
            "service": self.service, "action": self.action, "identifier": self.identifier,
            "operation_id": self.operation_id, "run_id": self.run_id, "run_attempt": self.run_attempt,
            "job": self.job_name,
        }


def build_job(request, deployment):
    if deployment.get("metadata", {}).get("name") != request.service:
        raise RecoveryError("Deployment inesperado para o serviço.")
    pod = deployment["spec"]["template"]["spec"]
    if pod.get("serviceAccountName") != request.service:
        raise RecoveryError("O Deployment deve usar a ServiceAccount do serviço.")
    containers = [item for item in pod["containers"] if item["name"] == request.service]
    if len(containers) != 1 or not containers[0].get("image"):
        raise RecoveryError("O Deployment deve ter um contêiner de aplicação com o nome do serviço.")
    app = containers[0]

    # Reuse runtime configuration but omit HTTP probes, lifecycle hooks and listening ports.
    container = {
        key: deepcopy(app[key]) for key in (
            "name", "image", "imagePullPolicy", "command", "workingDir", "env", "envFrom",
            "resources", "securityContext", "volumeMounts", "volumeDevices",
        ) if key in app
    }
    command = app.get("command", [])
    deployed_args = app.get("args", [])
    dotnet_dll = deployed_args[:1] if len(command) == 1 and command[0].endswith("dotnet") and (
        deployed_args and deployed_args[0].lower().endswith(".dll")
    ) else []
    container["args"] = dotnet_dll + request.command_args()

    pod_spec = {
        key: deepcopy(pod[key]) for key in (
            "serviceAccountName", "automountServiceAccountToken", "securityContext", "volumes", "imagePullSecrets",
            "nodeSelector", "affinity", "tolerations", "runtimeClassName", "dnsPolicy", "dnsConfig",
        ) if key in pod
    }
    pod_spec.update(containers=[container], restartPolicy="Never")
    labels = {"app.kubernetes.io/name": "saga-recovery", "app.kubernetes.io/component": request.service}
    annotations = {"mecanica.dev/recovery": json.dumps(request.audit(), separators=(",", ":"))}
    return {
        "apiVersion": "batch/v1", "kind": "Job",
        "metadata": {"name": request.job_name, "namespace": request.service,
                     "labels": labels, "annotations": annotations},
        "spec": {
            "backoffLimit": 0, "activeDeadlineSeconds": ACTIVE_DEADLINE, "ttlSecondsAfterFinished": 3600,
            "template": {"metadata": {"labels": labels}, "spec": pod_spec},
        },
    }


def kubectl(namespace, *args, body=None):
    completed = subprocess.run(
        ["kubectl", "--request-timeout=12s", "--namespace", namespace, *args, "-o", "json"],
        input=json.dumps(body) if body is not None else None, capture_output=True, text=True, timeout=18,
        check=False,
    )
    if completed.returncode:
        operation = args[0]
        for reason in ("Forbidden", "NotFound", "AlreadyExists", "Unauthorized"):
            if reason in completed.stderr:
                raise RecoveryError(f"kubectl {operation} retornou {reason}.")
        raise RecoveryError(f"kubectl {operation} falhou.")
    return json.loads(completed.stdout)


def run_job(request, audit, kube=kubectl, monotonic=time.monotonic, wait=time.sleep):
    request.ensure_available()
    deployment = kube(request.service, "get", "deployment", request.service)
    manifest = build_job(request, deployment)
    created = kube(request.service, "create", "-f", "-", body=manifest)
    audit["job_uid"] = created["metadata"]["uid"]
    deadline = monotonic() + ACTIVE_DEADLINE + 30
    while monotonic() < deadline:
        current = kube(request.service, "get", "job", request.job_name)
        if current["metadata"]["uid"] != audit["job_uid"]:
            raise RecoveryError("A identidade do Job mudou durante o acompanhamento.")
        for condition in current.get("status", {}).get("conditions", []):
            if condition["status"] == "True" and condition["type"] in ("Complete", "Failed"):
                audit["result"] = condition["type"]
                reason = condition.get("reason", "")
                if re.fullmatch(r"[A-Za-z0-9_-]{1,80}", reason):
                    audit["reason"] = reason
                return 0 if condition["type"] == "Complete" else 1
        wait(2)

    audit["result"] = "Timeout"
    return 1


def print_audit(audit):
    value = json.dumps(audit, ensure_ascii=False, sort_keys=True)
    print(value, flush=True)
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary, "a", encoding="utf-8") as stream:
            stream.write(f"### Retomada da Saga\n\n```json\n{value}\n```\n\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["validate", "run"])
    mode = parser.parse_args().mode
    audit = {}
    try:
        request = Request.from_environment(os.environ)
        audit = request.audit()
        if mode == "validate":
            request.ensure_available()
            audit["result"] = "Validated"
            return 0
        return run_job(request, audit)
    except RecoveryError as error:
        audit.update(result="Failed", reason=str(error))
        return 1
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError) as error:
        audit.update(result="Failed", reason=type(error).__name__)
        return 1
    finally:
        print_audit(audit)


if __name__ == "__main__":
    sys.exit(main())
