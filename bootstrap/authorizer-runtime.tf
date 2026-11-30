resource "aws_iam_role" "jwt_authorizer_runtime" {
  for_each = local.environments
  name     = "${var.project_name}-${each.key}-jwt-authorizer-runtime"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "lambda.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
  tags = { Environment = each.key, Component = "auth" }
}

resource "aws_iam_role_policy" "jwt_authorizer_runtime" {
  for_each = local.environments
  name     = "read-environment-jwt-and-write-logs"
  role     = aws_iam_role.jwt_authorizer_runtime[each.key].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "ReadJwtParameters"
        Effect = "Allow"
        Action = "ssm:GetParameters"
        Resource = [
          for field in ["jwt-secret-arn", "jwt-issuer", "jwt-audience"] :
          "arn:aws:ssm:${var.aws_region}:${var.aws_account_id}:parameter/mecanica/${each.key}/base/v2/${field}"
        ]
      },
      {
        Sid       = "ReadCurrentJwtSecret"
        Effect    = "Allow"
        Action    = "secretsmanager:GetSecretValue"
        Resource  = "arn:aws:secretsmanager:${var.aws_region}:${var.aws_account_id}:secret:/mecanica/${each.key}/base/jwt-??????"
        Condition = { StringEquals = { "secretsmanager:VersionStage" = "AWSCURRENT" } }
      },
      {
        Sid      = "WriteAuthorizerLogs"
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = "arn:aws:logs:${var.aws_region}:${var.aws_account_id}:log-group:/aws/lambda/${var.project_name}-${each.key}-jwt-authorizer:*"
      }
    ]
  })
}
