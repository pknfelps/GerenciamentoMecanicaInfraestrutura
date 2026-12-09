resource "aws_apigatewayv2_vpc_link" "api" {
  name               = "${local.name_prefix}-gateway"
  subnet_ids         = local.subnet_ids
  security_group_ids = [data.aws_security_group.gateway.id]

  lifecycle {
    precondition {
      condition = (
        length(local.subnet_ids) == 2 &&
        length(distinct([for subnet in data.aws_subnet.workload : subnet.availability_zone])) == 2 &&
        alltrue([for subnet in data.aws_subnet.workload : subnet.vpc_id == local.base["vpc-id"] && !subnet.map_public_ip_on_launch]) &&
        data.aws_security_group.gateway.vpc_id == local.base["vpc-id"] &&
        data.aws_security_group.gateway.name == "${local.name_prefix}-gateway"
      )
      error_message = "O VPC Link exige duas subnets privadas em AZs distintas e o SG reservado da VPC do ambiente."
    }
  }
}

resource "aws_api_gateway_rest_api" "gateway" {
  name              = "${local.name_prefix}-gateway"
  body              = jsonencode(local.definition)
  put_rest_api_mode = "overwrite"
  fail_on_warnings  = true
  endpoint_configuration {
    types = ["REGIONAL"]
  }

  # Keep the VPC Link alive until the REST API and its integrations have been removed.
  depends_on = [aws_apigatewayv2_vpc_link.api]

  lifecycle {
    precondition {
      condition = (
        alltrue([for contract in local.api_contracts : startswith(contract.openapi, "3.0.")]) &&
        startswith(local.auth_contract.openapi, "3.0.") &&
        local.auth_contract.info.version == "2.1.0" &&
        local.auth["auth-contracts-version"] == "1.0.0" &&
        local.auth["openapi-key"] == "contracts/auth/${var.auth_commit}/openapi.json" &&
        local.auth["function-name"] == "${local.name_prefix}-auth" &&
        can(regex("^[1-9][0-9]*$", local.auth_version)) &&
        local.auth["invocation-arn"] == "arn:aws:lambda:${var.aws_region}:121754142617:function:${local.name_prefix}-auth:${local.auth_version}" &&
        local.auth["authorizer-arn"] == "arn:aws:lambda:${var.aws_region}:121754142617:function:${local.name_prefix}-jwt-authorizer:live"
      )
      error_message = "Contratos OpenAPI, versao da AuthFunction e alias live da Authorizer devem corresponder ao ambiente e commit selecionados."
    }
    precondition {
      condition = (
        length(local.api_operations) > 0 &&
        length(distinct([for route in local.api_operations : route.key])) == length(local.api_operations) &&
        alltrue([for route in local.api_operations :
          !contains(local.auth_owned_paths, lower(route.backend_path)) &&
          !strcontains(route.backend_path, "{proxy+") &&
          contains(local.phase4 ? ["[]", "[{}]", local.bearer_security] : ["[]", local.bearer_security], route.security)
        ]) &&
        toset(keys(local.auth_contract.paths)) == toset([for route in values(local.auth_routes) : route.path]) &&
        toset([for route in local.auth_operations : route.key]) == toset(keys(local.auth_routes_by_operation)) &&
        alltrue([for route in local.auth_operations :
          jsonencode(try(route.operation.security, null)) == (
            try(local.auth_routes_by_operation[route.key].bearer, false) ? jsonencode([{ Bearer = [] }]) : jsonencode([])
          )
        ]) &&
        try(local.auth_contract.components.securitySchemes.Bearer.type == "http" && local.auth_contract.components.securitySchemes.Bearer.scheme == "bearer", false)
      )
      error_message = "A API deve declarar metodos explicitos com seguranca publica ou Bearer. Auth deve declarar as sete operacoes com o casing e a seguranca aprovados."
    }
    precondition {
      condition = !local.phase4 ? true : (
        (
          toset(keys(var.component_revisions)) == toset(keys(local.route_map)) ||
          (var.environment == "hom" && toset(keys(var.component_revisions)) == local.pilot_components)
        ) &&
        try(var.component_revisions.auth == var.auth_commit, false) &&
        alltrue([for component, contract in local.api_contracts :
          toset([for route in local.api_operations : "${upper(route.method)} ${route.backend_path}" if route.component == component]) ==
          toset(keys(local.route_map[component].routes)) &&
          alltrue([for route in local.api_operations :
            try(length(local.route_map[component].routes["${upper(route.method)} ${route.backend_path}"]) > 0, false) ==
            (route.security == local.bearer_security) if route.component == component
          ])
        ]) &&
        alltrue([for operation, roles in local.route_map.auth.routes :
          try(local.auth_routes_by_operation[operation].bearer, null) == (length(roles) > 0)
        ]) &&
        length(local.route_map.auth.routes) == length(local.auth_routes)
      )
      error_message = "Selecione as revisoes do mapa completo ou, em Hom, as do piloto. Use somente as operacoes e a seguranca declaradas no mapa."
    }
    precondition {
      condition = (
        data.aws_lb.api.internal &&
        data.aws_lb.api.load_balancer_type == "network" &&
        data.aws_lb.api.name == "${local.name_prefix}-api" &&
        data.aws_lb.api.vpc_id == local.base["vpc-id"] &&
        data.aws_security_group.nlb.vpc_id == local.base["vpc-id"] &&
        contains(data.aws_lb.api.security_groups, data.aws_security_group.nlb.id) &&
        (local.phase4 ? alltrue([for listener in data.aws_lb_listener.services : listener.protocol == "TCP"]) : (
          data.aws_lb_listener.api[0].protocol == "TCP" &&
          local.base["nlb-listener-port"] == "80" &&
          local.base["nlb-listener-protocol"] == "TCP" &&
          local.base["api-integration-uri"] == "http://${data.aws_lb.api.dns_name}:80"
        ))
      )
      error_message = "Use o NLB interno do ambiente com os listeners TCP do mapa de rotas."
    }
  }
}

