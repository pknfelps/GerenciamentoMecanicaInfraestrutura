# SQS local da Saga

[Visão geral da arquitetura](../../docs/arquitetura/README.md) · [Integrações](../../docs/arquitetura/integracoes.md) · [Saga e compensações](../../docs/arquitetura/saga.md)

Este é o guia central do perfil Docker de SQS. O [inicializador](sqs.py) usa o AWS Emulator e o [mapa versionado](../../config/sqs-queues.json) para criar as entradas Standard e DLQs de OS, Catálogo e Estoque e Pagamento. `--include-email` acrescenta a fila operacional da EmailFunction. O endpoint é `https://127.0.0.1:9297`, conta local `000000000000`, região `us-east-1`, com telemetria desativada.

## Pré-requisitos e diretórios

- Docker com engine de contêineres Linux e Compose v2 já iniciado. `docker info` deve responder antes da rodada.
- Python 3 e AWS CLI v2 no PATH. Para as suítes, SDK .NET 10, acesso às fontes NuGet e imagens Testcontainers.
- Porta local 9297 livre. O Compose publica somente em loopback; as suítes deste guia executam no host.
- Checkouts lado a lado, com os nomes `GerenciamentoMecanicaInfraestrutura`, `GerenciamentoMecanicaOS`, `GerenciamentoMecanicaCatalogoEstoque` e `GerenciamentoMecanicaPagamento`. A integração de Pagamento referencia os projetos/SQLs dos dois serviços irmãos. Atendimento e Serverless são necessários para suas próprias suítes.

Os comandos abaixo são PowerShell, executados na raiz de **Infraestrutura**. Em shells que usam `python3`, substitua somente o nome do executável Python. Os caminhos de projeto são relativos a essa raiz. Cada `up` reconstrói a imagem com `--pull --no-cache` e recria o emulador, descartando a rodada anterior; execute uma suíte por vez, com a mesma revisão dos contratos, e não compartilhe o perfil com outro consumidor ativo.

O [Dockerfile](Dockerfile.aws-emulator) usa Amazon Linux 2023 e o pacote oficial LTS `latest` do AWS Emulator para amd64/arm64. A imagem não está fixada por digest/versão do emulador; registre a imagem e os SHAs quando guardar evidências. Credenciais e CA ficam temporariamente em `.aws-emulator/saga/`, ignorado pelo Git. Não copie esses arquivos para o repositório ou para os relatórios.

## 1. Conferir as ferramentas e iniciar o transporte

```powershell
docker info
docker compose version
python --version
aws --version
dotnet --version

New-Item -ItemType Directory -Force artifacts/saga-local | Out-Null
python local/saga/sqs.py up --include-email --smoke 2>&1 | Tee-Object artifacts/saga-local/sqs-smoke.log
if ($LASTEXITCODE -ne 0) { throw 'Falha no smoke do SQS local.' }
$env:SAGA_SQS_TEST_MANIFEST = (Resolve-Path .aws-emulator/saga/endpoints.json).Path
```

O inicializador espera o HTTPS responder com a CA da instância, confirma a conta local, exige filas vazias e verifica os atributos contra o mapa. O manifesto só é publicado depois de a preparação e o smoke terminarem. O smoke envia/recebe/confirma `QuoteIssued`, `QuoteRejected` e `GenerateQuote`; em Pagamento, confere cinco recebimentos, DLQ e `StartMessageMoveTask` de volta à origem, preservando o `message_id` do corpo. `--include-email` cria e confere também as filas de Email; o smoke não executa o handler nem SMTP.

Resultado esperado: código de saída zero, linhas de envio/recebimento/confirmação, DLQ e redrive, e `.aws-emulator/saga/endpoints.json` criado. Não executar consumidores enquanto o smoke ainda estiver rodando. Para iniciar somente as três filas da Saga, use `python local/saga/sqs.py up`; para filas sem o smoke, use `up --include-email`.

