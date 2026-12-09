locals {
  environment_lock_arns = {
    for environment in local.environments : environment => "${local.bucket_arns.artifacts}/locks/${environment}.json"
  }

  environment_lock_access = {
    for environment, arn in local.environment_lock_arns : environment => [
      {
        Sid      = "ReadEnvironmentLock"
        Effect   = "Allow"
        Action   = ["s3:GetObject"]
        Resource = [arn]
      },
      {
        Sid       = "AcquireEnvironmentLock"
        Effect    = "Allow"
        Action    = ["s3:PutObject"]
        Resource  = [arn]
        Condition = { StringEquals = { "s3:if-none-match" = "*" } }
      },
      {
        Sid      = "ReleaseEnvironmentLock"
        Effect   = "Allow"
        Action   = ["s3:DeleteObject"]
        Resource = [arn]
        Condition = {
          Null            = { "s3:if-match" = "false" }
          StringNotEquals = { "s3:if-match" = "*" }
        }
      }
    ]
  }

  environment_lock_delete_guards = [
    {
      Sid       = "RequireEnvironmentLockETag"
      Effect    = "Deny"
      Principal = "*"
      Action    = "s3:DeleteObject"
      Resource  = values(local.environment_lock_arns)
      Condition = { Null = { "s3:if-match" = "true" } }
    },
    {
      Sid       = "RejectWildcardEnvironmentLockETag"
      Effect    = "Deny"
      Principal = "*"
      Action    = "s3:DeleteObject"
      Resource  = values(local.environment_lock_arns)
      Condition = { StringEquals = { "s3:if-match" = "*" } }
    },
    {
      Sid       = "ProtectEnvironmentLockVersions"
      Effect    = "Deny"
      Principal = "*"
      Action    = "s3:DeleteObjectVersion"
      Resource  = values(local.environment_lock_arns)
    },
  ]
}
