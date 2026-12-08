import hashlib
import json
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from subprocess import CompletedProcess
from threading import Barrier, Lock
import unittest

from environment_lock import EnvironmentLock

OWNER = "123456789012"
BUCKET = "artifacts-test"
BASE_URL = "https://github.com/example/project/actions/runs"
REVISIONS = {"os": "a" * 40, "compositor": "b" * 40}


class FakeS3:
    def __init__(self):
        self.objects = {}
        self.mutex = Lock()
        self.before_delete = None

    def __call__(self, args, **_):
        command = args[2]
        assert args[:2] == ["aws", "s3api"]
        assert args[args.index("--bucket") + 1] == BUCKET
        assert args[args.index("--expected-bucket-owner") + 1] == OWNER
        key = args[args.index("--key") + 1]

        def failure(code):
            return CompletedProcess(args, 254, "", f"An error occurred ({code})")

        if command == "delete-object" and self.before_delete:
            self.before_delete()
        with self.mutex:
            current = self.objects.get(key)
            if command == "put-object":
                assert args[args.index("--if-none-match") + 1] == "*"
                if current is not None:
                    return failure("PreconditionFailed")
                data = Path(args[args.index("--body") + 1]).read_bytes()
                etag = '"' + hashlib.sha256(data).hexdigest() + '"'
                self.objects[key] = data, etag
            elif current is None:
                return failure("NoSuchKey")
            elif command == "get-object":
                data, etag = current
                Path(args[-1]).write_bytes(data)
            elif command == "delete-object":
                _, etag = current
                if args[args.index("--if-match") + 1] != etag:
                    return failure("PreconditionFailed")
                del self.objects[key]
            else:
                raise AssertionError(command)
        return CompletedProcess(args, 0, json.dumps({"ETag": etag}), "")


class EnvironmentLockTests(unittest.TestCase):
    def setUp(self):
        self.s3 = FakeS3()
        self.hom = EnvironmentLock("hom", BUCKET, OWNER, self.s3)

    def test_parallel_deploy_and_destroy_have_one_winner_and_report_the_owner(self):
        ready = Barrier(2)

        def acquire(candidate):
            operation, run_number = candidate
            ready.wait(timeout=5)
            try:
                return self.hom.acquire(operation, f"{BASE_URL}/{run_number}", REVISIONS)
            except ValueError as error:
                return str(error)

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(acquire, [("deploy", 1), ("destroy", 2)]))
        winner = self.hom.inspect()
        self.assertEqual(sum(isinstance(result, dict) for result in results), 1)
        self.assertIn(winner, results)
        self.assertIn(winner["run_url"], next(result for result in results if isinstance(result, str)))

    def test_same_operation_can_hold_only_the_environment_it_acquired(self):
        prd = EnvironmentLock("prd", BUCKET, OWNER, self.s3)
        hom_lease = self.hom.acquire("provision", f"{BASE_URL}/1", REVISIONS)
        prd_lease = prd.acquire("deploy", f"{BASE_URL}/2", REVISIONS)
        with self.assertRaisesRegex(ValueError, "outra operação"):
            prd.verify(hom_lease)
        self.hom.release(hom_lease)
        self.assertEqual(prd.inspect(), prd_lease)

    def test_delayed_delete_cannot_remove_a_lock_reacquired_after_verification(self):
        original = self.hom.acquire("deploy", f"{BASE_URL}/1", REVISIONS)
        new_owner = None

        def replace_lock():
            nonlocal new_owner
            self.s3.before_delete = None
            self.hom.release(original)
            new_owner = self.hom.acquire("provision", f"{BASE_URL}/2", REVISIONS)

        self.s3.before_delete = replace_lock
        with self.assertRaisesRegex(ValueError, "mudou durante a liberação"):
            self.hom.release(original)
        self.assertNotEqual(new_owner["etag"], original["etag"])
        self.assertEqual(self.hom.inspect(), new_owner)

    def test_interrupted_operation_retains_lock_and_resumes_with_pinned_revisions(self):
        interrupted = self.hom.acquire("provision", f"{BASE_URL}/10/attempts/1", REVISIONS)
        self.hom.verify(interrupted, ("os", REVISIONS["os"]))
        with self.assertRaisesRegex(ValueError, "diverge da revisão"):
            self.hom.verify(interrupted, ("os", "c" * 40))
        with self.assertRaisesRegex(ValueError, "/10/attempts/1"):
            self.hom.acquire("provision", f"{BASE_URL}/10/attempts/2", REVISIONS)

        # After the operator confirms children and AWS effects have stopped, use the inspected receipt.
        retained = self.hom.inspect()
        self.hom.release(retained)
        resumed = self.hom.acquire("provision", f"{BASE_URL}/10/attempts/2", retained["revisions"])
        self.hom.verify(resumed, ("compositor", REVISIONS["compositor"]))
        self.assertNotEqual(resumed["operation_id"], interrupted["operation_id"])
        self.assertEqual(resumed["revisions"], interrupted["revisions"])

    def test_release_requires_a_specific_etag(self):
        lease = self.hom.acquire("deploy", f"{BASE_URL}/1", REVISIONS)
        for invalid in ("*", '"*"', '"123","456"', None):
            with self.subTest(etag=invalid), self.assertRaisesRegex(ValueError, "ETag exato"):
                self.hom.release({**lease, "etag": invalid})
        self.assertEqual(self.hom.inspect(), lease)


if __name__ == "__main__":
    unittest.main()
