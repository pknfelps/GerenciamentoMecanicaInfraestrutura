# Prontidão por etapa — REQ-09-12

`operations/readiness.py` confere o estado e a versão esperados sem provisionar recursos. `verify-readiness.yml` oferece a entrada manual e chama `reusable-readiness.yml`, que conserva o contrato workflow_call e a identidade OIDC restrita ao reutilizável. Um resultado diferente de `ready` termina com exit 1: jobs dependentes devem usar `needs` e exigir sucesso, sem `continue-on-error`.

## Etapas e expectativas

| Etapa | Verificações cumulativas |
|---|---|
| `base` | EKS ACTIVE e versão Kubernetes selecionada; node group ACTIVE, capacidade desejada positiva e sem problemas reportados pela AWS; três add-ons ACTIVE/saudáveis; acesso aos nove namespaces via ServiceAccount default; revisão da base; Deployments de Collector e SMTP4dev disponíveis na geração atual |
| `data` | Base e RDS available na instância inicializada; alvo/recibo de BancoDados da revisão selecionada; recibo durável do Job Complete; recibos dos três schemas próprios; cinco tabelas e quatro GSIs de Pagamento ACTIVE/sem backfill; quatro pares fila/DLQ Standard, criptografia, tempos, vínculo de redrive e limite de cinco recebimentos |
| `applications` | Dados e cinco rollouts do SHA/imagem por digest esperados, com ReplicaSet e Pods corretos; stacks Auth/Email concluídas no ArtifactCommit esperado; Auth, Authorizer e Email ativos nas versões numéricas selecionadas; aliases live sem distribuição ponderada |
| `public-entry` | Aplicações e API/stage/deployment/VPC Link esperados; VPC Link AVAILABLE; snapshot das 43 rotas implantadas com autorização correta; catálogo dos seis contratos nos SHAs selecionados |

As verificações encerram a progressão na primeira etapa bloqueada. Cada observação distingue `ready`, `not-ready` (incompatibilidade constatada) e `unknown` (erro de consulta, resposta inválida, timeout, acesso negado ou paginação incompleta). Ambas as últimas situações impedem o avanço. Não há inferência de sucesso a partir de ausência de dados nem coleta de logs brutos.

O contrato exige revisões Git completas, hashes dos schemas, referências ECR por digest e versões numéricas das funções. O [exemplo sintético](../config/readiness.example.json) é um modelo de formato, **não um registro do ambiente**: substituir todos os identificadores, SHAs e digests pelos da operação revisada. Não preencher expectativas copiando o estado atual apenas para obter sucesso. Usar as revisões selecionadas, os registros de deploy e os outputs do plano/apply aprovado.

`base.revision` identifica a revisão de Infraestrutura aplicada; `database.revision`, a execução de database-provision. `services.<nome>.revision` é o SHA efetivamente integrado e implantado pelo serviço. A imagem vem do registro de deploy. `schemaSha256` usa exatamente `schema_payload()` do inicializador (Init.sql + GrantApplicationAccess.sql normalizados), com o checkout da revisão selecionada. Em funções, `revision` é ArtifactCommit, que pode diferir do SHA do workflow durante uma reaplicação. Informar FunctionVersion e AuthorizerVersion publicadas, e não a string `live` como versão esperada. O conjunto Gateway precisa corresponder aos mesmos SHAs de aplicações/Auth.

## Recibos e responsabilidade pelos bancos

