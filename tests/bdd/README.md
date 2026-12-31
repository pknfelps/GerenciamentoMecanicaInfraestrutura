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

## Workflow em duas fases

O workflow `BDD integrado` separa a preparação da execução para que restore e build não consumam os JWTs de Hom. As duas fases usam **o mesmo commit da suíte**, independente dos cinco SHAs implantados informados para o relatório.

1. Dispare `bdd.yml` com `operation=prepare`. Não informe tokens novos ainda. Essa fase usa um runner GitHub `ubuntu-24.04`, não acessa o GitHub Environment Hom nem a AWS, não consulta o Gateway e não cria OS ou cobrança. O `dotnet build` inclui restore e publica a saída completa, com manifesto e SHA-256 de cada arquivo, no artefato `bdd-suite-<suite_sha>`, retido por sete dias.
2. Aguarde a preparação concluir com sucesso e anote o **ID numérico da execução**. Use uma execução nova de prepare se precisar refazer o pacote. Se a branch avançar, prepare novamente a nova revisão.
3. Com o runner privado e o provedor sintético já preparados e disponíveis, obtenha sessões novas pelo fluxo normal de autenticação e atualize os Secrets `BDD_MECHANIC_TOKEN` e `BDD_CUSTOMER_TOKEN` de Hom. Faça isso **depois** da preparação e imediatamente antes de execute, sem outra execução BDD aguardando na fila. O workflow não emite nem renova sessões e não recebe novas credenciais de login/OTP.
4. Somente após autorização para os testes com efeitos, dispare o mesmo workflow/ref com `operation=execute`, `prepared_run_id=<ID da preparação>` e os cinco SHAs completos implantados. Execute cria OSs e uma cobrança **sintética**; uma autorização para preparar/alterar o workflow não autoriza executar esses cenários.

A origem da preparação é conferida pela API do GitHub: mesmo repositório, workflow, evento manual, commit e execução concluída com sucesso. O download usa o nome vinculado ao SHA. Antes de acessar Hom, o executor confere o manifesto, o ID e todos os checksums. O job de execução tem apenas leitura de Actions adicional para recuperar o artefato.

Os dois JWTs precisam ter pelo menos **480 segundos (8 minutos)** de validade restante, conferidos antes e depois das sete leituras de prontidão. A leitura local de `exp` serve somente para planejar a execução: assinatura, emissor, audiência e permissões continuam sendo validados pelo Gateway. Nenhum token ou payload é registrado no relatório; somente a validade restante em segundos. Token vencido, malformado ou com janela insuficiente interrompe antes de abrir qualquer OS.

Os cenários executam a DLL preparada com `dotnet vstest`, sem chamar MSBuild, restore ou build. A preparação não transporta Secrets: somente os binários públicos da suíte e o manifesto. O relatório `revisoes.json` vincula a execução à preparação, ao commit da suíte e aos cinco SHAs dos serviços. A aprovação exige ao menos dois cenários aprovados e nenhum cenário falho ou não executado.

Para validar localmente a correção sem acessar Hom, execute os testes Python e todos os cenários/testes locais do BDD:

```sh
python -B -m unittest discover -s operations -p test_bdd_flow.py -v
dotnet test tests/bdd/Mecanica.Bdd.csproj -c Release --filter 'TestCategory!=integrated' --logger trx --results-directory artifacts/bdd-local
```

O filtro local exclui explicitamente os dois cenários que exigem Hom; ele não substitui o aceite integrado. Nunca execute a tag `integrated` apontando para Hom sem autorização.

## Mercado Pago simulado

O WireMock.Net implementa `POST /v1/orders` e `GET /v1/orders/{id}` para ordens de QR dinâmico. Cada cobrança mantém o mesmo vínculo com a order e o mesmo valor em BRL. O passo de confirmação prepara a order quitada e envia `POST /webhooks/mercado-pago` pelo Gateway, com a assinatura gerada pelo segredo de teste.

A execução integrada inicia o simulador antes de criar a cobrança. Se o serviço rodar em outro processo ou contêiner, inicie o simulador em um endereço acessível a Pagamento e aponte `MercadoPago__OrdersBaseUrl` para esse endereço. Use `ASPNETCORE_ENVIRONMENT=Bdd` e configure `MercadoPago__AccessTokenSecretId` e `MercadoPago__WebhookSecretId` com os identificadores das credenciais sintéticas. O token do servidor WireMock e o segredo usado pelo passo devem corresponder aos valores de teste.

