"""Fixed owner graph and revision contracts for the environment coordinator."""
import hashlib
import json
import re

from environment_removal import ACCOUNT, REGION
from readiness import COMPONENTS, plan_for


REPOSITORIES = {
    "infrastructure": "GerenciamentoMecanicaInfraestrutura", "database": "GerenciamentoMecanicaBancoDados",
    "serverless": "GerenciamentoMecanicaServerless", "atendimento": "GerenciamentoMecanicaAtendimento",
    "os": "GerenciamentoMecanicaOS", "catalogo-estoque": "GerenciamentoMecanicaCatalogoEstoque",
    "pagamento": "GerenciamentoMecanicaPagamento",
}
SHA = re.compile(r"[a-f0-9]{40}")
CHECKS = {"base-ready", "data-ready", "applications-ready", "public-ready", "gateway-removed",
          "consumers-removed", "email-removed", "base-removable", "base-removed"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def contract(value):
    require(isinstance(value, dict) and set(value) == {"schemaVersion", "environment", "operation", "revisions"}
            and value["schemaVersion"] == 1 and value["environment"] in ("hom", "prd")
            and value["operation"] in ("provision", "update", "destroy"), "Invalid cycle contract.")
    require(isinstance(value["revisions"], dict) and set(value["revisions"]) == set(REPOSITORIES)
            and all(isinstance(sha, str) and SHA.fullmatch(sha) for sha in value["revisions"].values()), "Freeze all seven repository revisions.")
    return value


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def expanded_revisions(plan):
    values = dict(plan["revisions"])
    values.update(auth=values["serverless"], email=values["serverless"], compositor=values["os"])
    return values


def graph(plan):
    contract(plan)
    nodes = {}
    def node(name, owner, workflow, needs=(), **inputs):
        nodes[name] = {"owner": owner, "workflow": workflow, "needs": list(needs), "inputs": inputs,
                       "readonly": name in CHECKS}
    if plan["operation"] != "destroy":
        node("base", "infrastructure", "base-provision.yml")
        node("base-ready", "infrastructure", "verify-readiness.yml", ["base"], stage="base")
        node("database", "database", "database-provision.yml", ["base-ready"])
        for component in ("os", "catalogo-estoque", "pagamento"):
            node("resources-" + component, component, "deploy.yml", ["base-ready"], operation="provision-resources")
        node("email", "serverless", "serverless-deploy.yml", ["base-ready"], component="email")
        node("auth", "serverless", "serverless-deploy.yml", ["database", "email"], component="auth")
        node("atendimento", "atendimento", "deploy.yml", ["database"], operation="deploy")
        for component in ("os", "catalogo-estoque"):
            node(component, component, "deploy.yml", ["database", "resources-" + component], operation="deploy")
        node("pagamento", "pagamento", "deploy.yml", ["resources-pagamento"], operation="deploy")
        node("compositor", "os", "deploy-compositor.yml", ["atendimento", "os", "catalogo-estoque", "auth"], operation="deploy")
        node("data-ready", "infrastructure", "verify-readiness.yml", ["database", "email", *COMPONENTS], stage="data")
        node("applications-ready", "infrastructure", "verify-readiness.yml", ["data-ready", "auth"], stage="applications")
        node("gateway", "infrastructure", "gateway-provision.yml", ["applications-ready"])
        node("public-ready", "infrastructure", "verify-readiness.yml", ["gateway"], stage="public-entry")
    else:
        node("gateway", "infrastructure", "gateway-destroy.yml", phase4=True)
        node("gateway-removed", "infrastructure", "verify-removal.yml", ["gateway"], stage="gateway-removed")
        for component in COMPONENTS:
            node(component, "os" if component == "compositor" else component,
                 "destroy-compositor.yml" if component == "compositor" else "destroy.yml", ["gateway-removed"], phase="workload")
        node("auth", "serverless", "serverless-destroy.yml", ["gateway-removed"], component="auth")
        node("consumers-removed", "infrastructure", "verify-removal.yml", [*COMPONENTS, "auth"], stage="consumers-removed")
        node("email", "serverless", "serverless-destroy.yml", ["consumers-removed"], component="email")
        node("email-removed", "infrastructure", "verify-removal.yml", ["email"], stage="email-removed")
        for component in ("os", "catalogo-estoque", "pagamento"):
            node("resources-" + component, component, "destroy.yml", ["email-removed"], phase="resources")
        node("database", "database", "database-destroy.yml", ["email-removed"])
        node("base-removable", "infrastructure", "verify-removal.yml", ["database", "resources-os", "resources-catalogo-estoque", "resources-pagamento"], stage="base-ready")
        node("base", "infrastructure", "base-destroy.yml", ["base-removable"])
        node("base-removed", "infrastructure", "verify-removal.yml", ["base"], stage="base-removed")
    require(all(dep in nodes for item in nodes.values() for dep in item["needs"]), "Missing graph dependency.")
    return nodes


def readiness_expectations(state, stage):
    plan = state["plan"]
    facts = state["facts"]
    selected = {"schemaVersion": 1, "environment": plan["environment"], "base": facts["base"]}
    if stage != "base":
        selected.update(database={"revision": plan["revisions"]["database"]}, services={})
        for component in COMPONENTS:
            record = facts[component]
            selected["services"][component] = {"revision": expanded_revisions(plan)[component], "image": record["image"]}
            if component in ("atendimento", "os", "catalogo-estoque"):
                selected["services"][component]["schemaSha256"] = record["schemaSha256"]
    if stage in ("applications", "public-entry"):
        selected["functions"] = {name: facts[name] for name in ("auth", "email")}
    if stage == "public-entry":
        selected.update(gateway=facts["gateway"], componentRevisions={name: expanded_revisions(plan)[name] for name in ("auth", *COMPONENTS)})
    return plan_for(selected, stage)


def step_inputs(state, name):
    node = graph(state["plan"])[name]
    plan = state["plan"]
    result = {**node["inputs"], "environment": plan["environment"], "expected_revision": plan["revisions"][node["owner"]],
              "environment_lock": json.dumps(state["lease"], separators=(",", ":")),
              "operation_id": state["operation_id"], "operation_step": name}
    if node["workflow"] == "verify-readiness.yml":
        result["expectations"] = json.dumps(readiness_expectations(state, node["inputs"]["stage"]), separators=(",", ":"))
    if name == "gateway" and plan["operation"] != "destroy":
        result["component_revisions"] = json.dumps({component: expanded_revisions(plan)[component] for component in ("auth", *COMPONENTS)}, separators=(",", ":"))
    # Atendimento and Compositor only have the workload phase and do not expose phase in their dispatch UI.
    if plan["operation"] == "destroy" and name in ("atendimento", "compositor"):
        result.pop("phase", None)
    return result


def facts_from_documents(state, step, documents):
    """Select only public metadata from authoritative artifacts of the exact child run."""
    plan, revision = state["plan"], expanded_revisions(state["plan"]).get(step)
    if step in CHECKS or plan["operation"] == "destroy":
        if step in CHECKS:
            report = documents["readiness.json"] if step.endswith("ready") else documents["removal.json"]
            require(report.get("result") in ("ready", "passed") and report.get("environment") == plan["environment"]
                    and report.get("stage") == graph(plan)[step]["inputs"]["stage"], "Gate artifact does not prove the selected stage/environment.")
            if step.endswith("ready"):
                expected_hash = hashlib.sha256(json.dumps(readiness_expectations(state, graph(plan)[step]["inputs"]["stage"]), sort_keys=True).encode()).hexdigest()
                require(report.get("expectationsSha256") == expected_hash, "Gate expectations differ from the frozen operation.")
        return None
    if step == "base":
        report = documents["readiness.json"]
        require(report.get("result") == "ready" and report.get("stage") == "base" and report.get("environment") == plan["environment"]
                and report["expected"]["base"]["revision"] == plan["revisions"]["infrastructure"], "Base evidence differs from selected revision.")
        return report["expected"]["base"]
    if step == "database":
        record = documents["database-readiness.json"]
        require(record.get("sourceRevision") == plan["revisions"]["database"] and record.get("environment") == plan["environment"]
                and record.get("jobComplete") is True and record.get("jobUid"), "Database receipt does not prove selected Job completion.")
        return {"revision": plan["revisions"]["database"]}
    if step in COMPONENTS:
        record = documents["service-deploy.json"]
        require(record.get("commit") == revision and record.get("environment") == plan["environment"] and record.get("deployment") == f"{step}/{step}"
                and record.get("rollout") == "verified" and record.get("repository") == f"pknfelps/{REPOSITORIES['os' if step == 'compositor' else step]}", "Service deployment record differs from selected owner/revision.")
        image = record.get("image", "")
        require(re.fullmatch(rf"{ACCOUNT}\.dkr\.ecr\.{REGION}\.amazonaws\.com/mecanica/{step}@sha256:[a-f0-9]{{64}}", image), "Image record is not immutable.")
        result = {"image": image}
        if step in ("atendimento", "os", "catalogo-estoque"):
            schema = documents["schema-readiness.json"]
            require(schema.get("sourceRevision") == revision and schema.get("component") == step and schema.get("environment") == plan["environment"]
                    and schema.get("jobComplete") is True and schema.get("schemaAndSeedVerified") is True and re.fullmatch(r"[a-f0-9]{64}", schema.get("schemaSha256", "")), "Service initialization receipt differs.")
            result["schemaSha256"] = schema["schemaSha256"]
        return result
    if step in ("auth", "email"):
        record = documents["serverless-deploy.json"]
        require(record.get("artifactCommit") == plan["revisions"]["serverless"] and record.get("environment") == plan["environment"]
                and record.get("component") == step and re.fullmatch(r"[1-9][0-9]*", record.get("version", "")), "Lambda record differs from selected artifact.")
        result = {"revision": plan["revisions"]["serverless"], "version": record["version"]}
        if step == "auth":
            require(re.fullmatch(r"[1-9][0-9]*", record.get("authorizerVersion", "")), "Authorizer version missing.")
            result["authorizerVersion"] = record["authorizerVersion"]
        return result
    if step == "gateway":
        report = documents["gateway-readiness.json"]
        require(report.get("result") == "ready" and report.get("environment") == plan["environment"]
                and report["expected"]["componentRevisions"] == {component: expanded_revisions(plan)[component] for component in ("auth", *COMPONENTS)}, "Gateway proof differs from selected revisions.")
        return report["expected"]["gateway"]
    if step.startswith("resources-"):
        report = documents["owner-data-readiness.json"]
        require(report.get("result") == "ready" and report.get("environment") == plan["environment"]
                and report["expected"]["component"] == step.removeprefix("resources-")
                and report["expected"]["revision"] == plan["revisions"][step.removeprefix("resources-")], "Owner data resources did not pass readiness.")
        return None
    raise ValueError("Unknown fact producer.")
