"""Authorization regressions; AWS and Kubernetes are synthetic, never Hom."""
import base64
from copy import deepcopy
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError

import yaml

import service_access as access


FORBIDDEN = json.loads((Path(__file__).with_name("fixtures") / "service-access-forbidden.json").read_text(encoding="utf-8"))


def context(component="atendimento"):
    return {"OPENAPI_COMPONENT": component, "DEPLOY_ENVIRONMENT": "hom", "GITHUB_REF": "refs/heads/develop",
            "GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_REPOSITORY": f"pknfelps/{access.REPOSITORIES[component]}",
            "NAMESPACE": component, "ECR_REPOSITORY": f"mecanica/{component}",
            "AWS_ROLE_VARIABLE": "COMPOSITOR_AWS_ROLE_ARN" if component == "compositor" else "AWS_ROLE_ARN",
            "ROLE_ARN": f"arn:aws:iam::{access.ACCOUNT}:role/mecanica/pipelines/mecanica-hom-{component}-github",
            "GITHUB_SHA": "a" * 40, "INFRASTRUCTURE_REVISION": "b" * 40,
            "GITHUB_RUN_ID": "123", "GITHUB_RUN_ATTEMPT": "2"}


def caller(component):
    return f"arn:aws:sts::{access.ACCOUNT}:assumed-role/mecanica-hom-{component}-github/service-access-123-2"


def status(code, reason, name, message=""):
    return {"apiVersion": "v1", "kind": "Status", "status": "Failure", "code": code, "reason": reason,
            "details": {"kind": "configmaps", "name": name}, "message": message}


class FakeApi:
    def __init__(self, component):
        self.component = component
        self.calls = []
        self.mutate = lambda method, namespace, name, code, body: (code, body)

    def request(self, method, namespace, name, payload=None):
        self.calls.append((method, namespace, name, payload))
        if method == "GET":
            code, body = 404, status(404, "NotFound", name)
        elif namespace == self.component:
            code, body = 201, deepcopy(payload)
        else:
            body = deepcopy(FORBIDDEN)
            body["message"] = body["message"].replace(caller("atendimento"), caller(self.component)).replace(
                'namespace "os"', f'namespace "{namespace}"')
            code = 403
        return self.mutate(method, namespace, name, code, body)


