locals {
  removal_namespaces = ["atendimento", "os", "catalogo-estoque", "pagamento", "compositor", "default", "database-init"]
  removal_subjects = distinct(concat(
    [var.github_subject_prefixes.infra, var.github_subject_prefixes.database, var.github_subject_prefixes.auth],
    flatten([for workload in values(local.workloads) : [
      "repo:${local.workload_github_owner}/${workload.repository}",
      "repo:${local.workload_github_owner}@${local.workload_github_owner_id}/${workload.repository}@${workload.repository_id}"
    ]])
  ))
  removal_role_arns = { for environment in local.environments : environment =>
    "arn:aws:iam::${var.aws_account_id}:role/${var.project_name}/pipelines/${var.project_name}-${environment}-removal-check-github"
  }
}

resource "aws_iam_role" "removal_check" {
  for_each = local.environments
  name     = "${var.project_name}-${each.key}-removal-check-github"
  path     = "/${var.project_name}/pipelines/"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow", Action = "sts:AssumeRoleWithWebIdentity"
      Principal = { Federated = local.oidc_arn }
      Condition = {
        StringEquals = {
          "token.actions.githubusercontent.com:aud" = "sts.amazonaws.com"
          "token.actions.githubusercontent.com:sub" = [for subject in local.removal_subjects : "${subject}:environment:${each.key}"]
          "token.actions.githubusercontent.com:ref" = each.key == "hom" ? "refs/heads/develop" : "refs/heads/main"
        }
        StringLike = {
          "token.actions.githubusercontent.com:job_workflow_ref" = "pknfelps/GerenciamentoMecanicaInfraestrutura/.github/workflows/reusable-removal-check.yml@*"
        }
      }
    }]
  })
  tags = { Environment = each.key, Component = "removal-check" }
  lifecycle { prevent_destroy = true }
}

resource "aws_iam_role_policy" "removal_check" {
  for_each = local.environments
  name     = "read-removal-metadata"
  role     = aws_iam_role.removal_check[each.key].name
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect = "Allow"
      Action = [
        "lambda:ListFunctions", "sqs:ListQueues", "dynamodb:ListTables",
        "rds:DescribeDBInstances", "rds:DescribeDBSubnetGroups", "ec2:DescribeSecurityGroups",
        "ec2:DescribeNetworkInterfaces", "ec2:DescribeVpcs", "elasticloadbalancing:DescribeLoadBalancers"
      ]
      Resource  = "*"
      Condition = { StringEquals = { "aws:RequestedRegion" = var.aws_region } }
      }, {
      Effect   = "Allow", Action = "apigateway:GET"
      Resource = ["arn:aws:apigateway:${var.aws_region}::/restapis", "arn:aws:apigateway:${var.aws_region}::/vpclinks"]
      }, {
      Effect   = "Allow", Action = "eks:DescribeCluster"
      Resource = "arn:aws:eks:${var.aws_region}:${var.aws_account_id}:cluster/${var.project_name}-${each.key}-eks"
      }, {
      Effect   = "Allow", Action = "sqs:GetQueueUrl"
      Resource = "arn:aws:sqs:${var.aws_region}:${var.aws_account_id}:${var.project_name}-${each.key}-*"
    }]
  })
}

resource "aws_iam_policy" "base_removal_access" {
  for_each = local.environments
  name     = "${var.project_name}-${each.key}-base-removal-access"
  path     = "/${var.project_name}/pipelines/"
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow", Action = "eks:CreateAccessEntry"
      Resource = "arn:aws:eks:${var.aws_region}:${var.aws_account_id}:cluster/${var.project_name}-${each.key}-eks"
      Condition = {
        StringEquals = { "eks:principalArn" = local.removal_role_arns[each.key], "eks:accessEntryType" = "STANDARD" }
        Null         = { "eks:kubernetesGroups" = "true", "eks:username" = "true" }
      }
      }, {
      Effect   = "Allow"
      Action   = ["eks:DescribeAccessEntry", "eks:DeleteAccessEntry", "eks:ListAssociatedAccessPolicies", "eks:ListTagsForResource", "eks:TagResource", "eks:UntagResource"]
      Resource = "arn:aws:eks:${var.aws_region}:${var.aws_account_id}:access-entry/${var.project_name}-${each.key}-eks/role/${var.aws_account_id}/${var.project_name}-${each.key}-removal-check-github/*"
      }, {
      Effect   = "Allow", Action = ["eks:DisassociateAccessPolicy"]
      Resource = "arn:aws:eks:${var.aws_region}:${var.aws_account_id}:access-entry/${var.project_name}-${each.key}-eks/role/${var.aws_account_id}/${var.project_name}-${each.key}-removal-check-github/*"
      Condition = {
        StringEquals = { "eks:policyArn" = "arn:aws:eks::aws:cluster-access-policy/AmazonEKSViewPolicy" }
      }
      }, {
      Effect   = "Allow", Action = "eks:AssociateAccessPolicy"
      Resource = "arn:aws:eks:${var.aws_region}:${var.aws_account_id}:access-entry/${var.project_name}-${each.key}-eks/role/${var.aws_account_id}/${var.project_name}-${each.key}-removal-check-github/*"
      Condition = {
        StringEquals = {
          "eks:policyArn"   = "arn:aws:eks::aws:cluster-access-policy/AmazonEKSViewPolicy"
          "eks:accessScope" = "namespace"
        }
        "ForAllValues:StringEquals" = { "eks:namespaces" = local.removal_namespaces }
        Null                        = { "eks:namespaces" = "false" }
      }
    }]
  })
}

resource "aws_iam_role_policy_attachment" "base_removal_access" {
  for_each   = local.environments
  role       = aws_iam_role.pipeline["${each.key}-base"].name
  policy_arn = aws_iam_policy.base_removal_access[each.key].arn
}