## 2. Entender o manifesto e escolher a suíte

| Campo | Uso |
| --- | --- |
| `endpoint`, `region` | Endereço HTTPS local e região de assinatura. |
| `credentials_file`, `config_file`, `ca_bundle` | Caminhos absolutos das credenciais/configuração/CA dessa instância. Não são credenciais da conta AWS do projeto. |
| `queues` | URL e ARN da entrada/DLQ por consumidor; `email` só existe com `--include-email`. |
| `routes` | Tipo de mensagem e URL do destino, derivados do mapa. |
| `max_receive_count` | Limite de recebimentos verificado no redrive. |

As suítes SQS .NET leem `SAGA_SQS_TEST_MANIFEST`, carregam as credenciais e confiam na CA apenas no cliente local, validando host/conta. Não é necessário desabilitar validação TLS nem instalar essa CA globalmente. As variáveis do ambiente AWS do host não devem substituir os arquivos da instância; o inicializador limpa as variáveis `AWS_*` no subprocesso do AWS CLI e usa endpoint, região e CA explícitos. Ao recriar o perfil, os arquivos mudam: reabra as conexões dos clientes e atualize a variável do manifesto.

| Rodada | Projeto / filtro | O que prepara ou comprova |
| --- | --- | --- |
| OS | `../GerenciamentoMecanicaOS/tests/GerenciamentoMecanicaOS.Tests`, `TestCategory=AwsEmulator` | PostgreSQL descartável e integração de outbox/consumo, retomada e notificação operacional. Use `--include-email`. |
| Catálogo e Estoque | `../GerenciamentoMecanicaCatalogoEstoque/tests/GerenciamentoMecanicaCatalogoEstoque.Tests`, `TestCategory=AwsEmulator` | PostgreSQL descartável e publicação/consumo das confirmações da reserva. |
| Pagamento | `../GerenciamentoMecanicaPagamento/tests/GerenciamentoMecanicaPagamento.Tests`, `TestCategory=AwsEmulator` | DynamoDB Local e publicação/consumo SQS do serviço. |
| Saga integrada | Mesmo projeto de Pagamento, `-p:SagaIntegration=true`, `TestCategory=SagaIntegration` | PostgreSQL e DynamoDB Local reais, outboxes/SQS e transições coordenadas pelas confirmações; Atendimento e provedor financeiro simulados. |
| Email operacional | `../GerenciamentoMecanicaServerless/EmailFunctionTests` | SMTP4dev descartável, handler e SQS com `--include-email`; o evento/poller é conduzido pelo teste. Pré-requisitos de restore no README de Serverless. |
| Atendimento / Compositor | Suítes próprias dos respectivos repositórios | HTTP/persistência ou composição com fontes simuladas; não consomem as filas deste perfil. |

Sem o manifesto, os testes dependentes de SQS podem ficar **ignorados**; saída global verde com testes ignorados não comprova essa integração. Falta de `queues.email` indica que a rodada precisa ser recriada com `--include-email`. PostgreSQL, DynamoDB Local e SMTP4dev são criados pelas suítes; o Compose deste perfil contém somente o emulador SQS.

## 3. Executar uma rodada e guardar os resultados

O exemplo abaixo executa a Saga integrada a partir da raiz de Infraestrutura. Ele usa o perfil já iniciado no passo 1. Para executar outra suíte, encerre/recrie o perfil e substitua a linha `dotnet test` por uma das alternativas abaixo.

