locals {
  workload_eks_edit_policy_arn = "arn:aws:eks::aws:cluster-access-policy/AmazonEKSEditPolicy"
  workload_eks_access = {
    for environment in local.environments : environment => {
      for component in keys(local.workloads) : component => {
        role_arn = "arn:aws:iam::${var.aws_account_id}:role${aws_iam_role.workload_deploy["${environment}-${component}"].path}${aws_iam_role.workload_deploy["${environment}-${component}"].name}"
        # O ARN de access entry inclui o nome da role IAM, sem o path.
        entry_arn = "arn:aws:eks:${var.aws_region}:${var.aws_account_id}:access-entry/${var.project_name}-${environment}-eks/role/${var.aws_account_id}/${aws_iam_role.workload_deploy["${environment}-${component}"].name}/*"
      }
    }
  }
  base_workload_eks_policies = {
    for environment, workloads in local.workload_eks_access : environment => {
      Version = "2012-10-17"
      Statement = concat([
        {
          Sid      = "CreateWorkloadAccessEntries"
          Effect   = "Allow"
          Action   = "eks:CreateAccessEntry"
          Resource = "arn:aws:eks:${var.aws_region}:${var.aws_account_id}:cluster/${var.project_name}-${environment}-eks"
          Condition = {
            StringEquals = {
              "eks:accessEntryType" = "STANDARD"
              "eks:principalArn"    = [for workload in workloads : workload.role_arn]
            }
            Null = {
              "eks:kubernetesGroups" = "true"
              "eks:username"         = "true"
            }
          }
        },
        {
          Sid    = "ManageWorkloadAccessEntries"
          Effect = "Allow"
          Action = [
            "eks:DescribeAccessEntry", "eks:DeleteAccessEntry", "eks:ListAssociatedAccessPolicies",
            "eks:ListTagsForResource", "eks:TagResource", "eks:UntagResource"
          ]
          Resource = [for workload in workloads : workload.entry_arn]
        },
        {
          Sid       = "DisassociateWorkloadEditPolicy"
          Effect    = "Allow"
          Action    = "eks:DisassociateAccessPolicy"
          Resource  = [for workload in workloads : workload.entry_arn]
          Condition = { StringEquals = { "eks:policyArn" = local.workload_eks_edit_policy_arn } }
        }
        ], [
        for component, workload in workloads : {
          Effect   = "Allow"
          Action   = "eks:AssociateAccessPolicy"
          Resource = workload.entry_arn
          Condition = {
            StringEquals = {
              "eks:accessScope" = "namespace"
              "eks:policyArn"   = local.workload_eks_edit_policy_arn
            }
            "ForAllValues:StringEquals" = { "eks:namespaces" = [component] }
            Null                        = { "eks:namespaces" = "false" }
          }
        }
      ])
    }
  }
}

resource "aws_iam_policy" "base_workload_eks_access" {
  for_each = local.base_workload_eks_policies
  name     = "${var.project_name}-${each.key}-base-workload-eks-access"
  path     = "/${var.project_name}/pipelines/"
  policy   = jsonencode(each.value)

  lifecycle {
    precondition {
      condition     = length(jsonencode(each.value)) <= 6144
      error_message = "A policy de acesso aos workloads ultrapassa o limite IAM de 6144 caracteres."
    }
  }
}

resource "aws_iam_role_policy_attachment" "base_workload_eks_access" {
  for_each   = aws_iam_policy.base_workload_eks_access
  role       = aws_iam_role.pipeline["${each.key}-base"].name
  policy_arn = each.value.arn
}
