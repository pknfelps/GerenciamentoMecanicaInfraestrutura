"""Local readiness regressions: synthetic AWS/Kubernetes observations only."""
from copy import deepcopy
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import yaml

from environment_removal import Commands, QueryError
import readiness as ready
from service_deploy import SOURCE_REVISION, DEPLOYMENT_REVISION


def plan():
    services = {name: {"revision": "a" * 40, "image": f"{ready.ACCOUNT}.dkr.ecr.{ready.REGION}.amazonaws.com/mecanica/{name}@sha256:" + "b" * 64,
                       **({"schemaSha256": "c" * 64} if name in ready.POSTGRES else {})} for name in ready.COMPONENTS}
    return {"schemaVersion": 1, "environment": "hom", "base": {"revision": "d" * 40, "kubernetesVersion": "1.36"},
            "database": {"revision": "e" * 40}, "services": services,
            "functions": {"auth": {"revision": "f" * 40, "version": "2", "authorizerVersion": "3"},
                          "email": {"revision": "1" * 40, "version": "4"}},
            "gateway": {"apiId": "api123", "deploymentId": "dep123", "vpcLinkId": "link123"},
            "componentRevisions": {"auth": "f" * 40, **{name: obj["revision"] for name, obj in services.items()}}}


def cm(namespace, name, evidence):
    return {"kind": "ConfigMap", "metadata": {"name": name, "namespace": namespace}, "data": {"receipt.json": json.dumps(evidence)}}


def job(namespace="os", revision="a" * 40):
    return {"kind": "Job", "metadata": {"uid": "job-uid", "namespace": namespace,
            "annotations": {"mecanica/source-sha": revision, "mecanica/schema-sha256": "c" * 64}},
            "spec": {"suspend": False, "completions": 1}, "status": {"succeeded": 1, "completionTime": "2026-12-27T19:00:00Z",
            "conditions": [{"type": "Complete", "status": "True"}]}}


def deployment(component, expected=None):
    spec = {"containers": [{"name": component, "image": expected["image"] if expected else "fixture"}]}
    annotations = {SOURCE_REVISION: expected["revision"]} if expected else {}
    obj = {"kind": "Deployment", "metadata": {"uid": component + "-dep", "generation": 1, "annotations": {DEPLOYMENT_REVISION: "1"}},
           "spec": {"replicas": 1, "template": {"metadata": {"annotations": annotations}, "spec": spec}},
           "status": {"observedGeneration": 1, "updatedReplicas": 1, "availableReplicas": 1}}
    return obj


