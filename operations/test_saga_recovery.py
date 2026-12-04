from contextlib import redirect_stdout
from io import StringIO
import json
import os
import unittest
from unittest.mock import patch

from saga_recovery import RecoveryError, Request, build_job, main, run_job

MESSAGE_ID = "068c77e3-3564-4fa7-83ff-dce75ee93c1f"
OPERATION_ID = "2baac3bb-27b9-40ce-8bd0-69fe0ca00011"
CONFIG = {
    "TARGET_ENVIRONMENT": "hom", "TARGET_SERVICE": "os", "RECOVERY_ACTION": "resume-outbox",
    "RECOVERY_IDENTIFIER": MESSAGE_ID, "GITHUB_REF": "refs/heads/develop",
    "GITHUB_ACTOR": "test-operator", "GITHUB_TRIGGERING_ACTOR": "test-operator",
    "GITHUB_ACTOR_ID": "12345", "GITHUB_RUN_ID": "42", "GITHUB_RUN_ATTEMPT": "2",
}


def deployment(service="os"):
    return {
        "metadata": {"name": service},
        "spec": {"template": {"metadata": {"labels": {"traffic": service}}, "spec": {
            "serviceAccountName": service,
            "volumes": [{"name": "ca", "configMap": {"name": "ca"}}],
            "containers": [{
                "name": service, "image": "registry.test/fixture:commit",
                "envFrom": [{"secretRef": {"name": "runtime"}}],
                "volumeMounts": [{"name": "ca", "mountPath": "/ca", "readOnly": True}],
                "args": ["--listen"],
                "readinessProbe": {},
                "ports": [{"containerPort": 8080}],
            }, {"name": "sidecar", "image": "registry.test/sidecar:commit"}],
        }}},
    }


