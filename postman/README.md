# Demonstração da Fase 4 pelo Gateway

[Coleção YAML v3](Fase4/) · [Ambiente Hom sem sessão](environments/Hom.environment.yaml) · [Contrato candidato avaliado](../contracts/release-candidate/openapi.json) · [Revisões e checksums](contract-lock.json)

Esta é a coleção central de demonstração em Infraestrutura: **61 requisições**, preparação de sessão e três pastas independentes. Substitui, para a Fase 4, os roteiros de orçamento de `GerenciamentoMecanicaSistema/postman`. O acervo anterior permanece como histórico; suas rotas `/budget`, exclusão de OS e probes não fazem parte desta coleção pelo Gateway.

## Formato e sessão local

A coleção **Postman Collection v3 em YAML** usa o layout Native Git em `postman/Fase4/`, com um `.resources/definition.yaml` para cada pasta e um arquivo `*.request.yaml` por requisição. A propriedade `order` determina a ordem dentro de cada pasta. Abra o repositório na Local View do Postman e selecione a coleção indicada no [descritor local](../.postman/resources.yaml). No Postman CLI 1.102.0, execute `postman collection lint postman/Fase4` para validar o layout nativo.

Copie o environment para um arquivo local ignorado pelo Git e renomeie seu `name` para identificar sua sessão:

```powershell
Copy-Item postman/environments/Hom.environment.yaml postman/environments/Hom.local.environment.yaml
```

Preencha os valores nessa cópia/na sessão local do Postman. Senhas, JWTs, código/desafio e IDs/versões de execução começam vazios no template versionado. Não exporte a sessão sobre os arquivos versionados. `artifacts/`, ambientes `*.local.environment.yaml` e dependências instaladas localmente ficam fora do Git.

| Variável | Como preencher |
| --- | --- |
| `gateway_url` | URL do **Gateway Hom provisionado agora**, incluindo `/hom`, sem `/` final. Todas as chamadas, inclusive autenticação, usam essa mesma base. |
| `mechanic_name`, `mechanic_password` | Credenciais locais de um Mechanic ativo; nome inicial `Mechanic`, senha somente local. |
| `customer_document`, `vehicle_plate` | Cliente ativo e placa de seu veículo de teste. A preparação confere o vínculo cadastral. |
| `service_description`, `material_name`, `material_brand` | Filtros que retornem exatamente um serviço e um material do ensaio. |
| `customer_id`, `vehicle_id`, `service_id`, `material_id` | Capturados pela preparação ou preenchidos localmente com os UUIDs conferidos. |
| `mechanic_token`, `customer_token` | Emitidos na preparação ou fornecidos localmente. Customer deve ser o titular da OS. |
| `service_quantity`, `material_quantity` | Quantidades inteiras positivas; padrão 1 serviço e 2 materiais. |
| `poll_interval_ms`, `poll_timeout_ms` | Padrão 1.000/30.000 ms para aguardar confirmações de negócio. |
| `payment_timeout_ms` | Padrão 300.000 ms; espera a consulta financeira confirmar a quitação. |
| `revision_comment` | Comentário do pedido de alteração. |

O valor de `gateway_url` permanece vazio no template. Com Hom provisionado, obtenha o endpoint atual pelo responsável pelo ambiente ou pelo parâmetro SSM `/mecanica/hom/gateway/v2/endpoint`, usando a identidade de leitura do ambiente. O servidor `.invalid` do contrato candidato é um placeholder. O hostname do snapshot histórico também não deve ser copiado como configuração atual. Ao provisionar o ambiente ou recriar o Gateway, confira e atualize a URL do webhook no Mercado Pago Developers, incluindo o stage e `/webhooks/mercado-pago`, antes de testar o pagamento.

## Preparação manual

Execute as chamadas de `00 Preparacao manual` separadamente:

1. `Login Mechanic`: guarda o JWT recebido como string JSON em `mechanic_token`.
2. `Solicitar codigo Customer`: limpa código/desafio/token anteriores, envia somente o documento e guarda o desafio. **202 é genérico** e não confirma cadastro/envio.
3. Consulte o código de oito dígitos no SMTP4dev privado pelo acesso autorizado do ambiente; preencha apenas `customer_code` localmente e execute `Confirmar codigo Customer`. A confirmação guarda o JWT e limpa o código após qualquer resposta. Não há consulta de código em banco/log/debug nem captura SMTP automática na coleção.
4. Localize cliente, veículo, serviço e material com as quatro consultas restantes. Os filtros devem retornar um registro; o cliente precisa estar ativo e o documento do veículo deve corresponder ao cliente.