class Fixture:
    def __init__(self):
        self.plan = plan()
        self.calls = []
        self.changed = lambda key, value: value
        self.map = json.loads((ready.ROOT / "config/sqs-queues.json").read_text(encoding="utf-8"))
        self.target = {"instanceId": "db-resource", "operationalVersion": "2.1.0", "identityVersion": "1.0.0",
                       "operationalSha256": "2" * 64, "identitySha256": "3" * 64,
                       "serviceDatabases": {name: "mecanica_" + name.replace("-", "_") for name in ready.POSTGRES}}

    def aws(self, *args):
        self.calls.append(args)
        service, operation = args[:2]
        if (service, operation) == ("eks", "describe-cluster"):
            value = {"cluster": {"status": "ACTIVE", "version": "1.36", "arn": f"arn:aws:eks:{ready.REGION}:{ready.ACCOUNT}:cluster/mecanica-hom-eks"}}
        elif (service, operation) == ("eks", "describe-nodegroup"):
            value = {"nodegroup": {"status": "ACTIVE", "clusterName": "mecanica-hom-eks", "nodegroupName": "mecanica-hom-eks-nodes",
                                   "version": "1.36", "scalingConfig": {"desiredSize": 1}, "health": {"issues": []}}}
        elif (service, operation) == ("eks", "describe-addon"):
            value = {"addon": {"status": "ACTIVE", "addonName": args[-1], "health": {"issues": []}}}
        elif (service, operation) == ("ssm", "get-parameter"):
            name = args[args.index("--name") + 1]
            body = (self.target if name.endswith("initialization-target") else
                    {**self.target, "commit": "e" * 40} if name.endswith("initialized") else
                    {name: f"contracts/{name}/{sha}/openapi.json" for name, sha in self.plan["componentRevisions"].items()})
            value = {"Parameter": {"Name": name, "Type": "String", "Value": json.dumps(body)}}
        elif service == "rds":
            value = {"DBInstances": [{"DBInstanceStatus": "available", "DBInstanceIdentifier": "mecanica-hom-postgres", "DbiResourceId": "db-resource",
                                      "DBInstanceArn": f"arn:aws:rds:{ready.REGION}:{ready.ACCOUNT}:db:mecanica-hom-postgres"}]}
        elif service == "sqs":
            if operation == "get-queue-url":
                value = {"QueueUrl": f"https://sqs.{ready.REGION}.amazonaws.com/{ready.ACCOUNT}/{args[3]}"}
            else:
                name = args[3].rsplit("/", 1)[1]
                attrs = {"QueueArn": f"arn:aws:sqs:{ready.REGION}:{ready.ACCOUNT}:{name}", "SqsManagedSseEnabled": "true", "FifoQueue": "false"}
                if name.endswith("-dlq"):
                    attrs.update(MessageRetentionPeriod="1209600", RedriveAllowPolicy=json.dumps({"redrivePermission": "byQueue", "sourceQueueArns": [attrs["QueueArn"][:-4]]}))
                else:
                    attrs.update(VisibilityTimeout="60", ReceiveMessageWaitTimeSeconds="20", MessageRetentionPeriod="345600",
                                 RedrivePolicy=json.dumps({"deadLetterTargetArn": attrs["QueueArn"] + "-dlq", "maxReceiveCount": "5"}))
                value = {"Attributes": attrs}
        elif service == "dynamodb":
            name = args[-1]
            suffix = name.removeprefix("mecanica-hom-pagamento-")
            value = {"Table": {"TableName": name, "TableStatus": "ACTIVE", "TableArn": f"arn:aws:dynamodb:{ready.REGION}:{ready.ACCOUNT}:table/{name}",
                               "GlobalSecondaryIndexes": [{"IndexName": index, "IndexStatus": "ACTIVE", "Backfilling": False} for index in ready.TABLES[suffix]]}}
        elif service == "cloudformation":
            component = args[-1].rsplit("-", 1)[1]
            selected = self.plan["functions"][component]
            value = {"Stacks": [{"StackName": args[-1], "StackStatus": "UPDATE_COMPLETE", "Parameters": [{"ParameterKey": "ArtifactCommit", "ParameterValue": selected["revision"]}],
                                   "Outputs": [{"OutputKey": "FunctionVersion", "OutputValue": selected["version"]}, {"OutputKey": "AuthorizerVersion", "OutputValue": "3"}]}]}
        elif service == "lambda":
            name = args[3]
            version = "3" if name.endswith("jwt-authorizer") else self.plan["functions"][name.rsplit("-", 1)[1]]["version"]
            arn = f"arn:aws:lambda:{ready.REGION}:{ready.ACCOUNT}:function:{name}"
            value = ({"AliasArn": arn + ":live", "FunctionVersion": version} if operation == "get-alias" else
                     {"FunctionArn": arn + ":" + version, "Version": version, "State": "Active", "LastUpdateStatus": "Successful", "Environment": {"Variables": {"UNRELATED_SECRET": "DO_NOT_COPY"}}})
        elif service == "apigatewayv2":
            value = {"VpcLinkId": "link123", "VpcLinkStatus": "AVAILABLE"}
        elif operation == "get-rest-api":
            value = {"id": "api123", "name": "mecanica-hom-gateway", "tags": {"Environment": "hom"}}
        elif operation == "get-stage":
            value = {"stageName": "hom", "deploymentId": "dep123", "variables": {"vpcLinkId": "link123"}}
        elif operation == "get-deployment":
            mapping = json.loads((ready.ROOT / "config/public-routes.json").read_text(encoding="utf-8"))
            summary = {}
            for component, obj in mapping.items():
                for route, roles in obj["routes"].items():
                    verb, path = route.split(" ", 1)
                    if component != "auth":
                        path = "/".join(f"{{path{index}}}" if segment.startswith("{") else segment for index, segment in enumerate(path.split("/")))
                    summary.setdefault(path, {})[verb] = {"authorizationType": "CUSTOM" if roles else "NONE"}
            value = {"id": "dep123", "apiSummary": summary}
        else:
            raise AssertionError(args)
        return self.changed(args, deepcopy(value))

    def kube(self, namespace, kind, name=None):
        self.calls.append((namespace, kind, name))
        if kind == "serviceaccount":
            obj = {"kind": "ServiceAccount", "metadata": {"name": "default", "namespace": namespace}}
        elif kind == "configmap":
            if name == "platform-readiness":
                obj = cm(namespace, name, {"schemaVersion": 1, "sourceRevision": "d" * 40, "environment": "hom"})
            elif name == "database-readiness":
                obj = cm(namespace, name, ready.platform_receipt(job("database-init", "e" * 40), self.target, "e" * 40, "hom"))
            else:
                evidence = ready.completed_job(job(namespace), "a" * 40, "c" * 64, namespace)
                evidence.update(environment="hom", component=namespace, schemaAndSeedVerified=True, applicationAccessVerified=True)
                evidence['initializationTargetSha256'] = hashlib.sha256(json.dumps(self.target, sort_keys=True).encode()).hexdigest()
                obj = cm(namespace, name, evidence)
        elif kind == "deployment":
            obj = deployment(name, self.plan["services"].get(name))
        elif kind == "replicasets":
            obj = {"items": [{"metadata": {"uid": namespace + "-rs", "annotations": {DEPLOYMENT_REVISION: "1"}, "ownerReferences": [{"uid": namespace + "-dep", "controller": True}]}}]}
        elif kind == "pods":
            template = deployment(namespace, self.plan["services"][namespace])["spec"]["template"]
            template["metadata"].update(name=namespace + "-pod", ownerReferences=[{"uid": namespace + "-rs", "controller": True}])
            template["status"] = {"conditions": [{"type": "Ready", "status": "True"}], "containerStatuses": [{"name": namespace, "ready": True, "imageID": "containerd://sha256:" + "b" * 64}]}
            obj = {"items": [template]}
        else:
            raise AssertionError((namespace, kind, name))
        return self.changed((namespace, kind, name), deepcopy(obj))

    def checker(self, stage="public-entry"):
        check = ready.Readiness(self.plan, self, "unused", stage)
        check.kube = self.kube
        return check


