mock_provider "aws" {}

variables {
  aws_account_id = "123456789012"
  github_subject_prefixes = {
    api      = "repo:pknfelps/GerenciamentoMecanicaSistema"
    infra    = "repo:pknfelps/GerenciamentoMecanicaInfraestrutura"
    database = "repo:pknfelps/GerenciamentoMecanicaBancoDados"
    auth     = "repo:pknfelps/GerenciamentoMecanicaServerless"
  }
  new_relic_account_id = "1234567"
}

run "operational_email_mapping_permissions" {
  command = plan
  assert {
    condition = alltrue([
      for environment, policy in local.email_provision_policies :
      one([for statement in policy.Statement : statement if statement.Sid == "CreateOperationalEmailMapping"]).Resource == "*" &&
      one([for statement in policy.Statement : statement if statement.Sid == "CreateOperationalEmailMapping"]).Condition.StringEquals["aws:RequestedRegion"] == var.aws_region &&
      one([for statement in policy.Statement : statement if statement.Sid == "ManageOperationalEmailMapping"]).Resource == "arn:aws:lambda:${var.aws_region}:${var.aws_account_id}:event-source-mapping:*" &&
      alltrue([
        for sid in ["CreateOperationalEmailMapping", "ManageOperationalEmailMapping"] :
        toset(one([for statement in policy.Statement : statement if statement.Sid == sid]).Condition.ArnLike["lambda:FunctionArn"]) == toset([
          "arn:aws:lambda:${var.aws_region}:${var.aws_account_id}:function:${var.project_name}-${environment}-email",
          "arn:aws:lambda:${var.aws_region}:${var.aws_account_id}:function:${var.project_name}-${environment}-email:*"
        ])
      ])
    ])
    error_message = "Somente a EmailFunction do próprio ambiente pode ter seus vínculos SQS gerenciados pela pipeline."
  }
  assert {
    condition     = alltrue([for policy in local.email_provision_policies : length(jsonencode(policy)) <= 6144])
    error_message = "A política gerenciada de Email deve permanecer no limite IAM de 6144 caracteres."
  }
}


run "email_telemetry_permissions_are_hom_only" {
  command = plan

  override_resource {
    target          = aws_secretsmanager_secret.newrelic["hom"]
    override_during = plan
    values          = { arn = "arn:aws:secretsmanager:us-east-1:123456789012:secret:/mecanica/hom/observability/newrelic-license-key-AbCd12" }
  }

  assert {
    condition = (
      [for statement in local.email_runtime_policies["hom"].Statement : statement if statement.Sid == "ReadNewRelicLicenseKey"] == [{
        Sid      = "ReadNewRelicLicenseKey"
        Effect   = "Allow"
        Action   = ["secretsmanager:GetSecretValue"]
        Resource = aws_secretsmanager_secret.newrelic["hom"].arn
      }] &&
      length([for statement in local.email_runtime_policies["prd"].Statement : statement if contains(statement.Action, "secretsmanager:GetSecretValue")]) == 0
    )
    error_message = "Somente Hom pode ler a chave New Relic, pelo ARN exato; Prd não recebe acesso a segredos."
  }
  assert {
    condition = (
      [for statement in local.email_provision_policies["hom"].Statement : statement if statement.Sid == "ReadPinnedCollectorLayer"] == [{
        Sid      = "ReadPinnedCollectorLayer"
        Effect   = "Allow"
        Action   = ["lambda:GetLayerVersion"]
        Resource = "arn:aws:lambda:us-east-1:184161586896:layer:opentelemetry-collector-amd64-0_22_0:1"
      }] &&
      length([for statement in local.email_provision_policies["prd"].Statement : statement if contains(statement.Action, "lambda:GetLayerVersion")]) == 0
    )
    error_message = "Somente a pipeline de Hom pode consultar a versão fixada do Collector de e-mail."
  }
  assert {
    condition = alltrue([
      for env, policy in local.email_runtime_policies :
      length(jsonencode(policy)) <= 10240 &&
      length([for statement in policy.Statement : statement if anytrue([for action in statement.Action : startswith(action, "dynamodb:") || startswith(action, "rds:") || startswith(action, "ssm:")])]) == 0
    ]) && alltrue([for policy in local.email_provision_policies : length(jsonencode(policy)) <= 6144])
    error_message = "As novas permissões devem respeitar os limites IAM e não acrescentar acesso a banco/JWT/configurações."
  }
}

run "email_recovery_can_inventory_mappings_only_in_the_requested_region" {
  command = plan

  assert {
    condition = alltrue([for policy in local.email_provision_policies :
      one([for statement in policy.Statement : statement if statement.Sid == "ReadRegionalMetadata"]).Resource == "*" &&
      one([for statement in policy.Statement : statement if statement.Sid == "ReadRegionalMetadata"]).Condition.StringEquals["aws:RequestedRegion"] == var.aws_region &&
      contains(one([for statement in policy.Statement : statement if statement.Sid == "ReadRegionalMetadata"]).Action, "lambda:ListEventSourceMappings")
    ])
    error_message = "A retomada pode inventariar mappings somente na região prevista, preservando as permissões de escrita por função."
  }
}
