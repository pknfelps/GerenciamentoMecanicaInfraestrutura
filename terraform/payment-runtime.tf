locals {
  payment_namespace       = "pagamento"
  payment_service_account = "pagamento"
  payment_mercado_pago_environment = var.environment == "hom" ? {
    MercadoPago__AccessTokenSecretId = "/mecanica/hom/pagamento/mercado-pago-access-token"
    MercadoPago__ExternalPosId       = "MECANICAHOMCAIXA01"
    MercadoPago__WebhookSecretId     = "/mecanica/hom/pagamento/mercado-pago-webhook-secret"
  } : {}

  # Payment owns the tables and can provision them independently of the EKS base.
  payment_table_arns = {
    for suffix in ["quotes", "charges", "order-charge-state", "payments", "integration-events"] :
    suffix => "arn:aws:dynamodb:${var.aws_region}:${data.aws_caller_identity.current.account_id}:table/${local.name_prefix}-pagamento-${suffix}"
  }
}

resource "aws_iam_role" "payment_runtime" {
  name        = "${local.name_prefix}-pagamento-runtime"
  description = "Pagamento via EKS Pod Identity"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "pods.eks.amazonaws.com" }
      Action    = ["sts:AssumeRole", "sts:TagSession"]
      Condition = {
        StringEquals = {
          "aws:RequestTag/eks-cluster-arn"            = aws_eks_cluster.main.arn
          "aws:RequestTag/kubernetes-namespace"       = local.payment_namespace
          "aws:RequestTag/kubernetes-service-account" = local.payment_service_account
        }
      }
    }]
  })
}

resource "aws_iam_role_policy" "payment_dynamodb" {
  name = "payment-dynamodb"
  role = aws_iam_role.payment_runtime.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "ManageOwnedItems"
        Effect = "Allow"
        Action = [
          "dynamodb:DescribeTable", "dynamodb:GetItem", "dynamodb:PutItem",
          "dynamodb:UpdateItem", "dynamodb:ConditionCheckItem"
        ]
        Resource = values(local.payment_table_arns)
      },
      {
        Sid      = "QueryOwnedPartitions"
        Effect   = "Allow"
        Action   = ["dynamodb:Query"]
        Resource = [local.payment_table_arns["quotes"], local.payment_table_arns["payments"]]
      },
      {
        Sid      = "QueryQuoteDecisionWait"
        Effect   = "Allow"
        Action   = ["dynamodb:Query"]
        Resource = ["${local.payment_table_arns["quotes"]}/index/QuoteDecisionWait"]
      },
      {
        Sid    = "QueryChargeHistory"
        Effect = "Allow"
        Action = ["dynamodb:Query"]
        Resource = [
          local.payment_table_arns["charges"],
          "${local.payment_table_arns["charges"]}/index/ChargesByOrder"
        ]
      },
      {
        Sid    = "QueryOutboxWork"
        Effect = "Allow"
        Action = ["dynamodb:Query"]
        Resource = [
          local.payment_table_arns["integration-events"],
          "${local.payment_table_arns["integration-events"]}/index/OutboxWork",
          "${local.payment_table_arns["integration-events"]}/index/NotificationWork"
        ]
      }
    ]
  })
}

resource "aws_iam_role_policy" "payment_mercado_pago" {
  count = var.environment == "hom" ? 1 : 0

  name = "read-mercado-pago-access-token"
  role = aws_iam_role.payment_runtime.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid      = "ReadMercadoPagoAccessToken"
      Effect   = "Allow"
      Action   = ["secretsmanager:GetSecretValue"]
      Resource = "arn:aws:secretsmanager:${var.aws_region}:${data.aws_caller_identity.current.account_id}:secret:${local.payment_mercado_pago_environment["MercadoPago__AccessTokenSecretId"]}-??????"
    }]
  })
}

resource "aws_iam_role_policy" "payment_mercado_pago_webhook" {
  count = var.environment == "hom" ? 1 : 0

  name = "read-mercado-pago-webhook-secret"
  role = aws_iam_role.payment_runtime.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid      = "ReadMercadoPagoWebhookSecret"
      Effect   = "Allow"
      Action   = ["secretsmanager:GetSecretValue"]
      Resource = "arn:aws:secretsmanager:${var.aws_region}:${data.aws_caller_identity.current.account_id}:secret:${local.payment_mercado_pago_environment["MercadoPago__WebhookSecretId"]}-??????"
    }]
  })
}

resource "aws_eks_pod_identity_association" "payment" {
  cluster_name    = aws_eks_cluster.main.name
  namespace       = local.payment_namespace
  service_account = local.payment_service_account
  role_arn        = aws_iam_role.payment_runtime.arn
  depends_on = [
    aws_eks_addon.pod_identity_agent,
    aws_iam_role_policy.business_runtime_secrets,
    aws_iam_role_policy.payment_dynamodb,
    aws_iam_role_policy.payment_mercado_pago,
    aws_iam_role_policy.payment_mercado_pago_webhook,
    aws_iam_role_policy.sqs_runtime
  ]
}

output "payment_mercado_pago_environment" {
  description = "Configuração do caixa e referências aos segredos do Mercado Pago para o workload de Pagamento em Hom."
  value       = local.payment_mercado_pago_environment
}
