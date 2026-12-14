# Gerenciamento Mecânica — Infraestrutura

Infraestrutura AWS em Terraform, manifestos Kubernetes, Gateway, SMTP4dev privado e configuração New Relic para a oficina.

## Unidades e arquitetura

~~~mermaid
flowchart LR
    CLIENT["Oficina / cliente"] -->|HTTPS| GW["Gateway REST"]
        GW -->|alias live| AUTH["AuthFunction / repo Serverless"]
    subgraph BASE["Rede e plataforma: este repositorio"]
        GW --> VL["VPC Link V2"]
        VL -->|HTTP 80| NLB["NLB interno"]
        NLB -->|TCP 30080| SVC["Service API NodePort"]
        NLB -->|TCP 30025| SMTPSVC["Service SMTP NodePort"]
        SMTPSVC --> SMTP["SMTP4dev efemero"]
        COL["Collector no EKS"]
        PLATFORM["Kubernetes e CloudWatch"] --> COL
    end
    SVC --> API["Deployment API / repo Sistema"]
    API -->|OTLP| COL
    EMAIL["EmailFunction / repo Serverless"] -->|TCP 2525| NLB
    COL -->|OTLP HTTPS| NR["New Relic"]
    NRTF["Terraform dashboards e alertas"] -.->|configura| NR
~~~

| Diretório | Responsabilidade |
|---|---|
| bootstrap | Backend S3, artefatos, ECR, OIDC, IAM persistente das pipelines/autenticação e metadados dos Secrets de observabilidade |
| terraform | VPC/subnets, NAT, EKS/add-ons/acessos, SGs, NLB/ASG, JWT/Pod Identity da API, identidade do Collector e catálogo SSM base v2 |
| kubernetes | Service da API, namespace database-init, SMTP4dev efêmero e Kustomizations independentes do Collector |
| gateway | REST API Regional, VPC Link V2, integrações HTTP/Lambda, access logs e catálogo SSM Gateway v2 |
| observability/newrelic | Três dashboards, cinco alertas e notificações, com estado persistente independente do destroy AWS |

