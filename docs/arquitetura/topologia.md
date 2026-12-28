# Topologia e propriedade dos recursos — Fase 4

[Índice da arquitetura](README.md) · [Saga e fluxos de negócio](saga.md) · [REQ-09 no Notion](https://app.notion.com/p/40f90f7d0db681c99763ffe9a584acf2) · [REQ-09-16](https://app.notion.com/p/42490f7d0db681aeab7bf277b2a29b6c)

Esta visão descreve os recursos declarados nos repositórios e o desenho aprovado da Fase 4, conferidos em 15/12/2026. Cada ambiente é recriado com dados limpos. A documentação não representa um inventário AWS em execução nem comprova os aceites integrados: Hom foi desmontado e as verificações de rede, capacidade e descarte devem produzir evidência na próxima rodada provisionada.

## Ambientes e duração dos recursos

Conta AWS `121754142617`, região `us-east-1`. Os nomes de ambiente usam `mecanica-<ambiente>-`; namespaces e nomes internos de Service se repetem em clusters distintos.

| Fronteira | Hom | Prd | Proprietário e ciclo |
| --- | --- | --- | --- |
| Revisão operacional | `develop` | `main` | Cada repositório publica sua revisão; branch de documentação não é ref de deploy. |
| Rede e cluster | VPC `10.0.0.0/16`, EKS `mecanica-hom-eks` | VPC `10.1.0.0/16`, EKS `mecanica-prd-eks` | Infraestrutura; recriados por ambiente. |
| Capacidade declarada | Um nó `c7i-flex.large` | Um nó `t3.medium` | Infraestrutura; managed node group ON_DEMAND com mínimo/desejado/máximo 1 e EKS 1.36. Valores dos tfvars, sem certificação de capacidade. |
| Entrada e dados | Gateway/VPC Link/NLB, RDS, funções, filas e DynamoDB de Hom | Recursos equivalentes com prefixo de Prd | Unidade de estado/stack por proprietário e ambiente; descartáveis no ciclo educacional. |
| Bootstrap compartilhado | Estados, artefatos, ECR e provedor OIDC comuns; roles e metadados de Secrets também têm escopos por ambiente | Mesma camada persistente | Infraestrutura `bootstrap/`; preservada entre ciclos. |
| Observabilidade persistente | Configuração New Relic e referências de credenciais | Configuração New Relic e referências de credenciais | Infraestrutura `observability/newrelic/` e `bootstrap/newrelic.tf`; fora do destroy do ambiente. Collector e seus acessos acompanham a base. |

Fontes: [tfvars Hom](../../terraform/environments/hom.tfvars), [tfvars Prd](../../terraform/environments/prd.tfvars), [rede](../../terraform/network.tf), [bootstrap](../../bootstrap/README.md), [New Relic](../../observability/newrelic/README.md).

```mermaid
flowchart TB
    subgraph PERSIST["Persistente entre ciclos — Infraestrutura"]
        STORAGE["S3: estados, artefatos e versões"]
        ECR["ECR: uma imagem por workload + API legada"]
        IAM["OIDC, roles de pipeline e runtime Lambda"]
        NRCONFIG["New Relic: dashboards, alertas e credenciais referenciadas"]
    end
    subgraph HOM["Hom — develop — VPC e EKS próprios"]
        HBASE["Infraestrutura: rede, EKS, NLB e Collector"]
        HGW["Infraestrutura: REST API e VPC Link"]
        HAPPS["Serviços: cinco namespaces e Deployments"]
        HDATA["Proprietários: RDS, DynamoDB, filas e SAM"]
    end
    subgraph PRD["Prd — main — VPC e EKS próprios"]
        PBASE["Infraestrutura: rede, EKS, NLB e Collector"]
        PGW["Infraestrutura: REST API e VPC Link"]
        PAPPS["Serviços: cinco namespaces e Deployments"]
        PDATA["Proprietários: RDS, DynamoDB, filas e SAM"]
    end
    STORAGE -.-> HBASE
    STORAGE -.-> PBASE
    ECR -.-> HAPPS
    ECR -.-> PAPPS
    IAM -.-> HOM
    IAM -.-> PRD
    HBASE --> HAPPS
    PBASE --> PAPPS
    HGW --> HAPPS
    PGW --> PAPPS
    HAPPS --> HDATA
    PAPPS --> PDATA
    HBASE -.-> NRCONFIG
    PBASE -.-> NRCONFIG
```

As caixas Hom e Prd representam a mesma composição com configurações independentes. Recursos de serviço são descartáveis por ambiente; dados de negócio não entram na camada persistente por compartilharem a instância RDS.

## Implantação e caminhos de rede

```mermaid
flowchart TB
    USER["Oficina / cliente / webhook Mercado Pago"] -->|"HTTPS 443"| GW["REST API Gateway — Infraestrutura"]
    GW -->|"Bearer nas rotas protegidas"| AZ["Lambda Authorizer live — Serverless, fora da VPC"]
    GW -->|"Operações de identidade, versão numérica"| AUTH["AuthFunction — Serverless"]
    GW --> VL["VPC Link v2 — Infraestrutura"]
    subgraph VPC["VPC do ambiente — Infraestrutura"]
        subgraph WORK["Duas subnets privadas de workloads"]
            NLB["NLB interno — listeners e targets da Infraestrutura"]
            subgraph EKS["EKS e namespaces da Infraestrutura; workloads dos proprietários"]
                A["atendimento: Deployment, SA, ClusterIP e NodePort — Atendimento"]
                O["os: Deployment, SA, ClusterIP e NodePort — OS"]
                C["catalogo-estoque: Deployment, SA, ClusterIP e NodePort — Catálogo e Estoque"]
                P["pagamento: Deployment, SA, ClusterIP e NodePort — Pagamento"]
                CO["compositor: Deployment, SA e Services — repo OS, deploy próprio"]
                INIT["database-init: Job de provisionamento — BancoDados"]
                COL["observability: Collector — Infraestrutura"]
                SMTP["smtp4dev: captura SMTP efêmera — Infraestrutura"]
            end
            LAMBDA["Conectividade VPC de Auth e Email — SAM"]
        end
        subgraph DATA["Duas subnets privadas de banco — sem rota de saída"]
            RDS["RDS PostgreSQL Single-AZ — BancoDados"]
            DA[("mecanica_atendimento — schema Atendimento")]
            DO[("mecanica_os — schema OS")]
            DC[("mecanica_catalogo_estoque — schema Catálogo e Estoque")]
            DI[("mecanica_identity — schema Serverless")]
        end
        NAT["NAT único em subnet pública + IGW — Infraestrutura"]
        S3EP["Gateway endpoint S3 — Infraestrutura"]
    end
    VL -->|"SG VPC Link para SG NLB"| NLB
    NLB -->|"8081 → 30081 → 8080"| A
    NLB -->|"8082 → 30082 → 8080"| O
    NLB -->|"8083 → 30083 → 8080"| C
    NLB -->|"8084 → 30084 → 8080"| P
    NLB -->|"8085 → 30085 → 8080"| CO
    CO -->|"HTTPS 8443 + token por destino"| A
    CO -->|"HTTPS 8443 + token por destino"| O
    CO -->|"HTTPS 8443 + token por destino"| C
    CO -->|"HTTPS 8443 + token por destino"| P
    A -->|"PostgreSQL 5432 / TLS"| DA
    O -->|"PostgreSQL 5432 / TLS"| DO
    C -->|"PostgreSQL 5432 / TLS"| DC
    AUTH -.-> LAMBDA
    AUTH -->|"PostgreSQL 5432 / TLS"| DI
    INIT -->|"Databases e papéis"| RDS
    RDS --- DA
    RDS --- DO
    RDS --- DC
    RDS --- DI
    P -->|"HTTPS / Pod Identity"| DDB[("Cinco tabelas e três índices DynamoDB — Pagamento")]
    O -->|"HTTPS / Pod Identity"| SQS["SQS: entrada e DLQ por consumidor — OS, Catálogo, Pagamento"]
    C --> SQS
    P --> SQS
    O -->|"SendEmail"| EQ["Fila operacional + DLQ — Serverless"]
    EQ -->|"Event source mapping"| EMAIL["EmailFunction — Serverless"]
    AUTH -->|"Invoke privado, alias live"| EMAIL
    EMAIL -.-> LAMBDA
    EMAIL -->|"SMTP TCP 2525"| NLB
    NLB -->|"30025 → 2525"| SMTP
    A -->|"Sincroniza acesso por Invoke IAM"| AUTH
    WORK -.->|"Saída HTTPS AWS / provedor / telemetria"| NAT
    WORK -.->|"S3, incluindo camadas ECR"| S3EP
    A -.-> COL
    O -.-> COL
    C -.-> COL
    P -.-> COL
    CO -.-> COL
    COL -->|"OTLP HTTPS via NAT"| NR["New Relic — configuração persistente"]
```

Lambda, SQS e DynamoDB não são Pods. Auth e Email usam interfaces nas subnets de workloads; o Authorizer não tem `VpcConfig`. SQS e DynamoDB são serviços regionais acessados por HTTPS via saída NAT, sem endpoint dedicado declarado para eles. Os databases lógicos desenhados pertencem à mesma instância RDS; não há RDS por microsserviço. O database operacional legado `mecanica` também continua declarado, conforme a seção de compatibilidade.

### Entrada pública e comunicação interna

O [mapa público](../../config/public-routes.json) é a fonte de métodos, paths, perfis, listeners e NodePorts. A Infraestrutura cria NLB/listeners/target groups e associa os targets de instância ao ASG; cada aplicação cria seu Service NodePort. Não há Service LoadBalancer nem Load Balancer Controller nesse caminho.

| Destino / namespace | Listener NLB | Service NodePort → Pod | Service interno | Repositório |
| --- | --- | --- | --- | --- |
| Atendimento / `atendimento` | TCP `8081` | `atendimento-gateway:8080`, `30081 → 8080` | `https://atendimento.atendimento.svc.cluster.local:8443` | [Atendimento](https://github.com/pknfelps/GerenciamentoMecanicaAtendimento) |
| OS / `os` | TCP `8082` | `os-gateway:8080`, `30082 → 8080` | `https://os.os.svc.cluster.local:8443` | [OS](https://github.com/pknfelps/GerenciamentoMecanicaOS) |
| Catálogo e Estoque / `catalogo-estoque` | TCP `8083` | `catalogo-estoque-gateway:8080`, `30083 → 8080` | `https://catalogo-estoque.catalogo-estoque.svc.cluster.local:8443` | [Catálogo e Estoque](https://github.com/pknfelps/GerenciamentoMecanicaCatalogoEstoque) |
| Pagamento / `pagamento` | TCP `8084` | `pagamento-gateway:8080`, `30084 → 8080` | `https://pagamento.pagamento.svc.cluster.local:8443` | [Pagamento](https://github.com/pknfelps/GerenciamentoMecanicaPagamento) |
| Compositor / `compositor` | TCP `8085` | `compositor-gateway:8080`, `30085 → 8080` | `compositor.compositor.svc.cluster.local:8080`, HTTP reservado à entrada autorizada | [OS, unidade Compositor](https://github.com/pknfelps/GerenciamentoMecanicaOS) |

O trecho Gateway → NLB → Pod usa HTTP no transporte e TCP nos listeners. A entrada externa usa HTTPS; isso não torna o trecho privado TLS. As cinco entradas têm health check HTTP `/health/ready` no NodePort e `externalTrafficPolicy: Local`. Os target groups desabilitam `preserve_client_ip`; a NetworkPolicy permite a porta 8080 a partir dos IPs `/32` das interfaces verificadas do NLB. Os security groups limitam VPC Link → listeners e NLB → NodePorts. O Compositor não oferece API interna HTTPS de negócio nem possui banco ou fila.

O Compositor consulta os quatro serviços; OS consulta Atendimento e ajusta/bloqueia reservas em Catálogo e Estoque; Pagamento consulta Catálogo e Estoque, OS e Atendimento. Essas chamadas usam ClusterIP/HTTPS 8443, CA interna e token projetado com audiência `mecanica:<receptor>`. Cada receptor cria TokenReview na API Kubernetes, valida a audiência e autoriza a ServiceAccount por operação. A política de rede permite 8443 nos quatro receptores; o controle de identidade e de operação é feito pela aplicação. A ServiceAccount do Compositor consulta os serviços e não recebe permissão de TokenReview.

A base gera a CA no Secret `kube-system/mecanica-internal-ca`, certificados `internal-service-tls` por API e ConfigMaps de CA para os chamadores. Esses recursos acompanham o cluster, não o bootstrap persistente. A origem do contexto foi comprovada em Hom na REQ-03-22. A implementação atual retira a validação JWT local dos cinco componentes: identidade de usuário vem apenas dos cabeçalhos sobrescritos pelo Gateway/Authorizer em HTTP/8080, cujo ingresso é restrito às interfaces do NLB privado. HTTPS/8443 continua separado por ServiceAccount/TokenReview e não admite contexto de usuário. A retirada de leitura de segredo JWT dos runtimes está versionada; seu aceite exige novo deploy de Hom. Auth/Authorizer e o piloto legado conservam suas responsabilidades próprias de JWT. O webhook de Pagamento é público conforme o mapa e valida sua assinatura no próprio serviço.

Fontes: [ingresso AWS](../../terraform/workload-ingress.tf), [regras do NLB](../../terraform/gateway-network.tf), [SG dos nós](../../terraform/workload-node-network.tf), [NetworkPolicies](../../operations/workload_ingress.py), [TLS](../../operations/internal_tls.py), [TokenReview e audiências](../../kubernetes/workload-identity.md), [Gateway e contratos](../../gateway/contracts.tf).

## Quem provisiona e opera

O repositório proprietário versiona a IaC/manifestos e executa seu workflow. A Infraestrutura fornece workflows reutilizáveis e coordena os contratos da plataforma; o chamador fixa a revisão das ferramentas. Compartilhar uma instância, cluster ou workflow não transfere a propriedade dos dados ou do workload.

| Proprietário | Recursos e operação | Fontes versionadas |
| --- | --- | --- |
| Infraestrutura — bootstrap persistente | Backend e locks Terraform, S3 de artefatos versionados, ECR por workload, OIDC, roles de pipeline, roles runtime Lambda, permissões de operação e metadados de credenciais New Relic. Aplicação administrativa separada do ciclo de ambiente. | [bootstrap](../../bootstrap/README.md), [storage](../../bootstrap/storage.tf), [ECR e roles de workload](../../bootstrap/workload-deploy.tf) |
| Infraestrutura — base por ambiente | VPC/subnets/rotas/NAT/endpoint S3; EKS/nós/add-ons/SG/acessos; namespaces, RBAC TokenReview, TLS e NetworkPolicies; NLB/listeners/targets/ASG, SMTP4dev e Collector; roles runtime EKS e associações Pod Identity, Secret JWT e catálogo SSM da base. `base-provision` / `base-destroy`. | [terraform](../../terraform), [base-provision](../../.github/workflows/base-provision.yml), [namespaces](../../kubernetes/workload-namespaces/namespaces.yaml), [identidades](../../terraform/business-runtime.tf) |
| Infraestrutura — Gateway por ambiente | REST API Regional, VPC Link v2, mapa de rotas e integrações HTTP/Lambda, permissões Invoke e logs. `gateway-provision` / `gateway-destroy`. NLB pertence à base, não à unidade Gateway. | [gateway](../../gateway), [mapa](../../config/public-routes.json), [workflow](../../.github/workflows/gateway-provision.yml) |
| Infraestrutura — observabilidade persistente | Dashboards, alertas e notificações New Relic com estado próprio. Workflow `newrelic-provision`, independente do destroy AWS. O Collector e sua Pod Identity são da base efêmera. | [unidade New Relic](../../observability/newrelic/README.md), [workflow](../../.github/workflows/newrelic-provision.yml), [Collector](../../kubernetes/observability) |
| BancoDados | RDS, subnet group/SG e ingresso 5432, credenciais, databases e papéis de aplicação/inicialização; Job administrativo em `database-init`. `database-provision` / `database-destroy`. Não instala os schemas dos três serviços extraídos. | [RDS](https://github.com/pknfelps/GerenciamentoMecanicaBancoDados/blob/20b5d2629a531eeae45518ec7a89c3286a6146c7/terraform/rds.tf), [credenciais](https://github.com/pknfelps/GerenciamentoMecanicaBancoDados/blob/20b5d2629a531eeae45518ec7a89c3286a6146c7/terraform/credentials.tf), [Job](https://github.com/pknfelps/GerenciamentoMecanicaBancoDados/blob/20b5d2629a531eeae45518ec7a89c3286a6146c7/k8s/database-init.yaml) |
| Atendimento | Imagem, Deployment/Services/SA/configuração e overlays; schema e carga inicial de clientes/veículos no database próprio. Seu deploy executa o Job de schema antes do rollout. Não possui fila de integração. `deploy.yml` / `destroy.yml`. | [manifestos](https://github.com/pknfelps/GerenciamentoMecanicaAtendimento/tree/ee3e8c2b3fbc20c02d0c64894c10940b8899a831/deploy/kubernetes), [SQL](https://github.com/pknfelps/GerenciamentoMecanicaAtendimento/tree/ee3e8c2b3fbc20c02d0c64894c10940b8899a831/sql), [deploy](https://github.com/pknfelps/GerenciamentoMecanicaAtendimento/blob/ee3e8c2b3fbc20c02d0c64894c10940b8899a831/.github/workflows/deploy.yml) |
| OS | Imagem, Deployment/Services/SA/configuração e overlays; schema/carga de ordens, histórico e outbox; entrada SQS e DLQ. `deploy.yml` / `destroy.yml`, com fases workload/resources no descarte. | [manifestos](https://github.com/pknfelps/GerenciamentoMecanicaOS/tree/34de621c1f1d394e061b6bfbf6fea2279ec4fc44/deploy/kubernetes/base), [SQL](https://github.com/pknfelps/GerenciamentoMecanicaOS/tree/34de621c1f1d394e061b6bfbf6fea2279ec4fc44/sql), [filas](https://github.com/pknfelps/GerenciamentoMecanicaOS/blob/34de621c1f1d394e061b6bfbf6fea2279ec4fc44/terraform/sqs.tf) |
| Compositor — repositório OS | Código, `Dockerfile.compositor`, imagem `mecanica/compositor`, Deployment/Services/SA/configuração e overlays próprios. Sem banco, schema ou fila. `deploy-compositor.yml` / `destroy-compositor.yml`; namespace, identidade de pipeline e rollout independentes de OS. | [Dockerfile](https://github.com/pknfelps/GerenciamentoMecanicaOS/blob/34de621c1f1d394e061b6bfbf6fea2279ec4fc44/Dockerfile.compositor), [manifestos](https://github.com/pknfelps/GerenciamentoMecanicaOS/tree/34de621c1f1d394e061b6bfbf6fea2279ec4fc44/deploy/kubernetes/compositor), [deploy](https://github.com/pknfelps/GerenciamentoMecanicaOS/blob/34de621c1f1d394e061b6bfbf6fea2279ec4fc44/.github/workflows/deploy-compositor.yml) |
| Catálogo e Estoque | Imagem, Deployment/Services/SA/configuração e overlays; schema/carga de catálogo, saldo, reservas e outbox; entrada SQS e DLQ. `deploy.yml` / `destroy.yml`, fases workload/resources. | [manifestos](https://github.com/pknfelps/GerenciamentoMecanicaCatalogoEstoque/tree/f20fd69a88a6e006d51002cde2d364382cdc6122/deploy/kubernetes), [SQL](https://github.com/pknfelps/GerenciamentoMecanicaCatalogoEstoque/tree/f20fd69a88a6e006d51002cde2d364382cdc6122/sql), [filas](https://github.com/pknfelps/GerenciamentoMecanicaCatalogoEstoque/blob/f20fd69a88a6e006d51002cde2d364382cdc6122/terraform/sqs.tf) |
| Pagamento | Imagem, Deployment/Services/SA/configuração e overlays; cinco tabelas DynamoDB e três índices, outbox/notificações; entrada SQS e DLQ. `deploy.yml` / `destroy.yml`, fases workload/resources. Não usa PostgreSQL. | [manifestos](https://github.com/pknfelps/GerenciamentoMecanicaPagamento/tree/2fa2eb7a50924e99012f5da1117b62efba01a26a/deploy/kubernetes), [DynamoDB](https://github.com/pknfelps/GerenciamentoMecanicaPagamento/blob/2fa2eb7a50924e99012f5da1117b62efba01a26a/terraform/dynamodb.tf), [filas](https://github.com/pknfelps/GerenciamentoMecanicaPagamento/blob/2fa2eb7a50924e99012f5da1117b62efba01a26a/terraform/sqs.tf) |
| Serverless | Stacks SAM `auth` e `email`: AuthFunction, Authorizer, EmailFunction, versões/aliases/logs/metadados e egress Lambda; domínio de Identidade; fila operacional/DLQ e vínculo SQS na stack Email. `serverless-deploy` / `serverless-destroy`. Roles runtime Lambda são do bootstrap; SGs reservados, da base. O SQL de Identidade continua fisicamente em BancoDados, conforme a distinção abaixo. | [SAM Auth e Authorizer](https://github.com/pknfelps/GerenciamentoMecanicaServerless/blob/3bf22ca779e502cbd0caeff766f0dd9457dbea6c/templates/auth.yaml), [SAM Email](https://github.com/pknfelps/GerenciamentoMecanicaServerless/blob/3bf22ca779e502cbd0caeff766f0dd9457dbea6c/templates/email.yaml), [SQL Identidade em BancoDados](https://github.com/pknfelps/GerenciamentoMecanicaBancoDados/blob/20b5d2629a531eeae45518ec7a89c3286a6146c7/sql/InitIdentity.sql) |

Os links com SHA fixam as revisões de código conferidas para este mapa. São commits locais da REQ-09-13: precisam ser publicados com suas branches para que esses links e os chamadores de workflows estejam disponíveis no GitHub. As referências identificam a fonte versionada, não atestam publicação, merge ou implantação. O índice e os links internos deste repositório acompanham a revisão do documento.

### Dados e inicialização

| Dono dos dados | Armazenamento | Quem cria e inicializa |
| --- | --- | --- |
| Atendimento | `mecanica_atendimento`, papéis `mecanica_atendimento_init` / `mecanica_atendimento_app` | BancoDados provisiona database e papéis; Atendimento aplica seus SQLs pelo Job do deploy no namespace `atendimento`. |
| OS | `mecanica_os`, papéis `mecanica_os_init` / `mecanica_os_app` | BancoDados provisiona; OS instala schema/carga/outbox no namespace `os`. |
| Catálogo e Estoque | `mecanica_catalogo_estoque`, papéis `mecanica_catalogo_estoque_init` / `mecanica_catalogo_estoque_app` | BancoDados provisiona; Catálogo e Estoque instala schema/carga/outbox no próprio namespace. |
| Identidade / Serverless | `mecanica_identity`, papel runtime `mecanica_auth` | O desenho atribui o schema a Serverless; na implementação conferida, `BancoDados/sql/InitIdentity.sql` é a fonte versionada e o Job administrativo de BancoDados o aplica. |
| Pagamento | `mecanica-<ambiente>-pagamento-{quotes,charges,order-charge-state,payments,integration-events}` | Terraform de Pagamento; índices `ChargesByOrder`, `OutboxWork`, `NotificationWork` e `QuoteDecisionWait` (espera por decisão; KEYS_ONLY). Não há Job SQL. |

Os três serviços PostgreSQL usam conexão TLS com validação da CA e hostname (`verify-full`) e não fazem joins entre databases. BancoDados revoga `CONNECT` de `PUBLIC` e concede acesso aos papéis próprios. O papel de inicialização é separado do runtime; os Secrets temporários do Job não são credenciais de uso contínuo. A Infraestrutura associa Pod Identity ao par namespace/ServiceAccount e permite ao runtime ler somente as referências de credenciais previstas para seu trabalho. O workflow comum de schema está em [service_database.py](../../operations/service_database.py).

### Filas por consumidor

| Consumidor e proprietário | Entrada / DLQ, após `mecanica-<ambiente>-` | Produtores do mapa |
| --- | --- | --- |
| OS | `os-inbox` / `os-inbox-dlq` | Pagamento e Catálogo e Estoque |
| Catálogo e Estoque | `catalogo-estoque-inbox` / `catalogo-estoque-inbox-dlq` | OS e Pagamento |
| Pagamento | `pagamento-inbox` / `pagamento-inbox-dlq` | OS e Catálogo e Estoque |
| EmailFunction / Serverless | `email-operacional-inbox` / `email-operacional-inbox-dlq` | OS, mensagem `SendEmail` |

As filas são SQS Standard, com entrega que pode se repetir; a outbox e a idempotência pertencem ao serviço e ao seu banco. O consumidor provisiona sua entrada e DLQ; produtores recebem envio somente aos destinos do [mapa SQS](../../config/sqs-queues.json), e consumidores recebem/excluem na própria entrada. A fila de Email não participa da coreografia da Saga. O Invoke de Auth para Email atende ao envio de código e é um caminho diferente da fila operacional. Veja [filas e parâmetros](../FILAS_SQS.md) e [sucesso e compensações da Saga](saga.md).

## Plataforma, identidades e observabilidade

As cinco aplicações começam com uma réplica fixa, `RollingUpdate` com `maxSurge: 1` e `maxUnavailable: 0`, sem HPA nos novos manifestos. Startup/liveness verificam o processo; readiness verifica as dependências essenciais do proprietário. Consumidor SQS, outbox e HTTP de OS/Catálogo/Pagamento executam no mesmo Deployment; Pagamento também executa o worker de notificações. Compositor mantém resposta parcial para fontes complementares e depende da prontidão de OS. Medição de capacidade, permissões permitidas/negadas e rollout independente de Pagamento ainda exigem a rodada da REQ-09-15.

As roles de pipeline do bootstrap usam OIDC e são distintas das identidades de runtime. A base concede `AmazonEKSEditPolicy` somente ao namespace do workload, inclusive separando OS e Compositor. Pod Identity dá acesso AWS ao par namespace/SA; tokens Kubernetes projetados e TokenReview autenticam as chamadas entre serviços. A identidade de conferência de remoção tem somente leitura de metadados AWS e `AmazonEKSViewPolicy` nos namespaces previstos, sem leitura de Secrets ou exclusão. Fontes: [acesso de deploy](../../terraform/workload-access.tf), [IAM de dados](../../terraform/sqs-runtime.tf), [Pagamento](../../terraform/payment-runtime.tf), [conferência](../../terraform/removal-check-access.tf).

O namespace `observability` contém o Collector da base e seu acesso de coleta/Pod Identity. O bootstrap preserva os metadados dos Secrets New Relic; o valor da License Key é cadastrado fora do Terraform. Dashboards/alertas e seu estado próprio persistem. A presença das referências OTLP nos diagramas identifica o caminho da telemetria; a cobertura de instrumentação e a correlação efetiva dos novos serviços devem ser conferidas na REQ-10. Auth usa extensão Collector; Email mantém logs JSON no CloudWatch. Gateway possui access logs e X-Ray conforme tfvars (Hom habilitado, Prd desabilitado na revisão conferida). Não há união automática entre X-Ray e OTLP. SMTP4dev é captura privada em memória, sem entrega externa, PVC ou relay; sua interface web usa ClusterIP e port-forward autorizado.

## Subida, atualização e descarte

| Operação | Ordem e proprietário |
| --- | --- |
| Preparação persistente | Infraestrutura aplica bootstrap e configura os valores externos necessários. Deve ocorrer antes da base e dos workflows proprietários. |
| Subida da plataforma | `base-provision`: rede/EKS/NLB, acessos, namespaces, políticas/TLS, Collector e SMTP4dev. |
| Preparação dos dados | BancoDados cria RDS/databases/papéis; OS/Catálogo/Pagamento provisionam filas, e Pagamento suas tabelas. Filas/tabelas dos serviços podem ser preparadas independentemente da base; o deploy exige suas dependências prontas. |
| Funções e workloads | Serverless publica Email antes de Auth/Authorizer; serviços PostgreSQL executam seus Jobs de schema antes do rollout; cada aplicação publica sua imagem por digest e implanta seu namespace; Compositor tem deploy próprio e consulta OS e os demais serviços. |
| Entrada pública | `gateway-provision` seleciona revisões/contratos implantados e cria o Gateway/VPC Link depois das dependências prontas. |
| Atualização isolada | Workflow do proprietário altera seu Deployment/digest. OS e Compositor têm pipelines e identidades distintas, embora compartilhem repositório. Não há rollout conjunto implícito. |
| Descarte | Gateway/VPC Link → workloads e Auth/Authorizer → Email e sua fila/DLQ → filas/bancos dos serviços → base. Cada proprietário confirma a etapa e para se uma dependência ainda existir. |

No descarte, os namespaces permanecem com a base enquanto os proprietários retiram seus workloads. Antes do apply dos planos salvos, as verificações são repetidas; a fronteira de exclusão protege bootstrap, S3, ECR e New Relic persistente. Consulte [procedimento e retomada](../../operations/environment-removal.md) para as fases workload/resources, plano aprovado, relatórios de bloqueio e conferência somente leitura.

Os workflows de deploy dos três serviços com filas não aplicam seu Terraform de dados na revisão conferida: filas/tabelas devem ser preparadas separadamente pelo proprietário, usando seu backend e parâmetros de ambiente, antes do rollout. O workflow `destroy.yml` já possui a fase `resources` de remoção. Não confundir a existência dessa fase com provisionamento automático de dados.

Os workflows de workload e a trava S3 já têm contratos versionados, mas a coordenação integral entre repositórios e as verificações de prontidão continuam nas REQ-08-10/REQ-09-12. Esta tabela define dependências operacionais e não afirma que exista um coordenador completo já entregue. O mantenedor deve coordenar o ciclo, suspender deploy automático durante o descarte e evitar mudanças concorrentes. A trava condicional no S3 e a concorrência de um workflow não substituem o aceite do ciclo integrado. Base, Gateway, banco e destroys preservam suas aprovações; não disparar operações a partir da branch de documentação.

## Compatibilidade ainda declarada

A revisão conferida conserva `mecanica/api`, Service `default/svc-gerenciamento-api`, listener NLB `80 → 30080`, runtime/SSM `api/v2`, database `mecanica` e inicialização do schema legado. Esses recursos não passam a pertencer aos serviços extraídos. O Service legado pertence à base; o Deployment legado pertence a [Sistema](https://github.com/pknfelps/GerenciamentoMecanicaSistema).

O Gateway aceita três seleções: API monolítica quando não há `component_revisions`, piloto Hom com Auth/OS/Compositor, ou mapa completo com Auth e os cinco workloads. O diagrama mostra a topologia completa pretendida; a seleção efetivamente implantada deve ser registrada pelos SHAs, contratos e evidências da rodada. Não interpretar a existência de listeners ou código de serviço como prova de roteamento público ativo para todos eles. Fontes: [variáveis](../../gateway/variables.tf), [validação da seleção](../../gateway/main.tf), [contratos](../../gateway/contracts.tf), [resolução de revisões](../../gateway/resolve-release.sh).

Os documentos antigos de Sistema descrevem a entrega anterior. Para a Fase 4, este diretório em Infraestrutura é a visão geral conforme a [REQ-11](https://app.notion.com/p/40f90f7d0db681199162d4256afff4d2). A tarefa documenta a coexistência; não autoriza migrar dados ou excluir recursos legados.

## Rastreabilidade e limites do aceite

Os três critérios documentais da REQ-09-16 são atendidos por: diagramas e tabela de ciclos (ambiente/persistência/serviço), matriz de proprietários com IaC/workflows e caminhos de rede, e links para os repositórios responsáveis. Os READMEs dos sete proprietários apontam para a visão geral.

A validação local confere os links contra os checkouts/revisões e a sintaxe Mermaid. Não houve provisionamento, consulta de CI, teste funcional em Hom ou execução de destroy nesta tarefa. Os aceites de origem confiável, capacidade/isolamento, remoção real e ciclo integrado continuam nas respectivas tarefas do Notion; concluir a documentação não os conclui.
