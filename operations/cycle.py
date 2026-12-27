"""Coordinate frozen owner workflows with durable checkpoints; plan mode has no side effects."""
import argparse
from copy import deepcopy
from datetime import datetime, timezone
import json
import os
import re
from pathlib import Path
import sys
from time import monotonic, sleep
from uuid import UUID

from cycle_github import GitHub
from cycle_model import CHECKS, REPOSITORIES, contract, expanded_revisions, facts_from_documents, fingerprint, graph, require, step_inputs
from cycle_state import StateStore
from environment_lock import EnvironmentLock, S3Error, validate_receipt


def now():
    return datetime.now(timezone.utc).isoformat()


class Coordinator:
    def __init__(self, state, github, store, lock):
        self.state, self.github, self.store, self.lock = state, github, store, lock
        self.nodes = graph(contract(state["plan"]))
        require(state.get("schemaVersion") == 1 and state.get("contractSha256") == fingerprint(state["plan"])
                and set(state.get("steps", {})) == set(self.nodes) and state.get("operation_id") == state["lease"]["operation_id"], "Invalid operation checkpoint.")
        validate_receipt(state["lease"])
        require(re.fullmatch(r"https://github\.com/pknfelps/GerenciamentoMecanicaInfraestrutura/actions/runs/[1-9][0-9]*", state.get("controllerRun", "")), "Invalid controller identity.")

    def save(self):
        self.state["updatedAt"] = now()
        self.store.save(self.state)

    def check_heads(self):
        branch = "develop" if self.state["plan"]["environment"] == "hom" else "main"
        for owner, expected in self.state["plan"]["revisions"].items():
            require(self.github.head(owner, branch) == expected, "A selected branch advanced; start a new reviewed operation after resolving the old lease.")

    def validate_run(self, step, run):
        node = self.nodes[step]
        require(run.get("repository", {}).get("full_name") == "pknfelps/" + REPOSITORIES[node["owner"]]
                and run.get("head_repository", {}).get("full_name") == "pknfelps/" + REPOSITORIES[node["owner"]]
                and run.get("head_sha") == self.state["plan"]["revisions"][node["owner"]]
                and run.get("head_branch") == ("develop" if self.state["plan"]["environment"] == "hom" else "main")
                and run.get("path") == ".github/workflows/" + node["workflow"] and run.get("event") == "workflow_dispatch"
                and run.get("display_title") == f"cycle:{self.state['operation_id']}:{step}"
                and run.get("run_attempt") == 1, "Child run identity/revision/workflow/correlation differs; no replacement run is inferred.")

    def poll(self):
        for step, entry in self.state["steps"].items():
            if entry["status"] != "running":
                continue
            try:
                run = self.github.run(self.nodes[step]["owner"], entry["run_id"])
                self.validate_run(step, run)
                if run.get("status") != "completed":
                    continue
                entry["conclusion"] = run.get("conclusion")
                if run.get("conclusion") == "success":
                    documents = self.github.documents(self.state, step, entry["run_id"], 1)
                    facts = facts_from_documents(self.state, step, documents)
                    if facts is not None:
                        self.state["facts"][step] = facts
                    entry["status"] = "success"
                    if entry.pop("recheckAfterPoll", False):
                        entry.setdefault("history", []).append({key: value for key, value in entry.items() if key != "history"})
                        entry["status"] = "pending"
                else:
                    entry["status"] = "failed"
                entry["finishedAt"] = now()
            except Exception:
                entry["status"] = "uncertain"
                entry["reason"] = "RunOrEvidenceCouldNotBeProven"
            self.save()

    def tick(self, max_parallel=4):
        require(1 <= max_parallel <= 4, "Invalid parallelism.")
        self.lock.verify(self.state["lease"])
        self.poll()
        states = {entry["status"] for entry in self.state["steps"].values()}
        if states == {"success"}:
            self.state["status"] = "releasing"
            self.save()
            self.lock.release(self.state["lease"])
            self.state["status"] = "complete"
            self.save()
            return "complete"
        if states.intersection({"failed", "uncertain", "dispatching"}):
            self.state["status"] = "blocked"
            self.save()
            return "blocked"
        self.check_heads()
        branch = "develop" if self.state["plan"]["environment"] == "hom" else "main"
        active = sum(entry["status"] == "running" for entry in self.state["steps"].values())
        eligible = [name for name, node in self.nodes.items() if self.state["steps"][name]["status"] == "pending"
                    and all(self.state["steps"][dep]["status"] == "success" for dep in node["needs"])]
        for step in eligible[:max(0, max_parallel - active)]:
            # Persist intent before POST: an interrupted/ambiguous dispatch is never automatically repeated.
            self.lock.verify(self.state["lease"])
            entry, node = self.state["steps"][step], self.nodes[step]
            inputs = step_inputs(self.state, step)
            entry.update(status="dispatching", dispatchedAt=now(), inputSha256=fingerprint(inputs))
            self.save()
            try:
                run_id = self.github.dispatch(node["owner"], node["workflow"], branch, inputs)
                require(type(run_id) is int and run_id > 0, "Missing dispatch run ID.")
                entry.update(status="running", run_id=run_id, attempt=1,
                             url=f"https://github.com/pknfelps/{REPOSITORIES[node['owner']]}/actions/runs/{run_id}")
            except Exception:
                entry.update(status="uncertain", reason="DispatchOutcomeUnknownDoNotRetry")
                self.state["status"] = "blocked"
                self.save()
                return "blocked"
            self.save()
        self.state["status"] = "waiting"
        self.save()
        return "waiting"

    def finish_release(self):
        require(all(entry["status"] == "success" for entry in self.state["steps"].values()), "Cannot finish release with incomplete owner operations.")
        for step, entry in self.state["steps"].items():
            run = self.github.run(self.nodes[step]["owner"], entry["run_id"])
            self.validate_run(step, run)
            require(run.get("status") == "completed" and run.get("conclusion") == "success", "Owner run is not conclusively finished.")
        try:
            current = self.lock.inspect()
        except S3Error as error:
            if error.code not in ("NoSuchKey", "NotFound"):
                raise
            current = None
        if current and current["operation_id"] == self.state["operation_id"]:
            self.lock.release(self.state["lease"])
        # A different lock cannot be modified: conditional S3 acquisition means the old one was already removed.
        self.state["status"] = "complete"
        self.save()

    def resume(self, controller_run, retry_steps=(), recovery_runs=None, reason=""):
        self.lock.verify(self.state["lease"])
        self.check_heads()
        previous = self.state["controllerRun"]
        if previous != controller_run:
            previous_id = int(previous.rsplit("/", 1)[1])
            require(self.github.run("infrastructure", previous_id).get("status") == "completed", "Previous controller is still active or inconclusive.")
        require(not set(retry_steps) - set(self.nodes) and isinstance(recovery_runs or {}, dict)
                and not set(recovery_runs or {}) - set(self.nodes), "Unknown recovery step.")
        require(not retry_steps or isinstance(reason, str) and 10 <= len(reason) <= 500, "Record the owner/cloud-state verification before retrying a failed step.")
        for step, run_id in (recovery_runs or {}).items():
            entry = self.state["steps"][step]
            require(entry["status"] in ("uncertain", "dispatching"), "Only uncertain dispatches can adopt an explicitly verified run.")
            require(type(run_id) is int and run_id > 0 and all(old.get("run_id") != run_id for old in entry.get("history", [])), "A historical run cannot prove a new dispatch.")
            run = self.github.run(self.nodes[step]["owner"], run_id)
            self.validate_run(step, run)
            entry.update(status="running", run_id=run_id, attempt=1,
                         url=f"https://github.com/pknfelps/{REPOSITORIES[self.nodes[step]['owner']]}/actions/runs/{run_id}")
        for step, entry in self.state["steps"].items():
            if self.nodes[step]["readonly"] and entry["status"] == "running":
                entry["recheckAfterPoll"] = True
            if step in retry_steps:
                require(entry["status"] == "failed", "Only a known failed terminal run can be retried.")
                run = self.github.run(self.nodes[step]["owner"], entry["run_id"])
                self.validate_run(step, run)
                require(run.get("status") == "completed" and run.get("conclusion") != "success", "Failed step is not terminal anymore.")
                entry.setdefault("history", []).append({key: value for key, value in entry.items() if key != "history"})
                entry.update(status="pending", retryReason=reason)
                entry.pop("run_id", None)
            elif entry["status"] == "success":
                run = self.github.run(self.nodes[step]["owner"], entry["run_id"])
                self.validate_run(step, run)
                require(run.get("status") == "completed" and run.get("conclusion") == "success", "Completed proof changed or was rerun outside the operation.")
                if self.nodes[step]["readonly"]:
                    entry.setdefault("history", []).append({key: value for key, value in entry.items() if key != "history"})
                    entry["status"] = "pending"  # Recheck current resource state; never reuse an old gate blindly.
        self.state.update(controllerRun=controller_run, status="waiting")
        self.state.pop("continuation", None)
        self.save()


