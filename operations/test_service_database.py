import contextlib
import io
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from service_database import connection_values, get_credentials, initialize, job_spec


def credentials(role, database="mecanica_os"):
    return {
        "engine": "postgres", "host": "rds.example", "port": 5432,
        "dbname": database, "username": f"{database}_{role}", "password": f"test-{role}",
    }


class ServiceDatabaseTests(unittest.TestCase):
    def test_uses_only_the_owners_two_secrets(self):
        with patch("service_database.invoke", side_effect=[
            json.dumps(credentials("init")), json.dumps(credentials("app")),
        ]) as aws:
            result = get_credentials("hom", "os")

        self.assertEqual([
            "/mecanica/hom/database/os-init",
            "/mecanica/hom/database/os",
        ], [call.args[0][4] for call in aws.call_args_list])
        self.assertEqual("mecanica_os_init", result["INIT_USER"])
        self.assertEqual("mecanica_os_app", result["APP_USER"])

    def test_rejects_an_unrelated_database_role(self):
        with self.assertRaises(ValueError):
            connection_values("os", credentials("init"), credentials("app", "mecanica_atendimento"))

    def test_job_is_suspended_until_its_inputs_exist(self):
        manifest = job_spec("os", "commit", "checksum")
        self.assertEqual("os", manifest["metadata"]["namespace"])
        self.assertTrue(manifest["spec"]["suspend"])
        pod = manifest["spec"]["template"]["spec"]
        self.assertFalse(pod["automountServiceAccountToken"])
        self.assertEqual("postgresql-init", pod["containers"][0]["envFrom"][0]["secretRef"]["name"])

    def test_removes_temporary_inputs_even_when_database_job_fails(self):
        def kubectl(command, manifest=None):
            if manifest and manifest["kind"] == "Job":
                return '{"metadata":{"uid":"job-uid"}}'
            if command[3:5] == ["get", "job/postgresql-init"]:
                return '{"status":{"conditions":[{"type":"Failed","status":"True"}]}}'
            return ""

        with (
            patch("service_database.schema_payload", return_value=({"Init.sql": "SELECT 1;"}, "checksum")),
            patch("service_database.get_credentials", return_value={"APP_PASSWORD": "test"}),
            patch("service_database.initialization_target", return_value="d" * 64),
            patch("service_database.invoke", side_effect=kubectl) as kube,
            contextlib.redirect_stdout(io.StringIO()),
            self.assertRaisesRegex(ValueError, "Job PostgreSQL falhou"),
        ):
            initialize("hom", "os", Path("."), "commit")

        for manifest in (call.args[1] for call in kube.call_args_list if call.args[1]):
            if manifest["kind"] in ("ConfigMap", "Secret"):
                self.assertEqual("job-uid", manifest["metadata"]["ownerReferences"][0]["uid"])
        self.assertEqual(
            ["kubectl", "-n", "os", "delete", "secret/postgresql-init", "configmap/postgresql-init", "--ignore-not-found"],
            kube.call_args.args[0],
        )


    def test_successful_job_receipt_is_published_before_cleanup_without_credentials(self):
        from test_readiness import job
        calls = []
        def invoke(command, manifest=None):
            calls.append((command, manifest))
            if manifest and manifest["kind"] == "Job":
                return '{"metadata":{"uid":"job-uid"}}'
            if command[3:5] == ["get", "job/postgresql-init"]:
                return json.dumps(job())
            return ""
        with patch("service_database.schema_payload", return_value=({"Init.sql": "SELECT 1;"}, "c" * 64)), \
                patch("service_database.get_credentials", return_value={"APP_PASSWORD": "DO_NOT_COPY"}), \
                patch("service_database.initialization_target", return_value="d" * 64), \
                patch("service_database.invoke", side_effect=invoke), contextlib.redirect_stdout(io.StringIO()), \
                patch.dict("os.environ", {"RUNNER_TEMP": ""}):
            initialize("hom", "os", Path("."), "a" * 40)
        index, receipt = next((i, manifest) for i, (_, manifest) in enumerate(calls)
                              if manifest and manifest["kind"] == "ConfigMap" and manifest["metadata"]["name"] == "schema-readiness")
        value = json.loads(receipt["data"]["receipt.json"])
        self.assertTrue(value["jobComplete"] and value["schemaAndSeedVerified"] and value["applicationAccessVerified"])
        self.assertEqual(value["initializationTargetSha256"], "d" * 64)
        self.assertNotIn("DO_NOT_COPY", json.dumps(value))
        self.assertLess(index, len(calls) - 2)
