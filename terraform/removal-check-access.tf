resource "aws_eks_access_entry" "removal_check" {
  cluster_name  = aws_eks_cluster.main.name
  principal_arn = "arn:aws:iam::${data.aws_caller_identity.current.account_id}:role/mecanica/pipelines/${local.name_prefix}-removal-check-github"
  type          = "STANDARD"
}

resource "aws_eks_access_policy_association" "removal_check" {
  cluster_name  = aws_eks_access_entry.removal_check.cluster_name
  principal_arn = aws_eks_access_entry.removal_check.principal_arn
  policy_arn    = "arn:aws:eks::aws:cluster-access-policy/AmazonEKSViewPolicy"
  access_scope {
    type       = "namespace"
    namespaces = ["atendimento", "os", "catalogo-estoque", "pagamento", "compositor", "default", "database-init"]
  }
}
