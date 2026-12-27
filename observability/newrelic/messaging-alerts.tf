resource "newrelic_alert_policy" "messaging" {
  for_each = local.messaging_alerts

  account_id          = var.new_relic_account_id
  name                = "Mecânica — ${each.value.title}"
  incident_preference = "PER_CONDITION_AND_TARGET"
}

resource "newrelic_nrql_alert_condition" "dlq_visible" {
  for_each = local.alert_environments

  account_id = var.new_relic_account_id
  policy_id  = newrelic_alert_policy.messaging["dlq"].id
  type       = "static"
  name       = "Mecânica — ${each.key} — Mensagem visível em DLQ"
  description = join(" ", [
    "Pelo menos uma mensagem visível em uma das quatro DLQs do ambiente ${each.key}, avaliada separadamente por QueueName.",
    "Usa o máximo nativo de 60 segundos, sem somar snapshots; a coleta CloudWatch tem atraso de dez minutos além da ingestão.",
    "Ausência não é zero. Encerramento após vinte minutos sem pontos indica perda de sinal, não DLQ esvaziada ou falha resolvida."
  ])
  runbook_url = "https://github.com/pknfelps/GerenciamentoMecanicaInfraestrutura/blob/main/observability/newrelic/ALERTS.md#dlq"
  enabled     = true

  nrql {
    query = <<-NRQL
      SELECT max(`amazonaws.com/AWS/SQS/ApproximateNumberOfMessagesVisible`)
      FROM Metric
      WHERE metricName = 'amazonaws.com/AWS/SQS/ApproximateNumberOfMessagesVisible'
        AND Namespace = 'AWS/SQS'
        AND stat = 'Maximum'
        AND `cloud.account.id` = '121754142617'
        AND `cloud.region` = 'us-east-1'
        AND `deployment.environment.name` = '${each.key}'
        AND QueueName IN (${join(", ", formatlist("'%s'", local.alert_dlq_names[each.key]))})
      FACET QueueName
    NRQL
  }

  aggregation_window             = 60
  aggregation_method             = "event_timer"
  aggregation_timer              = 60
  fill_option                    = "none"
  expiration_duration            = 1200
  close_violations_on_expiration = true
  open_violation_on_expiration   = false
  violation_time_limit_seconds   = 2592000

  critical {
    operator              = "above_or_equals"
    threshold             = 1
    threshold_duration    = 60
    threshold_occurrences = "AT_LEAST_ONCE"
  }
}

resource "newrelic_nrql_alert_condition" "terminal_failures" {
  for_each = local.alert_environments

  account_id = var.new_relic_account_id
  policy_id  = newrelic_alert_policy.messaging["terminal"].id
  type       = "static"
  name       = "Mecânica — ${each.key} — FAILED na outbox ou webhook"
  description = join(" ", [
    "Pelo menos uma entrada confirmada em FAILED, em cinco minutos, no ambiente ${each.key}.",
    "Outbox somente de OS, Catálogo e Estoque e Pagamento; webhook somente de Pagamento. Facetas separam serviço e operação.",
    "Não é estoque atual nem alerta de retentativa recuperável. Sem pontos não abre incidente; encerramento por expiração não comprova recuperação."
  ])
  runbook_url = "https://github.com/pknfelps/GerenciamentoMecanicaInfraestrutura/blob/main/observability/newrelic/ALERTS.md#failed"
  enabled     = true

  nrql {
    query = <<-NRQL
      SELECT sum(`mecanica.operations.terminal_failures`)
      FROM Metric
      WHERE metricName = 'mecanica.operations.terminal_failures'
        AND `deployment.environment.name` = '${each.key}'
        AND operational_state = 'FAILED'
        AND outcome = 'failed'
        AND (
          (`service.name` IN ('mecanica-os', 'mecanica-catalogo-estoque', 'mecanica-pagamento') AND operation = 'outbox.publish')
          OR (`service.name` = 'mecanica-pagamento' AND operation = 'webhook.process')
        )
      FACET `service.name`, operation
    NRQL
  }

  aggregation_window             = 300
  aggregation_method             = "event_timer"
  aggregation_timer              = 60
  fill_option                    = "none"
  expiration_duration            = 600
  close_violations_on_expiration = true
  open_violation_on_expiration   = false
  violation_time_limit_seconds   = 2592000

  critical {
    operator              = "above_or_equals"
    threshold             = 1
    threshold_duration    = 300
    threshold_occurrences = "AT_LEAST_ONCE"
  }
}

resource "newrelic_notification_channel" "messaging" {
  for_each = local.messaging_alerts

  account_id     = var.new_relic_account_id
  name           = "mecanica-mensageria-${each.key}-email"
  type           = "EMAIL"
  product        = "IINT"
  destination_id = newrelic_notification_destination.alerts_email.id

  property {
    key   = "subject"
    value = "Mecânica — ${each.value.title} — {{state}} — {{#each accumulations.conditionName}}{{this}}{{#unless @last}}, {{/unless}}{{/each}}"
  }

  property {
    key   = "customDetailsEmail"
    value = <<-DETAILS
      Estado: {{state}}
      Condição e ambiente: {{#each accumulations.conditionName}}{{this}}{{#unless @last}}, {{/unless}}{{/each}}
      Incidente: {{issuePageUrl}}
      Investigue a faceta da fila ou do serviço/operação e selecione o mesmo ambiente/período na aba Mensageria: ${newrelic_one_dashboard_json.integrations.permalink}
      Runbook: https://github.com/pknfelps/GerenciamentoMecanicaInfraestrutura/blob/main/observability/newrelic/ALERTS.md#${each.value.runbook}
      Não execute recuperação ou redrive sem conferir o estado durável e a autorização operacional. Encerramento por ausência não comprova resolução.
    DETAILS
  }
}

resource "newrelic_workflow" "messaging" {
  for_each = local.messaging_alerts

  account_id            = var.new_relic_account_id
  name                  = "mecanica-mensageria-${each.key}"
  enabled               = true
  enrichments_enabled   = false
  muting_rules_handling = "DONT_NOTIFY_FULLY_OR_PARTIALLY_MUTED_ISSUES"

  issues_filter {
    name = "Somente ${each.value.title}"
    type = "FILTER"

    predicate {
      attribute = "labels.policyIds"
      operator  = "EXACTLY_MATCHES"
      values    = [newrelic_alert_policy.messaging[each.key].id]
    }
  }

  destination {
    channel_id            = newrelic_notification_channel.messaging[each.key].id
    notification_triggers = ["ACTIVATED", "CLOSED"]
  }
}
