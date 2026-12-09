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
