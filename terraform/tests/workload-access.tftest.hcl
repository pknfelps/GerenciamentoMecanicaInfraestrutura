mock_provider "aws" {
  override_during = plan

  mock_data "aws_availability_zones" {
    defaults = { names = ["us-east-1a", "us-east-1b"] }
  }

  mock_data "aws_caller_identity" {
    defaults = { account_id = "123456789012" }
  }

  mock_data "aws_iam_user" {
    defaults = { arn = "arn:aws:iam::123456789012:user/mecanica" }
  }

  mock_data "aws_secretsmanager_secret" {
    defaults = { arn = "arn:aws:secretsmanager:us-east-1:123456789012:secret:local/newrelic-abcdef" }
  }

  mock_resource "aws_eks_node_group" {
    defaults = { resources = [{ autoscaling_groups = [{ name = "mecanica-hom-eks-nodes" }] }] }
  }

  mock_resource "aws_eks_cluster" {
    defaults = { arn = "arn:aws:eks:us-east-1:123456789012:cluster/mecanica-hom-eks" }
  }

  mock_resource "aws_secretsmanager_secret" {
    defaults = { arn = "arn:aws:secretsmanager:us-east-1:123456789012:secret:/mecanica/hom/base/jwt-abcdef" }
  }
}

variables {
  environment        = "hom"
  kubernetes_version = "1.36"
  vpc_cidr           = "10.0.0.0/16"
}

run "workload_namespace_access" {
  command = plan

  assert {
    condition = toset(keys(aws_eks_access_policy_association.workload_deploy)) == toset([
      "atendimento", "os", "catalogo-estoque", "pagamento", "compositor",
      ]) && alltrue([
      for namespace, association in aws_eks_access_policy_association.workload_deploy :
      association.cluster_name == "mecanica-hom-eks"
      && association.principal_arn == "arn:aws:iam::123456789012:role/mecanica/pipelines/mecanica-hom-${namespace}-github"
      && association.policy_arn == "arn:aws:eks::aws:cluster-access-policy/AmazonEKSEditPolicy"
      && one(association.access_scope).type == "namespace"
      && one(one(association.access_scope).namespaces) == namespace
    ])
    error_message = "Cada workload deve editar somente o próprio namespace com sua role de deploy."
  }

  assert {
    condition = alltrue([
      for entry in aws_eks_access_entry.workload_deploy :
      entry.type == "STANDARD"
    ])
    error_message = "As cinco entradas EKS das roles de deploy devem usar o tipo STANDARD."
  }

  assert {
    condition = (
      aws_eks_pod_identity_association.compositor.namespace == "compositor"
      && aws_eks_pod_identity_association.compositor.service_account == "compositor"
      && aws_iam_role.compositor_runtime.name == "mecanica-hom-compositor-runtime"
      && jsondecode(aws_iam_role.compositor_runtime.assume_role_policy).Statement[0].Condition.StringEquals == {
        "aws:RequestTag/eks-cluster-arn"            = aws_eks_cluster.main.arn
        "aws:RequestTag/kubernetes-namespace"       = "compositor"
        "aws:RequestTag/kubernetes-service-account" = "compositor"
      }
      && jsondecode(aws_iam_role_policy.compositor_jwt.policy).Statement == [{
        Effect   = "Allow"
        Action   = ["secretsmanager:GetSecretValue"]
        Resource = aws_secretsmanager_secret.jwt.arn
      }]
    )
    error_message = "A identidade de runtime do Compositor deve usar somente o Secret JWT do ambiente."
  }
}

