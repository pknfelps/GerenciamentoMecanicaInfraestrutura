# Saga da ordem de serviço

[Visão geral](README.md) · [Topologia e proprietários](topologia.md) · [Integrações e contratos](integracoes.md) · [SQS local e relatórios](../../local/saga/README.md)

A Saga usa coreografia. OS, Catálogo e Estoque e Pagamento reagem aos eventos de negócio que lhes cabem. Cada produtor grava a alteração local e a mensagem de saída na mesma transação. O consumidor aplica apenas a etapa permitida para o estado e as referências da operação. Essa escolha aproveita o encadeamento já definido entre os serviços e mantém a coordenação perto de quem pode confirmar cada efeito.

As mensagens seguem diretamente para a fila SQS Standard do consumidor, conforme o [mapa de rotas](../../config/sqs-queues.json). As outboxes permitem retomar a publicação depois da confirmação local. As confirmações assíncronas habilitam a próxima etapa quando ela depende de um efeito em outro banco.

## Participantes e transações locais

| Participante | Responsabilidade | O que confirma na transação local |
| --- | --- | --- |
| Atendimento | Mantém clientes e veículos no PostgreSQL. Na abertura, fornece por HTTP os dados que OS usa para validar a existência dos registros, o cadastro ativo e o vínculo cliente–veículo. | As consultas usadas na abertura fornecem os dados cadastrais. A criação da OS é gravada pelo serviço OS. |
| OS | Mantém o andamento, o histórico, os identificadores e as quantidades do levantamento no PostgreSQL. | Grava o estado e o histórico junto com a mensagem de saída ou o recebimento da confirmação quando aplicável. A conclusão do diagnóstico grava `WaitingForQuote` e `GenerateQuote`. A conclusão do reparo grava `WaitingForPayment` e `RepairCompleted`. |
| Catálogo e Estoque | Mantém catálogo, saldo e reservas no PostgreSQL. A reserva fixa as quantidades e os valores de referência. | Grava operações de ajuste e bloqueio com seus resultados. Nos eventos de revisão, recusa, compensação e fim de reparo, grava o efeito sobre a reserva, o registro do consumo da mensagem e a confirmação de saída. |
| Pagamento | Mantém versões do orçamento, decisões, cobranças, tentativas e notificações no DynamoDB. | Grava a emissão, a decisão e o encerramento com suas mensagens de saída. Recupera a cobrança com a referência original quando o resultado da criação é incerto. A confirmação financeira registra o crédito verificado e `PaymentConfirmed` na mesma transação. |

Pagamento consulta a order no Mercado Pago para confirmar o resultado financeiro. O Compositor reúne dados para consulta enquanto OS mantém o status e o histórico que comprovam o avanço da Saga.

## Da abertura à entrega

