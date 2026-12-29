output "operations_dashboard_guid" {
  description = "GUID do dashboard persistente de operação."
  value       = newrelic_one_dashboard_json.operations.guid
}

output "operations_dashboard_permalink" {
  description = "Link do dashboard de operação no New Relic."
  value       = newrelic_one_dashboard_json.operations.permalink
}

output "orders_dashboard_guid" {
  description = "GUID do dashboard persistente de ordens de serviço."
  value       = newrelic_one_dashboard_json.orders.guid
}

output "orders_dashboard_permalink" {
  description = "Link do dashboard de ordens de serviço no New Relic."
  value       = newrelic_one_dashboard_json.orders.permalink
}

output "integrations_dashboard_guid" {
  description = "GUID do dashboard persistente de integrações e autenticação."
  value       = newrelic_one_dashboard_json.integrations.guid
}

output "integrations_dashboard_permalink" {
  description = "Link do dashboard de integrações e autenticação no New Relic."
  value       = newrelic_one_dashboard_json.integrations.permalink
}

output "orders_processing_alert_policy_id" {
  description = "ID da policy de falhas técnicas de processamento de OS."
  value       = newrelic_alert_policy.orders_processing.id
}

output "orders_processing_alert_condition_ids" {
  description = "IDs das condições de falha técnica de OS por ambiente."
  value       = { for environment, condition in newrelic_nrql_alert_condition.orders_processing : environment => condition.id }
}

output "orders_notifications_alert_policy_id" {
  description = "ID da policy de falhas de notificação de OS."
  value       = newrelic_alert_policy.orders_notifications.id
}

output "orders_notifications_alert_condition_ids" {
  description = "IDs das condições de falha de notificação de OS por ambiente."
  value       = { for environment, condition in newrelic_nrql_alert_condition.orders_notifications : environment => condition.id }
}

output "node_cpu_alert_policy_id" {
  description = "ID da policy de CPU elevada do nó sobre CPU alocável."
  value       = newrelic_alert_policy.node_cpu.id
}

output "node_cpu_alert_condition_ids" {
  description = "IDs das condições de CPU elevada sobre CPU alocável por ambiente, avaliadas por nó."
  value       = { for environment, condition in newrelic_nrql_alert_condition.node_cpu : environment => condition.id }
}

output "node_memory_alert_policy_id" {
  description = "ID da policy de working set elevado do nó sobre memória alocável."
  value       = newrelic_alert_policy.node_memory.id
}

output "node_memory_alert_condition_ids" {
  description = "IDs das condições de working set elevado sobre memória alocável por ambiente, avaliadas por nó."
  value       = { for environment, condition in newrelic_nrql_alert_condition.node_memory : environment => condition.id }
}

output "api_availability_alert_policy_id" {
  description = "ID da policy de serviços sem réplica disponível; chave de output preservada."
  value       = newrelic_alert_policy.api_availability.id
}

output "api_availability_alert_condition_ids" {
  description = "IDs das condições por ambiente; cada condição separa os cinco workloads por facetas."
  value       = { for environment, condition in newrelic_nrql_alert_condition.api_availability : environment => condition.id }
}

output "messaging_alert_policy_ids" {
  description = "IDs das policies de mensagem visível em DLQ e entradas em FAILED."
  value       = { for key, policy in newrelic_alert_policy.messaging : key => policy.id }
}

output "dlq_visible_alert_condition_ids" {
  description = "IDs por ambiente; QueueName separa as quatro DLQs."
  value       = { for environment, condition in newrelic_nrql_alert_condition.dlq_visible : environment => condition.id }
}

output "terminal_failure_alert_condition_ids" {
  description = "IDs por ambiente; facetas separam os proprietários e operações que chegaram a FAILED."
  value       = { for environment, condition in newrelic_nrql_alert_condition.terminal_failures : environment => condition.id }
}
