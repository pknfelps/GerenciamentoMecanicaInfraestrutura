# Every provider operation is mocked; these tests never contact New Relic.
mock_provider "newrelic" {}

override_resource {
  override_during = plan
  target          = newrelic_alert_policy.messaging["dlq"]
  values          = { id = "101" }
}

override_resource {
  override_during = plan
  target          = newrelic_alert_policy.messaging["terminal"]
  values          = { id = "102" }
}

override_resource {
  override_during = plan
  target          = newrelic_notification_channel.messaging["dlq"]
  values          = { id = "00000000-0000-4000-8000-000000000201" }
}

override_resource {
  override_during = plan
  target          = newrelic_notification_channel.messaging["terminal"]
  values          = { id = "00000000-0000-4000-8000-000000000202" }
}

variables {
  new_relic_account_id  = 42
  new_relic_alert_email = "validation@example.invalid"
}

run "infrastructure_and_sync_os_contract" {
  command = plan

  assert {
    condition = tomap(local.alert_workloads) == tomap({
      atendimento = "atendimento", os = "os", catalogo-estoque = "catalogo-estoque", pagamento = "pagamento", compositor = "compositor"
    })
    error_message = "Availability must monitor the exact five namespace/Deployment pairs."
  }

  assert {
    condition = alltrue([
      for environment, condition in newrelic_nrql_alert_condition.api_availability :
      strcontains(condition.nrql[0].query, "`deployment.environment.name` = '${environment}'") &&
      strcontains(condition.nrql[0].query, "`k8s.cluster.name` = 'mecanica-${environment}-eks'") &&
      strcontains(condition.nrql[0].query, "FACET `k8s.namespace.name`, `k8s.deployment.name`") &&
      !strcontains(condition.nrql[0].query, "deploy-gerenciamento-api") &&
      alltrue([for predicate in local.alert_workload_predicates : strcontains(condition.nrql[0].query, predicate)]) &&
      one(condition.critical).operator == "below" && one(condition.critical).threshold == 1 &&
      one(condition.critical).threshold_duration == 120 && one(condition.critical).threshold_occurrences == "ALL" &&
      condition.aggregation_window == 60
    ])
    error_message = "Availability must evaluate each real workload, with two complete zero-replica windows."
  }

  assert {
    condition     = newrelic_alert_policy.api_availability.incident_preference == "PER_CONDITION_AND_TARGET"
    error_message = "A different unavailable workload must retain its own target incident."
  }

  assert {
    condition = alltrue([
      for environment, condition in newrelic_nrql_alert_condition.orders_processing :
      strcontains(condition.nrql[0].query, "sum(`mecanica.operations.technical_failures`)") &&
      strcontains(condition.nrql[0].query, "`service.name` = 'mecanica-os'") &&
      strcontains(condition.nrql[0].query, "`deployment.environment.name` = '${environment}'") &&
      strcontains(condition.nrql[0].query, "operation = 'order.request'") &&
      strcontains(condition.nrql[0].query, "outcome = 'technical_failure'") &&
      !strcontains(condition.nrql[0].query, "mecanica-api") &&
      one(condition.critical).operator == "above_or_equals" && one(condition.critical).threshold == 1
    ])
    error_message = "The existing OS condition must use the synchronous technical failure signal of its current owner."
  }

  assert {
    condition = alltrue([
      for condition in values(newrelic_nrql_alert_condition.node_cpu) :
      one(condition.critical).operator == "above" && one(condition.critical).threshold == 80 &&
      one(condition.critical).threshold_duration == 300 && one(condition.critical).threshold_occurrences == "ALL"
      ]) && alltrue([
      for condition in values(newrelic_nrql_alert_condition.node_memory) :
      one(condition.critical).operator == "above" && one(condition.critical).threshold == 85 &&
      one(condition.critical).threshold_duration == 300 && one(condition.critical).threshold_occurrences == "ALL"
    ])
    error_message = "Keep the existing CPU and memory thresholds and consecutive windows."
  }

  assert {
    condition     = alltrue([for condition in values(newrelic_nrql_alert_condition.orders_notifications) : !condition.enabled])
    error_message = "The historical notification condition must not alert on an obsolete monolith signal."
  }
}

