# Bootstrap administrativo persistente

Unidade Terraform responsável pelos recursos compartilhados e pelas permissões das pipelines. Não pertence ao ciclo de destroy de hom/prd.

## Responsabilidades

- Backend S3 versionado/criptografado e locking; bucket de artefatos e ECR.
- Provider OIDC GitHub e roles de CI/provisionamento por componente/ambiente.
- Roles runtime persistentes de auth/email; SAM administra as funções, não essas roles.
- Metadados dos Secrets New Relic, leitura restrita da layer Collector e integração X-Ray por role de leitura.
- Role mecanica-newrelic-github para o backend exclusivo dos dashboards, sem provisionamento AWS ou acesso aos outros estados.

Os catálogos SSM e permissões são específicos de ambiente/serviço. Pipelines usam OIDC, sem credenciais AWS duráveis no GitHub. Políticas de branches dos Environments e checagens dos workflows complementam o subject OIDC.

## Configuração

Terraform 1.15.9 e lockfile versionado; conta 121754142617, região us-east-1. Backend e tfvars reais são locais/ignorados. Os exemplos documentam inputs não secretos:

- [backend.hcl.example](backend.hcl.example)
- [backend.s3.tf.example](backend.s3.tf.example)
- [bootstrap.tfvars.example](bootstrap.tfvars.example)

new_relic_account_id configura o ExternalId da confiança X-Ray. License Key é cadastrada diretamente no Secrets Manager; Terraform administra somente seus metadados. A User API Key dos dashboards é outra credencial e fica no Secret do Environment GitHub newrelic.

## Validação e aplicação

~~~powershell
terraform fmt -check
terraform init -backend-config=backend.hcl -lockfile=readonly
terraform validate
terraform plan -var-file=bootstrap.tfvars -out=bootstrap.tfplan
terraform show -no-color bootstrap.tfplan
~~~

A aplicação usa exclusivamente bootstrap.tfplan após revisão/aprovação. Um plano desatualizado exige nova execução e nova revisão. Não publicar planos, estados, valores de Secrets ou credenciais.

## Integração com os consumidores

Base, banco, API, auth, email e Gateway recebem permissões próprias. Alterações em IAM necessárias a um novo consumidor devem ser aplicadas antes de seus workflows. As roles runtime continuam disponíveis para a limpeza de ENIs após remover funções.

A REQ-08-09 restringe novas permissões de invocação do Gateway aos aliases `live` de Auth e Authorizer do próprio ambiente. A ação de leitura `lambda:GetAlias` é autorizada nos ARNs não qualificados das duas funções, pois a AWS autoriza essa consulta pelo ARN da função; o resolvedor do Gateway consulta e confere especificamente os aliases `live`. A remoção/leitura das permissões antigas de Auth por versão permanece disponível para a migração. Aplique o plano revisado do bootstrap antes da nova publicação de Auth e do próximo `gateway-provision`.

A REQ-09-13 acrescenta a identidade persistente de leitura `mecanica-{ambiente}-removal-check-github`, restrita ao workflow reutilizável de conferência de descarte. A base concede somente leitura nos namespaces previstos. As roles dos workloads mantêm o isolamento de edição; OS, Catálogo e Pagamento recebem exclusão somente das próprias filas/tabelas e acesso ao próprio backend/lock. Aplique o bootstrap antes da base na próxima subida. [Contrato de descarte](../operations/environment-removal.md).

A REQ-03-16 permite à pipeline de Email criar, consultar, atualizar e remover o vínculo SQS somente da EmailFunction do mesmo ambiente. Aplique o plano do bootstrap antes do próximo provisionamento Serverless. A role runtime já possui o consumo da fila operacional; a alteração não concede acesso a filas de outros serviços. `terraform test` valida o escopo dos ARNs e o tamanho da política sem acessar a AWS.

## Checkpoints do coordenador — REQ-08-10

O bucket de artefatos conserva a criacao condicional dos artefatos comuns e as excecoes SAM existentes. Somente `operations/hom/*.json` e `operations/prd/*.json` recebem guards proprios: criacao com `If-None-Match: *` ou atualizacao com `If-Match` contendo o ETag especifico. Escrita sem condicao, `If-Match: *` e `If-None-Match` diferente de `*` sao negados. Arquivos de outra extensao/ambiente permanecem sob a regra geral; as protecoes de exclusao/versoes das travas nao mudam.

A role do coordenador continua limitada ao seu ambiente. A policy do bucket nao concede uma nova identidade ou acao; corrige a negacao explicita que impedia as atualizacoes de checkpoint ja previstas na role. O plano desta correcao deve ser revisado antes de apply. A operacao Hom bloqueada e sua trava nao sao removidas ou retomadas por esta alteracao.

[Diagnostico, validacoes e limites](../docs/evidencias/req-08-10-checkpoint-policy.md).

## Deploy dos workloads da Fase 4

O bootstrap mantém cinco repositórios ECR imutáveis em `mecanica/<componente>`. Hom e Prd compartilham os repositórios e usam roles diferentes para publicar e implantar. O Kubernetes usa o digest publicado.

| Componente | Repositório GitHub | Variável da role no Environment |
|---|---|---|
| `atendimento` | `GerenciamentoMecanicaAtendimento` | `AWS_ROLE_ARN` |
| `os` | `GerenciamentoMecanicaOS` | `AWS_ROLE_ARN` |
| `catalogo-estoque` | `GerenciamentoMecanicaCatalogoEstoque` | `AWS_ROLE_ARN` |
| `pagamento` | `GerenciamentoMecanicaPagamento` | `AWS_ROLE_ARN` |
| `compositor` | `GerenciamentoMecanicaOS` | `COMPOSITOR_AWS_ROLE_ARN` |

Após aplicar o plano aprovado, `terraform output -json workload_deployments` fornece a URI e o nome ECR, os buckets persistentes e as variáveis dos Environments `hom` e `prd`. A role usa a branch `develop` em Hom e `main` em Prd. O OIDC verifica os IDs do proprietário e do repositório e exige o workflow reutilizável `reusable-service-deploy.yml` de Infraestrutura.

Os chamadores no repositório de OS usam `name: Deploy OS` e `name: Deploy Compositor`. O Compositor informa `aws_role_variable: COMPOSITOR_AWS_ROLE_ARN` ao workflow reutilizável. As roles publicam somente no próprio ECR e no prefixo de OpenAPI do componente, com escrita condicional. Cada role descreve somente o cluster do seu ambiente. Os deploys de Atendimento, OS e Catálogo e Estoque leem também seus próprios Secrets PostgreSQL de inicialização e aplicação para executar o Job anterior ao rollout. O acesso ao namespace é associado na base EKS.

A policy de bootstrap da role da base permite administrar as entradas EKS dessas roles no cluster do mesmo ambiente. Ela restringe a associação à `AmazonEKSEditPolicy` no namespace correspondente a cada componente.

O estado em `shared/bootstrap/terraform.tfstate` mantém os buckets, o OIDC, os repositórios ECR e as roles de deploy. Os planos de descarte usam os estados de Hom ou Prd. `terraform output -json shared_resources` e `terraform output -json backend_configs` expõem as referências usadas pelos consumidores.

[Arquitetura e propriedade dos recursos](https://github.com/pknfelps/GerenciamentoMecanicaSistema/blob/develop/docs/arquitetura/CONTRATOS_ENTRE_REPOSITORIOS.md) · [Infraestrutura](../README.md) · [Dashboards New Relic](../observability/newrelic/README.md).
