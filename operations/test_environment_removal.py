from copy import deepcopy
import json
from pathlib import Path
from subprocess import CompletedProcess
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from environment_removal import ACCOUNT, COMPONENTS, Commands, QueryError, RemovalCheck, check_plan, check_sam, report


class FakeCloud:
    def __init__(self):
        self.calls = []
        self.objects = {}
        self.errors = {}
        self.responses = {
            ("sts", "get-caller-identity"): {"Account": ACCOUNT},
            ("apigateway", "get-rest-apis"): {"items": []},
            ("apigatewayv2", "get-vpc-links"): {"Items": []},
            ("lambda", "list-functions"): {"Functions": []},
            ("eks", "describe-cluster"): {"cluster": {"name": "mecanica-hom-eks", "status": "ACTIVE"}},
            ("sqs", "list-queues"): {},
            ("dynamodb", "list-tables"): {"TableNames": []},
            ("rds", "describe-db-instances"): {"DBInstances": []},
            ("rds", "describe-db-subnet-groups"): {"DBSubnetGroups": []},
            ("ec2", "describe-security-groups"): {"SecurityGroups": []},
            ("ec2", "describe-network-interfaces"): {"NetworkInterfaces": []},
            ("ec2", "describe-vpcs"): {"Vpcs": []},
            ("elbv2", "describe-load-balancers"): {"LoadBalancers": []},
        }

    def aws(self, *arguments):
        self.calls.append(arguments)
        key = arguments[:2]
        if key in self.errors:
            raise QueryError(self.errors[key])
        if key == ("sqs", "get-queue-url") and key not in self.responses:
            raise QueryError("QueueDoesNotExist")
        if key not in self.responses:
            raise AssertionError(f"Unexpected API: {key}")
        return deepcopy(self.responses[key])

    def text(self, arguments):
        self.calls.append(tuple(arguments))
        if arguments[:3] == ["aws", "eks", "update-kubeconfig"]:
            return "configured"
        if arguments[0] == "kubectl" and "get" in arguments:
            namespace = arguments[arguments.index("-n") + 1]
            if namespace in self.errors:
                raise QueryError(self.errors[namespace])
            return json.dumps({"items": self.objects.get(namespace, [])})
        raise AssertionError(f"Unexpected command: {arguments}")


