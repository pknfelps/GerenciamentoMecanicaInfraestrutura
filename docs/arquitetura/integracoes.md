# Integrações HTTP, Invoke e SQS

[Visão geral](README.md) · [Topologia e rede](topologia.md) · [Saga](saga.md) · [SQS local](../../local/saga/README.md)

Os contratos pertencem ao serviço que os expõe ou publica. Este mapa reúne os participantes e destinos; os arquivos dos proprietários definem campos, operações e regras. Rotas públicas vêm de [public-routes.json](../../config/public-routes.json), e a mensageria vem de [sqs-queues.json](../../config/sqs-queues.json).

## HTTP e Invoke

| Origem → destino | Finalidade | Transporte / fonte |
| --- | --- | --- |
| Cliente/mecânico → Gateway → AuthFunction | Login, contas internas e código de acesso do cliente | HTTPS público e integração Lambda com versão numérica; [contrato Auth](https://github.com/pknfelps/GerenciamentoMecanicaServerless/blob/e5261d8520f3fb6423c28ed9ea3cbd7d4d652fb2/contracts/openapi.json). |
| Gateway → Lambda Authorizer | Validar o JWT nas operações protegidas e produzir contexto de identidade | Alias `live`, IAM de invocação, cache de autorização zero; [template Auth/Authorizer](https://github.com/pknfelps/GerenciamentoMecanicaServerless/blob/e5261d8520f3fb6423c28ed9ea3cbd7d4d652fb2/templates/auth.yaml). |
| Gateway → quatro APIs e Compositor | Operações públicas do mapa, incluindo webhook e consultas compostas | VPC Link/NLB/NodePort; [mapa e portas](../../config/public-routes.json), [caminho físico](topologia.md#entrada-pública-e-comunicação-interna). |
| Compositor → OS, Atendimento, Catálogo e Estoque, Pagamento | Detalhe da OS, fila operacional e busca por placa, complementando a leitura de OS | HTTPS/ServiceAccount; [Compositor](https://github.com/pknfelps/GerenciamentoMecanicaOS/blob/2261e440c1db02b216ca2dcf06a0768beb6bae9c/README.md#compositor-de-leitura). |
| OS → Atendimento | Consultar cliente/veículo e validar vínculo e situação cadastral | HTTPS; [contrato de Atendimento](https://github.com/pknfelps/GerenciamentoMecanicaAtendimento/blob/b3b78af4f9283dedbfbcaea5f3015227cfed74ab/contracts/http/v1/attendance.openapi.yaml). |
| OS → Catálogo e Estoque | Ajustar, consultar e bloquear a composição da reserva | HTTPS; [contrato de reservas](https://github.com/pknfelps/GerenciamentoMecanicaCatalogoEstoque/blob/5970c8f7f20e8499e9ec3fab03c3b6a7c6031079/contracts/http/v1/reservations.openapi.yaml). |
| Pagamento → Catálogo e Estoque | Conferir bloqueio e valores da reserva | HTTPS; mesmo contrato de reservas. |
| Pagamento → OS e Atendimento | Conferir titularidade, versão/estado da OS e cadastro do cliente | HTTPS; [consultas OS](https://github.com/pknfelps/GerenciamentoMecanicaOS/blob/2261e440c1db02b216ca2dcf06a0768beb6bae9c/contracts/http/v1/orders.openapi.yaml) e contrato de Atendimento. |
| Atendimento → AuthFunction | Sincronizar acesso após a alteração cadastral confirmada | Invoke privado com IAM, alias `live`; [integração de Atendimento](https://github.com/pknfelps/GerenciamentoMecanicaAtendimento/blob/b3b78af4f9283dedbfbcaea5f3015227cfed74ab/README.md#cadastro-e-leitura). |
| AuthFunction → EmailFunction | Enviar código de acesso para o cliente elegível | Invoke privado com IAM, alias `live`; [EmailFunction](https://github.com/pknfelps/GerenciamentoMecanicaServerless/blob/e5261d8520f3fb6423c28ed9ea3cbd7d4d652fb2/EmailFunction/README.md). |
| Pagamento → Mercado Pago / Mercado Pago → Gateway → Pagamento | Criar e consultar cobrança / receber e registrar notificação assinada | HTTPS; [webhook](https://github.com/pknfelps/GerenciamentoMecanicaPagamento/blob/221b7abc41546383f3c55fe9858fdfb7dca7cfc5/contracts/http/v1/mercado-pago-webhook.openapi.yaml). |

O receptor de negócio valida audiência e identidade Kubernetes via TokenReview nas chamadas internas; cada operação autoriza os chamadores previstos. A autenticação do usuário e a autenticação entre serviços têm contratos próprios. Consulte [identidades](../../kubernetes/workload-identity.md). Os destinos públicos desenhados dependem da seleção efetiva do Gateway; a documentação não afirma que todas as rotas estejam implantadas agora.

## Publicação direta nas filas dos consumidores

| Mensagem | Produtor | Consumidor / entrada |
| --- | --- | --- |
| `GenerateQuote` | OS | Pagamento |
| `QuoteIssued` | Pagamento | OS |
| `QuoteApproved` | Pagamento | OS |
| `PaymentConfirmed` | Pagamento | OS |
| `QuoteRejected` | Pagamento | Catálogo e Estoque |
| `QuoteChangesRequested` | Pagamento | Catálogo e Estoque |
| `CompensateQuote` | Pagamento | Catálogo e Estoque |
| `ReservationReleased` | Catálogo e Estoque | OS |
| `ReservationReopened` | Catálogo e Estoque | OS |
| `ReservationCompensated` | Catálogo e Estoque | OS |
| `RepairCompleted` | OS | Catálogo e Estoque |
| `ReservationCompleted` | Catálogo e Estoque | Pagamento |
| `SendEmail` | OS | EmailFunction (operacional, fora da coreografia da Saga) |

Cada consumidor provisiona sua entrada Standard e a respectiva DLQ. Em AWS os nomes começam com `mecanica-<ambiente>-`; no perfil local, com `mecanica-local-`. Atendimento e Compositor não possuem fila. O [mapa](../../config/sqs-queues.json) define cinco recebimentos antes da DLQ, retenção da entrada por quatro dias, DLQ por 14 dias, visibilidade de 60 segundos e long polling de 20 segundos. Os testes podem reduzir a visibilidade para acelerar os cenários e a restauram ao encerrar.

| Produtor | Contratos de mensagens e exemplos |
| --- | --- |
| OS | [Catálogo SQS de OS](https://github.com/pknfelps/GerenciamentoMecanicaOS/blob/2261e440c1db02b216ca2dcf06a0768beb6bae9c/contracts/sqs/README.md), incluindo a notificação operacional. |
| Catálogo e Estoque | [Catálogo SQS de Catálogo e Estoque](https://github.com/pknfelps/GerenciamentoMecanicaCatalogoEstoque/blob/5970c8f7f20e8499e9ec3fab03c3b6a7c6031079/contracts/sqs/README.md). |
| Pagamento | [Catálogo SQS de Pagamento](https://github.com/pknfelps/GerenciamentoMecanicaPagamento/blob/221b7abc41546383f3c55fe9858fdfb7dca7cfc5/contracts/sqs/README.md). |
| Consumidor Email | [Contrato de recebimento operacional](https://github.com/pknfelps/GerenciamentoMecanicaServerless/blob/e5261d8520f3fb6423c28ed9ea3cbd7d4d652fb2/contracts/sqs/README.md). |

A outbox persiste o evento na transação do proprietário. Reenvios preservam `message_id`; o consumidor confirma a mensagem depois do efeito persistido ou de identificar uma repetição/etapa superada. Uma dependência ainda não satisfeita não autoriza avançar a Saga. Use os [diagramas de sucesso e compensação](saga.md) e os [procedimentos de retomada](../../operations/saga-recovery.md) para decidir entre retentativa, redrive e compensação.

## Escopo da reprodução local

O perfil Docker fornece SQS com HTTPS e credenciais/CA temporárias do emulador. PostgreSQL, DynamoDB Local e SMTP4dev são preparados pelas respectivas suítes; o perfil não sobe o cluster Kubernetes ou o Gateway. Na integração da Saga, Atendimento e o provedor financeiro são simulados, e o consumo é conduzido por etapa. Nos testes operacionais de Email, o handler e SMTP são exercitados localmente; o poller gerenciado Lambda/SQS precisa de validação em Hom. [Comandos, relatórios e limites](../../local/saga/README.md).

Os links por SHA fixam as revisões locais conferidas em 15/12/2026 e precisam ser publicados para acesso no GitHub. Alterações em rotas, mensagens ou donos devem atualizar o mapa de origem, o contrato do proprietário e esta visão na mesma tarefa.
