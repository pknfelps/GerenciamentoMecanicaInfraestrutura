"""Versioned S3 operation checkpoints; only conditional writes, no deletions."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID

from environment_lock import EnvironmentLock, ETAG, S3Error
from cycle_model import require


class StateStore(EnvironmentLock):
    def __init__(self, environment, operation_id, **kwargs):
        require(str(UUID(operation_id)) == operation_id, "Invalid operation identifier.")
        super().__init__(environment, "mecanica-artifacts-121754142617-us-east-1", "121754142617", **kwargs)
        self.s3_object[self.s3_object.index("--key") + 1] = f"operations/{environment}/{operation_id}.json"
        self.etag = None

    def load(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "checkpoint.json"
            reply = self.request("get-object", str(path))
            value = json.loads(path.read_bytes())
        require(ETAG.fullmatch(reply.get("ETag", "")), "Missing checkpoint ETag.")
        self.etag = reply["ETag"]
        return value

    def save(self, value):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "checkpoint.json"
            path.write_text(json.dumps(value, sort_keys=True), encoding="utf-8")
            options = ["--if-match", self.etag] if self.etag else ["--if-none-match", "*"]
            try:
                reply = self.request("put-object", "--body", str(path), "--content-type", "application/json", *options)
            except S3Error as error:
                if error.code not in ("PreconditionFailed", "ConditionalRequestConflict"):
                    raise
                # A successful PUT retried by the CLI may receive 412. Only identical state is accepted.
                require(self.load() == value, "Checkpoint changed concurrently; stop without dispatching.")
                return
        require(ETAG.fullmatch(reply.get("ETag", "")), "Missing checkpoint write ETag.")
        self.etag = reply["ETag"]