class RemovalTests(TestCase):
    def setUp(self):
        self.cloud = FakeCloud()

    def check(self, stage):
        return RemovalCheck("hom", self.cloud, Path("unused-test-kubeconfig")).check(stage)

    def blocked(self, stage):
        return [r for r in self.check(stage)["observations"] if r["state"] != "absent"]

    def test_gateway_and_vpc_link_must_both_be_absent(self):
        self.assertEqual([], self.blocked("gateway-removed"))
        self.cloud.responses[("apigatewayv2", "get-vpc-links")] = {"Items": [{"Name": "mecanica-hom-gateway", "VpcLinkStatus": "DELETING"}]}
        self.assertIn("VpcLink", self.blocked("gateway-removed")[0]["resource"])
        self.cloud.responses[("apigatewayv2", "get-vpc-links")] = {"Items": []}
        self.cloud.responses[("apigateway", "get-rest-apis")] = {"items": [{"name": "mecanica-hom-gateway"}]}
        self.assertTrue(self.blocked("gateway-removed"))

    def test_only_read_queries_are_made_and_all_stages_reject_the_wrong_account(self):
        self.assertEqual([], self.blocked("base-ready"))
        self.assertFalse(any("delete" in call or "apply" in call for call in self.cloud.calls))
        self.cloud.responses[("sts", "get-caller-identity")] = {"Account": "999999999999"}
        with self.assertRaises(ValueError):
            self.check("gateway-removed")

    def test_each_workload_and_terminating_or_scaled_down_resources_block_data_removal(self):
        for namespace in COMPONENTS:
            for kind in ("Deployment", "Pod", "Service", "ReplicaSet", "Job", "CronJob", "ServiceAccount"):
                self.cloud.objects = {namespace: [{"kind": kind, "metadata": {"name": "remaining", "deletionTimestamp": "now"}, "spec": {"replicas": 0}}]}
                with self.subTest(namespace=namespace, kind=kind):
                    self.assertTrue(self.blocked("consumers-removed"))

    def test_builtin_accounts_and_base_legacy_service_do_not_create_a_dependency_cycle(self):
        self.cloud.objects = {ns: [{"kind": "ServiceAccount", "metadata": {"name": "default"}}] for ns in COMPONENTS}
        self.cloud.objects["default"] = [{"kind": "Service", "metadata": {"name": "svc-gerenciamento-api", "labels": {"app": "gerenciamento-api"}}}]
        self.assertEqual([], self.blocked("consumers-removed"))
        self.cloud.objects["default"].append({"kind": "Deployment", "metadata": {"name": "deploy-gerenciamento-api"}})
        self.assertTrue(self.blocked("consumers-removed"))

    def test_absent_cluster_is_authoritative_but_forbidden_unreachable_and_deleting_are_not(self):
        self.cloud.errors[("eks", "describe-cluster")] = "ResourceNotFoundException"
        self.assertEqual([], self.blocked("consumers-removed"))
        for code in ("AccessDeniedException", "CommandUnavailableOrTimeout"):
            self.cloud.errors[("eks", "describe-cluster")] = code
            self.assertEqual("unknown", self.blocked("consumers-removed")[0]["state"])
        self.cloud.errors.clear()
        self.cloud.responses[("eks", "describe-cluster")]["cluster"]["status"] = "DELETING"
        self.assertTrue(self.blocked("consumers-removed"))

    def test_namespace_query_failure_does_not_mean_removed(self):
        self.cloud.errors["pagamento"] = "Forbidden"
        self.assertEqual("Forbidden", self.blocked("consumers-removed")[0]["reason"])

    def test_authorizer_and_email_are_dependencies_even_when_auth_is_gone(self):
        for name in ("mecanica-hom-jwt-authorizer", "mecanica-hom-email"):
            self.cloud.responses[("lambda", "list-functions")] = {"Functions": [{"FunctionName": name}]}
            self.assertTrue(self.blocked("consumers-removed"))
        self.assertEqual([], self.blocked("email-prereqs"))
        self.cloud.responses[("lambda", "list-functions")] = {"Functions": [{"FunctionName": "mecanica-hom-auth"}]}
        self.assertTrue(self.blocked("email-prereqs"))

    def test_dlq_table_and_deleting_database_each_block_the_base(self):
        mutations = [
            (("sqs", "list-queues"), {"QueueUrls": [f"https://sqs.us-east-1.amazonaws.com/{ACCOUNT}/mecanica-hom-os-inbox-dlq"]}),
            (("dynamodb", "list-tables"), {"TableNames": ["mecanica-hom-pagamento-quotes"]}),
            (("rds", "describe-db-instances"), {"DBInstances": [{"DBInstanceIdentifier": "mecanica-hom-postgres", "DBInstanceStatus": "deleting"}]}),
            (("rds", "describe-db-subnet-groups"), {"DBSubnetGroups": [{"DBSubnetGroupName": "mecanica-hom-database"}]}),
        ]
        for key, value in mutations:
            original = self.cloud.responses[key]
            self.cloud.responses[key] = value
            with self.subTest(key=key):
                self.assertTrue(self.blocked("base-ready"))
            self.cloud.responses[key] = original

    def test_residual_network_and_initialization_jobs_block_the_base(self):
        self.cloud.responses[("ec2", "describe-security-groups")] = {"SecurityGroups": [{"GroupId": "sg-a001", "GroupName": "mecanica-hom-auth", "IpPermissionsEgress": []}]}
        self.cloud.responses[("ec2", "describe-network-interfaces")] = {"NetworkInterfaces": [{"NetworkInterfaceId": "eni-a001"}]}
        self.assertTrue(self.blocked("base-ready"))
        self.cloud.responses[("ec2", "describe-security-groups")] = {"SecurityGroups": []}
        self.cloud.objects["database-init"] = [{"kind": "Job", "metadata": {"name": "database-init"}}]
        self.assertTrue(self.blocked("base-ready"))

    def test_omitted_empty_sqs_list_is_valid_but_null_or_truncated_results_are_not(self):
        self.assertEqual([], self.blocked("os-removed"))
        for response in ({"QueueUrls": None}, {"QueueUrls": [], "NextToken": "more"}):
            self.cloud.responses[("sqs", "list-queues")] = response
            self.assertTrue(self.blocked("os-removed"))

    def test_other_environment_resources_do_not_block_or_get_modified(self):
        self.cloud.responses[("lambda", "list-functions")] = {"Functions": [{"FunctionName": "mecanica-prd-auth"}]}
        self.cloud.responses[("dynamodb", "list-tables")] = {"TableNames": ["mecanica-prd-pagamento-quotes"]}
        self.assertEqual([], self.blocked("base-ready"))

    def test_queue_still_answering_after_delete_blocks_even_when_not_listed(self):
        self.cloud.responses[("sqs", "get-queue-url")] = {"QueueUrl": f"https://sqs.us-east-1.amazonaws.com/{ACCOUNT}/mecanica-hom-os-inbox"}
        self.assertTrue(self.blocked("os-removed"))
        self.cloud.errors[("sqs", "get-queue-url")] = "AccessDenied"
        self.assertEqual("unknown", self.blocked("os-removed")[0]["state"])

    def test_base_confirmation_requires_cluster_vpc_and_load_balancer_absence(self):
        self.assertTrue(self.blocked("base-removed"))
        self.cloud.errors[("eks", "describe-cluster")] = "ResourceNotFoundException"
        self.assertEqual([], self.blocked("base-removed"))
        self.cloud.responses[("elbv2", "describe-load-balancers")] = {"LoadBalancers": [{"LoadBalancerName": "mecanica-hom-api"}]}
        self.assertTrue(self.blocked("base-removed"))


