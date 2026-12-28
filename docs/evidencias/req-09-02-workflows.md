# REQ-09-02 — preparação da validação OIDC nos workflows

**Atualização de 28/12/2026:** corrigido localmente o parser do `Forbidden` observado nos cinco runs de Hom. A suíte operacional final passou com **211 testes**, zero falhas/erros/ignorados. O aceite negativo real permanece pendente da integração da correção, atualização dos pins dos chamadores e nova execução autorizada. O registro abaixo preserva a preparação original; a correção está detalhada na seção final.

Preparação local concluída em 27/12/2026. O teste real com as cinco roles permanece pendente da próxima subida autorizada de Hom. Os critérios de base/namespaces e identidade independente do Compositor conservam suas evidências históricas; nenhum aceite OIDC novo foi declarado nesta preparação.

## Entrega

- Infraestrutura: input `operation` com padrão `deploy`, guarda de operação/branch/ambiente, job separado `access` e verificador `operations/service_access.py`. Configuração IAM/RBAC/Terraform preservada.
- Quatro repositórios de serviço: escolha manual `[deploy, validate-access]` e propagação ao reutilizável fixado por SHA. OS inclui `deploy-compositor.yml`, mantendo nome e role próprios.
- O modo de validação aceita somente disparo manual em develop/hom, confirma a identidade STS proprietária, o cluster e a CA e usa somente leitura e POST de ConfigMap com `dryRun=All`. Exige sucesso e ausência antes/depois no namespace próprio, além de Forbidden de autorização nos outros quatro. Não executa build, ECR, OpenAPI, schema, apply, rollout ou destroy.
- Evidência futura: `service-access.json` com revisões, execução/tentativa, identidade, cluster, horários e cada resultado. Sem tokens, credenciais, headers ou corpos brutos. Falha de conectividade/autenticação/admissão não equivale à negação de autorização.

[Roteiro, fronteiras, integração e execução](../../operations/service-access.md).

## Verificações executadas

| Verificação local | Resultado |
|---|---|
| Suíte completa `python -B -m unittest discover -s operations -v` | **150 aprovados**, zero falhas/ignorados; inclui Collector real em Docker |
| Regressões novas de acesso/workflow dentro da suíte | **11 testes**: cinco roles/namespace próprio e quatro alheios, guardas Bash reais, identidades incorretas, ausência, status inesperados, admission, segurança do transporte e relatório parcial sem segredos |
| Bootstrap: fmt, validate e testes com providers simulados | Configuração válida; **12 aprovados**, zero falhas |
| Base EKS: fmt, validate e testes com providers simulados | Configuração válida; **5 aprovados**, zero falhas |
| Lint do reutilizável e dos cinco chamadores | Sem erros adicionais, com as exceções pontuais do actionlint 1.7.12 descritas no roteiro |
| Contrato entre chamadores e reutilizável | Input/default/enum, nomes OS/Compositor, componente/namespace/role, pin imutável e caminhos conferidos localmente |
| Docker após a suíte | Nenhum container restante |

Ambiente local: Python 3.14, PyYAML/OpenAPI-validator já instalados no venv operacional, Docker 29.6.1, Terraform 1.15.9, actionlint 1.7.12, Bash e OpenSSL do Git for Windows. A validação operacional não fez chamadas a AWS, GitHub Actions ou Mercado Pago; o teste do Collector consumiu somente Docker/fixtures locais.

O actionlint 1.7.12 ainda desconhece os campos oficiais `job.workflow_repository`/`job.workflow_sha` e `concurrency.queue`. As exceções são restritas a esses nomes; o contexto `job` fica somente em steps que o aceitam. Não há supressão genérica de erros de expressão. O lint não executou shellcheck/pyflakes opcionais. As guardas de operação foram executadas em Bash com combinações válidas/inválidas, e os módulos Python foram exercitados pela suíte completa.

