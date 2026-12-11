# Somente parâmetros públicos; secrets nunca pertencem a este arquivo.
environment = "hom"
# Criação e recriação usam access entries explícitas, sem acesso implícito do criador.
bootstrap_cluster_creator_admin_permissions = false
aws_region                                  = "us-east-1"
kubernetes_version                          = "1.36"
vpc_cidr                                    = "10.0.0.0/16"
node_instance_types                         = ["c7i-flex.large"]
node_capacity_type                          = "ON_DEMAND"
node_min_size                               = 1
node_desired_size                           = 1
node_max_size                               = 1
