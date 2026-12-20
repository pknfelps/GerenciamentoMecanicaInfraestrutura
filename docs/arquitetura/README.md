# Arquitetura da Fase 4

[README de Infraestrutura](../../README.md) · [REQ-11 no Notion](https://app.notion.com/p/40f90f7d0db681199162d4256afff4d2)

Esta é a visão geral dos quatro microsserviços, do Compositor e das funções de apoio da oficina. Cada proprietário mantém seu código, dados, contratos e operação. Este diretório conecta essas fontes ao desenho aprovado e aos procedimentos de reprodução local; o Notion mantém decisões, dependências e evidências de aceite.

## Por onde começar

| Visão | Pergunta que responde |
| --- | --- |
| [Topologia e propriedade](topologia.md) | Onde executa cada componente, quem administra sua IaC e quais recursos são descartáveis ou persistentes? |
| [Integrações HTTP, Invoke e SQS](integracoes.md) | Quem chama quem, qual transporte usa e quem publica/consome cada mensagem? |
| [Índice dos contratos SQS](integracoes.md#publicação-direta-nas-filas-dos-consumidores) | Qual produtor mantém o schema/exemplo de cada tipo, qual é a versão do formato e quem o consome? |
| [Saga da ordem de serviço](saga.md) | Como a OS avança, quando aguarda confirmação e como recusa, revisão e compensação preservam a consistência? |
| [Postman central da Fase 4](../../postman/README.md) | Como preparar a sessão e executar aprovação/pagamento/entrega, recusa e pedido de alteração pelo Gateway? |
| [Guia do SQS local](../../local/saga/README.md) | Como preparar o Docker, iniciar filas vazias, executar testes, localizar resultados e encerrar o perfil? |
| [Modelo de README e checklist de artefatos](../documentacao/README.md) | Como padronizar os quatro READMEs e vincular código, contratos, cobertura e deploy à versão entregue? |
| [Mapa público](../../config/public-routes.json) e [mapa de mensagens](../../config/sqs-queues.json) | Quais são as rotas, perfis, portas, destinos e parâmetros versionados usados pelas ferramentas? |
| [Retomada e redrive](../../operations/saga-recovery.md) | Como investigar e retomar outbox, notificações e mensagens sem trocar os identificadores da operação? |
| [Descarte](../../operations/environment-removal.md) e [trava por ambiente](../../operations/environment-lock.md) | Quais dependências liberam cada etapa e o que deve ser preservado no ciclo do ambiente? |

## Serviços, dados e repositórios

| Componente | Responsabilidade e dados próprios | Repositório / fonte |
| --- | --- | --- |
| Atendimento | Clientes e veículos em `mecanica_atendimento` (PostgreSQL); consulta cadastral para OS, Pagamento e Compositor; sincroniza acesso do cliente em Auth. Não possui fila. | [Atendimento](https://github.com/pknfelps/GerenciamentoMecanicaAtendimento); schema, imagem e manifestos do próprio serviço. |
| OS | Ciclo, levantamento, histórico e outbox em `mecanica_os` (PostgreSQL); entrada SQS e DLQ próprias. Mantém o estado que confirma o avanço da ordem. | [OS](https://github.com/pknfelps/GerenciamentoMecanicaOS); schema, imagem, manifestos e Terraform de filas. |
| Catálogo e Estoque | Catálogo, saldo, reservas e outbox em `mecanica_catalogo_estoque` (PostgreSQL); entrada SQS e DLQ próprias. Confirma os efeitos sobre os materiais. | [Catálogo e Estoque](https://github.com/pknfelps/GerenciamentoMecanicaCatalogoEstoque); schema, imagem, manifestos e Terraform de filas. |
| Pagamento | Versões de orçamento, decisões, cobranças, pagamentos, notificações e outbox em cinco tabelas DynamoDB e três índices; entrada SQS e DLQ próprias. | [Pagamento](https://github.com/pknfelps/GerenciamentoMecanicaPagamento); imagem, manifestos, tabelas/índices e filas. |
| Compositor | Consulta OS e complementa com Atendimento, Catálogo e Estoque e Pagamento; responde ao mecânico com a política de resposta parcial. Não possui banco ou fila. | [OS, unidade independente](https://github.com/pknfelps/GerenciamentoMecanicaOS); `Dockerfile.compositor`, imagem, namespace, identidade e pipelines próprios. |
| AuthFunction e Lambda Authorizer | Auth mantém a identidade em `mecanica_identity` (PostgreSQL) e emite JWT. Authorizer valida a entrada protegida no Gateway, com role própria. | [Serverless](https://github.com/pknfelps/GerenciamentoMecanicaServerless), stack SAM Auth. O SQL de Identidade ainda fica fisicamente em BancoDados. |
| EmailFunction | Envio de código por Invoke de Auth e e-mail operacional pela entrada SQS/DLQ de Email. SMTP4dev é captura privada e efêmera, sem entrega externa. | [Serverless](https://github.com/pknfelps/GerenciamentoMecanicaServerless), stack SAM Email. |
| Plataforma e observabilidade | Rede/EKS/NLB/Gateway/Collector por ambiente; bootstrap, imagens/artefatos e configuração New Relic persistentes. | [Infraestrutura](../../README.md), [matriz de IaC e operação](topologia.md#quem-provisiona-e-opera). |
| Bancos PostgreSQL | Uma instância RDS por ambiente, databases e papéis separados. Serviços extraídos instalam seus próprios schemas. | [BancoDados](https://github.com/pknfelps/GerenciamentoMecanicaBancoDados); RDS e Job administrativo. |

O RDS é compartilhado pela infraestrutura; os databases e papéis são exclusivos dos respectivos donos. Não há leitura direta do banco de outro serviço. O cliente é correlacionado por UUID, a reserva usa o UUID da OS e o orçamento possui versões. Pagamento usa somente DynamoDB. Os detalhes de rede, IAM, manifests e fontes por commit estão em [topologia](topologia.md).

## Visão lógica das integrações

```mermaid
flowchart LR
    U["Oficina / cliente"] -->|"HTTPS"| GW["REST Gateway — Infraestrutura"]
    GW --> AUTH["AuthFunction e Authorizer — Serverless"]
    GW --> A["Atendimento"]
    GW --> O["OS"]
    GW --> C["Catálogo e Estoque"]
    GW --> P["Pagamento"]
    GW --> CO["Compositor — repo OS, workload próprio"]
    CO -->|"Leituras HTTPS"| A
    CO -->|"Leituras HTTPS"| O
    CO -->|"Leituras HTTPS"| C
    CO -->|"Leituras HTTPS"| P
    O -->|"HTTPS: cliente e veículo"| A
    O -->|"HTTPS: ajuste e bloqueio"| C
    P -->|"HTTPS: reserva"| C
    P -->|"HTTPS: titularidade e estado"| O
    P -->|"HTTPS: cadastro"| A
    A -->|"Invoke: sincroniza acesso"| AUTH
    AUTH -->|"Invoke: código"| EMAIL["EmailFunction — Serverless"]
    O -->|"SQS: e-mail operacional"| EMAIL
    P -->|"HTTPS: cobrança e consulta"| MP["Mercado Pago"]
    MP -->|"HTTPS: webhook público"| GW
```

As setas do Gateway representam destinos do contrato completo. A implantação efetiva pode selecionar o legado, o piloto de Hom ou o mapa completo; o [diagrama físico](topologia.md#implantação-e-caminhos-de-rede) mostra VPC Link, NLB, NodePorts e ClusterIP. APIs internas usam HTTPS 8443 e tokens de ServiceAccount com audiência por receptor/TokenReview; Invoke usa IAM, e o webhook tem validação de assinatura própria. [Contratos e matriz por transporte](integracoes.md).

## Coreografia e confirmações

A Saga é coreografada: cada proprietário aplica a transação local e publica a confirmação que permite a próxima etapa. A escolha acompanha os efeitos já distribuídos entre OS, Catálogo e Estoque e Pagamento e mantém a decisão de cada efeito junto aos seus dados. A alteração e a mensagem de saída são persistidas juntas na outbox; as mensagens SQS podem se repetir, e o consumidor deduplica o processamento e verifica as referências/estado antes de transicionar.

```mermaid
flowchart LR
    O["OS: diagnóstico concluído"] -->|"GenerateQuote"| P["Pagamento: emite orçamento"]
    P -->|"QuoteIssued"| W["OS: aguarda decisão do cliente"]
    W --> D{"Decisão"}
    D -->|"Aprovação / QuoteApproved"| E["OS: execução e conclusão técnica"]
    E -->|"RepairCompleted"| C["Catálogo e Estoque: consome a reserva"]
    C -->|"ReservationCompleted"| CH["Pagamento: inicia cobrança"]
    CH -->|"PaymentConfirmed após conferir o crédito"| DEL["OS: aguarda entrega"]
    D -->|"Recusa / QuoteRejected"| REL["Catálogo e Estoque: libera materiais"]
    REL -->|"ReservationReleased"| ENDOS["OS: encerra"]
    D -->|"Alteração / QuoteChangesRequested"| RE["Catálogo e Estoque: reabre reserva"]
    RE -->|"ReservationReopened"| DIAG["OS: retorna ao diagnóstico"]
    P -.->|"Emissão inviável / CompensateQuote"| COMP["Catálogo e Estoque: concilia e confirma a reserva"]
    COMP -->|"ReservationCompensated"| DIAG
```

As decisões do cliente são recebidas em Pagamento e geram as mensagens correspondentes. OS só avança após a confirmação do proprietário responsável: conclusão técnica não inicia cobrança antes de `ReservationCompleted`, e compensação não retorna ao diagnóstico antes de `ReservationCompensated`. Recusa definitiva libera a reserva; pedido de alteração a reabre mantendo os materiais reservados. Falha/expiração da cobrança preserva o consumo confirmado e exige recuperação financeira conforme o estado.

O [fluxo completo da Saga](saga.md) detalha a espera pela decisão, as transações, a recuperação da mesma emissão, a compensação, a idempotência e os resultados `REOPENED`/`ABSENT`. O [guia operacional](../../operations/saga-recovery.md) descreve investigação e comandos; o [guia local](../../local/saga/README.md) conecta os cenários às suítes e aos relatórios. A coreografia de negócio e a coordenação de deploy/descarte são responsabilidades diferentes; o planejamento do ciclo operacional permanece nas tarefas REQ-08/REQ-09.

## Reprodução e evidências

Comece pelo [guia do SQS local](../../local/saga/README.md). Ele separa o smoke do transporte, os testes de cada consumidor, a integração da Saga e o caminho operacional de Email. As suítes compartilham filas; execute-as sequencialmente e recrie o perfil entre rodadas. Atendimento e Compositor usam suas próprias suítes HTTP e não consomem as filas da Saga.

Os resultados locais são TRX e logs em diretório explícito, associados aos SHAs dos checkouts. Eles não certificam roteamento do Gateway, IAM AWS, Lambda/SQS gerenciado, capacidade ou ciclo integrado. Esses aceites dependem de Hom provisionado. O [mapa de topologia](topologia.md#rastreabilidade-e-limites-do-aceite) e as tarefas do Notion distinguem implementação, publicação e evidência de execução.

O [índice de Sistema](https://github.com/pknfelps/GerenciamentoMecanicaSistema/tree/develop/docs/arquitetura) conserva os registros da entrega anterior. A visão geral da Fase 4 está centralizada aqui, conforme a REQ-11, com os contratos específicos mantidos pelos produtores e consumidores. Esta consolidação de 15/12/2026 usa a topologia da REQ-09-16 e a Saga da REQ-05-06; a publicação dos commits e das evidências de entrega segue o fluxo próprio de revisão.
