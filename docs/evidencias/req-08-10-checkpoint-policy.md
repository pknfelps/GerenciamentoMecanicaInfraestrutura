# REQ-08-10 — Escritas condicionais dos checkpoints S3

## Problema e correcao

A [execucao 52351289235](https://github.com/pknfelps/GerenciamentoMecanicaInfraestrutura/actions/runs/52351289235), revisao 6665898, autenticou o App e a role AWS, criou a trava e o checkpoint, mas falhou antes do dispatch da base. A policy `RequireConditionalArtifactCreation` do bucket exigia If-None-Match tambem para as atualizacoes de checkpoint com If-Match. O checkpoint remoto conservou todas as etapas pending; nenhum filho foi criado.

A excecao da regra geral fica limitada aos ARNs `operations/hom/*.json` e `operations/prd/*.json`. Tres denies proprios exigem condicao de escrita, recusam If-Match literal `*` e recusam If-None-Match diferente do literal `*`. O S3 continua responsavel por comparar o ETag e recusar uma condicao divergente; as simulacoes IAM nao comprovam esse comportamento de dados nem o ciclo real.

Artefatos comuns continuam exigindo If-None-Match; excecoes SAM e negacoes de exclusao/versao de locks foram preservadas. Nao mudam roles, trust policies, Secrets, ACLs, acesso publico, criptografia ou versionamento.

## Validacoes

- Terraform 1.15.9/provider AWS 6.58.0, lockfile preservado; fmt e validate aprovados.
- Suite bootstrap completa: **19 testes mockados aprovados**, zero falhos/ignorados. Tres novos runs conferem os prefixos exatos, condicoes de escrita e preservacao de buckets/travas.
- Suite operacional completa: **205 testes aprovados**, zero falhos/erros/ignorados, incluindo Collector real no Docker e regressao do coordenador. A primeira tentativa encontrou tres erros por ausencia de openapi-spec-validator; os requirements existentes foram instalados em venv isolado e a suite inteira repetida com sucesso.
- **46 simulacoes read-only SimulateCustomPolicy aprovadas**: criacao/atualizacao, condicionais ausentes/invalidas, wildcard, TLS, artefatos comuns, extensao/ambiente estrangeiros, SAM, locks e isolamento da role Hom. A policy antiga reproduziu explicitDeny nos dois ambientes; a nova permitiu a atualizacao com ETag.
- Para avaliar denies com Principal `*` no simulador de policies de identidade, esse campo foi removido somente da copia de simulacao e combinado com uma fixture de writer ou a policy real do coordenador. O documento S3 original foi validado separadamente no Access Analyzer. Nenhuma fixture foi aplicada a uma identidade.
- Access Analyzer: zero ERROR/SECURITY_WARNING; tres WARNING `WILDCARD_WITHOUT_LIKE_OPERATOR` documentados. Sao comparacoes intencionais com o literal `*`: duas nos novos guards e uma no guard de lock existente. Trocar Equals por Like alteraria a semantica e invalidaria a rejeicao do wildcard; os 46 casos confirmam o comportamento esperado.

Evidencias sanitizadas locais em `req0810-checkpoint-policy-fix/`: bootstrap-test-summary.json, operations-verification.json, iam-verification.json, iam-simulation-results.json e logs completos. Os planos/estado/tfvars reais ficam fora do Git.

## Limites e proximo passo

Somente codigo, documentacao, testes e geracao de plano. Sem apply, PR, novo dispatch, resume, exclusao de trava ou edicao de checkpoint. A operacao 7a6b15e0-5d2c-4c7b-93fc-96aca24f42f2 permanece para tratamento explicito posterior.

Revisar o novo plano do bootstrap antes de aplicar. Depois de integrar a correcao, a revisao de develop mudara: nao alterar o contrato dentro do checkpoint antigo nem repetir run/resume cegamente. Conferir/encerrar a tentativa anterior e tratar sua trava condicionalmente antes de iniciar uma nova selecao revisada. O teste real de atualizacao de checkpoint/ciclo fica pendente.

Referencias: [escritas condicionais S3](https://docs.aws.amazon.com/AmazonS3/latest/userguide/conditional-writes.html), [enforcement por bucket](https://docs.aws.amazon.com/AmazonS3/latest/userguide/conditional-writes-enforce.html), [avisos de wildcard](https://docs.aws.amazon.com/IAM/latest/UserGuide/access-analyzer-reference-policy-checks.html#access-analyzer-reference-policy-checks-general-warning-wildcard-without-like-operator).