class PlanBoundaryTests(TestCase):
    def plan(self, address="aws_sqs_queue.integration_inbox", resource_type="aws_sqs_queue", actions=None):
        return {"variables": {"environment": {"value": "hom"}}, "resource_changes": [{
            "mode": "managed", "address": address, "type": resource_type,
            "change": {"actions": actions or ["delete"], "before": {"tags_all": {"Environment": "hom"}}}
        }]}

    def test_owner_destroy_is_allowed_without_touching_shared_resources(self):
        result = check_plan(self.plan(), "os", "hom")
        self.assertTrue(all(row["state"] == "absent" for row in result["observations"]))

    def test_shared_bootstrap_artifact_images_newrelic_and_foreign_owner_deletion_are_blocked(self):
        for address, resource_type in [
            ("aws_s3_bucket.artifacts", "aws_s3_bucket"), ("aws_s3_object.versioned", "aws_s3_object"),
            ("aws_ecr_repository.workload", "aws_ecr_repository"), ("aws_iam_role.pipeline", "aws_iam_role"),
            ("newrelic_one_dashboard_json.operations", "newrelic_one_dashboard_json"),
            ("aws_db_instance.database", "aws_db_instance"),
        ]:
            plan = self.plan()
            plan["resource_changes"] += self.plan(address, resource_type)["resource_changes"]
            with self.subTest(address=address):
                self.assertTrue(any(row["state"] != "absent" for row in check_plan(plan, "os", "hom")["observations"]))

    def test_create_update_replacement_wrong_environment_and_unknown_resources_are_blocked(self):
        for actions in (["create"], ["update"], ["delete", "create"]):
            self.assertEqual("present", check_plan(self.plan(actions=actions), "os", "hom")["observations"][0]["state"])
        plan = self.plan()
        plan["resource_changes"][0]["change"]["before"]["name"] = "mecanica-prd-os-inbox"
        self.assertTrue(any(r.get("reason") == "OtherEnvironment" for r in check_plan(plan, "os", "hom")["observations"]))
        with self.assertRaises(ValueError):
            check_plan(self.plan(), "os", "prd")

    def test_plan_cannot_remove_another_account_or_region_with_the_same_environment_tag(self):
        for arn in ["arn:aws:sqs:us-east-1:999999999999:mecanica-hom-os-inbox",
                    f"arn:aws:sqs:us-west-2:{ACCOUNT}:mecanica-hom-os-inbox"]:
            plan = self.plan()
            plan["resource_changes"][0]["change"]["before"]["arn"] = arn
            self.assertTrue(any(row.get("reason") == "OtherAccountOrRegion" for row in check_plan(plan, "os", "hom")["observations"]))

    def test_empty_already_destroyed_plan_and_noop_retained_resources_are_safe(self):
        plan = self.plan("aws_s3_bucket.artifacts", "aws_s3_bucket", ["no-op"])
        self.assertEqual("absent", check_plan(plan, "os", "hom")["observations"][0]["state"])

    def test_persistent_secret_is_protected_even_if_placed_at_an_allowed_state_address(self):
        plan = self.plan("aws_secretsmanager_secret.jwt", "aws_secretsmanager_secret")
        plan["resource_changes"][0]["change"]["before"]["name"] = "/mecanica/hom/observability/newrelic-license-key"
        self.assertTrue(any(row.get("reason") == "PersistentResource" for row in check_plan(plan, "base", "hom")["observations"]))
        plan.pop("resource_changes")
        self.assertEqual("absent", check_plan(plan, "os", "hom")["observations"][0]["state"])


