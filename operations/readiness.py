"""Read-only, version-aware readiness gates. This module never provisions resources."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sys

from environment_removal import ACCOUNT, REGION, Commands, QueryError, rows
from service_deploy import check_rollout


ROOT = Path(__file__).resolve().parents[1]
COMPONENTS = ("atendimento", "os", "catalogo-estoque", "pagamento", "compositor")
POSTGRES = COMPONENTS[:3]
NAMESPACES = (*COMPONENTS, "observability", "database-init", "default", "smtp4dev")
STAGES = ("base", "data", "applications", "public-entry")
SHA = re.compile(r"[a-f0-9]{40}")
HASH = re.compile(r"[a-f0-9]{64}")
TABLES = {"quotes": {"QuoteDecisionWait"}, "charges": {"ChargesByOrder"}, "payments": set(),
          "order-charge-state": set(), "integration-events": {"OutboxWork", "NotificationWork"}}


class NotReady(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise NotReady(message)


def timestamp(value):
    require(isinstance(value, str), "Completion timestamp missing.")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    require(parsed.tzinfo is not None, "Completion timestamp must include a timezone.")
    return value


def plan_for(raw, stage):
    require(isinstance(raw, dict) and raw.get("schemaVersion") == 1 and raw.get("environment") in ("hom", "prd"), "Invalid readiness contract.")
    require(stage in (*STAGES, "owner-data", "gateway"), "Invalid readiness stage.")
    allowed = {"schemaVersion", "environment", "base", "database", "services", "functions", "gateway", "componentRevisions", "component", "revision"}
    require(set(raw) <= allowed, "Unknown readiness contract field.")
    if stage == "owner-data":
        require(raw.get("component") in ("os", "catalogo-estoque", "pagamento") and SHA.fullmatch(raw.get("revision", "")), "Invalid data owner/revision.")
        return raw
    if stage == "gateway":
        validate_gateway_plan(raw)
        return raw
    require(SHA.fullmatch(raw.get("base", {}).get("revision", "")) and
            re.fullmatch(r"1\.[0-9]+", raw["base"].get("kubernetesVersion", "")), "Select the expected base revision and Kubernetes version.")
    require(set(raw["base"]) == {"revision", "kubernetesVersion"}, "Unknown base contract field.")
    if STAGES.index(stage) >= 1:
        require(SHA.fullmatch(raw.get("database", {}).get("revision", "")), "Select the database revision.")
        require(set(raw["database"]) == {"revision"}, "Unknown database contract field.")
        require(set(raw.get("services", {})) == set(COMPONENTS), "Select all five component revisions.")
        for component, expected in raw["services"].items():
            require(SHA.fullmatch(expected.get("revision", "")), "Invalid component revision.")
            require(set(expected) <= ({"revision", "schemaSha256", "image"} if component in POSTGRES else {"revision", "image"}), "Unknown component contract field.")
            if component in POSTGRES:
                require(HASH.fullmatch(expected.get("schemaSha256", "")), "Select the service-owned SQL hash.")
    if STAGES.index(stage) >= 2:
        for component, expected in raw["services"].items():
            require(re.fullmatch(rf"{ACCOUNT}\.dkr\.ecr\.{REGION}\.amazonaws\.com/mecanica/{component}@sha256:[a-f0-9]{{64}}", expected.get("image", "")), "Select the immutable component image.")
        require(set(raw.get("functions", {})) == {"auth", "email"}, "Select Auth and Email revisions/versions.")
        for name, expected in raw["functions"].items():
            require(set(expected) <= ({"revision", "version", "authorizerVersion"} if name == "auth" else {"revision", "version"}), "Unknown function contract field.")
            require(SHA.fullmatch(expected.get("revision", "")) and re.fullmatch(r"[1-9][0-9]*", expected.get("version", "")), "Invalid Lambda revision/version.")
            if name == "auth":
                require(re.fullmatch(r"[1-9][0-9]*", expected.get("authorizerVersion", "")), "Select the Authorizer version.")
    if stage == "public-entry":
        validate_gateway_plan(raw)
    return raw


def validate_gateway_plan(plan):
    gateway = plan.get("gateway", {})
    require(set(gateway) == {"apiId", "deploymentId", "vpcLinkId"}, "Unknown Gateway contract field.")
    require(all(isinstance(gateway.get(key), str) and re.fullmatch(r"[a-z0-9]{1,24}", gateway[key])
                for key in ("apiId", "deploymentId", "vpcLinkId")), "Select API, deployment and VPC Link identifiers.")
    require(set(plan.get("componentRevisions", {})) == {"auth", *COMPONENTS} and
            all(isinstance(sha, str) and SHA.fullmatch(sha) for sha in plan["componentRevisions"].values()), "Select the complete Gateway component revision map.")
    if plan.get("services"):
        require(all(plan["componentRevisions"][component] == expected["revision"] for component, expected in plan["services"].items())
                and plan["componentRevisions"]["auth"] == plan["functions"]["auth"]["revision"], "Gateway and application revisions differ.")


def completed_job(job, revision, checksum=None, namespace=None):
    metadata, spec, status = job["metadata"], job["spec"], job.get("status", {})
    conditions = {c["type"] for c in status.get("conditions", []) if c.get("status") == "True"}
    require(job.get("kind") == "Job" and metadata.get("uid") and not metadata.get("deletionTimestamp")
            and metadata.get("annotations", {}).get("mecanica/source-sha") == revision
            and (namespace is None or metadata.get("namespace") == namespace)
            and "Complete" in conditions and not conditions.intersection({"Failed", "FailureTarget"})
            and status.get("succeeded") == spec.get("completions", 1) == 1
            and not status.get("active") and not spec.get("suspend"), "Initialization Job is incomplete or from another revision.")
    if checksum is not None:
        require(HASH.fullmatch(checksum) and metadata["annotations"].get("mecanica/schema-sha256") == checksum,
                "Initialization Job SQL hash differs.")
    timestamp(status.get("completionTime"))
    return {"schemaVersion": 1, "sourceRevision": revision, "jobUid": metadata["uid"],
            "jobComplete": True, "completedAt": status["completionTime"], **({"schemaSha256": checksum} if checksum else {})}


def receipt(configmap, namespace, name):
    require(configmap.get("kind") == "ConfigMap" and configmap["metadata"].get("namespace") == namespace
            and configmap["metadata"].get("name") == name and not configmap["metadata"].get("deletionTimestamp"), "Readiness receipt missing or being deleted.")
    value = json.loads(configmap["data"]["receipt.json"])
    require(value.get("schemaVersion") == 1, "Invalid receipt version.")
    return value


def platform_receipt(job, target, revision, environment):
    evidence = completed_job(job, revision, namespace="database-init")
    evidence.update(environment=environment, initializationTargetSha256=hashlib.sha256(
        json.dumps(target, sort_keys=True).encode()).hexdigest())
    return evidence


def deployment_ready(obj):
    metadata, spec, status = obj["metadata"], obj["spec"], obj.get("status", {})
    replicas = spec.get("replicas", 1)
    require(not metadata.get("deletionTimestamp") and replicas > 0 and status.get("observedGeneration") == metadata["generation"]
            and status.get("updatedReplicas") == replicas and status.get("availableReplicas") == replicas,
            "Deployment is not ready at its current generation.")


class Readiness:
    def __init__(self, plan, commands, kubeconfig, stage):
        self.plan = plan_for(plan, stage)
        self.commands, self.kubeconfig, self.stage = commands, str(kubeconfig), stage
        self.environment = plan["environment"]
        self.prefix = f"mecanica-{self.environment}"
        expected = {"schemaVersion": 1, "environment": plan["environment"]}
        if stage == "owner-data":
            expected.update(component=plan["component"], revision=plan["revision"])
        elif stage == "gateway":
            expected.update(gateway=plan["gateway"], componentRevisions=plan["componentRevisions"])
        else:
            expected["base"] = plan["base"]
            if STAGES.index(stage) >= 1:
                expected["database"] = plan["database"]
                expected["services"] = {component: {key: value for key, value in selected.items()
                    if key in (("revision", "schemaSha256", "image") if STAGES.index(stage) >= 2 else ("revision", "schemaSha256"))}
                    for component, selected in plan["services"].items()}
            if STAGES.index(stage) >= 2:
                expected["functions"] = plan["functions"]
            if stage == "public-entry":
                expected.update(gateway=plan["gateway"], componentRevisions=plan["componentRevisions"])
        self.report = {"schemaVersion": 1, "requirement": "REQ-09-12", "stage": stage,
                       "environment": self.environment, "result": "blocked", "checks": [],
                       "expectationsSha256": hashlib.sha256(json.dumps(plan, sort_keys=True).encode()).hexdigest(),
                       "expected": expected, "startedAt": datetime.now(timezone.utc).isoformat()}

    def check(self, label, verify):
        row = {"resource": label, "result": "ready"}
        try:
            detail = verify()
            if detail is not None:
                row["observed"] = detail
        except NotReady as error:
            row.update(result="not-ready", reason=str(error))
        except Exception as error:
            row.update(result="unknown", reason=error.code if isinstance(error, QueryError) else "InvalidOrUnavailableObservation")
        self.report["checks"].append(row)

    def kube(self, namespace, kind, name=None):
        require(namespace in NAMESPACES and kind in ("configmap", "serviceaccount", "deployment", "replicasets", "pods", "job"), "Unexpected Kubernetes read.")
        args = ["kubectl", "--kubeconfig", self.kubeconfig, "--request-timeout=20s", "-n", namespace, "get", kind]
        if name:
            args.append(name)
        value = json.loads(self.commands.text([*args, "-o", "json"]))
        if value.get("metadata", {}).get("continue"):
            raise QueryError("IncompletePagination")
        return value

    def base(self):
        cluster = f"{self.prefix}-eks"
        def eks():
            obj = self.commands.aws("eks", "describe-cluster", "--name", cluster)["cluster"]
            require(obj.get("status") == "ACTIVE" and obj.get("version") == self.plan["base"]["kubernetesVersion"]
                    and obj.get("arn") == f"arn:aws:eks:{REGION}:{ACCOUNT}:cluster/{cluster}", "EKS is not ACTIVE at the selected version.")
            return {"version": obj["version"]}
        self.check("base/EKS", eks)
        def nodegroup():
            obj = self.commands.aws("eks", "describe-nodegroup", "--cluster-name", cluster, "--nodegroup-name", cluster + "-nodes")["nodegroup"]
            require(obj.get("status") == "ACTIVE" and obj.get("clusterName") == cluster and obj.get("nodegroupName") == cluster + "-nodes"
                    and obj.get("scalingConfig", {}).get("desiredSize", 0) > 0 and not obj.get("health", {}).get("issues")
                    and obj.get("version") == self.plan["base"]["kubernetesVersion"], "Node group is not active/healthy at the selected version.")
        self.check("base/nodegroup", nodegroup)
        for addon in ("vpc-cni", "eks-pod-identity-agent", "metrics-server"):
            def verify(addon=addon):
                obj = self.commands.aws("eks", "describe-addon", "--cluster-name", cluster, "--addon-name", addon)["addon"]
                require(obj.get("status") == "ACTIVE" and obj.get("addonName") == addon and not obj.get("health", {}).get("issues"), "Required EKS addon is not active/healthy.")
            self.check("base/addon/" + addon, verify)
        for namespace in NAMESPACES:
            def namespace_ready(namespace=namespace):
                obj = self.kube(namespace, "serviceaccount", "default")
                require(obj.get("kind") == "ServiceAccount" and obj["metadata"].get("namespace") == namespace
                        and obj["metadata"].get("name") == "default" and not obj["metadata"].get("deletionTimestamp"), "Namespace default ServiceAccount is unavailable.")
            self.check("base/namespace/" + namespace, namespace_ready)
        def source():
            obj = receipt(self.kube("observability", "configmap", "platform-readiness"), "observability", "platform-readiness")
            require(obj.get("sourceRevision") == self.plan["base"]["revision"] and obj.get("environment") == self.environment,
                    "Base receipt differs from the selected revision/environment.")
            return {"revision": obj["sourceRevision"]}
        self.check("base/revision", source)
        for namespace, name in (("observability", "otel-collector"), ("smtp4dev", "smtp4dev")):
            self.check("base/" + name, lambda namespace=namespace, name=name: deployment_ready(self.kube(namespace, "deployment", name)))

    def postgres(self):
        def platform():
            names = [f"/mecanica/{self.environment}/database/v2/{field}" for field in ("initialization-target", "initialized")]
            metadata = [self.commands.aws("ssm", "get-parameter", "--name", name, "--no-with-decryption")["Parameter"] for name in names]
            require(all(obj.get("Name") == name and obj.get("Type") == "String" for obj, name in zip(metadata, names)), "Database metadata boundary differs.")
            target, initialized = [json.loads(obj["Value"]) for obj in metadata]
            require(initialized.get("commit") == self.plan["database"]["revision"] and
                    {key: value for key, value in initialized.items() if key != "commit"} == target,
                    "Database initialization target/receipt differs from the selected revision.")
            require(target.get("operationalVersion") == "2.1.0" and target.get("identityVersion") == "1.0.0"
                    and all(HASH.fullmatch(target.get(key, "")) for key in ("operationalSha256", "identitySha256"))
                    and target.get("serviceDatabases") == {name: "mecanica_" + name.replace("-", "_") for name in POSTGRES}, "Unexpected initialized database/schema set.")
            rds = rows(self.commands.aws("rds", "describe-db-instances", "--db-instance-identifier", self.prefix + "-postgres"), "DBInstances")
            require(len(rds) == 1 and rds[0].get("DBInstanceStatus") == "available"
                    and rds[0].get("DBInstanceIdentifier") == self.prefix + "-postgres"
                    and rds[0].get("DbiResourceId") == target.get("instanceId")
                    and rds[0].get("DBInstanceArn") == f"arn:aws:rds:{REGION}:{ACCOUNT}:db:{self.prefix}-postgres", "RDS is unavailable or differs from the initialized instance.")
            evidence = receipt(self.kube("database-init", "configmap", "database-readiness"), "database-init", "database-readiness")
            require(evidence.get("sourceRevision") == self.plan["database"]["revision"] and evidence.get("environment") == self.environment
                    and evidence.get("jobComplete") is True and evidence.get("jobUid") and evidence.get("initializationTargetSha256") ==
                    hashlib.sha256(json.dumps(target, sort_keys=True).encode()).hexdigest(), "Database Job receipt differs from its initialization target/revision.")
            timestamp(evidence.get("completedAt"))
            self.database_target_sha256 = hashlib.sha256(json.dumps(target, sort_keys=True).encode()).hexdigest()
            return {"revision": evidence["sourceRevision"], "jobUid": evidence["jobUid"]}
        self.check("data/postgresql-platform", platform)
        for component in POSTGRES:
            def verify(component=component):
                expected = self.plan["services"][component]
                obj = receipt(self.kube(component, "configmap", "schema-readiness"), component, "schema-readiness")
                require(obj.get("sourceRevision") == expected["revision"] and obj.get("schemaSha256") == expected["schemaSha256"]
                        and obj.get("environment") == self.environment and obj.get("component") == component and obj.get("jobUid")
                        and obj.get("initializationTargetSha256") == self.database_target_sha256
                        and obj.get("jobComplete") is True and obj.get("schemaAndSeedVerified") is True and obj.get("applicationAccessVerified") is True,
                        "Service schema/seed receipt is missing or from another SQL/revision/environment.")
                timestamp(obj.get("completedAt"))
                return {"revision": obj["sourceRevision"], "schemaSha256": obj["schemaSha256"], "jobUid": obj["jobUid"]}
            self.check("data/schema/" + component, verify)

    def queues(self, only=None):
        mapping = json.loads((ROOT / "config/sqs-queues.json").read_text(encoding="utf-8"))
        for component, queue in mapping["queues"].items():
            if only is not None and component != only:
                continue
            def verify(component=component, queue=queue):
                objects = []
                for suffix in (queue["name_suffix"], queue["dlq_suffix"]):
                    name = self.prefix + "-" + suffix
                    url = self.commands.aws("sqs", "get-queue-url", "--queue-name", name, "--queue-owner-aws-account-id", ACCOUNT)["QueueUrl"]
                    require(url == f"https://sqs.{REGION}.amazonaws.com/{ACCOUNT}/{name}", "Unexpected queue owner/URL.")
                    attrs = self.commands.aws("sqs", "get-queue-attributes", "--queue-url", url, "--attribute-names", "All")["Attributes"]
                    require(attrs.get("QueueArn") == f"arn:aws:sqs:{REGION}:{ACCOUNT}:{name}" and attrs.get("FifoQueue", "false") == "false"
                            and attrs.get("SqsManagedSseEnabled") == "true", "Queue must be the encrypted Standard destination of this environment.")
                    objects.append(attrs)
                source, dlq = objects
                policy, allowed = json.loads(source["RedrivePolicy"]), json.loads(dlq["RedriveAllowPolicy"])
                require(int(policy["maxReceiveCount"]) == mapping["max_receive_count"] and policy.get("deadLetterTargetArn") == dlq["QueueArn"]
                        and allowed.get("redrivePermission") == "byQueue" and allowed.get("sourceQueueArns") == [source["QueueArn"]], "Queue/DLQ bindings or receive limit differ.")
                require(all(int(source[field]) == mapping[setting] for field, setting in (("VisibilityTimeout", "visibility_timeout_seconds"),
                            ("ReceiveMessageWaitTimeSeconds", "receive_wait_time_seconds"), ("MessageRetentionPeriod", "message_retention_seconds")))
                        and int(dlq["MessageRetentionPeriod"]) == mapping["dlq_retention_seconds"], "Queue timing/retention differs from the versioned map.")
            self.check("data/SQS/" + component, verify)

    def dynamodb(self):
        for suffix, indexes in TABLES.items():
            def verify(suffix=suffix, indexes=indexes):
                name = f"{self.prefix}-pagamento-{suffix}"
                obj = self.commands.aws("dynamodb", "describe-table", "--table-name", name)["Table"]
                require(obj.get("TableStatus") == "ACTIVE" and obj.get("TableName") == name and obj.get("TableArn") == f"arn:aws:dynamodb:{REGION}:{ACCOUNT}:table/{name}", "Payment table is unavailable or from another environment.")
                actual = obj.get("GlobalSecondaryIndexes", [])
                require(isinstance(actual, list) and len(actual) == len(indexes) and {index.get("IndexName") for index in actual} == indexes
                        and all(index.get("IndexStatus") == "ACTIVE" and index.get("Backfilling", False) is False for index in actual), "Payment secondary index is missing, backfilling or not ACTIVE.")
            self.check("data/DynamoDB/" + suffix, verify)

    def applications(self):
        for component, expected in self.plan["services"].items():
            def verify(component=component, expected=expected):
                deployment = self.kube(component, "deployment", component)
                require(not deployment["metadata"].get("deletionTimestamp"), "Deployment is terminating.")
                replica_sets = rows(self.kube(component, "replicasets"), "items")
                active_pods = rows(self.kube(component, "pods"), "items")
                try:
                    revision, pods = check_rollout(deployment, replica_sets, active_pods, component, expected["revision"], expected["image"])
                except ValueError:
                    raise NotReady("Workload rollout differs from the selected revision/digest/readiness.") from None
                return {"revision": expected["revision"], "image": expected["image"], "deploymentRevision": revision, "readyPods": pods}
            self.check("applications/EKS/" + component, verify)
        for component, expected in self.plan["functions"].items():
            def verify(component=component, expected=expected):
                name = self.prefix + "-" + component
                stack = rows(self.commands.aws("cloudformation", "describe-stacks", "--stack-name", name), "Stacks")
                require(len(stack) == 1 and stack[0].get("StackName") == name and stack[0].get("StackStatus") in ("CREATE_COMPLETE", "UPDATE_COMPLETE")
                        and {p["ParameterKey"]: p["ParameterValue"] for p in stack[0]["Parameters"]}.get("ArtifactCommit") == expected["revision"], "Lambda stack is not complete at the selected artifact revision.")
                outputs = {row["OutputKey"]: row["OutputValue"] for row in stack[0]["Outputs"]}
                versions = [(name, expected["version"], outputs.get("FunctionVersion"))]
                if component == "auth":
                    versions.append((self.prefix + "-jwt-authorizer", expected["authorizerVersion"], outputs.get("AuthorizerVersion")))
                for function, version, stack_version in versions:
                    require(version == stack_version, "Published Lambda version differs from the selected stack output.")
                    alias = self.commands.aws("lambda", "get-alias", "--function-name", function, "--name", "live")
                    arn = f"arn:aws:lambda:{REGION}:{ACCOUNT}:function:{function}"
                    require(alias.get("AliasArn") == arn + ":live" and alias.get("FunctionVersion") == version
                            and not alias.get("RoutingConfig", {}).get("AdditionalVersionWeights"), "Live alias differs or has weighted routing.")
                    config = self.commands.aws("lambda", "get-function-configuration", "--function-name", function, "--qualifier", version)
                    require(config.get("FunctionArn") == arn + ":" + version and config.get("Version") == version and config.get("State") == "Active"
                            and config.get("LastUpdateStatus", "Successful") == "Successful", "Published Lambda is not active/successful at the selected version.")
                return {"revision": expected["revision"], "version": expected["version"], **({"authorizerVersion": expected["authorizerVersion"]} if component == "auth" else {})}
            self.check("applications/Lambda/" + component, verify)

    def gateway(self):
        expected = self.plan["gateway"]
        def verify():
            api_id = expected["apiId"]
            api = self.commands.aws("apigateway", "get-rest-api", "--rest-api-id", api_id)
            require(api.get("id") == api_id and api.get("name") == self.prefix + "-gateway"
                    and api.get("tags", {}).get("Environment") == self.environment, "Gateway API is outside the selected environment.")
            stage = self.commands.aws("apigateway", "get-stage", "--rest-api-id", api_id, "--stage-name", self.environment)
            require(stage.get("stageName") == self.environment and stage.get("deploymentId") == expected["deploymentId"]
                    and stage.get("variables", {}).get("vpcLinkId") == expected["vpcLinkId"]
                    and not stage.get("canarySettings", {}).get("percentTraffic", 0), "Stage/deployment/VPC Link differs or canary traffic is active.")
            link = self.commands.aws("apigatewayv2", "get-vpc-link", "--vpc-link-id", expected["vpcLinkId"])
            require(link.get("VpcLinkId") == expected["vpcLinkId"] and link.get("VpcLinkStatus") == "AVAILABLE", "Gateway VPC Link is unavailable.")
            deployment = self.commands.aws("apigateway", "get-deployment", "--rest-api-id", api_id,
                                           "--deployment-id", expected["deploymentId"], "--embed", "apisummary")
            require(deployment.get("id") == expected["deploymentId"], "Gateway deployment identity differs.")
            summary = deployment["apiSummary"]
            observed = {f"{verb.upper()} {path}": method.get("authorizationType") for path, methods in summary.items() for verb, method in methods.items()}
            mapping = json.loads((ROOT / "config/public-routes.json").read_text(encoding="utf-8"))
            routes = {route: "CUSTOM" if roles else "NONE" for obj in mapping.values() for route, roles in obj["routes"].items()}
            # Match gateway/contracts.tf: one canonical variable child per resource path.
            def public_route(route):
                method, path = route.split(" ", 1)
                if route not in mapping["auth"]["routes"]:
                    path = "/".join(f"{{path{index}}}" if re.fullmatch(r"\{[^{}]+\}", segment) else segment
                                    for index, segment in enumerate(path.split("/")))
                return method + " " + path
            routes = {public_route(route): authorization for route, authorization in routes.items()}
            require(observed == routes, "Deployed Gateway routes/authorization differ from the complete route map.")
            parameter_name = f"/mecanica/{self.environment}/gateway/v2/public-openapi-keys"
            parameter = self.commands.aws("ssm", "get-parameter", "--name", parameter_name, "--no-with-decryption")["Parameter"]
            require(parameter.get("Name") == parameter_name and parameter.get("Type") == "String" and
                    json.loads(parameter["Value"]) == {name: f"contracts/{name}/{sha}/openapi.json" for name, sha in self.plan["componentRevisions"].items()},
                    "Gateway contract catalog differs from the selected component revisions.")
            return {"apiId": api_id, "deploymentId": expected["deploymentId"], "routes": len(routes),
                    "endpoint": f"https://{api_id}.execute-api.{REGION}.amazonaws.com/{self.environment}"}
        self.check("public-entry/Gateway", verify)

    def run(self):
        if self.stage == "owner-data":
            self.queues(self.plan["component"])
            if self.plan["component"] == "pagamento":
                self.dynamodb()
        elif self.stage == "gateway":
            self.gateway()
        else:
            for stage in STAGES[:STAGES.index(self.stage) + 1]:
                if stage == "base":
                    self.base()
                elif stage == "data":
                    self.postgres()
                    self.queues()
                    self.dynamodb()
                elif stage == "applications":
                    self.applications()
                else:
                    self.gateway()
                if any(row["result"] != "ready" for row in self.report["checks"]):
                    self.report["blockedAt"] = stage
                    break
        self.report["result"] = "ready" if self.report["checks"] and all(row["result"] == "ready" for row in self.report["checks"]) else "blocked"
        self.report["finishedAt"] = datetime.now(timezone.utc).isoformat()
        return self.report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=(*STAGES, "owner-data", "gateway"))
    parser.add_argument("--expected", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    report = {"schemaVersion": 1, "requirement": "REQ-09-12", "stage": args.stage, "result": "blocked", "checks": [], "startedAt": datetime.now(timezone.utc).isoformat()}
    try:
        plan = plan_for(json.loads(args.expected.read_text(encoding="utf-8")), args.stage)
        commands = Commands()
        identity = commands.aws("sts", "get-caller-identity")
        require(identity.get("Account") == ACCOUNT, "Unexpected AWS account.")
        environment = plan["environment"]
        roles = [f"mecanica-{environment}-readiness-check-github"]
        if args.stage == "owner-data":
            roles = [f"mecanica-{environment}-{plan['component']}-github"]
        elif args.stage == "gateway":
            roles = [f"mecanica-{environment}-gateway-github"]
        require(any(re.fullmatch(rf"arn:aws:sts::{ACCOUNT}:assumed-role/{role}/[A-Za-z0-9_+=,.@-]+", identity.get("Arn", "")) for role in roles), "Unexpected readiness identity.")
        check = Readiness(plan, commands, os.environ.get("KUBECONFIG", ""), args.stage)
        report = check.run()
        report.update(callerArn=identity["Arn"], infrastructureRevision=os.environ.get("READINESS_TOOLS_REVISION", ""))
    except Exception as error:
        report["reason"] = str(error) if isinstance(error, NotReady) else "InvalidOrUnavailableObservation"
    report["finishedAt"] = datetime.now(timezone.utc).isoformat()
    repository = os.environ.get("GITHUB_REPOSITORY", "")
    run_id, attempt = os.environ.get("GITHUB_RUN_ID", ""), os.environ.get("GITHUB_RUN_ATTEMPT", "")
    if re.fullmatch(r"pknfelps/GerenciamentoMecanica(?:Infraestrutura|OS|Atendimento|CatalogoEstoque|Pagamento)", repository) and re.fullmatch(r"[1-9][0-9]*", run_id) and re.fullmatch(r"[1-9][0-9]*", attempt):
        report["workflowRun"] = f"https://github.com/{repository}/actions/runs/{run_id}/attempts/{attempt}"
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a", encoding="utf-8") as summary:
            summary.write(f"### REQ-09-12 / {args.stage}: {report['result']}\n\n")
            for row in report["checks"]:
                summary.write(f"- `{row['resource']}`: {row['result']}\n")
    print(json.dumps(report))
    return 0 if report["result"] == "ready" else 1


if __name__ == "__main__":
    sys.exit(main())