```powershell
$sagaResults = Join-Path (Get-Location) 'artifacts/saga-local'
New-Item -ItemType Directory -Force $sagaResults | Out-Null
try {
    $env:SAGA_SQS_TEST_MANIFEST = (Resolve-Path .aws-emulator/saga/endpoints.json).Path
    dotnet test ../GerenciamentoMecanicaPagamento/tests/GerenciamentoMecanicaPagamento.Tests -c Release -p:SagaIntegration=true --filter TestCategory=SagaIntegration --logger 'trx;LogFileName=saga-integration.trx' --results-directory $sagaResults 2>&1 | Tee-Object (Join-Path $sagaResults 'saga-integration.log')
    if ($LASTEXITCODE -ne 0) { throw 'Falha na suíte integrada; consulte TRX e log.' }
}
finally {
    python local/saga/sqs.py down
    Remove-Item Env:SAGA_SQS_TEST_MANIFEST -ErrorAction SilentlyContinue
}
```

Alternativas para rodadas separadas, com o perfil `up --include-email` já iniciado e `$sagaResults` definido:

```powershell
dotnet test ../GerenciamentoMecanicaOS/tests/GerenciamentoMecanicaOS.Tests -c Release --filter TestCategory=AwsEmulator --logger 'trx;LogFileName=os-sqs.trx' --results-directory $sagaResults
dotnet test ../GerenciamentoMecanicaCatalogoEstoque/tests/GerenciamentoMecanicaCatalogoEstoque.Tests -c Release --filter TestCategory=AwsEmulator --logger 'trx;LogFileName=catalogo-sqs.trx' --results-directory $sagaResults
dotnet test ../GerenciamentoMecanicaPagamento/tests/GerenciamentoMecanicaPagamento.Tests -c Release --filter TestCategory=AwsEmulator --logger 'trx;LogFileName=pagamento-sqs.trx' --results-directory $sagaResults
dotnet test ../GerenciamentoMecanicaServerless/EmailFunctionTests -c Release --logger 'trx;LogFileName=email-operacional.trx' --results-directory $sagaResults
```

Escolha **uma** linha por rodada e use o mesmo `try/finally` do exemplo para conferir a saída e encerrar o perfil, com nomes de relatório distintos. O projeto EmailFunctionTests referencia somente a função Email e suas dependências NuGet; a preparação do ambiente Invoke/SAM descrita no README de Serverless pertence a outro ensaio. Não execute OS, Email ou a integração da Saga simultaneamente: elas compartilham filas e podem consumir mensagens umas das outras. O fluxo automatizado de cobertura usa `up --include-email` na revisão fixada do workflow, conforme [CI reutilizável](../../.github/workflows/reusable-dotnet-coverage.yml); seus artefatos têm contrato próprio.

## 4. Localizar e interpretar as evidências

| Arquivo ou saída | Interpretação |
| --- | --- |
| `artifacts/saga-local/sqs-smoke.log` | Resultado da preparação e do smoke de transporte, incluindo DLQ/redrive. |
| `artifacts/saga-local/*.trx` | Quantidade de testes aprovados, falhos e ignorados, nomes dos cenários e diagnósticos. Ausência de testes da categoria ou testes ignorados não comprova a rodada. |
| `artifacts/saga-local/saga-integration.log` | Saída da suíte, com logs estruturados e correlações de `order_id`, `message_id`, `operation_id`, `quote_version` e `charge_id` conforme o cenário. |
| `.aws-emulator/saga/endpoints.json` | Manifesto de conexão transitório; não é relatório de aceite e é removido no `down`. |

Guarde junto ao relatório o comando, data, versão do SDK e SHAs dos checkouts usados. Para registrar a imagem do emulador sem imprimir credenciais, com o perfil ativo use:

```powershell
docker compose -f local/saga/compose.yaml -p mecanica-saga --profile saga images --format json
git rev-parse HEAD
git -C ../GerenciamentoMecanicaOS rev-parse HEAD
git -C ../GerenciamentoMecanicaCatalogoEstoque rev-parse HEAD
git -C ../GerenciamentoMecanicaPagamento rev-parse HEAD
```

Os exemplos fixam nomes de relatório; copie os resultados para um diretório de rodada antes de repeti-los, para não sobrescrever evidências. As instruções de cobertura permanecem nos READMEs dos serviços. TRX/log da integração não substitui o relatório de cobertura nem os requisitos de recepção de telemetria ou deploy em Hom.

