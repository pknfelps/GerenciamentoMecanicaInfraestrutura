resource "aws_eks_access_entry" "readiness_check" {
  cluster_name  = aws_eks_cluster.main.name
  principal_arn = "arn:aws:iam::${data.aws_caller_identity.current.account_id}:role/mecanica/pipelines/${local.name_prefix}-readiness-check-github"
  type          = "STANDARD"
}

resource "aws_eks_access_policy_association" "readiness_check" {
  cluster_name  = aws_eks_access_entry.readiness_check.cluster_name
  principal_arn = aws_eks_access_entry.readiness_check.principal_arn
  policy_arn    = "arn:aws:eks::aws:cluster-access-policy/AmazonEKSViewPolicy"
  access_scope {
    type       = "namespace"
    namespaces = ["atendimento", "os", "catalogo-estoque", "pagamento", "compositor", "observability", "default", "database-init", "smtp4dev"]
  }
}