run "business_runtime_access" {
  command = plan

  override_resource {
    target          = aws_iam_role.attendance_runtime
    override_during = plan
    values = {
      arn = "arn:aws:iam::123456789012:role/mecanica-hom-atendimento-runtime"
      id  = "mecanica-hom-atendimento-runtime"
    }
  }

  override_resource {
    target          = aws_iam_role.sqs_runtime["os"]
    override_during = plan
    values = {
      arn = "arn:aws:iam::123456789012:role/mecanica-hom-os-runtime"
      id  = "mecanica-hom-os-runtime"
    }
  }

  override_resource {
    target          = aws_iam_role.sqs_runtime["catalogo-estoque"]
    override_during = plan
    values = {
      arn = "arn:aws:iam::123456789012:role/mecanica-hom-catalogo-estoque-runtime"
      id  = "mecanica-hom-catalogo-estoque-runtime"
    }
  }

  override_resource {
    target          = aws_iam_role.payment_runtime
    override_during = plan
    values = {
      arn = "arn:aws:iam::123456789012:role/mecanica-hom-pagamento-runtime"
      id  = "mecanica-hom-pagamento-runtime"
    }
  }

  assert {
    condition = alltrue([
      for component, association in merge(aws_eks_pod_identity_association.sqs_runtime, {
        atendimento = aws_eks_pod_identity_association.attendance
        pagamento   = aws_eks_pod_identity_association.payment
        }) : (
        association.cluster_name == "mecanica-hom-eks"
        && association.namespace == component
        && association.service_account == component
        && association.role_arn == merge({ for service, role in aws_iam_role.sqs_runtime : service => role.arn }, {
          atendimento = aws_iam_role.attendance_runtime.arn
          pagamento   = aws_iam_role.payment_runtime.arn
        })[component]
      )
    ])
    error_message = "Cada aplicação deve ter a associação de Pod Identity na sua ServiceAccount e no seu namespace."
  }

  assert {
    condition = alltrue([
      for component, role in merge(aws_iam_role.sqs_runtime, {
        atendimento = aws_iam_role.attendance_runtime
        pagamento   = aws_iam_role.payment_runtime
        }) : (
        role.name == "mecanica-hom-${component}-runtime"
        && one(jsondecode(role.assume_role_policy).Statement).Principal.Service == "pods.eks.amazonaws.com"
        && toset(one(jsondecode(role.assume_role_policy).Statement).Action) == toset(["sts:AssumeRole", "sts:TagSession"])
        && one(jsondecode(role.assume_role_policy).Statement).Condition.StringEquals == {
          "aws:RequestTag/eks-cluster-arn"            = aws_eks_cluster.main.arn
          "aws:RequestTag/kubernetes-namespace"       = component
          "aws:RequestTag/kubernetes-service-account" = component
        }
      )
    ])
    error_message = "A trust policy de cada role deve exigir o cluster, o namespace e a ServiceAccount da aplicação."
  }

  assert {
    condition = toset(keys(aws_iam_role_policy.business_runtime_secrets)) == toset([
      "atendimento", "os", "catalogo-estoque", "pagamento"
      ]) && alltrue([
      for component, policy in aws_iam_role_policy.business_runtime_secrets :
      one(jsondecode(policy.policy).Statement).Action == ["secretsmanager:GetSecretValue"]
      && one(jsondecode(policy.policy).Statement).Effect == "Allow"
      && toset(one(jsondecode(policy.policy).Statement).Resource) == toset(concat(
        ["arn:aws:secretsmanager:us-east-1:123456789012:secret:/mecanica/hom/base/jwt-abcdef"],
        component == "pagamento" ? [] : [
          "arn:aws:secretsmanager:us-east-1:123456789012:secret:/mecanica/hom/database/${component}-??????"
        ]
      ))
      && policy.role == merge({ for service, role in aws_iam_role.sqs_runtime : service => role.id }, {
        atendimento = aws_iam_role.attendance_runtime.id
        pagamento   = aws_iam_role.payment_runtime.id
      })[component]
    ])
    error_message = "A role pode ler o JWT de Hom e somente a própria credencial de aplicação, sem credenciais init ou de outro serviço."
  }

  assert {
    condition = aws_iam_role_policy.attendance_auth.role == aws_iam_role.attendance_runtime.id && (
      jsondecode(aws_iam_role_policy.attendance_auth.policy).Statement == [{
        Effect   = "Allow"
        Action   = ["lambda:InvokeFunction"]
        Resource = "arn:aws:lambda:us-east-1:123456789012:function:mecanica-hom-auth:live"
      }]
    )
    error_message = "Atendimento deve chamar apenas o alias live da AuthFunction de Hom."
  }

  assert {
    condition = toset(keys(aws_iam_role_policy.sqs_runtime)) == toset(["os", "catalogo-estoque", "pagamento"]) && alltrue([
      for owner, policy in aws_iam_role_policy.sqs_runtime :
      one([for statement in jsondecode(policy.policy).Statement : statement if statement.Sid == "ConsumeOwnQueue"]).Resource
      == "arn:aws:sqs:us-east-1:123456789012:mecanica-hom-${owner}-inbox"
      && toset(one([for statement in jsondecode(policy.policy).Statement : statement if statement.Sid == "ConsumeOwnQueue"]).Action)
      == toset(["sqs:GetQueueUrl", "sqs:GetQueueAttributes", "sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:ChangeMessageVisibility"])
      && toset(one([for statement in jsondecode(policy.policy).Statement : statement if statement.Sid == "SendToIntegrationDestinations"]).Action)
      == toset(["sqs:GetQueueUrl", "sqs:SendMessage"])
      && toset(one([for statement in jsondecode(policy.policy).Statement : statement if statement.Sid == "SendToIntegrationDestinations"]).Resource)
      == toset([for queue in {
        os                 = ["pagamento-inbox", "catalogo-estoque-inbox", "email-operacional-inbox"]
        "catalogo-estoque" = ["os-inbox", "pagamento-inbox"]
        pagamento          = ["os-inbox", "catalogo-estoque-inbox"]
      }[owner] : "arn:aws:sqs:us-east-1:123456789012:mecanica-hom-${queue}"])
      && length(jsondecode(policy.policy).Statement) == 2
    ])
    error_message = "Cada produtor deve consumir a própria fila e enviar apenas aos destinos publicados, sem acesso às DLQs."
  }

  assert {
    condition = {
      for statement in jsondecode(aws_iam_role_policy.payment_dynamodb.policy).Statement :
      statement.Sid => toset(statement.Resource)
      } == {
      ManageOwnedItems = toset([
        for table in ["quotes", "charges", "order-charge-state", "payments", "integration-events"] :
        "arn:aws:dynamodb:us-east-1:123456789012:table/mecanica-hom-pagamento-${table}"
      ])
      QueryOwnedPartitions = toset([
        "arn:aws:dynamodb:us-east-1:123456789012:table/mecanica-hom-pagamento-quotes",
        "arn:aws:dynamodb:us-east-1:123456789012:table/mecanica-hom-pagamento-payments",
      ])
      QueryChargeHistory = toset([
        "arn:aws:dynamodb:us-east-1:123456789012:table/mecanica-hom-pagamento-charges",
        "arn:aws:dynamodb:us-east-1:123456789012:table/mecanica-hom-pagamento-charges/index/ChargesByOrder",
      ])
      QueryOutboxWork = toset([
        "arn:aws:dynamodb:us-east-1:123456789012:table/mecanica-hom-pagamento-integration-events",
        "arn:aws:dynamodb:us-east-1:123456789012:table/mecanica-hom-pagamento-integration-events/index/OutboxWork",
        "arn:aws:dynamodb:us-east-1:123456789012:table/mecanica-hom-pagamento-integration-events/index/NotificationWork",
      ])
    }
    error_message = "A política DynamoDB deve incluir as tabelas e os índices de Pagamento de Hom, sem ARNs de outros serviços ou ambiente."
  }
}

