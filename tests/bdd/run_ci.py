import json
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import UUID


PROJECT = "tests/bdd/Mecanica.Bdd.csproj"
TRX_NAME = "bdd-integrado.trx"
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


def run_tests(output, evidence):
    result = subprocess.run(
        ["dotnet", "test", PROJECT, "-c", "Release", "--filter", "TestCategory=integrated",
         "--logger", f"trx;LogFileName={TRX_NAME}", "--results-directory", str(output)],
        check=False,
    )
    counts = test_counts(output / TRX_NAME)
    evidence["cenarios"] = counts
    if result.returncode:
        raise BddRunError(f"dotnet test terminou com a saída {result.returncode}.")
    if counts is None or counts["passed"] < 2:
        raise BddRunError("A execução precisa de pelo menos dois cenários aprovados com a tag @integrated.")
    if counts["failed"]:
        raise BddRunError("O TRX registra cenários com falha.")


def write_evidence(output, evidence):
    (output / "revisoes.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if not summary:
        return
    lines = ["## BDD integrado em hom", "", f"Resultado **{evidence['resultado']}**.", ""]
    if "erro" in evidence:
        lines.extend([evidence["erro"], ""])
    if "suite_commit" in evidence:
        lines.append(f"- Suíte e workflow em `{evidence['suite_commit']}`.")
    lines.extend(f"- {name} em `{sha}`." for name, sha in evidence.get("servicos", {}).items())
    counts = evidence.get("cenarios")
    if counts is not None:
        lines.append(f"- {counts['executed']} cenários executados, {counts['passed']} aprovados e {counts['failed']} com falha.")
    with Path(summary).open("a", encoding="utf-8") as target:
        target.write("\n".join(lines) + "\n")


def run(output):
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    evidence = {"ambiente": "hom", "resultado": "falha", "prontidao": []}
    try:
        (output / TRX_NAME).unlink(missing_ok=True)
        expected = revision("GITHUB_SHA")
        checked_out = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
        if checked_out != expected:
            raise BddRunError("O checkout da suíte difere do commit escolhido para a execução.")
        evidence["suite_commit"] = checked_out
        evidence["servicos"] = {}
        for name, env in SERVICE_REVISIONS.items():
            evidence["servicos"][name] = revision(env)
        check_readiness(evidence["prontidao"])
        run_tests(output, evidence)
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


if __name__ == "__main__":
    sys.exit(run(Path(sys.argv[1])))
