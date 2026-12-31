# Coordenação do ambiente — REQ-08-10

O workflow `environment-cycle.yml` coordena os workflows proprietários. Ele registra sete revisões, mantém uma única trava S3 por ambiente, aguarda resultados verificáveis e libera apenas as etapas cujas dependências passaram. O preparo local não representa aceite de subida ou descarte em Hom.

## Contrato e modos

O [exemplo sintético](../config/environment-cycle.example.json) mostra o contrato completo do CLI. Substituir os sete SHAs pelos commits completos nas pontas de develop/Hom ou main/Prd, já integrados e revisados. O input `revisions` do workflow recebe somente o objeto `revisions`; ambiente e operação têm inputs próprios. OS também identifica Compositor; Serverless identifica Auth, Authorizer e Email. Não usar tags, SHAs abreviados, revisões de branches de feature nem o SHA de Infra como revisão de todos os serviços.

| Modo | Efeito |
|---|---|
| `plan` (padrão) | Valida contrato e gera o grafo/artefato; não autentica App/AWS, adquire trava nem dispara proprietários |
| `run` | Confere as sete pontas, adquire a trava e inicia uma operação nova |
| `resume` | Carrega o checkpoint por UUID e retoma o mesmo contrato, conferindo revisões, trava, execução anterior e evidências |

`provision` e `update` usam o mesmo grafo idempotente. Update reaplica os planos aprovados e os deploys da seleção nova; não permite substituição/remoção de filas ou tabelas pelo modo `provision-resources`. Uma migração que exija destruição de dados precisa de decisão e plano próprios. Não há reset de banco/seed por iniciativa do coordenador. Cada serviço continua responsável pelo seu schema; BancoDados administra apenas sua própria inicialização.

O plano pode ser inspecionado offline, sem credenciais:

```sh
python3 -B operations/cycle.py plan --plan config/environment-cycle.example.json --report cycle-plan.json
```

## Ordem da subida e atualização

```mermaid
flowchart TD
  B[Base] --> BR[Prontidão da base]
  BR --> D[BancoDados]
  BR --> R[Recursos OS / Catálogo / Pagamento]
  BR --> E[Email]
  D --> A[Auth e Authorizer]
  E --> A
  D --> S[Atendimento / OS / Catálogo]
  R --> S
  R --> P[Pagamento]
  S --> C[Compositor]
  A --> C
  C --> DR[Prontidão dos dados]
  S --> DR
  P --> DR
  E --> DR
  DR --> AR[Prontidão das aplicações]
  A --> AR
  AR --> G[Gateway]
  G --> PR[Prontidão pública]
```

O grafo executável em `cycle_model.py` discrimina cada proprietário: Atendimento depende de BancoDados; OS/Catálogo também de suas filas; Pagamento de suas filas/tabelas; Compositor de Atendimento/OS/Catálogo/Auth. No máximo quatro filhos ficam ativos simultaneamente. Cada gate cumulativo recebe revisões, digests, hashes e versões vindos dos artefatos das execuções exatas. Não preenche expectativas copiando o ambiente observado para fazê-lo passar. Os gates e seus limites estão em [readiness.md](readiness.md).

Os serviços passam pela verificação de CI do PR integrado já existente. `deploy.yml` de OS/Catálogo/Pagamento ganha `provision-resources`: plano Terraform do proprietário, validação do limite, Environment de aprovação, aplicação do mesmo plano salvo e prova de filas/tabelas prontas. O coordenador não aplica esses recursos com a role da base. Ambiente, nomes, conta/região e endereços Terraform são validados; alterações destrutivas e recursos compartilhados são recusados.

## Ordem do descarte

1. Gateway e prova `gateway-removed`.
2. Cinco workloads e Auth/Authorizer; etapa `consumers-removed` executa a verificação `email-prereqs`. Ela exige workloads/Auth/Authorizer ausentes e permite Email presente para a etapa seguinte. A verificação mais restritiva `consumers-removed` continua exigindo todas as funções ausentes quando chamada pelos proprietários dos dados.
3. Email; prova `email-removed`, incluindo sua infraestrutura de consumo.
4. Dados/filas de OS, Catálogo e Pagamento e BancoDados; prova `base-ready` para remoção.
5. Base; prova `base-removed`.

