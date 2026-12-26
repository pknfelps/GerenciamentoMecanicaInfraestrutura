# Painéis dos serviços e da Saga — REQ-10-09

Os templates ampliam os três dashboards persistentes existentes. A unidade [main.tf](main.tf), os endereços Terraform, as permissões `PUBLIC_READ_ONLY`, os outputs e o fluxo manual [newrelic-provision](../../.github/workflows/newrelic-provision.yml) são preservados. Não foram criados outros dashboards, alertas ou recursos AWS.

## Conteúdo e filtros

| Dashboard | Conteúdo e seleção |
| --- | --- |
| Operação da API e Kubernetes | Ambiente e serviço HTTP/Deployment: Atendimento, OS, Catálogo e Estoque, Pagamento ou Compositor. Reutiliza os gráficos de requisições, latência média/p50/p95, 5xx, processo .NET e réplicas para o proprietário selecionado. A comparação HTTP mostra os cinco serviços; os demais gráficos Kubernetes continuam mostrando o cluster do ambiente. |
| Ordens de serviço | Criações, transições confirmadas, durações dos marcos distribuídos e investigação por UUID de OS. Nova aba **Espera de orçamento** com volume/idade dos orçamentos abertos por réplica, defasagem da coleta, duração por resultado e decisões por versão. |
| Integrações e autenticação | Preserva a página anterior e acrescenta **Mensageria**: idade da fila/DLQ, mensagens visíveis, última amostra, falhas técnicas/FAILED, retentativas, retomadas, compensações, Mercado Pago, e-mail e investigação em logs/spans. |

`environment` permanece ENUM de seleção única, com `hom` como padrão. O seletor `service` da operação usa o sufixo do Deployment. Na aba Mensageria, `queue` escolhe uma fila e sua DLQ, e `services` permite selecionar os emissores operacionais. São filtros independentes: produtores e consumidores podem ser serviços diferentes. O filtro de serviço não é aplicado artificialmente a métricas nativas SQS.

O campo `order_id` é texto com substituição STRING e UUID nulo por padrão. Cole o UUID técnico existente para consultar as tabelas de investigação. Ele não filtra as métricas agregadas. Os gráficos de uma aba histórica que ainda usam `mecanica-api` estão identificados como históricos da Fase 3; as novas consultas de negócio usam OS/Pagamento. Auth e CloudWatch continuam com seus escopos próprios.

Os seletores são filtros de visualização, não autorização. A troca de ambiente deve ser acompanhada da janela correta no seletor temporal. Os dashboards mantêm o período global e não impõem um `SINCE` fixo às novas consultas.

## Contratos e interpretação

- HTTP: histogramas de `http.server.request.duration`, em segundos na origem e milissegundos nos gráficos. `count` mede amostras concluídas. Requisições sem duração não entram nesse denominador. Os gráficos de volume/latência/5xx excluem modelos das rotas de probes, mantendo a convenção existente.
- Estado da OS: `mecanica.orders.transitions` conta entradas em estado na janela, não estoque atual. A tabela por UUID usa o último `new_status` observado nos logs da janela. O serviço proprietário e o histórico persistido continuam sendo a fonte de verdade. `sequence` ordena as transições; `occurred_at` registra a ocorrência persistida.
- Marcos: diagnóstico termina em WaitingForQuote/DiagnosisCompleted; execução termina em WaitingForPayment/ServiceCompleted; entrega mede WaitingForDelivery/PaymentConfirmed até Delivered/VehicleDelivered. Serviço completo exclui pagamento/entrega. A recusa do orçamento não gera amostra de espera de entrega. As antigas consultas dessa série foram retiradas.
- Orçamentos: os gauges de volume/idade são globais e podem repetir o mesmo conjunto em cada réplica. As consultas mostram `latest` por Pod/UID, a defasagem do snapshot e o timestamp da última amostra. **Não somar réplicas.** A duração de decisão é por versão e resultado; não é a duração de uma requisição HTTP.
- SQS: consultas nativas `AWS/SQS`, `stat=Maximum`, conta/região/ambiente explícitos e `QueueName` correspondente ao seletor. Idade em segundos e quantidade visível como gauge. Usar máximos dos snapshots, sem somá-los e sem preencher ausência com zero. A coleta tem atraso de dez minutos, além de publicação/ingestão. A última amostra histórica não comprova estado atual.
- Resultados operacionais: contadores observados após as confirmações persistentes. `terminal_failures` representa entradas em FAILED, não estoque atual. Compensação solicitada e confirmada em proprietários distintos são etapas distintas; suas somas não são quantidade de compensações únicas. Telemetria pode perder amostras e não cria entrega única no backend.
- E-mail: sucesso representa captura/envio SMTP observado, não entrega externa. A nova telemetria de e-mail permanece habilitada somente em Hom. Ausência em Prd é esperada e não foi preenchida com zero.
- Identificadores de OS/mensagem/operação/cobrança e versão de orçamento pertencem a logs/traces. Não foram acrescentados às dimensões de métricas. As tabelas projetam campos técnicos e não solicitam corpos, contatos, assinaturas ou cabeçalhos.

