# Indicadores nativos de SQS e DLQ — REQ-10-08

Implementação preparada em Infraestrutura. **Validações locais aprovadas após autorização do usuário: 5 testes do Collector e 85 da suíte operacional completa, sem falhos ou ignorados.** A suíte operacional inclui os cinco casos do Collector. O aceite de coleta real e ingestão no New Relic permanece para o próximo Hom. [Evidências locais](../../docs/evidencias/req-10-08-sqs.md).

## Coleta e identificação

A [configuração base](base/collector.yaml) acrescenta consultas explícitas `AWS/SQS` ao receiver existente `aws_cloudwatch/metrics`. Os overlays Hom/Prd expandem `DEPLOYMENT_ENVIRONMENT` no `QueueName`, mantendo as mesmas referências de região, identidade e destino já utilizadas pelo Collector.

O inventário é [config/sqs-queues.json](../../config/sqs-queues.json), usado também no provisionamento. São quatro filas operacionais e quatro DLQs:

| Componente | Fila operacional | DLQ |
| --- | --- | --- |
| OS | `mecanica-{ambiente}-os-inbox` | `mecanica-{ambiente}-os-inbox-dlq` |
| Catálogo e Estoque | `mecanica-{ambiente}-catalogo-estoque-inbox` | `mecanica-{ambiente}-catalogo-estoque-inbox-dlq` |
| Pagamento | `mecanica-{ambiente}-pagamento-inbox` | `mecanica-{ambiente}-pagamento-inbox-dlq` |
| E-mail operacional | `mecanica-{ambiente}-email-operacional-inbox` | `mecanica-{ambiente}-email-operacional-inbox-dlq` |

| Métrica nativa | Seleção | Estatística | Unidade OTLP |
| --- | --- | --- | --- |
| `ApproximateAgeOfOldestMessage` | Oito filas, incluindo as DLQs | `Maximum` | `s` |
| `ApproximateNumberOfMessagesVisible` | Quatro DLQs | `Maximum` | `1` |

O receiver mantém os nomes `amazonaws.com/AWS/SQS/{MetricName}` e emite gauges para estatísticas explícitas. A transformação promove `Dimensions.QueueName` ao atributo plano `QueueName`, antes de descartar o mapa de dimensões e os atributos livres. Preserva `Namespace`, `MetricName` e `stat`. O processador de recurso acrescenta `deployment.environment.name`, `cloud.provider`, `cloud.account.id` e `cloud.region`. A pipeline CloudWatch não depende de associação a Pod nem atribui esses sinais a um único microsserviço.

A coleta mantém `collection_interval: 60s`, `period: 60s` e `delay: 10m`. Há doze consultas adicionais por ciclo/ambiente. A permissão regional `cloudwatch:GetMetricData` já existe em [collector-runtime.tf](../../terraform/collector-runtime.tf); as consultas explícitas dispensam descoberta de métricas e acesso ao conteúdo SQS. Este requisito não altera IAM, segredos, Terraform ou os recursos de dashboards/alertas.

## Consultas NRQL para revisão e uso posterior

Exemplos de Hom para painéis e investigação. Para Prd, trocar o ambiente e o prefixo das filas juntos. Confirmar os nomes/atributos no destino durante o aceite; estas consultas New Relic ainda não foram executadas.

Idade por fila operacional:

```sql
FROM Metric
SELECT max(`amazonaws.com/AWS/SQS/ApproximateAgeOfOldestMessage`)
WHERE `deployment.environment.name` = 'hom'
  AND `cloud.region` = 'us-east-1'
  AND Namespace = 'AWS/SQS' AND stat = 'Maximum'
  AND QueueName IN (
    'mecanica-hom-os-inbox',
    'mecanica-hom-catalogo-estoque-inbox',
    'mecanica-hom-pagamento-inbox',
    'mecanica-hom-email-operacional-inbox'
  )
FACET QueueName
SINCE 60 minutes ago TIMESERIES 1 minute
```

Mensagens visíveis por DLQ:

```sql
FROM Metric
SELECT max(`amazonaws.com/AWS/SQS/ApproximateNumberOfMessagesVisible`)
WHERE `deployment.environment.name` = 'hom'
  AND `cloud.region` = 'us-east-1'
  AND Namespace = 'AWS/SQS' AND stat = 'Maximum'
  AND QueueName IN (
    'mecanica-hom-os-inbox-dlq',
    'mecanica-hom-catalogo-estoque-inbox-dlq',
    'mecanica-hom-pagamento-inbox-dlq',
    'mecanica-hom-email-operacional-inbox-dlq'
  )
FACET QueueName
SINCE 60 minutes ago TIMESERIES 1 minute
```

Idade de uma DLQ específica:

```sql
FROM Metric
SELECT max(`amazonaws.com/AWS/SQS/ApproximateAgeOfOldestMessage`)
WHERE `deployment.environment.name` = 'hom'
  AND `cloud.region` = 'us-east-1'
  AND Namespace = 'AWS/SQS' AND stat = 'Maximum'
  AND QueueName = 'mecanica-hom-email-operacional-inbox-dlq'
SINCE 60 minutes ago TIMESERIES 1 minute
```

