locals {
  alert_environments = toset(["hom", "prd"])
  alert_workloads = {
    atendimento      = "atendimento"
    os               = "os"
    catalogo-estoque = "catalogo-estoque"
    pagamento        = "pagamento"
    compositor       = "compositor"
  }
  alert_workload_predicates = [
    for deployment, namespace in local.alert_workloads :
    "(`k8s.namespace.name` = '${namespace}' AND `k8s.deployment.name` = '${deployment}')"
  ]
  alert_dlq_names = {
    for environment in local.alert_environments : environment => sort([
      for queue in jsondecode(file("${path.module}/../../config/sqs-queues.json")).queues :
      "mecanica-${environment}-${queue.dlq_suffix}"
    ])
  }
  messaging_alerts = {
    dlq = {
      title   = "Mensagem visível em DLQ"
      runbook = "dlq"
    }
    terminal = {
      title   = "FAILED na outbox ou webhook"
      runbook = "failed"
    }
  }
}
