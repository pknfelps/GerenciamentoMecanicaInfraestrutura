# Modelo do README por microsserviço

[Como aplicar](README.md) · [Checklist dos quatro serviços](checklist-artefatos.md)

Copie somente o bloco abaixo para o README raiz do serviço. Os marcadores `{{...}}` são campos de autoria, incluindo links e configurações locais; substitua-os antes de publicar. Os links relativos do bloco são resolvidos no repositório do serviço, e não neste diretório de modelos. Use o [inventário](checklist-artefatos.md#fontes-por-serviço) e os contratos reais para preenchê-los.

````markdown
# {{NOME_DO_SERVICO}}

## Responsabilidade

{{PAPEL_DO_SERVICO_E_OPERACOES_DE_NEGOCIO}}

Os dados sob responsabilidade deste serviço são {{DADOS_PROPRIOS}}, armazenados em {{BANCO_DATABASE_OU_TABELAS}}. {{LIMITES_E_REFERENCIAS_A_OUTROS_PROPRIETARIOS}}

## Arquitetura e integrações

[Visão geral da Fase 4]({{URL_ARQUITETURA_INFRA_POR_COMMIT}}) · [Topologia e proprietários]({{URL_TOPOLOGIA_INFRA_POR_COMMIT}}) · [Integrações HTTP/SQS]({{URL_INTEGRACOES_INFRA_POR_COMMIT}})

{{BANCO_E_MODELO_DO_SERVICO_COM_LINK_PARA_SCHEMA_OU_TERRAFORM}}

| Integração | Origem/destino | Contrato e efeito |
| --- | --- | --- |
| {{HTTP_OU_INVOKE}} | {{CHAMADOR_E_RECEPTOR}} | {{OPERACAO_AUTENTICACAO_E_LINK_DO_CONTRATO}} |
| {{MENSAGEM_QUANDO_APLICAVEL}} | {{PRODUTOR_E_CONSUMIDOR}} | {{TIPO_SCHEMA_VERSION_LINK_DO_SCHEMA_E_EXEMPLO}} |

### Participação na Saga

{{PAPEL_DESTE_SERVICO_NA_COREOGRAFIA_E_CONFIRMACOES_QUE_PERMITEM_O_AVANCO}}

A coreografia mantém cada efeito junto aos dados de seu proprietário. Nos participantes com outbox, as alterações e as mensagens de saída são persistidas na transação local, e os consumidores tratam reentregas com as referências e o estado da operação. {{DETALHE_DA_OUTBOX_IDEMPOTENCIA_OU_PARTICIPACAO_HTTP_DESTE_SERVICO}}

[Saga completa: sucesso, revisão, recusa e compensação]({{URL_SAGA_INFRA_POR_COMMIT}}) · [Retomada e redrive]({{URL_GUIA_OPERACIONAL_INFRA_POR_COMMIT}})

{{SUBSECOES_DE_REGRAS_DO_DOMINIO_E_COMPOSITOR_SE_APLICAVEL}}

## Como executar localmente

Pré-requisitos: {{SDK_FERRAMENTAS_E_DEPENDENCIAS}}. {{COMO_PREPARAR_BANCO_OU_DYNAMODB_LOCAL_E_DADOS_DE_TESTE}}

| Configuração | Exemplo local / finalidade |
| --- | --- |
| {{VARIAVEL}} | {{VALOR_LOCAL_OU_COMO_OBTER_O_VALOR_SEM_SEGREDO_REAL}} |

Execute na raiz deste repositório, depois de preparar as dependências e variáveis acima:

```sh
dotnet restore {{SOLUCAO}}
dotnet run --project {{PROJETO_APP}} --no-launch-profile -- --urls http://127.0.0.1:8080
```

Em outro terminal, confirme que o processo responde:

```sh
curl http://127.0.0.1:8080/health/live
```

{{RESULTADO_ESPERADO_DA_CHAMADA_E_VERIFICACAO_DE_READY_COM_AS_DEPENDENCIAS}}

[SQS local: preparação, suítes e resultados]({{URL_GUIA_SQS_INFRA_POR_COMMIT}}). {{QUANDO_USAR_SAGA_SQS_TEST_MANIFEST_OU_INFORMAR_QUE_NAO_HA_CONSUMIDOR_SQS}}

## Contratos da API

- [OpenAPI da versão entregue]({{URL_OPENAPI_DA_RELEASE}}): {{REVISAO_E_COMO_RELACIONAR_O_CONTRATO_AO_CODIGO}}.
- [Contratos HTTP internos]({{URL_CONTRATOS_HTTP_DO_SERVICO}}): {{OPERACOES_E_AUTENTICACAO_ENTRE_SERVICOS}}.
- [Coleção Postman central de demonstração]({{URL_POSTMAN_INFRA_QUANDO_PUBLICADA}}): {{AMBIENTE_E_CONFIGURACAO_DA_URL_ATUAL_DO_GATEWAY}}.

{{LINKS_PARA_SCHEMAS_E_EXEMPLOS_SQS_POR_TIPO_E_VERSAO_QUANDO_APLICAVEL}}

{{PENDENCIAS_EXPLICITAS_DE_PUBLICACAO_SE_A_RELEASE_OU_POSTMAN_AINDA_NAO_EXISTIREM}}

## Build e deploy

[Dockerfile](Dockerfile) · [Manifestos Kubernetes](deploy/kubernetes) · [Hom](deploy/kubernetes/overlays/hom) · [Prd](deploy/kubernetes/overlays/prd)

```sh
dotnet build {{SOLUCAO}} -c Release
docker build -t mecanica/{{COMPONENTE}}:local .
kubectl kustomize deploy/kubernetes/overlays/hom
kubectl kustomize deploy/kubernetes/overlays/prd
```

| Workflow | Finalidade |
| --- | --- |
| [CI](.github/workflows/ci.yml) | {{TESTES_COBERTURA_QUALITY_GATE_VALIDACAO_DE_MANIFESTOS_IMAGEM_E_OPENAPI}} |
| [Deploy](.github/workflows/deploy.yml) | {{PUBLICACAO_POR_DIGEST_DEPENDENCIAS_SCHEMA_E_ROLLOUT_NO_NAMESPACE_PROPRIO}} |
| [Destroy](.github/workflows/destroy.yml) | {{FASES_DE_DESCARTE_DO_PROPRIETARIO_E_PRE_REQUISITOS}} |

{{NAMESPACE_SERVICEACCOUNT_POD_IDENTITY_E_RECURSOS_PROVISIONADOS_POR_CADA_DONO}}

{{COMO_SELECIONAR_REVISAO_AMBIENTE_E_CREDENCIAIS_POR_REFERENCIA_SEM_VALORES_REAIS}}

{{PARA_OS_LINKAR_DOCKERFILE_MANIFESTOS_DEPLOY_E_DESTROY_DO_COMPOSITOR_SEPARADAMENTE}}

## Testes e evidências

{{PRE_REQUISITOS_DE_TESTE_E_DEPENDENCIAS_REAIS_OU_SIMULADAS}}

```sh
dotnet test {{SOLUCAO}} -c Release --logger 'trx;LogFileName=testes.trx' --results-directory artifacts/test-results
```

### Cobertura de linhas

O mínimo exigido é **80% das linhas de produção deste serviço**. O filtro em [coverage.config.xml](coverage.config.xml) mede o assembly `{{ASSEMBLY_PRODUCAO}}`, excluindo assemblies de teste/dependências e código marcado como gerado conforme a configuração versionada.

Com a ferramenta `dotnet-coverage` disponível e as dependências de teste preparadas:

```sh
dotnet build {{SOLUCAO}} -c Release
dotnet-coverage collect "dotnet test {{SOLUCAO}} -c Release --no-build --no-restore" --settings coverage.config.xml --output artifacts/coverage/{{COMPONENTE}}.cobertura.xml --output-format cobertura
```

{{INCLUIR_TESTES_SQS_COM_MANIFESTO_QUANDO_APLICAVEL_E_IDENTIFICAR_TESTES_IGNORADOS}}

O relatório Cobertura deve informar linhas executáveis e cobertas e o assembly medido. {{PARA_OS_DESCREVER_A_COLETA_COMPLEMENTAR_DO_COMPOSITOR_SEPARADAMENTE}}

### Versão entregue

[Release da entrega]({{URL_RELEASE_EXISTENTE}}) · [Relatório de cobertura preservado]({{URL_RELATORIO_COBERTURA_NA_RELEASE}}) · [Evidência do deploy]({{URL_EVIDENCIA_DEPLOY_DA_RELEASE}})

| Evidência da versão | Valor e referência |
| --- | --- |
| Revisão entregue | {{TAG_RELEASE_E_SHA_INTEGRADO}} |
| Revisão testada | {{SHA_TESTADO_EXECUCAO_TENTATIVA_E_RELACAO_COM_COMMIT_INTEGRADO}} |
| Testes | {{COMANDO_RESULTADO_CONTAGENS_E_LINK_TRX}} |
| Cobertura | {{LINHAS_COBERTAS_EXECUTAVEIS_PERCENTUAL_E_ASSEMBLY}} |
| Contrato | {{COMPONENTE_SHA_E_HASH_DO_OPENAPI_DA_VERSAO}} |
| Imagem | {{REPOSITORIO_ECR_E_DIGEST_SHA256}} |
| Deploy | {{AMBIENTE_DATA_EXECUCAO_TENTATIVA_NAMESPACE_DEPLOYMENT_E_ROLLOUT}} |

{{PENDENCIAS_DE_HOM_OU_RELEASE_SEM_ATRIBUIR_EXECUCAO_A_TESTES_LOCAIS}}
````

No README final, mantenha as tabelas e referências pertinentes e retire os marcadores. Para um artefato ainda não publicado, escreva a pendência e a tarefa responsável, com os demais campos sem aceite; substitua a referência de exemplo somente quando o alvo existir. Os percursos HTTP de Atendimento, o Compositor de OS e a configuração do provedor em Pagamento devem ser descritos conforme o [guia de aplicação](README.md#o-que-preencher-por-serviço).
