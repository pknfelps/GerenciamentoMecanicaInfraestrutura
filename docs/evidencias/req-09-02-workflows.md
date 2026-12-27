# REQ-09-02 — preparação da validação OIDC nos workflows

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
