# Modelo de README e checklist de entrega

[Arquitetura da Fase 4](../arquitetura/README.md) · [REQ-11](https://app.notion.com/p/40f90f7d0db681199162d4256afff4d2) · [REQ-11-01](https://app.notion.com/p/42490f7d0db681e2b0e4e949d3368679)

Este diretório padroniza os READMEs de Atendimento, OS, Catálogo e Estoque e Pagamento. O [modelo](modelo-readme.md) segue as seis seções aprovadas, e a [checklist](checklist-artefatos.md) relaciona cada item à fonte e à evidência que devem ser conferidas na versão entregue.

## Como aplicar

Copie o bloco Markdown do modelo para o README raiz do serviço. Substitua todos os marcadores `{{...}}`, ajuste os comandos ao projeto e mantenha as seis seções principais nesta ordem:

1. Responsabilidade.
2. Arquitetura e integrações.
3. Como executar localmente.
4. Contratos da API.
5. Build e deploy.
6. Testes e evidências.

Distribua o conteúdo específico já existente entre essas seções, usando subseções para regras de negócio, modelo de dados, filas, recuperação e Compositor. O README deve permitir entender o serviço e executar uma verificação local com os pré-requisitos informados; a visão geral e os procedimentos compartilhados ficam centralizados em Infraestrutura.

| Seção | Referências que devem aparecer |
| --- | --- |
| Responsabilidade | Dados e operações do proprietário, com limites claros em relação aos demais serviços. |
| Arquitetura e integrações | [Visão geral](../arquitetura/README.md), [topologia](../arquitetura/topologia.md), [integrações](../arquitetura/integracoes.md), [Saga](../arquitetura/saga.md) e contratos específicos do produtor/receptor. |
| Como executar localmente | Configuração de exemplo sem valores reais, preparação do armazenamento, comandos do host e chamada simples; [guia SQS local](../../local/saga/README.md) quando aplicável. |
| Contratos da API | OpenAPI gerado da revisão entregue, contratos HTTP internos e coleção Postman central quando publicada. |
| Build e deploy | Dockerfile, overlays Hom/Prd e workflows do próprio repositório; identidade, dependências e operação conforme a [matriz de proprietários](../arquitetura/topologia.md#quem-provisiona-e-opera). |
| Testes e evidências | Comandos de teste/cobertura, assembly medido, mínimo de 80% das linhas e links da release para relatório e deploy, vinculados a SHA/digest/ambiente. |

Para links entre repositórios, selecione o commit que contém o documento/contrato revisado. Na edição dos modelos, os marcadores de URL ficam pendentes até existir uma fonte real; no README publicado, substitua-os por links verificáveis ou declare a pendência por nome e tarefa. O [inventário da checklist](checklist-artefatos.md#fontes-por-serviço) fornece os caminhos atuais. Uma branch ou arquivo local não comprova publicação ou implantação.

## O que preencher por serviço

| Serviço | Particularidades obrigatórias |
| --- | --- |
| Atendimento | Clientes/veículos em PostgreSQL, chamadas HTTP e sincronização de acesso por Invoke de Auth. Não possui fila; explicar sua participação cadastral na Saga e os testes HTTP/PostgreSQL. |
| OS | Database de ordens/histórico/outbox, mensagens publicadas/consumidas e comandos de recuperação. Documentar o Compositor em subseção própria, com imagem, manifests, identidade, contratos e workflows independentes, sem banco/fila. |
| Catálogo e Estoque | Database de catálogo/saldo/reservas/outbox, ajuste/bloqueio HTTP e mensagens que confirmam consumo, reabertura, liberação ou compensação. |
| Pagamento | DynamoDB, tabelas/índices, orçamento/decisão/cobrança, integração do provedor, webhook, notificações/outbox e filas. Explicar a configuração distinta de Hom/Prd e a simulação usada nos testes locais. |

Os três serviços PostgreSQL mantêm seus schemas e cargas; BancoDados provisiona RDS/databases/papéis. Pagamento usa somente DynamoDB. O Compositor pertence ao repositório de OS e continua como workload separado. O SQL de Identidade ainda fica fisicamente em BancoDados, conforme a topologia; esta padronização não muda a propriedade ou a implementação dos recursos.

## Relatório e release

O README deve apontar para uma release identificada e para as evidências daquela versão: cobertura do assembly de produção, resultado dos testes, contrato OpenAPI e registro de deploy com commit/digest/ambiente. O percentual de linhas deve ser pelo menos 80% em cada um dos quatro serviços, com contagens e filtro identificáveis. A [verificação de cobertura](../../operations/coverage_check.py) exige um único assembly no relatório principal; OS possui coleta complementar do Compositor para Sonar, descrita separadamente.

A CI reutilizável produz `coverage-<sha>` com `cobertura.xml`, `visual-studio.xml`, `summary.md` e TRX; `openapi-<sha>` reúne contratos gerados. O deploy produz `service-deploy.json` no artefato `deploy-<namespace>-<ambiente>-<sha>-<tentativa>`. Consulte os [workflows de cobertura](../../.github/workflows/reusable-dotnet-coverage.yml), [OpenAPI](../../.github/workflows/reusable-service-ci.yml) e [deploy](../../.github/workflows/reusable-service-deploy.yml) para o contrato exato da revisão usada pelo consumidor.

Os artefatos de Actions têm retenção limitada. Ao preparar a entrega, vincule as evidências preservadas na release ou em seu registro durável, relacionando o SHA testado ao commit integrado e ao digest implantado. Uma página de workflow ou uma badge genérica não demonstra a execução daquela versão. A tarefa de modelo não publica release, consulta CI ou coleta evidências do ambiente.

## Aplicação e acompanhamento

O modelo e a checklist foram preparados em 15/12/2026 contra os checkouts locais. Os campos de aceite da checklist começam em aberto; os arquivos inventariados são fontes para revisão, não confirmação da release. A [coleção Postman central](../../postman/README.md) foi migrada pela REQ-11-09 e validada localmente contra o contrato preliminar de Hom; a execução pelo Gateway atual e o vínculo à release permanecem pendentes. O Swagger de release depende da REQ-11-10; mantenha essa pendência explícita.

Aplicação nos serviços: REQ-11-02 (Atendimento), REQ-11-03 (OS/Compositor), REQ-11-04 (Catálogo e Estoque) e REQ-11-05 (Pagamento). A conferência consolidada dos artefatos da versão entregue fica na REQ-11-11. Complete as verificações locais pertinentes a cada alteração e mantenha no Notion os aceites que dependem da próxima subida de Hom.
