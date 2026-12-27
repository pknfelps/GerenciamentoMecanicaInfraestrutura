mock_provider "aws" {}
variables {
  aws_account_id                    = "121754142617"
  existing_github_oidc_provider_arn = "arn:aws:iam::121754142617:oidc-provider/token.actions.githubusercontent.com"
  new_relic_account_id              = "1234567"
  github_subject_prefixes = {
    api      = "repo:pknfelps/GerenciamentoMecanicaSistema"
    infra    = "repo:pknfelps/GerenciamentoMecanicaInfraestrutura"
    database = "repo:pknfelps/GerenciamentoMecanicaBancoDados"
    auth     = "repo:pknfelps/GerenciamentoMecanicaServerless"
  }
}
run "coordinator_only_owns_conditional_environment_locks_and_operation_records" {
  command = plan
  assert {
    condition = (alltrue([
      for environment, policy in aws_iam_role_policy.coordinator :
      alltrue([for statement in jsondecode(policy.policy).Statement :
        alltrue([for action in flatten([statement.Action]) : contains(["s3:GetObject", "s3:PutObject", "s3:DeleteObject"], action)]) &&
        alltrue([for resource in flatten([statement.Resource]) : resource == local.environment_lock_arns[environment] || resource == "${local.bucket_arns.artifacts}/operations/${environment}/*.json"]) &&
        (statement.Action != "s3:DeleteObject" || statement.Resource == [local.environment_lock_arns[environment]])
      ]) &&
      endswith(jsondecode(aws_iam_role.coordinator[environment].assume_role_policy).Statement[0].Condition.StringLike["token.actions.githubusercontent.com:job_workflow_ref"], "/reusable-environment-cycle.yml@*") &&
      jsondecode(aws_iam_role.coordinator[environment].assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:ref"] == (environment == "hom" ? "refs/heads/develop" : "refs/heads/main")
    ]))
    error_message = "O coordenador nao pode provisionar infraestrutura, consultar segredos, apagar artefatos/checkpoints ou autenticar fora da branch/workflow permitidos."
  }
  assert {
    condition = (alltrue([
      for policy in aws_iam_role_policy.coordinator : alltrue([
        for statement in jsondecode(policy.policy).Statement :
        try(statement.Condition.StringEquals["s3:if-none-match"] == "*", false) ||
        try(statement.Condition.Null["s3:if-match"] == "false" && statement.Condition.StringNotEquals["s3:if-match"] == "*", false)
        if statement.Action == "s3:PutObject" || statement.Action == ["s3:PutObject"]
      ])
    ]))
    error_message = "Toda escrita de lock/checkpoint deve exigir uma condicao de criacao ou ETag exato."
  }
}
run "owner_resource_creation_and_leases_do_not_grant_cross_owner_data_or_secret_access" {
  command = plan
  assert {
    condition = (alltrue([
      for key, policy in aws_iam_policy.workload_data_provision :
      length(policy.policy) <= 6144 && alltrue([for statement in jsondecode(policy.policy).Statement :
        alltrue([for action in flatten([statement.Action]) : contains([
          "sqs:CreateQueue", "sqs:TagQueue", "sqs:UntagQueue", "dynamodb:CreateTable", "dynamodb:UpdateTable", "dynamodb:TagResource", "dynamodb:UntagResource", "dynamodb:UpdateContinuousBackups", "dynamodb:UpdateTimeToLive", "dynamodb:DescribeContributorInsights", "dynamodb:DescribeKinesisStreamingDestination"
        ], action)]) && alltrue([for resource in flatten([statement.Resource]) : strcontains(resource, "-${local.workload_deployments[key].environment}-${local.workload_deployments[key].component}-")])
      ])
      ]) && jsondecode(aws_iam_role_policy.cycle_publication_lease_read.policy).Statement[0].Action == "s3:GetObject" &&
    toset(jsondecode(aws_iam_role_policy.cycle_publication_lease_read.policy).Statement[0].Resource) == toset(values(local.environment_lock_arns)))
    error_message = "Proprietarios so criam seus dados; o publicador CI so verifica a trava, sem altera-la ou ampliar leitura de segredos."
  }
}
