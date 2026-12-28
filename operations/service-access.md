# Validação do isolamento de deploy — REQ-09-02

Os cinco componentes usam o workflow `reusable-service-deploy.yml`. A operação manual `validate-access` autentica a role real de deploy de cada componente e tenta criar um ConfigMap com `dryRun=All` no namespace próprio e nos outros quatro namespaces. A prova verifica uma operação de escrita representativa; não constitui auditoria de todos os recursos e verbos Kubernetes.

A [API Kubernetes usa a mesma autorização para dry-run e escrita persistida](https://kubernetes.io/docs/reference/using-api/api-concepts/#dry-run). A chamada POST chega ao servidor e passa pela autorização, mas não grava o ConfigMap. O verificador também exige `NotFound` antes e depois da prova positiva. Não há recursos temporários persistidos a limpar.

## Quando executar

Na próxima subida autorizada de Hom, após a base estar ativa e os cinco namespaces existirem, com bootstrap e access entries/policies já aplicados. A preparação local não satisfaz o aceite de acesso negado com OIDC real. Não é necessário gerar tag, criar cobrança ou reaplicar workloads para disparar a validação.

| Repositório | Workflow existente | Namespace e componente | Variável da role em `hom` |
|---|---|---|---|
| Atendimento | `deploy.yml` — Deploy | `atendimento` | `AWS_ROLE_ARN` |
| OS | `deploy.yml` — Deploy OS | `os` | `AWS_ROLE_ARN` |
| OS | `deploy-compositor.yml` — Deploy Compositor | `compositor` | `COMPOSITOR_AWS_ROLE_ARN` |
| Catálogo e Estoque | `deploy.yml` — Deploy | `catalogo-estoque` | `AWS_ROLE_ARN` |
| Pagamento | `deploy.yml` — Deploy | `pagamento` | `AWS_ROLE_ARN` |

Em cada workflow, selecionar **branch `develop`**, **environment `hom`**, **operation `validate-access`**. O recibo `environment_lock` não é usado nessa operação, pois todas as chamadas de escrita são dry-run. Evitar executar durante a destruição da base; erro de consulta ou ambiente incompleto bloqueia a prova. OS e Compositor mantêm sua fila compartilhada de execuções.

## Fronteiras e resultado

- Somente `workflow_dispatch` em `develop/hom` pode selecionar `validate-access`. Operação desconhecida, evento automático, branch de feature e seleção de Prd falham antes da autenticação AWS. O valor padrão continua `deploy`, inclusive nos pushes automáticos; o caminho normal conserva a dependência da CI aprovada.
- O verificador confere proprietário, namespace, componente, nome ECR, variável da role, SHAs completos e identificação da execução. Após OIDC, exige a conta `121754142617` e a role `mecanica-hom-<componente>-github`; OS e Compositor são identidades distintas. Exige o cluster `mecanica-hom-eks` ACTIVE em `us-east-1`.
- A operação de validação é um job separado, sem build, publicação ECR/OpenAPI, schema/seed, apply, rollout ou destroy. Nenhuma policy, access entry, trust policy ou permissão de GitHub/AWS foi ampliada. A identidade mantém suas permissões atuais de deploy, enquanto o verificador limita suas chamadas a leituras AWS e GET/POST dry-run de ConfigMap.
- O cliente usa o endpoint e a CA devolvidos pelo EKS, valida TLS e hostname, não segue redirects e não usa proxy de ambiente. O token vem de `aws eks get-token` com as credenciais da role já conferida; não usa outra role, impersonação ou credenciais administrativas. Não cria kubeconfig.
- O namespace próprio deve responder HTTP 201 ao POST dry-run, com o objeto esperado, e HTTP 404/NotFound nas leituras anteriores e posteriores do mesmo nome. Cada namespace alheio deve responder HTTP 403/Forbidden, identificando o mesmo usuário STS e a operação `create configmaps` negada naquele namespace. Um bloqueio de admission webhook não substitui a prova de autorização.
- No `Forbidden` de criação na coleção, o EKS pode omitir `details.name`: o verificador aceita essa ausência somente nessa resposta, mantendo `v1/Status/Failure`, código/reason, recurso `configmaps` e a mensagem com caller, verbo, grupo e namespace exatos. Se o nome for fornecido, deve coincidir com o da prova. Os `404/NotFound` de leitura e o objeto `201` continuam exigindo o nome exato; a exceção não permite confirmar ausência ou persistência por outra resposta.
- HTTP 401, 404 na escrita, 429, 5xx, timeout, resposta inválida, erro AWS, falha TLS e acesso inesperadamente aceito deixam o resultado `blocked` e a execução falha. Nenhum desses casos equivale a isolamento comprovado.

O artefato `namespace-access-<namespace>-hom-<sha>-<attempt>` contém `service-access.json`. O relatório registra ambiente, componente, conta/role/caller, cluster, SHA do serviço, SHA do workflow de Infraestrutura, URL da execução/tentativa, horários e resultados por namespace. Não armazena tokens, credenciais, headers, corpos completos de resposta nem logs brutos de comandos AWS. A publicação do relatório ocorre também após falha do passo de prova; erros anteriores de seleção/autenticação continuam evidentes na execução, sem relatório de prova fictício.

A fixture `operations/fixtures/service-access-forbidden.json` conserva o formato de um `403` observado no EKS, com identificação da sessão sanitizada e sem credenciais. Os testes a usam nas vinte negativas locais das cinco roles e cobrem também nomes opcionais corretos/incorretos, ausência própria estrita, identidade/recurso/namespace divergentes, admission e respostas malformadas. O diagnóstico que originou a fixture não substitui os cinco runs OIDC reais após integrar a correção e atualizar os pins imutáveis.

Para o aceite, guardar os **cinco relatórios aprovados**: cinco provas positivas e vinte negativas, incluindo OS → Compositor e Compositor → OS. Registrar as URLs/tentativas e as revisões no Notion. Se algum acesso alheio for aceito, revisar os access scopes e RBAC antes de repetir; o teste nunca deve ganhar privilégios para passar.

## Integração dos PRs

1. Publicar e integrar primeiro o commit de Infraestrutura que adiciona o input, o job de validação e o verificador.
2. Confirmar que esse **SHA exato** existe no remoto e contém `reusable-service-deploy.yml` com `operation`. Os cinco chamadores fixam esse SHA em `uses`; o checkout das ferramentas usa a revisão do workflow em execução.
3. Integrar os PRs de Atendimento, OS, Catálogo e Estoque e Pagamento. OS contém os dois chamadores. Não integrar chamador apontando para commit ausente/inacessível. Se a integração reescrever o commit de Infraestrutura, atualizar os cinco pins para o SHA publicado resultante antes de integrar os chamadores.
4. Executar em Hom somente em uma rodada autorizada. Nenhum workflow foi disparado durante a preparação local.

Não é preciso criar outro workflow nem alterar os nomes `Deploy OS`/`Deploy Compositor`: a confiança existente continua exigindo o repositório proprietário, `develop`, Environment `hom` e o caminho reutilizável autorizado. A nova opção fica versionada para verificações futuras.

## Verificações locais

Com os requisitos operacionais existentes instalados (`operations/requirements-openapi-release.txt`), Docker ativo, `kubectl`, Bash e OpenSSL no PATH:

```sh
python3 -B -m unittest discover -s operations -v
terraform -chdir=bootstrap fmt -check -recursive
terraform -chdir=bootstrap validate -no-color
terraform -chdir=bootstrap test -no-color
terraform -chdir=terraform fmt -check -recursive
terraform -chdir=terraform validate -no-color
terraform -chdir=terraform test -no-color
```

Os testes Terraform usam os providers simulados existentes, com inicialização local sem backend quando necessária. Nenhum plano de ambiente ou apply é gerado.

O actionlint 1.7.12 valida os seis arquivos alterados com exceções **somente** para `job.workflow_repository`/`job.workflow_sha` e para `concurrency.queue` nos dois chamadores de OS. Esses campos são oficiais ([contexto `job`](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context), [fila de concorrência](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#concurrency)), mas ainda não constam do esquema dessa versão do linter. As propriedades `job.workflow_*` são usadas apenas em contextos de steps que permitem `job`; nenhuma exceção suprime indisponibilidade de contexto, erro arbitrário de expressão ou outra chave inválida. `shellcheck` e `pyflakes` opcionais ficaram desabilitados nesse lint; a sintaxe e as guardas Bash são executadas nos testes.

```sh
actionlint -shellcheck='' -pyflakes='' \
  -ignore 'property "(workflow_repository|workflow_sha)" is not defined in object type' \
  .github/workflows/reusable-service-deploy.yml
# Nos chamadores OS, aplicar somente a exceção de queue já existente:
actionlint -shellcheck='' -pyflakes='' \
  -ignore 'unexpected key "queue" for "concurrency" section' .github/workflows/deploy.yml .github/workflows/deploy-compositor.yml
```

Resultado local e pendência de Hom: [evidências da preparação](../docs/evidencias/req-09-02-workflows.md).
