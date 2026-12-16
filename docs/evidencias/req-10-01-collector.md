# REQ-10-01 — Collector e exportação por ambiente

[Tarefa no Notion](https://app.notion.com/p/42490f7d0db681a0aa16e8b95bd12fea) · [Guia e aceite externo](../../kubernetes/observability/README.md) · [Resultado sanitizado](req-10-01-collector-verification.json)

## Resultado em 16/12/2026

Implementação e validações locais concluídas no checkout principal de Infraestrutura, branch `feature/req-10-preparar-collector-fase-4`. Aceite externo **em revisão**: Hom está desmontado e não foi enviada telemetria ao New Relic nesta rodada. Nenhum recurso AWS/New Relic foi criado, alterado ou consultado; não houve deploy, PR, push ou consulta à CI.

O Collector 0.161.0 continua no ciclo da base e preserva a exportação OTLP/TLS para o New Relic, com credencial por Secrets Manager/Pod Identity e recursos persistentes fora do destroy do ambiente. A configuração agora enriquece nome/versão/instância dos emissores com os metadados Kubernetes disponíveis, preserva valores explícitos do SDK e usa `service.namespace=mecanica` quando ausente. Ambiente e cluster do overlay passam a substituir valores divergentes recebidos.

A sincronização inicial de metadados passa a ser aguardada por até dez segundos; as pipelines de traces, métricas e logs enriquecem os sinais antes do batch. O workflow apenas teve o título do passo atualizado para Collector da plataforma. Terraform, permissões, dashboards e alertas não foram modificados. A instrumentação dos cinco emissores segue na REQ-10-02.

## Verificações

| Verificação | Resultado |
| --- | --- |
| Kustomize Hom/Prd | Overlays renderizados com ambiente, cluster, grupo CloudWatch e referência do Secret próprios; Service ClusterIP, sem credencial materializada. |
| Validação nativa | As configurações completas dos dois overlays passaram no `validate` da imagem real, com rede desabilitada e insumos de autenticação/CA/segredo sintéticos. |
| Exportação real em Docker | 60 casos aprovados: 5 componentes × 3 sinais × 2 modos de identidade × 2 ambientes. Kubernetes e destino OTLP são simulados; o Collector e seus processadores/exporter são reais. |
| Identificação | Pod UID/container, namespace, Deployment, nome/versão/instância conferidos. Identidade explícita do SDK preservada; fallback Kubernetes e namespace padrão conferidos. |
| Ambiente divergente/ausente | Ambos resultam em `hom`/`mecanica-hom-eks` ou `prd`/`mecanica-prd-eks`, conforme o overlay. |
| Aceite e chegada local | ACK sem registros rejeitados e uma amostra efetivamente recebida no destino OTLP simulado por caso; gzip e as configurações de fila/retry preservados. |
| Suíte completa de operações | **74 testes aprovados, zero falhas/erros/ignorados**. Inclui os três testes do Collector e o teste real de certificados OpenSSL. |
| Documentação | Três blocos PowerShell conferidos pelo parser sem erros; links locais conferidos. |
| Encerramento | Containers e redes `req1001-test-*` criados pela suíte removidos; nenhum recurso temporário restante. |

Na primeira execução da suíte completa, o teste de certificados encontrou OpenSSL ausente do PATH. Foi usado o OpenSSL já instalado com o Git, somente no processo de teste, e toda a suíte foi repetida com sucesso. As demais correções de execução ocorreram na fixture de teste (autenticação/CA Kubernetes, descoberta/watch e metadados de Pod/container), sem ignorar etapas nem retirar as asserções de negócio.

Ferramentas: Python 3.14.6, PyYAML 6.0.3, kubectl 1.36.1/Kustomize 5.8.1 e OpenSSL 3.5.6. A imagem da fixture é `python:3.14.0-slim`. Os digests usados estão no resultado sanitizado. Os aliases de componentes já existentes em 0.161.0 geram avisos de depreciação, sem falha na validação ou execução.

## Limites e aceite pendente

O teste de exportação mantém as três pipelines OTLP e troca apenas dependências externas por uma API Kubernetes e um destino HTTP locais, com JSON no exporter para inspecionar os dados. Os receivers Kubernetes/CloudWatch completos são construídos/validados, mas sua coleta real não foi executada. As fixtures não comprovam RBAC/IAM reais, Pod Identity, resolução do Secret, TLS/egresso externo ou ingestão no New Relic.

O [guia](../../kubernetes/observability/README.md#aceite-no-destino-externo--pendente-de-hom) contém port-forward local, emissão de span sintético com identificador próprio e NRQL para consulta pelo conector/API NerdGraph. Na próxima subida de Hom, registrar SHA/digest, timestamp UTC e resposta positiva do New Relic com serviço, ambiente e cluster esperados. HTTP 200 no receiver ou probe de saúde não bastam para esse aceite. Nenhuma chave deve integrar os registros.

O primeiro e o terceiro critérios locais da tarefa estão atendidos. O segundo, recepção no destino externo, permanece aberto. A próxima tarefa executável é **REQ-10-02 — Instrumentar os serviços e o compositor com OpenTelemetry**: as dependências REQ-01-01 e REQ-01-06 estão concluídas e a implementação pode começar antes de Hom. REQ-10-08/09/10 permanecem com seus pré-requisitos de aceite pendentes.
