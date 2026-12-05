# Base dos testes BDD

Na raiz de Infraestrutura, execute o projeto BDD.

```sh
dotnet test tests/bdd/Mecanica.Bdd.csproj --logger trx --results-directory artifacts/bdd
```

O cenário `@local` usa um Gateway simulado dentro do processo e exercita as ligações em Gherkin em português, o contexto de uma OS nova e as chamadas HTTP por perfil. O comando também executa os testes de configuração e da espera assíncrona. Os resultados ficam em `artifacts/bdd`.

Os cenários integrados podem carregar a configuração do ambiente com `BddSettings.FromEnvironment()`.

| Variável | Valor |
| --- | --- |
| `BDD_GATEWAY_URL` | URL base do Gateway de teste, incluindo o estágio quando aplicável |
| `BDD_MECHANIC_TOKEN` | JWT válido de um mecânico |
| `BDD_CUSTOMER_TOKEN` | JWT válido do cliente titular |
| `BDD_CUSTOMER_ID`, `BDD_VEHICLE_ID` | UUIDs de um cliente ativo e de um veículo vinculado a ele |
| `BDD_SERVICE_ID`, `BDD_MATERIAL_ID` | UUIDs de um serviço e um material de teste com os preços e saldo esperados pelo cenário |

Informe os tokens no ambiente do processo. A abertura usa `POST /Orders` e guarda o identificador retornado no contexto do cenário. A espera consulta imediatamente, repete a cada segundo e limita cada etapa a 30 segundos. Ao expirar, o erro informa `order_id`, a condição esperada e a última observação fornecida pelo passo.

## Mercado Pago simulado

O WireMock.Net implementa `POST /v1/orders` e `GET /v1/orders/{id}` para ordens de QR dinâmico. Cada cobrança mantém o mesmo vínculo com a order e o mesmo valor em BRL. O passo de confirmação prepara a order quitada e envia `POST /webhooks/mercado-pago` pelo Gateway, com a assinatura gerada pelo segredo de teste.

A execução integrada inicia o simulador antes de criar a cobrança. Se o serviço rodar em outro processo ou contêiner, inicie o simulador em um endereço acessível a Pagamento e aponte `MercadoPago__OrdersBaseUrl` para esse endereço. Use `ASPNETCORE_ENVIRONMENT=Bdd` e configure `MercadoPago__AccessTokenSecretId` e `MercadoPago__WebhookSecretId` com os identificadores das credenciais sintéticas. O token do servidor WireMock e o segredo usado pelo passo devem corresponder aos valores de teste.

O cenário local roda junto com a suíte BDD. O teste abaixo exercita separadamente o webhook e o processamento de Pagamento com DynamoDB Local, Docker e o mesmo simulador de Infraestrutura. Mantenha os repositórios Infraestrutura e Pagamento lado a lado e execute na raiz de Pagamento.

```sh
dotnet test tests/GerenciamentoMecanicaPagamento.Tests -p:BddMercadoPago=true --filter FullyQualifiedName~MercadoPagoWireMockTests
```
