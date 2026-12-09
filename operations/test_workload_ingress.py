import copy
import unittest

from workload_ingress import ingress_policy, nlb_cidrs


NLB = {
    "arn_suffix": "net/mecanica-hom-api/example",
    "security_group": "sg-nlb",
    "vpc": "vpc-hom",
    "subnet_cidrs": {"subnet-a": "10.0.11.0/24", "subnet-b": "10.0.12.0/24"},
}


def interface(subnet, ip):
    return {
        "Description": "ELB net/mecanica-hom-api/example",
        "VpcId": NLB["vpc"],
        "SubnetId": subnet,
        "InterfaceType": "network_load_balancer",
        "Status": "in-use",
        "Groups": [{"GroupId": NLB["security_group"]}],
        "PrivateIpAddresses": [{"PrivateIpAddress": ip}],
    }


class WorkloadIngressTests(unittest.TestCase):
    def setUp(self):
        self.enis = [interface("subnet-b", "10.0.12.7"), interface("subnet-a", "10.0.11.4")]

    def test_uses_only_exact_private_addresses_of_the_two_nlb_interfaces(self):
        self.assertEqual(nlb_cidrs(NLB, self.enis), ["10.0.11.4/32", "10.0.12.7/32"])

    def test_refuses_missing_and_unrelated_interfaces(self):
        changes = {
            "Description": "ELB net/other-api/example",
            "VpcId": "vpc-other",
            "SubnetId": "subnet-a",
            "Status": "available",
            "InterfaceType": "interface",
            "Groups": [{"GroupId": "sg-unrelated"}],
            "PrivateIpAddresses": [{"PrivateIpAddress": "10.0.14.6"}],
        }
        with self.assertRaises(ValueError):
            nlb_cidrs(NLB, self.enis[:1])
        for field, value in changes.items():
            with self.subTest(field=field), self.assertRaises(ValueError):
                candidate = copy.deepcopy(self.enis)
                candidate[0][field] = value
                nlb_cidrs(NLB, candidate)

    def test_http_uses_only_nlb_and_business_services_keep_internal_tls(self):
        cidrs = nlb_cidrs(NLB, self.enis)
        for service in ("atendimento", "os", "catalogo-estoque", "pagamento", "compositor"):
            with self.subTest(service=service):
                policy = ingress_policy(service, cidrs)
                self.assertEqual(policy["metadata"]["namespace"], service)
                self.assertEqual(policy["spec"]["podSelector"], {"matchLabels": {"app.kubernetes.io/name": service}})
                rules = policy["spec"]["ingress"]
                self.assertEqual(rules[0], {
                    "ports": [{"port": 8080, "protocol": "TCP"}],
                    "from": [{"ipBlock": {"cidr": cidr}} for cidr in cidrs],
                })
                self.assertEqual(rules[1:], [] if service == "compositor" else [
                    {"ports": [{"port": 8443, "protocol": "TCP"}]}
                ])


if __name__ == "__main__":
    unittest.main()