- A base registra `observability/platform-readiness` somente após seus passos de apply. A versão Kubernetes do gate vem do output da configuração Terraform aprovada; o workflow acrescenta seu SHA.
- BancoDados continua responsável por RDS, databases/papéis e seus schemas de identidade/legado. O Job database-init recebe o SHA e, após Complete, produz `database-init/database-readiness`, com UID, horário e hash do alvo de inicialização. Nenhum schema de microsserviço passa a ser instalado por BancoDados.
- Atendimento, OS e Catálogo continuam inicializando seus próprios schemas. Após a transação de Initialize.sql e a checagem de acesso da aplicação, o Job precisa estar Complete na revisão/hash esperados. Antes da limpeza, o proprietário grava `<namespace>/schema-readiness`. O recibo contém UID, horário, hash do SQL e hash do alvo do RDS. Não contém senha, Secret ou SQL completo. Uma nova tentativa invalida o recibo anterior antes de criar o Job, e o destroy do proprietário remove o recibo.
- O hash do alvo inclui o resource ID da instância RDS. Recriar uma instância com o mesmo nome não reaproveita uma prova antiga de schema. Os Jobs podem ser removidos por cleanup/TTL sem eliminar a evidência de conclusão; [o TTL de Jobs](https://kubernetes.io/docs/concepts/workloads/controllers/ttlafterfinished/) é independente do recibo sem ownerReference para o Job.
- A prova de schema/carga é a execução transacional do SQL de inicialização aprovado e seu marcador compatível, seguida de acesso às tabelas pela role da aplicação. Não é auditoria dos saldos/dados de negócio após uso nem autorização para resetar/reexecutar seeds de forma destrutiva. O gate não abre conexão PostgreSQL ou inicializa bancos por conta própria.

## Integração aos workflows existentes

`base-provision` depende do gate `base` antes de liberar sua chamada opcional de Gateway. O reutilizável dos serviços verifica a fila/DLQ própria de OS/Catálogo/Pagamento e as tabelas/índices de Pagamento antes de aplicar o workload; a inicialização PostgreSQL conserva a exigência de Job concluído antes do rollout. `gateway-provision` verifica, após apply, a entrada pública do mapa completo usando outputs Terraform aprovados. O piloto/monólito mantém suas validações específicas e registra que o gate completo não foi executado; não constitui aceite do mapa completo.

Os modos internos `owner-data` e `gateway` são verificações pontuais sob as roles proprietárias atuais. Não equivalem, isoladamente, ao resultado cumulativo `data` ou `public-entry`. O resultado cumulativo fica no workflow reutilizável. A coordenação integral entre proprietários, a trava da operação e a retomada são escopo da REQ-08-10; o preparo do coordenador e sua integração estão em [environment-cycle.md](environment-cycle.md), com aceite real ainda pendente. Antes de liberar uma dependência, revalidar a mesma seleção congelada e evitar deploy/descarte concorrente. Um relatório é uma observação pontual, não monitoramento contínuo.

## Identidade de leitura

O bootstrap prepara `mecanica-{ambiente}-readiness-check-github`, exclusiva do repositório de Infraestrutura, Environment, branch correspondente e caminho reusable-readiness.yml. Ela lê apenas metadados dos recursos do ambiente; não recebe S3 de artefatos/estados, Secrets Manager, conteúdo DynamoDB/SQS, invocação Lambda, alteração de infraestrutura ou publicação de workflows. APIs com ID dinâmico exigem tags Project/Environment. As [tags de API Gateway](https://docs.aws.amazon.com/apigateway/latest/developerguide/apigateway-tagging-iam-policy.html) delimitam essas leituras.

A base concede [AmazonEKSViewPolicy](https://docs.aws.amazon.com/eks/latest/userguide/access-policy-permissions.html) somente nos namespaces dos cinco componentes, observability, database-init, default e smtp4dev. Não há edição, leitura de Secrets Kubernetes nem acesso administrativo de cluster. A verificação de namespaces usa a ServiceAccount default; a saúde de nós é observada pelo node group e pelos Deployments da plataforma, sem listar Nodes com privilégio de cluster.

GetFunctionConfiguration pode devolver configurações de ambiente em memória; o relatório seleciona somente estado/versão. Ele não copia Environment, credenciais, tokens, headers ou respostas completas. As três roles PostgreSQL recebem apenas GetParameter do initialization-target não secreto do próprio ambiente, para vincular a prova do Job à instância. Nenhum acesso a outro banco/Secret é acrescentado.

## Ordem de integração e próxima subida

1. Publicar/integrar Infraestrutura primeiro. Confirmar que o SHA exato contém o reutilizável, o verificador e os novos outputs/policies.
2. Integrar BancoDados e os quatro serviços, cujos checkouts/chamadores devem fixar esse SHA. OS inclui Compositor. Os callers de destroy dos serviços fixam a mesma revisão para limpar o recibo próprio. Se o merge reescrever o commit, atualizar todos os pins antes de integrá-los.
3. Na próxima subida autorizada, revisar/aplicar o bootstrap atualizado antes da base. A base cria a access entry/view policy do leitor. Os nomes das roles são determinados pelo bootstrap, sem nova variável GitHub obrigatória.
4. Executar BancoDados e os proprietários com essas revisões. Guardar os recibos. Os dados/filas de OS, Catálogo e Pagamento precisam ser provisionados pelos respectivos proprietários antes de seus deploys; o gate detecta ausência e não provisiona automaticamente.
5. Conferir `data`, `applications` e `public-entry` com o mesmo contrato congelado. Guardar os artefatos, as execuções e as revisões no Notion. Comprovar falhas controladas de pré-requisito somente numa rodada autorizada.

Para abrir o botão manual no GitHub Actions, registrar depois uma versão mínima de `verify-readiness.yml` na branch padrão, seguindo o padrão de stubs do projeto. A chamada reutilizável de base-provision funciona na revisão integrada de develop sem esse botão. Esta tarefa não altera main nem abre PR.

Toda recriação de Gateway exige conferir o endpoint e atualizar a URL do webhook Mercado Pago no ambiente correspondente, com stage e `/webhooks/mercado-pago`, antes de qualquer cobrança. Este gate não gera pagamentos. Qualquer nova cobrança exige aprovação explícita do usuário.

## Uso e relatório

Com credenciais da identidade apropriada, CA/kubeconfig do cluster correto e contrato revisado:

```sh
python3 -B operations/readiness.py applications --expected readiness-operation.json --report readiness.json
```

O workflow manual recebe `environment`, `stage` e o JSON em `expectations`. A seleção de branch/ambiente é verificada antes de OIDC; o JSON é validado antes das consultas. O artefato `readiness-<ambiente>-<etapa>-<run>-<attempt>` preserva o relatório também após falha do gate. Falhas anteriores de seleção/autenticação permanecem falhas da execução, sem relatório fictício de sucesso. O relatório contém expectativa/hash, revisões, identidade, horários, URL/tentativa quando em Actions e resultados por recurso/etapa. Ele não serve como prova da REQ-09-02: a negação OIDC entre namespaces precisa de sua própria execução.

Na validação pública, o verificador compara o [snapshot do deployment](https://docs.aws.amazon.com/apigateway/latest/api/API_GetDeployment.html), não apenas as rotas editáveis ainda não publicadas. Os parâmetros de caminho seguem a mesma normalização `{pathN}` de gateway/contracts.tf.

## Validação local

Requisitos existentes: Python com requirements-openapi-release.txt, Docker Desktop, kubectl, Bash e OpenSSL no PATH. Nenhuma credencial AWS é necessária para os testes.

```sh
python3 -B -m unittest discover -s operations -v
terraform -chdir=bootstrap fmt -check -recursive
terraform -chdir=bootstrap validate -no-color
terraform -chdir=bootstrap test -no-color
terraform -chdir=terraform fmt -check -recursive
terraform -chdir=terraform validate -no-color
terraform -chdir=terraform test -no-color
terraform -chdir=gateway fmt -check -recursive
terraform -chdir=gateway validate -no-color
terraform -chdir=gateway test -no-color
```

Os testes Terraform usam providers simulados existentes, com init local sem backend se necessário. O actionlint 1.7.12 exige somente as exceções já documentadas em [service-access.md](service-access.md) para os campos oficiais job.workflow_* e concurrency.queue de OS; shellcheck/pyflakes opcionais ficam desabilitados, e as guardas Bash são exercitadas. Os snippets Python de workflows são compilados e o produtor de recibo de BancoDados é executado com subprocessos simulados, sem AWS ou kubectl remoto.

[Evidências locais e aceite pendente](../docs/evidencias/req-09-12.md).
