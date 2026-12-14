mock_provider "aws" {
  override_during = plan

  mock_resource "aws_api_gateway_rest_api" {
    defaults = { execution_arn = "arn:aws:execute-api:us-east-1:121754142617:mockapi" }
  }
}

variables {
  environment        = "hom"
  api_commit         = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
  auth_commit        = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
  api_contract_file  = "tests/fixtures/authorizer-api.json"
  auth_contract_file = "tests/fixtures/authorizer-auth.json"
}

override_data {
  target = data.aws_ssm_parameter.base["vpc-id"]
  values = {
    value = "vpc-b001"
  }
}

override_data {
  target = data.aws_ssm_parameter.base["workload-subnet-ids"]
  values = {
    value = "[\"subnet-a001\",\"subnet-a002\"]"
  }
}

override_data {
  target = data.aws_ssm_parameter.base["gateway-security-group-id"]
  values = {
    value = "sg-a001"
  }
}

override_data {
  target = data.aws_ssm_parameter.base["nlb-arn"]
  values = {
    value = "arn:aws:elasticloadbalancing:us-east-1:121754142617:loadbalancer/net/mecanica-hom-api/0123456789abcdef"
  }
}

override_data {
  target = data.aws_ssm_parameter.base["nlb-security-group-id"]
  values = {
    value = "sg-a002"
  }
}

override_data {
  target = data.aws_ssm_parameter.base["nlb-listener-port"]
  values = {
    value = "80"
  }
}

override_data {
  target = data.aws_ssm_parameter.base["nlb-listener-protocol"]
  values = {
    value = "TCP"
  }
}

override_data {
  target = data.aws_ssm_parameter.base["api-integration-uri"]
  values = {
    value = "http://mecanica-hom-api.example.test:80"
  }
}

override_data {
  target = data.aws_ssm_parameter.auth["function-name"]
  values = {
    value = "mecanica-hom-auth"
  }
}

override_data {
  target = data.aws_ssm_parameter.auth["function-version"]
  values = {
    value = "7"
  }
}

override_data {
  target = data.aws_ssm_parameter.auth["invocation-arn"]
  values = {
    value = "arn:aws:lambda:us-east-1:121754142617:function:mecanica-hom-auth:live"
  }
}

override_data {
  target = data.aws_ssm_parameter.auth["openapi-key"]
  values = {
    value = "contracts/auth/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/openapi.json"
  }
}

override_data {
  target = data.aws_ssm_parameter.auth["auth-contracts-version"]
  values = {
    value = "1.0.0"
  }
}

override_data {
  target = data.aws_ssm_parameter.auth["authorizer-arn"]
  values = {
    value = "arn:aws:lambda:us-east-1:121754142617:function:mecanica-hom-jwt-authorizer:live"
  }
}

override_data {
  target = data.aws_subnet.workload["subnet-a001"]
  values = {
    availability_zone       = "us-east-1a"
    vpc_id                  = "vpc-b001"
    map_public_ip_on_launch = false
  }
}

override_data {
  target = data.aws_subnet.workload["subnet-a002"]
  values = {
    availability_zone       = "us-east-1b"
    vpc_id                  = "vpc-b001"
    map_public_ip_on_launch = false
  }
}

override_data {
  target = data.aws_security_group.gateway
  values = {
    id     = "sg-a001"
    vpc_id = "vpc-b001"
    name   = "mecanica-hom-gateway"
  }
}

override_data {
  target = data.aws_security_group.nlb
  values = {
    id     = "sg-a002"
    vpc_id = "vpc-b001"
    name   = "mecanica-hom-api"
  }
}

override_data {
  target = data.aws_lb.api
  values = {
    arn                = "arn:aws:elasticloadbalancing:us-east-1:121754142617:loadbalancer/net/mecanica-hom-api/0123456789abcdef"
    internal           = true
    load_balancer_type = "network"
    name               = "mecanica-hom-api"
    vpc_id             = "vpc-b001"
    security_groups    = ["sg-a002"]
    dns_name           = "mecanica-hom-api.example.test"
  }
}

override_data {
  target = data.aws_lb_listener.api[0]
  values = {
    protocol = "TCP"
  }
}