class ServiceAccessTests(unittest.TestCase):
    def test_all_five_roles_prove_their_namespace_and_all_four_foreign_namespaces(self):
        for component in access.REPOSITORIES:
            with self.subTest(component=component):
                api, report = FakeApi(component), {"checks": []}
                access.prove(api, component, "req-09-02-access-123-2", caller(component), report)
                self.assertEqual(len(api.calls), 7)  # own GET/POST/GET and four foreign POSTs
                self.assertEqual({check["namespace"] for check in report["checks"]}, set(access.REPOSITORIES))
                self.assertTrue(all(check["result"] == "passed" for check in report["checks"]))

    def test_wrong_branch_environment_event_owner_namespace_role_or_revision_are_rejected(self):
        invalid = {"OPENAPI_COMPONENT": "default", "DEPLOY_ENVIRONMENT": "prd", "GITHUB_REF": "refs/heads/main",
                   "GITHUB_EVENT_NAME": "push", "GITHUB_REPOSITORY": "attacker/repository", "NAMESPACE": "os",
                   "ECR_REPOSITORY": "mecanica/os", "AWS_ROLE_VARIABLE": "COMPOSITOR_AWS_ROLE_ARN",
                   "GITHUB_SHA": "develop", "INFRASTRUCTURE_REVISION": "main", "GITHUB_RUN_ID": "../x",
                   "GITHUB_RUN_ATTEMPT": "0"}
        for key, value in invalid.items():
            with self.subTest(key=key):
                data = context()
                data[key] = value
                with self.assertRaises(ValueError):
                    access.selection(data)
        for component in access.REPOSITORIES:
            self.assertEqual(access.selection(context(component)), component)

    def test_bad_selection_performs_no_aws_calls(self):
        data = context()
        data["GITHUB_EVENT_NAME"] = "push"
        with self.assertRaises(ValueError), patch.object(access, "aws_json") as aws:
            access.validate(data, {}, aws=aws)
        aws.assert_not_called()

    def test_unexpected_acceptance_wrong_errors_and_admission_denials_do_not_prove_isolation(self):
        for code, reason, message in ((201, "", ""), (401, "Unauthorized", ""), (404, "NotFound", ""),
                                      (429, "TooManyRequests", ""), (500, "InternalError", ""),
                                      (403, "Forbidden", 'admission webhook "deny" denied the request'),
                                      (403, "Forbidden", 'User "system:anonymous" cannot create resource "configmaps" in API group "" in the namespace "os"')):
            with self.subTest(code=code, reason=reason, message=message):
                api, report = FakeApi("atendimento"), {"checks": []}
                api.mutate = lambda method, ns, name, original_code, body: (
                    (code, status(code, reason, name, message)) if ns == "os" else (original_code, body))
                with self.assertRaisesRegex(ValueError, "negado por autorizacao"):
                    access.prove(api, "atendimento", "req-09-02-access-123-2", caller("atendimento"), report)
                self.assertEqual(report["checks"][-1]["result"], "blocked")

    def test_foreign_status_must_match_resource_name_and_actual_caller(self):
        changes = (
            ("different name", lambda body: body["details"].update(name="other")),
            ("empty name", lambda body: body["details"].update(name="")),
            ("null name", lambda body: body["details"].update(name=None)),
            ("invalid name type", lambda body: body["details"].update(name=[])),
            ("different resource", lambda body: body["details"].update(kind="secrets")),
            ("missing details", lambda body: body.pop("details")),
            ("null details", lambda body: body.update(details=None)),
            ("invalid details type", lambda body: body.update(details=[])),
            ("different caller", lambda body: body.update(message=body["message"].replace(caller("atendimento"), caller("os")))),
            ("different namespace", lambda body: body.update(message=body["message"].replace('namespace "os"', 'namespace "pagamento"'))),
            ("different verb", lambda body: body.update(message=body["message"].replace("cannot create", "cannot get"))),
            ("different group", lambda body: body.update(message=body["message"].replace('API group ""', 'API group "apps"'))),
            ("different resource message", lambda body: body.update(message=body["message"].replace('resource "configmaps"', 'resource "secrets"'))),
            ("missing message", lambda body: body.pop("message")),
            ("null message", lambda body: body.update(message=None)),
            ("invalid message type", lambda body: body.update(message=[])),
            ("different code", lambda body: body.update(code=401)),
            ("different reason", lambda body: body.update(reason="Unauthorized")),
            ("different status", lambda body: body.update(status="Success")),
            ("different kind", lambda body: body.update(kind="ConfigMap")),
            ("different API version", lambda body: body.update(apiVersion="v2")),
        )
        for label, change in changes:
            with self.subTest(response=label):
                api, report = FakeApi("atendimento"), {"checks": []}
                def mutate(method, ns, name, code, body):
                    if ns == "os":
                        change(body)
                    return code, body
                api.mutate = mutate
                with self.assertRaisesRegex(ValueError, "negado por autorizacao"):
                    access.prove(api, "atendimento", "req-09-02-access-123-2", caller("atendimento"), report)
                self.assertEqual(report["checks"][-1]["result"], "blocked")

    def test_collection_forbidden_accepts_a_matching_name_when_supplied(self):
        api, report = FakeApi("atendimento"), {"checks": []}
        def mutate(method, namespace, name, code, body):
            if code == 403:
                body["details"]["name"] = name
            return code, body
        api.mutate = mutate
        access.prove(api, "atendimento", "req-09-02-access-123-2", caller("atendimento"), report)
        self.assertEqual(len(report["checks"]), 5)
        self.assertTrue(all(check["result"] == "passed" for check in report["checks"]))

    def test_unnamed_collection_forbidden_does_not_relax_named_not_found(self):
        name = "req-09-02-access-123-2"
        self.assertNotIn("name", FORBIDDEN["details"])
        self.assertFalse(access.status_is(FORBIDDEN, 403, "Forbidden", name))
        self.assertTrue(access.status_is(FORBIDDEN, 403, "Forbidden", name, allow_missing_name=True))
        not_found = status(404, "NotFound", name)
        not_found["details"].pop("name")
        self.assertFalse(access.status_is(not_found, 404, "NotFound", name))
        self.assertFalse(access.status_is(not_found, 404, "NotFound", name, allow_missing_name=True))

    def test_own_absence_requires_exact_name_before_and_after_dry_run(self):
        for call in (1, 3):
            for supplied in (None, "", "other", "missing"):
                with self.subTest(call=call, name=supplied):
                    api, report = FakeApi("atendimento"), {"checks": []}
                    def mutate(method, namespace, name, code, body):
                        if len(api.calls) == call:
                            if supplied == "missing":
                                body["details"].pop("name")
                            else:
                                body["details"]["name"] = supplied
                        return code, body
                    api.mutate = mutate
                    with self.assertRaisesRegex(ValueError, "ausencia do ConfigMap"):
                        access.prove(api, "atendimento", "req-09-02-access-123-2", caller("atendimento"), report)
                    self.assertEqual(len(api.calls), call)
                    self.assertFalse(report["checks"])

    def test_own_dry_run_success_still_requires_exact_object(self):
        changes = (
            lambda body: body["metadata"].update(name="other"),
            lambda body: body["metadata"].pop("name"),
            lambda body: body["metadata"].update(namespace="os"),
            lambda body: body["metadata"].pop("namespace"),
            lambda body: body.update(data={"purpose": "different"}),
            lambda body: body.update(kind="Status"),
            lambda body: body.update(apiVersion="v2"),
        )
        for index, change in enumerate(changes):
            with self.subTest(response=index):
                api, report = FakeApi("atendimento"), {"checks": []}
                def mutate(method, namespace, name, code, body):
                    if len(api.calls) == 2:
                        change(body)
                    return code, body
                api.mutate = mutate
                with self.assertRaisesRegex(ValueError, "dry-run nao foi aceita"):
                    access.prove(api, "atendimento", "req-09-02-access-123-2", caller("atendimento"), report)
                self.assertEqual(len(api.calls), 2)
                self.assertFalse(report["checks"])

    def test_unstructured_foreign_response_never_proves_isolation(self):
        for body in (None, [], "Forbidden", 403):
            with self.subTest(body=body):
                api, report = FakeApi("atendimento"), {"checks": []}
                api.mutate = lambda method, namespace, name, code, original: (403, body) if namespace == "os" else (code, original)
                with self.assertRaisesRegex(ValueError, "negado por autorizacao"):
                    access.prove(api, "atendimento", "req-09-02-access-123-2", caller("atendimento"), report)
                self.assertEqual(report["checks"][-1]["result"], "blocked")

    def test_transport_decodes_collection_forbidden_http_error(self):
        api = access.Kubernetes.__new__(access.Kubernetes)
        api.endpoint, api.token = "https://cluster.example", "k8s-aws-v1.synthetic"
        class Opener:
            def open(self, request, timeout):
                raise HTTPError(request.full_url, 403, "Forbidden", {}, io.BytesIO(json.dumps(FORBIDDEN).encode()))
        api.opener = Opener()
        code, body = api.request("POST", "os", "req-09-02-access-123-2", access.configmap("os", "req-09-02-access-123-2"))
        self.assertEqual((code, body), (403, FORBIDDEN))

    def test_own_denial_absence_errors_or_persistence_block_the_test(self):
        for failing_call in (1, 2, 3):
            api = FakeApi("atendimento")
            api.mutate = lambda method, ns, name, code, body: (500, {}) if len(api.calls) == failing_call else (code, body)
            with self.assertRaises(ValueError):
                access.prove(api, "atendimento", "req-09-02-access-123-2", caller("atendimento"), {"checks": []})
            self.assertEqual(len(api.calls), failing_call)

    def test_identity_and_cluster_boundaries_before_any_kubernetes_request(self):
        for invalid in ("none", "role", "account", "configuredRole", "clusterArn", "clusterState", "token"):
            with self.subTest(invalid=invalid):
                data, api, report = context(), FakeApi("atendimento"), {"checks": []}
                if invalid == "configuredRole":
                    data["ROLE_ARN"] = "arn:aws:iam::000000000000:role/admin"
                calls = []
                def aws(*args):
                    calls.append(args)
                    if args[:2] == ("sts", "get-caller-identity"):
                        return {"Account": "000000000000" if invalid == "account" else access.ACCOUNT,
                                "Arn": caller("os" if invalid == "role" else "atendimento")}
                    if args[:2] == ("eks", "describe-cluster"):
                        return {"cluster": {"arn": "bad" if invalid == "clusterArn" else f"arn:aws:eks:{access.REGION}:{access.ACCOUNT}:cluster/mecanica-hom-eks",
                                "status": "DELETING" if invalid == "clusterState" else "ACTIVE", "endpoint": "https://cluster.example",
                                "certificateAuthority": {"data": base64.b64encode(b"public CA").decode()}}}
                    self.assertEqual(args, ("eks", "get-token", "--cluster-name", "mecanica-hom-eks"))
                    return {"status": {"token": "invalid" if invalid == "token" else "k8s-aws-v1.synthetic"}}
                if invalid == "none":
                    access.validate(data, report, aws=aws, client=lambda *_: api)
                    self.assertEqual(len(api.calls), 7)
                    self.assertNotIn("synthetic", json.dumps(report))
                else:
                    with self.assertRaises(ValueError):
                        access.validate(data, report, aws=aws, client=lambda *_: api)
                    self.assertFalse(api.calls)
                if invalid == "configuredRole":
                    self.assertFalse(calls)

    def test_transport_has_no_persisting_operation_or_redirect_or_insecure_tls(self):
        api = access.Kubernetes.__new__(access.Kubernetes)
        api.endpoint, api.token = "https://cluster.example", "k8s-aws-v1.synthetic"
        class Response(io.BytesIO):
            code = 201
        class Opener:
            def open(self, request, timeout):
                self.request, self.timeout = request, timeout
                return Response(b'{"kind":"ConfigMap"}')
        api.opener = Opener()
        api.request("POST", "atendimento", "req-09-02-access-123-2", access.configmap("atendimento", "req-09-02-access-123-2"))
        self.assertEqual(api.opener.request.full_url, "https://cluster.example/api/v1/namespaces/atendimento/configmaps?dryRun=All&fieldValidation=Strict")
        self.assertEqual(api.opener.request.get_header("Authorization"), "Bearer k8s-aws-v1.synthetic")
        self.assertEqual(api.opener.timeout, 20)
        for method, ns, name in (("DELETE", "atendimento", "req-09-02-access-123-2"), ("POST", "default", "req-09-02-access-123-2"),
                                 ("GET", "atendimento", "../secret")):
            with self.assertRaises(ValueError):
                api.request(method, ns, name)
        with self.assertRaises(ValueError):
            api.request("POST", "atendimento", "req-09-02-access-123-2", {})
        self.assertIsNone(access.NoRedirect().redirect_request(None, None, 302, "", {}, "https://attacker.example"))
        for endpoint in ("http://cluster.example", "https://user:pass@cluster.example", "https://cluster.example/path", "https://cluster.example?query=1"):
            with self.assertRaises(ValueError):
                access.Kubernetes(endpoint, "unused", "unused")
        with patch.object(access.ssl, "create_default_context") as tls, patch.object(access, "build_opener") as opener:
            access.Kubernetes("https://cluster.example", "public-ca.crt", "unused")
            tls.assert_called_once_with(cafile="public-ca.crt")
            self.assertTrue(any(isinstance(item, access.NoRedirect) for item in opener.call_args.args))
            self.assertTrue(any(isinstance(item, access.ProxyHandler) and item.proxies == {} for item in opener.call_args.args))

    def test_cli_failure_still_records_sanitized_partial_evidence(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "report.json"
            def fail(_context, report):
                report["checks"].append({"namespace": "atendimento", "expected": "allowed", "httpStatus": 201, "result": "passed"})
                raise URLError("SECRET_TOKEN_MUST_NOT_APPEAR")
            with patch.dict(os.environ, context(), clear=True), patch.object(access, "validate", side_effect=fail), \
                    patch.object(access.sys, "argv", ["service_access.py", "run", "--report", str(path)]), patch("sys.stdout", io.StringIO()):
                self.assertEqual(access.main(), 1)
            raw = path.read_text(encoding="utf-8")
            self.assertNotIn("SECRET_TOKEN", raw)
            result = json.loads(raw)
            self.assertEqual(result["result"], "blocked")
            self.assertEqual(len(result["checks"]), 1)
            self.assertEqual(result["serviceRevision"], "a" * 40)


class AccessWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.workflow = yaml.load((Path(__file__).resolve().parents[1] / ".github/workflows/reusable-service-deploy.yml").read_text(encoding="utf-8"), Loader=yaml.BaseLoader)

    def test_dispatch_guard_rejects_unsafe_mode_combinations_before_authentication(self):
        script = self.workflow["jobs"]["request"]["steps"][0]["run"]
        bash = shutil.which("bash")
        if os.name == "nt":
            bash = "C:/Program Files/Git/bin/bash.exe"
        self.assertTrue(bash and Path(bash).is_file(), "Bash is required for workflow guard tests.")
        for operation, environment, branch, event, allowed in (
                ("deploy", "hom", "develop", "push", True), ("deploy", "hom", "develop", "workflow_dispatch", True),
                ("deploy", "prd", "main", "workflow_dispatch", True), ("deploy", "prd", "main", "push", True),
                ("validate-access", "hom", "develop", "workflow_dispatch", True),
                ("validate-access", "hom", "develop", "push", False), ("validate-access", "prd", "main", "workflow_dispatch", False),
                ("validate-access", "hom", "feature/x", "workflow_dispatch", False), ("unknown", "hom", "develop", "workflow_dispatch", False),
                ("deploy", "hom", "main", "workflow_dispatch", False), ("deploy", "hom", "develop", "pull_request", False)):
            with self.subTest(operation=operation, environment=environment, branch=branch, event=event):
                data = dict(os.environ, REQUESTED_OPERATION=operation, DEPLOY_ENVIRONMENT=environment,
                            GITHUB_REF=f"refs/heads/{branch}", GITHUB_EVENT_NAME=event)
                result = subprocess.run([bash, "-c", script], env=data, capture_output=True, text=True, timeout=10)
                self.assertEqual(result.returncode == 0, allowed, result.stderr + result.stdout)

    def test_validation_is_a_separate_job_and_deploy_keeps_its_ci_dependency(self):
        jobs = self.workflow["jobs"]
        self.assertEqual(jobs["evidence"]["if"], "contains(fromJSON('[\"deploy\",\"provision-resources\"]'), inputs.operation)")
        self.assertEqual(jobs["evidence"]["needs"], "request")
        self.assertEqual(jobs["deploy"]["needs"], "evidence")
        self.assertEqual(jobs["access"]["needs"], "request")
        self.assertEqual(jobs["access"]["if"], "inputs.operation == 'validate-access'")
        self.assertEqual(self.workflow["on"]["workflow_call"]["inputs"]["operation"]["default"], "deploy")
        steps = jobs["access"]["steps"]
        self.assertIn("always()", steps[-1]["if"])
        self.assertIn("job.workflow_sha", steps[0]["with"]["ref"])
        self.assertEqual(jobs["access"]["permissions"], {"contents": "read", "id-token": "write"})
        runs = "\n".join(step.get("run", "") for step in steps)
        self.assertNotIn("service_deploy.py", runs)
        self.assertNotIn("environment_lock.py", runs)
        self.assertNotIn("service_database.py", runs)
        self.assertNotIn("kubectl", runs)


if __name__ == "__main__":
    unittest.main()
