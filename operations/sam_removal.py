"""Read-only recovery inventory and bounded network checks for SAM removal."""
import argparse
from pathlib import Path
import re
import time

from environment_removal import ACCOUNT, REGION, Commands, QueryError, RemovalCheck, check_sam, report, rows


def recovery_plan(environment, commands):
    if commands.aws("sts", "get-caller-identity").get("Account") != ACCOUNT:
        raise QueryError("OtherAccount")
    boundary = check_sam(environment, "email", commands)
    if not boundary["stackPresent"] or any(item["state"] != "absent" for item in boundary["observations"]):
        raise QueryError("RecoveryBoundaryBlocked")
    name = f"mecanica-{environment}-email"
    stacks = rows(commands.aws("cloudformation", "describe-stacks", "--stack-name", name), "Stacks")
    if len(stacks) != 1 or stacks[0].get("StackName") != name or stacks[0].get("StackStatus") != "DELETE_FAILED":
        raise QueryError("RecoveryRequiresDeleteFailed")
    stack_id = stacks[0].get("StackId", "")
    if not re.fullmatch(rf"arn:aws:cloudformation:{REGION}:{ACCOUNT}:stack/{name}/[a-zA-Z0-9-]+", stack_id):
        raise QueryError("UnexpectedStackId")
    resources = rows(commands.aws("cloudformation", "list-stack-resources", "--stack-name", stack_id),
                     "StackResourceSummaries")
    candidates = [item for item in resources if item.get("LogicalResourceId") == "EmailFunctionOperationalEmail"]
    if len(candidates) != 1:
        raise QueryError("ExpectedEmailMappingMissing")
    candidate = candidates[0]
    mapping_id = candidate.get("PhysicalResourceId", "")
    if (candidate.get("ResourceType") != "AWS::Lambda::EventSourceMapping"
            or candidate.get("ResourceStatus") != "DELETE_FAILED"
            or not re.fullmatch(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}", mapping_id)):
        raise QueryError("UnexpectedEmailMapping")
    mappings = rows(commands.aws("lambda", "list-event-source-mappings"), "EventSourceMappings")
    identifiers = [item.get("UUID") for item in mappings]
    if any(not isinstance(value, str) or not value for value in identifiers):
        raise QueryError("InvalidMappingInventory")
    if mapping_id in identifiers:
        raise QueryError("EmailMappingStillPresent")
    return {"stackId": stack_id, "retainResources": ["EmailFunctionOperationalEmail"],
            "observations": [{"resource": f"EventSourceMapping/{mapping_id}", "state": "absent"}]}


def wait_network(environment, owner, commands, timeout=1200, interval=15):
    if owner not in ("auth", "email") or environment not in ("hom", "prd"):
        raise ValueError("Componente ou ambiente invalido.")
    if commands.aws("sts", "get-caller-identity").get("Account") != ACCOUNT:
        raise QueryError("OtherAccount")
    deadline = time.monotonic() + timeout
    while True:
        check = RemovalCheck(environment, commands, Path("unused-network-kubeconfig"))
        check.network(owner)
        observations = check.observations
        if any(item["state"] == "unknown" for item in observations):
            return {"observations": observations}
        if all(item["state"] == "absent" for item in observations):
            return {"observations": observations}
        if time.monotonic() >= deadline:
            return {"observations": observations, "timedOut": True}
        time.sleep(min(interval, max(0, deadline - time.monotonic())))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["recover-email", "wait-network"])
    parser.add_argument("--environment", choices=["hom", "prd"], required=True)
    parser.add_argument("--owner", choices=["auth", "email"], default="email")
    parser.add_argument("--report", required=True)
    args = parser.parse_args()
    stage = f"sam/{args.command}/{args.owner}"
    try:
        commands = Commands()
        if args.command == "recover-email":
            if args.owner != "email":
                raise ValueError("A retomada pertence somente a Email.")
            result = recovery_plan(args.environment, commands)
        else:
            result = wait_network(args.environment, args.owner, commands)
    except (ValueError, KeyError, TypeError, AttributeError, OSError) as error:
        result = {"observations": [{"resource": stage, "state": "unknown",
                  "reason": error.code if isinstance(error, QueryError) else "InvalidInputOrQuery"}]}
    return report(args.environment, stage, result, args.report)


if __name__ == "__main__":
    raise SystemExit(main())
