locals {
  phase4    = length(var.component_revisions) > 0
  route_map = jsondecode(file("${path.module}/../config/public-routes.json"))
  pilot_components = toset([
    for component, entry in local.route_map : component if try(entry.homPilot, false)
  ])
  listener_ports = {
    for component, entry in local.route_map :
    component => entry.listenerPort if component != "auth" && contains(keys(var.component_revisions), component)
  }
  api_contract_files = local.phase4 ? {
    for component in keys(local.listener_ports) : component => "${var.component_contracts_directory}/${component}/openapi.json"
  } : { api = var.api_contract_file }
  api_contracts        = { for component, source in local.api_contract_files : component => jsondecode(file(source)) }
  api_contract_digests = { for component, source in local.api_contract_files : component => filesha256(source) }
  auth_contract        = jsondecode(file(var.auth_contract_file))
  bearer_security      = jsonencode([{ Bearer = [] }])
  http_methods         = toset(["get", "post", "put", "patch", "delete", "head", "options"])
  private_paths        = toset(["/health/live", "/health/startup", "/health/ready"])

  gateway_identity_headers = {
    "integration.request.header.X-Mecanica-User-Id"   = "context.authorizer.userId"
    "integration.request.header.X-Mecanica-User-Role" = "context.authorizer.role"
  }

  auth_routes = {
    request-code = { method = "POST", path = "/customers/auth/request-code", bearer = false }
    verify-code  = { method = "POST", path = "/customers/auth/verify-code", bearer = false }
    login        = { method = "POST", path = "/Authentication", bearer = false }
    create-user  = { method = "POST", path = "/Users", bearer = true }
    get-user     = { method = "GET", path = "/Users", bearer = true }
    update-user  = { method = "PATCH", path = "/Users", bearer = true }
    delete-user  = { method = "DELETE", path = "/Users", bearer = true }
  }
  auth_routes_by_operation = {
    for route in values(local.auth_routes) : "${route.method} ${route.path}" => route
  }
  auth_owned_paths = toset([for route in values(local.auth_routes) : lower(route.path)])

  # REST API allows only one variable child per parent. Share the gateway path
  # across methods and keep each backend's original parameter name in the mapping.
  api_gateway_paths = {
    for path in toset(flatten([for contract in local.api_contracts : keys(contract.paths)])) : path => join("/", [
      for index, segment in split("/", path) :
      can(regex("^\\{[^{}]+\\}$", segment)) ? "{path${index}}" : segment
    ])
  }

  api_operations = flatten([
    for component, contract in local.api_contracts : [
      for path, item in contract.paths : [
        for method, operation in item : {
          key          = "${upper(method)} ${local.api_gateway_paths[path]}"
          path         = local.api_gateway_paths[path]
          backend_path = path
          method       = method
          operation    = operation
          component    = component
          security     = jsonencode(try(operation.security, contract.security, local.phase4 ? [] : null))
          # Path declarations are sufficient for proxy routing; query/header/body pass through.
          parameters = [for index, segment in split("/", path) : {
            name         = "path${index}"
            backend_name = substr(segment, 1, length(segment) - 2)
            in           = "path"
            required     = true
            schema       = { type = "string" }
          } if can(regex("^\\{[^{}]+\\}$", segment))]
        } if contains(local.http_methods, method) || (local.phase4 && method == "trace")
      ] if local.phase4 || !contains(local.private_paths, path)
    ]
  ])
  auth_operations = flatten([
    for path, item in local.auth_contract.paths : [
      for method, operation in item : {
        key       = "${upper(method)} ${path}"
        path      = path
        method    = method
        operation = operation
      } if contains(local.http_methods, method) || method == "trace"
    ]
  ])

  # This is an AWS routing definition, not a replacement for the published business contracts.
  api_paths = {
    for path in distinct([for route in local.api_operations : route.path]) : path => {
      for route in local.api_operations : route.method => {
        parameters = [for parameter in route.parameters : {
          name     = parameter.name
          in       = parameter.in
          required = parameter.required
          schema   = parameter.schema
        }]
        security = route.security == local.bearer_security ? [{ JwtAuthorizer = [] }] : []
        responses = { for status, response in route.operation.responses : status => {
          description = try(response.description, "Resposta do backend")
        } }
        "x-amazon-apigateway-integration" = {
          type       = "http_proxy"
          httpMethod = upper(route.method)
          uri = local.phase4 ? (
            "http://${data.aws_lb.api.dns_name}:${local.listener_ports[route.component]}${route.backend_path}"
          ) : "${local.base["api-integration-uri"]}${route.backend_path}"
          connectionType      = "VPC_LINK"
          connectionId        = "$${stageVariables.vpcLinkId}"
          integrationTarget   = local.base["nlb-arn"]
          passthroughBehavior = "when_no_match"
          timeoutInMillis     = 29000
          requestParameters = merge({
            for parameter in route.parameters :
            "integration.request.path.${parameter.backend_name}" => "method.request.path.${parameter.name}"
          }, route.security == local.bearer_security ? local.gateway_identity_headers : {})
        }
      } if route.path == path
    }
  }
  auth_paths = {
    for path in distinct([for route in local.auth_operations : route.path]) : path => {
      for route in local.auth_operations : route.method => {
        security = try(local.auth_routes_by_operation[route.key].bearer, false) ? [{ JwtAuthorizer = [] }] : []
        responses = { for status, response in route.operation.responses : status => {
          description = try(response.description, "Resposta da autenticacao")
        } }
        "x-amazon-apigateway-integration" = {
          type            = "aws_proxy"
          httpMethod      = "POST"
          uri             = "arn:aws:apigateway:${var.aws_region}:lambda:path/2015-03-31/functions/${local.auth["invocation-arn"]}/invocations"
          timeoutInMillis = 29000
        }
      } if route.path == path
    }
  }
  definition = {
    openapi = "3.0.1"
    info    = { title = "${local.name_prefix}-gateway", version = "1.0.0" }
    components = {
      securitySchemes = {
        JwtAuthorizer = {
          type                           = "apiKey"
          name                           = "Authorization"
          in                             = "header"
          "x-amazon-apigateway-authtype" = "custom"
          "x-amazon-apigateway-authorizer" = {
            type                         = "token"
            authorizerResultTtlInSeconds = 0
            authorizerUri                = "arn:aws:apigateway:${var.aws_region}:lambda:path/2015-03-31/functions/${local.auth["authorizer-arn"]}/invocations"
          }
        }
      }
    }
    paths = {
      for path in setunion(toset(keys(local.api_paths)), toset(keys(local.auth_paths))) :
      path => merge(try(local.api_paths[path], {}), try(local.auth_paths[path], {}))
    }
  }
}
