locals {
  workload_namespaces = toset(["atendimento", "os", "catalogo-estoque", "pagamento", "compositor"])
}

resource "aws_eks_access_entry" "workload_deploy" {
  for_each      = local.workload_namespaces
  cluster_name  = aws_eks_cluster.main.name
  principal_arn = "arn:aws:iam::${data.aws_caller_identity.current.account_id}:role/mecanica/pipelines/${local.name_prefix}-${each.key}-github"
  type          = "STANDARD"
}

resource "aws_eks_access_policy_association" "workload_deploy" {
  for_each      = aws_eks_access_entry.workload_deploy
  cluster_name  = each.value.cluster_name
  principal_arn = each.value.principal_arn
  policy_arn    = "arn:aws:eks::aws:cluster-access-policy/AmazonEKSEditPolicy"

  access_scope {
    type       = "namespace"
    namespaces = [each.key]
  }
}