Usar janelas UTC explícitas ao comparar com `GetMetricData` e registrar os timestamps dos pontos. Os pontos chegam com atraso de pelo menos a janela configurada de dez minutos, além da publicação/ingestão. Um máximo histórico não comprova estado atual. `sum` somaria snapshots de um gauge e não representa quantidade de mensagens únicas. Ausência de sinal não deve ser preenchida com zero.

A idade e a quantidade são aproximadas. Em filas Standard, mensagens que falham repetidamente podem sair do cálculo da idade. A idade da DLQ reflete a entrada nela; não mede a duração total da Saga. Para detectar conteúdo na DLQ, usar `ApproximateNumberOfMessagesVisible`; `NumberOfMessagesSent` não contabiliza transferências automáticas por redrive. Não inferir uma taxa de falhas definitivas nem um total de eventos a partir destes gauges.

## Reprodução das validações locais aprovadas

1. Executar a suíte completa do Collector para ambos os overlays. Ela inclui renderização Kustomize, `validate` da imagem Contrib 0.161.0 com rede desabilitada e regressões existentes de OTLP/identidade. Os novos casos confrontam a seleção nativa com o inventário de provisionamento e verificam estatística, período e ambiente.
2. Executar o novo caso de exportação SQS na mesma suíte. Ele injeta gauges no formato do receiver nativo, preserva os processadores CloudWatch e o exporter reais, e inspeciona nomes, `QueueName`, ambiente, região, unidades, valores incluindo zero e remoção de atributos livres. São doze séries por ambiente. O receiver AWS é substituído por OTLP apenas nesse ensaio; o caso não comprova chamadas reais `GetMetricData`, permissões AWS ou ingestão New Relic.
3. Executar a suíte operacional completa para detectar regressões nas demais ferramentas do repositório. Preparar as dependências documentadas de cada ferramenta, sem ignorar casos por ausência de Docker ou outros pré-requisitos.

Na raiz de Infraestrutura, com Python 3, Docker Desktop e `kubectl` com Kustomize. A suíte operacional completa também requer **OpenSSL 3 no PATH**, usado pelos testes reais de emissão/rotação TLS. No Windows, o binário nativo já instalado com Git pode ser disponibilizado somente para o processo:

```powershell
$env:PATH = 'C:\Program Files\Git\mingw64\bin;' + $env:PATH
openssl version
python -m venv artifacts/collector/venv
& ./artifacts/collector/venv/Scripts/python.exe -m pip install -r operations/requirements-observability.txt
& ./artifacts/collector/venv/Scripts/python.exe -m unittest discover -s operations -p test_observability_collector.py -v
& ./artifacts/collector/venv/Scripts/python.exe -m unittest discover -s operations -p 'test_*.py' -v
```

Os testes estão em [test_observability_collector.py](../../operations/test_observability_collector.py). O segundo comando de suíte inclui novamente os casos do Collector; pode ser usado sozinho ao preparar todos os pré-requisitos operacionais. Os resultados são gravados em `artifacts/collector/verification.json`; o ensaio SQS usa `artifacts/collector/{hom|prd}/sqs/` para não sobrescrever as capturas OTLP originais. Os relatórios aprovados das duas execuções estão em `validacao-collector.json` e `validacao-operacional-collector.json`, e o índice está em `req-10-08-verification.json`, na mesma pasta de artefatos. Os logs correspondentes têm extensão `.log`.

## Aceite na próxima subida de Hom

Após revisão, validações locais e publicação pelo ciclo normal, comprovar:

- Collector atualizado e saudável, revisão implantada e configuração efetiva das doze consultas SQS. O ConfigMap tem nome estável e exige restart do Deployment ao atualizar.
- Acesso real a `GetMetricData` pela Pod Identity existente, sem `AccessDenied` e sem ampliação de IAM. Comparar os mesmos nomes, estatística, região e janela UTC consultados pelo Collector.
- Em janela de teste autorizada, produzir sinais com mensagens sintéticas controladas, com cleanup definido, sem gerar cobranças. Para observar aumento de idade na fila operacional, combinar previamente o controle do consumidor. Para presença na DLQ, usar um cenário controlado e manter a amostra pelo tempo necessário à janela de coleta.
- Exportação e consulta das séries no New Relic, separadas por fila e ambiente, com unidades e timestamps coerentes. Fila inativa pode não emitir pontos; ausência não prova fila vazia. Conferir a queda do gauge após cleanup, respeitando o atraso.
- Anexar evidências sanitizadas do CloudWatch e New Relic, com revisão e intervalo UTC. Manter os aceites em aberto até executar essas provas.

As consultas orientam as próximas REQ-10-09 (painéis) e REQ-10-10 (alertas). Esta implementação não publica painéis nem ativa alertas.

## Referências

- [Métricas nativas e semântica SQS — AWS](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/sqs-available-cloudwatch-metrics.html).
- [Receiver CloudWatch na versão 0.161.0 — configuração, gauges e formato](https://github.com/open-telemetry/opentelemetry-collector-contrib/blob/v0.161.0/receiver/awscloudwatchreceiver/README.md).
