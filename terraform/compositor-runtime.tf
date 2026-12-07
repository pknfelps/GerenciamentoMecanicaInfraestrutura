resource "aws_iam_role" "compositor_runtime" {
  name        = "${local.name_prefix}-compositor-runtime"
  description = "Compositor: leitura da chave JWT via EKS Pod Identity"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "pods.eks.amazonaws.com" }
      Action    = ["sts:AssumeRole", "sts:TagSession"]
      Condition = {
        StringEquals = {
          "aws:RequestTag/eks-cluster-arn"            = aws_eks_cluster.main.arn
          "aws:RequestTag/kubernetes-namespace"       = "compositor"
          "aws:RequestTag/kubernetes-service-account" = "compositor"
        }
      }
    }]
  })
}

resource "aws_iam_role_policy" "compositor_jwt" {
  name = "read-jwt"
  role = aws_iam_role.compositor_runtime.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["secretsmanager:GetSecretValue"]
      Resource = aws_secretsmanager_secret.jwt.arn
    }]
  })
}

resource "aws_eks_pod_identity_association" "compositor" {
  cluster_name    = aws_eks_cluster.main.name
  namespace       = "compositor"
  service_account = "compositor"
  role_arn        = aws_iam_role.compositor_runtime.arn
  depends_on      = [aws_eks_addon.pod_identity_agent, aws_iam_role_policy.compositor_jwt]
}
