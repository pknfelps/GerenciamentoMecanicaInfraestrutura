# Gerenciamento Mecânica — Infraestrutura

Infraestrutura AWS em Terraform, manifestos Kubernetes, Gateway, SMTP4dev privado e configuração New Relic para a oficina.

## Unidades e arquitetura

[Visão geral da Fase 4](docs/arquitetura/README.md) · [Topologia, rede e propriedade dos recursos](docs/arquitetura/topologia.md) · [Modelo de README e checklist dos serviços](docs/documentacao/README.md)

```mermaid
flowchart LR
    U["Oficina / cliente"] -->|HTTPS| GW["REST API Gateway e VPC Link — Infraestrutura"]
    GW -->|Alias live| AUTH["AuthFunction — Serverless"]
    GW -->|Alias live| AZ["Authorizer — Serverless"]
    GW --> NLB["NLB — Infraestrutura"]
    NLB -->|"Listeners 8081–8085"| K["EKS: Atendimento, OS, Catálogo e Estoque, Pagamento e Compositor"]
    K --> PG["RDS e databases — BancoDados; schemas dos proprietários"]
    K --> DDB["DynamoDB — Pagamento"]
    K --> Q["SQS e DLQ — consumidor proprietário"]
    K --> COL["Collector da base"]
    COL --> NR["New Relic — configuração persistente"]
    BOOT["Bootstrap persistente: S3, ECR, OIDC e IAM"] -.-> K
```

| Diretório | Responsabilidade |
| --- | --- |
| [bootstrap](bootstrap/README.md) | Estado/artefatos versionados, ECR por workload, OIDC, roles de pipeline/runtime Lambda e metadados de credenciais persistentes. |
| [terraform](terraform) | Rede, EKS/nós/add-ons/acessos, NLB/listeners/targets, roles runtime EKS/Pod Identity, JWT e metadados da base por ambiente. |
| [kubernetes](kubernetes) e [operations](operations) | Namespaces, RBAC, políticas de rede, TLS interno, SMTP4dev e Collector da base; ferramentas comuns dos workflows proprietários. |
| [gateway](gateway) | REST API, VPC Link v2, contratos/roteamento, integrações e logs por ambiente. |
| [observability/newrelic](observability/newrelic/README.md) | Dashboards e alertas com estado persistente independente do destroy do ambiente. |

Cada workload tem namespace, ServiceAccount, imagem e deploy próprios; o Compositor fica no repositório OS com pipeline e identidade independentes. Os bancos lógicos PostgreSQL compartilham o RDS de BancoDados; os serviços instalam seus schemas. Pagamento usa somente DynamoDB. Filas e DLQs pertencem aos consumidores.

Hom/develop e Prd/main usam VPC e EKS distintos. Os tfvars atuais declaram um nó `c7i-flex.large` em Hom e `t3.medium` em Prd, sem comprovação de capacidade nesta tarefa. A matriz completa identifica os recursos legados ainda declarados, as fontes de código e os aceites que dependem da próxima subida de Hom. Bootstrap e configuração New Relic persistem; Collector, rede, workloads e dados pertencem ao ciclo de cada ambiente.

## Saga da Fase 4

A Saga usa coreografia sobre filas SQS diretas. OS mantém o andamento e o histórico, Catálogo e Estoque confirma os efeitos na reserva, e Pagamento controla a emissão, a decisão e a cobrança. Cada serviço grava sua alteração e o evento de saída no próprio banco. A próxima etapa aguarda a confirmação do serviço responsável, como o consumo da reserva antes da cobrança ou a compensação antes do retorno ao diagnóstico.

[Visão geral e repositórios](docs/arquitetura/README.md) · [Integrações HTTP, Invoke e SQS](docs/arquitetura/integracoes.md) · [Coreografia, transações locais e diagramas](docs/arquitetura/saga.md) · [Guia de SQS local, suítes e resultados](local/saga/README.md)