Não rode a pasta inteira como preparação automática: há intervenção manual entre pedido e confirmação do código. O Customer JWT dura dez minutos; se expirar durante a demonstração, renove-o e retome as consultas com os IDs locais preservados. Os limites de pedido/validação do código continuam no contrato Auth.

## Três roteiros

Cada pasta começa com novas consultas de preço/saldo e abre **uma nova OS**, sem itens na criação. Em seguida inicia o diagnóstico, inclui os itens e conclui o diagnóstico com `202/WaitingForQuote`. Os scripts aguardam `WaitingForApproval` e consultam a proposta antes de decidir sua versão.

`success_*`, `rejected_*` e `revision_*` são estados locais separados: um roteiro não reutiliza a OS/versão de outro. A primeira chamada de cada roteiro limpa somente seu próprio estado anterior. Execute sequencialmente, com saldo suficiente e sem alterações concorrentes nos registros de teste.

### 01 — Aprovação, pagamento e entrega

A execução que gera uma nova cobrança exige aprovação explícita do usuário para aquela geração.

Execute `01 Abertura ate QR`: cria/diagnostica a OS, aprova a versão consultada, aguarda `WaitingForExecution`, inicia/conclui o reparo e espera a cobrança pagável. A consulta confirma valor/BRL, versão, QR não vazio e vencimento futuro; guarda apenas o `charge_id` na sessão. As instruções ficam na resposta de `14 Consultar QR pagavel`.

Pague a cobrança pelo meio de teste autorizado do ambiente. Depois execute `02 Apos pagamento`: aguarda cobrança `PAID` e pagamento `APPROVED` da mesma cobrança/versão, confere `WaitingForDelivery` e só então registra a entrega. O final exige `Delivered`, reserva `COMPLETED` e saldo disponível reduzido pela quantidade consumida, com reservado igual ao saldo inicial.

A coleção não assina webhooks, não chama diretamente o Mercado Pago nem marca quitação por variável local. A quitação deve ser processada pelo sistema. É possível executar a pasta completa no Runner se o operador pagar o QR dentro da espera configurada; as duas partes também permitem pausar explicitamente para o pagamento.

### 02 — Recusa definitiva

Abre outra OS, consulta sua proposta e envia `PATCH /Orders/{order_id}/quotes/{quote_version}/decision` com `approved: false`. Espera **`Finished`**, proposta `REJECTED`, ausência de cobrança/pagamento e reserva `RELEASED`. O saldo deve voltar aos valores iniciais. Não executa entrega de uma OS recusada.

### 03 — Pedido de alteração

Abre outra OS e envia `POST .../request-changes` com comentário. Espera `InDiagnosis` e reserva `EDITABLE`, mantendo os materiais reservados. Acrescenta uma unidade do serviço, conclui novo diagnóstico e exige uma versão de orçamento **maior que a anterior**, ainda `AWAITING_DECISION`, sem cobrança, com o total revisado e reserva novamente `LOCKED`. Termina aguardando nova aprovação, com a reserva mantida; sua liberação posterior pertence ao próximo passo de negócio/ao ciclo do ambiente.

## Esperas e asserções

No Runner, `pm.execution.setNextRequest` repete **somente GETs** até o estado/versão esperados, respeitando intervalo, tempo e limite de tentativas. Um timeout interrompe o roteiro e informa a etapa; não repete abertura, decisão, conclusão ou entrega. Com o botão Send, envie novamente a consulta de espera depois da evolução do sistema; o encadeamento automático é uma função do Runner.

As asserções conferem UUID da OS, versão, perfis previstos, quantidades, valores em BRL, ausência de cobrança na recusa/revisão, reserva e saldo. A resposta parcial do Compositor interrompe o roteiro. Na recusa e na revisão, são esperados somente os avisos `NOT_GENERATED` para cobrança/pagamento e, durante o retorno ao diagnóstico, para o próximo orçamento. O total esperado é calculado dos preços/quantidades consultados, com arredondamento decimal por unidade para duas casas; não é copiado do orçamento retornado.

