# Alertas dos serviços e da mensageria — REQ-10-10

Configuração versionada para revisão, sem publicação nesta tarefa. A unidade persistente New Relic e o workflow manual `newrelic-provision` continuam sendo o mecanismo de plan/aprovação/apply. Não há novo destino de notificações, alteração AWS ou recuperação automática.

## Condições preparadas

Cada grupo possui uma condição para Hom e outra para Prd. São seis grupos ativos, totalizando doze condições configuradas como habilitadas, e um grupo histórico com duas condições desativadas. A separação de alvos é feita pelas facetas indicadas.

| Grupo | Sinal e escopo | Limiar e janela |
| --- | --- | --- |
| CPU do nó | CPU média / CPU alocável, por nó e ambiente | Acima de 80% por cinco minutos consecutivos; janela de 60 s. Preservado. |
| Memória do nó | Working set médio / memória alocável, por nó e ambiente | Acima de 85% por cinco minutos consecutivos; janela de 60 s. Preservado. |
| Serviço sem réplica | Máximo de `k8s.deployment.available`, por namespace/Deployment do cluster do ambiente | Abaixo de uma réplica em duas janelas consecutivas de 60 s. |
| Falha técnica síncrona da OS | Soma de `mecanica.operations.technical_failures`, somente mecanica-os, operation=order.request e outcome=technical_failure | Pelo menos um incremento em janela de 300 s, event_timer de 60 s. |
| DLQ | Máximo de `AWS/SQS/ApproximateNumberOfMessagesVisible`, stat=Maximum, por QueueName | Pelo menos uma mensagem visível em janela de 60 s, event_timer de 60 s. |
| FAILED | Soma de `mecanica.operations.terminal_failures`, state=FAILED/outcome=failed, por serviço/operação | Pelo menos uma entrada confirmada em janela de 300 s, event_timer de 60 s. |

Os cinco pares de disponibilidade são: atendimento/atendimento, os/os, catalogo-estoque/catalogo-estoque, pagamento/pagamento e **compositor/compositor**. A consulta não usa curingas nem o antigo default/deploy-gerenciamento-api. O endereço Terraform `api_availability` e seus outputs são preservados. A policy passa a separar incidentes por condição e alvo.

O Compositor pertence ao repositório de OS, mas seu namespace Kubernetes é `compositor`, conforme os overlays de deploy e a conferência de Hom de 29/12/2026. O mapeamento anterior `os/compositor` não selecionava sua série. A regressão `availability_namespace_regression` verifica diretamente a inclusão de `compositor/compositor`, a exclusão do par antigo e a quantidade de cinco alvos nas consultas geradas para Hom e Prd, sem derivar a expectativa do mapa usado para montá-las. O contrato existente continua conferindo os cinco pares exatos e seus predicados. A simulação Kubernetes do Collector também usa o namespace próprio e confere sua exportação em traces, métricas e logs, nos dois ambientes.

O kubeletstats continua limitado ao nó onde o Collector executa. Esta alteração não amplia a coleta de CPU/memória. Uma réplica disponível não comprova saúde ponta a ponta; exclusão do Deployment ou coleta interrompida pode produzir ausência, e não zero. Escala intencional para zero pode disparar: usar silenciamento durante manutenção planejada.

## DLQ

As quatro DLQs são derivadas de [config/sqs-queues.json](../../config/sqs-queues.json): OS, Catálogo e Estoque, Pagamento e e-mail operacional. As consultas fixam conta AWS, região, ambiente, namespace, estatística e nomes completos; não usam descoberta ou soma de snapshots. `FACET QueueName` e `PER_CONDITION_AND_TARGET` mantêm a identificação do alvo no incidente.

A coleta tem atraso de dez minutos, além da publicação/ingestão. O timer atua após a chegada dos pontos ao streaming de alertas; não transforma esse sinal em detecção imediata. Um ponto com zero é diferente de ausência. A expiração por falta de novos pontos foi definida em **1.200 s**, sem abrir incidente por ausência. O incidente pode encerrar por essa expiração mesmo sem comprovação de que a DLQ foi esvaziada; confirmar o estado da fila antes de declarar recuperação.

