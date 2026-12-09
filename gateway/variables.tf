variable "environment" {
  type = string
  validation {
    condition     = contains(["hom", "prd"], var.environment)
    error_message = "Use hom ou prd."
  }
}
variable "aws_region" {
  type    = string
  default = "us-east-1"
  validation {
    condition     = var.aws_region == "us-east-1"
    error_message = "O projeto utiliza us-east-1."
  }
}
variable "xray_tracing_enabled" {
  description = "Ativa o tracing nativo X-Ray no stage, independentemente do OpenTelemetry."
  type        = bool
  default     = false
}
variable "api_commit" {
  description = "SHA do contrato da API monolitica, quando usada."
  type        = string
  default     = ""
  validation {
    condition     = var.api_commit == "" ? length(var.component_revisions) > 0 : can(regex("^[0-9a-f]{40}$", var.api_commit))
    error_message = "Para a API monolitica, informe um SHA completo de 40 caracteres minusculos."
  }
}
variable "auth_commit" {
  description = "SHA completo do contrato de autenticacao implantado."
  type        = string
  validation {
    condition     = can(regex("^[0-9a-f]{40}$", var.auth_commit))
    error_message = "Informe um SHA completo de 40 caracteres minusculos."
  }
}
variable "api_contract_file" {
  description = "Caminho relativo ao diretorio gateway do contrato verificado."
  type        = string
}
variable "auth_contract_file" {
  description = "Caminho relativo ao diretorio gateway do contrato verificado."
  type        = string
}

variable "component_revisions" {
  description = "SHAs do mapa completo da Fase 4 ou do piloto de Hom. Vazio usa a API monolitica."
  type        = map(string)
  default     = {}
  validation {
    condition     = alltrue([for commit in values(var.component_revisions) : can(regex("^[0-9a-f]{40}$", commit))])
    error_message = "Cada revisao de componente deve ser um SHA completo de 40 caracteres minusculos."
  }
}

variable "component_contracts_directory" {
  description = "Diretorio dos contratos publicados, com um subdiretorio por componente."
  type        = string
  default     = ".inputs/public"
}
