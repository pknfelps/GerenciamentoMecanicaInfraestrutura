# Entire provider is mocked. No New Relic API calls or persistent state.
mock_provider "newrelic" {}

variables {
  new_relic_account_id  = 42
  new_relic_alert_email = "validation@example.invalid"
}

run "render_existing_dashboard_resources" {
  command = plan

  assert {
    condition = alltrue([
      for dashboard in [newrelic_one_dashboard_json.operations, newrelic_one_dashboard_json.orders, newrelic_one_dashboard_json.integrations] :
      jsondecode(dashboard.json).permissions == "PUBLIC_READ_ONLY"
    ])
    error_message = "Preserve the permissions of all three persistent dashboards."
  }

  assert {
    condition = alltrue(flatten([
      for dashboard in [newrelic_one_dashboard_json.operations, newrelic_one_dashboard_json.orders, newrelic_one_dashboard_json.integrations] : [
        for page in jsondecode(dashboard.json).pages : [
          for widget in page.widgets : [for query in try(widget.rawConfiguration.nrqlQueries, []) : query.accountId == 42]
        ]
      ]
    ]))
    error_message = "Every real templatefile must bind the supplied account to every query."
  }

  assert {
    condition = alltrue([
      for dashboard in [newrelic_one_dashboard_json.operations, newrelic_one_dashboard_json.orders, newrelic_one_dashboard_json.integrations] :
      one([for variable in jsondecode(dashboard.json).variables : variable if variable.name == "environment"]).isMultiSelection == false
    ])
    error_message = "Keep the environment selector single-valued."
  }

  assert {
    condition     = contains([for page in jsondecode(newrelic_one_dashboard_json.orders.json).pages : page.name], "Espera de orçamento")
    error_message = "The orders dashboard must include the versioned quote-wait page."
  }

  assert {
    condition     = contains([for page in jsondecode(newrelic_one_dashboard_json.integrations.json).pages : page.name], "Mensageria")
    error_message = "The integrations dashboard must include messaging."
  }
}
