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

run "removal_identity_only_reads_metadata_in_the_selected_environment" {
  command = plan
  assert {
    condition = alltrue([
      for environment, policy in aws_iam_role_policy.removal_check : alltrue([
        for statement in jsondecode(policy.policy).Statement : alltrue([
          for action in flatten([statement.Action]) :
          can(regex("^(lambda:ListFunctions|sqs:ListQueues|sqs:GetQueueUrl|dynamodb:ListTables|rds:DescribeDBInstances|rds:DescribeDBSubnetGroups|ec2:DescribeSecurityGroups|ec2:DescribeNetworkInterfaces|ec2:DescribeVpcs|elasticloadbalancing:DescribeLoadBalancers|apigateway:GET|eks:DescribeCluster)$", action))
        ])
      ]) &&
      jsondecode(aws_iam_role.removal_check[environment].assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:ref"] == (environment == "hom" ? "refs/heads/develop" : "refs/heads/main") &&
      endswith(jsondecode(aws_iam_role.removal_check[environment].assume_role_policy).Statement[0].Condition.StringLike["token.actions.githubusercontent.com:job_workflow_ref"], "/reusable-removal-check.yml@*")
    ])
    error_message = "A identidade de verificacao nao pode alterar recursos, ler Secrets ou ser usada fora do workflow e branch do ambiente."
  }
  assert {
    condition = alltrue([
      for policy in aws_iam_policy.base_removal_access :
      length(policy.policy) <= 6144 &&
      one([for statement in jsondecode(policy.policy).Statement : statement if statement.Action == "eks:AssociateAccessPolicy"]).Condition.StringEquals["eks:policyArn"] == "arn:aws:eks::aws:cluster-access-policy/AmazonEKSViewPolicy" &&
      one([for statement in jsondecode(policy.policy).Statement : statement if statement.Action == "eks:AssociateAccessPolicy"]).Condition.StringEquals["eks:accessScope"] == "namespace"
    ])
    error_message = "A base concede somente a policy de leitura nos namespaces definidos."
  }
}

run "data_destroy_only_accesses_owner_state_lock_and_environment_resources" {
  command = plan
  assert {
    condition = alltrue([
      for key, policy in aws_iam_role_policy.workload_data_destroy :
      alltrue([
        for statement in jsondecode(policy.policy).Statement :
        endswith(statement.Resource, "/${local.workload_deployments[key].environment}/${local.workload_deployments[key].component}/terraform.tfstate.tflock")
        if contains(flatten([statement.Action]), "s3:DeleteObject")
      ]) && length(policy.policy) <= 6000
    ])
    error_message = "A exclusao S3 se limita ao lock do estado do proprio componente; artefatos ficam preservados."
  }
}
