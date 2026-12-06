from copy import deepcopy
import hashlib
import json
from pathlib import Path
from subprocess import CompletedProcess
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from openapi_contract import CHECKSUM, DOCUMENT, MAP_FILE, ContractBucket, read_json, validate_route_map, verify_local


class PublicContractTests(TestCase):
    commit = "a" * 40
    map_commit = "b" * 40
    route_map = read_json(MAP_FILE)
    entry = route_map["atendimento"]

    def write_contract(self, directory, document=None):
        if document is None:
            document = {"openapi": "3.0.3", "paths": {}, "components": {
                "securitySchemes": {"Bearer": {"type": "http", "scheme": "bearer"}},
            }}
            for operation in self.entry["routes"]:
                method, path = operation.split(" ", 1)
                document["paths"].setdefault(path, {})[method.lower()] = {"security": [{"Bearer": []}]}
        content = json.dumps(document).encode("utf-8")
        (directory / DOCUMENT).write_bytes(content)
        (directory / CHECKSUM).write_text(f"{hashlib.sha256(content).hexdigest()}  {DOCUMENT}\n", encoding="ascii")
        return document

    def test_compatible_contract_records_both_revisions(self):
        validate_route_map(self.route_map)
        with TemporaryDirectory() as tmp:
            directory = Path(tmp)
            self.write_contract(directory)
            evidence = verify_local(directory, self.entry, self.commit, self.map_commit)
            self.assertEqual((self.commit, self.map_commit, 8),
                             (evidence["commit"], evidence["mapCommit"], evidence["routes"]))

    def test_unapproved_path_case_and_anonymous_access_are_rejected(self):
        with TemporaryDirectory() as tmp:
            directory = Path(tmp)
            document = self.write_contract(directory)
            different_case = deepcopy(document)
            different_case["paths"]["/customers"] = different_case["paths"].pop("/Customers")
            self.write_contract(directory, different_case)
            with self.assertRaisesRegex(ValueError, "Public route mismatch"):
                verify_local(directory, self.entry, self.commit, self.map_commit)

            document["paths"]["/Customers"]["get"]["security"] = []
            self.write_contract(directory, document)
            with self.assertRaisesRegex(ValueError, "must require Bearer"):
                verify_local(directory, self.entry, self.commit, self.map_commit)

    def test_modified_document_cannot_reuse_the_published_checksum(self):
        with TemporaryDirectory() as tmp:
            directory = Path(tmp)
            self.write_contract(directory)
            with (directory / DOCUMENT).open("ab") as contract:
                contract.write(b" ")
            with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                verify_local(directory, self.entry, self.commit, self.map_commit)

    def test_same_route_cannot_be_reassigned_by_renaming_its_parameter(self):
        route_map = deepcopy(self.route_map)
        route_map["compositor"]["routes"]["GET /Orders/{different}/status"] = ["Mechanic"]
        with self.assertRaisesRegex(ValueError, "Route collision"):
            validate_route_map(route_map)

    def test_existing_object_is_accepted_only_with_identical_content_and_origin(self):
        bucket = ContractBucket("bucket", "owner", "atendimento", self.entry["repository"], self.commit)
        with TemporaryDirectory() as tmp:
            directory = Path(tmp)
            self.write_contract(directory)
            contract = directory / DOCUMENT

            def simulate_s3(operation, path, *arguments):
                if operation == "put-object":
                    self.assertEqual("*", arguments[arguments.index("--if-none-match") + 1])
                    return CompletedProcess([], 1, "", "(PreconditionFailed)")
                path.write_bytes(contract.read_bytes())
                return CompletedProcess([], 0, json.dumps({"Metadata": bucket.metadata}), "")

            with patch.object(bucket, "run", side_effect=simulate_s3):
                bucket.publish(contract, "application/json")

            metadata = {"repository": self.entry["repository"], "commit": "c" * 40}
            with patch.object(bucket, "run", return_value=CompletedProcess([], 0, json.dumps({"Metadata": metadata}), "")):
                with self.assertRaisesRegex(ValueError, "Unexpected source metadata"):
                    bucket.download(contract)