class ReadinessTests(unittest.TestCase):
    def test_all_stages_pass_with_selected_revisions_and_do_not_copy_unrelated_secrets(self):
        fixture = Fixture()
        result = fixture.checker().run()
        self.assertEqual(result["result"], "ready")
        self.assertGreater(len(result["checks"]), 30)
        self.assertNotIn("DO_NOT_COPY", json.dumps(result))
        self.assertTrue(all(call[1].startswith(("describe-", "get-")) or call[1] in ("configmap", "serviceaccount", "deployment", "replicasets", "pods") for call in fixture.calls))

    def test_stages_do_not_consult_later_dependencies(self):
        for stage, forbidden in (("base", {"rds", "sqs", "dynamodb", "lambda", "apigateway"}), ("data", {"lambda", "apigateway"}), ("applications", {"apigateway"})):
            fixture = Fixture()
            self.assertEqual(fixture.checker(stage).run()["result"], "ready")
            self.assertFalse(any(call[0] in forbidden for call in fixture.calls))

    def test_base_not_ready_stops_before_data(self):
        for state in ("CREATING", "DELETING", "FAILED"):
            fixture = Fixture()
            fixture.changed = lambda key, obj: {"cluster": {**obj["cluster"], "status": state}} if key[:2] == ("eks", "describe-cluster") else obj
            result = fixture.checker().run()
            self.assertEqual(result["blockedAt"], "base")
            self.assertFalse(any(call[0] == "rds" for call in fixture.calls))

    def test_job_incomplete_failed_suspended_or_wrong_revision_cannot_issue_receipt(self):
        changes = [lambda obj: obj["status"].update(succeeded=0), lambda obj: obj["status"].pop("conditions"),
                   lambda obj: obj["status"]["conditions"].append({"type": "Failed", "status": "True"}),
                   lambda obj: obj["spec"].update(suspend=True), lambda obj: obj["metadata"]["annotations"].update({"mecanica/source-sha": "f" * 40}),
                   lambda obj: obj["metadata"]["annotations"].update({"mecanica/schema-sha256": "d" * 64})]
        for change in changes:
            obj = job()
            change(obj)
            with self.assertRaises(ready.NotReady):
                ready.completed_job(obj, "a" * 40, "c" * 64, "os")

    def test_receipt_from_other_schema_revision_environment_or_without_seed_proof_blocks_apps(self):
        for field, wrong in (("sourceRevision", "f" * 40), ("schemaSha256", "d" * 64), ("environment", "prd"), ("component", "os"), ("jobComplete", False), ("schemaAndSeedVerified", False), ("initializationTargetSha256", "0" * 64)):
            fixture = Fixture()
            def changed(key, obj):
                if key == ("atendimento", "configmap", "schema-readiness"):
                    receipt = json.loads(obj["data"]["receipt.json"])
                    receipt[field] = wrong
                    obj["data"]["receipt.json"] = json.dumps(receipt)
                return obj
            fixture.changed = changed
            result = fixture.checker().run()
            self.assertEqual(result["blockedAt"], "data")
            self.assertFalse(any(call[0] == "lambda" for call in fixture.calls))

    def test_rds_recreation_or_stale_initialization_receipt_blocks_data(self):
        fixture = Fixture()
        fixture.changed = lambda key, obj: {"DBInstances": [{**obj["DBInstances"][0], "DbiResourceId": "new-instance"}]} if key[0] == "rds" else obj
        self.assertEqual(fixture.checker().run()["blockedAt"], "data")

    def test_missing_inactive_or_backfilling_payment_index_stops_before_apps(self):
        for change in (lambda table: table.update(TableStatus="CREATING"), lambda table: table.update(GlobalSecondaryIndexes=[]),
                       lambda table: table["GlobalSecondaryIndexes"][0].update(IndexStatus="CREATING"),
                       lambda table: table["GlobalSecondaryIndexes"][0].update(Backfilling=True)):
            fixture = Fixture()
            def changed(key, obj):
                if key[:2] == ("dynamodb", "describe-table") and key[-1].endswith("-charges"):
                    change(obj["Table"])
                return obj
            fixture.changed = changed
            self.assertEqual(fixture.checker().run()["blockedAt"], "data")

    def test_absent_queue_or_wrong_dlq_policy_is_not_ready(self):
        for fault in ("missing", "wrong-dlq", "wrong-receive-limit", "wrong-source"):
            fixture = Fixture()
            def changed(key, obj):
                if key[:2] == ("sqs", "get-queue-url") and fault == "missing":
                    raise QueryError("QueueDoesNotExist")
                if key[:2] == ("sqs", "get-queue-attributes"):
                    attrs = obj["Attributes"]
                    if "RedrivePolicy" in attrs:
                        if fault == "wrong-dlq":
                            attrs["RedrivePolicy"] = json.dumps({"deadLetterTargetArn": "foreign", "maxReceiveCount": 5})
                        elif fault == "wrong-receive-limit":
                            policy = json.loads(attrs["RedrivePolicy"])
                            policy["maxReceiveCount"] = 6
                            attrs["RedrivePolicy"] = json.dumps(policy)
                    elif fault == "wrong-source":
                        attrs["RedriveAllowPolicy"] = json.dumps({"redrivePermission": "allowAll"})
                return obj
            fixture.changed = changed
            self.assertEqual(fixture.checker().run()["blockedAt"], "data")

    def test_wrong_rollout_revision_digest_or_unready_pods_blocks_gateway(self):
        for fault in ("revision", "image", "ready"):
            fixture = Fixture()
            def changed(key, obj):
                if key == ("os", "deployment", "os"):
                    if fault == "revision":
                        obj["spec"]["template"]["metadata"]["annotations"][SOURCE_REVISION] = "f" * 40
                    if fault == "image":
                        obj["spec"]["template"]["spec"]["containers"][0]["image"] = "unapproved:latest"
                if key == ("os", "pods", None) and fault == "ready":
                    obj["items"][0]["status"]["containerStatuses"][0]["ready"] = False
                return obj
            fixture.changed = changed
            self.assertEqual(fixture.checker().run()["blockedAt"], "applications")

    def test_lambda_alias_weight_version_or_inactive_function_blocks_public_stage(self):
        for fault in ("weighted", "version", "inactive"):
            fixture = Fixture()
            def changed(key, obj):
                if key[:2] == ("lambda", "get-alias"):
                    if fault == "weighted":
                        obj["RoutingConfig"] = {"AdditionalVersionWeights": {"99": 0.1}}
                    if fault == "version":
                        obj["FunctionVersion"] = "99"
                if key[:2] == ("lambda", "get-function-configuration") and fault == "inactive":
                    obj["State"] = "Pending"
                return obj
            fixture.changed = changed
            self.assertEqual(fixture.checker().run()["blockedAt"], "applications")

    def test_gateway_stage_deployment_link_route_or_security_mismatch_blocks_completion(self):
        for fault in ("stage", "link", "route", "security", "catalog"):
            fixture = Fixture()
            def changed(key, obj):
                if key[:2] == ("apigateway", "get-stage") and fault == "stage":
                    obj["deploymentId"] = "old-deployment"
                if key[0] == "apigatewayv2" and fault == "link":
                    obj["VpcLinkStatus"] = "PENDING"
                if key[:2] == ("apigateway", "get-deployment"):
                    if fault == "route":
                        obj["apiSummary"].pop("/Authentication")
                    if fault == "security":
                        obj["apiSummary"]["/Users"]["GET"]["authorizationType"] = "NONE"
                if key[:2] == ("ssm", "get-parameter") and key[3].endswith("public-openapi-keys") and fault == "catalog":
                    obj["Parameter"]["Value"] = '{}'
                return obj
            fixture.changed = changed
            self.assertEqual(fixture.checker().run()["blockedAt"], "public-entry")

    def test_unavailable_or_malformed_observations_fail_closed_without_raw_secrets(self):
        for exception in (QueryError("AccessDenied"), TimeoutError("SECRET"), ValueError("SECRET")):
            fixture = Fixture()
            fixture.changed = lambda *_: (_ for _ in ()).throw(exception)
            result = fixture.checker().run()
            self.assertEqual(result["result"], "blocked")
            self.assertTrue(all(row["result"] == "unknown" for row in result["checks"]))
            self.assertNotIn("SECRET", json.dumps(result))

    def test_owner_data_does_not_read_another_owners_queue_or_table(self):
        for component in ("os", "catalogo-estoque", "pagamento"):
            fixture = Fixture()
            selected = {"schemaVersion": 1, "environment": "hom", "component": component, "revision": "a" * 40}
            check = ready.Readiness(selected, fixture, "unused", "owner-data")
            result = check.run()
            self.assertEqual(result["result"], "ready")
            for call in fixture.calls:
                self.assertIn(call[0], ("sqs", "dynamodb"))
                if call[0] == "sqs":
                    self.assertIn("mecanica-hom-" + component + "-", call[3])
                if call[0] == "dynamodb":
                    self.assertEqual(component, "pagamento")

    def test_contract_requires_complete_explicit_versions_without_tags_or_latest(self):
        for section in ("base", "database", "services", "functions", "gateway", "componentRevisions"):
            selected = plan()
            selected.pop(section)
            with self.assertRaises(ready.NotReady):
                ready.plan_for(selected, "public-entry")
        selected = plan()
        selected["services"]["os"]["image"] = "os:latest"
        with self.assertRaises(ready.NotReady):
            ready.plan_for(selected, "applications")

    def test_kubernetes_adapter_has_only_namespaced_gets_and_rejects_pagination(self):
        fixture = Fixture()
        check = ready.Readiness(plan(), Commands(), "isolated-kubeconfig", "base")
        with patch.object(check.commands, "text", return_value='{}') as command:
            check.kube("os", "configmap", "schema-readiness")
        args = command.call_args.args[0]
        self.assertEqual(args[:6], ["kubectl", "--kubeconfig", "isolated-kubeconfig", "--request-timeout=20s", "-n", "os"])
        self.assertEqual(args[6:], ["get", "configmap", "schema-readiness", "-o", "json"])
        with self.assertRaises(ready.NotReady):
            check.kube("kube-system", "secret", "credentials")
        with self.assertRaises(QueryError):
            ready.rows({"items": [], "NextToken": "still-more"}, "items")

    def test_unknown_contract_fields_are_not_copied_to_reports(self):
        selected = plan()
        selected["functions"]["auth"]["password"] = "DO_NOT_COPY"
        with self.assertRaises(ready.NotReady):
            ready.plan_for(selected, "applications")
        fixture = Fixture()
        fixture.plan["functions"]["auth"]["password"] = "DO_NOT_COPY"
        self.assertNotIn("DO_NOT_COPY", json.dumps(fixture.checker("base").run()))

    def test_stale_database_job_receipt_cannot_pass_after_target_change(self):
        fixture = Fixture()
        def changed(key, obj):
            if key == ("database-init", "configmap", "database-readiness"):
                value = json.loads(obj['data']['receipt.json'])
                value['initializationTargetSha256'] = '0' * 64
                obj['data']['receipt.json'] = json.dumps(value)
            return obj
        fixture.changed = changed
        self.assertEqual(fixture.checker().run()['blockedAt'], 'data')

    def test_kubernetes_partial_list_is_inconclusive(self):
        check = ready.Readiness(plan(), Commands(), "isolated-kubeconfig", "applications")
        with patch.object(check.commands, "text", return_value='{"metadata":{"continue":"next"},"items":[]}'):
            with self.assertRaises(QueryError):
                check.kube("os", "pods")

    def test_cli_failure_persists_blocked_report_and_exit_code_without_aws_credentials(self):
        with TemporaryDirectory() as directory:
            expected, report = Path(directory) / 'expected.json', Path(directory) / 'report.json'
            expected.write_text(json.dumps(plan()))
            argv = ['readiness.py', 'public-entry', '--expected', str(expected), '--report', str(report)]
            with patch.object(ready.sys, 'argv', argv), patch.object(ready.Commands, 'aws', side_effect=QueryError('AccessDenied')), patch('sys.stdout', io.StringIO()):
                self.assertEqual(ready.main(), 1)
            self.assertEqual(json.loads(report.read_text())['result'], 'blocked')


