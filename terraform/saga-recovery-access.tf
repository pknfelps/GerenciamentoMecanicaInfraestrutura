resource "aws_eks_access_entry" "saga_recovery" {
  cluster_name      = aws_eks_cluster.main.name
  principal_arn     = "arn:aws:iam::121754142617:role/mecanica/pipelines/${local.name_prefix}-saga-recovery-github"
  kubernetes_groups = ["mecanica:saga-recovery"]
  type              = "STANDARD"
}