O cenário local roda junto com a suíte BDD. O teste abaixo exercita separadamente o webhook e o processamento de Pagamento com DynamoDB Local, Docker e o mesmo simulador de Infraestrutura. Mantenha os repositórios Infraestrutura e Pagamento lado a lado e execute na raiz de Pagamento.

```sh
dotnet test tests/GerenciamentoMecanicaPagamento.Tests -p:BddMercadoPago=true --filter FullyQualifiedName~MercadoPagoWireMockTests
```

## Evidência integrada em Hom — 21/12/2026

A [execução BDD integrado nº 50944499614](https://github.com/pknfelps/GerenciamentoMecanicaInfraestrutura/actions/runs/50944499614) concluiu com sucesso na revisão `599d6d626149bf8bd2bc4aedfe9b3da4655fd24e` da suíte. O [artefato bdd-hom-50944499614-1](https://github.com/pknfelps/GerenciamentoMecanicaInfraestrutura/actions/runs/50944499614/artifacts/17500132725) contém `bdd-integrado.trx` e `revisoes.json`.

A verificação do artefato em 22/12/2026 confirmou **2 cenários executados, 2 aprovados, zero falhos e zero não executados**.

| Cenário na revisão avaliada | OS de teste (prefixo do UUID) | Duração no TRX | Resultado |
| --- | --- | --- | --- |
| [Aprovação, pagamento e entrega](https://github.com/pknfelps/GerenciamentoMecanicaInfraestrutura/blob/599d6d626149bf8bd2bc4aedfe9b3da4655fd24e/tests/bdd/Features/AtendimentoCompletoDaOs.feature) | `524edf64` | 12,899 s | `Delivered`, orçamento `APPROVED`, cobrança `PAID`, pagamento `APPROVED` |
| [Recusa definitiva](https://github.com/pknfelps/GerenciamentoMecanicaInfraestrutura/blob/599d6d626149bf8bd2bc4aedfe9b3da4655fd24e/tests/bdd/Features/RecusaDefinitivaDaOs.feature) | `93912774` | 4,386 s | `Finished`, orçamento `REJECTED`, sem cobrança ou pagamento |

Os UUIDs completos constam na saída dos testes no TRX. A conferência posterior pelo Gateway confirmou os estados finais e o saldo disponível de 8 unidades, ante 10 iniciais, com saldo reservado igual a zero. Os dois cenários terminaram dentro de 30 segundos; mantém-se o limite de 30 segundos por espera assíncrona e o intervalo de consulta de um segundo da suíte avaliada.

| Componente | Revisão testada |
| --- | --- |
| Atendimento | `2126c479490f61157fe8059fb73caab8d7458ae9` |
| OS e Compositor | `fa754d53c602e3018ca93c73b524b83e0cc3c108` |
| Catálogo e Estoque | `690f8de3b24b9b06afe0aaf029980a97ae2dcdbf` |
| Pagamento | `254e5f1c526fd2a995ed7a867e4dc094ef58802c` |
| Gateway e suíte | `599d6d626149bf8bd2bc4aedfe9b3da4655fd24e` |

A execução utilizou um WireMock privado em Hom e credenciais sintéticas. Após o teste, o perfil Staging de Pagamento foi restaurado e os recursos temporários e secrets BDD do GitHub foram removidos. A conferência de 22/12/2026 encontrou as mesmas revisões implantadas e os cinco workloads prontos.

O SHA-256 do ZIP publicado confere com o registrado pelo GitHub (`b6b9aec4bd4d5bd8ec04d9bbd414538b83cf92fa24277b1e7270f7d5a5db6780`). O TRX tem SHA-256 `dbb883e613304949df9fe16d06c57f9127b90deefb80fcf6a85786bd36170169`. O artefato tinha validade até 22/03/2027 na conferência. Os arquivos brutos permanecem no artefato da execução.

A execução integrada e sua evidência estão comprovadas. O fechamento formal da [REQ-07-06](https://app.notion.com/p/42490f7d0db681658422c7abe7ab238b) depende do aceite pendente da REQ-03-22.
