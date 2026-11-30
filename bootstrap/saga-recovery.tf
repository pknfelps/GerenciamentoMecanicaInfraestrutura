resource "aws_iam_role" "saga_recovery" {
  for_each             = local.environments
  name                 = "${var.project_name}-${each.key}-saga-recovery-github"
  path                 = "/${var.project_name}/pipelines/"
  description          = "GitHub Actions: recuperacao da Saga / ${each.key}"
  max_session_duration = 3600

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Federated = local.oidc_arn }
      Action    = "sts:AssumeRoleWithWebIdentity"
      Condition = {
        StringEquals = {
          "token.actions.githubusercontent.com:aud"           = "sts.amazonaws.com"
          "token.actions.githubusercontent.com:sub"           = "${var.github_subject_prefixes.infra}:environment:${each.key}"
          "token.actions.githubusercontent.com:repository_id" = "1375105948"
          "token.actions.githubusercontent.com:actor_id"      = var.saga_recovery_operator_id
          "token.actions.githubusercontent.com:workflow"      = "saga-recovery"
          "token.actions.githubusercontent.com:environment"   = each.key
          "token.actions.githubusercontent.com:ref"           = each.key == "hom" ? "refs/heads/develop" : "refs/heads/main"
        }
      }
    }]
  })

  tags = {
    Environment = each.key
    Component   = "saga-recovery"
  }

  depends_on = [aws_iam_openid_connect_provider.github]
}

variable "saga_recovery_operator_id" {
  description = "ID numerico do operador GitHub autorizado a retomar a Saga. O padrao e o proprietario do repositorio de infraestrutura."
  type        = string
  default     = "114608389"
  nullable    = false

  validation {
    condition     = can(regex("^[1-9][0-9]*$", var.saga_recovery_operator_id))
    error_message = "Informe o ID numerico do operador no GitHub."
  }
}

resource "aws_iam_role_policy" "saga_recovery" {
  for_each = local.environments
  name     = "describe-own-cluster"
  role     = aws_iam_role.saga_recovery[each.key].id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = "eks:DescribeCluster"
      Resource = "arn:aws:eks:${var.aws_region}:${var.aws_account_id}:cluster/${var.project_name}-${each.key}-eks"
    }]
  })
}
