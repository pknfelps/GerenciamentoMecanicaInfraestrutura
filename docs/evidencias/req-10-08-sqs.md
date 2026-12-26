# REQ-10-08 — validações locais de SQS/DLQ

As duas suítes solicitadas foram executadas no checkout principal de Infraestrutura, branch `feature/req-10-08-metricas-nativas-sqs-dlq`.

| Execução | Resultado | Duração |
| --- | --- | --- |
| Collector completo | 5 aprovados, zero falhos/ignorados | 14,504 s |
| Operacional completo, após correção do PATH | 85 aprovados, zero falhos/ignorados | 16,770 s |

A suíte operacional inclui os cinco testes do Collector; são **85 testes distintos**. As duas execuções completas do Collector exportaram, cada uma, 60 casos OTLP e 24 séries SQS sintéticas, considerando Hom e Prd. Ambos os overlays passaram pela validação nativa da imagem Contrib 0.161.0. Não houve alteração funcional após as execuções.

## Dependência de ambiente corrigida

A primeira execução operacional encontrou `FileNotFoundError` ao invocar OpenSSL no teste de TLS. O OpenSSL 3.5.6 já instalado em `C:/Program Files/Git/mingw64/bin` foi acrescentado **somente ao PATH do processo de teste**. A suíte operacional inteira foi então repetida e aprovada. Nenhum teste foi ignorado ou substituído. Os pré-requisitos foram corrigidos na documentação.

## Evidências locais

Na pasta `artifacts/collector/`, fora do Git:

- `validacao-collector.log` e `validacao-collector.json`: primeira suíte aprovada.
- `validacao-operacional.log`: execução final da suíte completa aprovada.
- `validacao-operacional-collector.json`: relatório do Collector na execução operacional aprovada.
- `validacao-operacional-primeira-tentativa.log`: falha ambiental inicial preservada.
- `req-10-08-verification.json`: índice com contadores, tempos, revisão testada e hashes SHA-256 dos logs.
- `{hom|prd}/sqs/`: configuração e logs sintéticos da exportação SQS.

Os containers e redes de teste foram removidos pelas próprias suítes. A conferência posterior não encontrou containers `req1001-test-*` ou `req1008-test-*` residuais. O Docker Desktop permanece disponível.

## Alcance das provas

Os casos confirmam as consultas nativas selecionadas pelo inventário de provisionamento, estatística Maximum, período, ambiente e ausência de descoberta. A exportação sintética passa pelos processadores CloudWatch e exporter reais para verificar nomes, unidades, QueueName, ambiente, região, valores incluindo zero e exclusão de atributos livres.

Essas provas usam Docker local, fixtures Kubernetes/OTLP e dados sintéticos. A coleta AWS real via GetMetricData/Pod Identity e a ingestão/consulta no New Relic continuam pendentes da próxima subida de Hom. Não houve deploy, apply ou destruição de recursos AWS.

[Contrato, consultas e reprodução](../../kubernetes/observability/sqs.md).