[Índice dos contratos SQS por produtor, consumidor e versão](docs/arquitetura/integracoes.md#publicação-direta-nas-filas-dos-consumidores): schemas e exemplos dos 13 tipos por commit do produtor, incluindo compensação e e-mail operacional.

## BDD integrado

O workflow [BDD integrado](.github/workflows/bdd.yml) roda sob demanda em homologação. Para rodar os testes locais com a mesma base Reqnroll e NUnit, execute na raiz.

~~~sh
dotnet test tests/bdd/Mecanica.Bdd.csproj -c Release --logger trx --results-directory artifacts/bdd
~~~

Para a execução integrada, suba o ambiente com os quatro serviços, o compositor e o Gateway. Configure Pagamento para alcançar o WireMock.Net durante os cenários. Prepare os dados de teste e uma OS existente do mesmo cliente para as consultas de prontidão. Essa OS serve às consultas prévias e cada cenário BDD abre sua própria ordem.

No GitHub Environment **hom**, configure as variáveis `BDD_GATEWAY_URL` com o estágio, `BDD_CUSTOMER_ID`, `BDD_VEHICLE_ID`, `BDD_SERVICE_ID`, `BDD_MATERIAL_ID` e `BDD_PROBE_ORDER_ID`. Cadastre JWTs válidos como secrets `BDD_MECHANIC_TOKEN` e `BDD_CUSTOMER_TOKEN`. A configuração do simulador usa os secrets de teste `BDD_MERCADO_PAGO_TOKEN` e `BDD_MERCADO_PAGO_WEBHOOK_SECRET`. Quando o simulador estiver no processo da suíte, use `BDD_MERCADO_PAGO_LISTEN_URL` com o endereço de escuta definido para o ambiente. Se a rede exigir um runner específico, indique sua label na variável de repositório `BDD_RUNNER_LABEL`.

Em **Actions → BDD integrado → Run workflow**, selecione a revisão da suíte após o workflow estar disponível na branch padrão. Informe os SHAs completos dos serviços e do Gateway a partir das respectivas execuções de deploy. O job registra a revisão do checkout da suíte e os SHAs informados no disparo.

Primeiro dispare `operation=prepare` para restaurar/compilar e publicar a suíte sem acessar Hom. Após a conclusão, emita sessões novas, atualize os dois Secrets JWT e dispare `operation=execute` no mesmo commit, informando `prepared_run_id` e os cinco SHAs implantados. O pacote e a origem são conferidos; os tokens precisam de pelo menos oito minutos de validade antes e depois da prontidão pelo Gateway. Os cenários `@integrated` executam a DLL pronta com `dotnet vstest`, sem restore/build. O job exige pelo menos dois cenários aprovados e nenhum falho ou não executado. O [guia BDD](tests/bdd/README.md#workflow-em-duas-fases) detalha a ordem e as autorizações. Na página da execução, o artefato `bdd-hom-<run_id>-<run_attempt>` reúne `revisoes.json` e, quando gerado, `bdd-integrado.trx`. O relatório JSON registra também os erros de prontidão.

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

Esses comandos validam configuração; não aplicam recursos nem substituem plano AWS. Não há executável de aplicação ou Dockerfile próprio neste repositório. Os Collectors usam imagens/layer oficiais. A [coleção Postman central da Fase 4](postman/README.md) fica em Infraestrutura; os serviços mantêm seus contratos de origem. A publicação do Swagger estático da release pertence à REQ-11-10.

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

A [ordem por proprietário](docs/arquitetura/topologia.md#subida-atualização-e-descarte) parte de bootstrap/base, prepara RDS/databases/papéis e dados dos serviços, implanta Email antes de Auth e os workloads com seus schemas, e libera o Gateway após a prontidão das dependências. O mantenedor coordena os repositórios enquanto as verificações de prontidão e o coordenador integral permanecem nas REQ-09-12/REQ-08-10. Não há disparo conjunto completo comprovado.

O Gateway seleciona API legada, piloto Hom ou mapa completo conforme os contratos/revisões fornecidos. Confere os checksums dos artefatos e as dependências antes do apply aprovado. O mapa completo usa os cinco workloads e Auth; não confundir listeners declarados com rotas efetivamente implantadas. [Seleção e compatibilidade](docs/arquitetura/topologia.md#compatibilidade-ainda-declarada).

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

A operação manual `validate-access` nesses cinco chamadores verifica o acesso da role real ao namespace próprio e a negação nos outros quatro, com criação de ConfigMap em dry-run no servidor. Ela aceita somente `develop/hom`, conserva o deploy como padrão e gera relatório por execução. [Como integrar e executar a validação de isolamento](operations/service-access.md). O aceite OIDC permanece para a próxima subida autorizada de Hom.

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

O [OpenAPI externo consolidado](contracts/README.md) preserva os seis contratos e suas revisões no candidato de entrega. `operations/openapi_release.py verify` confere o manifesto, os hashes, as 43 operações do mapa atual e a validade formal OpenAPI; a CI repete essa verificação. O pacote tem identificação própria de candidato e não declara um novo deploy ou release publicada. [Evidências da REQ-11-08](docs/evidencias/req-11-08.md).

## Observabilidade vigente

Collector Contrib 0.161.0 em observability, uma réplica/Recreate, requests 100m/128Mi e limits 500m/256Mi, GOMEMLIMIT 192MiB. Executa sem root, filesystem somente leitura, token Kubernetes apenas no pod para RBAC de leitura. Recebe OTLP HTTP/4318 por Service interno para os quatro microsserviços e o Compositor, preserva a identidade emitida e aplica ambiente/cluster do overlay. O [guia do Collector](kubernetes/observability/README.md) documenta associação Kubernetes, testes locais e aceite externo pendente; o Service interno não constitui isolamento entre pods por NetworkPolicy. Probes/13133 verificam o processo, não a entrega ao destino externo.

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
- [Postman central da Fase 4 e contrato avaliado](postman/README.md)
- [Swagger UI estático — preparo e publicação](docs-site/README.md) · [Swagger público](https://pknfelps.github.io/GerenciamentoMecanicaInfraestrutura/)
- [OpenAPI da autenticação](https://github.com/pknfelps/GerenciamentoMecanicaServerless/blob/develop/contracts/openapi.json)

O endpoint do ambiente é publicado em /mecanica/<ambiente>/gateway/v2/endpoint e no resumo do workflow Gateway. A interface SMTP4dev permanece privada, com acesso por port-forward autenticado em loopback; a caixa é efêmera e não envia mensagens externas.

A REQ-10-06 libera ao runtime de Pagamento somente Query no índice esparso QuoteDecisionWait do próprio ambiente; o índice é criado pelo Terraform de Pagamento. [Contrato e verificações locais](docs/evidencias/req-10-06.md). Não há permissão Scan nem acesso cruzado entre Hom/Prd.


### Telemetria operacional de e-mail em Hom

A REQ-10-07 limita à role de e-mail e à pipeline de Hom os acessos necessários ao Collector e ao segredo New Relic; Prd permanece sem esses novos acessos. [Evidências e validações locais](docs/evidencias/req-10-07.md). A ativação nos arquivos não executa deploy ou Terraform apply.

A [auditoria documental dos artefatos](docs/evidencias/req-11-11.md) preenche a checklist do candidato, identifica as correções de links e separa a evidência histórica dos aceites pendentes da entrega final.

A [coleta atual de cobertura](docs/evidencias/req-06-08.md) registra as revisões testadas, métricas por assembly e checksums dos quatro pacotes locais preparados para as releases; a publicação permanece pendente de revisão e seleção da versão.

## Prontidão por etapa

A REQ-09-12 prepara gates de base, dados, aplicações e entrada pública, com revisões/hashes/digests explícitos, recibos dos Jobs por proprietário e um leitor de metadados separado. [Roteiro, contrato, integração e limites](operations/readiness.md). O aceite OIDC/IAM e o teste integrado ficam para a próxima subida autorizada de Hom; a coordenação integral pertence à REQ-08-10.

## Coordenação do ciclo de ambiente

A REQ-08-10 prepara o [coordenador dos workflows proprietários](operations/environment-cycle.md): seleção de sete revisões, trava global, paralelismo por dependências, gates, checkpoints e retomada. O padrão plan não opera o ambiente. Configuração do App/bootstrap e aceite integrado ficam para a próxima rodada autorizada de Hom.

## Contexto de usuário na entrada dos microsserviços

A [implementação da REQ-03-22](docs/evidencias/req-03-22-contexto-gateway.md) retira JWT/segredo dos cinco componentes e restringe o contexto do Gateway ao listener HTTP/8080 protegido. HTTPS/8443 preserva ServiceAccount/TokenReview. As reduções de IAM e o novo código aguardam implantação e aceite na próxima rodada autorizada de Hom.

## Anexos finais do ciclo — REQ-08-12

[Relatório consolidado de subida, BDD, rollout e descarte](docs/evidencias/req-08-12.md) · [Índice dos nove anexos e hashes](docs/evidencias/req-08-12.json) · [Roteiro de publicação pendente](docs/evidencias/req-08-12-publicacao.md). Evidências históricas preservadas; nenhuma tag/release ou URL de download criada nesta preparação. A cobertura já integrada permanece no [registro da REQ-06-08](docs/evidencias/req-06-08.md).
