from copy import deepcopy
import unittest

from service_deploy import (
    DEPLOYMENT_REVISION, REQUIRED_JOBS, REUSABLE_CI, SOURCE_REVISION, check_ci, check_rollout,
)


class ServiceDeployTests(unittest.TestCase):
    repository = "pknfelps/GerenciamentoMecanicaAtendimento"
    revision = "a" * 40
    image = "registry/mecanica/atendimento@sha256:" + "b" * 64

    tested = "d" * 40
    pr_head = "e" * 40
    base = "f" * 40
    tree = "1" * 40
    head_branch = "feature/req-09-rede-interna-eks"
    run_path = "actions/runs/25"
    attempt_path = f"{run_path}/attempts/2"
    jobs_path = f"{attempt_path}/jobs?per_page=100"
    pr_path = f"commits/{revision}/pulls?per_page=100"
    search_path = f"actions/workflows/ci.yml/runs?event=pull_request&head_sha={pr_head}&per_page=100"

    def ci_responses(self):
        workflow_sha = "c" * 40
        pr = {
            "number": 11, "merged_at": "2026-12-09T01:35:23Z", "merge_commit_sha": self.revision,
            "base": {"ref": "develop", "repo": {"full_name": self.repository}},
            "head": {"ref": self.head_branch, "sha": self.pr_head, "repo": {"full_name": self.repository}},
        }
        run = {
            "id": 25, "run_attempt": 2, "status": "completed", "conclusion": "success",
            "repository": {"full_name": self.repository}, "head_repository": {"full_name": self.repository},
            "head_sha": self.pr_head, "head_branch": self.head_branch, "event": "pull_request",
            "path": ".github/workflows/ci.yml",
            "referenced_workflows": [{"path": f"{REUSABLE_CI}@{workflow_sha}", "sha": workflow_sha}],
        }
        jobs = [
            {"name": f"CI / {name}", "status": "completed", "conclusion": "success", "head_sha": self.pr_head}
            for name in sorted(REQUIRED_JOBS) if name != "SonarQube Cloud"
        ]
        openapi = next(job for job in jobs if job["name"].endswith(" / Public OpenAPI"))
        openapi["steps"] = [{
            "name": f"Generate and validate OpenAPI for PR #11 at {self.tested}",
            "conclusion": "success",
        }]
        sonar = {"name": "CI / .NET quality / SonarQube Cloud", "status": "completed", "conclusion": "success",
                 "head_sha": self.pr_head}
        commits = {"tree": {"sha": self.tree}, "parents": [{"sha": self.base}, {"sha": self.pr_head}]}
        return {
            self.pr_path: [pr],
            self.search_path: {"workflow_runs": [run]},
            self.attempt_path: run,
            self.jobs_path: {"total_count": 1, "jobs": [sonar]},
            f"{self.run_path}/attempts/1/jobs?per_page=100": {"total_count": len(jobs), "jobs": jobs},
            f"git/commits/{self.tested}": deepcopy(commits),
            f"git/commits/{self.revision}": deepcopy(commits),
        }

    def check_evidence(self, responses):
        return check_ci(responses.__getitem__, self.repository, "develop", self.revision)

    def test_rerun_can_use_successful_jobs_from_the_original_attempt(self):
        self.assertEqual((25, 2, self.tested, 11), self.check_evidence(self.ci_responses()))

    def test_deploy_requires_ci_for_the_pr_head(self):
        responses = self.ci_responses()
        responses[self.search_path]["workflow_runs"] = []
        with self.assertRaisesRegex(ValueError, "Nenhuma execução de CI"):
            self.check_evidence(responses)

    def test_integration_without_matching_merged_pr_is_rejected(self):
        for field, value in (("merged_at", None), ("merge_commit_sha", self.tested)):
            with self.subTest(field=field):
                responses = self.ci_responses()
                responses[self.pr_path][0][field] = value
                with self.assertRaisesRegex(ValueError, "merge de um PR"):
                    self.check_evidence(responses)

    def test_ci_requires_a_pull_request_run_for_the_merged_pr_head(self):
        for field, value in (("head_sha", self.tested), ("event", "push"), ("referenced_workflows", [])):
            with self.subTest(field=field):
                responses = self.ci_responses()
                responses[self.attempt_path][field] = value
                with self.assertRaises(ValueError):
                    self.check_evidence(responses)

    def test_artifact_step_must_belong_to_the_same_pr(self):
        responses = self.ci_responses()
        jobs = responses[f"{self.run_path}/attempts/1/jobs?per_page=100"]["jobs"]
        openapi = next(job for job in jobs if job["name"].endswith(" / Public OpenAPI"))
        openapi["steps"][0]["name"] = f"Generate and validate OpenAPI for PR #99 at {self.tested}"
        with self.assertRaisesRegex(ValueError, "PR #11"):
            self.check_evidence(responses)

    def test_integrated_tree_must_match_the_tested_merge(self):
        responses = self.ci_responses()
        responses[f"git/commits/{self.revision}"]["tree"]["sha"] = self.base
        with self.assertRaisesRegex(ValueError, "difere do merge testado"):
            self.check_evidence(responses)

    def test_legacy_ci_reuses_artifact_names_for_the_same_merge_base(self):
        responses = self.ci_responses()
        jobs = responses[f"{self.run_path}/attempts/1/jobs?per_page=100"]["jobs"]
        openapi = next(job for job in jobs if job["name"].endswith(" / Public OpenAPI"))
        del openapi["steps"]
        responses[f"{self.run_path}/artifacts?per_page=100"] = {
            "total_count": 2,
            "artifacts": [{"name": f"{kind}-{self.tested}"} for kind in ("openapi", "coverage")],
        }
        self.assertEqual((25, 2, self.tested, 11), self.check_evidence(responses))
        responses[f"git/commits/{self.revision}"]["parents"][0]["sha"] = self.pr_head
        with self.assertRaisesRegex(ValueError, "mesma base"):
            self.check_evidence(responses)

    def test_skipped_quality_gate_cannot_be_replaced_with_an_older_result(self):
        responses = self.ci_responses()
        second = responses[self.jobs_path]
        first = responses[f"{self.run_path}/attempts/1/jobs?per_page=100"]
        first["jobs"].append(deepcopy(second["jobs"][0]))
        first["total_count"] += 1
        second["jobs"][0]["conclusion"] = "skipped"
        with self.assertRaisesRegex(ValueError, "SonarQube Cloud"):
            self.check_evidence(responses)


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