run "production_runtime_secrets_are_isolated" {
  command = plan

  variables {
    environment = "prd"
  }

  override_resource {
    target          = aws_secretsmanager_secret.jwt
    override_during = plan
    values          = { arn = "arn:aws:secretsmanager:us-east-1:123456789012:secret:/mecanica/prd/base/jwt-abcdef" }
  }

  assert {
    condition = alltrue([
      for component, policy in aws_iam_role_policy.business_runtime_secrets :
      toset(one(jsondecode(policy.policy).Statement).Resource) == toset(concat(
        ["arn:aws:secretsmanager:us-east-1:123456789012:secret:/mecanica/prd/base/jwt-abcdef"],
        component == "pagamento" ? [] : [
          "arn:aws:secretsmanager:us-east-1:123456789012:secret:/mecanica/prd/database/${component}-??????"
        ]
      ))
      ]) && one(jsondecode(aws_iam_role_policy.attendance_auth.policy).Statement).Resource == (
      "arn:aws:lambda:us-east-1:123456789012:function:mecanica-prd-auth:live"
    )
    error_message = "Os segredos e o alias de autenticação devem ser os exclusivos de Prd."
  }

  assert {
    condition     = length(aws_iam_role_policy.payment_mercado_pago) == 0 && length(aws_iam_role_policy.payment_mercado_pago_webhook) == 0
    error_message = "Prd não deve herdar as permissões de Mercado Pago de Hom."
  }
}
