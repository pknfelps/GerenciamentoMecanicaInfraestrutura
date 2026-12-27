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

run "gateway_reads_own_functions_and_grants_only_live_aliases" {
  command = plan
  assert {
    condition = alltrue([
      for environment, policy in local.gateway_policies :
      toset(one([for statement in policy.Statement : statement if statement.Sid == "GrantOnlyApiGatewayInvocation"]).Resource) == toset([
        "arn:aws:lambda:${var.aws_region}:${var.aws_account_id}:function:${var.project_name}-${environment}-auth:live",
        "arn:aws:lambda:${var.aws_region}:${var.aws_account_id}:function:${var.project_name}-${environment}-jwt-authorizer:live"
      ]) &&
      one([for statement in policy.Statement : statement if statement.Sid == "GrantOnlyApiGatewayInvocation"]).Action == ["lambda:AddPermission"] &&
      one([for statement in policy.Statement : statement if statement.Sid == "GrantOnlyApiGatewayInvocation"]).Condition.StringEquals["lambda:Principal"] == "apigateway.amazonaws.com" &&
      toset(one([for statement in policy.Statement : statement if statement.Sid == "InspectGatewayAliases"]).Resource) == toset([
        "arn:aws:lambda:${var.aws_region}:${var.aws_account_id}:function:${var.project_name}-${environment}-auth",
        "arn:aws:lambda:${var.aws_region}:${var.aws_account_id}:function:${var.project_name}-${environment}-jwt-authorizer"
      ]) &&
      one([for statement in policy.Statement : statement if statement.Sid == "InspectGatewayAliases"]).Action == ["lambda:GetAlias"] &&
      contains(one([for statement in policy.Statement : statement if statement.Sid == "ManageEnvironmentInvocationPermission"]).Resource,
      "arn:aws:lambda:${var.aws_region}:${var.aws_account_id}:function:${var.project_name}-${environment}-auth:*")
    ])
    error_message = "A leitura de aliases deve usar somente as duas funcoes do ambiente; somente live pode receber novas permissoes, preservando a limpeza das antigas."
  }
  assert {
    condition     = alltrue([for policy in local.gateway_policies : length(jsonencode(policy)) <= 6144])
    error_message = "A policy gerenciada do Gateway precisa permanecer no limite IAM."
  }
}