class SamBoundaryTests(TestCase):
    def setUp(self):
        self.cloud = FakeCloud()
        self.cloud.responses[("cloudformation", "describe-stacks")] = {"Stacks": [{
            "StackName": "mecanica-hom-auth", "StackStatus": "CREATE_COMPLETE",
            "Parameters": [{"ParameterKey": "Environment", "ParameterValue": "hom"}]
        }]}
        self.template = {"Resources": {"Auth": {"Type": "AWS::Lambda::Function", "Properties": {
            "FunctionName": "mecanica-hom-auth",
            "Code": {"S3Bucket": "artifacts", "S3Key": "sam/auth", "S3ObjectVersion": "immutable-version"}
        }}}}
        self.cloud.responses[("cloudformation", "get-template")] = {"TemplateBody": self.template}

    def test_only_owned_stack_resources_with_versioned_code_can_be_deleted(self):
        self.assertTrue(check_sam("hom", "auth", self.cloud)["stackPresent"])
        for resource_type in ("AWS::S3::Bucket", "AWS::IAM::Role", "AWS::SecretsManager::Secret", "AWS::ECR::Repository"):
            self.template["Resources"]["Shared"] = {"Type": resource_type}
            self.assertEqual("present", check_sam("hom", "auth", self.cloud)["observations"][0]["state"])

    def test_unversioned_artifact_is_rejected_before_sam_can_remove_objects(self):
        self.template["Resources"]["Auth"]["Properties"]["Code"].pop("S3ObjectVersion")
        self.assertEqual("UnversionedArtifact", check_sam("hom", "auth", self.cloud)["observations"][0]["reason"])

    def test_persistent_parameter_cannot_be_deleted_by_an_owned_stack(self):
        self.template["Resources"]["PersistentMetadata"] = {"Type": "AWS::SSM::Parameter", "Properties": {
            "Name": "/mecanica/hom/observability/newrelic-account"
        }}
        self.assertEqual("OtherOwnerParameter", check_sam("hom", "auth", self.cloud)["observations"][0]["reason"])

    def test_authoritative_missing_stack_allows_network_confirmation_but_other_errors_do_not(self):
        self.cloud.errors[("cloudformation", "describe-stacks")] = "StackNotFound"
        self.assertFalse(check_sam("hom", "auth", self.cloud)["stackPresent"])
        for code in ("AccessDenied", "ValidationError", "CommandUnavailableOrTimeout"):
            self.cloud.errors[("cloudformation", "describe-stacks")] = code
            with self.assertRaises(QueryError):
                check_sam("hom", "auth", self.cloud)

    def test_only_exact_missing_stack_error_is_interpreted_as_absence(self):
        args = ["aws", "cloudformation", "describe-stacks", "--stack-name", "mecanica-hom-auth"]
        for message, expected in [("Stack with id mecanica-hom-auth does not exist", "StackNotFound"),
                                  ("request invalid", "ValidationError")]:
            command = Commands(run=lambda *a, **k: CompletedProcess(args, 1, "", f"An error occurred (ValidationError) when calling the DescribeStacks operation: {message}"))
            with self.assertRaises(QueryError) as caught:
                command.text(args)
            self.assertEqual(expected, caught.exception.code)

    def test_summary_and_artifact_identify_the_blocker_and_preserved_boundaries(self):
        with TemporaryDirectory() as tmp:
            target, summary = Path(tmp) / "report.json", Path(tmp) / "summary.md"
            with patch.dict("os.environ", {"GITHUB_STEP_SUMMARY": str(summary)}), patch("builtins.print"):
                result = report("hom", "base-ready", {"observations": [{"resource": "SQS/remaining-dlq", "state": "present"}]}, target)
            self.assertEqual(1, result)
            self.assertIn("remaining-dlq", summary.read_text(encoding="utf-8"))
            self.assertIn("shared/newrelic", json.loads(target.read_text())["preservedBoundaries"])