run "protected_methods_use_the_live_alias" {
  command = plan

  assert {
    condition = alltrue([
      for path, methods in local.auth_paths : alltrue([
        for method, operation in methods :
        endswith(operation["x-amazon-apigateway-integration"].uri, "/functions/arn:aws:lambda:us-east-1:121754142617:function:mecanica-hom-auth:live/invocations")
      ])
    ]) && alltrue([for permission in aws_lambda_permission.auth : permission.qualifier == "live"])
    error_message = "Todas as rotas e permissoes de Auth devem usar o alias live."
  }

  assert {
    condition = (
      jsonencode(local.definition.paths["/Orders/{path2}/status"].get.security) == jsonencode([{ JwtAuthorizer = [] }]) &&
      alltrue([for method in ["get", "post", "patch", "delete"] :
        jsonencode(local.definition.paths["/Users"][method].security) == jsonencode([{ JwtAuthorizer = [] }])
      ])
    )
    error_message = "Todos os métodos protegidos devem usar a Authorizer JWT."
  }

  assert {
    condition = (
      length(local.definition.paths["/Authentication"].post.security) == 0 &&
      length(local.definition.paths["/customers/auth/request-code"].post.security) == 0 &&
      length(local.definition.paths["/customers/auth/verify-code"].post.security) == 0 &&
      length(local.definition.paths["/webhooks/mercado-pago"].post.security) == 0 &&
      !contains(keys(local.definition.paths), "/health/live")
    )
    error_message = "As entradas públicas e a exclusão da rota de saúde devem seguir os contratos."
  }

  assert {
    condition = (
      jsonencode(local.definition.paths["/Orders/{path2}/status"].get["x-amazon-apigateway-integration"].requestParameters) == jsonencode({
        "integration.request.path.id"                     = "method.request.path.path2"
        "integration.request.header.X-Mecanica-User-Id"   = "context.authorizer.userId"
        "integration.request.header.X-Mecanica-User-Role" = "context.authorizer.role"
      }) &&
      length(local.definition.paths["/webhooks/mercado-pago"].post["x-amazon-apigateway-integration"].requestParameters) == 0 &&
      !can(local.definition.paths["/Users"].get["x-amazon-apigateway-integration"].requestParameters)
    )
    error_message = "Apenas a integração HTTP protegida deve mapear a identidade da Authorizer, preservando o parâmetro de rota."
  }

  assert {
    condition = (
      local.definition.components.securitySchemes.JwtAuthorizer.name == "Authorization" &&
      local.definition.components.securitySchemes.JwtAuthorizer["x-amazon-apigateway-authorizer"].type == "token" &&
      local.definition.components.securitySchemes.JwtAuthorizer["x-amazon-apigateway-authorizer"].authorizerResultTtlInSeconds == 0 &&
      endswith(local.definition.components.securitySchemes.JwtAuthorizer["x-amazon-apigateway-authorizer"].authorizerUri,
      "/functions/arn:aws:lambda:us-east-1:121754142617:function:mecanica-hom-jwt-authorizer:live/invocations") &&
      aws_lambda_permission.authorizer.qualifier == "live" &&
      aws_lambda_permission.authorizer.source_arn == "arn:aws:execute-api:us-east-1:121754142617:mockapi/authorizers/*"
    )
    error_message = "O Gateway deve invocar somente o alias live da Authorizer para autenticar cada chamada."
  }
}

run "reject_numeric_authorizer_version" {
  command = plan

  override_data {
    target = data.aws_ssm_parameter.auth["authorizer-arn"]
    values = { value = "arn:aws:lambda:us-east-1:121754142617:function:mecanica-hom-jwt-authorizer:7" }
  }

  expect_failures = [aws_api_gateway_rest_api.gateway]
}

run "new_auth_version_preserves_gateway_definition" {
  command = plan
  override_data {
    target = data.aws_ssm_parameter.auth["function-version"]
    values = { value = "8" }
  }
  assert {
    condition = (
      output.definition_sha256 == run.protected_methods_use_the_live_alias.definition_sha256 &&
      alltrue([for permission in aws_lambda_permission.auth : permission.qualifier == "live"])
    )
    error_message = "Uma nova versao por alias nao pode mudar as rotas, integracoes ou qualificadores do Gateway."
  }
}

run "reject_numeric_auth_version" {
  command = plan
  override_data {
    target = data.aws_ssm_parameter.auth["invocation-arn"]
    values = { value = "arn:aws:lambda:us-east-1:121754142617:function:mecanica-hom-auth:7" }
  }
  expect_failures = [aws_api_gateway_rest_api.gateway]
}
