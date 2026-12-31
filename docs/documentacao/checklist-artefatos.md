# Checklist dos artefatos por serviço

[Guia de aplicação](README.md) · [Modelo de README](modelo-readme.md) · [Arquitetura](../arquitetura/README.md)

Pré-conferência da REQ-11-11 em 27/12/2026 para o candidato fase4-2026-12-27-rc1 e as correções locais dos READMEs: **48/60 itens aprovados localmente e 12/60 pendentes**, após a coleta atual de testes/cobertura da REQ-06-08. Ainda não é o aceite de uma release final. A existência de um arquivo no inventário não marca seu aceite. Cada campo de evidência deve identificar serviço, revisão e alvo verificável; dados de cobertura e deploy continuam pendentes até a respectiva execução/publicação.

## Critérios de conferência

`[ ]` significa pendente. Marque `[x]` somente com a referência da revisão/evidência no registro do serviço. Use `N/A — motivo` quando a condição não existir naquele serviço, como fila própria em Atendimento; a justificativa deve constar no README. Uma mesma release não dispensa a cobertura individual dos quatro assemblies. Nesta rodada, `[x]` identifica a conferência documental local, com correções de README ainda aguardando integração; não declara um novo deploy ou publicação de release.

| ID | Item e forma de conferir | Atendimento | OS | Catálogo e Estoque | Pagamento |
| --- | --- | --- | --- | --- | --- |
| A01 | README com as seis seções na ordem aprovada e responsabilidade/dados do proprietário identificados. | [x] | [x] | [x] | [x] |
| A02 | Código-fonte, solução, testes e configuração de build acessíveis na revisão entregue. | [x] | [x] | [x] | [x] |
| A03 | Banco/modelo e fronteiras descritos, com links para schema/carga ou tabelas/índices e responsável pelo provisionamento. | [x] | [x] | [x] | [x] |
| A04 | Chamadas HTTP/Invoke e eventos publicados/consumidos descritos com contratos, produtor/consumidor e versão quando aplicável. | [x] | [x] | [x] | [x] |
| A05 | Papel na Saga e justificativa da coreografia no README, com link para sucesso, recusa, revisão e compensação na arquitetura geral. | [x] | [x] | [x] | [x] |
| A06 | Pré-requisitos, configuração local de exemplo, inicialização e chamada simples conferíveis sem valores de credenciais reais. | [x] | [x] | [x] | [x] |
| A07 | OpenAPI do serviço vinculado à revisão/release e contratos internos identificados; Postman central linkado quando publicado ou pendência explícita. | [x] | [x] | [x] | [x] |
| A08 | Dockerfile e comando de build identificados; imagem da entrega relacionada ao SHA e digest. | [ ] | [ ] | [ ] | [ ] |
| A09 | Deployment, Services, ServiceAccount/configuração e overlays Hom/Prd vinculados à revisão; probes e namespace do proprietário identificados. | [x] | [x] | [x] | [x] |
| A10 | CI/CD e destroy linkados, com finalidade e parâmetros/dependências explicados, incluindo acesso ao namespace e dados próprios. | [x] | [x] | [x] | [x] |
| A11 | Comando de testes e dependências reais/simuladas descritos; resultado TRX e testes ignorados identificados na evidência. | [x] | [x] | [x] | [x] |
| A12 | Cobertura de linhas do assembly de produção ≥ 80%, com filtro, linhas cobertas/executáveis, percentual e relatório preservado. | [x] | [x] | [x] | [x] |
| A13 | Release existente linkada no README, contendo referências ao relatório de cobertura, contrato e evidência de deploy da versão. | [ ] | [ ] | [ ] | [ ] |
| A14 | Evidência do deploy informa SHA integrado/testado, digest, ambiente, execução/tentativa, namespace/Deployment e rollout observado. | [ ] | [ ] | [ ] | [ ] |
| A15 | Links de arquitetura, contratos e evidências conferidos; pendências de Hom/release e limitações declaradas sem atribuir evidência indevida. | [x] | [x] | [x] | [x] |

