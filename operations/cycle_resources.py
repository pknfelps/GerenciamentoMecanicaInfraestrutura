"""Limit owner data provisioning plans; provision/update never silently destroys data."""
import argparse
import json
from pathlib import Path
import re

from cycle_model import require
from environment_removal import ACCOUNT, REGION, POLICY
from readiness import TABLES


def check(plan, component, environment):
    require(component in ("os", "catalogo-estoque", "pagamento") and environment in ("hom", "prd"), "Invalid resource owner.")
    require(not plan.get("errored") and isinstance(plan.get("resource_changes"), list)
            and plan.get("variables", {}).get("environment", {}).get("value") == environment, "Provisioning plan must declare the selected environment.")
    allowed = set(json.loads(POLICY.read_text(encoding="utf-8"))[component])
    names = {f"mecanica-{environment}-{component}-inbox", f"mecanica-{environment}-{component}-inbox-dlq"}
    if component == "pagamento":
        names.update(f"mecanica-{environment}-pagamento-{suffix}" for suffix in TABLES)
    for change in plan["resource_changes"]:
        if change.get("mode") == "data":
            continue
        address, delta = change["address"], change["change"]
        require(address.split("[", 1)[0] in allowed and delta["actions"] in (["no-op"], ["create"], ["update"]),
                "Plan changes shared/foreign resources or destroys/replaces data; review outside this provisioning operation.")
        for obj in (delta.get("before"), delta.get("after")):
            if not obj:
                continue
            if change["type"] in ("aws_sqs_queue", "aws_dynamodb_table"):
                require(obj.get("name") in names, "Plan resource name is outside the owner.")
            tags = obj.get("tags_all") or obj.get("tags") or {}
            require(tags.get("Environment", environment) == environment, "Plan belongs to another environment.")
            def inspect(value):
                if isinstance(value, dict):
                    for nested in value.values():
                        inspect(nested)
                elif isinstance(value, list):
                    for nested in value:
                        inspect(nested)
                elif isinstance(value, str):
                    if value.startswith("arn:aws:"):
                        parts = value.split(":", 5)
                        require(len(parts) == 6 and parts[3] in ("", REGION) and parts[4] in ("", ACCOUNT), "Plan references another account/region.")
                    other = "prd" if environment == "hom" else "hom"
                    require(not re.search(rf"(?:mecanica-|/mecanica/){other}(?:-|/)", value), "Plan references another environment.")
            inspect(obj)
    return {"result": "passed", "component": component, "environment": environment}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--component", required=True)
    parser.add_argument("--environment", required=True)
    args = parser.parse_args()
    print(json.dumps(check(json.loads(args.plan.read_text(encoding="utf-8")), args.component, args.environment)))