## Verificação local executada

**98 testes operacionais aprovados**, incluindo 13 regressões novas dos dashboards e os cinco casos completos do Collector, sem falhos ou ignorados. Inclui Docker real e OpenSSL 3 no PATH do processo. Os casos de painel detectam perda de filtro de ambiente/serviço/fila, proprietários errados, IDs em métricas, soma de gauges, variáveis indefinidas, contas incorretas, sobreposição de widgets e marcos obsoletos.

`terraform fmt -check -recursive` e `terraform validate` aprovados. Um teste `terraform test` com **provider New Relic inteiramente mockado** passou, renderizando os `templatefile` reais e conferindo a vinculação de conta, permissões, seletor de ambiente e novas abas. Foi executado em cópia de validação sem backend remoto e com credencial sintética. Actionlint passou no workflow alterado. A CI existente passa a executar também o teste mockado e o verificador de contratos; não foi disparada ou acompanhada nesta tarefa.

O verificador offline e seus testes não são um parser NRQL e não comprovam que as consultas executam no New Relic. O teste Terraform mockado não publica dashboards nem comprova preservação de GUIDs na API. O aceite abaixo continua pendente.

Na raiz de Infraestrutura, com os pré-requisitos do [Collector](../../kubernetes/observability/README.md) e OpenSSL 3 para a suíte operacional:

```powershell
& ./artifacts/collector/venv/Scripts/python.exe operations/dashboard_contract.py --output artifacts/req-10-09/dashboard-validation.json
& ./artifacts/collector/venv/Scripts/python.exe -m unittest discover -s operations -p 'test_*.py' -v
```

Os logs desta execução estão em `artifacts/req-10-09/`: `operational-tests.log`, `dashboard-validation.json`, `terraform-init.log`, `terraform-validate.log`, `terraform-test.log`, `actionlint.log` e `verification.json`. O diretório é ignorado pelo Git. As configurações de teste ficam em [tests/dashboards.tftest.hcl](tests/dashboards.tftest.hcl); a validação Terraform deve ser reproduzida sem usar backend remoto e sem apply real.

## Revisão e aceite em Hom

A branch da REQ-10-09 deriva da branch local da REQ-10-08, incluindo sua coleta SQS validada. Há um commit por REQ. Integrar a REQ-10-08 antes de abrir/integrar o PR da REQ-10-09 contra develop, para que o segundo PR exponha apenas a alteração dos painéis. Nenhum PR foi aberto automaticamente.

Após revisão e integração pelo ciclo normal, publicar pelo workflow persistente da main, com o plano salvo revisado pelo usuário. Conferir os três dashboards pelos outputs existentes; a tarefa não aplicou mudanças no New Relic. As dependências de coleta/ingestão da REQ-10-08 permanecem abertas.

No próximo Hom:

1. Registrar revisões/digests dos emissores, Collector e templates, permalinks/GUIDs dos três dashboards e intervalo UTC. Confirmar que as entidades existentes foram atualizadas e as páginas preservadas/acrescentadas conforme a revisão.
2. Testar cada serviço e a seleção de ambiente. Conferir os denominadores HTTP e a existência de dados de réplica, distinguindo disponibilidade atual de pontos históricos. Testar as consultas NRQL no destino e ajustar eventuais nomes mapeados pela ingestão somente com evidência.
3. Usar uma OS de teste autorizada. Comparar transições e decisões com os dados proprietários e localizar o UUID, versões, mensagens e traces nas tabelas. Conferir a janela de ocorrência e de emissão, sem tratar a tabela de logs como inventário atual.
4. Usar uma falha controlada autorizada para conferir retentativa/FAILED e, quando aplicável, DLQ e compensação. Comparar SQS/CloudWatch e New Relic na mesma janela, respeitando o atraso. Não criar cobranças ou pagamentos substitutos sem a aprovação explícita exigida pelo usuário.
5. Anexar recortes sanitizados das três entidades com filtros visíveis e confirmar ausência de dados sensíveis. Os dois critérios de exibição/amostra permanecem abertos até essa rodada.

## Referências

- [REQ-10-09 no Notion](https://app.notion.com/p/42490f7d0db681dd89c0c579ee98bb5d).
- [Contrato de etapas OS](https://github.com/pknfelps/GerenciamentoMecanicaOS/blob/develop/docs/observabilidade-etapas.md), [espera de orçamento](https://github.com/pknfelps/GerenciamentoMecanicaPagamento/blob/develop/docs/observabilidade-espera-orcamento.md) e [sinais operacionais](https://github.com/pknfelps/GerenciamentoMecanicaOS/blob/develop/docs/observabilidade-falhas.md).
- [Contrato SQS/DLQ](../../kubernetes/observability/sqs.md).
- [Variáveis de dashboard — New Relic](https://docs.newrelic.com/docs/query-your-data/explore-query-data/dashboards/dashboard-template-variables/) e [modelo de dashboards e páginas](https://docs.newrelic.com/docs/apis/nerdgraph/examples/nerdgraph-dashboards/).