# Independent of alert_workloads: inspect each generated query directly.
# Compositor belongs to the OS repository, but has its own Kubernetes namespace.
run "availability_namespace_regression" {
  command = plan

  assert {
    condition = (
      strcontains(newrelic_nrql_alert_condition.api_availability["hom"].nrql[0].query, "(`k8s.namespace.name` = 'compositor' AND `k8s.deployment.name` = 'compositor')") &&
      !strcontains(newrelic_nrql_alert_condition.api_availability["hom"].nrql[0].query, "(`k8s.namespace.name` = 'os' AND `k8s.deployment.name` = 'compositor')") &&
      length(regexall("`k8s.deployment.name` =", newrelic_nrql_alert_condition.api_availability["hom"].nrql[0].query)) == 5
    )
    error_message = "Hom availability must select compositor/compositor, never os/compositor, among exactly five workload pairs."
  }

  assert {
    condition = (
      strcontains(newrelic_nrql_alert_condition.api_availability["prd"].nrql[0].query, "(`k8s.namespace.name` = 'compositor' AND `k8s.deployment.name` = 'compositor')") &&
      !strcontains(newrelic_nrql_alert_condition.api_availability["prd"].nrql[0].query, "(`k8s.namespace.name` = 'os' AND `k8s.deployment.name` = 'compositor')") &&
      length(regexall("`k8s.deployment.name` =", newrelic_nrql_alert_condition.api_availability["prd"].nrql[0].query)) == 5
    )
    error_message = "Prd availability must select compositor/compositor, never os/compositor, among exactly five workload pairs."
  }

}

run "native_dlq_and_terminal_failure_contract" {
  command = plan

  assert {
    condition = alltrue([
      for environment, condition in newrelic_nrql_alert_condition.dlq_visible :
      strcontains(condition.nrql[0].query, "max(`amazonaws.com/AWS/SQS/ApproximateNumberOfMessagesVisible`)") &&
      strcontains(condition.nrql[0].query, "Namespace = 'AWS/SQS'") && strcontains(condition.nrql[0].query, "stat = 'Maximum'") &&
      strcontains(condition.nrql[0].query, "`cloud.account.id` = '121754142617'") &&
      strcontains(condition.nrql[0].query, "`cloud.region` = 'us-east-1'") &&
      strcontains(condition.nrql[0].query, "`deployment.environment.name` = '${environment}'") &&
      alltrue([for queue in local.alert_dlq_names[environment] : strcontains(condition.nrql[0].query, "'${queue}'")]) &&
      length(regexall("mecanica-${environment}-[^']+-dlq", condition.nrql[0].query)) == 4 &&
      strcontains(condition.nrql[0].query, "FACET QueueName") &&
      !strcontains(condition.nrql[0].query, "mecanica-${environment == "hom" ? "prd" : "hom"}-") &&
      condition.aggregation_method == "event_timer" && condition.aggregation_window == 60 &&
      one(condition.critical).operator == "above_or_equals" && one(condition.critical).threshold == 1 &&
      one(condition.critical).threshold_duration == 60 && one(condition.critical).threshold_occurrences == "AT_LEAST_ONCE"
    ])
    error_message = "A DLQ condition must react to at least one visible message, per exact queue and environment, without summing snapshots."
  }

  assert {
    condition = alltrue([
      for environment, condition in newrelic_nrql_alert_condition.terminal_failures :
      strcontains(condition.nrql[0].query, "sum(`mecanica.operations.terminal_failures`)") &&
      strcontains(condition.nrql[0].query, "`deployment.environment.name` = '${environment}'") &&
      strcontains(condition.nrql[0].query, "operational_state = 'FAILED'") && strcontains(condition.nrql[0].query, "outcome = 'failed'") &&
      strcontains(condition.nrql[0].query, "(`service.name` IN ('mecanica-os', 'mecanica-catalogo-estoque', 'mecanica-pagamento') AND operation = 'outbox.publish')") &&
      strcontains(condition.nrql[0].query, "(`service.name` = 'mecanica-pagamento' AND operation = 'webhook.process')") &&
      strcontains(condition.nrql[0].query, "FACET `service.name`, operation") &&
      one(condition.critical).threshold == 1 && one(condition.critical).operator == "above_or_equals" &&
      one(condition.critical).threshold_occurrences == "AT_LEAST_ONCE"
    ])
    error_message = "FAILED must use the confirmed terminal counter and the exact outbox/webhook owners."
  }

  assert {
    condition = length(newrelic_nrql_alert_condition.api_availability) == 2 && length(newrelic_nrql_alert_condition.orders_processing) == 2 && length(newrelic_nrql_alert_condition.dlq_visible) == 2 && length(newrelic_nrql_alert_condition.terminal_failures) == 2 && alltrue([
      for condition in concat(values(newrelic_nrql_alert_condition.api_availability), values(newrelic_nrql_alert_condition.orders_processing), values(newrelic_nrql_alert_condition.dlq_visible), values(newrelic_nrql_alert_condition.terminal_failures)) : condition.enabled
    ])
    error_message = "The intended service, OS, DLQ and FAILED conditions must be enabled separately for Hom and Prd."
  }
  assert {
    condition = alltrue([
      for condition in concat(values(newrelic_nrql_alert_condition.dlq_visible), values(newrelic_nrql_alert_condition.terminal_failures)) :
      !can(regex("(?i)\\b(SINCE|UNTIL|TIMESERIES|LIMIT)\\b", condition.nrql[0].query)) &&
      !can(regex("\\b(order_id|message_id|operation_id|charge_id|quote_version|retry_scheduled|recovered|business_rejected)\\b", condition.nrql[0].query))
    ])
    error_message = "Streaming conditions must not use chart clauses, business-ID facets or transient outcome signals."
  }
}

