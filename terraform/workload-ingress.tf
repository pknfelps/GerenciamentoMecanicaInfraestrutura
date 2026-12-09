locals {
  public_workloads = {
    for service, route in jsondecode(file("${path.module}/../config/public-routes.json")) :
    service => { listener = route.listenerPort, node = route.nodePort } if service != "auth"
  }
}

resource "aws_lb_target_group" "workload" {
  for_each           = local.public_workloads
  name               = "${local.name_prefix}-${each.key}"
  port               = each.value.node
  protocol           = "TCP"
  target_type        = "instance"
  vpc_id             = aws_vpc.main.id
  preserve_client_ip = false

  health_check {
    protocol = "HTTP"
    port     = tostring(each.value.node)
    path     = "/health/ready"
    matcher  = "200"
  }
}

resource "aws_lb_listener" "workload" {
  for_each          = local.public_workloads
  load_balancer_arn = aws_lb.api.arn
  port              = each.value.listener
  protocol          = "TCP"

  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.workload[each.key].arn
  }
}

resource "aws_security_group_rule" "workload_node_port_from_nlb" {
  for_each                 = local.public_workloads
  type                     = "ingress"
  from_port                = each.value.node
  to_port                  = each.value.node
  protocol                 = "tcp"
  security_group_id        = aws_security_group.workload_nodes.id
  source_security_group_id = aws_security_group.nlb.id
  description              = "${each.key}: NodePort reservado para o NLB"
}

resource "aws_autoscaling_attachment" "workload" {
  for_each               = aws_lb_target_group.workload
  autoscaling_group_name = aws_eks_node_group.main.resources[0].autoscaling_groups[0].name
  lb_target_group_arn    = each.value.arn
  depends_on             = [aws_lb_listener.workload, aws_security_group_rule.workload_node_port_from_nlb]
}

output "workload_ingress_nlb" {
  description = "Identidade do NLB para resolver os IPs permitidos pela NetworkPolicy."
  value = {
    arn_suffix     = aws_lb.api.arn_suffix
    security_group = aws_security_group.nlb.id
    vpc            = aws_vpc.main.id
    subnet_cidrs   = { for subnet in aws_subnet.workload : subnet.id => subnet.cidr_block }
  }
}
