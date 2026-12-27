locals {
  configuration = merge({
    "rest-api-id"         = aws_api_gateway_rest_api.gateway.id
    "vpc-link-id"         = aws_apigatewayv2_vpc_link.api.id
    "stage-name"          = aws_api_gateway_stage.gateway.stage_name
    "endpoint"            = aws_api_gateway_stage.gateway.invoke_url
    "auth-openapi-key"    = "contracts/auth/${var.auth_commit}/openapi.json"
    "auth-invocation-arn" = local.auth["invocation-arn"]
    }, local.phase4 ? {
    "public-openapi-keys" = jsonencode({ for component, commit in var.component_revisions : component => "contracts/${component}/${commit}/openapi.json" })
    } : {
    "api-openapi-key" = "contracts/api/${var.api_commit}/openapi.json"
  })
}
resource "aws_ssm_parameter" "configuration" {
  for_each = local.configuration
  name     = "/mecanica/${var.environment}/gateway/v2/${each.key}"
  type     = "String"
  value    = each.value
}
output "endpoint" {
  value = aws_api_gateway_stage.gateway.invoke_url
}
output "definition_sha256" {
  description = "Fingerprint das rotas e integracoes; a troca de versao por alias nao altera esta definicao."
  value       = sha256(jsonencode(local.definition))
}
output "configuration" {
  value = local.configuration
}
output "contract_revisions" {
  value = {
    api_commit  = var.api_commit
    auth_commit = var.auth_commit
    api_sha256  = lookup(local.api_contract_digests, "api", null)
    components = {
      for component, commit in var.component_revisions : component => {
        commit = commit
        sha256 = component == "auth" ? filesha256(var.auth_contract_file) : lookup(local.api_contract_digests, component, null)
      }
    }
    auth_sha256 = filesha256(var.auth_contract_file)
  }
}

output "readiness_expectations" {
  value = {
    schemaVersion      = 1
    environment        = var.environment
    componentRevisions = var.component_revisions
    gateway = {
      apiId        = aws_api_gateway_rest_api.gateway.id
      deploymentId = aws_api_gateway_deployment.gateway.id
      vpcLinkId    = aws_apigatewayv2_vpc_link.api.id
    }
  }
}
