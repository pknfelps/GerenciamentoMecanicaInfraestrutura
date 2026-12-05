import tempfile
from pathlib import Path
import unittest

from coverage_check import check


class CoverageCheckTests(unittest.TestCase):
    assembly = "Production"
    sha = "0123456789abcdef0123456789abcdef01234567"

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        (self.root / "test-results").mkdir()
        self.write_cobertura(80, 100)
        self.write_trx()
        (self.root / "visual-studio.xml").write_text(
            '<results><modules><module name="Production.dll"/></modules></results>',
            encoding="utf-8",
        )

    def write_cobertura(self, covered, executable, assembly="Production"):
        (self.root / "cobertura.xml").write_text(
            f'<coverage lines-covered="{covered}" lines-valid="{executable}">'
            f'<packages><package name="{assembly}"/></packages></coverage>',
            encoding="utf-8",
        )

    def write_trx(self, outcome="Completed", passed=12, failed=0):
        (self.root / "test-results" / "suite.trx").write_text(
            '<TestRun xmlns="http://microsoft.com/schemas/VisualStudio/TeamTest/2010">'
            f'<ResultSummary outcome="{outcome}">'
            f'<Counters passed="{passed}" failed="{failed}" error="0" timeout="0" aborted="0"/>'
            '</ResultSummary></TestRun>',
            encoding="utf-8",
        )

    def test_accepts_exactly_eighty_percent(self):
        code, summary = check(self.root, self.assembly, self.sha, "success")
        self.assertEqual(code, 0)
        self.assertIn("80 de 100 (80.00%)", summary)
        self.assertIn(self.sha, summary)

    def test_rejects_below_threshold_even_when_the_display_rounds_to_eighty(self):
        self.write_cobertura(19999, 25000)
        code, summary = check(self.root, self.assembly, self.sha, "success")
        self.assertEqual(code, 1)
        self.assertIn("abaixo do mínimo de 80%", summary)

    def test_rejects_a_failed_test_even_if_collection_reported_success(self):
        self.write_trx(outcome="Failed", passed=11, failed=1)
        code, summary = check(self.root, self.assembly, self.sha, "success")
        self.assertEqual(code, 1)
        self.assertIn("Resultado de testes inválido", summary)

    def test_rejects_a_failed_test_step_even_with_valid_reports(self):
        code, summary = check(self.root, self.assembly, self.sha, "failure")
        self.assertEqual(code, 1)
        self.assertIn("terminou com resultado failure", summary)

    def test_rejects_invalid_line_counts_or_other_assemblies(self):
        for covered, total, assembly in ((0, 0, "Production"), (101, 100, "Production"), (80, 100, "Test")):
            with self.subTest(covered=covered, total=total, assembly=assembly):
                self.write_cobertura(covered, total, assembly)
                code, summary = check(self.root, self.assembly, self.sha, "success")
                self.assertEqual(code, 1)
                self.assertIn("Relatório Cobertura inválido", summary)

    def test_rejects_malformed_or_missing_reports(self):
        (self.root / "cobertura.xml").write_text("<coverage", encoding="utf-8")
        (self.root / "visual-studio.xml").unlink()
        (self.root / "test-results" / "suite.trx").unlink()
        code, summary = check(self.root, self.assembly, self.sha, "success")
        self.assertEqual(code, 1)
        for label in ("Relatório Cobertura", "Relatório XML Visual Studio", "Resultado de testes"):
            self.assertIn(label, summary)
