"""Check CI evidence, render a digest-pinned overlay and verify its rollout."""

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from urllib.parse import urlencode
from urllib.request import Request, urlopen


CI_WORKFLOW = ".github/workflows/ci.yml"
REUSABLE_CI = "pknfelps/GerenciamentoMecanicaInfraestrutura/.github/workflows/reusable-service-ci.yml"
REQUIRED_JOBS = {
    "Tests and 80% line coverage",
    "SonarQube Cloud",
    "Kubernetes manifests",
    "Docker image build",
    "Public OpenAPI",
}
SOURCE_REVISION = "mecanica/source-revision"
DEPLOYMENT_REVISION = "deployment.kubernetes.io/revision"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def github_get(path):
    request = Request(
        f"{os.environ['GITHUB_API_URL']}/repos/{os.environ['GITHUB_REPOSITORY']}/{path}",
        headers={
            "Authorization": f"Bearer {os.environ['GH_TOKEN']}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    with urlopen(request, timeout=30) as response:
        return json.load(response)


def find_merged_pr(get, repository, branch, revision):
    prs = get(f"commits/{revision}/pulls?per_page=100")
    merged = [
        pr for pr in prs
        if pr.get("merged_at") and pr.get("merge_commit_sha") == revision
        and pr["base"]["ref"] == branch and pr["base"]["repo"]["full_name"] == repository
        and (pr["head"].get("repo") or {}).get("full_name") == repository
    ]
    require(len(merged) == 1, f"A revisão {revision} precisa ser o merge de um PR do repositório em {branch}.")
    return merged[0]


def find_pr_ci(get, head_sha, head_branch):
    filters = urlencode({"event": "pull_request", "head_sha": head_sha, "per_page": 100})
    runs = get(f"actions/workflows/ci.yml/runs?{filters}")["workflow_runs"]
    run = next((item for item in runs if item["head_branch"] == head_branch), None)
    require(run is not None, f"Nenhuma execução de CI encontrada para o PR com HEAD {head_sha}.")
    return run["id"], run["run_attempt"]


def approved_jobs(get, run_path, head_sha, attempt):
    jobs = {}
    # A rerun may contain only the jobs repeated in that attempt.
    for number in range(attempt, 0, -1):
        response = get(f"{run_path}/attempts/{number}/jobs?per_page=100")
        require(response["total_count"] <= len(response["jobs"]), "A CI excedeu 100 jobs por tentativa.")
        for job in response["jobs"]:
            name = job["name"].rsplit(" / ", 1)[-1]
            if name in REQUIRED_JOBS and name not in jobs:
                require(
                    job["status"] == "completed" and job["conclusion"] == "success" and job["head_sha"] == head_sha,
                    f"Job {name} sem aprovação para o HEAD do PR.",
                )
                jobs[name] = job
        if jobs.keys() == REQUIRED_JOBS:
            return jobs
    raise ValueError(f"Jobs obrigatórios ausentes: {', '.join(sorted(REQUIRED_JOBS - jobs.keys()))}.")


def tested_merge(get, run_path, pr_number, openapi_job):
    for step in openapi_job.get("steps", []):
        match = re.fullmatch(r"Generate and validate OpenAPI for PR #([1-9][0-9]*) at ([0-9a-f]{40})", step["name"])
        if match:
            require(
                int(match[1]) == pr_number and step["conclusion"] == "success",
                f"O contrato OpenAPI não foi validado para o PR #{pr_number}.",
            )
            return match[2], False

    # Older PR runs expose the tested merge SHA in their two artifact names.
    response = get(f"{run_path}/artifacts?per_page=100")
    require(response["total_count"] <= len(response["artifacts"]), "A CI excedeu 100 artefatos.")
    names = {artifact["name"] for artifact in response["artifacts"]}
    shas = [
        name.removeprefix("openapi-") for name in names
        if re.fullmatch(r"openapi-[0-9a-f]{40}", name)
        and f"coverage-{name.removeprefix('openapi-')}" in names
    ]
    require(len(shas) == 1, "Os artefatos da CI precisam identificar um único merge testado.")
    return shas[0], True


def check_ci(get, repository, branch, revision, run_id=None, attempt=1):
    pr = find_merged_pr(get, repository, branch, revision)
    head_sha = pr["head"]["sha"]
    head_branch = pr["head"]["ref"]
    if run_id is None:
        run_id, attempt = find_pr_ci(get, head_sha, head_branch)
    run_path = f"actions/runs/{run_id}"
    run = get(f"{run_path}/attempts/{attempt}")
    require(
        run["id"] == run_id and run["run_attempt"] == attempt
        and run["status"] == "completed" and run["conclusion"] == "success"
        and run["repository"]["full_name"] == repository
        and run["head_repository"]["full_name"] == repository
        and run["head_sha"] == head_sha and run["head_branch"] == head_branch
        and run["event"] == "pull_request"
        and run["path"].split("@", 1)[0] == CI_WORKFLOW,
        f"A execução precisa ser a CI aprovada do PR #{pr['number']}.",
    )
    require(
        any(
            re.fullmatch(rf"{re.escape(REUSABLE_CI)}@[0-9a-f]{{40}}", workflow["path"])
            and workflow["path"].endswith(f"@{workflow['sha']}")
            for workflow in run.get("referenced_workflows") or []
        ),
        "A CI precisa usar o workflow reutilizável de Infraestrutura fixado por SHA.",
    )

    jobs = approved_jobs(get, run_path, head_sha, attempt)
    tested_sha, legacy_run = tested_merge(get, run_path, pr["number"], jobs["Public OpenAPI"])
    tested = get(f"git/commits/{tested_sha}")
    integrated = get(f"git/commits/{revision}")
    parents = [parent["sha"] for parent in tested["parents"]]
    require(
        len(parents) == 2 and parents[1] == head_sha,
        "O merge testado precisa incluir o HEAD do PR.",
    )
    if legacy_run:
        require(
            parents[0] == integrated["parents"][0]["sha"],
            "A CI antiga precisa ter testado o PR sobre a mesma base usada no merge final.",
        )
    require(
        tested["tree"]["sha"] == integrated["tree"]["sha"],
        f"O conteúdo de {revision} difere do merge testado {tested_sha}. "
        "Integre um PR aprovado sobre a base atualizada antes de implantar.",
    )
    return run_id, attempt, tested_sha, pr["number"]


def render_overlay(overlay, deployment, container, namespace, revision, image, output):
    # Compose a sibling overlay so references in the checked-in overlay keep their original paths.
    with TemporaryDirectory(prefix=".deploy-", dir=overlay.parent) as directory:
        patch = {
            "apiVersion": "apps/v1",
            "kind": "Deployment",
            "metadata": {"name": deployment},
            "spec": {"template": {"metadata": {"annotations": {SOURCE_REVISION: revision}}}},
        }
        config = {
            "apiVersion": "kustomize.config.k8s.io/v1beta1",
            "kind": "Kustomization",
            "resources": [f"../{overlay.name}"],
            "namespace": namespace,
            "patches": [{"patch": json.dumps(patch)}],
            "replacements": [{
                "sourceValue": image,
                "targets": [{
                    "select": {"group": "apps", "kind": "Deployment", "name": deployment},
                    "fieldPaths": [f"spec.template.spec.containers.[name={container}].image"],
                }],
            }],
        }
        (Path(directory) / "kustomization.yaml").write_text(json.dumps(config), encoding="utf-8")
        with output.open("wb") as manifest:
            subprocess.run(["kubectl", "kustomize", directory], check=True, stdout=manifest)


def owned_by(resource, owner_uid):
    return any(
        reference["uid"] == owner_uid and reference.get("controller") is True
        for reference in resource["metadata"].get("ownerReferences", [])
    )


def has_image(spec, container, image):
    return any(item["name"] == container and item["image"] == image for item in spec["containers"])


def check_rollout(deployment, replica_sets, pods, container, revision, image):
    metadata = deployment["metadata"]
    deployment_revision = metadata["annotations"][DEPLOYMENT_REVISION]
    template = deployment["spec"]["template"]
    status = deployment["status"]
    replicas = deployment["spec"].get("replicas", 1)
    require(
        replicas > 0 and status.get("observedGeneration") == metadata["generation"]
        and status.get("updatedReplicas") == replicas and status.get("availableReplicas") == replicas
        and template["metadata"]["annotations"].get(SOURCE_REVISION) == revision
        and has_image(template["spec"], container, image),
        "O Deployment não concluiu o rollout do SHA e digest esperados.",
    )
    current = [
        replica_set for replica_set in replica_sets
        if owned_by(replica_set, metadata["uid"])
        and replica_set["metadata"].get("annotations", {}).get(DEPLOYMENT_REVISION) == deployment_revision
    ]
    require(len(current) == 1, "Não foi possível identificar o ReplicaSet da revisão aplicada.")
    active = [
        pod for pod in pods
        if owned_by(pod, current[0]["metadata"]["uid"]) and not pod["metadata"].get("deletionTimestamp")
    ]
    require(
        len(active) == replicas and all(
            pod["metadata"].get("annotations", {}).get(SOURCE_REVISION) == revision
            and has_image(pod["spec"], container, image)
            and any(condition["type"] == "Ready" and condition["status"] == "True"
                    for condition in pod["status"].get("conditions", []))
            and any(item["name"] == container and item["ready"] and item.get("imageID")
                    for item in pod["status"].get("containerStatuses", []))
            for pod in active
        ),
        "Os Pods ativos da revisão esperada precisam estar prontos e usar a referência por digest.",
    )
    return deployment_revision, [pod["metadata"]["name"] for pod in active]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("evidence", "render", "verify"))
    args = parser.parse_args()
    env = os.environ
    revision = env["REVISION"]

    if args.command == "evidence":
        run_id = int(env["CI_RUN_ID"]) if env["CI_RUN_ID"] else None
        evidence = check_ci(github_get, env["GITHUB_REPOSITORY"], env["GITHUB_REF_NAME"],
                            revision, run_id, int(env["CI_ATTEMPT"]))
        print(*evidence)
        return

    deployment = env["DEPLOYMENT"]
    container = env["CONTAINER"]
    namespace = env["NAMESPACE"]
    image = env["IMAGE_URI"]
    if args.command == "render":
        render_overlay(Path(env["OVERLAY"]).resolve(), deployment, container, namespace,
                       revision, image, Path(env["RENDERED_OVERLAY"]))
        return

    def get(*arguments):
        command = ["kubectl", "-n", namespace, "get", *arguments, "-o", "json"]
        return json.loads(subprocess.check_output(command))

    deployment_revision, pods = check_rollout(
        get("deployment", deployment), get("replicasets")["items"], get("pods")["items"],
        container, revision, image,
    )
    print(json.dumps({"deploymentRevision": deployment_revision, "readyPods": pods}))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError, subprocess.CalledProcessError) as error:
        raise SystemExit(str(error))
