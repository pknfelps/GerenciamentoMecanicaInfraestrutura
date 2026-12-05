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
