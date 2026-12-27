"""Owner-side lease acquisition/verification. Never release an inherited lease."""
import argparse
import json
import os
from pathlib import Path
import re
import sys

from environment_lock import EnvironmentLock
from cycle_model import REPOSITORIES, SHA, require


OWNERS = {"base": "infrastructure", "gateway": "infrastructure", "database": "database", "auth": "serverless", "email": "serverless",
          "atendimento": "atendimento", "os": "os", "catalogo-estoque": "catalogo-estoque", "pagamento": "pagamento", "compositor": "os"}


def selection(environment, component, expected, context):
    require(environment in ("hom", "prd") and component in OWNERS, "Invalid lease environment/owner.")
    require(context["GITHUB_REPOSITORY"] == "pknfelps/" + REPOSITORIES[OWNERS[component]]
            and context["GITHUB_REF"] == "refs/heads/" + ("develop" if environment == "hom" else "main")
            and SHA.fullmatch(context["GITHUB_SHA"]), "Lease requires the owning repository and environment branch.")
    require(not expected or SHA.fullmatch(expected) and expected == context["GITHUB_SHA"], "Branch advanced beyond the selected revision.")
    return "infrastructure" if component in ("base", "gateway") else "serverless" if component in ("auth", "email") else component


def operate(command, environment, component, operation, inherited, expected, context, lock):
    key = selection(environment, component, expected, context)
    require(operation in ("provision", "deploy", "destroy"), "Invalid lease operation.")
    if command == "acquire" and not inherited:
        run = f"https://github.com/{context['GITHUB_REPOSITORY']}/actions/runs/{context['GITHUB_RUN_ID']}/attempts/{context['GITHUB_RUN_ATTEMPT']}"
        receipt = lock.acquire(operation, run, {key: context["GITHUB_SHA"]})
        return receipt, receipt
    require(inherited, "An operation lease is required before mutation.")
    receipt = lock.verify(inherited, (key, context["GITHUB_SHA"]))
    require((receipt["operation"] == "destroy") == (operation == "destroy"), "Lease operation differs from the requested owner action.")
    if command == "release":
        # Only the workflow that acquired a standalone lease can release it.
        current_run = f"https://github.com/{context['GITHUB_REPOSITORY']}/actions/runs/{context['GITHUB_RUN_ID']}/attempts/{context['GITHUB_RUN_ATTEMPT']}"
        require(receipt["run_url"] == current_run, "Inherited lease release is reserved to its coordinator.")
        lock.release(inherited)
    return receipt, None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("acquire", "verify", "release", "select"))
    parser.add_argument("--environment", required=True)
    parser.add_argument("--component", required=True)
    parser.add_argument("--operation", choices=("provision", "deploy", "destroy"), required=True)
    parser.add_argument("--expected", default="")
    parser.add_argument("--receipt", default="")
    args = parser.parse_args()
    try:
        selection(args.environment, args.component, args.expected, os.environ)
        if args.command == "select":
            return 0
        lock = EnvironmentLock(args.environment, "mecanica-artifacts-121754142617-us-east-1", "121754142617")
        inherited = json.loads(args.receipt) if args.receipt else None
        receipt, owned = operate(args.command, args.environment, args.component, args.operation, inherited, args.expected, os.environ, lock)
        if args.command == "acquire":
            with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output:
                output.write("receipt=" + json.dumps(receipt, separators=(",", ":")) + "\n")
                output.write("owned_receipt=" + (json.dumps(owned, separators=(",", ":")) if owned else "") + "\n")
    except Exception as error:
        print("::error::" + (str(error) if type(error) is ValueError else "Lease verification unavailable."), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
