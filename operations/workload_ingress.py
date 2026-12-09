"""Restrict workload HTTP ingress to the NLB interfaces of the selected cluster."""

import argparse
from ipaddress import IPv4Address, IPv4Network
import json
from pathlib import Path
import subprocess
import sys
from time import sleep


ROUTES = Path(__file__).resolve().parents[1] / "config" / "public-routes.json"


def nlb_cidrs(nlb, interfaces):
    subnets = {subnet: IPv4Network(cidr) for subnet, cidr in nlb["subnet_cidrs"].items()}
    if len(subnets) != 2 or len(interfaces) != len(subnets):
        raise ValueError("São esperadas as duas interfaces zonais do NLB.")
    seen = set()
    addresses = set()
    for interface in interfaces:
        subnet = interface["SubnetId"]
        if (
            subnet not in subnets or subnet in seen
            or interface["VpcId"] != nlb["vpc"]
            or interface["Description"] != f"ELB {nlb['arn_suffix']}"
            or interface["InterfaceType"] != "network_load_balancer"
            or interface["Status"] != "in-use"
            or nlb["security_group"] not in {group["GroupId"] for group in interface["Groups"]}
        ):
            raise ValueError("A interface não pertence ao NLB do ambiente.")
        private_ips = {IPv4Address(item["PrivateIpAddress"]) for item in interface["PrivateIpAddresses"]}
        if not private_ips or not all(ip in subnets[subnet] for ip in private_ips):
            raise ValueError("Os IPs do NLB devem pertencer à subnet esperada.")
        seen.add(subnet)
        addresses.update(private_ips)

    return [f"{ip}/32" for ip in sorted(addresses)]


def ingress_policy(service, cidrs):
    ports = [{"port": 8080, "protocol": "TCP"}]
    ingress = [{"ports": ports, "from": [{"ipBlock": {"cidr": cidr}} for cidr in cidrs]}]
    if service != "compositor":
        # TLS and the service-account audience continue to protect the ClusterIP.
        ingress.append({"ports": [{"port": 8443, "protocol": "TCP"}]})
    return {
        "apiVersion": "networking.k8s.io/v1",
        "kind": "NetworkPolicy",
        "metadata": {"name": "allow-private-gateway", "namespace": service},
        "spec": {
            "podSelector": {"matchLabels": {"app.kubernetes.io/name": service}},
            "policyTypes": ["Ingress"],
            "ingress": ingress,
        },
    }


def discover_nlb_cidrs(nlb, region):
    for attempt in range(6):
        output = subprocess.check_output([
            "aws", "ec2", "describe-network-interfaces", "--region", region,
            "--filters", f"Name=vpc-id,Values={nlb['vpc']}", f"Name=group-id,Values={nlb['security_group']}",
            f"Name=description,Values=ELB {nlb['arn_suffix']}", "Name=interface-type,Values=network_load_balancer",
            "--output", "json", "--no-cli-pager",
        ], timeout=25)
        try:
            return nlb_cidrs(nlb, json.loads(output)["NetworkInterfaces"])
        except ValueError:
            if attempt == 5:
                raise
            sleep(5)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--environment", choices=("hom", "prd"), required=True)
    parser.add_argument("--region", required=True)
    args = parser.parse_args()
    nlb = json.load(sys.stdin)
    context = subprocess.check_output(["kubectl", "config", "current-context"], text=True).strip()
    prefix = f"mecanica-{args.environment}"
    if not context.endswith(f":cluster/{prefix}-eks") or not nlb["arn_suffix"].startswith(f"net/{prefix}-api/"):
        raise ValueError("Selecione o cluster e NLB do ambiente informado.")
    cidrs = discover_nlb_cidrs(nlb, args.region)
    services = json.loads(ROUTES.read_text(encoding="utf-8"))
    objects = {"apiVersion": "v1", "kind": "List", "items": [
        ingress_policy(service, cidrs) for service, route in services.items() if "nodePort" in route
    ]}
    subprocess.run(["kubectl", "apply", "--server-side", "-f", "-"],
                   input=json.dumps(objects), text=True, check=True, timeout=40)


if __name__ == "__main__":
    main()