class RecoveryTests(unittest.TestCase):
    def test_rejects_invalid_scope_and_tainted_arguments(self):
        for change in (
            {"GITHUB_REF": "refs/heads/feature/example"},
            {"TARGET_ENVIRONMENT": "prd"},
            {"TARGET_SERVICE": "default"},
            {"GITHUB_TRIGGERING_ACTOR": "someone-else"},
            {"RECOVERY_ACTION": "exec"},
            {"RECOVERY_IDENTIFIER": "$(unexpected)"},
            {"RECOVERY_IDENTIFIER": "00000000-0000-0000-0000-000000000000"},
            {"RECOVERY_OPERATION_ID": OPERATION_ID},
            {"RECOVERY_ACTION": "resume-notification", "RECOVERY_IDENTIFIER": "mercado-pago:event:123"},
            {"TARGET_SERVICE": "pagamento", "RECOVERY_ACTION": "resume-notification",
             "RECOVERY_IDENTIFIER": "outbox#unrelated"},
        ):
            with self.subTest(change=change), self.assertRaises(RecoveryError):
                Request.from_environment(CONFIG | change)

    def test_recovers_both_supported_event_key_shapes(self):
        for key in ("mercado-pago:event:123", "mercado-pago:order:ORD-123:order.updated:42"):
            request = Request.from_environment(CONFIG | {
                "TARGET_SERVICE": "pagamento", "RECOVERY_ACTION": "resume-notification",
                "RECOVERY_IDENTIFIER": key,
            })
            self.assertEqual(request.command_args(), ["--resume-notification", key])

    def test_dispatches_quote_compensation_only_for_payment_and_both_uuids(self):
        config = CONFIG | {
            "TARGET_SERVICE": "pagamento", "RECOVERY_ACTION": "compensate-quote",
            "RECOVERY_OPERATION_ID": OPERATION_ID,
        }
        request = Request.from_environment(config)
        call = unittest.mock.Mock(side_effect=[
            deployment("pagamento"),
            {"metadata": {"uid": "quote-job"}},
            {"metadata": {"uid": "quote-job"}, "status": {
                "conditions": [{"status": "True", "type": "Complete"}],
            }},
        ])
        audit = request.audit()
        self.assertEqual(run_job(request, audit, kube=call), 0)
        args, kwargs = call.call_args_list[1]
        self.assertEqual(args, ("pagamento", "create", "-f", "-"))
        pod = kwargs["body"]["spec"]["template"]["spec"]
        self.assertEqual(pod["serviceAccountName"], "pagamento")
        self.assertEqual(pod["containers"][0]["args"], ["--compensate-quote", MESSAGE_ID, OPERATION_ID])
        self.assertEqual(audit["identifier"], MESSAGE_ID)
        self.assertEqual(audit["operation_id"], OPERATION_ID)
        self.assertEqual(audit["result"], "Complete")

        for invalid in (
            {"TARGET_SERVICE": "os"},
            {"TARGET_SERVICE": "catalogo-estoque"},
            {"RECOVERY_IDENTIFIER": "00000000-0000-0000-0000-000000000000"},
            {"RECOVERY_OPERATION_ID": ""},
            {"RECOVERY_OPERATION_ID": "00000000-0000-0000-0000-000000000000"},
            {"GITHUB_TRIGGERING_ACTOR": "someone-else"},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(RecoveryError):
                Request.from_environment(config | invalid)

    def test_dispatches_charge_operations_only_for_payment_and_a_charge_uuid(self):
        for action in ("cancel-charge", "replace-charge", "refund-charge"):
            with self.subTest(action=action):
                config = CONFIG | {"TARGET_SERVICE": "pagamento", "RECOVERY_ACTION": action}
                request = Request.from_environment(config)
                call = unittest.mock.Mock(side_effect=[
                    deployment("pagamento"),
                    {"metadata": {"uid": "charge-job"}},
                    {"metadata": {"uid": "charge-job"}, "status": {
                        "conditions": [{"status": "True", "type": "Complete"}],
                    }},
                ])
                self.assertEqual(run_job(request, request.audit(), kube=call), 0)
                args, kwargs = call.call_args_list[1]
                self.assertEqual(args, ("pagamento", "create", "-f", "-"))
                pod = kwargs["body"]["spec"]["template"]["spec"]
                self.assertEqual(pod["serviceAccountName"], "pagamento")
                self.assertEqual(pod["containers"][0]["args"], [f"--{action}", MESSAGE_ID])
                for invalid in (
                    {"TARGET_SERVICE": "os"},
                    {"TARGET_SERVICE": "catalogo-estoque"},
                    {"RECOVERY_IDENTIFIER": "00000000-0000-0000-0000-000000000000"},
                    {"RECOVERY_OPERATION_ID": OPERATION_ID},
                ):
                    with self.subTest(invalid=invalid), self.assertRaises(RecoveryError):
                        Request.from_environment(config | invalid)

    def test_job_inherits_app_credentials_and_carries_only_fixed_args(self):
        request = Request.from_environment(CONFIG)
        source = deployment()
        manifest = build_job(request, source)
        pod = manifest["spec"]["template"]
        container, = pod["spec"]["containers"]
        self.assertEqual(container["image"], "registry.test/fixture:commit")
        self.assertEqual(container["args"], ["--resume-outbox", MESSAGE_ID])
        self.assertEqual(container["envFrom"], source["spec"]["template"]["spec"]["containers"][0]["envFrom"])
        self.assertEqual(pod["spec"]["serviceAccountName"], "os")
        self.assertEqual(pod["spec"]["restartPolicy"], "Never")
        self.assertEqual(manifest["spec"]["backoffLimit"], 0)
        self.assertNotIn("readinessProbe", container)
        self.assertNotIn("ports", container)
        self.assertNotIn("traffic", pod["metadata"]["labels"])
        self.assertEqual(json.loads(manifest["metadata"]["annotations"]["mecanica.dev/recovery"])["actor_id"], "12345")

    def test_job_preserves_dll_when_the_deployment_defines_dotnet_command(self):
        request = Request.from_environment(CONFIG)
        source = deployment()
        app = source["spec"]["template"]["spec"]["containers"][0]
        app["command"] = ["dotnet"]
        app["args"] = ["OS.dll", "--listen"]
        job = build_job(request, source)
        self.assertEqual(job["spec"]["template"]["spec"]["containers"][0]["args"], ["OS.dll", "--resume-outbox", MESSAGE_ID])

    def test_wrong_service_account_cannot_be_used(self):
        request = Request.from_environment(CONFIG)
        source = deployment()
        source["spec"]["template"]["spec"]["serviceAccountName"] = "default"
        with self.assertRaises(RecoveryError):
            build_job(request, source)

    def test_cli_audits_success_and_failure_with_job_uid(self):
        for terminal, status in (("Complete", 0), ("Failed", 1)):
            with self.subTest(terminal=terminal):
                call = unittest.mock.Mock(side_effect=[
                    deployment(),
                    {"metadata": {"uid": "job-uid"}},
                    {"metadata": {"uid": "job-uid"}, "status": {
                        "conditions": [{"status": "True", "type": terminal, "reason": "JobResult"}],
                    }},
                ])
                output = StringIO()
                with patch.dict(os.environ, CONFIG, clear=True), patch("sys.argv", ["saga_recovery.py", "run"]), (
                    patch("saga_recovery.run_job", side_effect=lambda request, audit: run_job(request, audit, kube=call))
                ), redirect_stdout(output):
                    self.assertEqual(main(), status)
                audit = json.loads(output.getvalue())
                self.assertEqual(audit["job_uid"], "job-uid")
                self.assertEqual(audit["result"], terminal)
                self.assertEqual(audit["identifier"], MESSAGE_ID)
                self.assertEqual(audit["requested_by"], "test-operator")
                self.assertEqual(call.call_args_list[1].args, ("os", "create", "-f", "-"))
                print(output.getvalue().strip())

    def test_job_timeout_and_replacement_are_not_reported_as_success(self):
        request = Request.from_environment(CONFIG)
        created = {"metadata": {"uid": "first"}}
        audit = request.audit()
        with self.assertRaises(RecoveryError):
            run_job(request, audit, kube=unittest.mock.Mock(side_effect=[
                deployment(), created, {"metadata": {"uid": "other"}},
            ]))
        self.assertEqual(run_job(request, audit, kube=unittest.mock.Mock(side_effect=[deployment(), created]),
                                 monotonic=unittest.mock.Mock(side_effect=[0, 211])), 1)
        self.assertEqual(audit["result"], "Timeout")


if __name__ == "__main__":
    unittest.main()