Os próprios workflows de destroy mantêm planos aprovados, verificações e os limites da [política de remoção](removal-policy.json). Bootstrap, buckets/artefatos, ECR, IAM e New Relic persistentes não participam do grafo de destruição. A access entry de leitura de prontidão, criada pela base, também consta no limite de descarte da base.

A [continuidade após descarte parcial](environment-cycle-partial-removal.md) documenta como concluir pelos proprietários quando uma correção muda o SHA de Infraestrutura depois de o Gateway já ter sido removido.

## Trava, checkpoints e retomada

- A trava `locks/<ambiente>.json` usa criação condicional e liberação por ETag. O coordenador transmite o recibo aos filhos; eles verificam revisão/operação, sem adquirir uma segunda trava e sem liberar a do pai.
- Entradas proprietárias avulsas também adquirem/verificam essa trava. Só liberam um recibo adquirido pela mesma execução/tentativa, após sucesso. Falha ou cancelamento preserva a trava para conferência do operador. Não há timeout que a apague automaticamente.
- Checkpoints `operations/<ambiente>/<UUID>.json` são gravados antes de POST, com revisão, hash do contrato/inputs, etapa, run ID/URL, resultado e fatos selecionados. Criação usa If-None-Match; atualização usa o último ETag. Histórico e recibos não são apagados pelo coordenador.
- A API de dispatch retorna o run ID na [versão REST 2026-03-10](https://docs.github.com/en/rest/actions/workflows?apiVersion=2026-03-10). POST não tem retry automático. Resposta sem ID, timeout ou interrupção deixa a etapa inconclusiva; não se escolhe a execução mais recente da lista.
- Cada filho precisa corresponder ao repositório, branch, SHA, arquivo de workflow, evento manual, primeira tentativa e `run-name` `cycle:<UUID>:<etapa>`. Rerun externo não substitui essa prova.
- Falha/inconclusão suspende novos disparos. Filhos já ativos continuam; o coordenador não os cancela silenciosamente. Antes de recuperar ou liberar uma trava, conferir que todos terminaram e que não há operação Terraform/CloudFormation/Kubernetes em andamento.
- Para `resume`, fornecer exatamente ambiente/operação/revisões/UUID originais. `recovery_runs` é um objeto etapa → run ID explicitamente verificado para um despacho inconclusivo. IDs históricos não podem servir como execução nova. Se não há execução comprovável, investigar o proprietário e encerrar a operação/trava mediante decisão do operador; o coordenador não repete um POST incerto.
- `retry_steps` é uma lista de etapas comprovadamente falhas e terminadas. `recovery_reason` registra a conferência de estado pelo proprietário, com 10–500 caracteres, sem segredo. Sucessos mutantes não são repetidos; gates de leitura são refeitos na retomada. Erro de validação local ou SHA que exige correção de código demanda nova operação após resolver a anterior.
- Se qualquer branch avançar, a operação para. Não alterar SHAs dentro de um checkpoint. Conferir os filhos/estado, encerrar a operação anterior/liberar condicionalmente sua trava e iniciar outra seleção revisada; preservar o registro anterior.
- O controlador trabalha em janelas de até 40 minutos para não ultrapassar as credenciais de uma hora. Antes de expirar, registra e dispara uma continuação `resume`, enfileirada no mesmo grupo por ambiente. Cada janela obtém credenciais novas. Aprovações humanas continuam pendentes até decisão; rejeição bloqueia a operação. Interromper a continuação exige tratar também os filhos e a trava, não apenas cancelar o controlador.
- Liberação final interrompida pode ser retomada: confirma novamente os filhos concluídos e só remove a trava da própria operação. Nunca remove uma trava nova de outro ciclo.

O relatório local/artifact é evidência. O checkpoint S3 condicional é a fonte da retomada; não editar o JSON para forçar sucesso. Não colocar credenciais, headers, SQL completo ou payloads de pagamento na justificativa/artefatos. O leitor seleciona JSON de metadados com tamanho limitado; não extrai ZIPs no filesystem nem lê os planos, logs brutos ou pacotes das funções. Downloads por URL assinada nunca recebem o token GitHub.

## Configuração e integração antes do uso real

1. Revisar/integrar Infraestrutura primeiro, mantendo o commit exato acessível. Integrar os seis proprietários com todos os pins para esse SHA. Se o merge reescrever o commit, atualizar os pins antes de integrar os consumidores. OS inclui Compositor.
2. Registrar `environment-cycle.yml` e `verify-readiness.yml` na main para habilitar dispatch. Seguir o padrão de entradas mínimas da main que orientam selecionar develop para Hom e não executam Prod. O manual de prontidão passa a ser `verify-readiness`; o job OIDC continua em `reusable-readiness` porque [job_workflow_ref exige workflow reutilizável](https://docs.github.com/en/actions/how-tos/secure-your-work/security-harden-deployments/oidc-with-reusable-workflows). Nenhuma alteração de main é feita por esta preparação.
3. Criar/instalar um GitHub App privado somente nos sete repositórios, com Contents read e Actions write. Configurar `COORDINATOR_APP_CLIENT_ID` como variável e `COORDINATOR_APP_PRIVATE_KEY` como Secret do Environment de Infraestrutura. A chave só é passada à action fixada para gerar um token de instalação temporário; não entra em S3/artefatos. A criação/configuração do App não foi executada nesta tarefa. [Referência de autenticação](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/making-authenticated-api-requests-with-a-github-app-in-a-github-actions-workflow).
4. Actions write concede capacidade relevante sobre os sete repositórios; proteger e rotacionar a chave e revisar a instalação. O adaptador limita as rotas a branch, dispatch, runs e artefatos; não chama API de aprovação, merge, cancelamento ou Secrets. Conservar Environments protegidos e revisores de planos. Esse limite do código não reduz, por si só, a permissão técnica do token fora do adaptador.
5. Na próxima subida autorizada, revisar o plano e aplicar o bootstrap atualizado antes do ciclo. Ele cria a role coordenadora limitada aos recibos/checkpoints S3, permite as travas dos proprietários, leitura de trava pela publicação CI e criação/atualização das filas/tabelas próprias. Não há nova leitura de Secrets nem permissão de deploy na role coordenadora. As policies estão preparadas localmente, ainda não aplicadas.
6. Capturar os sete SHAs atuais e executar primeiro `plan`. Depois de revisão/autorização, `run` em develop/Hom. Conferir aprovações e guardar runs/relatórios. Não manter deploy automático concorrente durante o ciclo; a trava recusa outra operação.
7. Após provisionar/recriar o Gateway, conferir o endpoint, stage e `/webhooks/mercado-pago` e lembrar de atualizar a URL no Mercado Pago Developers antes de testes de pagamento. Gerar nova cobrança somente após aprovação explícita para aquela geração.

Prd tem contrato separado e guardas main/Prd; os stubs atuais de main não representam autorização de execução real. Esta rodada não configura App, aplica IAM, dispara workflows nem cria cobranças.

## Validação e aceite

Executar a suíte completa `python3 -B -m unittest discover -s operations -v` e fmt/validate/test das unidades bootstrap, terraform e gateway (providers simulados). Nos proprietários, validar YAML/actionlint, contratos de inputs/pins, ordem dos checkouts e Bash dos jobs. Serverless também executa `python3 -B -m unittest discover -s scripts/serverless -p 'test_*.py' -v` com Bash/jq. Nenhum código de aplicação/SQL é alterado nesta REQ.

As simulações exercitam grafos provision/update/destroy, paralelismo, falhas, branch avançada, trava perdida, POST ambíguo, evidência ausente, rerun divergente, retomada e liberação interrompida. Não comprovam OIDC/IAM/App reais, disponibilidade, integração entre runs nem preservação efetiva de recursos na AWS. Esses aceites e uma falha controlada/retomada ficam para o próximo ciclo autorizado de Hom, junto à REQ-08-12. [Evidências locais](../docs/evidencias/req-08-10.md).
