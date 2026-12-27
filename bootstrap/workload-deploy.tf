locals {
  workload_github_owner    = "pknfelps"
  workload_github_owner_id = "114608389"

  workloads = {
    atendimento = {
      repository    = "GerenciamentoMecanicaAtendimento"
      repository_id = "1475038460"
      role_variable = "AWS_ROLE_ARN"
      workflow_name = null
    }
    os = {
      repository    = "GerenciamentoMecanicaOS"
      repository_id = "1475038843"
      role_variable = "AWS_ROLE_ARN"
      workflow_name = "Deploy OS"
    }
    "catalogo-estoque" = {
      repository    = "GerenciamentoMecanicaCatalogoEstoque"
      repository_id = "1475038910"
      role_variable = "AWS_ROLE_ARN"
      workflow_name = null
    }
    pagamento = {
      repository    = "GerenciamentoMecanicaPagamento"
      repository_id = "1475039038"
      role_variable = "AWS_ROLE_ARN"
      workflow_name = null
    }
    compositor = {
      repository    = "GerenciamentoMecanicaOS"
      repository_id = "1475038843"
      role_variable = "COMPOSITOR_AWS_ROLE_ARN"
      workflow_name = "Deploy Compositor"
    }
  }

  workload_deployments = merge([
    for environment in local.environments : {
      for component, workload in local.workloads : "${environment}-${component}" => merge(workload, {
        component   = component
        environment = environment
        ref         = environment == "hom" ? "refs/heads/develop" : "refs/heads/main"
      })
    }
  ]...)
}

resource "aws_ecr_repository" "workload" {
  for_each             = local.workloads
  name                 = "${var.project_name}/${each.key}"
  image_tag_mutability = "IMMUTABLE"
  force_delete         = false

  encryption_configuration {
    encryption_type = "AES256"
  }

  image_scanning_configuration {
    scan_on_push = true
  }

  lifecycle {
    prevent_destroy = true
  }

  tags = { Component = each.key }
}

resource "aws_iam_role" "workload_deploy" {
  for_each    = local.workload_deployments
  name        = "${var.project_name}-${each.key}-github"
  path        = "/${var.project_name}/pipelines/"
  description = "GitHub Actions: deploy ${each.value.component} / ${each.value.environment}"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "GitHubWorkloadDeploy"
      Effect    = "Allow"
      Principal = { Federated = local.oidc_arn }
      Action    = "sts:AssumeRoleWithWebIdentity"
      Condition = {
        StringEquals = merge({
          "token.actions.githubusercontent.com:aud"                 = "sts.amazonaws.com"
          "token.actions.githubusercontent.com:repository_owner_id" = local.workload_github_owner_id
          "token.actions.githubusercontent.com:repository_id"       = each.value.repository_id
          "token.actions.githubusercontent.com:ref"                 = each.value.ref
          "token.actions.githubusercontent.com:sub" = [
            "repo:${local.workload_github_owner}@${local.workload_github_owner_id}/${each.value.repository}@${each.value.repository_id}:environment:${each.value.environment}",
            "repo:${local.workload_github_owner}/${each.value.repository}:environment:${each.value.environment}",
          ]
          }, each.value.workflow_name == null ? {} : {
          "token.actions.githubusercontent.com:workflow" = [each.value.workflow_name, replace(each.value.workflow_name, "Deploy", "Destroy")]
        })
        StringLike = {
          "token.actions.githubusercontent.com:job_workflow_ref" = [
            "${local.workload_github_owner}/GerenciamentoMecanicaInfraestrutura/.github/workflows/reusable-service-deploy.yml@*",
            "${local.workload_github_owner}/GerenciamentoMecanicaInfraestrutura/.github/workflows/reusable-service-destroy.yml@*",
            "${local.workload_github_owner}/GerenciamentoMecanicaInfraestrutura/.github/workflows/reusable-operation-lease.yml@*"
          ]
        }
      }
    }]
  })

  tags = {
    Environment = each.value.environment
    Component   = each.value.component
  }

  depends_on = [aws_iam_openid_connect_provider.github]
}