```mermaid
sequenceDiagram
    actor M as Mecânico
    participant O as OS
    participant A as Atendimento
    participant E as Catálogo e Estoque
    participant P as Pagamento
    actor C as Cliente
    participant MP as Mercado Pago

    M->>O: Abre a OS com os UUIDs do cliente e do veículo
    O->>A: HTTP · consulta cliente e veículo separadamente
    A-->>O: Dados para validar existência, cadastro ativo e vínculo
    O->>O: Valida e registra a OS em Received
    M->>O: Inicia o diagnóstico
    O->>O: Registra InDiagnosis

    M->>O: Ajusta serviços e materiais no diagnóstico
    O->>E: HTTP · atualiza a reserva
    E-->>O: Confirma a composição e as quantidades
    M->>O: Conclui o diagnóstico
    O->>E: HTTP · confere e bloqueia a reserva
    E-->>O: Confirma LOCKED
    O->>O: Registra WaitingForQuote
    O--)P: SQS · GenerateQuote
    P->>E: HTTP · confere o bloqueio e lê os preços da reserva
    E-->>P: Itens e valores fixados no diagnóstico
    P->>P: Emite a versão do orçamento
    P--)O: SQS · QuoteIssued
    O->>O: Registra WaitingForApproval

    Note over O,P: Orçamento aberto até a decisão do cliente<br/>Reserva bloqueada durante a espera

    alt Cliente aprova
        C->>P: Aprova a versão do orçamento
        P--)O: SQS · QuoteApproved
        O->>O: Registra WaitingForExecution
        M->>O: Inicia o reparo
        O->>O: Registra InExecution
        M->>O: Conclui o reparo
        O->>O: Registra WaitingForPayment
        O--)E: SQS · RepairCompleted
        E->>E: Consome os materiais e conclui a reserva
        E--)P: SQS · ReservationCompleted
        P->>MP: HTTPS · cria a cobrança com QR dinâmico
        C->>P: Consulta a cobrança vigente
        P-->>C: QR e vencimento
        C->>MP: Paga pelo QR
        MP->>P: HTTPS · notifica a mudança na cobrança
        P-->>MP: HTTP 200 após validar e registrar o aviso
        P->>MP: HTTPS · consulta a cobrança em segundo plano
        MP-->>P: Estado e dados da transação
        P->>P: Confere vínculo, valor integral e moeda
        P--)O: SQS · PaymentConfirmed
        O->>O: Registra WaitingForDelivery
        M->>O: Confirma a entrega
        O->>O: Registra Delivered
    else Cliente pede alterações
        C->>P: Solicita revisão do orçamento
        P--)E: SQS · QuoteChangesRequested
        E->>E: Reabre a reserva e mantém os materiais reservados
        E--)O: SQS · ReservationReopened
        O->>O: Registra InDiagnosis
    else Cliente recusa definitivamente
        C->>P: Recusa o orçamento
        P--)E: SQS · QuoteRejected
        E->>E: Libera os materiais reservados
        E--)O: SQS · ReservationReleased
        O->>O: Registra Finished
    end
```

## Retorno ao diagnóstico após falha de emissão

```mermaid
flowchart TD
    F["Falha na emissão do orçamento<br/>OS em WaitingForQuote"] --> D{"É possível recuperar<br/>a mesma emissão?"}

    D -->|Sim| R["Retomar GenerateQuote com o mesmo message_id<br/>Após cinco tentativas, usar o redrive a partir da DLQ"]
    D -->|O bloqueio original se tornou inviável| OP["Operador executa compensate-quote<br/>com order_id e operation_id"]

    OP --> V{"Pagamento já emitiu<br/>essa versão?"}
    V -->|Sim| OK["Recuperar a emissão registrada"]
    V -->|Não| AB["Pagamento encerra a solicitação<br/>e grava CompensateQuote na outbox"]

    AB -->|SQS · CompensateQuote| E{"Catálogo e Estoque<br/>verifica a reserva e o saldo"}
    E -->|Bloqueio corresponde| RE["Reabre a reserva e mantém os materiais reservados"]
    E -->|Reserva ausente e saldo reconciliado| AU["Confirma a ausência da reserva"]
    E -->|Bloqueio divergente ou saldo sem conciliação| AN["Segue para análise operacional pela DLQ"]

    RE -->|SQS · ReservationCompensated REOPENED| OS["OS confere versão e bloqueio<br/>e registra InDiagnosis"]
    AU -->|SQS · ReservationCompensated ABSENT| OS
    AB -.-> RD["Redrive de GenerateQuote<br/>preserva o encerramento"]
    OS --> M["Mecânico revisa ou recria a reserva<br/>e conclui o diagnóstico novamente"]
```

A compensação reabre a reserva correspondente e conserva as quantidades já reservadas. Se a reserva estiver ausente, Catálogo e Estoque só confirma `ABSENT` depois de conciliar o estoque reservado com as reservas ativas. OS permanece em `WaitingForQuote` até receber a confirmação para a versão e o bloqueio vigentes. A próxima conclusão do diagnóstico usa um novo bloqueio e solicita a próxima versão.

## Esperas e retomadas

