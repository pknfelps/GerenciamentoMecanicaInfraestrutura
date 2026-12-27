# Collector da plataforma — Fase 4

[Infraestrutura](../../README.md) · [REQ-10-01 no Notion](https://app.notion.com/p/42490f7d0db681a0aa16e8b95bd12fea) · [Evidência local](../../docs/evidencias/req-10-01-collector.md)

O Collector Contrib **0.161.0**, no namespace `observability`, recebe traces, métricas e logs OTLP/HTTP dos quatro microsserviços e do Compositor. A configuração compartilhada está em [base/collector.yaml](base/collector.yaml); os overlays [hom](hom/kustomization.yaml) e [prd](prd/kustomization.yaml) determinam ambiente, cluster, nomes de recursos CloudWatch e referência da credencial de ingestão.

## Contrato dos emissores

O endpoint interno é `http://otel-collector.observability.svc.cluster.local:4318`. Configure o SDK com OTLP HTTP/protobuf; o receiver também aceita OTLP JSON, usado nos testes locais. Não há porta gRPC nem exposição pública desse Service.

| Atributo de recurso | Responsabilidade |
| --- | --- |
| `service.name` | O SDK deve emitir nome próprio e estável para Atendimento, OS, Catálogo e Estoque, Pagamento e Compositor. O Collector preserva o valor recebido. Na ausência do atributo, o processador Kubernetes obtém o nome pelos metadados do Pod, incluindo `app.kubernetes.io/name`/Deployment. Isso não corrige um nome genérico já emitido pelo SDK. |
| `service.version` | O SDK deve identificar a revisão entregue. Na ausência, o processador pode obter a versão dos metadados/imagem do container. Não tratar `pending`, tags mutáveis ou ausência como prova da revisão implantada. |
| `service.namespace` | Preserva o valor do emissor; usa `mecanica` quando ausente. |
| `k8s.pod.uid`, `k8s.container.name` | O emissor deve fornecer via Downward API para associação inequívoca do Pod/container. Há fallback pelo IP da conexão antes do batch; encaminhamentos/proxies podem perder essa associação. |
| `service.instance.id` | Obtido dos metadados do Pod/container quando disponíveis; uma instância não representa o serviço inteiro. |
| `deployment.environment.name`, `k8s.cluster.name` | Aplicados por **upsert** a partir do overlay. Valores ausentes ou divergentes do emissor são substituídos por `hom`/`mecanica-hom-eks` ou `prd`/`mecanica-prd-eks`. Isso identifica a origem do Collector, sem substituir autorização/isolamento de rede. |

O enriquecimento Kubernetes acontece antes do batch e aguarda a sincronização inicial de metadados por até dez segundos. Falha de sincronização impede completar a inicialização do processador. A probe de saúde continua sem comprovar recepção no New Relic.

Não se fixa `service.name` em um valor comum a todos os sinais OTLP. As métricas Kubernetes e os sinais CloudWatch mantêm suas pipelines próprias. A instrumentação e configuração dos emissores pertencem à REQ-10-02; correlação SQS, métricas de Saga e expansão dos painéis/alertas seguem nas demais tarefas da REQ-10. A Lambda mantém seu Collector/extensão separado.

## Exportação e ciclo de vida

Traces, métricas e logs seguem pelo exporter `otlphttp/newrelic` para `https://otlp.nr-data.net`, com TLS, gzip, batch, fila em memória e retentativas limitadas. Os overlays apontam para `/mecanica/{hom|prd}/observability/newrelic-license-key`. O provider nativo Secrets Manager resolve a License Key em memória sob a identidade do Pod. Não há chave no ConfigMap, Kubernetes Secret, parâmetros do SDK ou estado Terraform.

A [role e associação Pod Identity](../../terraform/collector-runtime.tf) autorizam leitura do Secret correspondente e das fontes CloudWatch. Os [metadados dos Secrets](../../bootstrap/newrelic.tf), protegidos contra destroy, e a [configuração New Relic](../../observability/newrelic/README.md) pertencem ao provisionamento persistente. Esta tarefa não altera IAM, Terraform, dashboards ou alertas.

[base-provision](../../.github/workflows/base-provision.yml) aplica o overlay, reinicia o Deployment e aguarda o rollout. O ConfigMap tem nome estável, então uma atualização isolada exige restart. O [destroy reutilizável](../../.github/workflows/reusable-terraform-destroy.yml) remove o overlay do Collector no descarte da base; não destrói os recursos persistentes do New Relic. Não execute esses workflows para reproduzir os testes locais.

## Testes locais

Pré-requisitos: Python 3, Docker Desktop em execução, `kubectl` com Kustomize e acesso inicial às imagens `otel/opentelemetry-collector-contrib:0.161.0` e `python:3.14.0-slim`. Na raiz de Infraestrutura:

```powershell
python -m venv artifacts/collector/venv
& ./artifacts/collector/venv/Scripts/python.exe -m pip install -r operations/requirements-observability.txt
& ./artifacts/collector/venv/Scripts/python.exe -m unittest discover -s operations -p test_observability_collector.py -v
```

Em Linux/macOS, use `artifacts/collector/venv/bin/python`. A suíte falha se Docker/kubectl/dependências não estiverem disponíveis; não ignora testes por infraestrutura ausente. Para regressão das ferramentas operacionais, execute `-m unittest discover -s operations -p 'test_*.py' -v` com o mesmo Python e **OpenSSL 3 no PATH**, necessário aos testes de TLS. No Windows, o [guia SQS](sqs.md#reprodução-das-validações-locais-aprovadas) mostra o uso do binário nativo do Git apenas no processo.

Os testes renderizam ambos os overlays e usam o comando `validate` da imagem real com rede desabilitada. Apenas a referência do segredo e os insumos de autenticação/CA Kubernetes são substituídos por fixtures locais; não se testa Pod Identity ou acesso real ao Secrets Manager nessa etapa.

O teste de exportação inicia o Collector real e uma API Kubernetes/destino OTLP simulados em rede Docker dedicada. As portas publicadas são dinâmicas e restritas a `127.0.0.1`. Os três sinais passam pelos processadores OTLP reais, incluindo associação por Pod UID, e pelo exporter HTTP com gzip/fila/retry preservados. Destino e autenticação são sintéticos, e o exporter usa JSON para inspecionar os dados recebidos. Os receivers de infraestrutura Kubernetes/CloudWatch são validados nativamente, mas não iniciados nesse teste local.

São **60 casos de exportação**: cinco componentes × três sinais × dois modos de identificação (SDK explícito ou fallback Kubernetes) × dois ambientes. A suíte confirma ambiente/cluster, Pod, namespace, Deployment, nome/versão/instância e uma amostra por caso. Recusa qualquer rejeição parcial OTLP. Remove somente os containers e redes criados pela própria execução. Resultados e logs sintéticos ficam em `artifacts/collector/`, fora do Git.

## Aceite no destino externo — pendente de Hom

O ambiente AWS está desmontado. Os testes locais não comprovam ingestão no New Relic, RBAC real, alcance dos emissores, identidade AWS, leitura do Secret ou TLS/egresso externos. A REQ-10-01 permanece em revisão até a conferência abaixo, registrando a revisão implantada e o intervalo UTC.

Após provisionar a base de Hom, use o contexto Kubernetes autorizado do ambiente. Em um terminal, mantenha o encaminhamento local:

```powershell
kubectl -n observability port-forward service/otel-collector 4318:4318 --address 127.0.0.1
```

Em outro terminal, envie um span sintético identificado. Não inclua dados cadastrais, tokens, corpos de negócio ou chaves:

```powershell
$probeId = [guid]::NewGuid().ToString('N')
$startNs = ([DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds() * [long]1000000).ToString()
$endNs = ([long]$startNs + [long]1000000).ToString()
$resource = @{ attributes = @(
  @{ key = 'service.name'; value = @{ stringValue = 'mecanica-collector-smoke' } },
  @{ key = 'service.namespace'; value = @{ stringValue = 'mecanica' } },
  @{ key = 'deployment.environment.name'; value = @{ stringValue = 'hom' } },
  @{ key = 'validation.run_id'; value = @{ stringValue = $probeId } }
) }
$span = @{
  traceId = [guid]::NewGuid().ToString('N')
  spanId = [guid]::NewGuid().ToString('N').Substring(0,16)
  name = 'collector-smoke'; kind = 1
  startTimeUnixNano = $startNs; endTimeUnixNano = $endNs
}
$payload = @{ resourceSpans = @(@{
  resource = $resource
  scopeSpans = @(@{ scope = @{ name = 'req-10-01' }; spans = @($span) })
}) }
$ack = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:4318/v1/traces -ContentType application/json -Body ($payload | ConvertTo-Json -Depth 15)
$ack
"Identificador da amostra: $probeId"
```

HTTP 200 sem registros rejeitados comprova apenas aceite no receiver. Pelo conector/API NerdGraph do New Relic, consulte a conta da entrega (inicialmente `8626152`, região US) com a **User API Key** em memória, substituindo o identificador técnico abaixo. A License Key do Collector não serve como chave administrativa de consulta.

```sql
SELECT count(*) FROM Span
WHERE `service.name` = 'mecanica-collector-smoke'
  AND `validation.run_id` = 'IDENTIFICADOR_DA_AMOSTRA'
FACET `service.name`, `deployment.environment.name`, `k8s.cluster.name`
SINCE 30 minutes ago
```

Registrar a resposta positiva com `hom` e `mecanica-hom-eks`, timestamp UTC, identificador da amostra e SHA/digest implantados. Não registrar cabeçalhos/chaves. Se não houver amostra, conferir rejeições no ACK e erros de exportação/credencial/egresso; não interpretar a probe de saúde como sucesso no destino nem marcar o critério como concluído. A instrumentação real dos cinco emissores e os testes de seu caminho de rede seguem na REQ-10-02.

Referências da versão usada: [Kubernetes Attributes Processor](https://github.com/open-telemetry/opentelemetry-collector-contrib/blob/v0.161.0/processor/k8sattributesprocessor/README.md), [Resource Processor](https://github.com/open-telemetry/opentelemetry-collector-contrib/blob/v0.161.0/processor/resourceprocessor/README.md) e [OTLP HTTP Exporter](https://github.com/open-telemetry/opentelemetry-collector/blob/v0.161.0/exporter/otlphttpexporter/README.md).

## Indicadores nativos de SQS e DLQ — REQ-10-08

A configuração inclui idade aproximada das oito filas e mensagens visíveis nas quatro DLQs, com estatística Maximum, identificação por QueueName e ambiente. O [contrato de coleta e consultas NRQL](sqs.md) descreve unidades, atraso de dez minutos, interpretação e os roteiros recomendados de teste local e aceite em Hom.

Após autorização para executar as validações, os **5 testes do Collector** e os **85 testes da suíte operacional completa** passaram, sem falhos ou ignorados. A suíte operacional inclui o Collector. [Resultados e limites](../../docs/evidencias/req-10-08-sqs.md). O aceite de coleta real/ingestão permanece pendente do próximo Hom.
