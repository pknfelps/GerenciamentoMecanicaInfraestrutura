locals {
  sqs = jsondecode(file("${path.module}/../config/sqs-queues.json"))

  sqs_queue_names = {
    for key, queue in local.sqs.queues : key => "${local.name_prefix}-${queue.name_suffix}"
  }
  sqs_queue_arns = {
    for key, name in local.sqs_queue_names : key =>
    "arn:aws:sqs:${var.aws_region}:${data.aws_caller_identity.current.account_id}:${name}"
  }
  sqs_workloads = toset([for key, queue in local.sqs.queues : key if queue.runtime == "eks"])
  sqs_destinations = {
    for service in local.sqs_workloads : service => {
      for message, route in local.sqs.routes : message => route.queue if route.producer == service
    }
  }
  sqs_runtime_roles = merge(
    { for key, role in aws_iam_role.sqs_runtime : key => role.id },
    { pagamento = aws_iam_role.payment_runtime.id }
  )
}

resource "aws_iam_role" "sqs_runtime" {
  for_each    = setsubtract(local.sqs_workloads, ["pagamento"])
  name        = "${local.name_prefix}-${each.key}-runtime"
  description = "${each.key}: mensageria SQS via EKS Pod Identity"
  tags        = { Component = each.key }

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "pods.eks.amazonaws.com" }
      Action    = ["sts:AssumeRole", "sts:TagSession"]
      Condition = {
        StringEquals = {
          "aws:RequestTag/eks-cluster-arn"            = aws_eks_cluster.main.arn
          "aws:RequestTag/kubernetes-namespace"       = each.key
          "aws:RequestTag/kubernetes-service-account" = each.key
        }
      }
    }]
  })
}

resource "aws_iam_role_policy" "sqs_runtime" {
  for_each = local.sqs_workloads
  name     = "integration-sqs"
  role     = local.sqs_runtime_roles[each.key]

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "ConsumeOwnQueue"
        Effect = "Allow"
        Action = [
          "sqs:GetQueueUrl", "sqs:GetQueueAttributes", "sqs:ReceiveMessage",
          "sqs:DeleteMessage", "sqs:ChangeMessageVisibility"
        ]
        Resource = local.sqs_queue_arns[each.key]
      },
      {
        Sid      = "SendToIntegrationDestinations"
        Effect   = "Allow"
        Action   = ["sqs:GetQueueUrl", "sqs:SendMessage"]
        Resource = sort(distinct([for queue in values(local.sqs_destinations[each.key]) : local.sqs_queue_arns[queue]]))
      }
    ]
  })
}

resource "aws_eks_pod_identity_association" "sqs_runtime" {
  for_each        = aws_iam_role.sqs_runtime
  cluster_name    = aws_eks_cluster.main.name
  namespace       = each.key
  service_account = each.key
  role_arn        = each.value.arn
  depends_on = [
    aws_eks_addon.pod_identity_agent,
    aws_iam_role_policy.business_runtime_secrets,
    aws_iam_role_policy.sqs_runtime
  ]
}

output "sqs_runtime" {
  description = "Nomes de fila para os workloads resolverem via GetQueueUrl."
  value = {
    region = var.aws_region
    workloads = {
      for service in local.sqs_workloads : service => {
        inbox = local.sqs_queue_names[service]
        destinations = {
          for message, queue in local.sqs_destinations[service] : message => local.sqs_queue_names[queue]
        }
      }
    }
  }
}
