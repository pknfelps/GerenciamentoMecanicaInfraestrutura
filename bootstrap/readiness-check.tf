locals {
  readiness_namespaces = ["atendimento", "os", "catalogo-estoque", "pagamento", "compositor", "observability", "database-init", "default", "smtp4dev"]
  readiness_role_arns = { for environment in local.environments : environment =>
    "arn:aws:iam::${var.aws_account_id}:role/${var.project_name}/pipelines/${var.project_name}-${environment}-readiness-check-github"
  }
}

resource "aws_iam_role" "readiness_check" {
  for_each = local.environments
  name     = "${var.project_name}-${each.key}-readiness-check-github"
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
          "token.actions.githubusercontent.com:job_workflow_ref" = "pknfelps/GerenciamentoMecanicaInfraestrutura/.github/workflows/reusable-readiness.yml@*"
        }
      }
    }]
  })
  tags = { Environment = each.key, Component = "readiness-check" }
  lifecycle { prevent_destroy = true }
}

resource "aws_iam_role_policy" "readiness_check" {
  for_each = local.environments
  name     = "read-readiness-metadata"
  role     = aws_iam_role.readiness_check[each.key].name
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect = "Allow", Action = ["eks:DescribeCluster", "eks:DescribeNodegroup", "eks:DescribeAddon"]
      Resource = [
        "arn:aws:eks:${var.aws_region}:${var.aws_account_id}:cluster/${var.project_name}-${each.key}-eks",
        "arn:aws:eks:${var.aws_region}:${var.aws_account_id}:nodegroup/${var.project_name}-${each.key}-eks/${var.project_name}-${each.key}-eks-nodes/*",
        "arn:aws:eks:${var.aws_region}:${var.aws_account_id}:addon/${var.project_name}-${each.key}-eks/*/*"
      ]
      }, {
      Effect   = "Allow", Action = "rds:DescribeDBInstances"
      Resource = "arn:aws:rds:${var.aws_region}:${var.aws_account_id}:db:${var.project_name}-${each.key}-postgres"
      }, {
      Effect = "Allow", Action = ["sqs:GetQueueUrl", "sqs:GetQueueAttributes"]
      Resource = flatten([for queue in values(jsondecode(file("${path.module}/../config/sqs-queues.json")).queues) : [
        "arn:aws:sqs:${var.aws_region}:${var.aws_account_id}:${var.project_name}-${each.key}-${queue.name_suffix}",
        "arn:aws:sqs:${var.aws_region}:${var.aws_account_id}:${var.project_name}-${each.key}-${queue.dlq_suffix}"
      ]])
      }, {
      Effect = "Allow", Action = "dynamodb:DescribeTable"
      Resource = [for table in ["quotes", "charges", "payments", "order-charge-state", "integration-events"] :
      "arn:aws:dynamodb:${var.aws_region}:${var.aws_account_id}:table/${var.project_name}-${each.key}-pagamento-${table}"]
      }, {
      Effect = "Allow", Action = "ssm:GetParameter"
      Resource = [for field in ["database/v2/initialized", "database/v2/initialization-target", "gateway/v2/public-openapi-keys"] :
      "arn:aws:ssm:${var.aws_region}:${var.aws_account_id}:parameter/${var.project_name}/${each.key}/${field}"]
      }, {
      Effect   = "Allow", Action = "cloudformation:DescribeStacks"
      Resource = [for component in ["auth", "email"] : "arn:aws:cloudformation:${var.aws_region}:${var.aws_account_id}:stack/${var.project_name}-${each.key}-${component}/*"]
      }, {
      Effect = "Allow", Action = ["lambda:GetAlias", "lambda:GetFunctionConfiguration"]
      Resource = flatten([for component in ["auth", "email", "jwt-authorizer"] : [
        "arn:aws:lambda:${var.aws_region}:${var.aws_account_id}:function:${var.project_name}-${each.key}-${component}",
        "arn:aws:lambda:${var.aws_region}:${var.aws_account_id}:function:${var.project_name}-${each.key}-${component}:*"
      ]])
      }, {
      Effect    = "Allow", Action = "apigateway:GET"
      Resource  = ["arn:aws:apigateway:${var.aws_region}::/restapis/*", "arn:aws:apigateway:${var.aws_region}::/vpclinks/*"]
      Condition = { StringEquals = { "aws:ResourceTag/Environment" = each.key, "aws:ResourceTag/Project" = var.project_name } }
    }]
  })
}