No incidente, selecionar ambiente e fila na aba Mensageria, conferir o timestamp da amostra e comparar com CloudWatch/SQS na mesma janela. Acessar o conteúdo de mensagens ou executar redrive somente pelo procedimento e autorização operacionais correspondentes. O alerta não executa essas ações.

## FAILED

A consulta aceita outbox.publish somente em mecanica-os, mecanica-catalogo-estoque e mecanica-pagamento. webhook.process só é aceito em mecanica-pagamento. O sinal é a entrada confirmada em FAILED observada após a escrita persistente, não estoque atual de registros. `FACET service.name, operation` separa os alvos.

Retentativa agendada, recuperação, retomada e recusa de negócio não são usadas como gatilho de falha definitiva. Uma retomada seguida de novo esgotamento pode produzir outra entrada em FAILED. Perda de telemetria após o commit pode perder o incremento; o alerta não substitui a consulta ao estado durável.

Para investigar, selecionar serviço, ambiente e intervalo na aba Mensageria e cruzar IDs técnicos dos logs/traces com o registro proprietário. Retomada, reconciliação ou compensação exigem a autorização já definida no runbook operacional. Não gerar uma nova cobrança como ação de investigação ou recuperação sem aprovação explícita do usuário.

## Notificação legada

O recurso `orders_notifications`, vinculado ao antigo sinal mecanica-api/mecanica.orders.notifications, permanece versionado, com suas condições **enabled=false**. Policies, canais, workflows e outputs foram preservados para continuidade do estado. No fluxo distribuído, falhas recuperáveis de preparo/envio ficam observáveis nos painéis; esgotamento de publicação é coberto por FAILED da outbox e esgotamento de entrega SMTP pela DLQ de e-mail. Não foi criado um alerta a cada falha transitória SMTP.

## Ausência de sinal e entrega de notificações

Todas as condições mantêm `fill_option=none`, `open_violation_on_expiration=false` e `close_violations_on_expiration=true`. O prazo é de 600 s nos grupos existentes/FAILED e 1.200 s em DLQ. Ausência não fabrica zero nem mantém o último valor para avaliação. Em condições consecutivas, uma janela vazia interrompe a sequência. O encerramento por expiração indica perda de sinal, não resolução comprovada.

O ambiente sem amostras não abre um incidente de perda de sinal por estas configurações. O teste local confere essas propriedades; a confirmação do comportamento efetivo do streaming continua pendente no New Relic. Cada faceta tem seu próprio sinal e prazo.

Os dois novos workflows reutilizam o destino EMAIL existente, filtram **somente o ID exato de sua policy**, vinculam o canal correspondente e notificam ACTIVATED/CLOSED. Respeitam silenciamentos totais/parciais e não usam enriquecimentos. O e-mail descreve ambiente/condição e aponta para incidente, dashboard e runbook, sem inserir payloads ou dados cadastrais.

Os novos outputs são `messaging_alert_policy_ids`, `dlq_visible_alert_condition_ids` e `terminal_failure_alert_condition_ids`. Os outputs anteriores permanecem disponíveis; os de notificação representam configuração histórica desativada.

## Validação local executada

- Terraform fmt/validate aprovados com provider 3.99.3.
- **Cinco testes Terraform mockados aprovados**: quatro de alertas, incluindo a regressão do namespace por ambiente, e a regressão dos dashboards. Verificam pares exatos dos workloads, proprietários, limiares, facetas, quatro DLQs por ambiente, isolamento, ausência sem gatilho, condição legada desativada e roteamento policy/canal/silenciamento. IDs de mocks são sintéticos e disponibilizados na fase de plan; nenhum apply é executado.
- **215 testes operacionais aprovados em develop**, sem falhos ou ignorados, incluindo os contratos dos painéis, Collector real em Docker e TLS local com OpenSSL. Os recursos temporários são removidos pelas suítes. A seleção para main mantém apenas os 17 testes de contrato dos dashboards presentes nessa branch; os testes e o runtime do Collector permanecem em develop.

Os testes Terraform rodaram em cópia local sem backend remoto, preservando o layout `config/` e `observability/newrelic/` por causa do inventário SQS compartilhado. A credencial do provider foi sintética; nenhuma API New Relic, mensagem de e-mail, pipeline remota ou recurso AWS foi acionado.

