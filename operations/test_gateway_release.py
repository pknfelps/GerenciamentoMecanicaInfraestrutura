from copy import deepcopy
import json
from unittest import TestCase

from gateway_release import ROUTE_MAP, resolve, selected_revisions


class GatewayReleaseTests(TestCase):
    def setUp(self):
        self.metadata = {
            "vpc-id": "vpc-a001", "openapi-key": f"contracts/auth/{'a' * 40}/openapi.json",
            "function-version": "7", "api-sync-version": "1:7",
            "invocation-arn": "arn:aws:lambda:us-east-1:121754142617:function:mecanica-hom-auth:live",
            "authorizer-arn": "arn:aws:lambda:us-east-1:121754142617:function:mecanica-hom-jwt-authorizer:live",
            "deployment": json.dumps({"environment": "hom", "vpc": "vpc-a001", "commit": "b" * 40,
                                      "imageDigest": "sha256:" + "c" * 64}),
        }
        self.aliases = {
            "mecanica-hom-auth": {"AliasArn": self.metadata["invocation-arn"], "FunctionVersion": "7"},
            "mecanica-hom-jwt-authorizer": {"AliasArn": self.metadata["authorizer-arn"], "FunctionVersion": "3"},
        }
        self.revisions = {"auth": "a" * 40, "os": "b" * 40, "compositor": "c" * 40}
        self.calls = []

    def aws(self, *arguments):
        self.calls.append(arguments)
        if arguments[:2] == ("lambda", "get-alias"):
            return deepcopy(self.aliases[arguments[3]])
        names = arguments[arguments.index("--names") + 1:]
        return {"InvalidParameters": [], "Parameters": [
            {"Name": name, "Type": "String", "Value": self.metadata[name.rsplit("/", 1)[1]]} for name in names
        ]}

    def release(self):
        return resolve("hom", json.dumps(self.revisions), aws=self.aws)

    def test_first_provision_records_selected_contracts_and_both_alias_versions(self):
        release = self.release()
        self.assertEqual(self.revisions, release["serviceRevisions"])
        self.assertEqual(("7", "3"), (release["authVersion"], release["authorizerVersion"]))
        self.assertEqual(self.metadata["invocation-arn"], release["authInvocationArn"])
        self.assertTrue(all(call[:2] in [("ssm", "get-parameters"), ("lambda", "get-alias")] for call in self.calls))

    def test_alias_rollout_preserves_destination_but_invalidates_the_saved_release(self):
        before = self.release()
        self.metadata.update({"function-version": "8", "api-sync-version": "1:8"})
        self.aliases["mecanica-hom-auth"]["FunctionVersion"] = "8"
        after = self.release()
        self.assertEqual(before["authInvocationArn"], after["authInvocationArn"])
        self.assertNotEqual(before, after)
        self.aliases["mecanica-hom-jwt-authorizer"]["FunctionVersion"] = "4"
        self.assertNotEqual(after, self.release())

    def test_numeric_latest_unqualified_or_other_environment_destinations_are_rejected(self):
        for field in ["invocation-arn", "authorizer-arn"]:
            original = self.metadata[field]
            for changed in [original.replace(":live", ":7"), original.replace(":live", ":$LATEST"),
                            original.removesuffix(":live"), original.replace("-hom-", "-prd-")]:
                with self.subTest(field=field, destination=changed):
                    self.metadata[field] = changed
                    with self.assertRaises(ValueError):
                        self.release()
            self.metadata[field] = original

    def test_mismatched_weighted_or_unpublished_alias_is_rejected(self):
        alias = self.aliases["mecanica-hom-auth"]
        for change in [{"FunctionVersion": "8"}, {"FunctionVersion": "$LATEST"},
                       {"AliasArn": self.metadata["invocation-arn"].replace("121754142617", "999999999999")},
                       {"RoutingConfig": {"AdditionalVersionWeights": {"8": 0.1}}}]:
            original = deepcopy(alias)
            alias.update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.release()
            alias.clear()
            alias.update(original)

    def test_partial_or_unexpected_catalog_cannot_pass(self):
        for response in [{"InvalidParameters": ["missing"], "Parameters": []},
                         {"InvalidParameters": [], "Parameters": [{"Name": "/another/account", "Type": "String", "Value": "7"}]}]:
            with self.subTest(response=response), self.assertRaises(ValueError):
                resolve("hom", json.dumps(self.revisions), aws=lambda *args: response)

    def test_auto_deploy_requires_explicit_component_selection(self):
        with self.assertRaisesRegex(ValueError, "GATEWAY_COMPONENT_REVISIONS"):
            resolve("hom", event="push", aws=self.aws)
        self.assertEqual([], self.calls)
        self.assertEqual(self.revisions, resolve("hom", json.dumps(self.revisions), event="push", aws=self.aws)["serviceRevisions"])

    def test_revisions_reject_partial_map_pilot_in_production_and_stale_auth(self):
        for environment, revisions in [("hom", {"auth": "a" * 40}), ("prd", self.revisions),
                                       ("hom", self.revisions | {"os": "wrong"})]:
            with self.subTest(environment=environment, revisions=revisions), self.assertRaises(ValueError):
                selected_revisions(json.dumps(revisions), environment)
        self.revisions["auth"] = "d" * 40
        with self.assertRaisesRegex(ValueError, "contrato implantado"):
            self.release()
        complete = {key: "a" * 40 for key in json.loads(ROUTE_MAP.read_text(encoding="utf-8"))}
        self.assertEqual(complete, selected_revisions(json.dumps(complete), "prd"))

    def test_legacy_manual_release_still_checks_the_deployed_image(self):
        release = resolve("hom", aws=self.aws)
        self.assertEqual("b" * 40, release["apiCommit"])
        self.assertNotIn("serviceRevisions", release)
        self.metadata["deployment"] = self.metadata["deployment"].replace("vpc-a001", "vpc-dead")
        with self.assertRaises(ValueError):
            resolve("hom", aws=self.aws)

    def test_production_accepts_the_complete_map_with_only_production_aliases(self):
        for key, value in self.metadata.items():
            self.metadata[key] = value.replace("mecanica-hom-", "mecanica-prd-")
        self.aliases = {
            key.replace("-hom-", "-prd-"): {
                "AliasArn": value["AliasArn"].replace("-hom-", "-prd-"), "FunctionVersion": value["FunctionVersion"]
            } for key, value in self.aliases.items()
        }
        revisions = {key: "a" * 40 for key in json.loads(ROUTE_MAP.read_text(encoding="utf-8"))}
        release = resolve("prd", json.dumps(revisions), aws=self.aws)
        self.assertIn("mecanica-prd-auth:live", release["authInvocationArn"])
        self.assertIn("mecanica-prd-jwt-authorizer:live", release["authorizerArn"])
