mock_provider "aws" {}

variables {
  aws_account_id       = "121754142617"
  new_relic_account_id = "1234567"
  github_subject_prefixes = {
    api      = "repo:pknfelps/GerenciamentoMecanicaSistema"
    infra    = "repo:pknfelps/GerenciamentoMecanicaInfraestrutura"
    database = "repo:pknfelps/GerenciamentoMecanicaBancoDados"
    auth     = "repo:pknfelps/GerenciamentoMecanicaServerless"
  }
}

run "workload_repositories_and_roles" {
  command = plan

  assert {
    condition = toset(keys(aws_ecr_repository.workload)) == toset([
      "atendimento", "os", "catalogo-estoque", "pagamento", "compositor",
      ]) && alltrue([
      for component, repository in aws_ecr_repository.workload :
      repository.name == "mecanica/${component}"
      && repository.image_tag_mutability == "IMMUTABLE"
      && !repository.force_delete
    ])
    error_message = "O bootstrap deve manter cinco repositórios de imagem imutáveis, um por workload."
  }

  assert {
    condition = length(aws_iam_role.workload_deploy) == 10 && alltrue([
      for key, role in aws_iam_role.workload_deploy :
      role.name == "mecanica-${key}-github" && role.path == "/mecanica/pipelines/"
    ])
    error_message = "Cada workload deve ter uma role de deploy própria em hom e prd."
  }

  assert {
    condition = alltrue([
      for key, role in aws_iam_role.workload_deploy :
      jsondecode(role.assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:repository_owner_id"] == "114608389"
      && jsondecode(role.assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:repository_id"] == local.workload_deployments[key].repository_id
      && jsondecode(role.assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:ref"] == (startswith(key, "hom-") ? "refs/heads/develop" : "refs/heads/main")
      && jsondecode(role.assume_role_policy).Statement[0].Condition.StringLike["token.actions.githubusercontent.com:job_workflow_ref"] == "pknfelps/GerenciamentoMecanicaInfraestrutura/.github/workflows/reusable-service-deploy.yml@*"
      && alltrue([
        for subject in jsondecode(role.assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:sub"] :
        endswith(subject, ":environment:${local.workload_deployments[key].environment}") && !strcontains(subject, "*")
      ])
    ])
    error_message = "A confiança deve vincular o GitHub, o repositório, a branch e o Environment aprovados."
  }

  assert {
    condition = alltrue([
      for environment in ["hom", "prd"] :
      jsondecode(aws_iam_role.workload_deploy["${environment}-os"].assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:workflow"] == "Deploy OS"
      && jsondecode(aws_iam_role.workload_deploy["${environment}-compositor"].assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:workflow"] == "Deploy Compositor"
    ])
    error_message = "Os dois workloads no repositório de OS devem assumir roles com claims de workflow distintos."
  }

  assert {
    condition = alltrue([
      for key, policy in aws_iam_role_policy.workload_deploy :
      { for statement in jsondecode(policy.policy).Statement : statement.Sid => statement.Resource } == {
        EcrAuthentication = "*"
        PublishOwnImage   = "arn:aws:ecr:us-east-1:121754142617:repository/mecanica/${local.workload_deployments[key].component}"
        ReadDeployCluster = "arn:aws:eks:us-east-1:121754142617:cluster/mecanica-${local.workload_deployments[key].environment}-eks"
        ReadOwnOpenApi = [
          "arn:aws:s3:::mecanica-artifacts-121754142617-us-east-1/contracts/${local.workload_deployments[key].component}/*/openapi.json",
          "arn:aws:s3:::mecanica-artifacts-121754142617-us-east-1/contracts/${local.workload_deployments[key].component}/*/openapi.json.sha256",
        ]
        CreateOwnOpenApi = [
          "arn:aws:s3:::mecanica-artifacts-121754142617-us-east-1/contracts/${local.workload_deployments[key].component}/*/openapi.json",
          "arn:aws:s3:::mecanica-artifacts-121754142617-us-east-1/contracts/${local.workload_deployments[key].component}/*/openapi.json.sha256",
        ]
      }
      && one([for statement in jsondecode(policy.policy).Statement : statement if statement.Sid == "EcrAuthentication"]).Action == "ecr:GetAuthorizationToken"
      && one([for statement in jsondecode(policy.policy).Statement : statement if statement.Sid == "CreateOwnOpenApi"]).Condition.StringEquals["s3:if-none-match"] == "*"
    ])
    error_message = "Cada role deve consultar o próprio cluster e publicar somente sua imagem e seus contratos no S3."
  }
}
