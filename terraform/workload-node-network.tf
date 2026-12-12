# The default EKS cluster SG admits traffic from its own members. Using a separate
# group for nodes lets NodePort rules narrow ingress to the NLB.
resource "aws_security_group" "workload_nodes" {
  name        = "${local.cluster_name}-workload-nodes"
  description = "Rede dos nos EKS com NodePorts reservados para o NLB"
  vpc_id      = aws_vpc.main.id
  tags        = { Name = "${local.cluster_name}-workload-nodes" }
}

resource "aws_security_group_rule" "node_egress" {
  type              = "egress"
  from_port         = 0
  to_port           = 0
  protocol          = "-1"
  cidr_blocks       = ["0.0.0.0/0"]
  security_group_id = aws_security_group.workload_nodes.id
}

resource "aws_security_group_rule" "cluster_api_from_nodes" {
  type                     = "ingress"
  from_port                = 443
  to_port                  = 443
  protocol                 = "tcp"
  security_group_id        = aws_eks_cluster.main.vpc_config[0].cluster_security_group_id
  source_security_group_id = aws_security_group.workload_nodes.id
  description              = "Nos acessam o endpoint privado do cluster"
}

resource "aws_security_group_rule" "node_https_from_control_plane" {
  # The EKS Metrics Server add-on serves its aggregated API on 10251.
  for_each                 = toset(["443", "10250", "10251"])
  type                     = "ingress"
  from_port                = tonumber(each.key)
  to_port                  = tonumber(each.key)
  protocol                 = "tcp"
  security_group_id        = aws_security_group.workload_nodes.id
  source_security_group_id = aws_eks_cluster.main.vpc_config[0].cluster_security_group_id
  description              = "Control plane acessa kubelet e HTTPS Kubernetes"
}

resource "aws_security_group_rule" "node_internal_tcp" {
  # DNS, API legada, SMTP4dev, OTLP, HTTPS interno das APIs e coleta do kubelet.
  for_each          = toset(["53", "8080", "2525", "4318", "8443", "10250"])
  type              = "ingress"
  from_port         = tonumber(each.key)
  to_port           = tonumber(each.key)
  protocol          = "tcp"
  security_group_id = aws_security_group.workload_nodes.id
  self              = true
}

resource "aws_security_group_rule" "node_internal_dns" {
  type              = "ingress"
  from_port         = 53
  to_port           = 53
  protocol          = "udp"
  security_group_id = aws_security_group.workload_nodes.id
  self              = true
}

resource "aws_launch_template" "workload_nodes" {
  name                   = "${local.cluster_name}-workload-nodes"
  vpc_security_group_ids = [aws_security_group.workload_nodes.id]
  tags                   = { Name = "${local.cluster_name}-workload-nodes" }
}
