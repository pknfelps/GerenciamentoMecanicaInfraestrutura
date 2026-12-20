# Simulador de webhook — verificação da REQ-11-05

Rodada de 16/12/2026, branch `fix/req-11-atualizar-simulador-mercado-pago`, base `89ac6be7aa8e2ab5b0879ac2eb2869c9be5e7532`. [Tarefa no Notion](https://app.notion.com/p/42490f7d0db681fdaab2fc3f95f0dcf4).

A execução ampliada de Pagamento encontrou HTTP 401 no webhook do WireMock: o receptor normalizava o ID da order no manifesto HMAC, mas o [emissor sintético](../../tests/bdd/Support/MercadoPago/MercadoPagoWebhook.cs) assinava o ID em maiúsculas. A correção normaliza somente o ID assinado com `ToLowerInvariant()`; o query string e o corpo mantêm o identificador original. Não altera o receptor nem adiciona dados de assinatura a cabeçalhos de diagnóstico.

## Verificação observada

- Solução completa de Pagamento com `SagaIntegration=true` e `BddMercadoPago=true`, sem filtro: **280 aprovados, zero falhos/ignorados**, após corrigir também a fixture operacional de OS e o pacote transitivo no repositório Pagamento. Cobertura de Pagamento **2.627/3.086 linhas, 85,13%**.
- O cenário WireMock usa order com ID em maiúsculas, passa pelo receptor real, concilia o pagamento e confere `PaymentConfirmed`. Esse cenário verifica a compatibilidade do emissor corrigido com o receptor, sem acesso ao Mercado Pago real.
- A suíte BDD central executada com `dotnet test tests/bdd/Mecanica.Bdd.csproj -c Release --logger trx --results-directory artifacts/req-11-05/bdd-results` teve **12 aprovados e dois ignorados** por ausência de Gateway/Hom. Os casos ignorados são aprovação/pagamento/entrega e recusa definitiva; **não há aceite da suíte central completa** nesta rodada.
- Smoke SQS local aprovado com envio/recebimento/confirmação, DLQ e redrive. As repetições de Pagamento usaram filas novas e `--include-email`; os componentes carregaram credenciais e CA temporárias com validação TLS.

Logs/TRX BDD e preparo/encerramento SQS ficam em `artifacts/req-11-05/`, ignorados pelo Git. O resultado completo de Pagamento fica em `Pagamento/artifacts/req-11-05/final/`, com resumo versionado no repositório do serviço. Hom, release e evidências da versão entregue continuam pendentes na REQ-11-05; essa rodada não conclui esses aceites.

Os containers temporários foram encerrados e o manifesto/credenciais/CA do SQS removidos por `sqs.py down`. Não houve push, PR, consulta/acompanhamento de CI, mudança em Terraform/workflow ou operação na conta AWS. O diretório preexistente `operations/__pycache__/` foi preservado.
