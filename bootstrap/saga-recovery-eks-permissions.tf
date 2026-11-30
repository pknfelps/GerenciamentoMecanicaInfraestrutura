locals {
  saga_recovery_role_arns = {
    for environment, role in aws_iam_role.saga_recovery : environment => role.arn
  }
  saga_recovery_group = "mecanica:saga-recovery"

  # A entrada pertence à role de recuperação deste ambiente.
  saga_recovery_entry_arns = {
    for environment in local.environments : environment =>
    "arn:aws:eks:${var.aws_region}:${var.aws_account_id}:access-entry/${var.project_name}-${environment}-eks/role/${var.aws_account_id}/${var.project_name}-${environment}-saga-recovery-github/*"
  }
}

resource "aws_iam_role_policy" "base_saga_recovery_access" {
  for_each = local.environments
  name     = "saga-recovery-access-entry"
  role     = aws_iam_role.pipeline["${each.key}-base"].id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "CreateSagaRecoveryAccessEntry"
        Effect   = "Allow"
        Action   = ["eks:CreateAccessEntry"]
        Resource = "arn:aws:eks:${var.aws_region}:${var.aws_account_id}:cluster/${var.project_name}-${each.key}-eks"
        Condition = {
          StringEquals = {
            "eks:principalArn"    = local.saga_recovery_role_arns[each.key]
            "eks:accessEntryType" = "STANDARD"
          }
          "ForAllValues:StringEquals" = { "eks:kubernetesGroups" = [local.saga_recovery_group] }
          Null                        = { "eks:kubernetesGroups" = "false" }
        }
      },
      {
        Sid    = "ReadAndDeleteSagaRecoveryAccessEntry"
        Effect = "Allow"
        Action = [
          "eks:DescribeAccessEntry", "eks:DeleteAccessEntry", "eks:ListAssociatedAccessPolicies",
          "eks:ListTagsForResource", "eks:TagResource", "eks:UntagResource"
        ]
        Resource = local.saga_recovery_entry_arns[each.key]
      },
      {
        Sid      = "UpdateSagaRecoveryAccessEntry"
        Effect   = "Allow"
        Action   = ["eks:UpdateAccessEntry"]
        Resource = local.saga_recovery_entry_arns[each.key]
        Condition = {
          "ForAllValues:StringEquals" = { "eks:kubernetesGroups" = [local.saga_recovery_group] }
        }
      }
    ]
  })
}
