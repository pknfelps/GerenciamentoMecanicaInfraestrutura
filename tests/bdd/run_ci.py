import argparse
import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import UUID


PROJECT = "tests/bdd/Mecanica.Bdd.csproj"
TRX_NAME = "bdd-integrado.trx"
ASSEMBLY_NAME = "Mecanica.Bdd.dll"
MIN_TOKEN_SECONDS = 480
BUNDLE_MANIFEST = "preparacao.json"
SERVICE_REVISIONS = {
    "Atendimento": "BDD_ATENDIMENTO_COMMIT",
    "OS e compositor": "BDD_OS_COMMIT",
    "Catálogo e Estoque": "BDD_CATALOGO_ESTOQUE_COMMIT",
    "Pagamento": "BDD_PAGAMENTO_COMMIT",
    "Gateway": "BDD_GATEWAY_COMMIT",
}


class BddRunError(Exception):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def required(name):
    value = os.environ.get(name, "").strip()
    if not value:
        raise BddRunError(f"Configure {name} no ambiente da execução.")
    return value


def revision(name):
    value = required(name)
    if not re.fullmatch(r"[0-9a-fA-F]{40}", value):
        raise BddRunError(f"Informe o SHA completo em {name}.")
    return value.lower()


def fixture_id(name):
    try:
        value = UUID(required(name))
    except ValueError:
        raise BddRunError(f"Informe um UUID válido em {name}.") from None
    if not value.int:
        raise BddRunError(f"Informe um UUID válido em {name}.")
    return str(value)


def gateway_url():
    value = required("BDD_GATEWAY_URL")
    try:
        url = urlsplit(value)
    except ValueError:
        raise BddRunError("Informe a URL HTTPS do Gateway em BDD_GATEWAY_URL.") from None
    if (url.scheme != "https" or not url.hostname or url.username is not None
            or url.query or url.fragment):
        raise BddRunError("Informe a URL HTTPS do Gateway em BDD_GATEWAY_URL.")
    return value.rstrip("/")


def run_id(name):
    value = required(name)
    if not re.fullmatch(r"[1-9][0-9]*", value):
        raise BddRunError(f"Informe um ID de execução válido em {name}.")
    return value


def checked_out_revision():
    expected = revision("GITHUB_SHA")
    current = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    if current != expected:
        raise BddRunError("O checkout da suíte difere do commit escolhido para a execução.")
    return current


def verify_preparation_source():
    source = run_id("BDD_PREPARED_RUN_ID")
    repository = required("GITHUB_REPOSITORY")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository):
        raise BddRunError("Informe um repositório válido em GITHUB_REPOSITORY.")
    request = Request(f"https://api.github.com/repos/{repository}/actions/runs/{source}", headers={
        "Authorization": "Bearer " + required("GITHUB_TOKEN"),
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    })
    try:
        with build_opener(NoRedirect()).open(request, timeout=15) as response:
            run = json.load(response)
    except (URLError, OSError, ValueError, UnicodeError):
        raise BddRunError("Não foi possível conferir a origem da preparação no GitHub.") from None
    if (not isinstance(run, dict) or str(run.get("id")) != source
            or run.get("head_sha") != revision("GITHUB_SHA")
            or run.get("path") != ".github/workflows/bdd.yml"
            or run.get("event") != "workflow_dispatch"
            or run.get("status") != "completed" or run.get("conclusion") != "success"
            or run.get("repository", {}).get("full_name") != repository):
        raise BddRunError("Selecione uma preparação BDD concluída com sucesso neste repositório e commit.")


