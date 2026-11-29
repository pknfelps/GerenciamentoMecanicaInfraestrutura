# The database pipeline manages only these six credentials in its own environment.
locals {
  service_database_secret_names = flatten([
    for service in ["atendimento", "os", "catalogo-estoque"] : [service, "${service}-init"]
  ])
  service_database_secret_arns = {
    for environment in local.environments : environment => [
      for name in local.service_database_secret_names :
      "arn:aws:secretsmanager:${var.aws_region}:${var.aws_account_id}:secret:/mecanica/${environment}/database/${name}-??????"
    ]
  }
  service_database_secret_policies = {
    for environment, arns in local.service_database_secret_arns : environment => {
      Version = "2012-10-17"
      Statement = [
        {
          Sid      = "CreateServiceCredentials"
          Effect   = "Allow"
          Action   = ["secretsmanager:CreateSecret", "secretsmanager:TagResource"]
          Resource = arns
          Condition = {
            StringEquals = {
              "aws:RequestedRegion"        = var.aws_region
              "aws:RequestTag/Project"     = var.project_name
              "aws:RequestTag/Environment" = environment
              "aws:RequestTag/ManagedBy"   = "Terraform"
            }
          }
        },
        {
          Sid    = "ReadServiceCredentialMetadata"
          Effect = "Allow"
          Action = [
            "secretsmanager:DescribeSecret",
            "secretsmanager:GetResourcePolicy",
            "secretsmanager:ListSecretVersionIds"
          ]
          Resource  = arns
          Condition = { StringEquals = { "aws:RequestedRegion" = var.aws_region } }
        },
        {
          Sid    = "ManageServiceCredentials"
          Effect = "Allow"
          Action = [
            "secretsmanager:GetSecretValue",
            "secretsmanager:PutSecretValue",
            "secretsmanager:UpdateSecret",
            "secretsmanager:UpdateSecretVersionStage",
            "secretsmanager:DeleteSecret",
            "secretsmanager:RestoreSecret",
            "secretsmanager:TagResource",
            "secretsmanager:UntagResource"
          ]
          Resource = arns
          Condition = {
            StringEquals = {
              "aws:RequestedRegion"         = var.aws_region
              "aws:ResourceTag/Project"     = var.project_name
              "aws:ResourceTag/Environment" = environment
              "aws:ResourceTag/ManagedBy"   = "Terraform"
            }
          }
        }
      ]
    }
  }
}

resource "aws_iam_policy" "database_service_credentials" {
  for_each = local.environments
  name     = "${var.project_name}-${each.key}-database-service-credentials"
  path     = "/${var.project_name}/pipelines/"
  policy   = jsonencode(local.service_database_secret_policies[each.key])
}

resource "aws_iam_role_policy_attachment" "database_service_credentials" {
  for_each   = local.environments
  role       = aws_iam_role.pipeline["${each.key}-database"].name
  policy_arn = aws_iam_policy.database_service_credentials[each.key].arn
}