output "readiness_roles" {
  value = { for environment, role in aws_iam_role.readiness_check : environment => role.arn }
}

resource "aws_iam_policy" "base_readiness_access" {
  for_each = local.environments
  name     = "${var.project_name}-${each.key}-base-readiness-access"
  path     = "/${var.project_name}/pipelines/"
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow", Action = "eks:CreateAccessEntry"
      Resource = "arn:aws:eks:${var.aws_region}:${var.aws_account_id}:cluster/${var.project_name}-${each.key}-eks"
      Condition = {
        StringEquals = { "eks:principalArn" = local.readiness_role_arns[each.key], "eks:accessEntryType" = "STANDARD" }
        Null         = { "eks:kubernetesGroups" = "true", "eks:username" = "true" }
      }
      }, {
      Effect   = "Allow"
      Action   = ["eks:DescribeAccessEntry", "eks:DeleteAccessEntry", "eks:ListAssociatedAccessPolicies", "eks:ListTagsForResource", "eks:TagResource", "eks:UntagResource"]
      Resource = "arn:aws:eks:${var.aws_region}:${var.aws_account_id}:access-entry/${var.project_name}-${each.key}-eks/role/${var.aws_account_id}/${var.project_name}-${each.key}-readiness-check-github/*"
      }, {
      Effect   = "Allow", Action = ["eks:DisassociateAccessPolicy"]
      Resource = "arn:aws:eks:${var.aws_region}:${var.aws_account_id}:access-entry/${var.project_name}-${each.key}-eks/role/${var.aws_account_id}/${var.project_name}-${each.key}-readiness-check-github/*"
      Condition = {
        StringEquals = { "eks:policyArn" = "arn:aws:eks::aws:cluster-access-policy/AmazonEKSViewPolicy" }
      }
      }, {
      Effect   = "Allow", Action = "eks:AssociateAccessPolicy"
      Resource = "arn:aws:eks:${var.aws_region}:${var.aws_account_id}:access-entry/${var.project_name}-${each.key}-eks/role/${var.aws_account_id}/${var.project_name}-${each.key}-readiness-check-github/*"
      Condition = {
        StringEquals = {
          "eks:policyArn"   = "arn:aws:eks::aws:cluster-access-policy/AmazonEKSViewPolicy"
          "eks:accessScope" = "namespace"
        }
        "ForAllValues:StringEquals" = { "eks:namespaces" = local.readiness_namespaces }
        Null                        = { "eks:namespaces" = "false" }
      }
    }]
  })
}

resource "aws_iam_role_policy_attachment" "base_readiness_access" {
  for_each   = local.environments
  role       = aws_iam_role.pipeline["${each.key}-base"].name
  policy_arn = aws_iam_policy.base_readiness_access[each.key].arn
}

# Only non-secret metadata, for binding each owner's completed schema Job to the RDS incarnation.
resource "aws_iam_role_policy" "workload_readiness_target" {
  for_each = { for key, workload in local.workload_deployments : key => workload if contains(["atendimento", "os", "catalogo-estoque"], workload.component) }
  name     = "read-own-initialization-target"
  role     = aws_iam_role.workload_deploy[each.key].name
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow", Action = "ssm:GetParameter"
      Resource = "arn:aws:ssm:${var.aws_region}:${var.aws_account_id}:parameter/${var.project_name}/${each.value.environment}/database/v2/initialization-target"
    }]
  })
}
