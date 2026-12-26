import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from environment_removal import ACCOUNT, QueryError
from sam_removal import main, recovery_plan, wait_network
from test_environment_removal import FakeCloud


MAPPING = "fb835c5e-ded9-4e97-a308-fdbcebd3ee44"


class SamRemovalTests(TestCase):
    def setUp(self):
        self.cloud = FakeCloud()
        self.name = "mecanica-hom-email"
        self.stack = {"StackName": self.name, "StackStatus": "DELETE_FAILED",
                      "StackId": f"arn:aws:cloudformation:us-east-1:{ACCOUNT}:stack/{self.name}/stack-id",
                      "Parameters": [{"ParameterKey": "Environment", "ParameterValue": "hom"}]}
        self.cloud.responses[("cloudformation", "describe-stacks")] = {"Stacks": [self.stack]}
        self.template = {"Resources": {"EmailFunction": {"Type": "AWS::Lambda::Function", "Properties": {
            "FunctionName": self.name, "Code": {"S3ObjectVersion": "immutable-version"}}}}}
        self.cloud.responses[("cloudformation", "get-template")] = {"TemplateBody": self.template}
        self.resource = {"LogicalResourceId": "EmailFunctionOperationalEmail", "PhysicalResourceId": MAPPING,
                         "ResourceType": "AWS::Lambda::EventSourceMapping", "ResourceStatus": "DELETE_FAILED"}
        self.resources = {"StackResourceSummaries": [self.resource]}
        self.cloud.responses[("cloudformation", "list-stack-resources")] = self.resources
        self.cloud.responses[("lambda", "list-event-source-mappings")] = {"EventSourceMappings": []}

    def test_absent_owned_mapping_produces_exact_recovery_argument_without_writes(self):
        result = recovery_plan("hom", self.cloud)
        self.assertEqual(["EmailFunctionOperationalEmail"], result["retainResources"])
        self.assertEqual(self.stack["StackId"], result["stackId"])
        self.assertTrue(all(item["state"] == "absent" for item in result["observations"]))
        self.assertFalse(any("delete" in call or "update" in call for call in self.cloud.calls))

    def test_prd_recovery_uses_only_the_prd_stack(self):
        for api in [("cloudformation", "describe-stacks"), ("cloudformation", "get-template")]:
            self.cloud.responses[api] = json.loads(json.dumps(self.cloud.responses[api]).replace("hom-email", "prd-email").replace('"hom"', '"prd"'))
        result = recovery_plan("prd", self.cloud)
        self.assertIn("/mecanica-prd-email/", result["stackId"])
        self.assertEqual(["EmailFunctionOperationalEmail"], result["retainResources"])

    def test_present_mapping_even_from_another_function_blocks_recovery(self):
        self.cloud.responses[("lambda", "list-event-source-mappings")] = {
            "EventSourceMappings": [{"UUID": MAPPING, "FunctionArn": "another-function"}]}
        with self.assertRaisesRegex(QueryError, "EmailMappingStillPresent"):
            recovery_plan("hom", self.cloud)

    def test_wrong_identity_and_foreign_stack_cannot_be_recovered(self):
        self.cloud.responses[("sts", "get-caller-identity")] = {"Account": "999999999999"}
        with self.assertRaisesRegex(QueryError, "OtherAccount"):
            recovery_plan("hom", self.cloud)
        self.cloud.responses[("sts", "get-caller-identity")] = {"Account": ACCOUNT}
        for foreign in ["prd-email", "hom-auth"]:
            self.stack["StackId"] = self.stack["StackId"].replace("hom-email", foreign)
            with self.assertRaises(QueryError):
                recovery_plan("hom", self.cloud)

    def test_only_failed_email_mapping_can_be_reconciled(self):
        for key, value in [("LogicalResourceId", "OtherMapping"), ("PhysicalResourceId", "unknown"),
                           ("ResourceType", "AWS::SQS::Queue"), ("ResourceStatus", "CREATE_COMPLETE")]:
            original = self.resource[key]
            self.resource[key] = value
            with self.subTest(key=key), self.assertRaises(QueryError):
                recovery_plan("hom", self.cloud)
            self.resource[key] = original

    def test_other_stack_states_and_duplicate_resources_block_recovery(self):
        for state in ["CREATE_COMPLETE", "DELETE_IN_PROGRESS", "DELETE_COMPLETE"]:
            self.stack["StackStatus"] = state
            with self.subTest(state=state), self.assertRaises(QueryError):
                recovery_plan("hom", self.cloud)
        self.stack["StackStatus"] = "DELETE_FAILED"
        self.resources["StackResourceSummaries"].append(dict(self.resource))
        with self.assertRaises(QueryError):
            recovery_plan("hom", self.cloud)

    def test_incomplete_invalid_or_denied_inventory_does_not_prove_absence(self):
        for response in [{"EventSourceMappings": [], "NextMarker": "more"},
                         {"EventSourceMappings": None}, {"EventSourceMappings": [{}]}, {}]:
            self.cloud.responses[("lambda", "list-event-source-mappings")] = response
            with self.subTest(response=response), self.assertRaises(QueryError):
                recovery_plan("hom", self.cloud)
        for api in [("lambda", "list-event-source-mappings"), ("cloudformation", "list-stack-resources")]:
            self.cloud.errors[api] = "AccessDenied"
            with self.assertRaises(QueryError):
                recovery_plan("hom", self.cloud)
            self.cloud.errors.clear()

    def test_stack_boundary_is_rechecked_before_recovery(self):
        self.template["Resources"]["Shared"] = {"Type": "AWS::IAM::Role"}
        with self.assertRaisesRegex(QueryError, "RecoveryBoundaryBlocked"):
            recovery_plan("hom", self.cloud)

    def test_network_wait_finishes_only_after_egress_and_interfaces_are_absent(self):
        snapshots = [[{"resource": "ENI/email", "state": "present"}],
                     [{"resource": "Egress/email", "state": "present"}],
                     [{"resource": "ENI/email", "state": "absent"}]]
        def network(check, owner):
            check.observations = snapshots.pop(0)
        with patch("sam_removal.RemovalCheck.network", network), patch("sam_removal.time.sleep") as sleep:
            result = wait_network("hom", "email", self.cloud)
        self.assertEqual("absent", result["observations"][0]["state"])
        self.assertEqual(2, sleep.call_count)

    def test_network_query_error_stops_immediately(self):
        self.cloud.errors[("ec2", "describe-security-groups")] = "AccessDenied"
        with patch("sam_removal.time.sleep") as sleep:
            result = wait_network("hom", "email", self.cloud)
        self.assertEqual("unknown", result["observations"][0]["state"])
        sleep.assert_not_called()

    def test_network_timeout_remains_blocked(self):
        self.cloud.responses[("ec2", "describe-security-groups")] = {
            "SecurityGroups": [{"GroupId": "sg-email", "IpPermissionsEgress": [{"IpProtocol": "tcp"}]}]}
        with patch("sam_removal.time.monotonic", side_effect=[0, 5]), patch("sam_removal.time.sleep") as sleep:
            result = wait_network("hom", "email", self.cloud, timeout=1)
        self.assertTrue(result["timedOut"])
        self.assertEqual("present", result["observations"][0]["state"])
        sleep.assert_not_called()

    def test_cli_records_denied_recovery_as_blocked(self):
        self.cloud.errors[("lambda", "list-event-source-mappings")] = "AccessDenied"
        with TemporaryDirectory() as directory:
            path = Path(directory) / "recovery.json"
            with patch("sys.argv", ["sam_removal.py", "recover-email", "--environment", "hom",
                                    "--report", str(path)]), patch("sam_removal.Commands", return_value=self.cloud), patch("builtins.print"):
                self.assertEqual(1, main())
            result = json.loads(path.read_text())
        self.assertEqual("blocked", result["result"])
        self.assertNotIn("retainResources", result)
