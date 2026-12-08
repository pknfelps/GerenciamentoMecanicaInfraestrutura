"""Provision the environment's internal TLS CA and serving certificates."""

import argparse
import base64
from hashlib import sha256
import json
from pathlib import Path
from secrets import token_hex
import subprocess
from tempfile import TemporaryDirectory


APIS = ("atendimento", "os", "catalogo-estoque", "pagamento")
CA_CONSUMERS = ("os", "pagamento", "compositor")
CA_SECRET = "mecanica-internal-ca"
TLS_SECRET = "internal-service-tls"
CA_CONFIG = "internal-service-ca"
CERT_ANNOTATION = "mecanica/internal-tls-sha256"
CERT_DAYS = 90
RENEW_BEFORE = 14 * 24 * 60 * 60


def kubectl(*args, payload=None):
    result = subprocess.run(
        ["kubectl", "--request-timeout=30s", *args],
        input=payload, capture_output=True, text=True, timeout=40,
    )
    if result.returncode:
        # Some API errors can echo a submitted object. Never log contents of Secrets.
        raise RuntimeError(f"kubectl {args[0]} falhou ({result.returncode}).")
    return result.stdout


def get_resource(call, namespace, kind, name):
    output = call("get", kind, name, "-n", namespace, "--ignore-not-found", "-o", "json")
    return json.loads(output) if output.strip() else None


def openssl(*args, required=True):
    result = subprocess.run(
        ["openssl", *map(str, args)], capture_output=True, timeout=60,
    )
    if required and result.returncode:
        raise RuntimeError(f"openssl {args[0]} falhou ({result.returncode}).")
    return result


def read_key_pair(secret, certificate, key):
    for name, path in (("tls.crt", certificate), ("tls.key", key)):
        path.write_bytes(base64.b64decode(secret["data"][name], validate=True))


def key_pair_matches(certificate, key):
    public = openssl("x509", "-in", certificate, "-pubkey", "-noout", required=False)
    signing = openssl("pkey", "-in", key, "-pubout", required=False)
    return public.returncode == signing.returncode == 0 and public.stdout == signing.stdout


def tls_secret(namespace, name, certificate, key):
    return {
        "apiVersion": "v1", "kind": "Secret",
        "metadata": {"name": name, "namespace": namespace},
        "type": "kubernetes.io/tls",
        "data": {
            "tls.crt": base64.b64encode(certificate.read_bytes()).decode("ascii"),
            "tls.key": base64.b64encode(key.read_bytes()).decode("ascii"),
        },
    }


def load_ca(call, workdir, environment):
    certificate, key = workdir / "ca.crt", workdir / "ca.key"
    stored = get_resource(call, "kube-system", "secret", CA_SECRET)
    if stored is None:
        config = workdir / "ca.cnf"
        config.write_text(
            "[req]\ndistinguished_name=dn\n[dn]\n[extensions]\n"
            "basicConstraints=critical,CA:TRUE,pathlen:0\n"
            "keyUsage=critical,keyCertSign,cRLSign\nsubjectKeyIdentifier=hash\n",
            encoding="ascii",
        )
        openssl("req", "-x509", "-newkey", "rsa:3072", "-noenc", "-sha256", "-days", "730",
                "-subj", f"/CN=Mecanica Internal CA {environment}", "-config", config,
                "-extensions", "extensions", "-keyout", key, "-out", certificate)
        secret = tls_secret("kube-system", CA_SECRET, certificate, key)
        call("create", "-f", "-", payload=json.dumps(secret))
    else:
        read_key_pair(stored, certificate, key)
        if not key_pair_matches(certificate, key):
            raise ValueError("O certificado e a chave da CA interna armazenada não correspondem.")

    if openssl("x509", "-in", certificate, "-checkend", CERT_DAYS * 86400, "-noout", required=False).returncode:
        raise ValueError("A CA armazenada precisa permanecer válida durante toda a emissão do certificado interno.")
    return certificate, key


def issue_service_certificate(workdir, hostname, certificate, key, ca, ca_key):
    request, profile = workdir / "service.csr", workdir / "service.cnf"
    profile.write_text(
        "basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\n"
        f"extendedKeyUsage=serverAuth\nsubjectAltName=DNS:{hostname}\n",
        encoding="ascii",
    )
    openssl("req", "-new", "-newkey", "rsa:2048", "-noenc", "-sha256", "-subj", f"/CN={hostname}",
            "-keyout", key, "-out", request)
    openssl("x509", "-req", "-in", request, "-CA", ca, "-CAkey", ca_key, "-set_serial", f"0x{token_hex(16)}",
            "-days", CERT_DAYS, "-sha256", "-extfile", profile, "-out", certificate)


def publish_service_tls(call, workdir, service, ca, ca_key):
    hostname = f"{service}.{service}.svc.cluster.local"
    certificate, key = workdir / "tls.crt", workdir / "tls.key"
    stored = get_resource(call, service, "secret", TLS_SECRET)
    valid = False
    if stored is not None:
        read_key_pair(stored, certificate, key)
        valid = (
            key_pair_matches(certificate, key)
            and openssl("verify", "-CAfile", ca, "-purpose", "sslserver", "-verify_hostname", hostname,
                        certificate, required=False).returncode == 0
            and openssl("x509", "-in", certificate, "-checkend", RENEW_BEFORE, "-noout", required=False).returncode == 0
        )
    if not valid:
        issue_service_certificate(workdir, hostname, certificate, key, ca, ca_key)
        secret = tls_secret(service, TLS_SECRET, certificate, key)
        call("apply", "--server-side", "-f", "-", payload=json.dumps(secret))

    deployment = get_resource(call, service, "deployment", service)
    if deployment is not None:
        template = deployment["spec"]["template"]
        annotation = sha256(certificate.read_bytes()).hexdigest()
        mounted = any(volume.get("secret", {}).get("secretName") == TLS_SECRET
                      for volume in template["spec"].get("volumes", []))
        if mounted and template.get("metadata", {}).get("annotations", {}).get(CERT_ANNOTATION) != annotation:
            patch = {"spec": {"template": {"metadata": {"annotations": {CERT_ANNOTATION: annotation}}}}}
            call("patch", "deployment", service, "-n", service, "--type=merge", "-p", json.dumps(patch))


def reconcile(call, workdir, environment):
    ca, key = load_ca(call, workdir, environment)
    for service in CA_CONSUMERS:
        config = {
            "apiVersion": "v1", "kind": "ConfigMap",
            "metadata": {"name": CA_CONFIG, "namespace": service},
            "data": {"ca.crt": ca.read_text(encoding="ascii")},
        }
        call("apply", "--server-side", "-f", "-", payload=json.dumps(config))

    for service in APIS:
        publish_service_tls(call, workdir, service, ca, key)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--environment", choices=("hom", "prd"), required=True)
    environment = parser.parse_args().environment
    context = kubectl("config", "current-context").strip()
    if not context.endswith(f":cluster/mecanica-{environment}-eks"):
        raise ValueError("O contexto do kubectl deve apontar para o cluster EKS do ambiente selecionado.")

    with TemporaryDirectory(prefix="mecanica-internal-tls-") as directory:
        reconcile(kubectl, Path(directory), environment)
    print(f"TLS interno de {environment}: CA e certificados disponíveis para {', '.join(APIS)}.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.TimeoutExpired) as error:
        raise SystemExit(str(error))
