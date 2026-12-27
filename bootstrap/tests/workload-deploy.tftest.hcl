mock_provider "aws" {}

run "base_workload_ingress_permissions" {
  command = plan

  override_resource {
    target          = aws_iam_role.saga_recovery["hom"]
    override_during = plan
    values          = { arn = "arn:aws:iam::121754142617:role/mecanica/pipelines/mecanica-hom-saga-recovery-github" }
  }

  override_resource {
    target          = aws_iam_role.saga_recovery["prd"]
    override_during = plan
    values          = { arn = "arn:aws:iam::121754142617:role/mecanica/pipelines/mecanica-prd-saga-recovery-github" }
  }

  assert {
    condition = alltrue([
      for env in ["hom", "prd"] : (
        length(aws_iam_role_policy.pipeline["${env}-base"].policy)
        + length(aws_iam_role_policy.base_gateway_network[env].policy)
        + length(aws_iam_role_policy.base_metadata_network[env].policy)
        + length(aws_iam_role_policy.base_saga_recovery_access[env].policy)
        + length(try(aws_iam_role_policy.base_legacy_cleanup[env].policy, ""))
      ) <= 10240
    ])
    error_message = "As policies inline agregadas da base devem caber no limite IAM."
  }

  assert {
    condition = alltrue([
      for env, policy in aws_iam_policy.base_network_manage :
      length(policy.policy) <= 6144 &&
      alltrue([
        for statement in jsondecode(policy.policy).Statement :
        statement.Condition.StringEquals["ec2:ResourceTag/Name"] == "mecanica-${env}-eks-workload-nodes"
        if contains(["ManageNodeSecurityGroup", "ManageNodeLaunchTemplate"], statement.Sid)
      ])
    ])
    error_message = "A policy deve gerenciar somente o grupo de rede e launch template dos nós do ambiente."
  }

  assert {
    condition = alltrue([
      for env, policy in aws_iam_policy.base_nlb : length(policy.policy) <= 6144 && alltrue([
        for service in ["atendimento", "os", "catalogo-estoque", "pagamento", "compositor"] :
        alltrue([
          for statement in jsondecode(policy.policy).Statement :
          contains(statement.Resource, "arn:aws:elasticloadbalancing:us-east-1:121754142617:targetgroup/mecanica-${env}-${service}/*")
          if contains(["CreateOwnNlbAndTargetGroup", "ManageOwnNlbAndTargetGroup", "TagOwnNlbResources"], statement.Sid)
        ])
      ])
    ])
    error_message = "A role da base deve criar, alterar e etiquetar os cinco grupos de destino do seu ambiente."
  }
}

variables {
  aws_account_id       = "121754142617"
  new_relic_account_id = "1234567"
  github_subject_prefixes = {
    api      = "repo:pknfelps/GerenciamentoMecanicaSistema"
    infra    = "repo:pknfelps/GerenciamentoMecanicaInfraestrutura"
    database = "repo:pknfelps/GerenciamentoMecanicaBancoDados"
    auth     = "repo:pknfelps/GerenciamentoMecanicaServerless"
  }
}

run "base_can_launch_workload_nodes_with_owned_template" {
  command = plan

  assert {
    condition = alltrue([
      for env, policy in aws_iam_policy.base_node_launch :
      length(policy.policy) <= 6144 &&
      aws_iam_role_policy_attachment.base_node_launch[env].role == aws_iam_role.pipeline["${env}-base"].name &&
      length([
        for statement in jsondecode(policy.policy).Statement : statement
        if statement.Action == "ec2:RunInstances" &&
        statement.Condition.ArnLike["ec2:LaunchTemplate"] == "arn:aws:ec2:us-east-1:121754142617:launch-template/*"
      ]) == 3 &&
      one([
        for statement in jsondecode(policy.policy).Statement : statement
        if statement.Sid == "UseOwnWorkloadNodeTemplateAndSecurityGroup"
      ]).Condition.StringEquals["aws:ResourceTag/Name"] == "mecanica-${env}-eks-workload-nodes" &&
      one([
        for statement in jsondecode(policy.policy).Statement : statement
        if statement.Sid == "UseOwnWorkloadSubnets"
      ]).Condition.StringLike["aws:ResourceTag/Name"] == "mecanica-${env}-workload-*"
    ])
    error_message = "A role da base deve lançar nós apenas com o template e a rede de workloads do próprio ambiente."
  }
}