class CommandsTransportTests(TestCase):
    def test_only_successful_empty_list_queues_has_an_empty_response(self):
        command = Commands(run=lambda args, **kwargs: CompletedProcess(args, 0, "", ""))
        self.assertEqual({}, command.aws("sqs", "list-queues"))
        for service, operation in [("sqs", "get-queue-url"), ("lambda", "list-event-source-mappings")]:
            with self.subTest(operation=operation), self.assertRaisesRegex(QueryError, "InvalidJson"):
                command.aws(service, operation)

    def test_denied_and_malformed_list_queues_remain_blocked(self):
        for status, output, error, expected in [
            (1, "", "An error occurred (AccessDenied) when calling ListQueues", "AccessDenied"),
            (0, "not-json", "", "InvalidJson")]:
            command = Commands(run=lambda args, **kwargs: CompletedProcess(args, status, output, error))
            with self.subTest(expected=expected), self.assertRaisesRegex(QueryError, expected):
                command.aws("sqs", "list-queues")

    def test_empty_cli_response_is_confirmed_with_each_queue_url(self):
        for stage in ["os-removed", "catalogo-estoque-removed", "pagamento-removed", "base-ready"]:
            cloud = FakeCloud()
            original = cloud.aws
            transport = Commands(run=lambda args, **kwargs: CompletedProcess(args, 0, "", ""))
            def aws(*arguments):
                if arguments[:2] == ("sqs", "list-queues"):
                    return transport.aws(*arguments)
                return original(*arguments)
            cloud.aws = aws
            result = RemovalCheck("hom", cloud, Path("unused")).check(stage)
            with self.subTest(stage=stage):
                self.assertTrue(all(item["state"] == "absent" for item in result["observations"]))
                self.assertTrue(any(call[:2] == ("sqs", "get-queue-url") for call in cloud.calls))

    def test_successful_empty_list_does_not_hide_denied_queue_confirmation(self):
        cloud = FakeCloud()
        cloud.errors[("sqs", "get-queue-url")] = "AccessDenied"
        observations = RemovalCheck("hom", cloud, Path("unused")).check("os-removed")["observations"]
        self.assertEqual("unknown", observations[0]["state"])
        self.assertEqual("AccessDenied", observations[0]["reason"])
