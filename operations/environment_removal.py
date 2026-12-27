"""Read-only removal checks and destruction-plan boundaries for environment owners."""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory


ACCOUNT = "121754142617"
REGION = "us-east-1"
COMPONENTS = ("atendimento", "os", "catalogo-estoque", "pagamento", "compositor")
PRESERVED = ["shared/bootstrap", "versioned-artifacts", "ECR-images", "shared/newrelic"]
POLICY = Path(__file__).with_name("removal-policy.json")
QUEUE_MAP = Path(__file__).resolve().parents[1] / "config/sqs-queues.json"
STAGES = ("gateway-removed", "consumers-removed", "email-prereqs", "base-ready", "base-removed",
          "auth-removed", "email-removed", "postgresql-removed", "os-removed", "catalogo-estoque-removed", "pagamento-removed")


class QueryError(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


class Commands:
    def __init__(self, run=subprocess.run):
        self.run = run

    def text(self, arguments):
        try:
            result = self.run(arguments, capture_output=True, text=True,
                              timeout=360 if arguments[0] == "kubectl" and "delete" in arguments else 90)
        except (OSError, subprocess.SubprocessError):
            raise QueryError("CommandUnavailableOrTimeout") from None
        if result.returncode:
            code = re.search(r"An error occurred \(([A-Za-z0-9_.]+)\)", result.stderr or "")
            if code and code[1] == "ValidationError" and arguments[:3] == ["aws", "cloudformation", "describe-stacks"]:
                stack = arguments[arguments.index("--stack-name") + 1]
                if f"Stack with id {stack} does not exist" in (result.stderr or ""):
                    raise QueryError("StackNotFound")
            raise QueryError(code[1] if code else "CommandFailed")
        return result.stdout

    def aws(self, *arguments):
        output = self.text(["aws", *arguments, "--region", REGION, "--output", "json", "--no-cli-pager"])
        if arguments[:2] == ("sqs", "list-queues") and not output.strip():
            return {}
        try:
            return json.loads(output)
        except json.JSONDecodeError:
            raise QueryError("InvalidJson") from None


def rows(response, key, optional=False):
    value = response.get(key, [] if optional else None)
    if not isinstance(value, list) or any(not isinstance(row, dict) for row in value):
        raise QueryError("InvalidResponse")
    if any(response.get(key) for key in ("NextToken", "NextMarker", "Marker", "position")):
        raise QueryError("IncompletePagination")
    return value


class RemovalCheck:
    def __init__(self, environment, commands, kubeconfig):
        if environment not in ("hom", "prd"):
            raise ValueError("Use hom ou prd.")
        self.environment, self.commands, self.kubeconfig = environment, commands, kubeconfig
        self.prefix = f"mecanica-{environment}"
        self.observations = []
        self.cluster_present = None
        self.failed_query = False

    def observe(self, resource, present):
        self.observations.append({"resource": resource, "state": "present" if present else "absent"})

    def group(self, label, query):
        if self.failed_query:
            return
        try:
            query()
        except (QueryError, ValueError, KeyError, TypeError, AttributeError) as error:
            self.failed_query = True
            self.observations.append({"resource": label, "state": "unknown",
                                      "reason": error.code if isinstance(error, QueryError) else "InvalidResponse"})

    def matching(self, label, response, key, name_key, matches):
        selected = []
        for row in rows(response, key):
            name = row[name_key]
            if not isinstance(name, str):
                raise QueryError("InvalidResourceName")
            if matches(name):
                selected.append(name)
        if not selected:
            self.observe(label, False)
        for name in selected:
            self.observe(f"{label}/{name}", True)

    def gateway(self):
        self.group("Gateway", lambda: self.matching("Gateway", self.commands.aws("apigateway", "get-rest-apis"),
                   "items", "name", lambda name: name == f"{self.prefix}-gateway"))
        self.group("VpcLink", lambda: self.matching("VpcLink", self.commands.aws("apigatewayv2", "get-vpc-links"),
                   "Items", "Name", lambda name: name == f"{self.prefix}-gateway"))

    def functions(self, components=None):
        self.group("Lambda", lambda: self.matching("Lambda", self.commands.aws("lambda", "list-functions"),
                   "Functions", "FunctionName", lambda name: name.startswith(f"{self.prefix}-") if components is None
                   else name in {f"{self.prefix}-{component}" for component in components}))

    def network(self, component):
        def inspect():
            groups = rows(self.commands.aws("ec2", "describe-security-groups", "--filters",
                          f"Name=group-name,Values={self.prefix}-{component}"), "SecurityGroups")
            if not groups:
                self.observe(f"Network/{component}", False)
            for group in groups:
                egress = group["IpPermissionsEgress"]
                if not isinstance(egress, list):
                    raise QueryError("InvalidEgress")
                self.observe(f"Egress/{group['GroupId']}", bool(egress))
                interfaces = rows(self.commands.aws("ec2", "describe-network-interfaces", "--filters",
                                  f"Name=group-id,Values={group['GroupId']}"), "NetworkInterfaces")
                self.observe(f"ENI/{group['GroupId']}", bool(interfaces))
        self.group(f"Network/{component}", inspect)

    def workloads(self, initialization=False):
        def inspect():
            try:
                cluster = self.commands.aws("eks", "describe-cluster", "--name", f"{self.prefix}-eks")["cluster"]
            except QueryError as error:
                if error.code != "ResourceNotFoundException":
                    raise
                self.cluster_present = False
                self.observe("Kubernetes/cluster", False)
                return
            self.cluster_present = True
            if cluster.get("status") != "ACTIVE" or cluster.get("name") != f"{self.prefix}-eks":
                raise QueryError("ClusterNotReadable")
            self.commands.text(["aws", "eks", "update-kubeconfig", "--name", f"{self.prefix}-eks",
                                "--region", REGION, "--kubeconfig", str(self.kubeconfig)])
            namespaces = [*COMPONENTS, "default", *(["database-init"] if initialization else [])]
            kinds = "deployments,statefulsets,daemonsets,replicasets,pods,services,serviceaccounts,hpa,jobs,cronjobs"
            for namespace in namespaces:
                def inspect_namespace():
                    response = json.loads(self.commands.text(["kubectl", "--kubeconfig", str(self.kubeconfig),
                        "-n", namespace, "get", kinds, "-o", "json", "--request-timeout=30s"]))
                    objects = rows(response, "items")
                    if response.get("metadata", {}).get("continue"):
                        raise QueryError("IncompletePagination")
                    found = []
                    for obj in objects:
                        name, kind = obj["metadata"]["name"], obj["kind"]
                        if kind == "ServiceAccount" and name == "default":
                            continue
                        if namespace == "default" and not (
                            obj["metadata"].get("labels", {}).get("app") == "gerenciamento-api" or
                            name in ("deploy-gerenciamento-api", "hpa-gerenciamento-api", "gerenciamento-api")
                        ):
                            continue
                        if namespace == "default" and kind == "Service":
                            continue  # The legacy NodePort belongs to the base, not the application.
                        found.append(f"{namespace}/{kind}/{name}")
                    if not found:
                        self.observe(f"Kubernetes/{namespace}", False)
                    for resource in found:
                        self.observe(resource, True)
                self.group(f"Kubernetes/{namespace}", inspect_namespace)
        self.group("Kubernetes/cluster", inspect)

    def queues(self, component=None):
        def inspect():
            suffix = f"{component}-" if component else ""
            response = self.commands.aws("sqs", "list-queues", "--queue-name-prefix", f"{self.prefix}-{suffix}")
            urls = response.get("QueueUrls", [])  # SQS omits QueueUrls for an authoritative empty result.
            if not isinstance(urls, list) or any(not isinstance(url, str) for url in urls) or response.get("NextToken"):
                raise QueryError("InvalidQueueList")
            selected = []
            for url in urls:
                if not re.fullmatch(rf"https://sqs\.us-east-1\.amazonaws\.com/{ACCOUNT}/{re.escape(self.prefix)}-[A-Za-z0-9_.-]+", url):
                    raise QueryError("UnexpectedQueueOwner")
                selected.append(url.rsplit("/", 1)[1])
            if not selected:
                queues = json.loads(QUEUE_MAP.read_text(encoding="utf-8"))["queues"]
                for queue in queues.values():
                    for field in ("name_suffix", "dlq_suffix"):
                        name = queue[field]
                        if component and not name.startswith(f"{component}-"):
                            continue
                        try:
                            response = self.commands.aws("sqs", "get-queue-url", "--queue-name", f"{self.prefix}-{name}",
                                                         "--queue-owner-aws-account-id", ACCOUNT)
                            if response.get("QueueUrl") != f"https://sqs.{REGION}.amazonaws.com/{ACCOUNT}/{self.prefix}-{name}":
                                raise QueryError("UnexpectedQueueOwner")
                            selected.append(f"{self.prefix}-{name}")
                        except QueryError as error:
                            if error.code not in ("QueueDoesNotExist", "AWS.SimpleQueueService.NonExistentQueue"):
                                raise
            if not selected:
                self.observe(f"SQS/{component or 'environment'}", False)
            for name in selected:
                self.observe(f"SQS/{name}", True)
        self.group(f"SQS/{component or 'environment'}", inspect)

    def dynamodb(self):
        def inspect():
            response = self.commands.aws("dynamodb", "list-tables")
            names = response.get("TableNames")
            if not isinstance(names, list) or any(not isinstance(name, str) for name in names) or response.get("LastEvaluatedTableName"):
                raise QueryError("InvalidTableList")
            found = [name for name in names if name.startswith(f"{self.prefix}-pagamento-")]
            if not found:
                self.observe("DynamoDB/pagamento", False)
            for name in found:
                self.observe(f"DynamoDB/{name}", True)
        self.group("DynamoDB", inspect)

    def postgres(self):
        self.group("RDS", lambda: self.matching("RDS", self.commands.aws("rds", "describe-db-instances"),
                   "DBInstances", "DBInstanceIdentifier", lambda name: name == f"{self.prefix}-postgres"))
        self.group("DBSubnetGroup", lambda: self.matching("DBSubnetGroup", self.commands.aws("rds", "describe-db-subnet-groups"),
                   "DBSubnetGroups", "DBSubnetGroupName", lambda name: name == f"{self.prefix}-database"))
        self.group("DatabaseSG", lambda: self.matching("DatabaseSG", self.commands.aws("ec2", "describe-security-groups",
                   "--filters", f"Name=group-name,Values={self.prefix}-postgres"), "SecurityGroups", "GroupName",
                   lambda name: name == f"{self.prefix}-postgres"))

    def base(self):
        def cluster():
            try:
                self.commands.aws("eks", "describe-cluster", "--name", f"{self.prefix}-eks")
                self.observe("EKS", True)
            except QueryError as error:
                if error.code != "ResourceNotFoundException":
                    raise
                self.observe("EKS", False)
        self.group("EKS", cluster)
        self.group("NLB", lambda: self.matching("NLB", self.commands.aws("elbv2", "describe-load-balancers"),
                   "LoadBalancers", "LoadBalancerName", lambda name: name == f"{self.prefix}-api"))
        def vpcs():
            vpcs = rows(self.commands.aws("ec2", "describe-vpcs", "--filters", "Name=tag:Project,Values=mecanica",
                        f"Name=tag:Environment,Values={self.environment}"), "Vpcs")
            self.observe("VPC", bool(vpcs))
        self.group("VPC", vpcs)

    def check(self, stage):
        identity = self.commands.aws("sts", "get-caller-identity")
        if identity.get("Account") != ACCOUNT:
            raise ValueError("A identidade deve pertencer a conta esperada.")
        if stage not in STAGES:
            raise ValueError("Etapa de remocao desconhecida.")
        if stage in ("gateway-removed", "consumers-removed", "email-prereqs", "base-ready", "base-removed"):
            self.gateway()
        if stage in ("consumers-removed", "email-prereqs", "base-ready"):
            self.workloads(initialization=stage == "base-ready")
            self.functions(["auth", "jwt-authorizer"] if stage == "email-prereqs" else None)
        if stage in ("consumers-removed", "base-ready", "base-removed", "auth-removed"):
            if stage in ("auth-removed", "base-removed"):
                self.functions(["auth", "jwt-authorizer"] if stage == "auth-removed" else None)
            self.network("auth")
        if stage in ("base-ready", "base-removed", "email-removed"):
            if stage == "email-removed":
                self.functions(["email"])
            self.network("email")
            self.queues("email-operacional" if stage == "email-removed" else None)
        if stage in ("base-ready", "base-removed", "postgresql-removed"):
            self.postgres()
        if stage in ("base-ready", "base-removed", "pagamento-removed"):
            self.dynamodb()
        if stage in ("os-removed", "catalogo-estoque-removed", "pagamento-removed"):
            self.queues(stage.removesuffix("-removed"))
        if stage == "base-removed":
            self.base()
        return {"observations": self.observations, "clusterPresent": self.cluster_present}


def check_plan(plan, owner, environment, policy=None):
    policy = policy or json.loads(POLICY.read_text(encoding="utf-8"))
    if owner not in policy or environment not in ("hom", "prd"):
        raise ValueError("Proprietario ou ambiente do plano invalido.")
    if plan.get("errored") or not isinstance(plan.get("resource_changes", []), list) or (
        plan.get("variables", {}).get("environment", {}).get("value") != environment
    ):
        raise ValueError("O plano deve declarar o ambiente selecionado e os efeitos de destruicao.")
    observations = []
    for change in plan.get("resource_changes", []):
        if change.get("mode") == "data":
            continue
        address = change["address"]
        actions = change["change"]["actions"]
        if actions == ["no-op"]:
            continue
        root = address.split("[", 1)[0]
        before = change["change"].get("before") or {}
        tags = before.get("tags_all") or before.get("tags") or {}
        forbidden = change.get("type", "").startswith(("aws_s3_", "aws_ecr_", "aws_iam_openid_connect_", "newrelic_"))
        if actions != ["delete"] or root not in policy[owner] or forbidden or tags.get("Environment", environment) != environment:
            observations.append({"resource": address, "state": "present", "reason": "OutsideOwnerDestroyBoundary"})
        named_types = {"aws_iam_role": "name", "aws_iam_policy": "name", "aws_db_instance": "identifier",
                       "aws_db_subnet_group": "name", "aws_sqs_queue": "name", "aws_dynamodb_table": "name",
                       "aws_lb": "name", "aws_secretsmanager_secret": "name", "aws_ssm_parameter": "name"}
        field = named_types.get(change.get("type"))
        if field and field in before and not re.search(rf"(?:^mecanica-{environment}-|^/mecanica/{environment}/)", str(before[field])):
            observations.append({"resource": address, "state": "present", "reason": "OtherOwnerName"})
        for key in ("name", "arn", "identifier", "cluster_name", "url", "role", "secret_id"):
            value = before.get(key)
            if isinstance(value, str) and ("/observability/" in value or "shared/" in value):
                observations.append({"resource": address, "state": "present", "reason": "PersistentResource"})
            if isinstance(value, str) and value.startswith("arn:aws:"):
                parts = value.split(":", 5)
                if len(parts) != 6 or parts[3] not in ("", REGION) or (parts[4].isdigit() and parts[4] != ACCOUNT):
                    observations.append({"resource": address, "state": "present", "reason": "OtherAccountOrRegion"})
            if isinstance(value, str) and re.search(r"(?:mecanica-|/mecanica/)(hom|prd)(?:-|/)", value):
                if re.search(rf"(?:mecanica-|/mecanica/){'prd' if environment == 'hom' else 'hom'}(?:-|/)", value):
                    observations.append({"resource": address, "state": "present", "reason": "OtherEnvironment"})
    if not observations:
        observations.append({"resource": f"Terraform/{owner}", "state": "absent", "reason": "NoSharedOrForeignDeletion"})
    return {"observations": observations}


def check_sam(environment, owner, commands):
    if owner not in ("auth", "email") or environment not in ("hom", "prd"):
        raise ValueError("Componente SAM invalido.")
    stack_name = f"mecanica-{environment}-{owner}"
    try:
        stacks = rows(commands.aws("cloudformation", "describe-stacks", "--stack-name", stack_name), "Stacks")
    except QueryError as error:
        # Only the exact DescribeStacks not-found response proves absence; other errors stay blocked.
        if error.code != "StackNotFound":
            raise
        return {"stackPresent": False, "observations": [{"resource": stack_name, "state": "absent"}]}
    if len(stacks) != 1 or stacks[0].get("StackName") != stack_name or stacks[0].get("StackStatus", "").endswith("_IN_PROGRESS"):
        raise QueryError("StackNotStable")
    parameters = {p["ParameterKey"]: p["ParameterValue"] for p in stacks[0]["Parameters"]}
    if parameters.get("Environment") != environment:
        raise QueryError("OtherEnvironmentStack")
    template = commands.aws("cloudformation", "get-template", "--stack-name", stack_name, "--template-stage", "Processed")["TemplateBody"]
    if isinstance(template, str):
        template = json.loads(template)
    allowed = {"AWS::Logs::LogGroup", "AWS::EC2::SecurityGroupEgress", "AWS::Lambda::Function", "AWS::Lambda::Version",
               "AWS::Lambda::Alias", "AWS::Lambda::Permission", "AWS::Lambda::EventSourceMapping", "AWS::SSM::Parameter"}
    if owner == "email":
        allowed |= {"AWS::SQS::Queue", "AWS::SQS::QueuePolicy"}
    observations = []
    resources = template["Resources"]
    if not isinstance(resources, dict) or not resources:
        raise QueryError("InvalidStackResources")
    for name, resource in resources.items():
        properties = resource.get("Properties", {})
        def resolved(value):
            if isinstance(value, dict):
                value = value.get("Fn::Sub")
            return value.replace("${Environment}", environment) if isinstance(value, str) else ""

        if resource.get("Type") not in allowed:
            observations.append({"resource": name, "state": "present", "reason": "SharedOrUnknownSamResource"})
        if resource.get("Type") == "AWS::Lambda::Function":
            code = properties.get("Code", {})
            expected_names = {f"mecanica-{environment}-{component}" for component in
                              (["auth", "jwt-authorizer"] if owner == "auth" else ["email"])}
            if resolved(properties.get("FunctionName")) not in expected_names:
                observations.append({"resource": name, "state": "present", "reason": "OtherOwnerFunction"})
            if not isinstance(code.get("S3ObjectVersion"), str) or code["S3ObjectVersion"] in ("", "null", "None"):
                observations.append({"resource": name, "state": "present", "reason": "UnversionedArtifact"})
        if resource.get("Type") == "AWS::SSM::Parameter" and not resolved(properties.get("Name")).startswith(
            f"/mecanica/{environment}/{owner}/{'v2' if owner == 'auth' else 'v1'}/"
        ):
            observations.append({"resource": name, "state": "present", "reason": "OtherOwnerParameter"})
        if resource.get("Type") == "AWS::SQS::Queue" and resolved(properties.get("QueueName")) not in {
            f"mecanica-{environment}-email-operacional-inbox", f"mecanica-{environment}-email-operacional-inbox-dlq"
        }:
            observations.append({"resource": name, "state": "present", "reason": "OtherOwnerQueue"})
        if resource.get("Type") == "AWS::Logs::LogGroup" and resolved(properties.get("LogGroupName")) not in {
            f"/aws/lambda/mecanica-{environment}-{component}" for component in
            (["auth", "jwt-authorizer"] if owner == "auth" else ["email"])
        }:
            observations.append({"resource": name, "state": "present", "reason": "OtherOwnerLogs"})
    if not observations:
        observations.append({"resource": stack_name, "state": "absent", "reason": "NoSharedDeletionAndVersionedCode"})
    return {"stackPresent": True, "observations": observations}


def report(environment, stage, result, destination):
    result = {"environment": environment, "stage": stage, "checkedAt": datetime.now(timezone.utc).isoformat(),
              "preservedBoundaries": PRESERVED, **result}
    result["result"] = "passed" if all(row["state"] == "absent" for row in result["observations"]) else "blocked"
    content = json.dumps(result, indent=2)
    Path(destination).write_text(content + "\n", encoding="utf-8")
    print(content)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with Path(summary).open("a", encoding="utf-8") as output:
            output.write(f"\n### Remocao: {environment} / {stage} — {result['result']}\n\n")
            for row in result["observations"]:
                resource = str(row["resource"]).replace("\n", " ").replace("|", "\\|")
                output.write(f"- `{resource}`: {row['state']} {row.get('reason', '')}\n")
            output.write("\nBootstrap, artefatos versionados, imagens ECR e New Relic persistente fora do escopo de exclusao.\n")
    return 0 if result["result"] == "passed" else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["check", "plan", "sam-plan", "connect"])
    parser.add_argument("--environment", required=True, choices=["hom", "prd"])
    parser.add_argument("--stage", choices=STAGES)
    parser.add_argument("--owner")
    parser.add_argument("--plan")
    parser.add_argument("--report", required=True)
    args = parser.parse_args()
    stage = args.stage or f"{args.command}/{args.owner}"
    try:
        commands = Commands()
        if args.command == "connect":
            try:
                cluster = commands.aws("eks", "describe-cluster", "--name", f"mecanica-{args.environment}-eks")["cluster"]
                if cluster.get("status") != "ACTIVE":
                    raise QueryError("ClusterNotActive")
                present = True
            except QueryError as error:
                if error.code != "ResourceNotFoundException":
                    raise
                present = False
            if present:
                kubeconfig = str(Path(os.environ["RUNNER_TEMP"]) / "removal-owner-kubeconfig")
                commands.text(["aws", "eks", "update-kubeconfig", "--name", f"mecanica-{args.environment}-eks",
                               "--region", REGION, "--kubeconfig", kubeconfig])
                with Path(os.environ["GITHUB_ENV"]).open("a", encoding="utf-8") as output:
                    output.write(f"KUBECONFIG={kubeconfig}\n")
            with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output:
                output.write(f"cluster_present={str(present).lower()}\n")
            result = {"clusterPresent": present, "observations": []}
        elif args.command == "plan":
            result = check_plan(json.loads(Path(args.plan).read_text(encoding="utf-8")), args.owner, args.environment)
        elif args.command == "sam-plan":
            result = check_sam(args.environment, args.owner, commands)
        else:
            with TemporaryDirectory(prefix="removal-kubeconfig-") as tmp:
                result = RemovalCheck(args.environment, commands, Path(tmp) / "config").check(args.stage)
    except (ValueError, KeyError, TypeError, AttributeError, OSError) as error:
        result = {"observations": [{"resource": stage, "state": "unknown", "reason":
                  error.code if isinstance(error, QueryError) else "InvalidInputOrQuery"}]}
    return report(args.environment, stage, result, args.report)


if __name__ == "__main__":
    sys.exit(main())
