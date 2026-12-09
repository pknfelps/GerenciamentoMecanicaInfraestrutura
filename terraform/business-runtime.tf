locals {
  postgres_runtime_roles = {
    atendimento        = aws_iam_role.attendance_runtime.id
    os                 = aws_iam_role.sqs_runtime["os"].id
    "catalogo-estoque" = aws_iam_role.sqs_runtime["catalogo-estoque"].id
  }
}

resource "aws_iam_role" "attendance_runtime" {
  name        = "${local.name_prefix}-atendimento-runtime"
  description = "Atendimento via EKS Pod Identity"
  tags        = { Component = "atendimento" }

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "pods.eks.amazonaws.com" }
      Action    = ["sts:AssumeRole", "sts:TagSession"]
      Condition = {
        StringEquals = {
          "aws:RequestTag/eks-cluster-arn"            = aws_eks_cluster.main.arn
          "aws:RequestTag/kubernetes-namespace"       = "atendimento"
          "aws:RequestTag/kubernetes-service-account" = "atendimento"
        }
      }
    }]
  })
}

resource "aws_iam_role_policy" "business_runtime_secrets" {
  for_each = merge(local.postgres_runtime_roles, { pagamento = aws_iam_role.payment_runtime.id })

  name = "read-runtime-secrets"
  role = each.value
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect = "Allow"
      Action = ["secretsmanager:GetSecretValue"]
      # BancoDados cria a credencial de aplicação após a base, com endpoint e login no JSON.
      Resource = concat(
        [aws_secretsmanager_secret.jwt.arn],
        contains(keys(local.postgres_runtime_roles), each.key) ? [
          "arn:aws:secretsmanager:${var.aws_region}:${data.aws_caller_identity.current.account_id}:secret:/mecanica/${var.environment}/database/${each.key}-??????"
        ] : []
      )
    }]
  })
}

resource "aws_iam_role_policy" "attendance_auth" {
  name = "invoke-auth-live"
  role = aws_iam_role.attendance_runtime.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["lambda:InvokeFunction"]
      Resource = "arn:aws:lambda:${var.aws_region}:${data.aws_caller_identity.current.account_id}:function:${local.name_prefix}-auth:live"
    }]
  })
}

resource "aws_eks_pod_identity_association" "attendance" {
  cluster_name    = aws_eks_cluster.main.name
  namespace       = "atendimento"
  service_account = "atendimento"
  role_arn        = aws_iam_role.attendance_runtime.arn
  depends_on = [
    aws_eks_addon.pod_identity_agent,
    aws_iam_role_policy.business_runtime_secrets,
    aws_iam_role_policy.attendance_auth
  ]
}
