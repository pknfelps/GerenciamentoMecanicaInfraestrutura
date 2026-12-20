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

run "gateway_reads_and_grants_only_its_live_aliases" {
  command = plan
  assert {
    condition = alltrue([
      for environment, policy in local.gateway_policies :
      alltrue([
        for sid in ["GrantOnlyApiGatewayInvocation", "InspectGatewayAliases"] :
        toset(one([for statement in policy.Statement : statement if statement.Sid == sid]).Resource) == toset([
          "arn:aws:lambda:${var.aws_region}:${var.aws_account_id}:function:${var.project_name}-${environment}-auth:live",
          "arn:aws:lambda:${var.aws_region}:${var.aws_account_id}:function:${var.project_name}-${environment}-jwt-authorizer:live"
        ])
      ]) &&
      one([for statement in policy.Statement : statement if statement.Sid == "GrantOnlyApiGatewayInvocation"]).Condition.StringEquals["lambda:Principal"] == "apigateway.amazonaws.com" &&
      one([for statement in policy.Statement : statement if statement.Sid == "InspectGatewayAliases"]).Action == ["lambda:GetAlias"] &&
      contains(one([for statement in policy.Statement : statement if statement.Sid == "ManageEnvironmentInvocationPermission"]).Resource,
      "arn:aws:lambda:${var.aws_region}:${var.aws_account_id}:function:${var.project_name}-${environment}-auth:*")
    ])
    error_message = "Somente os aliases live do ambiente podem receber novas permissoes; manter a limpeza das permissoes numericas antigas."
  }
  assert {
    condition     = alltrue([for policy in local.gateway_policies : length(jsonencode(policy)) <= 6144])
    error_message = "A policy gerenciada do Gateway precisa permanecer no limite IAM."
  }
}