## 5. Encerrar e diagnosticar

```powershell
python local/saga/sqs.py down
Remove-Item Env:SAGA_SQS_TEST_MANIFEST -ErrorAction SilentlyContinue
```

`down` encerra somente o projeto Compose `mecanica-saga` e remove manifesto, credenciais, configuração e CA locais. As filas ficam no processo/tmpfs do contêiner e são descartadas. Não remove os relatórios de `artifacts/saga-local`. Um `up` que falha após iniciar o contêiner tenta encerrá-lo e limpar os arquivos; falhas de build/Docker devem ser corrigidas e a limpeza confirmada pelo comando `down`.

| Sintoma | Conferência |
| --- | --- |
| Docker indisponível ou modo Windows | Inicie o engine Linux e confirme `docker info` antes do perfil. |
| Falha de download/build | Confira rede para ECR público e `downloads.aws.com`; a imagem usa o pacote LTS mais recente a cada build. |
| Porta 9297 ocupada | Identifique o processo/projeto antes de iniciar; não encerre um contêiner de outra tarefa. |
| Falha de CA/credenciais ou manifesto antigo | Recrie o perfil e refaça a conexão com os novos arquivos, mantendo validação TLS. |
| Mensagem inesperada, teste interferindo ou fila não vazia | Encerre os consumidores, use `down` e reinicie uma rodada isolada. |
| Projeto irmão ausente | Confira os nomes/diretórios lado a lado e os pré-requisitos do README do serviço. |
| Testes SQS ignorados | Confira caminho absoluto do manifesto, existência do arquivo, filtro e presença de `queues.email` quando necessário. |

## Fontes específicas e limites

- [OS: publicador e testes](https://github.com/pknfelps/GerenciamentoMecanicaOS/blob/2261e440c1db02b216ca2dcf06a0768beb6bae9c/README.md#publicador-da-outbox), [Compositor](https://github.com/pknfelps/GerenciamentoMecanicaOS/blob/2261e440c1db02b216ca2dcf06a0768beb6bae9c/README.md#compositor-de-leitura).
- [Catálogo e Estoque: execução e testes](https://github.com/pknfelps/GerenciamentoMecanicaCatalogoEstoque/blob/5970c8f7f20e8499e9ec3fab03c3b6a7c6031079/README.md#testes).
- [Pagamento: integração da Saga](https://github.com/pknfelps/GerenciamentoMecanicaPagamento/blob/221b7abc41546383f3c55fe9858fdfb7dca7cfc5/README.md#verificação-integrada-da-saga).
- [Atendimento: HTTP e PostgreSQL](https://github.com/pknfelps/GerenciamentoMecanicaAtendimento/blob/b3b78af4f9283dedbfbcaea5f3015227cfed74ab/README.md#testes).
- [EmailFunction: testes operacionais SQS/SMTP](https://github.com/pknfelps/GerenciamentoMecanicaServerless/blob/e5261d8520f3fb6423c28ed9ea3cbd7d4d652fb2/EmailFunctionTests/OperationalEmailTransportTests.cs), [build e testes de Serverless](https://github.com/pknfelps/GerenciamentoMecanicaServerless/blob/e5261d8520f3fb6423c28ed9ea3cbd7d4d652fb2/README.md#build-testes-e-publish-locais).

O perfil valida transporte SQS e permite exercitar persistência e regras em contêineres locais. Não comprova IAM AWS, Gateway/NLB, Kubernetes/TokenReview, conectividade real do provedor ou o poller gerenciado Lambda/SQS. Na Saga integrada o consumo é conduzido pelo teste e Atendimento/provedor financeiro são simulados; nos testes Email, SMTP é real local e o evento/poller é simulado. A evidência integrada do ambiente permanece nas tarefas de Hom. Os links fixam commits locais conferidos e dependem da publicação dessas revisões no GitHub.