class ReadinessWorkflowTests(unittest.TestCase):
    def test_owner_gate_precedes_apply_and_base_gateway_waits_for_readiness(self):
        load = lambda name: yaml.load((ready.ROOT / '.github/workflows' / name).read_text(encoding='utf-8'), Loader=yaml.BaseLoader)
        service = load('reusable-service-deploy.yml')
        names = [step.get('name') for step in service['jobs']['deploy']['steps']]
        self.assertLess(names.index('Check owner queues and payment tables before applying the workload'), names.index('Initialize the service PostgreSQL schema'))
        self.assertLess(names.index('Initialize the service PostgreSQL schema'), names.index('Render and apply the digest-pinned overlay'))
        base = load('base-provision.yml')
        self.assertIn('readiness', base['jobs']['gateway']['needs'])
        self.assertEqual(base['jobs']['readiness']['needs'], 'apply')
        self.assertEqual(base['jobs']['readiness']['with']['expectations'], '${{ needs.apply.outputs.readiness_expectations }}')

    def test_workflow_stops_on_failed_gate_and_uploads_reports(self):
        obj = yaml.load((ready.ROOT / '.github/workflows/reusable-readiness.yml').read_text(encoding='utf-8'), Loader=yaml.BaseLoader)
        steps = obj['jobs']['check']['steps']
        guard = steps[0]['run']
        bash = 'C:/Program Files/Git/bin/bash.exe' if os.name == 'nt' else 'bash'
        for environment, branch, stage, allowed in (('hom', 'develop', 'data', True), ('prd', 'main', 'base', True),
                                                  ('hom', 'main', 'base', False), ('hom', 'develop', 'destroy', False)):
            result = subprocess.run([bash, '-c', guard], env=dict(os.environ, TARGET_ENVIRONMENT=environment, GITHUB_REF='refs/heads/'+branch,
                    EXPECTED_REVISION='', GITHUB_SHA='a'*40, READINESS_STAGE=stage, GITHUB_REPOSITORY='pknfelps/GerenciamentoMecanicaInfraestrutura'), capture_output=True, timeout=10)
            self.assertEqual(result.returncode == 0, allowed)
        self.assertIn('always()', steps[-1]['if'])
        self.assertFalse(any(step.get('continue-on-error') == 'true' for step in steps))
        self.assertTrue(any('readiness-check-github' in step.get('with',{}).get('role-to-assume','') for step in steps))


if __name__ == '__main__':
    unittest.main()
