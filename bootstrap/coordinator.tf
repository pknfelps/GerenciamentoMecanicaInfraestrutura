resource "aws_iam_role" "coordinator" {
  for_each = local.environments
  name     = "${var.project_name}-${each.key}-coordinator-github"
  path     = "/${var.project_name}/pipelines/"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow", Action = "sts:AssumeRoleWithWebIdentity"
      Principal = { Federated = local.oidc_arn }
      Condition = {
        StringEquals = {
          "token.actions.githubusercontent.com:aud"                 = "sts.amazonaws.com"
          "token.actions.githubusercontent.com:repository_owner_id" = local.workload_github_owner_id
          "token.actions.githubusercontent.com:sub"                 = [for subject in distinct([var.github_subject_prefixes.infra, "repo:pknfelps/GerenciamentoMecanicaInfraestrutura"]) : "${subject}:environment:${each.key}"]
          "token.actions.githubusercontent.com:ref"                 = each.key == "hom" ? "refs/heads/develop" : "refs/heads/main"
        }
        StringLike = {
          "token.actions.githubusercontent.com:job_workflow_ref" = "pknfelps/GerenciamentoMecanicaInfraestrutura/.github/workflows/reusable-environment-cycle.yml@*"
        }
      }
    }]
  })
  tags = { Environment = each.key, Component = "coordinator" }
  lifecycle { prevent_destroy = true }
}

resource "aws_iam_role_policy" "coordinator" {
  for_each = local.environments
  role     = aws_iam_role.coordinator[each.key].name
  name     = "coordinate-only-operation-records"
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = concat(local.environment_lock_access[each.key], [{
      Effect   = "Allow", Action = "s3:GetObject"
      Resource = "${local.bucket_arns.artifacts}/operations/${each.key}/*.json"
      }, {
      Effect    = "Allow", Action = "s3:PutObject"
      Resource  = "${local.bucket_arns.artifacts}/operations/${each.key}/*.json"
      Condition = { StringEquals = { "s3:if-none-match" = "*" } }
      }, {
      Effect    = "Allow", Action = "s3:PutObject"
      Resource  = "${local.bucket_arns.artifacts}/operations/${each.key}/*.json"
      Condition = { Null = { "s3:if-match" = "false" }, StringNotEquals = { "s3:if-match" = "*" } }
    }])
  })
}

# Existing service roles already have the conditional lock permissions. The other owners use the same contract.
resource "aws_iam_policy" "cycle_owner_lease" {
  for_each = local.environments
  name     = "${var.project_name}-${each.key}-owner-operation-lease"
  path     = "/${var.project_name}/pipelines/"
  policy   = jsonencode({ Version = "2012-10-17", Statement = local.environment_lock_access[each.key] })
}

resource "aws_iam_role_policy_attachment" "cycle_pipeline_lease" {
  for_each   = { for key, role in local.roles : key => role if contains(["database", "gateway", "auth"], role.component) }
  role       = aws_iam_role.pipeline[each.key].name
  policy_arn = aws_iam_policy.cycle_owner_lease[each.value.environment].arn
}

resource "aws_iam_role_policy_attachment" "cycle_email_lease" {
  for_each   = local.environments
  role       = aws_iam_role.email_pipeline[each.key].name
  policy_arn = aws_iam_policy.cycle_owner_lease[each.key].arn
}

# Publication uses the CI identity: it only needs to verify the parent lease, never acquire/release it.
resource "aws_iam_role_policy" "cycle_publication_lease_read" {
  name = "verify-parent-operation-lease"
  role = aws_iam_role.auth_ci.name
  policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Action = "s3:GetObject", Resource = values(local.environment_lock_arns) }]
  })
}

resource "aws_iam_policy" "workload_data_provision" {
  for_each = { for key, workload in local.workload_deployments : key => workload if contains(["os", "catalogo-estoque", "pagamento"], workload.component) }
  name     = "${var.project_name}-${each.key}-provision-own-data"
  path     = "/${var.project_name}/pipelines/"
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = concat([{
      Effect   = "Allow"
      Action   = ["sqs:CreateQueue", "sqs:TagQueue", "sqs:UntagQueue"]
      Resource = [for suffix in ["", "-dlq"] : "arn:aws:sqs:${var.aws_region}:${var.aws_account_id}:${var.project_name}-${each.value.environment}-${each.value.component}-inbox${suffix}"]
      }], each.value.component == "pagamento" ? [{
      Effect = "Allow"
      Action = ["dynamodb:CreateTable", "dynamodb:UpdateTable", "dynamodb:TagResource", "dynamodb:UntagResource", "dynamodb:UpdateContinuousBackups", "dynamodb:UpdateTimeToLive", "dynamodb:DescribeContributorInsights", "dynamodb:DescribeKinesisStreamingDestination"]
      Resource = [for table in ["quotes", "charges", "payments", "order-charge-state", "integration-events"] :
      "arn:aws:dynamodb:${var.aws_region}:${var.aws_account_id}:table/${var.project_name}-${each.value.environment}-pagamento-${table}"]
    }] : [])
  })
}

resource "aws_iam_role_policy_attachment" "workload_data_provision" {
  for_each   = aws_iam_policy.workload_data_provision
  role       = aws_iam_role.workload_deploy[each.key].name
  policy_arn = each.value.arn
}