Os logs locais completos foram preservados fora do Git em `req0902-preparation/operations-tests.log`, `bootstrap-tests.log` e `terraform-tests.log`, junto das evidências desta sessão. Eles são resultados de simulação local, não relatórios de Hom.

## Pendência de aceite

Integrar Infraestrutura primeiro e confirmar o SHA no remoto antes dos quatro PRs dos serviços. Na próxima rodada provisionada, executar os cinco chamadores manualmente em develop/hom e guardar os cinco relatórios: **cinco provas positivas e vinte negativas**, incluindo OS ↔ Compositor. O método comprova a autorização da operação de criação de ConfigMap; não afirma auditar todos os verbos e recursos.

Nenhum deploy, apply, destroy, workflow dispatch, tag ou release foi executado. Nenhum PR foi aberto automaticamente. Próxima implementação independente sugerida: preparar a REQ-09-12 (verificações de prontidão); o aceite integrado dela continua dependente da prova restante de REQ-09-02 em Hom.

## Correção do parser de Forbidden — 28/12/2026

Os cinco runs de `validate-access` autenticaram as roles reais por OIDC e aprovaram o namespace próprio com `201`, comprovando ausência do objeto antes e depois. Todos pararam na primeira negativa alheia: o EKS respondeu `403`, mas o verificador exigia `details.name` na resposta de criação na coleção. O formato observado contém somente `details.kind=configmaps`; os mocks incluíam o nome artificialmente. As vinte negativas não foram completadas e não são declaradas aprovadas.

A ausência de nome passa a ser aceita somente no `403/Forbidden` de criação, com opção explícita no chamador. Permanecem obrigatórios `v1/Status/Failure`, código/reason, recurso e a mensagem com caller, verbo `create`, grupo vazio e namespace corretos. Se um nome for fornecido, deve coincidir com o da prova. Leituras `404/NotFound` e sucesso `201` continuam exigindo o objeto/nome exatos. Respostas malformadas, identidades divergentes, admission e erros alternativos continuam bloqueando a prova.

A fixture versionada `operations/fixtures/service-access-forbidden.json` preserva o formato do `403` diagnóstico do EKS com identificação de sessão sanitizada, sem tokens/credenciais. O teste das cinco roles e vinte negativas locais usa esse formato. Regressões adicionais cobrem nome opcional válido, nome divergente/vazio/nulo, ausência estrita antes/depois, objeto próprio incorreto, caller/recurso/grupo/verbo/namespace divergentes, campos malformados e decodificação de `HTTPError` pelo transporte.

### Validações finais da correção

| Verificação | Resultado |
|---|---|
| Regressão antes da correção, com o parser antigo e a fixture real | Falha reproduzida nas cinco roles, como esperado |
| Testes de parser/acesso | **15 aprovados** |
| Parser/acesso e guardas dos workflows na suíte completa | **17 aprovados**, incluídos no total abaixo |
| Suíte completa `python -B -m unittest discover -s operations -v` | **211 aprovados**, zero falhas, erros ou ignorados; Collector real em Docker |

As evidências locais ficam em `req0902-forbidden-parser-fix-20261228/`, incluindo `regression-before-fix.log`, `parser-regressions.log`, `operations-tests.log` e `operations-tests-result.json`. Nenhum arquivo Terraform, IAM, RBAC, workflow ou pin de serviço foi alterado. Não houve chamada a Hom, dispatch, deploy, apply ou leitura de credencial nesta correção/testes locais.

Próximo passo: revisar/integrar a correção de Infraestrutura e então atualizar os pins imutáveis do reutilizável nos quatro repositórios de serviços (OS tem dois chamadores). O checkout das ferramentas usa `job.workflow_sha`; apenas integrar a correção em Infraestrutura não altera os chamadores ainda fixados no SHA anterior. Os cinco workflows devem ser repetidos somente após autorização, para produzir as cinco provas positivas e vinte negativas reais. Nenhum PR foi aberto e nenhum workflow foi redisparado nesta etapa.