def assembly_files(directory):
    files = {}
    for path in sorted(directory.rglob("*")):
        if path.is_symlink():
            raise BddRunError("A suíte preparada não pode conter links simbólicos.")
        if path.is_file():
            files[path.relative_to(directory).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    for name in (ASSEMBLY_NAME, "Mecanica.Bdd.deps.json", "Mecanica.Bdd.runtimeconfig.json", "testhost.dll"):
        if name not in files:
            raise BddRunError("A suíte compilada está incompleta; execute uma nova preparação.")
    return files


def prepare_suite(output):
    commit = checked_out_revision()
    source = run_id("GITHUB_RUN_ID")
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    manifest = output / BUNDLE_MANIFEST
    manifest.unlink(missing_ok=True)
    assembly = output / "assembly"
    if assembly.exists() and any(assembly.iterdir()):
        raise BddRunError("Use um diretório vazio para preparar a suíte compilada.")
    result = subprocess.run(["dotnet", "build", PROJECT, "-c", "Release", "--output", str(assembly)], check=False)
    if result.returncode:
        raise BddRunError(f"A preparação da suíte terminou com a saída {result.returncode}.")
    manifest.write_text(json.dumps({"schema_version": 1, "suite_commit": commit,
        "preparation_run_id": source, "files": assembly_files(assembly)}, indent=2) + "\n", encoding="utf-8")
    print("Preparação concluída. Emita tokens novos somente agora e dispare execute no mesmo commit.")


def verify_suite(suite, commit):
    manifest = suite / BUNDLE_MANIFEST
    data = json.loads(manifest.read_text(encoding="utf-8"))
    if (not isinstance(data, dict) or data.get("schema_version") != 1
            or data.get("suite_commit") != commit
            or data.get("preparation_run_id") != run_id("BDD_PREPARED_RUN_ID")
            or data.get("files") != assembly_files(suite / "assembly")):
        raise BddRunError("A suíte preparada difere do commit, execução ou conteúdo esperado; prepare novamente.")
    return {"run_id": data["preparation_run_id"], "suite_commit": commit,
        "manifest_sha256": hashlib.sha256(manifest.read_bytes()).hexdigest()}


def check_token_lifetimes():
    # Only an operational scheduling check. The Gateway still verifies signatures,
    # issuer, audience and authorization; these decoded claims never grant access.
    remaining = {}
    for name in ("BDD_MECHANIC_TOKEN", "BDD_CUSTOMER_TOKEN"):
        token = required(name)
        try:
            parts = token.split(".")
            if len(parts) != 3 or not all(parts) or len(parts[1]) > 8192:
                raise ValueError()
            payload = base64.b64decode(parts[1] + "=" * (-len(parts[1]) % 4), altchars=b"-_", validate=True)
            claims = json.loads(payload)
            expiry = claims.get("exp") if isinstance(claims, dict) else None
            if type(expiry) is not int:
                raise ValueError()
        except (ValueError, UnicodeError):
            raise BddRunError(f"Configure um JWT com exp válido em {name}; nenhum token foi registrado.") from None
        seconds = expiry - int(time.time())
        if seconds < MIN_TOKEN_SECONDS:
            raise BddRunError(f"{name} precisa de pelo menos {MIN_TOKEN_SECONDS} segundos de validade restante. "
                              "Renove as duas sessões após a preparação e dispare execute novamente.")
        remaining[name] = seconds
    return remaining


def read_gateway(opener, base, name, path, token):
    request = Request(f"{base}/{path}", headers={
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
    })
    try:
        with opener.open(request, timeout=8) as response:
            if response.status != 200:
                raise BddRunError(f"{name} respondeu HTTP {response.status}.")
            return json.load(response)
    except HTTPError as error:
        raise BddRunError(f"{name} respondeu HTTP {error.code}.") from None
    except (URLError, OSError):
        raise BddRunError(f"{name} não respondeu dentro da checagem pelo Gateway.") from None
    except (ValueError, UnicodeError):
        raise BddRunError(f"{name} não retornou JSON válido.") from None


def contains_id(response, expected):
    return isinstance(response, list) and any(
        isinstance(entry, dict) and entry.get("id") == expected for entry in response
    )


def has_order(response, key, expected):
    return isinstance(response, dict) and response.get(key) == expected


def check_readiness(checks):
    base = gateway_url()
    mechanic = required("BDD_MECHANIC_TOKEN")
    customer = required("BDD_CUSTOMER_TOKEN")
    order_id = fixture_id("BDD_PROBE_ORDER_ID")
    fixtures = (
        ("Atendimento / cliente", "Customers", fixture_id("BDD_CUSTOMER_ID")),
        ("Atendimento / veículo", "Vehicles", fixture_id("BDD_VEHICLE_ID")),
        ("Catálogo e Estoque / serviço", "Catalog", fixture_id("BDD_SERVICE_ID")),
        ("Catálogo e Estoque / material", "Stock", fixture_id("BDD_MATERIAL_ID")),
    )
    opener = build_opener(NoRedirect())
    for name, path, expected in fixtures:
        response = read_gateway(opener, base, name, f"{path}?id={expected}", mechanic)
        if not contains_id(response, expected):
            raise BddRunError(f"{name} não retornou o registro de teste configurado.")
        checks.append(name)

    order = "Orders/" + order_id
    status = read_gateway(opener, base, "OS", f"{order}/status", mechanic)
    if not has_order(status, "id", order_id):
        raise BddRunError("OS não retornou a ordem de serviço usada na checagem.")
    checks.append("OS")

    details = read_gateway(opener, base, "Compositor", f"{order}/details", mechanic)
    if not isinstance(details, dict) or not has_order(details.get("order"), "order_id", order_id):
        raise BddRunError("Compositor não retornou o detalhe da ordem de serviço usada na checagem.")
    checks.append("Compositor")

    payment = read_gateway(opener, base, "Pagamento", f"{order}/payment-details", customer)
    if not has_order(payment, "order_id", order_id):
        raise BddRunError("Pagamento não retornou o detalhe financeiro da ordem de serviço usada na checagem.")
    checks.append("Pagamento")


def test_counts(report):
    if not report.is_file():
        return None
    counters = ET.parse(report).find(".//{*}ResultSummary/{*}Counters")
    if counters is None:
        raise BddRunError("O TRX não contém os contadores da execução.")
    return {key: int(counters.get(key, "0")) for key in ("total", "executed", "passed", "failed")}


def run_tests(output, evidence, suite):
    result = subprocess.run(
        ["dotnet", "vstest", str(suite / "assembly" / ASSEMBLY_NAME),
         "--TestCaseFilter:TestCategory=integrated", f"--Logger:trx;LogFileName={TRX_NAME}",
         f"--ResultsDirectory:{output}"],
        check=False,
    )
    counts = test_counts(output / TRX_NAME)
    evidence["cenarios"] = counts
    if result.returncode:
        raise BddRunError(f"dotnet vstest terminou com a saída {result.returncode}.")
    if counts is None or counts["passed"] < 2:
        raise BddRunError("A execução precisa de pelo menos dois cenários aprovados com a tag @integrated.")
    if counts["failed"] or counts["total"] != counts["passed"] or counts["executed"] != counts["passed"]:
        raise BddRunError("O TRX registra cenários com falha ou não executados.")


def write_evidence(output, evidence):
    (output / "revisoes.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if not summary:
        return
    lines = ["## BDD integrado em hom", "", f"Resultado **{evidence['resultado']}**.", ""]
    if "erro" in evidence:
        lines.extend([evidence["erro"], ""])
    if "preparacao" in evidence:
        lines.append(f"- Preparação na execução `{evidence['preparacao']['run_id']}`, pacote conferido por SHA-256.")
    if "suite_commit" in evidence:
        lines.append(f"- Suíte e workflow em `{evidence['suite_commit']}`.")
    lines.extend(f"- {name} em `{sha}`." for name, sha in evidence.get("servicos", {}).items())
    counts = evidence.get("cenarios")
    if counts is not None:
        lines.append(f"- {counts['executed']} cenários executados, {counts['passed']} aprovados e {counts['failed']} com falha.")
    with Path(summary).open("a", encoding="utf-8") as target:
        target.write("\n".join(lines) + "\n")


def run(output, suite):
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    evidence = {"ambiente": "hom", "resultado": "falha", "prontidao": []}
    try:
        (output / TRX_NAME).unlink(missing_ok=True)
        checked_out = checked_out_revision()
        evidence["suite_commit"] = checked_out
        evidence["servicos"] = {}
        for name, env in SERVICE_REVISIONS.items():
            evidence["servicos"][name] = revision(env)
        suite = suite.resolve()
        evidence["preparacao"] = verify_suite(suite, checked_out)
        check_token_lifetimes()
        check_readiness(evidence["prontidao"])
        evidence["validade_restante_segundos"] = check_token_lifetimes()
        run_tests(output, evidence, suite)
        evidence["resultado"] = "aprovado"
    except BddRunError as error:
        evidence["erro"] = str(error)
    except (ET.ParseError, OSError, ValueError, subprocess.SubprocessError):
        evidence["erro"] = "Falha ao iniciar a execução ou interpretar o relatório."
    finally:
        write_evidence(output, evidence)

    if "erro" in evidence:
        print(evidence["erro"], file=sys.stderr)
        return 1
    return 0


def main():
    parser = argparse.ArgumentParser(description="Prepare a suíte antes de emitir os JWTs de Hom.")
    commands = parser.add_subparsers(dest="operation", required=True)
    prepare = commands.add_parser("prepare")
    prepare.add_argument("output", type=Path)
    commands.add_parser("verify-source")
    execute = commands.add_parser("execute")
    execute.add_argument("output", type=Path)
    execute.add_argument("--suite", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.operation == "prepare":
            prepare_suite(args.output)
        elif args.operation == "verify-source":
            verify_preparation_source()
        else:
            return run(args.output, args.suite)
    except BddRunError as error:
        print(error, file=sys.stderr)
        return 1
    except (OSError, ValueError, subprocess.SubprocessError):
        print("Falha ao preparar ou conferir a suíte BDD.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