| Etapa | Condição de avanço ou recuperação |
| --- | --- |
| Ajuste ou bloqueio da reserva | Um timeout deixa a operação pendente. A nova ação do mecânico reenvia o mesmo `operation_id` e recupera o resultado se Catálogo e Estoque já tiver confirmado a operação. |
| `WaitingForQuote` | `QuoteIssued` para a versão e o bloqueio vigentes confirma a emissão. Se a emissão se tornar inviável, `ReservationCompensated` correspondente confirma o retorno ao diagnóstico. |
| `WaitingForApproval` | O orçamento fica aberto até a decisão do cliente, com a reserva bloqueada. A aprovação libera a execução. A recusa encerra a OS com `ReservationReleased`, e o pedido de alteração retorna ao diagnóstico com `ReservationReopened`. |
| `WaitingForPayment` | `ReservationCompleted` confirma o consumo e libera o início da cobrança. Uma falha de criação ou a expiração do QR mantém o consumo e o estado da OS. A recuperação da cobrança segue as condições do guia operacional. `PaymentConfirmed` da versão aprovada libera a entrega. |

A outbox tenta publicar até cinco vezes com o mesmo `message_id` e registra `FAILED` ao esgotar o limite. No consumo, as mensagens com falha seguem a política da fila e podem ser encaminhadas à DLQ após cinco recebimentos. O redrive preserva o identificador de negócio do corpo. Cada consumidor confere a referência e o estado antes de aplicar a transição, e registra o processamento para deduplicar reentregas. [Guia operacional de retomada, compensação e redrive](../../operations/saga-recovery.md).

Use `order_id` para acompanhar os logs estruturados dos três serviços. Cruze `message_id`, `operation_id`, `quote_version` e `charge_id` conforme a etapa. Em `WaitingForQuote`, confira `retry`, a contagem de recebimentos e a DLQ. Um registro `quote_issued` indica a emissão em Pagamento. O estado muda quando OS consome o `QuoteIssued` correspondente. [Amostras correlacionadas da REQ-05-05](https://app.notion.com/p/42490f7d0db68117a8eac657c85b2aa5).

## Contratos e validação

- Os contratos versionados descrevem cada mensagem e seus campos obrigatórios. [OS](https://github.com/pknfelps/GerenciamentoMecanicaOS/blob/58675de73d84824f76e96353151fd7c5b338a3f1/contracts/sqs/README.md) · [Catálogo e Estoque](https://github.com/pknfelps/GerenciamentoMecanicaCatalogoEstoque/blob/35358f336cd2e742242e41e0a66ec23b5a2318a7/contracts/sqs/README.md) · [Pagamento](https://github.com/pknfelps/GerenciamentoMecanicaPagamento/blob/2782ce9c656d4db1141d26022ff98cd3bc720d7e/contracts/sqs/README.md).
- A compensação começa em `CompensateQuote` e volta para OS em `ReservationCompensated`, com resultado `REOPENED` ou `ABSENT`. [Esquema da compensação](https://github.com/pknfelps/GerenciamentoMecanicaPagamento/blob/2782ce9c656d4db1141d26022ff98cd3bc720d7e/contracts/sqs/v1/CompensateQuote.schema.json) · [Esquema da confirmação](https://github.com/pknfelps/GerenciamentoMecanicaCatalogoEstoque/blob/35358f336cd2e742242e41e0a66ec23b5a2318a7/contracts/sqs/v1/ReservationCompensated.schema.json).
- A rodada local usa PostgreSQL e DynamoDB Local com SQS no AWS Emulator. A suíte integrada cobre a espera pela decisão, recusa, revisão, timeout com retentativa, redrive, compensação e recuperação financeira até `WaitingForDelivery`, com o provedor financeiro simulado. [Perfil local da Saga](../../local/saga/README.md) · [Comando da suíte integrada](https://github.com/pknfelps/GerenciamentoMecanicaPagamento/blob/2782ce9c656d4db1141d26022ff98cd3bc720d7e/README.md#verifica%C3%A7%C3%A3o-integrada-da-saga) · [Resultados da REQ-05-04](https://app.notion.com/p/42490f7d0db681e09e9feacfe4489bd7).
- As evidências em Hom são reunidas na tarefa de validação da Saga. [REQ-05-07](https://app.notion.com/p/42490f7d0db681fa9e1dc4f67db44c7a).
- A visão geral da Fase 4 integra este fluxo ao mapa dos repositórios e à topologia de implantação. [REQ-11-06](https://app.notion.com/p/42490f7d0db681f29fe7f00861740dbd).
