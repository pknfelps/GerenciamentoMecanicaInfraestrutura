import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from service_destroy import REPOSITORIES, remove_workload, selection


class ServiceDestroyTests(TestCase):
    def test_each_component_uses_only_its_own_repository_namespace_and_branch(self):
        for component, repository in REPOSITORIES.items():
            for environment, branch in [("hom", "develop"), ("prd", "main")]:
                result = selection(component, "workload", environment, f"pknfelps/{repository}", f"refs/heads/{branch}")
                self.assertTrue(result["overlay"].endswith(f"/overlays/{environment}"))
                with self.assertRaises(ValueError):
                    selection(component, "workload", environment, "pknfelps/another", f"refs/heads/{branch}")
        for component in ("atendimento", "compositor"):
            with self.assertRaises(ValueError):
                selection(component, "resources", "hom", f"pknfelps/{REPOSITORIES[component]}", "refs/heads/develop")

    def test_foreign_namespace_and_cluster_resources_cannot_be_deleted(self):
        class Commands:
            def __init__(self, obj):
                self.obj, self.calls = obj, []
            def text(self, args):
                self.calls.append(args)
                return json.dumps({"kind": "List", "items": [self.obj]})
        for obj in [{"kind": "Deployment", "metadata": {"namespace": "pagamento"}},
                    {"kind": "Namespace", "metadata": {"namespace": "os"}}]:
            commands = Commands(obj)
            with TemporaryDirectory() as tmp, patch.dict(os.environ, {"REMOVAL_OVERLAY": "deploy/kubernetes/overlays/hom"}):
                with self.assertRaises(ValueError):
                    remove_workload("os", Path(tmp), commands)
            self.assertEqual(1, len(commands.calls))

    def test_workload_removal_waits_for_owned_resources_and_keeps_the_namespace(self):
        class Commands:
            def __init__(self):
                self.calls = []
            def text(self, args):
                self.calls.append(args)
                if "create" in args:
                    return "\n".join(json.dumps({"kind": kind, "metadata": {"namespace": "os"}}) for kind in ("Deployment", "Service"))
                if "get" in args:
                    return json.dumps({"items": [{"kind": "ServiceAccount", "metadata": {"name": "default"}}]})
                return "removed"
        commands = Commands()
        with TemporaryDirectory() as tmp, patch.dict(os.environ, {"REMOVAL_OVERLAY": "deploy/kubernetes/overlays/hom"}):
            result = remove_workload("os", Path(tmp), commands)
        self.assertTrue(result["namespacePreserved"])
        self.assertTrue(any("--cascade=foreground" in c and "--wait=true" in c for c in commands.calls))
        self.assertFalse(any("namespace" in c or "--force" in c for c in commands.calls))