Um retorno HTTP inesperado ou uma asserção de negócio falha interrompe a sequência. Investigue a Saga antes de reenviar comandos. As variáveis locais e relatórios podem conter dados da sessão; mantenha-os fora do Git.

## Contrato e rastreabilidade

O [lock ativo](contract-lock.json) vincula a coleção ao pacote **fase4-2026-12-27-rc1**, estado `candidate`, introduzido no commit completo `7cc6961cda049f901e2be4d00905548561ceeed8` de Infraestrutura e integrado em `develop`. O [manifesto](../contracts/release-candidate/manifest.json) conserva as seis fontes por repositório, SHA completo e checksum. O OpenAPI é lido diretamente do pacote central, sem criar uma cópia divergente em `postman/`.

O validador confere hash/versão/estado do contrato e do manifesto, revisões e hashes das seis fontes, mapa público e metadados de origem do OpenAPI. Em seguida, confere métodos/paths e perfis das requisições contra `config/public-routes.json` e os 16 corpos contra o contrato consolidado de 43 operações. `npm test` também executa os testes negativos desse vínculo antes da suíte Newman.

O [lock histórico](contract-lock.hom-2026-12-22.json) preserva integralmente o lock anterior. Seu [snapshot](contracts/hom-validation.openapi.json), versão `hom-validation-2026-12-12`, foi o contrato usado na rodada integrada concluída em 22/12/2026. Ambos têm hashes conferidos pelo lock ativo. `hom_execution` identifica esse aceite como **histórico**, vinculado à evidência integrada em `72e1c88ae7d2d35273c31939d4a4218ac11a3b8d`; ele não declara os commits do candidato implantados ou testados em Hom.

Os seis contratos do candidato mantêm o mesmo conteúdo JSON das fontes históricas. A revalidação local cobre a compatibilidade documental; a geração de uma release final ou a troca de suas revisões exige revisar novamente o pacote e atualizar o lock. O candidato ainda não é uma release final publicada. [Guia do pacote externo](../contracts/README.md).

## Validação local reproduzível

Pré-requisitos: Python 3, Node.js 24 e npm. Na raiz de Infraestrutura, prepare um ambiente Python local e as dependências de teste:

```powershell
python -m venv artifacts/postman/venv
& ./artifacts/postman/venv/Scripts/python.exe -m pip install -r postman/requirements.txt
npm --prefix postman ci
$env:POSTMAN_PYTHON = (Resolve-Path artifacts/postman/venv/Scripts/python.exe).Path
npm --prefix postman test
```

Em Linux/macOS, use `artifacts/postman/venv/bin/python` para `POSTMAN_PYTHON`. O validador normaliza os arquivos nativos em memória e baixa/cacheia o [schema oficial v3](https://schema.postman.com/collection/json/v3.0.0/draft-07/collection.json) e exige o checksum registrado. Para usar uma cópia já conferida, informe `POSTMAN_SCHEMA` com seu caminho local.

Os testes executam os scripts reais no sandbox Postman/Newman **apenas contra um Gateway simulado em loopback**. O YAML v3 continua sendo a fonte versionada; um JSON v2.1 equivalente é gerado somente em `artifacts/postman/` para compatibilidade com o runner. Esse artefato não muda o formato da coleção nem certifica a importação/execução pelo cliente Postman em Hom.

Os testes cobrem todas as requisições, os três finais, autenticação/preparação, polling e rejeições de dados incoerentes. Resultados estruturais e de scripts ficam em `artifacts/postman/structure-verification.json` e `scripts-verification.json`. Nenhum teste local usa credencial real, chama Hom ou gera cobrança. O relatório distingue `release_status`/`release_version`/`release_revision`, `historical_hom` e `hom_execution`: a execução local não é registrada como uma execução integrada.

[Evidência da REQ-11-09](../docs/evidencias/req-11-09-postman.md). Os três roteiros foram exercitados em Hom com o Postman CLI 1.102.0 e dados de teste. A correção nativa já está integrada e o lock está vinculado ao candidato da entrega; esta atualização permanece **em revisão** até sua integração. A publicação do Swagger UI pertence à REQ-11-10.
