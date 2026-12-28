locals {
  # Checkpoints mudam ao longo da operacao; os demais artefatos seguem imutaveis.
  operation_checkpoint_arns = [for environment in local.environments :
    "${local.bucket_arns.artifacts}/operations/${environment}/*.json"
  ]

  operation_checkpoint_write_guards = [
    {
      Sid       = "RequireConditionalOperationCheckpointWrites"
      Effect    = "Deny"
      Principal = "*"
      Action    = "s3:PutObject"
      Resource  = local.operation_checkpoint_arns
      Condition = {
        Null = { "s3:if-none-match" = "true", "s3:if-match" = "true" }
        Bool = { "s3:ObjectCreationOperation" = "true" }
      }
    },
    {
      Sid       = "RejectWildcardOperationCheckpointETag"
      Effect    = "Deny"
      Principal = "*"
      Action    = "s3:PutObject"
      Resource  = local.operation_checkpoint_arns
      Condition = {
        StringEquals = { "s3:if-match" = "*" }
        Bool         = { "s3:ObjectCreationOperation" = "true" }
      }
    },
    {
      Sid       = "RejectNonWildcardOperationCheckpointCreation"
      Effect    = "Deny"
      Principal = "*"
      Action    = "s3:PutObject"
      Resource  = local.operation_checkpoint_arns
      Condition = {
        Null            = { "s3:if-none-match" = "false" }
        StringNotEquals = { "s3:if-none-match" = "*" }
        Bool            = { "s3:ObjectCreationOperation" = "true" }
      }
    }
  ]
}