moved {
  from = aws_lambda_permission.customer_auth["request-code"]
  to   = aws_lambda_permission.auth["request-code"]
}

moved {
  from = aws_lambda_permission.customer_auth["verify-code"]
  to   = aws_lambda_permission.auth["verify-code"]
}

resource "aws_lambda_permission" "auth" {
  for_each            = local.auth_routes
  statement_id_prefix = "gateway-${each.key}-"
  action              = "lambda:InvokeFunction"
  function_name       = local.auth["function-name"]
  qualifier           = local.auth_version
  principal           = "apigateway.amazonaws.com"
  source_account      = "121754142617"
  source_arn          = "${aws_api_gateway_rest_api.gateway.execution_arn}/${var.environment}/${each.value.method}${each.value.path}"
  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_lambda_permission" "authorizer" {
  statement_id_prefix = "gateway-authorizer-"
  action              = "lambda:InvokeFunction"
  function_name       = "${local.name_prefix}-jwt-authorizer"
  qualifier           = "live"
  principal           = "apigateway.amazonaws.com"
  source_account      = "121754142617"
  source_arn          = "${aws_api_gateway_rest_api.gateway.execution_arn}/authorizers/*"
}

resource "aws_api_gateway_deployment" "gateway" {
  rest_api_id = aws_api_gateway_rest_api.gateway.id
  triggers = {
    configuration = sha256(jsonencode({
      definition  = local.definition
      vpc_link_id = aws_apigatewayv2_vpc_link.api.id
      # Preserve the deployment fingerprint for the monolith.
      api_sha256  = local.phase4 ? jsonencode(local.api_contract_digests) : local.api_contract_digests.api
      auth_sha256 = filesha256(var.auth_contract_file)
    }))
  }
  depends_on = [aws_lambda_permission.auth, aws_lambda_permission.authorizer]
  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_cloudwatch_log_group" "access" {
  name              = "/aws/apigateway/${local.name_prefix}-gateway"
  retention_in_days = 7
}

resource "aws_api_gateway_stage" "gateway" {
  rest_api_id           = aws_api_gateway_rest_api.gateway.id
  deployment_id         = aws_api_gateway_deployment.gateway.id
  stage_name            = var.environment
  variables             = { vpcLinkId = aws_apigatewayv2_vpc_link.api.id }
  cache_cluster_enabled = false
  xray_tracing_enabled  = var.xray_tracing_enabled
  access_log_settings {
    destination_arn = aws_cloudwatch_log_group.access.arn
    format = jsonencode({
      requestId         = "$context.requestId"
      extendedRequestId = "$context.extendedRequestId"
      xrayTraceId       = "$context.xrayTraceId"
      method            = "$context.httpMethod"
      route             = "$context.resourcePath"
      status            = "$context.status"
      durationMs        = "$context.responseLatency"
      integrationMs     = "$context.integrationLatency"
      responseLength    = "$context.responseLength"
    })
  }
}

resource "aws_api_gateway_method_settings" "gateway" {
  rest_api_id = aws_api_gateway_rest_api.gateway.id
  stage_name  = aws_api_gateway_stage.gateway.stage_name
  method_path = "*/*"
  settings {
    logging_level      = "OFF"
    data_trace_enabled = false
    metrics_enabled    = false
    caching_enabled    = false
  }
}
