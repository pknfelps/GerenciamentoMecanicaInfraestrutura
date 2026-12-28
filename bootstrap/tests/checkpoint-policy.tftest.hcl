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

run "only_json_checkpoints_and_existing_sam_prefixes_bypass_artifact_creation_guard" {
  command = plan

  assert {
    condition = toset(one([
      for statement in jsondecode(aws_s3_bucket_policy.shared["artifacts"].policy).Statement : statement.NotResource
      if statement.Sid == "RequireConditionalArtifactCreation"
      ])) == toset([
      "arn:aws:s3:::mecanica-artifacts-121754142617-us-east-1/sam/auth/hom/*",
      "arn:aws:s3:::mecanica-artifacts-121754142617-us-east-1/sam/auth/prd/*",
      "arn:aws:s3:::mecanica-artifacts-121754142617-us-east-1/sam/email/hom/*",
      "arn:aws:s3:::mecanica-artifacts-121754142617-us-east-1/sam/email/prd/*",
      "arn:aws:s3:::mecanica-artifacts-121754142617-us-east-1/operations/hom/*.json",
      "arn:aws:s3:::mecanica-artifacts-121754142617-us-east-1/operations/prd/*.json"
    ])
    error_message = "Somente os checkpoints JSON dos dois ambientes e os prefixos SAM existentes podem sair do deny de criacao de artefatos."
  }
  assert {
    condition = alltrue([
      for statement in jsondecode(aws_s3_bucket_policy.shared["artifacts"].policy).Statement :
      statement.Effect == "Deny" && statement.Principal == "*" && statement.Action == "s3:PutObject" &&
      statement.Condition.Null["s3:if-none-match"] == "true" && statement.Condition.Bool["s3:ObjectCreationOperation"] == "true"
      if statement.Sid == "RequireConditionalArtifactCreation"
    ])
    error_message = "A protecao dos artefatos comuns deve continuar exigindo If-None-Match."
  }
}

run "checkpoint_bucket_policy_rejects_unconditional_and_wildcard_updates" {
  command = plan

  assert {
    condition = length([
      for statement in jsondecode(aws_s3_bucket_policy.shared["artifacts"].policy).Statement : statement
      if contains(["RequireConditionalOperationCheckpointWrites", "RejectWildcardOperationCheckpointETag", "RejectNonWildcardOperationCheckpointCreation"], statement.Sid)
      ]) == 3 && alltrue([
      for statement in jsondecode(aws_s3_bucket_policy.shared["artifacts"].policy).Statement :
      statement.Effect == "Deny" && statement.Principal == "*" && statement.Action == "s3:PutObject" &&
      toset(statement.Resource) == toset(local.operation_checkpoint_arns) &&
      statement.Condition.Bool["s3:ObjectCreationOperation"] == "true"
      if contains(["RequireConditionalOperationCheckpointWrites", "RejectWildcardOperationCheckpointETag", "RejectNonWildcardOperationCheckpointCreation"], statement.Sid)
    ])
    error_message = "Os tres denies de checkpoint devem valer somente para PutObject dos JSONs de Hom/Prd."
  }
  assert {
    condition = (
      one([for s in local.operation_checkpoint_write_guards : s.Condition.Null if s.Sid == "RequireConditionalOperationCheckpointWrites"]) == { "s3:if-none-match" = "true", "s3:if-match" = "true" } &&
      one([for s in local.operation_checkpoint_write_guards : s.Condition.StringEquals["s3:if-match"] if s.Sid == "RejectWildcardOperationCheckpointETag"]) == "*" &&
      one([for s in local.operation_checkpoint_write_guards : s.Condition.Null["s3:if-none-match"] if s.Sid == "RejectNonWildcardOperationCheckpointCreation"]) == "false" &&
      one([for s in local.operation_checkpoint_write_guards : s.Condition.StringNotEquals["s3:if-none-match"] if s.Sid == "RejectNonWildcardOperationCheckpointCreation"]) == "*"
    )
    error_message = "Criacao exige If-None-Match *, atualizacao exige If-Match especifico e escrita sem condicao deve ser negada."
  }
}

run "checkpoint_guards_do_not_change_state_bucket_or_lock_delete_protection" {
  command = plan

  assert {
    condition = alltrue([
      for key, bucket in aws_s3_bucket_policy.shared :
      length(jsondecode(bucket.policy).Statement) == 1 && jsondecode(bucket.policy).Statement[0].Sid == "DenyInsecureTransport"
      if key != "artifacts"
    ])
    error_message = "O bucket de estado e outros buckets nao podem receber excecoes de checkpoint."
  }
  assert {
    condition = length([
      for s in jsondecode(aws_s3_bucket_policy.shared["artifacts"].policy).Statement : s
      if contains(["RequireEnvironmentLockETag", "RejectWildcardEnvironmentLockETag", "ProtectEnvironmentLockVersions"], s.Sid)
      ]) == 3 && alltrue([
      for s in local.environment_lock_delete_guards : contains(jsondecode(aws_s3_bucket_policy.shared["artifacts"].policy).Statement, s)
    ])
    error_message = "Os denies de exclusao e versoes das travas devem permanecer intactos."
  }
}