resource "aws_iam_role_policy" "workload_deploy" {
  for_each = local.workload_deployments
  name     = "workload-deploy"
  role     = aws_iam_role.workload_deploy[each.key].name

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = concat(local.environment_lock_access[each.value.environment], [{
      Sid      = "EcrAuthentication"
      Effect   = "Allow"
      Action   = "ecr:GetAuthorizationToken"
      Resource = "*"
      }, {
      Sid    = "PublishOwnImage"
      Effect = "Allow"
      Action = [
        "ecr:BatchCheckLayerAvailability",
        "ecr:BatchGetImage",
        "ecr:CompleteLayerUpload",
        "ecr:DescribeRepositories",
        "ecr:GetDownloadUrlForLayer",
        "ecr:InitiateLayerUpload",
        "ecr:PutImage",
        "ecr:UploadLayerPart",
      ]
      Resource = "arn:aws:ecr:${var.aws_region}:${var.aws_account_id}:repository/${aws_ecr_repository.workload[each.value.component].name}"
      }, {
      Sid      = "ReadDeployCluster"
      Effect   = "Allow"
      Action   = "eks:DescribeCluster"
      Resource = "arn:aws:eks:${var.aws_region}:${var.aws_account_id}:cluster/${var.project_name}-${each.value.environment}-eks"
      }, {
      Sid    = "ReadOwnOpenApi"
      Effect = "Allow"
      Action = "s3:GetObject"
      Resource = [
        "${local.bucket_arns.artifacts}/contracts/${each.value.component}/*/openapi.json",
        "${local.bucket_arns.artifacts}/contracts/${each.value.component}/*/openapi.json.sha256",
      ]
      }, {
      Sid    = "CreateOwnOpenApi"
      Effect = "Allow"
      Action = "s3:PutObject"
      Resource = [
        "${local.bucket_arns.artifacts}/contracts/${each.value.component}/*/openapi.json",
        "${local.bucket_arns.artifacts}/contracts/${each.value.component}/*/openapi.json.sha256",
      ]
      Condition = { StringEquals = { "s3:if-none-match" = "*" } }
    }])
  })
}

resource "aws_iam_role_policy" "workload_postgresql" {
  for_each = {
    for key, workload in local.workload_deployments : key => workload
    if contains(["atendimento", "os", "catalogo-estoque"], workload.component)
  }
  name = "read-own-postgresql-credentials"
  role = aws_iam_role.workload_deploy[each.key].name

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect = "Allow"
      Action = "secretsmanager:GetSecretValue"
      Resource = [
        for suffix in ["", "-init"] :
        "arn:aws:secretsmanager:${var.aws_region}:${var.aws_account_id}:secret:/mecanica/${each.value.environment}/database/${each.value.component}${suffix}-??????"
      ]
    }]
  })
}

output "workload_deployments" {
  description = "Referências persistentes e variáveis dos Environments para os cinco workloads da Fase 4."
  value = {
    for component, workload in local.workloads : component => {
      github_repository    = "${local.workload_github_owner}/${workload.repository}"
      github_workflow_name = workload.workflow_name
      aws_role_variable    = workload.role_variable
      namespace            = component
      ecr_repository       = aws_ecr_repository.workload[component].name
      ecr_repository_url   = aws_ecr_repository.workload[component].repository_url
      artifacts_bucket     = local.buckets.artifacts
      artifact_prefix      = "contracts/${component}"
      state_bucket         = local.buckets.state
      environments = {
        for environment in local.environments : environment => {
          AWS_REGION               = var.aws_region
          (workload.role_variable) = aws_iam_role.workload_deploy["${environment}-${component}"].arn
        }
      }
    }
  }
}
