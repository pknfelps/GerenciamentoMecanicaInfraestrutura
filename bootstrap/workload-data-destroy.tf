resource "aws_iam_role_policy" "workload_data_destroy" {
  for_each = { for key, workload in local.workload_deployments : key => workload
    if contains(["os", "catalogo-estoque", "pagamento"], workload.component)
  }
  name = "destroy-own-data"
  role = aws_iam_role.workload_deploy[each.key].name
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = concat([{
      Effect   = "Allow", Action = ["sqs:DeleteQueue", "sqs:GetQueueAttributes", "sqs:GetQueueUrl", "sqs:SetQueueAttributes", "sqs:ListQueueTags"]
      Resource = [for suffix in ["", "-dlq"] : "arn:aws:sqs:${var.aws_region}:${var.aws_account_id}:${var.project_name}-${each.value.environment}-${each.value.component}-inbox${suffix}"]
      }, {
      Effect   = "Allow", Action = ["s3:GetBucketLocation"]
      Resource = local.bucket_arns.state
      }, {
      Effect   = "Allow", Action = ["s3:ListBucket"]
      Resource = local.bucket_arns.state
      Condition = { StringEquals = { "s3:prefix" = [
        "${each.value.environment}/${each.value.component}/terraform.tfstate",
        "${each.value.environment}/${each.value.component}/terraform.tfstate.tflock",
        "${each.value.environment}/${each.value.component}/workspaces/"
      ] } }
      }, {
      Effect   = "Allow", Action = ["s3:GetObject", "s3:PutObject"]
      Resource = "${local.bucket_arns.state}/${each.value.environment}/${each.value.component}/terraform.tfstate"
      }, {
      Effect   = "Allow", Action = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
      Resource = "${local.bucket_arns.state}/${each.value.environment}/${each.value.component}/terraform.tfstate.tflock"
      }], each.value.component != "pagamento" ? [] : [{
      Effect   = "Allow", Action = ["dynamodb:DeleteTable", "dynamodb:DescribeTable", "dynamodb:ListTagsOfResource", "dynamodb:DescribeContinuousBackups", "dynamodb:DescribeTimeToLive"]
      Resource = "arn:aws:dynamodb:${var.aws_region}:${var.aws_account_id}:table/${var.project_name}-${each.value.environment}-pagamento-*"
    }])
  })
}
