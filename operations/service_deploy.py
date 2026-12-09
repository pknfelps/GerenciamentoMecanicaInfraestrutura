"""Check CI evidence, render a digest-pinned overlay and verify its rollout."""

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic, sleep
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


def wait_for_push_ci(get, branch, revision, timeout=1500):
    filters = urlencode({"branch": branch, "head_sha": revision, "event": "push", "per_page": 1})
    path = f"actions/workflows/ci.yml/runs?{filters}"
    deadline = monotonic() + timeout
    while True:
        runs = get(path)["workflow_runs"]
        if runs and runs[0]["status"] == "completed":
            run = runs[0]
            require(
                run["conclusion"] == "success",
                f"A CI {run['id']} da revisão {revision} terminou com resultado {run['conclusion']}.",
            )
            return run["id"], run["run_attempt"]
        remaining = deadline - monotonic()
        require(remaining > 0, f"A CI de {branch} para a revisão {revision} não concluiu no prazo.")
        sleep(min(15, remaining))


def check_ci(get, repository, revision, run_id, attempt):
    run_path = f"actions/runs/{run_id}"
    run = get(f"{run_path}/attempts/{attempt}")
    require(
        run["id"] == run_id and run["run_attempt"] == attempt
        and run["status"] == "completed" and run["conclusion"] == "success"
        and run["repository"]["full_name"] == repository
        and run["head_repository"]["full_name"] == repository
        and run["head_sha"] == revision
        and run["head_branch"] in ("develop", "main")
        and run["event"] in ("push", "workflow_dispatch")
        and run["path"].split("@", 1)[0] == CI_WORKFLOW,
        "A execução precisa ser a CI aprovada do mesmo repositório e SHA em develop ou main.",
    )
    require(
        any(
            re.fullmatch(rf"{re.escape(REUSABLE_CI)}@[0-9a-f]{{40}}", workflow["path"])
            and workflow["path"].endswith(f"@{workflow['sha']}")
            for workflow in run.get("referenced_workflows") or []
        ),
        "A CI precisa usar o workflow reutilizável de Infraestrutura fixado por SHA.",
    )

    # A GitHub rerun may contain only the jobs that were repeated in that attempt.
    pending = REQUIRED_JOBS.copy()
    for number in range(attempt, 0, -1):
        response = get(f"{run_path}/attempts/{number}/jobs?per_page=100")
        require(response["total_count"] <= len(response["jobs"]), "A CI excedeu 100 jobs por tentativa.")
        found = pending.intersection(job["name"].rsplit(" / ", 1)[-1] for job in response["jobs"])
        for job in response["jobs"]:
            name = job["name"].rsplit(" / ", 1)[-1]
            if name in found:
                require(
                    job["status"] == "completed" and job["conclusion"] == "success" and job["head_sha"] == revision,
                    f"Job {name} sem aprovação para o SHA solicitado.",
                )
        pending.difference_update(found)
        if not pending:
            return
    raise ValueError(f"Jobs obrigatórios ausentes: {', '.join(sorted(pending))}.")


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
        if env["GITHUB_EVENT_NAME"] == "push":
            run_id, attempt = wait_for_push_ci(github_get, env["GITHUB_REF_NAME"], revision)
        else:
            run_id, attempt = int(env["CI_RUN_ID"]), int(env["CI_ATTEMPT"])
        check_ci(github_get, env["GITHUB_REPOSITORY"], revision, run_id, attempt)
        print(f"{run_id} {attempt}")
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
