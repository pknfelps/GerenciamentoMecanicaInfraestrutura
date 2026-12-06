from copy import deepcopy
import unittest

from service_deploy import DEPLOYMENT_REVISION, REQUIRED_JOBS, REUSABLE_CI, SOURCE_REVISION, check_ci, check_rollout


class ServiceDeployTests(unittest.TestCase):
    repository = "pknfelps/GerenciamentoMecanicaAtendimento"
    revision = "a" * 40
    image = "registry/mecanica/atendimento@sha256:" + "b" * 64

    def ci_responses(self):
        workflow_sha = "c" * 40
        run = {
            "id": 25, "run_attempt": 2, "status": "completed", "conclusion": "success",
            "repository": {"full_name": self.repository}, "head_repository": {"full_name": self.repository},
            "head_sha": self.revision, "head_branch": "develop", "event": "push", "path": ".github/workflows/ci.yml@develop",
            "referenced_workflows": [{"path": f"{REUSABLE_CI}@{workflow_sha}", "sha": workflow_sha}],
        }
        jobs = [
            {"name": f"CI / {name}", "status": "completed", "conclusion": "success", "head_sha": self.revision}
            for name in sorted(REQUIRED_JOBS) if name != "SonarQube Cloud"
        ]
        sonar = {"name": "CI / .NET quality / SonarQube Cloud", "status": "completed", "conclusion": "success",
                 "head_sha": self.revision}
        return {
            "actions/runs/25/attempts/2": run,
            "actions/runs/25/attempts/2/jobs?per_page=100": {"total_count": 1, "jobs": [sonar]},
            "actions/runs/25/attempts/1/jobs?per_page=100": {"total_count": len(jobs), "jobs": jobs},
        }

    def test_rerun_can_use_successful_jobs_from_the_original_attempt(self):
        check_ci(self.ci_responses().__getitem__, self.repository, self.revision, 25, 2)

    def test_success_from_other_revision_or_pull_request_is_rejected(self):
        for field, value in (("head_sha", "d" * 40), ("event", "pull_request"), ("referenced_workflows", [])):
            with self.subTest(field=field):
                responses = self.ci_responses()
                responses["actions/runs/25/attempts/2"][field] = value
                with self.assertRaises(ValueError):
                    check_ci(responses.__getitem__, self.repository, self.revision, 25, 2)

    def test_skipped_quality_gate_cannot_be_replaced_with_an_older_result(self):
        responses = self.ci_responses()
        second = responses["actions/runs/25/attempts/2/jobs?per_page=100"]
        first = responses["actions/runs/25/attempts/1/jobs?per_page=100"]
        first["jobs"].append(deepcopy(second["jobs"][0]))
        first["total_count"] += 1
        second["jobs"][0]["conclusion"] = "skipped"
        with self.assertRaisesRegex(ValueError, "SonarQube Cloud"):
            check_ci(responses.__getitem__, self.repository, self.revision, 25, 2)

    def rollout_resources(self):
        template = {
            "metadata": {"annotations": {SOURCE_REVISION: self.revision}},
            "spec": {"containers": [{"name": "app", "image": self.image}]},
        }
        deployment = {
            "metadata": {"uid": "deployment", "annotations": {DEPLOYMENT_REVISION: "2"}, "generation": 2},
            "spec": {"template": template, "replicas": 1},
            "status": {"observedGeneration": 2, "updatedReplicas": 1, "availableReplicas": 1},
        }
        replica_set = {"metadata": {
            "uid": "replicaset", "annotations": {DEPLOYMENT_REVISION: "2"},
            "ownerReferences": [{"uid": "deployment", "controller": True}],
        }}
        pod = deepcopy(template)
        pod["metadata"].update({"name": "app-pod", "ownerReferences": [{"uid": "replicaset", "controller": True}]})
        pod["status"] = {
            "conditions": [{"type": "Ready", "status": "True"}],
            "containerStatuses": [{"name": "app", "ready": True, "imageID": self.image}],
        }
        return deployment, [replica_set], [pod]

    def test_rollout_returns_the_revision_and_ready_pods(self):
        result = check_rollout(*self.rollout_resources(), "app", self.revision, self.image)
        self.assertEqual(("2", ["app-pod"]), result)

    def test_other_replicaset_or_unready_pod_cannot_confirm_rollout(self):
        for invalid in ("owner", "image", "ready"):
            with self.subTest(invalid=invalid):
                deployment, replica_sets, pods = self.rollout_resources()
                pod = pods[0]
                if invalid == "owner":
                    pod["metadata"]["ownerReferences"][0]["uid"] = "old-replicaset"
                elif invalid == "image":
                    pod["spec"]["containers"][0]["image"] = "registry/mecanica/atendimento:latest"
                else:
                    pod["status"]["containerStatuses"][0]["ready"] = False
                with self.assertRaises(ValueError):
                    check_rollout(deployment, replica_sets, pods, "app", self.revision, self.image)


if __name__ == "__main__":
    unittest.main()