run "workload_repositories_and_roles" {
  command = plan

  assert {
    condition = toset(keys(aws_ecr_repository.workload)) == toset([
      "atendimento", "os", "catalogo-estoque", "pagamento", "compositor",
      ]) && alltrue([
      for component, repository in aws_ecr_repository.workload :
      repository.name == "mecanica/${component}"
      && repository.image_tag_mutability == "IMMUTABLE"
      && !repository.force_delete
    ])
    error_message = "O bootstrap deve manter cinco repositórios de imagem imutáveis, um por workload."
  }

  assert {
    condition = length(aws_iam_role.workload_deploy) == 10 && alltrue([
      for key, role in aws_iam_role.workload_deploy :
      role.name == "mecanica-${key}-github" && role.path == "/mecanica/pipelines/"
    ])
    error_message = "Cada workload deve ter uma role de deploy própria em hom e prd."
  }

  assert {
    condition = alltrue([
      for key, role in aws_iam_role.workload_deploy :
      jsondecode(role.assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:repository_owner_id"] == "114608389"
      && jsondecode(role.assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:repository_id"] == local.workload_deployments[key].repository_id
      && jsondecode(role.assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:ref"] == (startswith(key, "hom-") ? "refs/heads/develop" : "refs/heads/main")
      && toset(jsondecode(role.assume_role_policy).Statement[0].Condition.StringLike["token.actions.githubusercontent.com:job_workflow_ref"]) == toset([
        "pknfelps/GerenciamentoMecanicaInfraestrutura/.github/workflows/reusable-service-deploy.yml@*",
        "pknfelps/GerenciamentoMecanicaInfraestrutura/.github/workflows/reusable-service-destroy.yml@*",
        "pknfelps/GerenciamentoMecanicaInfraestrutura/.github/workflows/reusable-operation-lease.yml@*"
      ])
      && alltrue([
        for subject in jsondecode(role.assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:sub"] :
        endswith(subject, ":environment:${local.workload_deployments[key].environment}") && !strcontains(subject, "*")
      ])
    ])
    error_message = "A confiança deve vincular o GitHub, o repositório, a branch e o Environment aprovados."
  }

  assert {
    condition = alltrue([
      for environment in ["hom", "prd"] :
      toset(jsondecode(aws_iam_role.workload_deploy["${environment}-os"].assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:workflow"]) == toset(["Deploy OS", "Destroy OS"])
      && toset(jsondecode(aws_iam_role.workload_deploy["${environment}-compositor"].assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:workflow"]) == toset(["Deploy Compositor", "Destroy Compositor"])
    ])
    error_message = "Os dois workloads no repositório de OS devem assumir roles com claims de workflow distintos."
  }

  assert {
    condition = alltrue([
      for key, policy in aws_iam_role_policy.workload_deploy :
      { for statement in jsondecode(policy.policy).Statement : statement.Sid => statement.Resource } == {
        ReadEnvironmentLock    = ["arn:aws:s3:::mecanica-artifacts-121754142617-us-east-1/locks/${local.workload_deployments[key].environment}.json"]
        AcquireEnvironmentLock = ["arn:aws:s3:::mecanica-artifacts-121754142617-us-east-1/locks/${local.workload_deployments[key].environment}.json"]
        ReleaseEnvironmentLock = ["arn:aws:s3:::mecanica-artifacts-121754142617-us-east-1/locks/${local.workload_deployments[key].environment}.json"]
        EcrAuthentication      = "*"
        PublishOwnImage        = "arn:aws:ecr:us-east-1:121754142617:repository/mecanica/${local.workload_deployments[key].component}"
        ReadDeployCluster      = "arn:aws:eks:us-east-1:121754142617:cluster/mecanica-${local.workload_deployments[key].environment}-eks"
        ReadOwnOpenApi = [
          "arn:aws:s3:::mecanica-artifacts-121754142617-us-east-1/contracts/${local.workload_deployments[key].component}/*/openapi.json",
          "arn:aws:s3:::mecanica-artifacts-121754142617-us-east-1/contracts/${local.workload_deployments[key].component}/*/openapi.json.sha256",
        ]
        CreateOwnOpenApi = [
          "arn:aws:s3:::mecanica-artifacts-121754142617-us-east-1/contracts/${local.workload_deployments[key].component}/*/openapi.json",
          "arn:aws:s3:::mecanica-artifacts-121754142617-us-east-1/contracts/${local.workload_deployments[key].component}/*/openapi.json.sha256",
        ]
      }
      && one([for statement in jsondecode(policy.policy).Statement : statement if statement.Sid == "EcrAuthentication"]).Action == "ecr:GetAuthorizationToken"
      && one([for statement in jsondecode(policy.policy).Statement : statement if statement.Sid == "CreateOwnOpenApi"]).Condition.StringEquals["s3:if-none-match"] == "*"
    ])
    error_message = "Cada role deve consultar o próprio cluster e publicar somente sua imagem e seus contratos no S3."
  }

  assert {
    condition = toset(keys(aws_iam_role_policy.workload_postgresql)) == toset([
      "hom-atendimento", "hom-os", "hom-catalogo-estoque", "prd-atendimento", "prd-os", "prd-catalogo-estoque",
      ]) && alltrue([
      for key, policy in aws_iam_role_policy.workload_postgresql :
      jsondecode(policy.policy).Statement[0].Action == "secretsmanager:GetSecretValue"
      && toset(jsondecode(policy.policy).Statement[0].Resource) == toset([
        "arn:aws:secretsmanager:us-east-1:121754142617:secret:/mecanica/${local.workload_deployments[key].environment}/database/${local.workload_deployments[key].component}-??????",
        "arn:aws:secretsmanager:us-east-1:121754142617:secret:/mecanica/${local.workload_deployments[key].environment}/database/${local.workload_deployments[key].component}-init-??????",
      ])
    ])
    error_message = "A role de deploy PostgreSQL só pode ler as duas credenciais do próprio serviço e ambiente."
  }
}

run "base_workload_eks_access" {
  command = plan

  assert {
    condition = toset(keys(aws_iam_policy.base_workload_eks_access)) == toset(["hom", "prd"]) && alltrue([
      for environment, policy in aws_iam_policy.base_workload_eks_access : (
        one([
          for statement in jsondecode(policy.policy).Statement : statement
          if try(statement.Sid, "") == "CreateWorkloadAccessEntries"
          ]).Condition == {
          StringEquals = {
            "eks:accessEntryType" = "STANDARD"
            "eks:principalArn" = [
              for component in ["atendimento", "catalogo-estoque", "compositor", "os", "pagamento"] :
              "arn:aws:iam::121754142617:role/mecanica/pipelines/mecanica-${environment}-${component}-github"
            ]
          }
          Null = { "eks:kubernetesGroups" = "true", "eks:username" = "true" }
        }
      )
    ])
    error_message = "A role da base deve criar entradas STANDARD para as roles do ambiente, sem grupos ou username personalizados."
  }

  assert {
    condition = alltrue([
      for environment, policy in aws_iam_policy.base_workload_eks_access :
      {
        for statement in jsondecode(policy.policy).Statement :
        statement.Resource => statement.Condition
        if statement.Action == "eks:AssociateAccessPolicy"
        } == {
        for component in ["atendimento", "catalogo-estoque", "compositor", "os", "pagamento"] :
        "arn:aws:eks:us-east-1:121754142617:access-entry/mecanica-${environment}-eks/role/121754142617/mecanica-${environment}-${component}-github/*" => {
          StringEquals = {
            "eks:accessScope" = "namespace"
            "eks:policyArn"   = "arn:aws:eks::aws:cluster-access-policy/AmazonEKSEditPolicy"
          }
          "ForAllValues:StringEquals" = { "eks:namespaces" = [component] }
          Null                        = { "eks:namespaces" = "false" }
        }
      }
    ])
    error_message = "A role da base deve associar apenas a policy de edição e somente no namespace correspondente a cada workload."
  }
}

run "base_can_manage_environment_runtime_identities" {
  command = plan

  assert {
    condition = alltrue([
      for environment, policy in local.base_jwt_policies :
      alltrue([
        for sid in ["ManagePodIdentityRuntimeRoles", "PassPodIdentityRuntimeRoles"] :
        toset(one([for statement in policy.Statement : statement.Resource if statement.Sid == sid])) == toset([
          for component in ["api", "atendimento", "os", "catalogo-estoque", "pagamento", "compositor"] :
          "arn:aws:iam::121754142617:role/mecanica-${environment}-${component}-runtime"
        ])
      ])
    ])
    error_message = "A pipeline base deve gerenciar e passar apenas as roles de runtime do próprio ambiente."
  }
}

run "environment_lock_permissions" {
  command = plan

  assert {
    condition = alltrue([
      for key, policy in aws_iam_role_policy.pipeline : (
        length([
          for statement in jsondecode(policy.policy).Statement : statement.Sid
          if contains(["ReadEnvironmentLock", "AcquireEnvironmentLock", "ReleaseEnvironmentLock"], statement.Sid)
        ]) == (local.roles[key].component == "base" ? 3 : 0)
        && alltrue([
          for statement in jsondecode(policy.policy).Statement : statement.Resource == [
            "arn:aws:s3:::mecanica-artifacts-121754142617-us-east-1/locks/${local.roles[key].environment}.json"
          ] if contains(["ReadEnvironmentLock", "AcquireEnvironmentLock", "ReleaseEnvironmentLock"], statement.Sid)
        ])
      )
    ])
    error_message = "O papel do coordenador acessa somente a trava do seu ambiente."
  }

  assert {
    condition = alltrue([
      for policy in aws_iam_role_policy.workload_deploy :
      one([for statement in jsondecode(policy.policy).Statement : statement if statement.Sid == "ReadEnvironmentLock"]).Action == ["s3:GetObject"]
      && one([for statement in jsondecode(policy.policy).Statement : statement if statement.Sid == "AcquireEnvironmentLock"]).Condition.StringEquals["s3:if-none-match"] == "*"
      && one([for statement in jsondecode(policy.policy).Statement : statement if statement.Sid == "ReleaseEnvironmentLock"]).Condition.Null["s3:if-match"] == "false"
      && one([for statement in jsondecode(policy.policy).Statement : statement if statement.Sid == "ReleaseEnvironmentLock"]).Condition.StringNotEquals["s3:if-match"] == "*"
    ])
    error_message = "A aquisição exige If-None-Match e a liberação exige um ETag específico."
  }

  assert {
    condition = alltrue([
      for statement in jsondecode(aws_s3_bucket_policy.shared["artifacts"].policy).Statement :
      statement.Effect == "Deny" && toset(statement.Resource) == toset([
        "arn:aws:s3:::mecanica-artifacts-121754142617-us-east-1/locks/hom.json",
        "arn:aws:s3:::mecanica-artifacts-121754142617-us-east-1/locks/prd.json"
      ]) if contains(["RequireEnvironmentLockETag", "RejectWildcardEnvironmentLockETag", "ProtectEnvironmentLockVersions"], statement.Sid)
      ]) && length([
      for statement in jsondecode(aws_s3_bucket_policy.shared["artifacts"].policy).Statement : statement
      if contains(["RequireEnvironmentLockETag", "RejectWildcardEnvironmentLockETag", "ProtectEnvironmentLockVersions"], statement.Sid)
    ]) == 3
    error_message = "O bucket deve restringir os deletes das duas chaves de trava."
  }
}
