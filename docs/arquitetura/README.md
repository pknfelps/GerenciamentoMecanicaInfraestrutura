# Arquitetura da Fase 4

Esta é a visão geral dos serviços e dos recursos compartilhados da oficina. As regras de negócio e os procedimentos de cada proprietário ficam em seu repositório; o Notion mantém as decisões, dependências e evidências de aceite.

| Visão | Conteúdo |
| --- | --- |
| [Topologia e propriedade](topologia.md) | Implantação AWS/Kubernetes, recursos por ambiente e persistentes, bancos/filas por serviço, caminhos de rede, identidades, repositórios e ordem operacional. |
| [Saga da ordem de serviço](saga.md) | Coreografia, transações locais, chamadas HTTP, mensagens e caminhos de sucesso, revisão, recusa e compensação. |
| [Mapa de entrada pública](../../config/public-routes.json) | Métodos, rotas, perfis, destinos, listeners e NodePorts. |
| [Mapa de filas e mensagens](../../config/sqs-queues.json) | Consumidores/proprietários de entrada e DLQ e destinos de publicação. |
| [Descarte e retomada](../../operations/environment-removal.md) | Pré-requisitos de remoção, relatórios de bloqueio, fronteiras do plano e preservação da camada persistente. |
| [Trava por ambiente](../../operations/environment-lock.md) | Contrato condicional no S3 e recuperação operacional. |
| [Recuperação da Saga](../../operations/saga-recovery.md) | Retomada autorizada da outbox e notificações. |

## Repositórios

| Proprietário | Repositório e entregáveis |
| --- | --- |
| Plataforma, Gateway e observabilidade | [Infraestrutura](../../README.md): Terraform, bootstrap, manifestos da base e workflows reutilizáveis. |
| RDS, databases e papéis | [BancoDados](https://github.com/pknfelps/GerenciamentoMecanicaBancoDados): Terraform, SQL de provisionamento e Job administrativo. |
| Atendimento | [Atendimento](https://github.com/pknfelps/GerenciamentoMecanicaAtendimento): imagem, API, schema e manifestos próprios. |
| Ordens e Compositor independente | [OS](https://github.com/pknfelps/GerenciamentoMecanicaOS): duas imagens e pipelines de workload, schema de OS e filas. |
| Catálogo, saldo e reservas | [Catálogo e Estoque](https://github.com/pknfelps/GerenciamentoMecanicaCatalogoEstoque): imagem, schema, filas e manifestos. |
| Orçamentos, cobrança e pagamentos | [Pagamento](https://github.com/pknfelps/GerenciamentoMecanicaPagamento): imagem, tabelas/índices DynamoDB, filas e manifestos. |
| Identidade e entrega de e-mail | [Serverless](https://github.com/pknfelps/GerenciamentoMecanicaServerless): AuthFunction, Authorizer e EmailFunction em duas stacks SAM. |

A [matriz de propriedade](topologia.md#quem-provisiona-e-opera) liga cada recurso à IaC e ao operador. O [índice de Sistema](https://github.com/pknfelps/GerenciamentoMecanicaSistema/tree/develop/docs/arquitetura) conserva os registros da entrega anterior; a composição atual da Fase 4 é documentada aqui conforme a [REQ-11](https://app.notion.com/p/40f90f7d0db681199162d4256afff4d2).

## Estado da documentação

Mapa conferido contra código local em 15/12/2026 na REQ-09-16. As revisões e os limites estão em [topologia](topologia.md): coexistência legada e seleção do Gateway não significam que o mapa completo esteja implantado. Os aceites em Hom de rede, isolamento, capacidade e ciclo integrado continuam nas tarefas próprias. Esta documentação pode ser lida e validada com o ambiente AWS desmontado.
