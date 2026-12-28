# Integrações HTTP, Invoke e SQS

[Visão geral](README.md) · [Topologia e rede](topologia.md) · [Saga](saga.md) · [SQS local](../../local/saga/README.md)

Os contratos pertencem ao serviço que os expõe ou publica. Este mapa reúne os participantes e destinos; os arquivos dos proprietários definem campos, operações e regras. Rotas públicas vêm de [public-routes.json](../../config/public-routes.json), e a mensageria vem de [sqs-queues.json](../../config/sqs-queues.json).

## HTTP e Invoke

| Origem → destino | Finalidade | Transporte / fonte |
| --- | --- | --- |
| Cliente/mecânico → Gateway → AuthFunction | Login, contas internas e código de acesso do cliente | HTTPS público e integração Lambda com versão numérica; [contrato Auth](https://github.com/pknfelps/GerenciamentoMecanicaServerless/blob/61a5fa24a28a3ec52b3f283cca0a9d9d5679eef8/contracts/openapi.json). |
| Gateway → Lambda Authorizer | Validar o JWT nas operações protegidas e produzir contexto de identidade | Alias `live`, IAM de invocação, cache de autorização zero; [template Auth/Authorizer](https://github.com/pknfelps/GerenciamentoMecanicaServerless/blob/61a5fa24a28a3ec52b3f283cca0a9d9d5679eef8/templates/auth.yaml). |
| Gateway → quatro APIs e Compositor | Operações públicas do mapa, incluindo webhook e consultas compostas | VPC Link/NLB/NodePort; [mapa e portas](../../config/public-routes.json), [caminho físico](topologia.md#entrada-pública-e-comunicação-interna). |
| Compositor → OS, Atendimento, Catálogo e Estoque, Pagamento | Detalhe da OS, fila operacional e busca por placa, complementando a leitura de OS | HTTPS/ServiceAccount; [Compositor](https://github.com/pknfelps/GerenciamentoMecanicaOS/blob/2261e440c1db02b216ca2dcf06a0768beb6bae9c/README.md#compositor-de-leitura). |
| OS → Atendimento | Consultar cliente/veículo e validar vínculo e situação cadastral | HTTPS; [contrato de Atendimento](https://github.com/pknfelps/GerenciamentoMecanicaAtendimento/blob/b3b78af4f9283dedbfbcaea5f3015227cfed74ab/contracts/http/v1/attendance.openapi.yaml). |
| OS → Catálogo e Estoque | Ajustar, consultar e bloquear a composição da reserva | HTTPS; [contrato de reservas](https://github.com/pknfelps/GerenciamentoMecanicaCatalogoEstoque/blob/5970c8f7f20e8499e9ec3fab03c3b6a7c6031079/contracts/http/v1/reservations.openapi.yaml). |
| Pagamento → Catálogo e Estoque | Conferir bloqueio e valores da reserva | HTTPS; mesmo contrato de reservas. |
| Pagamento → OS e Atendimento | Conferir titularidade, versão/estado da OS e cadastro do cliente | HTTPS; [consultas OS](https://github.com/pknfelps/GerenciamentoMecanicaOS/blob/2261e440c1db02b216ca2dcf06a0768beb6bae9c/contracts/http/v1/orders.openapi.yaml) e contrato de Atendimento. |
| Atendimento → AuthFunction | Sincronizar acesso após a alteração cadastral confirmada | Invoke privado com IAM, alias `live`; [integração de Atendimento](https://github.com/pknfelps/GerenciamentoMecanicaAtendimento/blob/b3b78af4f9283dedbfbcaea5f3015227cfed74ab/README.md#cadastro-e-leitura). |
| AuthFunction → EmailFunction | Enviar código de acesso para o cliente elegível | Invoke privado com IAM, alias `live`; [EmailFunction](https://github.com/pknfelps/GerenciamentoMecanicaServerless/blob/61a5fa24a28a3ec52b3f283cca0a9d9d5679eef8/EmailFunction/README.md). |
| Pagamento → Mercado Pago / Mercado Pago → Gateway → Pagamento | Criar e consultar cobrança / receber e registrar notificação assinada | HTTPS; [webhook](https://github.com/pknfelps/GerenciamentoMecanicaPagamento/blob/221b7abc41546383f3c55fe9858fdfb7dca7cfc5/contracts/http/v1/mercado-pago-webhook.openapi.yaml). |

O receptor de negócio valida audiência e identidade Kubernetes via TokenReview nas chamadas internas; cada operação autoriza os chamadores previstos. A autenticação do usuário e a autenticação entre serviços têm contratos próprios. A REQ-03-22 retira a validação JWT local dos cinco componentes: o Gateway sobrescreve o contexto de usuário aceito só em HTTP/8080 com ingresso restrito ao NLB; HTTPS/8443 conserva ServiceAccount/TokenReview e não aceita esse contexto. [Contrato e aceite pendente](../evidencias/req-03-22-contexto-gateway.md). Consulte [identidades](../../kubernetes/workload-identity.md). Os destinos públicos desenhados dependem da seleção efetiva do Gateway; a documentação não afirma que todas as rotas estejam implantadas agora.

## Publicação direta nas filas dos consumidores

Este é o **índice dos 13 contratos SQS** da revisão conferida em 16/12/2026: 12 mensagens de negócio da Saga e `SendEmail` operacional. O produtor mantém o schema e o exemplo; as referências abaixo fixam o commit completo desse repositório. Tipo, produtor e fila de destino correspondem ao [mapa de roteamento](../../config/sqs-queues.json).

`schema_version` identifica o formato da mensagem; todos os formatos indexados são **v1**. Não é a `quote_version`, que identifica uma versão de orçamento, nem uma versão/UUID próprios da reserva. Uma nova proposta não muda automaticamente a versão do contrato.

| Mensagem | Produtor | Consumidor / entrada | schema_version | Schema no produtor | Exemplo no produtor |
| --- | --- | --- | --- | --- | --- |
| `GenerateQuote` | OS | Pagamento / `pagamento-inbox` | `1` | [Schema v1](https://github.com/pknfelps/GerenciamentoMecanicaOS/blob/784cf373b9372e844794b877b0b58320317ff933/contracts/sqs/v1/GenerateQuote.schema.json) | [JSON v1](https://github.com/pknfelps/GerenciamentoMecanicaOS/blob/784cf373b9372e844794b877b0b58320317ff933/contracts/sqs/v1/GenerateQuote.example.json) |
| `QuoteIssued` | Pagamento | OS / `os-inbox` | `1` | [Schema v1](https://github.com/pknfelps/GerenciamentoMecanicaPagamento/blob/633caa15253f70071d3164974ded3e4a693e3dde/contracts/sqs/v1/QuoteIssued.schema.json) | [JSON v1](https://github.com/pknfelps/GerenciamentoMecanicaPagamento/blob/633caa15253f70071d3164974ded3e4a693e3dde/contracts/sqs/v1/QuoteIssued.example.json) |
| `QuoteApproved` | Pagamento | OS / `os-inbox` | `1` | [Schema v1](https://github.com/pknfelps/GerenciamentoMecanicaPagamento/blob/633caa15253f70071d3164974ded3e4a693e3dde/contracts/sqs/v1/QuoteApproved.schema.json) | [JSON v1](https://github.com/pknfelps/GerenciamentoMecanicaPagamento/blob/633caa15253f70071d3164974ded3e4a693e3dde/contracts/sqs/v1/QuoteApproved.example.json) |
| `PaymentConfirmed` | Pagamento | OS / `os-inbox` | `1` | [Schema v1](https://github.com/pknfelps/GerenciamentoMecanicaPagamento/blob/633caa15253f70071d3164974ded3e4a693e3dde/contracts/sqs/v1/PaymentConfirmed.schema.json) | [JSON v1](https://github.com/pknfelps/GerenciamentoMecanicaPagamento/blob/633caa15253f70071d3164974ded3e4a693e3dde/contracts/sqs/v1/PaymentConfirmed.example.json) |
| `QuoteRejected` | Pagamento | Catálogo e Estoque / `catalogo-estoque-inbox` | `1` | [Schema v1](https://github.com/pknfelps/GerenciamentoMecanicaPagamento/blob/633caa15253f70071d3164974ded3e4a693e3dde/contracts/sqs/v1/QuoteRejected.schema.json) | [JSON v1](https://github.com/pknfelps/GerenciamentoMecanicaPagamento/blob/633caa15253f70071d3164974ded3e4a693e3dde/contracts/sqs/v1/QuoteRejected.example.json) |
| `QuoteChangesRequested` | Pagamento | Catálogo e Estoque / `catalogo-estoque-inbox` | `1` | [Schema v1](https://github.com/pknfelps/GerenciamentoMecanicaPagamento/blob/633caa15253f70071d3164974ded3e4a693e3dde/contracts/sqs/v1/QuoteChangesRequested.schema.json) | [JSON v1](https://github.com/pknfelps/GerenciamentoMecanicaPagamento/blob/633caa15253f70071d3164974ded3e4a693e3dde/contracts/sqs/v1/QuoteChangesRequested.example.json) |
| `CompensateQuote` | Pagamento | Catálogo e Estoque / `catalogo-estoque-inbox` | `1` | [Schema v1](https://github.com/pknfelps/GerenciamentoMecanicaPagamento/blob/633caa15253f70071d3164974ded3e4a693e3dde/contracts/sqs/v1/CompensateQuote.schema.json) | [JSON v1](https://github.com/pknfelps/GerenciamentoMecanicaPagamento/blob/633caa15253f70071d3164974ded3e4a693e3dde/contracts/sqs/v1/CompensateQuote.example.json) |
| `ReservationReleased` | Catálogo e Estoque | OS / `os-inbox` | `1` | [Schema v1](https://github.com/pknfelps/GerenciamentoMecanicaCatalogoEstoque/blob/06daa923ad98962f6a769f84083874e88ae6fb7f/contracts/sqs/v1/ReservationReleased.schema.json) | [JSON v1](https://github.com/pknfelps/GerenciamentoMecanicaCatalogoEstoque/blob/06daa923ad98962f6a769f84083874e88ae6fb7f/contracts/sqs/v1/ReservationReleased.example.json) |
| `ReservationReopened` | Catálogo e Estoque | OS / `os-inbox` | `1` | [Schema v1](https://github.com/pknfelps/GerenciamentoMecanicaCatalogoEstoque/blob/06daa923ad98962f6a769f84083874e88ae6fb7f/contracts/sqs/v1/ReservationReopened.schema.json) | [JSON v1](https://github.com/pknfelps/GerenciamentoMecanicaCatalogoEstoque/blob/06daa923ad98962f6a769f84083874e88ae6fb7f/contracts/sqs/v1/ReservationReopened.example.json) |
| `ReservationCompensated` | Catálogo e Estoque | OS / `os-inbox` | `1` | [Schema v1](https://github.com/pknfelps/GerenciamentoMecanicaCatalogoEstoque/blob/06daa923ad98962f6a769f84083874e88ae6fb7f/contracts/sqs/v1/ReservationCompensated.schema.json) | [JSON v1](https://github.com/pknfelps/GerenciamentoMecanicaCatalogoEstoque/blob/06daa923ad98962f6a769f84083874e88ae6fb7f/contracts/sqs/v1/ReservationCompensated.example.json) |
| `RepairCompleted` | OS | Catálogo e Estoque / `catalogo-estoque-inbox` | `1` | [Schema v1](https://github.com/pknfelps/GerenciamentoMecanicaOS/blob/784cf373b9372e844794b877b0b58320317ff933/contracts/sqs/v1/RepairCompleted.schema.json) | [JSON v1](https://github.com/pknfelps/GerenciamentoMecanicaOS/blob/784cf373b9372e844794b877b0b58320317ff933/contracts/sqs/v1/RepairCompleted.example.json) |
| `ReservationCompleted` | Catálogo e Estoque | Pagamento / `pagamento-inbox` | `1` | [Schema v1](https://github.com/pknfelps/GerenciamentoMecanicaCatalogoEstoque/blob/06daa923ad98962f6a769f84083874e88ae6fb7f/contracts/sqs/v1/ReservationCompleted.schema.json) | [JSON v1](https://github.com/pknfelps/GerenciamentoMecanicaCatalogoEstoque/blob/06daa923ad98962f6a769f84083874e88ae6fb7f/contracts/sqs/v1/ReservationCompleted.example.json) |
| `SendEmail` | OS | EmailFunction / `email-operacional-inbox` | `1` | [Schema v1](https://github.com/pknfelps/GerenciamentoMecanicaOS/blob/784cf373b9372e844794b877b0b58320317ff933/contracts/sqs/v1/SendEmail.schema.json) | [JSON v1](https://github.com/pknfelps/GerenciamentoMecanicaOS/blob/784cf373b9372e844794b877b0b58320317ff933/contracts/sqs/v1/SendEmail.example.json) |

Cada consumidor provisiona sua entrada Standard e a respectiva DLQ. Em AWS os nomes começam com `mecanica-<ambiente>-`; no perfil local, com `mecanica-local-`. Atendimento e Compositor não possuem fila. O [mapa](../../config/sqs-queues.json) define cinco recebimentos antes da DLQ, retenção da entrada por quatro dias, DLQ por 14 dias, visibilidade de 60 segundos e long polling de 20 segundos. Os testes podem reduzir a visibilidade para acelerar os cenários e a restauram ao encerrar.

### Revisões dos proprietários e leitores

| Participante | Revisão conferida | Catálogo e leitor do consumidor |
| --- | --- | --- |
| OS | `784cf373b9372e844794b877b0b58320317ff933` | [Catálogo do produtor](https://github.com/pknfelps/GerenciamentoMecanicaOS/blob/784cf373b9372e844794b877b0b58320317ff933/contracts/sqs/README.md) · [Leitor v1](https://github.com/pknfelps/GerenciamentoMecanicaOS/blob/784cf373b9372e844794b877b0b58320317ff933/src/GerenciamentoMecanicaOS/Infrastructure/Messaging/OrderSqsMessage.cs) |
| Catálogo e Estoque | `06daa923ad98962f6a769f84083874e88ae6fb7f` | [Catálogo do produtor](https://github.com/pknfelps/GerenciamentoMecanicaCatalogoEstoque/blob/06daa923ad98962f6a769f84083874e88ae6fb7f/contracts/sqs/README.md) · [Leitor v1](https://github.com/pknfelps/GerenciamentoMecanicaCatalogoEstoque/blob/06daa923ad98962f6a769f84083874e88ae6fb7f/src/GerenciamentoMecanicaCatalogoEstoque/Infrastructure/Messaging/ReservationSqsMessage.cs) |
| Pagamento | `633caa15253f70071d3164974ded3e4a693e3dde` | [Catálogo do produtor](https://github.com/pknfelps/GerenciamentoMecanicaPagamento/blob/633caa15253f70071d3164974ded3e4a693e3dde/contracts/sqs/README.md) · [Leitor v1](https://github.com/pknfelps/GerenciamentoMecanicaPagamento/blob/633caa15253f70071d3164974ded3e4a693e3dde/src/GerenciamentoMecanicaPagamento/Infrastructure/Messaging/PaymentSqsMessage.cs) |
| EmailFunction | `61a5fa24a28a3ec52b3f283cca0a9d9d5679eef8` | [Recebimento operacional](https://github.com/pknfelps/GerenciamentoMecanicaServerless/blob/61a5fa24a28a3ec52b3f283cca0a9d9d5679eef8/contracts/sqs/README.md) · [Leitor v1](https://github.com/pknfelps/GerenciamentoMecanicaServerless/blob/61a5fa24a28a3ec52b3f283cca0a9d9d5679eef8/EmailFunction/Contracts/OperationalEmailSqsMessage.cs) |

Os schemas de `SendEmail` pertencem a **OS**, mesmo que o handler e o leitor estejam em Serverless. A mensagem transporta `budget_available` ou `status_changed`; o envio do código de acesso por Invoke é outro contrato, não uma rota SQS adicional. [Invocação privada da EmailFunction](https://github.com/pknfelps/GerenciamentoMecanicaServerless/blob/61a5fa24a28a3ec52b3f283cca0a9d9d5679eef8/EmailFunction/README.md).

### Contratos nos fluxos da arquitetura

| Fluxo | Encadeamento dos contratos |
| --- | --- |
| Emissão após diagnóstico | OS → `GenerateQuote` → Pagamento → `QuoteIssued` → OS. |
| Aprovação, reparo e quitação | Pagamento → `QuoteApproved` → OS → `RepairCompleted` → Catálogo e Estoque → `ReservationCompleted` → Pagamento → `PaymentConfirmed` → OS. |
| Pedido de revisão | Pagamento → `QuoteChangesRequested` → Catálogo e Estoque → `ReservationReopened` → OS. |
| Recusa definitiva | Pagamento → `QuoteRejected` → Catálogo e Estoque → `ReservationReleased` → OS. |
| Compensação da emissão | Pagamento → `CompensateQuote` → Catálogo e Estoque → `ReservationCompensated` → OS, com `REOPENED` ou `ABSENT`. |
| Aviso operacional | OS → `SendEmail` → EmailFunction; não é confirmação de negócio para avançar a Saga. |

Os [diagramas](saga.md) detalham as ações síncronas e as esperas entre essas mensagens. A cobrança aguarda `ReservationCompleted`; o retorno ao diagnóstico por compensação aguarda `ReservationCompensated`; a entrega aguarda `PaymentConfirmed`.

### Envelope, evolução e reentregas

Os 13 contratos exigem `message_id`, `message_type`, `schema_version` e `order_id`. Os campos de correlação específicos, como `operation_id`, `lock_operation_id`, `quote_version` e `charge_id`, seguem o schema de cada tipo. `message_id` identifica a mensagem de negócio e é preservado nas retentativas/redrive; não é o identificador de recebimento do transporte.

Os schemas usam JSON Schema Draft 2020-12 e permitem atributos adicionais compatíveis. Leitores v1 aceitam os campos opcionais declarados e sinalizam tipo/versão desconhecidos. Para mudança incompatível, publique um formato novo e implante primeiro o consumidor que lê ambas as versões, preservando a janela de retenção/redrive. Versão desconhecida ou payload inválido não confirma o efeito da etapa; segue a recuperação prevista pelo consumidor/fila.


A outbox persiste o evento na transação do proprietário. Reenvios preservam `message_id`; o consumidor confirma a mensagem depois do efeito persistido ou de identificar uma repetição/etapa superada. Uma dependência ainda não satisfeita não autoriza avançar a Saga. Use os [diagramas de sucesso e compensação](saga.md) e os [procedimentos de retomada](../../operations/saga-recovery.md) para decidir entre retentativa, redrive e compensação.

## Escopo da reprodução local

O perfil Docker fornece SQS com HTTPS e credenciais/CA temporárias do emulador. PostgreSQL, DynamoDB Local e SMTP4dev são preparados pelas respectivas suítes; o perfil não sobe o cluster Kubernetes ou o Gateway. Na integração da Saga, Atendimento e o provedor financeiro são simulados, e o consumo é conduzido por etapa. Nos testes operacionais de Email, o handler e SMTP são exercitados localmente; o poller gerenciado Lambda/SQS precisa de validação em Hom. [Comandos, relatórios e limites](../../local/saga/README.md).

A matriz HTTP/Invoke parte da conferência de 15/12/2026; o índice SQS e seus leitores fixam as revisões locais conferidas em 16/12/2026. As revisões SQS dos produtores e leitores já estão publicadas e foram conferidas pela API do GitHub. A publicação deste índice em Infraestrutura segue o fluxo do repositório; as fontes não comprovam uma release ou um deploy em Hom. Alterações em rotas, mensagens ou donos devem atualizar o mapa de origem, o contrato do proprietário e esta visão na mesma tarefa.