run "no_signal_and_notification_boundaries" {
  command = plan

  assert {
    condition = length(newrelic_nrql_alert_condition.api_availability) == 2 && length(newrelic_nrql_alert_condition.orders_processing) == 2 && length(newrelic_nrql_alert_condition.dlq_visible) == 2 && length(newrelic_nrql_alert_condition.terminal_failures) == 2 && alltrue([
      for condition in concat(values(newrelic_nrql_alert_condition.api_availability), values(newrelic_nrql_alert_condition.orders_processing), values(newrelic_nrql_alert_condition.dlq_visible), values(newrelic_nrql_alert_condition.terminal_failures)) : condition.enabled
    ])
    error_message = "The intended service, OS, DLQ and FAILED conditions must be enabled separately for Hom and Prd."
  }
  assert {
    condition = alltrue([
      for condition in concat(
        values(newrelic_nrql_alert_condition.node_cpu), values(newrelic_nrql_alert_condition.node_memory),
        values(newrelic_nrql_alert_condition.api_availability), values(newrelic_nrql_alert_condition.orders_processing),
        values(newrelic_nrql_alert_condition.orders_notifications), values(newrelic_nrql_alert_condition.dlq_visible),
        values(newrelic_nrql_alert_condition.terminal_failures)
      ) : condition.fill_option == "none" && !condition.open_violation_on_expiration &&
      condition.close_violations_on_expiration && condition.expiration_duration >= 600
    ])
    error_message = "An environment without samples must not open a loss-of-signal incident or manufacture zeroes."
  }

  assert {
    condition = alltrue([
      for key, workflow in newrelic_workflow.messaging :
      workflow.muting_rules_handling == "DONT_NOTIFY_FULLY_OR_PARTIALLY_MUTED_ISSUES" &&
      !workflow.enrichments_enabled &&
      one(one(workflow.issues_filter).predicate).attribute == "labels.policyIds" &&
      one(one(workflow.issues_filter).predicate).operator == "EXACTLY_MATCHES" &&
      toset(one(one(workflow.issues_filter).predicate).values) == toset([key == "dlq" ? "101" : "102"]) &&
      one(workflow.destination).channel_id == (key == "dlq" ? "00000000-0000-4000-8000-000000000201" : "00000000-0000-4000-8000-000000000202") &&
      toset(one(workflow.destination).notification_triggers) == toset(["ACTIVATED", "CLOSED"])
    ])
    error_message = "New workflows must route only their own policy to their own channel, respecting muting and the approved events."
  }

  assert {
    condition     = alltrue([for policy in values(newrelic_alert_policy.messaging) : policy.incident_preference == "PER_CONDITION_AND_TARGET"])
    error_message = "Each queue or service/operation facet must remain a separate target."
  }
}