def begin(plan, github, lock, controller_run, store_factory=StateStore):
    contract(plan)
    branch = "develop" if plan["environment"] == "hom" else "main"
    for owner, expected in plan["revisions"].items():
        require(github.head(owner, branch) == expected, "Selected branch tip differs; nothing was dispatched.")
    receipt = lock.acquire("destroy" if plan["operation"] == "destroy" else "provision", controller_run, expanded_revisions(plan))
    state = {"schemaVersion": 1, "operation_id": receipt["operation_id"], "plan": plan, "contractSha256": fingerprint(plan),
             "lease": receipt, "controllerRun": controller_run, "createdAt": now(), "status": "waiting", "facts": {},
             "steps": {name: {"status": "pending"} for name in graph(plan)}}
    store = store_factory(plan["environment"], state["operation_id"])
    store.save(state)
    return Coordinator(state, github, store, lock)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("plan", "run", "resume"))
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--operation-id", default="")
    parser.add_argument("--retry-steps", type=json.loads, default=[])
    parser.add_argument("--recovery-runs", type=json.loads, default={})
    parser.add_argument("--reason", default="")
    parser.add_argument("--duration", type=int, default=2400)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    coordinator = None
    result = {"schemaVersion": 1, "requirement": "REQ-08-10", "status": "blocked"}
    try:
        plan = contract(json.loads(args.plan.read_text(encoding="utf-8")))
        if args.command == "plan":
            result = {"schemaVersion": 1, "kind": "plan-only", "status": "planned", "plan": plan, "graph": graph(plan)}
        else:
            require(1 <= args.duration <= 2400 and os.environ["GITHUB_REPOSITORY"] == "pknfelps/" + REPOSITORIES["infrastructure"]
                    and os.environ["GITHUB_REF"] == "refs/heads/" + ("develop" if plan["environment"] == "hom" else "main")
                    and os.environ["GITHUB_SHA"] == plan["revisions"]["infrastructure"], "Coordinator requires the selected Infrastructure branch revision.")
            run_url = f"https://github.com/{os.environ['GITHUB_REPOSITORY']}/actions/runs/{os.environ['GITHUB_RUN_ID']}"
            github = GitHub(os.environ["COORDINATOR_GITHUB_TOKEN"])
            lock = EnvironmentLock(plan["environment"], "mecanica-artifacts-121754142617-us-east-1", "121754142617")
            if args.command == "run":
                require(not args.operation_id and not args.retry_steps and not args.recovery_runs, "New operations cannot carry a recovery state.")
                coordinator = begin(plan, github, lock, run_url)
            else:
                require(str(UUID(args.operation_id)) == args.operation_id, "Select the operation to resume.")
                store = StateStore(plan["environment"], args.operation_id)
                state = store.load()
                require(state.get("plan") == plan, "Recovery contract differs; never change revisions inside an operation.")
                coordinator = Coordinator(state, github, store, lock)
                if state["status"] == "releasing":
                    coordinator.finish_release()
                    result = state
                elif state["status"] == "complete":
                    result = state
                else:
                    coordinator.resume(run_url, args.retry_steps, args.recovery_runs, args.reason)
            if result.get("status") != "complete":
                deadline = monotonic() + args.duration
                while True:
                    status = coordinator.tick()
                    if status != "waiting" or monotonic() + 15 >= deadline:
                        break
                    sleep(15)
                if status == "waiting":
                    coordinator.check_heads()
                    state = coordinator.state
                    state["continuation"] = {"status": "dispatching", "controllerRun": run_url}
                    coordinator.save()
                    try:
                        continuation = github.dispatch("infrastructure", "environment-cycle.yml", "develop" if plan["environment"] == "hom" else "main",
                            {"mode": "resume", "environment": plan["environment"], "operation": plan["operation"], "revisions": json.dumps(plan["revisions"]),
                             "operation_id": state["operation_id"], "expected_revision": plan["revisions"]["infrastructure"]})
                        state["continuation"].update(status="queued", run_id=continuation)
                    except Exception:
                        state["continuation"]["status"] = "uncertain"
                        state["status"] = "blocked"
                    coordinator.save()
                result = coordinator.state
    except Exception as error:
        result = coordinator.state if coordinator else result
        result.update(status="blocked", reason=str(error) if type(error) is ValueError else "CoordinatorStateOrAPIUnavailable")
        # In-memory reports are evidence only; never overwrite a conflicting/uncertain S3 checkpoint here.
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: result.get(key) for key in ("status", "operation_id", "reason")}))
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a", encoding="utf-8") as summary:
            summary.write(f"### Environment cycle: {result['status']}\n\n")
            for name, record in result.get("steps", {}).items():
                summary.write(f"- `{name}`: {record['status']}" + (f" — {record['url']}" if record.get("url") else "") + "\n")
    return 0 if result["status"] in ("planned", "waiting", "complete") else 1


if __name__ == "__main__":
    sys.exit(main())