## Conferência do candidato — REQ-11-11

[Relatório detalhado](../evidencias/req-11-11.md) · [Registro estruturado](../evidencias/req-11-11.json) · [Swagger público](https://pknfelps.github.io/GerenciamentoMecanicaInfraestrutura/) · [Lock Postman](../../postman/contract-lock.json)

As revisões abaixo são as fontes do pacote candidato. As correções de README não alteram essas fontes, o contrato ou o código de produção; ficam em branches documentais separadas até revisão/integração. Um commit documental novo não é tratado como revisão já testada/implantada em Hom.

| Serviço | Fonte do candidato | Correção local do README | Produção alterada desde o Hom registrado |
| --- | --- | --- | --- |
| Atendimento | [f8f51dd](https://github.com/pknfelps/GerenciamentoMecanicaAtendimento/tree/f8f51ddf17071ceaacf1c46a51e44e8f75e7a677) | `a4a6985` | Não; diferenças em README/destroy |
| OS / Compositor | [f1ee114](https://github.com/pknfelps/GerenciamentoMecanicaOS/tree/f1ee11497a6dd1af316688764cbf14aefcf2a52f) | `9366bf5` | Sim |
| Catálogo e Estoque | [24ce1a5](https://github.com/pknfelps/GerenciamentoMecanicaCatalogoEstoque/tree/24ce1a52357a6b492e74c26da6eb41f2c9377714) | `51d2d47` | Sim |
| Pagamento | [b603ad0](https://github.com/pknfelps/GerenciamentoMecanicaPagamento/tree/b603ad0702626e8c7891b85c3bd7c77e28d5f762) | `b3cf03f` | Sim |

Foram conferidos 153 links/caminhos nos quatro READMEs e corrigidas 28 referências ao commit ausente 89ac6be. As correções apontam para Infraestrutura 0f52191, revisão publicada. O relatório identifica a branch e o commit local por serviço. Contratos SQS: 13 schemas/exemplos válidos e iguais ao índice publicado. OpenAPI: seis fontes e consolidado válidos, 43 operações; Postman e Swagger usam o mesmo hash.

Os oito ZIPs históricos foram novamente conferidos por SHA-256 e seus TRX/cobertura relidos; metadados atuais confirmaram os oito artefatos de CI e cinco registros de deploy ainda acessíveis, com expiração em março de 2027. Essa retenção não substitui a preservação na release. Não há releases publicadas dos quatro serviços na consulta da rodada.

### Itens ainda sem aceite final

| Item | O que está verificado | O que falta |
| --- | --- | --- |
| A08 | Dockerfiles, comandos e digests do Hom histórico. | Relacionar a imagem à versão final selecionada, sem reutilizar digest antigo como prova do código atual. |
| A13 | URLs e artefatos de Actions identificados. | Criar/publicar a release autorizada com anexos e vinculá-la aos READMEs. |
| A14 | Cinco registros históricos têm SHA, digest, tentativa e revisão do Deployment. | Aceite do ciclo/revisões da entrega (REQ-08-12); três repositórios têm alterações de produção posteriores ao Hom registrado. |

O acesso público do Swagger foi comprovado pela REQ-11-10. O vínculo em notas de release e os rótulos antigos de publicação ainda precisam ser integrados/fechados. AUTH-16 é uma validação de produção de outra entrega e exige janela autorizada; não é usada para contornar as dependências desta checklist.

## Atualização de testes e cobertura — REQ-06-08

[Coleta atual](../evidencias/req-06-08.md) · [Pacotes por SHA](../evidencias/req-06-08-pacotes.json). As cinco medições individuais passaram com no mínimo 80% e todos os testes executados/aprovados, sem falhos/ignorados. Foram preparados quatro assets locais verificáveis, com TRX/XML completos e hash por arquivo. A11/A12 estão aprovados para a pré-conferência local; publicação/preservação definitiva nas releases continua em A13. O aceite de imagem/ciclo permanece em A08/A14. Esta atualização não atribui um novo deploy aos SHAs testados localmente.

## Fontes por serviço

Inventário inicial de 15/12/2026, mantido como histórico; as fontes da rodada atual constam na seção anterior. Os links por SHA fixam as fontes de revisão e podem depender da publicação dos commits locais; não são links de release nem comprovam que a versão tenha sido implantada.

| Serviço / revisão do inventário | Código, build e configuração | Kubernetes e operação | Contratos e dados |
| --- | --- | --- | --- |
| [Atendimento](https://github.com/pknfelps/GerenciamentoMecanicaAtendimento/tree/75b803e076cbbeedcaed2cbc679d48daa1fe82d2) | [src](https://github.com/pknfelps/GerenciamentoMecanicaAtendimento/tree/75b803e076cbbeedcaed2cbc679d48daa1fe82d2/src), [testes](https://github.com/pknfelps/GerenciamentoMecanicaAtendimento/tree/75b803e076cbbeedcaed2cbc679d48daa1fe82d2/tests), [solução](https://github.com/pknfelps/GerenciamentoMecanicaAtendimento/blob/75b803e076cbbeedcaed2cbc679d48daa1fe82d2/GerenciamentoMecanicaAtendimento.slnx), [Dockerfile](https://github.com/pknfelps/GerenciamentoMecanicaAtendimento/blob/75b803e076cbbeedcaed2cbc679d48daa1fe82d2/Dockerfile), [filtro de cobertura](https://github.com/pknfelps/GerenciamentoMecanicaAtendimento/blob/75b803e076cbbeedcaed2cbc679d48daa1fe82d2/coverage.config.xml). | [manifestos e overlays](https://github.com/pknfelps/GerenciamentoMecanicaAtendimento/tree/75b803e076cbbeedcaed2cbc679d48daa1fe82d2/deploy/kubernetes), [CI](https://github.com/pknfelps/GerenciamentoMecanicaAtendimento/blob/75b803e076cbbeedcaed2cbc679d48daa1fe82d2/.github/workflows/ci.yml), [deploy](https://github.com/pknfelps/GerenciamentoMecanicaAtendimento/blob/75b803e076cbbeedcaed2cbc679d48daa1fe82d2/.github/workflows/deploy.yml), [destroy](https://github.com/pknfelps/GerenciamentoMecanicaAtendimento/blob/75b803e076cbbeedcaed2cbc679d48daa1fe82d2/.github/workflows/destroy.yml). | [HTTP interno](https://github.com/pknfelps/GerenciamentoMecanicaAtendimento/blob/75b803e076cbbeedcaed2cbc679d48daa1fe82d2/contracts/http/v1/attendance.openapi.yaml), [SQL](https://github.com/pknfelps/GerenciamentoMecanicaAtendimento/tree/75b803e076cbbeedcaed2cbc679d48daa1fe82d2/sql). Sem fila própria; descrever a integração HTTP e Invoke com Auth. |
| [OS](https://github.com/pknfelps/GerenciamentoMecanicaOS/tree/73c3f25d84991bd6be9c5da22e557d6b383ef737) | [src](https://github.com/pknfelps/GerenciamentoMecanicaOS/tree/73c3f25d84991bd6be9c5da22e557d6b383ef737/src), [testes](https://github.com/pknfelps/GerenciamentoMecanicaOS/tree/73c3f25d84991bd6be9c5da22e557d6b383ef737/tests), [solução](https://github.com/pknfelps/GerenciamentoMecanicaOS/blob/73c3f25d84991bd6be9c5da22e557d6b383ef737/GerenciamentoMecanicaOS.slnx), [Dockerfile](https://github.com/pknfelps/GerenciamentoMecanicaOS/blob/73c3f25d84991bd6be9c5da22e557d6b383ef737/Dockerfile), [filtro de cobertura](https://github.com/pknfelps/GerenciamentoMecanicaOS/blob/73c3f25d84991bd6be9c5da22e557d6b383ef737/coverage.config.xml). | [manifestos e overlays](https://github.com/pknfelps/GerenciamentoMecanicaOS/tree/73c3f25d84991bd6be9c5da22e557d6b383ef737/deploy/kubernetes), [CI](https://github.com/pknfelps/GerenciamentoMecanicaOS/blob/73c3f25d84991bd6be9c5da22e557d6b383ef737/.github/workflows/ci.yml), [deploy](https://github.com/pknfelps/GerenciamentoMecanicaOS/blob/73c3f25d84991bd6be9c5da22e557d6b383ef737/.github/workflows/deploy.yml), [destroy](https://github.com/pknfelps/GerenciamentoMecanicaOS/blob/73c3f25d84991bd6be9c5da22e557d6b383ef737/.github/workflows/destroy.yml). | [HTTP interno](https://github.com/pknfelps/GerenciamentoMecanicaOS/blob/73c3f25d84991bd6be9c5da22e557d6b383ef737/contracts/http/v1/orders.openapi.yaml), [SQS/schema/exemplos](https://github.com/pknfelps/GerenciamentoMecanicaOS/tree/73c3f25d84991bd6be9c5da22e557d6b383ef737/contracts/sqs), [SQL](https://github.com/pknfelps/GerenciamentoMecanicaOS/tree/73c3f25d84991bd6be9c5da22e557d6b383ef737/sql), [Terraform de filas](https://github.com/pknfelps/GerenciamentoMecanicaOS/tree/73c3f25d84991bd6be9c5da22e557d6b383ef737/terraform). |
| [Catálogo e Estoque](https://github.com/pknfelps/GerenciamentoMecanicaCatalogoEstoque/tree/4b6516fea18fda19586531a74510f749d902e26b) | [src](https://github.com/pknfelps/GerenciamentoMecanicaCatalogoEstoque/tree/4b6516fea18fda19586531a74510f749d902e26b/src), [testes](https://github.com/pknfelps/GerenciamentoMecanicaCatalogoEstoque/tree/4b6516fea18fda19586531a74510f749d902e26b/tests), [solução](https://github.com/pknfelps/GerenciamentoMecanicaCatalogoEstoque/blob/4b6516fea18fda19586531a74510f749d902e26b/GerenciamentoMecanicaCatalogoEstoque.slnx), [Dockerfile](https://github.com/pknfelps/GerenciamentoMecanicaCatalogoEstoque/blob/4b6516fea18fda19586531a74510f749d902e26b/Dockerfile), [filtro de cobertura](https://github.com/pknfelps/GerenciamentoMecanicaCatalogoEstoque/blob/4b6516fea18fda19586531a74510f749d902e26b/coverage.config.xml). | [manifestos e overlays](https://github.com/pknfelps/GerenciamentoMecanicaCatalogoEstoque/tree/4b6516fea18fda19586531a74510f749d902e26b/deploy/kubernetes), [CI](https://github.com/pknfelps/GerenciamentoMecanicaCatalogoEstoque/blob/4b6516fea18fda19586531a74510f749d902e26b/.github/workflows/ci.yml), [deploy](https://github.com/pknfelps/GerenciamentoMecanicaCatalogoEstoque/blob/4b6516fea18fda19586531a74510f749d902e26b/.github/workflows/deploy.yml), [destroy](https://github.com/pknfelps/GerenciamentoMecanicaCatalogoEstoque/blob/4b6516fea18fda19586531a74510f749d902e26b/.github/workflows/destroy.yml). | [HTTP interno](https://github.com/pknfelps/GerenciamentoMecanicaCatalogoEstoque/blob/4b6516fea18fda19586531a74510f749d902e26b/contracts/http/v1/reservations.openapi.yaml), [SQS/schema/exemplos](https://github.com/pknfelps/GerenciamentoMecanicaCatalogoEstoque/tree/4b6516fea18fda19586531a74510f749d902e26b/contracts/sqs), [SQL](https://github.com/pknfelps/GerenciamentoMecanicaCatalogoEstoque/tree/4b6516fea18fda19586531a74510f749d902e26b/sql), [Terraform de filas](https://github.com/pknfelps/GerenciamentoMecanicaCatalogoEstoque/tree/4b6516fea18fda19586531a74510f749d902e26b/terraform). |
| [Pagamento](https://github.com/pknfelps/GerenciamentoMecanicaPagamento/tree/4afd8d2dd2789445877f4a815099574d881b4974) | [src](https://github.com/pknfelps/GerenciamentoMecanicaPagamento/tree/4afd8d2dd2789445877f4a815099574d881b4974/src), [testes](https://github.com/pknfelps/GerenciamentoMecanicaPagamento/tree/4afd8d2dd2789445877f4a815099574d881b4974/tests), [solução](https://github.com/pknfelps/GerenciamentoMecanicaPagamento/blob/4afd8d2dd2789445877f4a815099574d881b4974/GerenciamentoMecanicaPagamento.slnx), [Dockerfile](https://github.com/pknfelps/GerenciamentoMecanicaPagamento/blob/4afd8d2dd2789445877f4a815099574d881b4974/Dockerfile), [filtro de cobertura](https://github.com/pknfelps/GerenciamentoMecanicaPagamento/blob/4afd8d2dd2789445877f4a815099574d881b4974/coverage.config.xml). | [manifestos e overlays](https://github.com/pknfelps/GerenciamentoMecanicaPagamento/tree/4afd8d2dd2789445877f4a815099574d881b4974/deploy/kubernetes), [CI](https://github.com/pknfelps/GerenciamentoMecanicaPagamento/blob/4afd8d2dd2789445877f4a815099574d881b4974/.github/workflows/ci.yml), [deploy](https://github.com/pknfelps/GerenciamentoMecanicaPagamento/blob/4afd8d2dd2789445877f4a815099574d881b4974/.github/workflows/deploy.yml), [destroy](https://github.com/pknfelps/GerenciamentoMecanicaPagamento/blob/4afd8d2dd2789445877f4a815099574d881b4974/.github/workflows/destroy.yml). | [HTTP](https://github.com/pknfelps/GerenciamentoMecanicaPagamento/tree/4afd8d2dd2789445877f4a815099574d881b4974/contracts/http/v1), [SQS/schema/exemplos](https://github.com/pknfelps/GerenciamentoMecanicaPagamento/tree/4afd8d2dd2789445877f4a815099574d881b4974/contracts/sqs), [Terraform de tabelas/índices e filas](https://github.com/pknfelps/GerenciamentoMecanicaPagamento/tree/4afd8d2dd2789445877f4a815099574d881b4974/terraform). |

Para OS, conferir também o [Dockerfile do Compositor](https://github.com/pknfelps/GerenciamentoMecanicaOS/blob/73c3f25d84991bd6be9c5da22e557d6b383ef737/Dockerfile.compositor), [manifestos](https://github.com/pknfelps/GerenciamentoMecanicaOS/tree/73c3f25d84991bd6be9c5da22e557d6b383ef737/deploy/kubernetes/compositor), [deploy](https://github.com/pknfelps/GerenciamentoMecanicaOS/blob/73c3f25d84991bd6be9c5da22e557d6b383ef737/.github/workflows/deploy-compositor.yml), [destroy](https://github.com/pknfelps/GerenciamentoMecanicaOS/blob/73c3f25d84991bd6be9c5da22e557d6b383ef737/.github/workflows/destroy-compositor.yml) e [testes](https://github.com/pknfelps/GerenciamentoMecanicaOS/tree/73c3f25d84991bd6be9c5da22e557d6b383ef737/tests/GerenciamentoMecanicaOS.Compositor.Tests). Seu deploy/digest é um registro separado do workload OS.

## Registro a preencher para cada serviço

Copie esta ficha quatro vezes, uma para cada serviço, ao reunir a evidência da entrega. Até o vínculo real ser preenchido, o item correspondente da matriz permanece em aberto.

| Campo | Informação obrigatória |
| --- | --- |
| Serviço e revisão | Nome, repositório, tag/release e SHA integrado. |
| Revisão testada | SHA testado, execução/tentativa e relação com a revisão integrada. |
| Código e artefatos | Links por revisão para solução/src, Dockerfile, manifests, workflows e contratos. |
| Testes | Comando, pré-requisitos, resultado e contagens aprovados/falhos/ignorados, com TRX. |
| Cobertura | Assembly de produção, filtro, linhas cobertas/executáveis, percentual ≥ 80% e relatório preservado. |
| Release | URL existente e links para cobertura/contrato/deploy preservados da versão. |
| Imagem e deploy | ECR/digest, ambiente, data, execução/tentativa, namespace/Deployment e rollout; arquivo `service-deploy.json` quando gerado pelo workflow comum. |
| Contrato da API | Componente, SHA/hash do OpenAPI gerado e origem da coleção Postman central. |
| Aceite da checklist | IDs A01–A15 conferidos, justificativas de N/A e responsável/data da conferência. |
| Pendências | Identificar tarefa, critério ainda sem evidência e se depende de publicação ou da próxima subida de Hom. |

## Fontes da evidência e pendências

O contrato atual da [CI de cobertura](../../.github/workflows/reusable-dotnet-coverage.yml) publica Cobertura, XML Visual Studio, resumo e TRX no artefato `coverage-<sha>`. O [verificador](../../operations/coverage_check.py) confere as contagens exatas contra 80%, testes executados/aprovados e o assembly esperado. O [OpenAPI](../../.github/workflows/reusable-service-ci.yml) é gerado do código e empacotado em `openapi-<sha>`; os contratos HTTP internos versionados no inventário não substituem esse artefato público da versão. O [deploy](../../.github/workflows/reusable-service-deploy.yml) registra revisão, evidência da CI, imagem/digest e rollout em `service-deploy.json`.

As referências apontam para o código dos workflows, não para uma execução consultada nesta tarefa. A revisão reutilizável efetivamente fixada pelo serviço deve ser registrada na entrega. Preservar os relatórios na release resolve a retenção limitada de Actions; um link expirado deve ficar como pendência até existir evidência acessível.

A [coleção Postman central](../../postman/README.md) possui aceite histórico integrado de 61 requisições e lock ativo vinculado ao candidato. O [Swagger público](https://pknfelps.github.io/GerenciamentoMecanicaInfraestrutura/) publica esse mesmo contrato em modo de consulta. O vínculo final às releases, a preservação dos relatórios e o aceite do ciclo da entrega continuam pendentes; resultados históricos não foram atribuídos aos commits atuais.

## Pacotes preservados atuais — REQ-06-08

[Manifesto atual](../evidencias/req-06-08-pacotes.json) e [proveniência/limites](../evidencias/req-06-08.md): quatro ZIPs baseados nas CIs preservadas, com 1.031 testes aprovados e cinco métricas de cobertura individuais acima de 80%, incluindo Compositor. Inputs de cobertura correspondem às develop candidatas; SHA realmente testado permanece explícito. O preparo é local e não constitui nova CI/deploy. A13 e os vínculos de release permanecem pendentes de publicação autorizada. Não é necessário novo Hom; aceites remotos que exigissem reprovisionar estão formalmente dispensados.

## Preparação final dos anexos — REQ-08-12

[Relatório e limites](../evidencias/req-08-12.md) · [Manifesto dos nove anexos](../evidencias/req-08-12.json) · [Publicação pendente](../evidencias/req-08-12-publicacao.md). Integração dos cinco commits de cobertura confirmada; cinco novos anexos de ciclo/entrega preparados e quatro pacotes de cobertura preservados, com hashes e proveniência. Os READMEs dos quatro serviços apontam aos respectivos registros. A13 e os vínculos definitivos de release continuam pendentes de autorização/publicação; não marcar estes critérios concluídos apenas por preparo local. O descarte ocorreu por continuidade administrativa e workflows proprietários, mantendo a falha original do coordenador registrada. Nenhuma nova prova de Hom, CI ou cobrança foi realizada.
