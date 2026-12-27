"""Initialize the PostgreSQL schema shipped in this service's deploy revision."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
from time import monotonic, sleep

from readiness import completed_job


POSTGRES_NAMESPACES = {"atendimento", "os", "catalogo-estoque"}
JOB = "postgresql-init"
SQL_MOUNT = "/initialization"
INITIALIZE = """\
PGUSER="$INIT_USER" PGPASSWORD="$INIT_PASSWORD" \
    psql -q -X -w -v ON_ERROR_STOP=1 -v schema_sha256="$SCHEMA_SHA256" -f /initialization/Initialize.sql
PGUSER="$APP_USER" PGPASSWORD="$APP_PASSWORD" \
    psql -q -X -w -v ON_ERROR_STOP=1 -f /initialization/VerifyReadiness.sql
echo 'PostgreSQL schema and application access verified'
"""


def invoke(command, manifest=None):
    result = subprocess.run(
        command, input=json.dumps(manifest) if manifest is not None else None,
        capture_output=True, text=True, encoding="utf-8", timeout=75,
    )
    if result.returncode:
        secret = manifest is not None and manifest["kind"] == "Secret"
        detail = "Falha ao criar o Secret temporário de inicialização." if secret else result.stderr.strip()
        raise ValueError(detail or f"{command[0]} terminou com código {result.returncode}.")
    return result.stdout.strip()


def get_credentials(environment, namespace):
    prefix = f"/mecanica/{environment}/database/{namespace}"
    initializer, application = (
        json.loads(invoke([
            "aws", "secretsmanager", "get-secret-value", "--secret-id", prefix + suffix,
            "--version-stage", "AWSCURRENT", "--query", "SecretString", "--output", "text",
        ]))
        for suffix in ("-init", "")
    )
    return connection_values(namespace, initializer, application)


def initialization_target(environment):
    name = f"/mecanica/{environment}/database/v2/initialization-target"
    value = json.loads(invoke(["aws", "ssm", "get-parameter", "--name", name, "--no-with-decryption", "--output", "json"]))["Parameter"]
    if value.get("Name") != name or value.get("Type") != "String":
        raise ValueError("Metadado de inicializacao fora da fronteira do ambiente.")
    target = json.loads(value["Value"])
    if not isinstance(target.get("instanceId"), str) or not target["instanceId"]:
        raise ValueError("Instancia do banco nao identificada no alvo de inicializacao.")
    return hashlib.sha256(json.dumps(target, sort_keys=True).encode()).hexdigest()


def connection_values(namespace, initializer, application):
    database = "mecanica_" + namespace.replace("-", "_")
    for credentials, suffix in ((initializer, "init"), (application, "app")):
        if (credentials["engine"] != "postgres" or credentials["dbname"] != database
                or credentials["username"] != f"{database}_{suffix}" or not credentials["password"]):
            raise ValueError(f"Credencial PostgreSQL inesperada para {namespace} ({suffix}).")
    if not initializer["host"] or (
        initializer["host"], initializer["port"]
    ) != (application["host"], application["port"]):
        raise ValueError("As credenciais PostgreSQL precisam apontar para a mesma instância.")
    return {
        "PGHOST": initializer["host"], "PGPORT": str(initializer["port"]), "PGDATABASE": database,
        "INIT_USER": initializer["username"], "INIT_PASSWORD": initializer["password"],
        "APP_USER": application["username"], "APP_PASSWORD": application["password"],
    }


def schema_payload(service_root):
    data = {
        name: (service_root / "sql" / name).read_text(encoding="utf-8")
        for name in ("Init.sql", "GrantApplicationAccess.sql", "VerifyReadiness.sql")
    }
    data["rds-ca.pem"] = (service_root / "deploy/certificates/rds-ca.pem").read_text(encoding="ascii")
    data["Initialize.sql"] = Path(__file__).with_suffix(".sql").read_text(encoding="utf-8")
    digest = hashlib.sha256(json.dumps([data["Init.sql"], data["GrantApplicationAccess.sql"]]).encode()).hexdigest()
    return data, digest


def job_spec(namespace, revision, checksum):
    return {
        "apiVersion": "batch/v1", "kind": "Job",
        "metadata": {"name": JOB, "namespace": namespace, "annotations": {"mecanica/source-sha": revision, "mecanica/schema-sha256": checksum}},
        "spec": {
            "suspend": True, "backoffLimit": 0, "activeDeadlineSeconds": 180, "ttlSecondsAfterFinished": 900,
            "template": {"spec": {
                "restartPolicy": "Never", "automountServiceAccountToken": False,
                "securityContext": {"runAsNonRoot": True, "runAsUser": 999, "runAsGroup": 999,
                                    "seccompProfile": {"type": "RuntimeDefault"}},
                "containers": [{
                    "name": "initialize", "image": "postgres:16.15", "command": ["/bin/sh", "-ec", INITIALIZE],
                    "securityContext": {"allowPrivilegeEscalation": False, "capabilities": {"drop": ["ALL"]}},
                    "env": [{"name": name, "value": value} for name, value in {
                        "SCHEMA_SHA256": checksum, "PGSSLMODE": "verify-full",
                        "PGSSLROOTCERT": f"{SQL_MOUNT}/rds-ca.pem", "PGCONNECT_TIMEOUT": "5",
                    }.items()],
                    "envFrom": [{"secretRef": {"name": JOB}}],
                    "volumeMounts": [{"name": "sql", "mountPath": SQL_MOUNT, "readOnly": True}],
                }],
                "volumes": [{"name": "sql", "configMap": {"name": JOB}}],
            }},
        },
    }


def wait_for_job(kube):
    deadline = monotonic() + 210
    while monotonic() < deadline:
        job = json.loads(kube("get", f"job/{JOB}", "-o", "json"))
        conditions = {c["type"] for c in job.get("status", {}).get("conditions", []) if c["status"] == "True"}
        if "Complete" in conditions:
            print(kube("logs", f"job/{JOB}"), flush=True)
            return job
        if "Failed" in conditions:
            try:
                print(kube("logs", f"job/{JOB}"), flush=True)
            except ValueError:
                print(kube("describe", f"job/{JOB}"), flush=True)
            raise ValueError("O Job PostgreSQL falhou ao inicializar ou verificar o schema.")
        sleep(3)
    print(kube("describe", f"job/{JOB}"), flush=True)
    raise ValueError("O Job PostgreSQL excedeu o prazo de inicialização.")


def initialize(environment, namespace, service_root, revision):
    if namespace not in POSTGRES_NAMESPACES or environment not in ("hom", "prd"):
        raise ValueError("Destino não reconhecido para inicialização PostgreSQL.")

    def kube(*args, manifest=None):
        return invoke(["kubectl", "-n", namespace, *args], manifest)

    def cleanup():
        # Finalize pods before deleting their connection settings. The namespace and names are dedicated.
        kube("delete", f"job/{JOB}", "--cascade=foreground", "--wait=true", "--timeout=55s", "--ignore-not-found")
        kube("delete", f"secret/{JOB}", f"configmap/{JOB}", "--ignore-not-found")

    data, digest = schema_payload(service_root)
    credentials = get_credentials(environment, namespace)
    database_target = initialization_target(environment)
    kube("delete", "configmap/schema-readiness", "--ignore-not-found")
    cleanup()
    try:
        job = json.loads(kube("create", "-f", "-", "-o", "json", manifest=job_spec(namespace, revision, digest)))
        metadata = {"name": JOB, "namespace": namespace, "ownerReferences": [
            {"apiVersion": "batch/v1", "kind": "Job", "name": JOB, "uid": job["metadata"]["uid"]},
        ]}
        kube("create", "-f", "-", manifest={"apiVersion": "v1", "kind": "ConfigMap", "metadata": metadata, "data": data})
        kube("create", "-f", "-", manifest={
            "apiVersion": "v1", "kind": "Secret", "metadata": metadata, "type": "Opaque", "stringData": credentials,
        })
        kube("patch", f"job/{JOB}", "--type=merge", "-p", '{"spec":{"suspend":false}}')
        completed = wait_for_job(kube)
        evidence = completed_job(completed, revision, digest, namespace)
        evidence.update(environment=environment, component=namespace, schemaAndSeedVerified=True, applicationAccessVerified=True, initializationTargetSha256=database_target, infrastructureRevision=os.environ.get("READINESS_TOOLS_REVISION", ""))
        kube("apply", "-f", "-", manifest={"apiVersion": "v1", "kind": "ConfigMap",
             "metadata": {"name": "schema-readiness", "namespace": namespace},
             "data": {"receipt.json": json.dumps(evidence)}})
        if os.environ.get("RUNNER_TEMP"):
            (Path(os.environ["RUNNER_TEMP"]) / "schema-readiness.json").write_text(json.dumps(evidence) + "\n", encoding="utf-8")
    finally:
        cleanup()
    return digest


if __name__ == "__main__":
    env = os.environ
    try:
        namespace, revision = env["NAMESPACE"], env["REVISION"]
        digest = initialize(env["DEPLOY_ENVIRONMENT"], namespace, Path(env["GITHUB_WORKSPACE"]), revision)
        with Path(env["GITHUB_STEP_SUMMARY"]).open("a", encoding="utf-8") as summary:
            summary.write(f"\nPostgreSQL de {namespace} verificado na revisão \x60{revision}\x60 e no schema \x60{digest}\x60.\n")
    except (KeyError, OSError, ValueError, subprocess.TimeoutExpired) as error:
        raise SystemExit(f"Inicialização PostgreSQL de {env.get('NAMESPACE', '?')}: {error}") from None
