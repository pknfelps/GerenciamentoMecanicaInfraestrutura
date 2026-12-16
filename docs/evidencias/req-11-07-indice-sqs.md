# Índice de contratos SQS — REQ-11-07

[Índice SQS](../arquitetura/integracoes.md#publicação-direta-nas-filas-dos-consumidores) · [Tarefa no Notion](https://app.notion.com/p/42490f7d0db681f7aac9fbc5316f64fd)

Conferência de **16/12/2026**, branch `feature/req-11-indexar-contratos-sqs`, base de Infraestrutura `824f9af0c8471b8997540fa97977eab024d5e7d6`. Alterações restritas a cinco documentos Markdown: índice central, entradas de navegação, referências da Saga e esta evidência.

## Cobertura do índice

O índice reúne **13 tipos, três produtores e quatro consumidores**: 12 mensagens da Saga e `SendEmail` operacional. Cada linha identifica tipo, produtor, consumidor/fila, `schema_version`, schema e exemplo no repositório do produtor, com SHA completo publicado. Todos os formatos conferidos são v1; a versão do formato não é a versão do orçamento.

O schema de `SendEmail` pertence a OS; a EmailFunction mantém seu leitor. `budget_available`/`status_changed` são notificações operacionais; o código de acesso por Invoke não é outra rota SQS. Os fluxos de emissão, aprovação/reparo/quitação, revisão, recusa e compensação estão ligados aos [diagramas da Saga](../arquitetura/saga.md). `ReservationCompleted`, `ReservationCompensated` e `PaymentConfirmed` identificam as confirmações que permitem avançar as respectivas etapas.

## Fontes publicadas

| Repositório | SHA fixado no índice |
| --- | --- |
| OS | `784cf373b9372e844794b877b0b58320317ff933` |
| Catálogo e Estoque | `06daa923ad98962f6a769f84083874e88ae6fb7f` |
| Pagamento | `633caa15253f70071d3164974ded3e4a693e3dde` |
| Serverless, leitor Email | `61a5fa24a28a3ec52b3f283cca0a9d9d5679eef8` |

São revisões já publicadas, confirmadas pelo conector GitHub. Os schemas/exemplos e os quatro leitores são idênticos aos checkouts atuais; as branches recentes de documentação/testes não são pré-requisito para acessar esses alvos. O índice não duplica os contratos nem altera o [mapa de roteamento](../../config/sqs-queues.json).

## Resultado das verificações

| Conferência | Resultado |
| --- | --- |
| Paridade com o mapa | **13/13 rotas**, sem omissão/duplicata; produtor, consumidor e sufixo da entrada correspondentes. |
| Inventário dos produtores | Todos os schemas v1 dos três produtores aparecem no índice. |
| JSON Schema Draft 2020-12 | **13/13 schemas estruturalmente válidos** e **13/13 exemplos aprovados**, com `jsonschema` 4.25.1 e `FormatChecker`. |
| Envelope e versão | Tipo/versão coincidem entre linha, schema e exemplo; os 13 exigem message_id/message_type/schema_version/order_id e permitem atributos adicionais. |
| Consumidores | **Quatro leitores conferidos**, reconhecendo v1 e os tipos destinados a cada entrada. Conferência do código por revisão, sem alegar execução de consumo nesta rodada. |
| GitHub por API/conector | **30/30 arquivos confirmados**: 13 schemas, 13 exemplos e quatro leitores. Os blob SHAs remotos coincidem com os objetos Git locais das revisões publicadas. |
| Fluxos e navegação | Os 13 tipos aparecem nos encadeamentos; links relativos, arquivos por revisão e âncoras dos cinco documentos conferidos. |
| Diff | `git diff --cached --check` aprovado; alteração somente documental. |

A primeira passagem detectou uma referência a um documento de Email que existia somente no disco, fora do commit. O índice usa o README versionado da EmailFunction. Nenhum link para esse arquivo local foi mantido.

Relatórios locais em `artifacts/req-11-07/`, ignorados pelo Git: `verification.json` reúne o resultado do índice, revisões, hashes dos schemas/exemplos, leitores e navegação; `github-verification.json` registra os 30 blob SHAs confirmados remotamente. A validação leu todos os pares nas revisões fixadas, comparou o conjunto completo ao mapa e conferiu a correspondência dos fluxos; não selecionou apenas um subconjunto de mensagens.

Esta mudança não exige subir Docker/aplicações, pois não altera schemas, código ou runtime. A conferência documental passou integralmente; execução de Saga/SQS/SMTP e aceites de release/Hom continuam nas respectivas tarefas. [Reprodução local](../../local/saga/README.md) · [Operação e recuperação](../../operations/saga-recovery.md).

A REQ-11-07 entrega o índice versionado. A publicação do commit documental segue o fluxo do repositório, sem inferir uma release entregue ou um ambiente provisionado. Não houve push, PR, consulta/acompanhamento de CI ou operação AWS. O cache preexistente `operations/__pycache__/` foi preservado.
