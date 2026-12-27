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
      QueryQuoteDecisionWait = toset([
        "arn:aws:dynamodb:us-east-1:123456789012:table/mecanica-hom-pagamento-quotes/index/QuoteDecisionWait",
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

  assert {
    condition = one([for statement in jsondecode(aws_iam_role_policy.payment_dynamodb.policy).Statement : statement if statement.Sid == "QueryQuoteDecisionWait"]).Action == ["dynamodb:Query"] && alltrue([
      for statement in jsondecode(aws_iam_role_policy.payment_dynamodb.policy).Statement :
      !contains(statement.Action, "dynamodb:Scan") && !contains(statement.Action, "dynamodb:*")
    ])
    error_message = "A observação de espera deve consultar somente o índice previsto, sem Scan ou ação DynamoDB curinga."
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

  assert {
    condition     = one([for statement in jsondecode(aws_iam_role_policy.payment_dynamodb.policy).Statement : statement if statement.Sid == "QueryQuoteDecisionWait"]).Resource == ["arn:aws:dynamodb:us-east-1:123456789012:table/mecanica-prd-pagamento-quotes/index/QuoteDecisionWait"]
    error_message = "A consulta de espera de Prd não deve acessar o índice de Hom."
  }
}

run "workload_ingress_keeps_each_hop_on_its_own_port" {
  command = plan

  override_resource {
    target          = aws_security_group.workload_nodes
    override_during = plan
    values          = { id = "sg-0101" }
  }

  override_resource {
    target          = aws_security_group.nlb
    override_during = plan
    values          = { id = "sg-0102" }
  }

  override_resource {
    target          = aws_security_group.gateway
    override_during = plan
    values          = { id = "sg-0103" }
  }

  override_resource {
    target          = aws_lb.api
    override_during = plan
    values          = { arn = "arn:aws:elasticloadbalancing:us-east-1:123456789012:loadbalancer/net/mecanica-hom-api/0123456789abcdef" }
  }

  override_resource {
    target          = aws_lb_target_group.workload["atendimento"]
    override_during = plan
    values          = { arn = "arn:aws:elasticloadbalancing:us-east-1:123456789012:targetgroup/mecanica-hom-atendimento/0123456789abcde0" }
  }

  override_resource {
    target          = aws_lb_target_group.workload["os"]
    override_during = plan
    values          = { arn = "arn:aws:elasticloadbalancing:us-east-1:123456789012:targetgroup/mecanica-hom-os/0123456789abcde1" }
  }

  override_resource {
    target          = aws_lb_target_group.workload["catalogo-estoque"]
    override_during = plan
    values          = { arn = "arn:aws:elasticloadbalancing:us-east-1:123456789012:targetgroup/mecanica-hom-catalogo-estoque/0123456789abcde2" }
  }

  override_resource {
    target          = aws_lb_target_group.workload["pagamento"]
    override_during = plan
    values          = { arn = "arn:aws:elasticloadbalancing:us-east-1:123456789012:targetgroup/mecanica-hom-pagamento/0123456789abcde3" }
  }

  override_resource {
    target          = aws_lb_target_group.workload["compositor"]
    override_during = plan
    values          = { arn = "arn:aws:elasticloadbalancing:us-east-1:123456789012:targetgroup/mecanica-hom-compositor/0123456789abcde4" }
  }

  assert {
    condition = {
      for service, listener in aws_lb_listener.workload :
      service => "${listener.port}:${aws_lb_target_group.workload[service].port}"
      } == {
      atendimento        = "8081:30081"
      os                 = "8082:30082"
      "catalogo-estoque" = "8083:30083"
      pagamento          = "8084:30084"
      compositor         = "8085:30085"
    }
    error_message = "Os cinco pares de listener e NodePort devem seguir o mapa aprovado."
  }

  assert {
    condition = alltrue([
      for service, target in aws_lb_target_group.workload :
      target.target_type == "instance" && target.protocol == "TCP" && !target.preserve_client_ip
      && one(target.health_check).port == tostring(target.port)
      && one(target.health_check).path == "/health/ready"
      && aws_autoscaling_attachment.workload[service].lb_target_group_arn == target.arn
      && aws_lb_listener.workload[service].load_balancer_arn == aws_lb.api.arn
      && one(aws_lb_listener.workload[service].default_action).target_group_arn == target.arn
    ])
    error_message = "O NLB deve alcançar o NodePort do próprio workload e preservar a origem do NLB até o Pod."
  }

  assert {
    condition = alltrue([
      for service, node_ingress in aws_security_group_rule.workload_node_port_from_nlb :
      node_ingress.from_port == local.public_workloads[service].node && node_ingress.to_port == node_ingress.from_port
      && node_ingress.security_group_id == aws_security_group.workload_nodes.id
      && node_ingress.source_security_group_id == aws_security_group.nlb.id
      && aws_vpc_security_group_egress_rule.gateway_to_workload_listeners[service].referenced_security_group_id == aws_security_group.nlb.id
      && aws_vpc_security_group_egress_rule.gateway_to_workload_listeners[service].from_port == local.public_workloads[service].listener
      && anytrue([
        for rule in aws_security_group.nlb.ingress :
        rule.from_port == local.public_workloads[service].listener && rule.to_port == rule.from_port
        && rule.security_groups == toset([aws_security_group.gateway.id])
        && try(length(rule.cidr_blocks), 0) == 0 && try(length(rule.ipv6_cidr_blocks), 0) == 0
      ])
      && anytrue([
        for rule in aws_security_group.nlb.egress :
        rule.from_port == node_ingress.from_port && rule.to_port == rule.from_port
        && rule.security_groups == toset([aws_security_group.workload_nodes.id])
        && try(length(rule.cidr_blocks), 0) == 0 && try(length(rule.ipv6_cidr_blocks), 0) == 0
      ])
    ])
    error_message = "VPC Link, NLB e nós devem ter regras por porta e apenas para os SGs esperados."
  }

  assert {
    condition = length([
      for rule in aws_security_group_rule.node_https_from_control_plane : rule
      if rule.type == "ingress" && rule.protocol == "tcp"
      && rule.from_port == 10251 && rule.to_port == 10251
      && rule.source_security_group_id == aws_eks_cluster.main.vpc_config[0].cluster_security_group_id
      && rule.security_group_id == aws_security_group.workload_nodes.id
      && try(length(rule.cidr_blocks), 0) == 0 && try(length(rule.ipv6_cidr_blocks), 0) == 0
    ]) == 1 && !contains(keys(aws_security_group_rule.node_internal_tcp), "10251")
    error_message = "A API do Metrics Server deve receber TCP 10251 apenas do security group do plano de controle."
  }

  assert {
    condition = (
      aws_launch_template.workload_nodes.vpc_security_group_ids == toset([aws_security_group.workload_nodes.id])
      && alltrue([for rule in aws_security_group_rule.node_internal_tcp : rule.to_port < 30000])
      && jsondecode(aws_eks_addon.vpc_cni.configuration_values).enableNetworkPolicy == "true"
      && local.configuration["api-security-group-id"] == aws_security_group.workload_nodes.id
      && local.configuration["init-security-group-id"] == aws_security_group.workload_nodes.id
    )
    error_message = "O grupo exclusivo dos nós deve proteger os NodePorts e continuar a ligação do RDS com o cluster."
  }
}

run "removal_inspection_is_namespaced_and_read_only" {
  command = plan
  assert {
    condition = (
      aws_eks_access_policy_association.removal_check.policy_arn == "arn:aws:eks::aws:cluster-access-policy/AmazonEKSViewPolicy" &&
      aws_eks_access_policy_association.removal_check.access_scope[0].type == "namespace" &&
      toset(aws_eks_access_policy_association.removal_check.access_scope[0].namespaces) == toset([
        "atendimento", "os", "catalogo-estoque", "pagamento", "compositor", "default", "database-init"
      ]) &&
      aws_eks_access_entry.removal_check.principal_arn == "arn:aws:iam::${data.aws_caller_identity.current.account_id}:role/mecanica/pipelines/${local.name_prefix}-removal-check-github"
    )
    error_message = "A identidade de conferencia so pode visualizar os namespaces previstos, sem editar workloads ou ler Secrets."
  }
}

run "readiness_is_namespaced_view_without_runtime_credentials" {
  command = plan
  assert {
    condition = (
      aws_eks_access_policy_association.readiness_check.policy_arn == "arn:aws:eks::aws:cluster-access-policy/AmazonEKSViewPolicy" &&
      aws_eks_access_policy_association.readiness_check.access_scope[0].type == "namespace" &&
      toset(aws_eks_access_policy_association.readiness_check.access_scope[0].namespaces) == toset([
        "atendimento", "os", "catalogo-estoque", "pagamento", "compositor", "observability", "database-init", "default", "smtp4dev"
      ]) &&
      aws_eks_access_entry.readiness_check.principal_arn == "arn:aws:iam::${data.aws_caller_identity.current.account_id}:role/mecanica/pipelines/${local.name_prefix}-readiness-check-github"
    )
    error_message = "A identidade de prontidao so pode ler os namespaces previstos, sem editar workloads, ler Secrets ou conceder acesso de cluster."
  }
}
