from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import internal_tls


class FakeCluster:
    def __init__(self):
        self.resources = {}
        self.patches = []

    def __call__(self, command, *args, payload=None):
        if command == "get":
            kind, name, _, namespace, *_ = args
            resource = self.resources.get((namespace, kind, name))
            return json.dumps(resource) if resource else ""
        if command in ("create", "apply"):
            resource = json.loads(payload)
            metadata = resource["metadata"]
            key = metadata["namespace"], resource["kind"].lower(), metadata["name"]
            self.resources[key] = resource
            return ""
        if command == "patch":
            _, name, _, namespace, *_, value = args
            patched = json.loads(value)["spec"]["template"]["metadata"]["annotations"]
            deployment = self.resources[namespace, "deployment", name]
            deployment["spec"]["template"]["metadata"]["annotations"].update(patched)
            self.patches.append(namespace)
            return ""
        raise AssertionError(command)


class InternalTlsTests(unittest.TestCase):
    def test_reconcile_keeps_the_ca_and_rotates_only_a_certificate_near_expiry(self):
        cluster = FakeCluster()
        tls = internal_tls.TLS_SECRET
        for service in internal_tls.APIS:
            cluster.resources[service, "deployment", service] = {
                "spec": {"template": {
                    "metadata": {"annotations": {}},
                    "spec": {"volumes": [{"secret": {"secretName": tls}}]},
                }}
            }

        with TemporaryDirectory() as directory:
            path = Path(directory)
            internal_tls.reconcile(cluster, path, "hom")
            original = deepcopy(cluster.resources)
            for service in internal_tls.CA_CONSUMERS:
                self.assertEqual(
                    set(original[service, "configmap", internal_tls.CA_CONFIG]["data"]), {"ca.crt"}
                )
            self.assertEqual(cluster.patches, list(internal_tls.APIS))

            internal_tls.reconcile(cluster, path, "hom")
            self.assertEqual(cluster.resources, original)
            self.assertEqual(cluster.patches, list(internal_tls.APIS))

            # Give one workload a real short-lived leaf from the same CA.
            certificate, key = path / "short.crt", path / "short.key"
            with patch.object(internal_tls, "CERT_DAYS", 1):
                internal_tls.issue_service_certificate(
                    path, "os.os.svc.cluster.local", certificate, key, path / "ca.crt", path / "ca.key",
                )
            cluster.resources["os", "secret", tls] = internal_tls.tls_secret("os", tls, certificate, key)
            internal_tls.reconcile(cluster, path, "hom")

            self.assertEqual(cluster.resources["kube-system", "secret", internal_tls.CA_SECRET],
                             original["kube-system", "secret", internal_tls.CA_SECRET])
            self.assertEqual(cluster.patches, [*internal_tls.APIS, "os"])
            for service in internal_tls.APIS:
                key = service, "secret", tls
                if service == "os":
                    self.assertNotEqual(cluster.resources[key], original[key])
                else:
                    self.assertEqual(cluster.resources[key], original[key])

            internal_tls.read_key_pair(cluster.resources["os", "secret", tls], certificate, path / "os.key")
            self.assertEqual(internal_tls.openssl("verify", "-CAfile", path / "ca.crt",
                             "-purpose", "sslserver", "-verify_hostname", "os.os.svc.cluster.local",
                             certificate, required=False).returncode, 0)
            self.assertNotEqual(internal_tls.openssl("verify", "-CAfile", path / "ca.crt",
                                "-purpose", "sslserver", "-verify_hostname", "pagamento.pagamento.svc.cluster.local",
                                certificate, required=False).returncode, 0)


if __name__ == "__main__":
    unittest.main()
