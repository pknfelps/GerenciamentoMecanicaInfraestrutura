mock_provider "aws" {
  override_during = plan

  mock_data "aws_availability_zones" {
    defaults = { names = ["us-east-1a", "us-east-1b"] }
  }

  mock_data "aws_caller_identity" {
    defaults = { account_id = "123456789012" }
  }

  mock_data "aws_iam_user" {
    defaults = { arn = "arn:aws:iam::123456789012:user/mecanica" }
  }

  mock_data "aws_secretsmanager_secret" {
    defaults = { arn = "arn:aws:secretsmanager:us-east-1:123456789012:secret:local/newrelic-abcdef" }
  }

  mock_resource "aws_eks_node_group" {
    defaults = { resources = [{ autoscaling_groups = [{ name = "mecanica-hom-eks-nodes" }] }] }
  }

  mock_resource "aws_eks_cluster" {
    defaults = { arn = "arn:aws:eks:us-east-1:123456789012:cluster/mecanica-hom-eks" }
  }

  mock_resource "aws_secretsmanager_secret" {
    defaults = { arn = "arn:aws:secretsmanager:us-east-1:123456789012:secret:/mecanica/hom/base/jwt-abcdef" }
  }
}

variables {
  environment        = "hom"
  kubernetes_version = "1.36"
  vpc_cidr           = "10.0.0.0/16"
}

run "workload_namespace_access" {
  command = plan

  assert {
    condition = toset(keys(aws_eks_access_policy_association.workload_deploy)) == toset([
      "atendimento", "os", "catalogo-estoque", "pagamento", "compositor",
      ]) && alltrue([
      for namespace, association in aws_eks_access_policy_association.workload_deploy :
      association.cluster_name == "mecanica-hom-eks"
      && association.principal_arn == "arn:aws:iam::123456789012:role/mecanica/pipelines/mecanica-hom-${namespace}-github"
      && association.policy_arn == "arn:aws:eks::aws:cluster-access-policy/AmazonEKSEditPolicy"
      && one(association.access_scope).type == "namespace"
      && one(one(association.access_scope).namespaces) == namespace
    ])
    error_message = "Cada workload deve editar somente o próprio namespace com sua role de deploy."
  }

  assert {
    condition = alltrue([
      for entry in aws_eks_access_entry.workload_deploy :
      entry.type == "STANDARD"
    ])
    error_message = "As cinco entradas EKS das roles de deploy devem usar o tipo STANDARD."
  }

  assert {
    condition = (
      aws_eks_pod_identity_association.compositor.namespace == "compositor"
      && aws_eks_pod_identity_association.compositor.service_account == "compositor"
      && aws_iam_role.compositor_runtime.name == "mecanica-hom-compositor-runtime"
      && jsondecode(aws_iam_role.compositor_runtime.assume_role_policy).Statement[0].Condition.StringEquals == {
        "aws:RequestTag/eks-cluster-arn"            = aws_eks_cluster.main.arn
        "aws:RequestTag/kubernetes-namespace"       = "compositor"
        "aws:RequestTag/kubernetes-service-account" = "compositor"
      }
      && jsondecode(aws_iam_role_policy.compositor_jwt.policy).Statement == [{
        Effect   = "Allow"
        Action   = ["secretsmanager:GetSecretValue"]
        Resource = aws_secretsmanager_secret.jwt.arn
      }]
    )
    error_message = "A identidade de runtime do Compositor deve usar somente o Secret JWT do ambiente."
  }
}
