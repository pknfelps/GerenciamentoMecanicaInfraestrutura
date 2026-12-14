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
