import base64
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
import importlib.util
import io
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("bdd_run_ci", ROOT / "tests/bdd/run_ci.py")
bdd = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(bdd)
SHA = "a" * 40


def token(expiry=1600):
    payload = base64.urlsafe_b64encode(json.dumps({"exp": expiry}).encode()).decode().rstrip("=")
    return "e30." + payload + ".synthetic-signature"


class BddPreparationTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.env = {"GITHUB_SHA": SHA, "GITHUB_RUN_ID": "123", "BDD_PREPARED_RUN_ID": "123",
                    "GITHUB_REPOSITORY": "owner/repo", "GITHUB_TOKEN": "synthetic-github-token",
                    "BDD_MECHANIC_TOKEN": token(), "BDD_CUSTOMER_TOKEN": token()}
        self.env.update({name: SHA for name in bdd.SERVICE_REVISIONS.values()})
        self.environment = patch.dict(bdd.os.environ, self.env, clear=True)
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.checkout = patch.object(bdd.subprocess, "check_output", return_value=SHA)
        self.checkout.start()
        self.addCleanup(self.checkout.stop)

    def build(self, command, **kwargs):
        output = Path(command[-1])
        output.mkdir(parents=True)
        for name in (bdd.ASSEMBLY_NAME, "Mecanica.Bdd.deps.json", "Mecanica.Bdd.runtimeconfig.json", "testhost.dll"):
            (output / name).write_bytes(b"compiled-fixture")
        return subprocess.CompletedProcess(command, 0)

    def bundle(self):
        bundle = self.root / "suite"
        with patch.object(bdd.subprocess, "run", side_effect=self.build), redirect_stdout(io.StringIO()):
            bdd.prepare_suite(bundle)
        return bundle

    def source(self):
        return {"id": 123, "head_sha": SHA, "path": ".github/workflows/bdd.yml",
                "event": "workflow_dispatch", "status": "completed", "conclusion": "success",
                "repository": {"full_name": "owner/repo"}}

    def trx(self, output, total=2, passed=2, failed=0, executed=2):
        output.mkdir(parents=True, exist_ok=True)
        (output / bdd.TRX_NAME).write_text(
            f'<TestRun><ResultSummary><Counters total="{total}" executed="{executed}" '
            f'passed="{passed}" failed="{failed}" /></ResultSummary></TestRun>', encoding="utf-8")

    def execute(self, bundle, readiness=None, runner=None):
        output = self.root / "report"
        with patch.object(bdd.time, "time", return_value=1000), \
                patch.object(bdd, "check_readiness", side_effect=readiness) as check, \
                patch.object(bdd.subprocess, "run", side_effect=runner) as process, \
                redirect_stderr(io.StringIO()):
            result = bdd.run(output, bundle)
        return result, json.loads((output / "revisoes.json").read_text(encoding="utf-8")), check, process

    def test_preparation_builds_without_gateway_secrets_or_business_calls(self):
        bdd.os.environ.pop("BDD_MECHANIC_TOKEN")
        bdd.os.environ.pop("BDD_CUSTOMER_TOKEN")
        with patch.object(bdd, "check_readiness") as readiness, patch.object(bdd, "build_opener") as http:
            bundle = self.bundle()
        readiness.assert_not_called()
        http.assert_not_called()
        manifest = json.loads((bundle / bdd.BUNDLE_MANIFEST).read_text())
        self.assertEqual(manifest["suite_commit"], SHA)
        self.assertEqual(manifest["preparation_run_id"], "123")
        self.assertEqual(len(manifest["files"]), 4)
        self.assertEqual(bdd.verify_suite(bundle, SHA)["run_id"], "123")

    def test_failed_build_never_produces_a_prepared_manifest(self):
        bundle = self.root / "failed"
        with patch.object(bdd.subprocess, "run", return_value=subprocess.CompletedProcess([], 1)):
            with self.assertRaises(bdd.BddRunError):
                bdd.prepare_suite(bundle)
        self.assertFalse((bundle / bdd.BUNDLE_MANIFEST).exists())

    def test_reusing_nonempty_preparation_is_rejected(self):
        bundle = self.bundle()
        with patch.object(bdd.subprocess, "run") as process:
            with self.assertRaises(bdd.BddRunError):
                bdd.prepare_suite(bundle)
        process.assert_not_called()

    def test_changed_missing_or_extra_binaries_stop_before_hom(self):
        bundle = self.bundle()
        assembly = bundle / "assembly" / bdd.ASSEMBLY_NAME
        for mutation in ("changed", "missing", "extra"):
            with self.subTest(mutation=mutation):
                assembly.write_bytes(b"compiled-fixture")
                extra = bundle / "assembly/extra.dll"
                extra.unlink(missing_ok=True)
                if mutation == "changed":
                    assembly.write_bytes(b"changed")
                elif mutation == "missing":
                    assembly.unlink()
                else:
                    extra.write_bytes(b"unexpected")
                result, evidence, readiness, process = self.execute(bundle)
                self.assertEqual(result, 1)
                self.assertEqual(evidence["resultado"], "falha")
                readiness.assert_not_called()
                process.assert_not_called()

    def test_other_commit_or_run_cannot_supply_the_prepared_suite(self):
        bundle = self.bundle()
        manifest = bundle / bdd.BUNDLE_MANIFEST
        original = json.loads(manifest.read_text())
        for field, value in (("suite_commit", "b" * 40), ("preparation_run_id", "456"), ("schema_version", 2)):
            with self.subTest(field=field):
                altered = {**original, field: value}
                manifest.write_text(json.dumps(altered))
                result, _, readiness, process = self.execute(bundle)
                self.assertEqual(result, 1)
                readiness.assert_not_called()
                process.assert_not_called()

    def test_missing_or_invalid_manifest_stops_without_hom(self):
        bundle = self.bundle()
        manifest = bundle / bdd.BUNDLE_MANIFEST
        for content in (None, "broken", "[]"):
            with self.subTest(content=content):
                if content is None:
                    manifest.unlink(missing_ok=True)
                else:
                    manifest.write_text(content)
                result, _, readiness, process = self.execute(bundle)
                self.assertEqual(result, 1)
                readiness.assert_not_called()
                process.assert_not_called()

    def test_preparation_origin_must_be_this_workflow_commit_repository_and_successful_run(self):
        original = self.source()
        changes = [("id", 456), ("head_sha", "b" * 40), ("path", ".github/workflows/ci.yml"),
                   ("event", "pull_request"), ("status", "in_progress"), ("conclusion", "failure"),
                   ("repository", {"full_name": "other/repo"})]
        for key, value in [(None, None), *changes]:
            with self.subTest(field=key):
                data = deepcopy(original)
                if key:
                    data[key] = value
                response = Mock()
                response.__enter__ = Mock(return_value=io.StringIO(json.dumps(data)))
                response.__exit__ = Mock(return_value=False)
                with patch.object(bdd, "build_opener") as http:
                    http.return_value.open.return_value = response
                    if key:
                        with self.assertRaises(bdd.BddRunError):
                            bdd.verify_preparation_source()
                    else:
                        bdd.verify_preparation_source()
                    request = http.return_value.open.call_args.args[0]
                    self.assertEqual(request.full_url, "https://api.github.com/repos/owner/repo/actions/runs/123")

    def test_source_api_error_does_not_expose_github_token(self):
        with patch.object(bdd, "build_opener") as http:
            http.return_value.open.side_effect = URLError(self.env["GITHUB_TOKEN"])
            with self.assertRaises(bdd.BddRunError) as failure:
                bdd.verify_preparation_source()
        self.assertNotIn(self.env["GITHUB_TOKEN"], str(failure.exception))

    def test_invalid_source_input_does_not_send_github_request(self):
        for name, value in (("BDD_PREPARED_RUN_ID", ""), ("BDD_PREPARED_RUN_ID", "0"),
                            ("BDD_PREPARED_RUN_ID", "123/../../"), ("GITHUB_REPOSITORY", "https://evil.invalid/")):
            with self.subTest(name=name, value=value), patch.dict(bdd.os.environ, {name: value}), \
                    patch.object(bdd, "build_opener") as http:
                with self.assertRaises(bdd.BddRunError):
                    bdd.verify_preparation_source()
                http.assert_not_called()

    def test_expired_short_and_malformed_sessions_stop_before_readiness_and_do_not_leak(self):
        bundle = self.bundle()
        cases = [token(900), token(1479), token(None), token(True), token("1600"),
                 token(1600.5), "secret-not-a-jwt", "e30.%%%.synthetic"]
        for name in ("BDD_MECHANIC_TOKEN", "BDD_CUSTOMER_TOKEN"):
            for value in cases:
                with self.subTest(name=name, value=value), patch.dict(bdd.os.environ, {name: value}):
                    result, evidence, readiness, process = self.execute(bundle)
                    self.assertEqual(result, 1)
                    self.assertNotIn(value, json.dumps(evidence))
                    self.assertIn(name, evidence["erro"])
                    readiness.assert_not_called()
                    process.assert_not_called()

    def test_minimum_remaining_lifetime_is_accepted_without_exposing_claims(self):
        with patch.dict(bdd.os.environ, {"BDD_MECHANIC_TOKEN": token(1480), "BDD_CUSTOMER_TOKEN": token(1480)}), \
                patch.object(bdd.time, "time", return_value=1000):
            self.assertEqual(set(bdd.check_token_lifetimes().values()), {480})

    def test_readiness_delay_is_rechecked_before_any_scenario_runs(self):
        bundle = self.bundle()
        output = self.root / "report"
        with patch.object(bdd.time, "time", side_effect=[1000, 1000, 1200]), \
                patch.object(bdd, "check_readiness"), patch.object(bdd.subprocess, "run") as process, \
                redirect_stderr(io.StringIO()):
            self.assertEqual(bdd.run(output, bundle), 1)
        process.assert_not_called()
        evidence = json.loads((output / "revisoes.json").read_text())
        self.assertIn("validade restante", evidence["erro"])

    def test_execution_uses_compiled_dll_with_no_restore_or_build_and_records_preparation(self):
        bundle = self.bundle()
        def execute(command, **kwargs):
            self.assertEqual(command[:2], ["dotnet", "vstest"])
            self.assertEqual(Path(command[2]), bundle / "assembly" / bdd.ASSEMBLY_NAME)
            self.assertIn("--TestCaseFilter:TestCategory=integrated", command)
            self.trx(self.root / "report")
            return subprocess.CompletedProcess(command, 0)
        result, evidence, readiness, process = self.execute(bundle, runner=execute)
        self.assertEqual(result, 0)
        self.assertEqual(evidence["resultado"], "aprovado")
        self.assertEqual(evidence["preparacao"]["run_id"], "123")
        self.assertEqual(set(evidence["validade_restante_segundos"].values()), {600})
        self.assertNotIn(self.env["BDD_MECHANIC_TOKEN"], json.dumps(evidence))
        readiness.assert_called_once()
        process.assert_called_once()

    def test_failed_readiness_stops_before_scenarios(self):
        bundle = self.bundle()
        result, evidence, _, process = self.execute(bundle, readiness=bdd.BddRunError("OS respondeu HTTP 503."))
        self.assertEqual(result, 1)
        self.assertIn("503", evidence["erro"])
        process.assert_not_called()

    def test_incomplete_failed_or_absent_test_results_cannot_pass(self):
        bundle = self.bundle()
        for counts, exit_code in ((None, 0), ((1, 1, 0, 1), 0), ((2, 1, 1, 2), 1),
                                  ((3, 2, 0, 2), 0), ((3, 2, 0, 3), 0)):
            with self.subTest(counts=counts, exit_code=exit_code):
                def execute(command, **kwargs):
                    if counts is not None:
                        self.trx(self.root / "report", *counts)
                    return subprocess.CompletedProcess(command, exit_code)
                result, evidence, _, _ = self.execute(bundle, runner=execute)
                self.assertEqual(result, 1)
                self.assertEqual(evidence["resultado"], "falha")

    def test_changed_checkout_stops_before_hom(self):
        bundle = self.bundle()
        with patch.object(bdd.subprocess, "check_output", return_value="b" * 40):
            result, _, readiness, process = self.execute(bundle)
        self.assertEqual(result, 1)
        readiness.assert_not_called()
        process.assert_not_called()


if __name__ == "__main__":
    unittest.main()
