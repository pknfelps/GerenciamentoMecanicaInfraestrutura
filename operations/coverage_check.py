"""Validate the line coverage and test reports produced by one service build."""

import argparse
from decimal import Decimal
import os
from pathlib import Path
import xml.etree.ElementTree as ET


def read_line_counts(path, assembly):
    report = ET.parse(path).getroot()
    if report.tag != "coverage":
        raise ValueError("raiz Cobertura inválida")

    packages = [package.get("name") for package in report.findall("./packages/package")]
    if packages != [assembly]:
        raise ValueError(f"o relatório precisa conter somente o assembly {assembly}")

    covered = int(report.attrib["lines-covered"])
    executable = int(report.attrib["lines-valid"])
    if not 0 <= covered <= executable or executable == 0:
        raise ValueError("contagens de linhas inválidas")
    return covered, executable


def validate_visual_studio(path, assembly):
    report = ET.parse(path).getroot()
    modules = [module.get("name") for module in report.findall("./modules/module")]
    if report.tag != "results" or modules != [f"{assembly}.dll"]:
        raise ValueError(f"o XML Visual Studio precisa conter somente {assembly}.dll")


def count_passing_tests(directory):
    reports = sorted(directory.glob("*.trx"))
    if not reports:
        raise ValueError("nenhum resultado TRX foi encontrado")

    passed = 0
    for report in reports:
        root = ET.parse(report).getroot()
        summary = root.find("./{*}ResultSummary")
        counters = None if summary is None else summary.find("./{*}Counters")
        if counters is None:
            raise ValueError(f"contadores de testes ausentes em {report.name}")
        passing = int(counters.attrib["passed"])
        failed = any(int(counters.attrib[name]) != 0 for name in ("failed", "error", "timeout", "aborted"))
        if passing <= 0 or summary.attrib["outcome"] != "Completed" or failed:
            raise ValueError(f"testes falharam ou não foram executados em {report.name}")
        passed += passing
    return passed


def check(report_dir, assembly, sha, test_outcome):
    lines = [
        "## Cobertura de produção",
        "",
        f"- Assembly `{assembly}`",
        f"- Commit testado `{sha}`",
    ]
    errors = []
    if test_outcome != "success":
        errors.append(f"A etapa de execução dos testes terminou com resultado {test_outcome}.")

    try:
        passed = count_passing_tests(report_dir / "test-results")
        lines.append(f"- Testes aprovados {passed}")
    except (OSError, ET.ParseError, KeyError, ValueError) as error:
        errors.append(f"Resultado de testes inválido ou ausente ({error}).")

    try:
        covered, executable = read_line_counts(report_dir / "cobertura.xml", assembly)
    except (OSError, ET.ParseError, KeyError, ValueError) as error:
        errors.append(f"Relatório Cobertura inválido ou ausente ({error}).")
    else:
        rate = 100 * Decimal(covered) / executable
        lines.append(f"- Linhas cobertas {covered} de {executable} ({rate:.2f}%)")
        if covered * 5 < executable * 4:
            errors.append("A cobertura de linhas está abaixo do mínimo de 80%.")

    try:
        validate_visual_studio(report_dir / "visual-studio.xml", assembly)
    except (OSError, ET.ParseError, ValueError) as error:
        errors.append(f"Relatório XML Visual Studio inválido ou ausente ({error}).")

    lines.extend(("", "**Reprovado**" if errors else "**Aprovado**"))
    lines.extend(f"- {error}" for error in errors)
    return 1 if errors else 0, "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report_dir", type=Path)
    parser.add_argument("--assembly", required=True)
    parser.add_argument("--sha", required=True)
    parser.add_argument("--test-outcome", required=True, choices=("success", "failure", "skipped", "cancelled"))
    args = parser.parse_args()

    exit_code, summary = check(args.report_dir, args.assembly, args.sha, args.test_outcome)
    args.report_dir.mkdir(parents=True, exist_ok=True)
    (args.report_dir / "summary.md").write_text(summary, encoding="utf-8")
    if job_summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(job_summary).open("a", encoding="utf-8") as destination:
            destination.write(summary)
    print(summary, end="")
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
