"""Bounded GitHub REST adapter. No approval, merge, cancellation or credential APIs."""
import io
import json
import re
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zipfile import ZipFile

from cycle_model import REPOSITORIES, require, graph


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *_args, **_kwargs):
        return None


WORKFLOWS = {"base-provision.yml", "base-destroy.yml", "gateway-provision.yml", "gateway-destroy.yml", "database-provision.yml",
             "database-destroy.yml", "serverless-deploy.yml", "serverless-destroy.yml", "deploy.yml", "deploy-compositor.yml",
             "destroy.yml", "destroy-compositor.yml", "verify-readiness.yml", "verify-removal.yml", "environment-cycle.yml"}


class GitHub:
    def __init__(self, token, opener=None):
        require(bool(token), "Coordinator GitHub App token is missing.")
        self.token = token
        self.opener = opener or build_opener(NoRedirect())

    def request(self, method, repository, suffix, payload=None, artifact=False):
        require(repository in REPOSITORIES.values(), "Unexpected GitHub repository.")
        valid_get = (re.fullmatch(r"branches/(develop|main)", suffix) or re.fullmatch(r"actions/runs/[1-9][0-9]*(?:/artifacts\?per_page=100)?", suffix)
                     or re.fullmatch(r"actions/artifacts/[1-9][0-9]*/zip", suffix))
        valid_post = suffix.startswith("actions/workflows/") and suffix.removeprefix("actions/workflows/").removesuffix("/dispatches") in WORKFLOWS and suffix.endswith("/dispatches")
        require(method == "GET" and valid_get or method == "POST" and valid_post, "Unsupported coordinator API operation.")
        request = Request(f"https://api.github.com/repos/pknfelps/{repository}/{suffix}", method=method,
                          data=json.dumps(payload).encode() if payload is not None else None,
                          headers={"Authorization": "Bearer " + self.token, "Accept": "application/vnd.github+json",
                                   "X-GitHub-Api-Version": "2026-03-10", "Content-Type": "application/json"})
        try:
            response = self.opener.open(request, timeout=30)
        except HTTPError as error:
            if artifact and error.code == 302:
                location = error.headers.get("Location", "")
                error.close()
                target = urlsplit(location)
                require(target.scheme == "https" and target.hostname and not target.username and not target.password
                        and target.port in (None, 443) and (target.hostname.endswith(".blob.core.windows.net") or target.hostname.endswith(".actions.githubusercontent.com")), "Unexpected artifact redirect.")
                # Never forward the GitHub token to the signed artifact storage URL.
                response = self.opener.open(Request(location), timeout=30)
            else:
                error.close()
                raise ValueError(f"GitHub {method} failed ({error.code}); no automatic POST retry.") from None
        with response:
            raw = response.read(8 * 1024 * 1024 + 1)
            require(len(raw) <= 8 * 1024 * 1024, "Coordinator response exceeds the size bound.")
            if artifact:
                return raw
            require(response.code == 200, "Dispatch did not return an exact run ID; inspect before retrying.")
            return json.loads(raw)

    def head(self, owner, branch):
        return self.request("GET", REPOSITORIES[owner], "branches/" + branch)["commit"]["sha"]

    def dispatch(self, owner, workflow, branch, inputs):
        value = self.request("POST", REPOSITORIES[owner], f"actions/workflows/{workflow}/dispatches", {"ref": branch, "inputs": inputs})
        run_id = value.get("workflow_run_id")
        require(type(run_id) is int and run_id > 0 and value.get("html_url") == f"https://github.com/pknfelps/{REPOSITORIES[owner]}/actions/runs/{run_id}", "Dispatch response has no authoritative owner run ID.")
        return run_id

    def run(self, owner, run_id):
        require(type(run_id) is int and run_id > 0, "Invalid run identifier.")
        return self.request("GET", REPOSITORIES[owner], f"actions/runs/{run_id}")

    def documents(self, state, step, run_id, attempt):
        node = graph(state["plan"])[step]
        repository = REPOSITORIES[node["owner"]]
        response = self.request("GET", repository, f"actions/runs/{run_id}/artifacts?per_page=100")
        artifacts = response.get("artifacts")
        require(isinstance(artifacts, list) and response.get("total_count") == len(artifacts), "Incomplete artifact pagination.")
        if state["plan"]["operation"] == "destroy" and not node["readonly"]:
            return {}
        if step == "base":
            prefixes = ("readiness-",)
        elif step == "database":
            prefixes = ("readiness-database-",)
        elif step in ("auth", "email"):
            prefixes = (step + "-deploy-",)
        elif step == "gateway":
            prefixes = ("readiness-gateway-",)
        elif step.startswith("resources-"):
            prefixes = ("owner-resources-",)
        elif node["readonly"]:
            prefixes = ("readiness-", "removal-")
        else:
            prefixes = ("deploy-", "readiness-owner-")
        allowed = {"readiness.json", "database-readiness.json", "serverless-deploy.json", "service-deploy.json",
                   "schema-readiness.json", "gateway-readiness.json", "owner-data-readiness.json"}
        result = {}
        for artifact in artifacts:
            if not isinstance(artifact.get("name"), str) or not artifact["name"].startswith(prefixes) or not artifact["name"].endswith("-" + str(attempt)):
                continue
            require(not artifact.get("expired") and type(artifact.get("id")) is int, "Required child artifact expired or malformed.")
            run = artifact.get("workflow_run", {})
            require(run.get("id", run_id) == run_id and run.get("head_sha", state["plan"]["revisions"][node["owner"]]) == state["plan"]["revisions"][node["owner"]], "Artifact provenance differs from the frozen run.")
            raw = self.request("GET", repository, f"actions/artifacts/{artifact['id']}/zip", artifact=True)
            with ZipFile(io.BytesIO(raw)) as archive:
                require(len(archive.infolist()) <= 32, "Evidence ZIP has too many members.")
                for entry in archive.infolist():
                    filename = entry.filename
                    if filename not in allowed and filename != "removal.json" and not re.fullmatch(r"removal-[a-z0-9-]+\.json", filename):
                        continue
                    require(not entry.is_dir() and entry.file_size <= 1024 * 1024 and not entry.flag_bits & 1, "Invalid evidence ZIP member.")
                    key = "removal.json" if filename.startswith("removal") else filename
                    require(key not in result, "Duplicate evidence document; do not choose an arbitrary record.")
                    result[key] = json.loads(archive.read(entry))
        return result
