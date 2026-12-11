locals {
  base_nodes_policies = {
    for env in local.environments : env => {
      Version = "2012-10-17"
      Statement = [
        {
          Sid       = "ReadRegionalLaunchTemplates"
          Effect    = "Allow"
          Action    = ["ec2:DescribeLaunchTemplates", "ec2:DescribeLaunchTemplateVersions"]
          Resource  = "*"
          Condition = { StringEquals = { "aws:RequestedRegion" = var.aws_region } }
        },
        {
          Sid    = "CreateTaggedNodeNetwork"
          Effect = "Allow"
          Action = ["ec2:CreateSecurityGroup", "ec2:CreateLaunchTemplate"]
          Resource = [
            "arn:aws:ec2:${var.aws_region}:${var.aws_account_id}:security-group/*",
            "arn:aws:ec2:${var.aws_region}:${var.aws_account_id}:launch-template/*",
          ]
          Condition = { StringEquals = {
            "aws:RequestTag/Project"     = var.project_name
            "aws:RequestTag/Environment" = env
            "aws:RequestTag/ManagedBy"   = "Terraform"
            "aws:RequestTag/Name"        = "${var.project_name}-${env}-eks-workload-nodes"
          } }
        },
        {
          Sid    = "TagNewNodeNetwork"
          Effect = "Allow"
          Action = ["ec2:CreateTags"]
          Resource = [
            "arn:aws:ec2:${var.aws_region}:${var.aws_account_id}:security-group/*",
            "arn:aws:ec2:${var.aws_region}:${var.aws_account_id}:launch-template/*",
          ]
          Condition = { StringEquals = {
            "ec2:CreateAction"           = ["CreateSecurityGroup", "CreateLaunchTemplate"]
            "aws:RequestTag/Project"     = var.project_name
            "aws:RequestTag/Environment" = env
            "aws:RequestTag/ManagedBy"   = "Terraform"
            "aws:RequestTag/Name"        = "${var.project_name}-${env}-eks-workload-nodes"
          } }
        },
        {
          Sid    = "ManageNodeSecurityGroup"
          Effect = "Allow"
          Action = [
            "ec2:DeleteSecurityGroup", "ec2:AuthorizeSecurityGroupIngress", "ec2:AuthorizeSecurityGroupEgress",
            "ec2:RevokeSecurityGroupIngress", "ec2:RevokeSecurityGroupEgress", "ec2:CreateTags", "ec2:DeleteTags",
          ]
          Resource = "arn:aws:ec2:${var.aws_region}:${var.aws_account_id}:security-group/*"
          Condition = { StringEquals = {
            "ec2:ResourceTag/Project"     = var.project_name
            "ec2:ResourceTag/Environment" = env
            "ec2:ResourceTag/ManagedBy"   = "Terraform"
            "ec2:ResourceTag/Name"        = "${var.project_name}-${env}-eks-workload-nodes"
          } }
        },
        {
          Sid    = "ManageNodeLaunchTemplate"
          Effect = "Allow"
          Action = [
            "ec2:CreateLaunchTemplateVersion", "ec2:ModifyLaunchTemplate",
            "ec2:DeleteLaunchTemplate", "ec2:DeleteLaunchTemplateVersions", "ec2:CreateTags", "ec2:DeleteTags",
          ]
          Resource = "arn:aws:ec2:${var.aws_region}:${var.aws_account_id}:launch-template/*"
          Condition = { StringEquals = {
            "ec2:ResourceTag/Project"     = var.project_name
            "ec2:ResourceTag/Environment" = env
            "ec2:ResourceTag/ManagedBy"   = "Terraform"
            "ec2:ResourceTag/Name"        = "${var.project_name}-${env}-eks-workload-nodes"
          } }
        }
      ]
    }
  }
  network_create_with_nodes = {
    for env, policy in local.base_network_create_policies : env => {
      Version = policy.Version
      Statement = concat(policy.Statement, [
        for statement in local.base_nodes_policies[env].Statement :
        statement if contains(["CreateTaggedNodeNetwork", "TagNewNodeNetwork"], statement.Sid)
      ])
    }
  }
  network_manage_with_nodes = {
    for env, policy in local.base_network_manage_policies : env => {
      Version = policy.Version
      Statement = concat(policy.Statement, [
        for statement in local.base_nodes_policies[env].Statement :
        statement if contains(["ReadRegionalLaunchTemplates", "ManageNodeSecurityGroup", "ManageNodeLaunchTemplate"], statement.Sid)
      ])
    }
  }
}

locals {
  base_node_ec2_arn      = "arn:aws:ec2:${var.aws_region}:${var.aws_account_id}"
  base_node_template_arn = "${local.base_node_ec2_arn}:launch-template/*"
  base_node_new_resources = [
    "${local.base_node_ec2_arn}:instance/*",
    "${local.base_node_ec2_arn}:network-interface/*",
    "${local.base_node_ec2_arn}:volume/*",
  ]

  base_node_launch_policies = {
    for env in local.environments : env => {
      Version = "2012-10-17"
      Statement = [
        {
          Sid      = "RunNodesWithLaunchTemplate"
          Effect   = "Allow"
          Action   = "ec2:RunInstances"
          Resource = concat(local.base_node_new_resources, ["arn:aws:ec2:${var.aws_region}::image/*"])
          Condition = { ArnLike = {
            "ec2:LaunchTemplate" = local.base_node_template_arn
          } }
        },
        {
          Sid    = "UseOwnWorkloadNodeTemplateAndSecurityGroup"
          Effect = "Allow"
          Action = "ec2:RunInstances"
          Resource = [
            local.base_node_template_arn,
            "${local.base_node_ec2_arn}:security-group/*",
          ]
          Condition = {
            ArnLike = { "ec2:LaunchTemplate" = local.base_node_template_arn }
            StringEquals = {
              "aws:ResourceTag/Project"     = var.project_name
              "aws:ResourceTag/Environment" = env
              "aws:ResourceTag/ManagedBy"   = "Terraform"
              "aws:ResourceTag/Name"        = "${var.project_name}-${env}-eks-workload-nodes"
            }
          }
        },
        {
          Sid      = "UseOwnWorkloadSubnets"
          Effect   = "Allow"
          Action   = "ec2:RunInstances"
          Resource = "${local.base_node_ec2_arn}:subnet/*"
          Condition = {
            ArnLike    = { "ec2:LaunchTemplate" = local.base_node_template_arn }
            StringLike = { "aws:ResourceTag/Name" = "${var.project_name}-${env}-workload-*" }
            StringEquals = {
              "aws:ResourceTag/Project"     = var.project_name
              "aws:ResourceTag/Environment" = env
              "aws:ResourceTag/ManagedBy"   = "Terraform"
            }
          }
        },
        {
          Sid       = "TagResourcesWhenLaunchingNodes"
          Effect    = "Allow"
          Action    = "ec2:CreateTags"
          Resource  = local.base_node_new_resources
          Condition = { StringEquals = { "ec2:CreateAction" = "RunInstances" } }
        },
      ]
    }
  }
}

resource "aws_iam_policy" "base_node_launch" {
  for_each = local.base_node_launch_policies
  name     = "${var.project_name}-${each.key}-base-node-launch"
  path     = "/${var.project_name}/pipelines/"
  policy   = jsonencode(each.value)
}

resource "aws_iam_role_policy_attachment" "base_node_launch" {
  for_each   = aws_iam_policy.base_node_launch
  role       = aws_iam_role.pipeline["${each.key}-base"].name
  policy_arn = each.value.arn
}