Arquivos de teste: [tests/alerts.tftest.hcl](tests/alerts.tftest.hcl) e [tests/dashboards.tftest.hcl](tests/dashboards.tftest.hcl). A CI existente executa todos os testes dessa unidade. Os logs e índice com hashes ficam em `artifacts/req-10-10/`, fora do Git.

Na correção de 29/12/2026, a restauração isolada do mapeamento antigo reprovou a nova regressão com diagnóstico para Hom e Prd; ao restaurar a correção, os cinco testes passaram. A comparação dos planos mockados confirmou exatamente duas consultas alteradas (disponibilidade de Hom e Prd), somente no par do Compositor; as outras doze consultas de condições permaneceram iguais. Evidências desta correção: `req1010-namespace-fix-20261229/`, sob o diretório de evidências da sessão.

A correção foi integrada em develop e selecionada na branch `fix/req-10-10-namespace-compositor-main` para promoção à main, de onde o workflow publica a unidade persistente. Esta seleção contém somente o mapeamento, os testes Terraform e este runbook. Até um apply autorizado, as condições publicadas continuam com o namespace anterior. Não houve publicação ou alteração do ambiente nesta correção.

Os testes não são o mecanismo real de avaliação NRQL. Não demonstram abertura, notificação, encerramento ou silêncio de um incidente no destino. O aceite abaixo permanece aberto.

## Aceite no próximo Hom

Integrar na ordem **REQ-10-08 → REQ-10-09 → REQ-10-10** e publicar a unidade persistente pela main após revisar o plano salvo. As branches locais possuem um commit por requisito. A etapa atual não publica condições nem envia notificações.

No próximo ambiente provisionado, após confirmar a coleta real da REQ-10-08:

1. Registrar revisões, IDs das condições/policies, facetas e intervalo UTC. Executar as consultas no destino e conferir nomes mapeados pela ingestão. Revisar os limiares sem alterar automaticamente CPU/memória ou ampliar a cobertura de coleta.
2. Em janela autorizada, conferir disponibilidade por serviço. Um zero isolado de uma janela e ausência de dados não devem abrir a condição de duas janelas completas. Teste controlado de escala deve prever restauração e silenciamento das demais condições.
3. Usar falha síncrona controlada de OS; conferir o incremento técnico e distinguir recusa de negócio/cancelamento. Não presumir recuperação por expiração.
4. Produzir uma mensagem sintética controlada em uma DLQ do ambiente, com cleanup definido. Conferir amostra >=1, incidente por fila e, se autorizado, entrega no destino EMAIL existente. Registrar o atraso real da coleta. Verificar o ponto zero após limpeza ou distinguir encerramento por ausência.
5. Usar cenário autorizado de esgotamento em FAILED de outbox e webhook. Conferir incremento confirmado, serviço/operação corretos, incidente e recuperação operacional. Retentativa ainda recuperável e recusa de negócio devem permanecer fora desses gatilhos.
6. Depois de estabelecer um sinal, interromper sua coleta de modo controlado ou usar o descarte programado. Confirmar que ausência sozinha não abre novo incidente e que o eventual encerramento por expiração tem o significado correto. Guardar evidência também do período sem novos incidentes.
7. Anexar recortes sanitizados de condições, incidentes, facetas, painéis e histórico, sem credenciais, destinatários ou conteúdo das mensagens. Não criar cobranças sem autorização explícita.

Idade das filas, espera do cliente e retentativas recuperadas continuam nos painéis da [REQ-10-09](DASHBOARDS.md) para diagnóstico/calibração. Não receberam limiares de alerta nesta tarefa. A próxima validação integrada é a REQ-10-11, dependente dos aceites dos traces, painéis e alertas no ambiente.

Referências: [condições NRQL, facetas, streaming e perda de sinal — New Relic](https://docs.newrelic.com/docs/alerts/create-alert/create-alert-condition/create-nrql-alert-conditions/), [contrato SQS](https://github.com/pknfelps/GerenciamentoMecanicaInfraestrutura/blob/develop/kubernetes/observability/sqs.md) e [sinais de falha](https://github.com/pknfelps/GerenciamentoMecanicaOS/blob/develop/docs/observabilidade-falhas.md).