O [banco](https://github.com/pknfelps/GerenciamentoMecanicaBancoDados) administra RDS/SQL/Job. A [API](https://github.com/pknfelps/GerenciamentoMecanicaSistema) administra seu Deployment/HPA/ServiceAccount. [Serverless](https://github.com/pknfelps/GerenciamentoMecanicaServerless) administra auth/email por SAM/CloudFormation e ZIPs; as roles runtime são persistentes no bootstrap.

Gateway público HTTPS → VPC Link → NLB interno HTTP/80 → NodePort/30080 → API/8080. A outra integração encaminha as sete operações de identidade ao alias `live` da AuthFunction. API, Lambda e RDS usam rede privada; NAT atende saídas necessárias. Endpoint administrativo EKS e endpoint público Gateway têm finalidades distintas. [Diagrama completo e limites de rede](https://github.com/pknfelps/GerenciamentoMecanicaSistema/blob/develop/docs/arquitetura/diagramas/COMPONENTES.md).

Hom/develop e prd/main têm configurações separadas, uma VPC e um cluster EKS por ambiente. Cada cluster começa com um nó `t3.medium` (mínimo, desejado e máximo em 1) para acomodar os cinco workloads, os pods da base e um pod extra durante o rollout. Metrics Server e Pod Identity Agent são add-ons do EKS. EKS, NLB e Collector pertencem à base. O RDS pertence ao banco, e o SAM administra as regras de saída da autenticação.

A base cria os namespaces `atendimento`, `os`, `catalogo-estoque`, `pagamento` e `compositor` antes de aplicar as políticas de retomada da Saga. Os namespaces pertencem ao ciclo do cluster. Cada role de deploy tem uma entrada EKS dedicada com `AmazonEKSEditPolicy` no próprio namespace. A role do Compositor é independente da role de OS.

Na validação em Hom, execute `kubectl -n <namespace-do-workload> get deployments` com a identidade real de cada pipeline. A consulta deve funcionar no namespace da role. Repita em outro namespace e confira a resposta `Forbidden`, inclusive entre OS e Compositor. O plano do bootstrap deve ser aplicado antes da base para que as roles e permissões necessárias já existam.

## Saga da Fase 4

A Saga usa coreografia sobre filas SQS diretas. OS mantém o andamento e o histórico, Catálogo e Estoque confirma os efeitos na reserva, e Pagamento controla a emissão, a decisão e a cobrança. Cada serviço grava sua alteração e o evento de saída no próprio banco. A próxima etapa aguarda a confirmação do serviço responsável, como o consumo da reserva antes da cobrança ou a compensação antes do retorno ao diagnóstico.

[Coreografia, transações locais e diagramas](docs/arquitetura/saga.md) · [Perfil e testes locais](local/saga/README.md)

## BDD integrado

O workflow [BDD integrado](.github/workflows/bdd.yml) roda sob demanda em homologação. Para rodar os testes locais com a mesma base Reqnroll e NUnit, execute na raiz.

~~~sh
dotnet test tests/bdd/Mecanica.Bdd.csproj -c Release --logger trx --results-directory artifacts/bdd
~~~

Para a execução integrada, suba o ambiente com os quatro serviços, o compositor e o Gateway. Configure Pagamento para alcançar o WireMock.Net durante os cenários. Prepare os dados de teste e uma OS existente do mesmo cliente para as consultas de prontidão. Essa OS serve às consultas prévias e cada cenário BDD abre sua própria ordem.

No GitHub Environment **hom**, configure as variáveis `BDD_GATEWAY_URL` com o estágio, `BDD_CUSTOMER_ID`, `BDD_VEHICLE_ID`, `BDD_SERVICE_ID`, `BDD_MATERIAL_ID` e `BDD_PROBE_ORDER_ID`. Cadastre JWTs válidos como secrets `BDD_MECHANIC_TOKEN` e `BDD_CUSTOMER_TOKEN`. A configuração do simulador usa os secrets de teste `BDD_MERCADO_PAGO_TOKEN` e `BDD_MERCADO_PAGO_WEBHOOK_SECRET`. Quando o simulador estiver no processo da suíte, use `BDD_MERCADO_PAGO_LISTEN_URL` com o endereço de escuta definido para o ambiente. Se a rede exigir um runner específico, indique sua label na variável de repositório `BDD_RUNNER_LABEL`.

Em **Actions → BDD integrado → Run workflow**, selecione a revisão da suíte após o workflow estar disponível na branch padrão. Informe os SHAs completos dos serviços e do Gateway a partir das respectivas execuções de deploy. O job registra a revisão do checkout da suíte e os SHAs informados no disparo.

A prontidão é verificada com consultas pelo Gateway. Com os serviços disponíveis, o filtro `TestCategory=integrated` executa os cenários marcados com `@integrated`. O job exige pelo menos dois cenários aprovados. Na página da execução, o artefato `bdd-hom-<run_id>-<run_attempt>` reúne `revisoes.json` e, quando gerado, `bdd-integrado.trx`. O relatório JSON registra também os erros de prontidão.

[Configuração da suíte e do simulador](tests/bdd/README.md)

## Ferramentas e validação local

Terraform 1.15.9; providers AWS 6.58.0 e random 3.7.2 conforme lockfiles. New Relic usa provider 3.99.3. Há versões de ferramentas adicionais fixadas nos workflows; não atualizar lockfiles apenas para revisar documentação.

```bash
terraform -chdir=bootstrap fmt -check
terraform -chdir=bootstrap init -backend=false
terraform -chdir=bootstrap validate
terraform -chdir=terraform fmt -check
terraform -chdir=terraform init -backend=false
terraform -chdir=terraform validate
terraform -chdir=gateway fmt -check
terraform -chdir=gateway init -backend=false
terraform -chdir=gateway validate
kubectl kustomize kubernetes
kubectl kustomize kubernetes/observability/hom
kubectl kustomize kubernetes/observability/prd
```

Esses comandos validam configuração; não aplicam recursos nem substituem plano AWS. Não há executável de aplicação, Dockerfile, Swagger ou Postman próprios neste repositório. Os Collectors usam imagens/layer oficiais; o contrato HTTP e as coleções pertencem aos repositórios das aplicações.

## Pipelines e operação

| Workflow | Função |
|---|---|
| ci | Validação Terraform sem backend, Kustomize e unidade New Relic sem credenciais reais |
| aws-oidc-check | Conferência manual de identidade OIDC |
| base-provision / base-destroy | Plano salvo → aprovação protegida → apply exclusivo do plano aprovado |
| gateway-provision / gateway-destroy | Mesmo fluxo, para a unidade Gateway |
| newrelic-provision | Manual, somente main, plano → aprovação → apply dos dashboards/alertas persistentes |

OIDC identifica cada execução na conta 121754142617/us-east-1. Branches e Environments separam hom/prd. Um plano obsoleto exige execução completa e nova aprovação, sem replan automático. `base-provision` é manual e inclui o Collector. Se `gateway_component_revisions` informar os SHAs dos destinos já disponíveis, chama `gateway-provision` somente após o apply da base; deixe vazio na primeira etapa de uma subida limpa. Os dois planos preservam suas aprovações e artefatos independentes. Destroys e `newrelic-provision` permanecem manuais.

`gateway-provision` também roda em push/merge de alterações da configuração Terraform do Gateway, mapa de rotas, resolvedor ou workflow, somente quando `DEPLOY_AUTO_HOM=true` em develop ou `DEPLOY_AUTO_PRD=true` em main. Durante o descarte e enquanto o ambiente estiver indisponível, mantenha a variável em `false`. O disparo automático exige a variável de repositório `GATEWAY_COMPONENT_REVISIONS_HOM` ou `GATEWAY_COMPONENT_REVISIONS_PRD` com o JSON dos SHAs selecionados; não deduz revisões das branches nem recai no monólito. Configure o mapa completo ou, apenas em Hom, o piloto `auth/os/compositor`. Essas variáveis não foram alteradas por esta implementação. As opções manual e reutilizável continuam recebendo `component_revisions` explicitamente.

Provisionar bootstrap aprovado → base/Collector/SMTP4dev → bancos e filas → Serverless (EmailFunction antes de AuthFunction) e workloads → Gateway. O Gateway consome os aliases `live` de Auth e Authorizer publicados em `auth/v2`. A versão numérica de Auth e `api-sync-version` continuam sendo conferidas com a versão efetiva do alias. Seleciona os contratos por commit e verifica os checksums no S3. Na Fase 4, informe `component_revisions`; a opção manual legada conserva `api_commit`/`auth_commit` e o registro `api/v2/deployment`. Antes do apply aprovado, a pipeline confere novamente revisões, versões dos dois aliases e VPC usados no plano, além de repetir a validação de OpenAPI. Alias ausente, versão divergente ou tráfego ponderado impedem a aplicação.

Em ambiente vazio, execute `base-provision` sem Gateway. Após os dados/filas, execute `serverless-deploy` com `component=all` e publique os workloads proprietários. Então dispare o Gateway com os SHAs selecionados. Na adoção da REQ-08-09, aplique primeiro o bootstrap atualizado e publique Auth com o novo template antes de reaplicar Gateway. O mantenedor coordena a ordem entre repositórios; a coordenação automática completa pertence à REQ-08-10. Consulte [Contratos operacionais entre repositórios](https://github.com/pknfelps/GerenciamentoMecanicaSistema/blob/develop/docs/arquitetura/CONTRATOS_ENTRE_REPOSITORIOS.md).

A Authorizer TOKEN verifica o Bearer dos métodos protegidos declarados pelo OpenAPI, com TTL de autorização zero. O Gateway recebe UUID em `userId` e perfil em `role`. O bootstrap cria a role dedicada e libera a invocação pelo Gateway apenas no alias `live` do ambiente. A publicação de auth confere o alias antes do provisionamento do Gateway.

As rotas de identidade também invocam o alias `live`; as permissões antigas por versão podem ser removidas durante a migração. Com os mesmos contratos e configuração, atualizar uma versão por alias não muda a definição do Gateway nem exige reaplicar a integração. Rotas, destinos, configuração de autenticação ou mudança da base que afete o NLB exigem o workflow Gateway, manual/reutilizável ou automático pelos caminhos acima. Em Hom, registre o endpoint e `terraform output -raw definition_sha256`, exercite uma rota de Auth e uma protegida, atualize os aliases e confirme as mesmas rotas/ARNs sem nova implantação do Gateway. Depois gere um plano novo para registrar as versões atuais. A validação local usa `python -B -m unittest discover -s operations` e `terraform -chdir=gateway test` com provider simulado.

Destruir Gateway/VPC Link → workloads e Auth/Authorizer → Email e seus recursos SQS → filas/bancos dos serviços → base. Cada proprietário confirma a remoção antes de liberar a etapa seguinte. OS, Catálogo e Pagamento têm fases separadas para workload e recursos Terraform; Atendimento e Compositor removem o workload. Base e banco consultam os pré-requisitos antes do plano e novamente antes do apply aprovado. Os planos são limitados aos endereços do proprietário e preservam bootstrap, artefatos/imagens e New Relic persistente. [Ordem, permissões, relatórios e retomada do descarte](operations/environment-removal.md).

base-provision aplica o Collector separadamente da Kustomization raiz, reinicia e aguarda rollout por 300 segundos. base-destroy remove o overlay do Collector antes dos demais manifestos e do Terraform. Atualizações isoladas do ConfigMap exigem restart.

### CI reutilizável dos microsserviços

O [workflow de CI dos serviços](.github/workflows/reusable-service-ci.yml) recebe os caminhos do repositório consumidor e roda os checks sobre o mesmo SHA. A cobertura reaproveita o gate de 80% e publica o artefato `coverage-<sha>` com TRX, Cobertura, XML Visual Studio e resumo. O SonarQube Cloud usa esse XML e aguarda o Quality Gate. O GitHub Actions apresenta em jobs próprios a validação dos manifests Kubernetes e o build local das imagens.

O consumidor fixa o SHA de Infraestrutura na chamada. Os caminhos de overlays e Dockerfiles são relativos ao checkout do consumidor e recebem uma entrada por linha. O contexto de build é a raiz por padrão. O consumidor fornece o arquivo coverage.config.xml com o filtro de assembly e configura seu projeto e secret no SonarQube Cloud. O exemplo usa o projeto de Atendimento.

~~~yaml
jobs:
  ci:
    uses: pknfelps/GerenciamentoMecanicaInfraestrutura/.github/workflows/reusable-service-ci.yml@<sha-da-infraestrutura>
    with:
      solution: GerenciamentoMecanicaAtendimento.slnx
      assembly: GerenciamentoMecanicaAtendimento
      kubernetes_overlays: |
        deploy/kubernetes/overlays/hom
        deploy/kubernetes/overlays/prd
      openapi_projects: '{"atendimento":"src/GerenciamentoMecanicaAtendimento/GerenciamentoMecanicaAtendimento.csproj"}'
      dockerfiles: src/GerenciamentoMecanicaAtendimento/Dockerfile
      sonar_project_key: ${{ vars.SONAR_PROJECT_KEY }}
      sonar_organization: ${{ vars.SONAR_ORGANIZATION }}
    secrets:
      SONAR_TOKEN: ${{ secrets.SONAR_TOKEN }}
~~~

Para os testes de Saga que usam SQS local, o consumidor passa `saga_sqs: true`.

### Deploy reutilizável dos microsserviços

O deploy avulso usa a [trava por ambiente no S3](operations/environment-lock.md). O roteiro cobre o uso do recibo pelo coordenador e a recuperação após uma interrupção.

O [workflow de deploy](.github/workflows/reusable-service-deploy.yml) recebe o SHA do serviço, a execução e a tentativa da CI, o repositório ECR e os caminhos do Dockerfile e do overlay. O consumidor fixa o SHA de Infraestrutura e concede `actions: read`, `contents: read` e `id-token: write`.

O workflow aceita `develop` para `hom` e `main` para `prd`. A revisão deve pertencer à branch de destino. Use uma execução de `.github/workflows/ci.yml` por `push` ou disparo manual, com as verificações da CI reutilizável aprovadas para o SHA exato e o artefato `coverage-<sha>` disponível na primeira publicação. Cada ambiente fornece `AWS_REGION` e `AWS_ROLE_ARN`. Um workload que usa outra variável de role no mesmo repositório pode informar `aws_role_variable`. A role precisa publicar e consultar o repositório ECR imutável do serviço, descrever o cluster EKS e aplicar e verificar recursos no namespace do serviço.

As entradas ficam em `deploy.yml` nos quatro repositórios de serviço e em `deploy-compositor.yml` no repositório de OS. O Compositor usa `COMPOSITOR_AWS_ROLE_ARN` e sua própria imagem e namespace. Os dois workflows do repositório de OS entram na mesma fila de deploy para o ambiente da branch.

O automático depende das variáveis de repositório `DEPLOY_AUTO_HOM` e `DEPLOY_AUTO_PRD`. Cada uma habilita somente o ambiente correspondente quando estiver com valor `true`. Variável ausente ou com valor `false` mantém o automático desativado para aquele ambiente e a CI segue rodando. Quando habilitado, o deploy aguarda a CI de push do próprio commit e verifica se o SHA ainda é a ponta da branch antes de autenticar na AWS.

No disparo manual, selecione a branch do ambiente e forneça `environment`, `revision`, `ci_run_id` e a tentativa de CI, cujo padrão é `1`. O coordenador pode enviar `environment_lock` para que o deploy use o recibo da operação em andamento.

O botão **Run workflow** usa a definição presente na branch padrão. Confira a disponibilidade da entrada manual ao preparar o primeiro Hom e selecione `develop` como ref do disparo.

A tag imutável `sha-<sha>-ci-<run-id>-<tentativa>` relaciona o digest à evidência original. Para reaplicar, informe o SHA, a execução, a tentativa e `image_digest` do deploy anterior. O workflow confere os checks da tentativa original e a associação no ECR, inclusive depois de expirar o artefato de cobertura. Em seguida, aplica o overlay por digest, verifica o Deployment e os Pods prontos e salva o registro `service-deploy.json` no GitHub Actions.

### Contratos OpenAPI por revisão

O [mapa público](config/public-routes.json) identifica os destinos, métodos, paths e perfis acordados na REQ-03. A CI de cada repositório gera seus OpenAPI 3.0 a partir dos projetos ASP.NET Core indicados em `openapi_projects`, com configuração local descartável. O repositório de OS informa dois projetos, `os` e `compositor`. Cada documento é comparado ao mapa e publicado no artefato `openapi-<sha>` com seu SHA-256.

O deploy recebe `openapi_component`, baixa o contrato da CI aprovada e o publica antes de aplicar o overlay. O S3 usa `contracts/<componente>/<sha>/openapi.json` e `openapi.json.sha256` com metadados de repositório e commit. A role do serviço precisa de leitura e escrita no seu prefixo. Uma republicação só é aceita com bytes e metadados iguais. Se o artefato expirar, o deploy pode usar o contrato já verificado no S3.

O workflow do Gateway confere os contratos no plano e antes de aplicar. Enquanto o ambiente usa a API original, aplica a conferência do mapa público a AuthFunction. Quando o resolvedor de releases informar o objeto `serviceRevisions` com todos os SHAs implantados, o workflow valida também os cinco contratos dos workloads .NET.

~~~bash
python3 operations/openapi_contract.py download-release \
  --revisions gateway/.inputs/service-revisions.json \
  --map-revision "$(git rev-parse HEAD)" --directory gateway/.inputs/public
~~~

A evidência registra o SHA do contrato, o SHA do mapa e o SHA-256 dos bytes verificados.

## Observabilidade vigente

Collector Contrib 0.161.0 em observability, uma réplica/Recreate, requests 100m/128Mi e limits 500m/256Mi, GOMEMLIMIT 192MiB. Executa sem root, filesystem somente leitura, token Kubernetes apenas no pod para RBAC de leitura. Recebe OTLP HTTP/4318 por Service interno; isso não constitui isolamento entre pods por NetworkPolicy. Probes/13133 verificam o processo, não a entrega ao destino externo.

- Traces, métricas técnicas/de negócio/integrações e logs sanitizados da API seguem ao New Relic US. Enriquecimento Kubernetes preserva serviço/versão/ambiente.
- 23 métricas Kubernetes a cada 30 segundos: nós, pods, containers e disponibilidade. Kubeletstats acompanha somente o nó do Collector; mudança permanente de topologia exige revisão.
- 13 estatísticas CloudWatch Gateway/Lambda/RDS: período/coleta de 60 segundos, atraso de dez minutos. Logs do Gateway retomam os últimos cinco minutos a cada inicialização, sem checkpoint persistente ou deduplicação. Lacunas/duplicações são aceitas.
- A Lambda tem Collector próprio como extensão; não envia seus sinais ao Collector EKS.
- Aplicações usam propagação W3C. X-Ray nativo é independente, com integração por polling no New Relic, sem união automática entre os dois caminhos. Gateway hom solicita X-Ray; prd mantém false. Segmentos nativos não passam pela sanitização da aplicação.

A License Key de ingestão fica no Secrets Manager, lida pelo provider nativo alpha dos Collectors. Não está no código, estado Terraform, GitHub Secret, variável Lambda ou Kubernetes Secret. Pod Identity identifica o Collector; a extensão compartilha a role da Lambda. Mudanças da chave exigem reinicializar o Collector e publicar nova revisão da função.

## Dashboards e alertas persistentes

A unidade [observability/newrelic](observability/newrelic/README.md) administra os dashboards **Operação da API e Kubernetes**, **Ordens de serviço** e **Integrações e autenticação**, com filtro hom/prd. Cinco alertas: falha técnica de OS, falha de notificação, CPU sobre alocável >80%, working set sobre alocável >85% e API sem réplica disponível. Condições separadas hom/prd; ausência de sinal encerra sem comprovar recuperação. A disponibilidade inclui escala intencional para zero; manutenção exige silenciamento manual.

newrelic-provision usa Environments newrelic/newrelic-approval, User API Key e variável NEW_RELIC_ALERT_EMAIL, sem imprimir destinatário. A User API Key administra recursos e não substitui a License Key de ingestão. Backend compartilhado shared/newrelic/terraform.tfstate, locking, workspace default e proteção prevent_destroy. Os dashboards/alertas já foram publicados e conferidos; persistem após descartar o ambiente AWS. Não executar Terraform local em concorrência com a pipeline.

Os destroys de hom/prd preservam bootstrap, buckets/artefatos, ECR, IAM, Secrets e New Relic. Ausência de workloads não implica custo futuro zero.

## Fontes principais

- [Bootstrap](bootstrap/README.md)
- [Base Terraform](terraform)
- [Gateway Terraform](gateway)
- [SMTP4dev](kubernetes/smtp4dev)
- [Collector Kubernetes](kubernetes/observability)
- [Dashboards e alertas](observability/newrelic/README.md)
- [Arquitetura e contratos](https://github.com/pknfelps/GerenciamentoMecanicaSistema/blob/develop/docs/arquitetura/README.md)
- [Swagger/Postman da API](https://github.com/pknfelps/GerenciamentoMecanicaSistema/blob/develop/postman/README.md)
- [OpenAPI da autenticação](https://github.com/pknfelps/GerenciamentoMecanicaServerless/blob/develop/contracts/openapi.json)

O endpoint do ambiente é publicado em /mecanica/<ambiente>/gateway/v2/endpoint e no resumo do workflow Gateway. A interface SMTP4dev permanece privada, com acesso por port-forward autenticado em loopback; a caixa é efêmera e não envia mensagens externas.
