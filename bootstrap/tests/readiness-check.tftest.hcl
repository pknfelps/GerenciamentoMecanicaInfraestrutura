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

run "readiness_identity_only_reads_metadata_and_uses_the_authorized_workflow" {
  command = plan
  assert {
    condition = alltrue([
      for environment, policy in aws_iam_role_policy.readiness_check : alltrue([
        for statement in jsondecode(policy.policy).Statement : alltrue([
          for action in flatten([statement.Action]) :
          contains(["eks:DescribeCluster", "eks:DescribeNodegroup", "eks:DescribeAddon", "rds:DescribeDBInstances", "sqs:GetQueueUrl", "sqs:GetQueueAttributes", "dynamodb:DescribeTable", "ssm:GetParameter", "cloudformation:DescribeStacks", "lambda:GetAlias", "lambda:GetFunctionConfiguration", "apigateway:GET"], action)
        ]) && !contains(flatten([statement.Resource]), "*")
      ]) &&
      jsondecode(aws_iam_role.readiness_check[environment].assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:ref"] == (environment == "hom" ? "refs/heads/develop" : "refs/heads/main") &&
      endswith(jsondecode(aws_iam_role.readiness_check[environment].assume_role_policy).Statement[0].Condition.StringLike["token.actions.githubusercontent.com:job_workflow_ref"], "/reusable-readiness.yml@*") &&
      jsondecode(aws_iam_role.readiness_check[environment].assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:sub"] == ["repo:pknfelps/GerenciamentoMecanicaInfraestrutura:environment:${environment}"]
    ])
    error_message = "O leitor de prontidao nao pode alterar recursos, ler Secrets/objetos/mensagens ou autenticar fora de Infraestrutura/workflow/branch do ambiente."
  }
  assert {
    condition = alltrue([
      for environment, policy in aws_iam_role_policy.readiness_check :
      alltrue([for statement in jsondecode(policy.policy).Statement :
        alltrue([for resource in flatten([statement.Resource]) : strcontains(resource, "-${environment}-") || strcontains(resource, "/${environment}/")])
        if statement.Action != "apigateway:GET"
      ]) && one([for statement in jsondecode(policy.policy).Statement : statement if statement.Action == "apigateway:GET"]).Condition.StringEquals["aws:ResourceTag/Environment"] == environment
    ])
    error_message = "Leituras devem ficar no ambiente; APIs com ID dinamico exigem tags do proprio ambiente."
  }
}

run "base_can_only_grant_namespaced_view_and_service_roles_only_read_the_initialization_target" {
  command = plan
  assert {
    condition = alltrue([
      for environment, policy in aws_iam_policy.base_readiness_access :
      length(policy.policy) <= 6144 &&
      one([for statement in jsondecode(policy.policy).Statement : statement if statement.Action == "eks:AssociateAccessPolicy"]).Condition.StringEquals["eks:policyArn"] == "arn:aws:eks::aws:cluster-access-policy/AmazonEKSViewPolicy" &&
      one([for statement in jsondecode(policy.policy).Statement : statement if statement.Action == "eks:AssociateAccessPolicy"]).Condition.StringEquals["eks:accessScope"] == "namespace" &&
      toset(one([for statement in jsondecode(policy.policy).Statement : statement if statement.Action == "eks:AssociateAccessPolicy"]).Condition["ForAllValues:StringEquals"]["eks:namespaces"]) == toset(local.readiness_namespaces)
      ]) && alltrue([
      for key, policy in aws_iam_role_policy.workload_readiness_target :
      jsondecode(policy.policy).Statement[0].Action == "ssm:GetParameter" &&
      endswith(jsondecode(policy.policy).Statement[0].Resource, "/${local.workload_deployments[key].environment}/database/v2/initialization-target") &&
      contains(["atendimento", "os", "catalogo-estoque"], local.workload_deployments[key].component)
    ])
    error_message = "A base concede apenas View nos namespaces previstos; proprietarios SQL so leem o parametro de metadados do seu ambiente."
  }
}
