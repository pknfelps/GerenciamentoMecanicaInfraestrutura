# Verificações de descarte — REQ-09-13

Cada proprietário remove seus recursos. A Infraestrutura publica a verificação reutilizável e as etapas comuns; a coordenação completa entre repositórios pertence à REQ-08-10. Os comandos abaixo só devem ser disparados quando o descarte do ambiente estiver sendo coordenado.

## Ordem e responsáveis

| Etapa | Workflow e confirmação |
| --- | --- |
| Gateway e VPC Link | `gateway-destroy` confere a fronteira do plano salvo e confirma as duas ausências. |
| Aplicações e Auth | `Destroy` de Atendimento, Catálogo e Pagamento, `Destroy OS` e `Destroy Compositor`, fase `workload`; `serverless-destroy` com `component=auth`. Exigem Gateway/VPC Link ausentes. Aplicações removem seus overlays e o Job PostgreSQL remanescente, aguardam os filhos e preservam os namespaces da base. |
| Email | Depois dos cinco workloads, API legada, Auth e Authorizer: `serverless-destroy` com `component=email`. A função, vínculo SQS, fila operacional e DLQ têm o mesmo proprietário/stack e saem pelo SAM. A confirmação inclui função, filas, regras de saída e ENIs. |
| Dados dos serviços | Fase `resources` de OS, Catálogo e Pagamento e `database-destroy`. Exigem todos os workloads e funções removidos; o plano é salvo, conferido e aprovado, e as dependências são consultadas novamente antes do apply. |
| Base | `base-destroy` exige os consumidores, filas/DLQs, DynamoDB, RDS, subnet group/SG do banco, Jobs de inicialização e resíduos de rede Lambda ausentes. Remove o Collector/manifestações Kubernetes antes de aplicar o plano aprovado e confirma EKS, NLB e VPC ausentes. |

As fases `workload` e `resources` são operações separadas. Remover somente um Deployment ou escalar para zero não libera o banco/fila: Service, ServiceAccount, Pod, ReplicaSet e Job remanescentes também bloqueiam. A ServiceAccount automática `default` é preservada. No namespace `default`, o NodePort legado pertence à base e não constitui dependência da aplicação antiga.

`serverless-destroy component=all` remove Auth primeiro, mas Email só avança quando os workloads já estiverem removidos. Se ainda existirem, a execução registra o bloqueio; remova-os e retome com `component=email`.

## Permissões e adoção

Aplique primeiro o bootstrap e a base atualizados na próxima subida. O bootstrap mantém `mecanica-{ambiente}-removal-check-github`; a base associa somente `AmazonEKSViewPolicy` aos namespaces das aplicações, `default` e `database-init`. Essa identidade é exclusiva do workflow reutilizável de conferência e não edita workloads, lê Secrets ou exclui recursos AWS. As identidades de deploy/descarte continuam editando somente seus namespaces. As roles de OS/Catálogo/Pagamento recebem exclusão apenas dos próprios dados e acesso ao próprio estado/lock Terraform.

As entradas dos proprietários fixam o SHA da Infraestrutura e repetem esse SHA no input `infrastructure_revision`. Publique essa revisão de Infraestrutura antes de usar os chamadores. Os checkouts de ferramentas são verificados por SHA. Nesta entrega os commits são locais; os workflows não foram disparados.

Os workflows de descarte são manuais, com `develop → hom` e `main → prd`. Aprovações dos planos e permissões dos Environments continuam vigentes. Deploy e descarte do mesmo workload compartilham o grupo de concorrência; o coordenador deve suspender o deploy automático e impedir alterações concorrentes entre repositórios durante o descarte. As verificações são observações do estado, repetidas antes do apply, e não substituem a coordenação por ambiente.

## Fronteira de exclusão

`removal-policy.json` enumera os endereços Terraform permitidos por proprietário. Novos recursos exigem revisão explícita dessa lista. O verificador rejeita criação, atualização, substituição, ambiente/conta/região divergentes e recursos fora da unidade. Buckets/objetos S3, ECR, OIDC e recursos New Relic nunca podem ser excluídos por um plano de ambiente. Bootstrap, artefatos e imagens versionados e o estado persistente do New Relic ficam fora da operação.

O JSON completo do plano pode conter valores sensíveis: ele é produzido somente no diretório temporário do runner e não é publicado. O artefato de aprovação contém o plano binário e sua exibição textual redigida pelo Terraform, como nos fluxos anteriores. Os relatórios de conferência contêm nomes/estados/códigos, sem conteúdo de Secret, contato ou payload de aplicação.

Antes de `sam delete`, o template processado da própria stack é conferido: recursos compartilhados/desconhecidos, parâmetros de outro proprietário e código sem S3 ObjectVersion válido bloqueiam. O template/ZIP publicado permanece imutável; a limpeza usa o SAM CLI 1.167.0 e o contrato versionado existente. Uma stack já ausente permite repetir a conferência de rede, mas erro de autorização ou consulta não é tratado como ausência.

## Evidência e retomada

`environment_removal.py` grava `passed` ou `blocked`, etapa, ambiente e cada recurso `present`, `absent` ou `unknown`, no resumo e no artefato JSON. Resposta inválida, paginação incompleta, acesso negado e indisponibilidade interrompem o avanço. Recursos `deleting` ou `terminating` continuam presentes. Em SQS, a listagem é complementada por `GetQueueUrl` para os nomes do mapa, pois chamadas ainda podem funcionar durante a [exclusão assíncrona da fila](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/APIReference/API_DeleteQueue.html).

Corrija/remova a dependência indicada e repita o workflow da etapa. Se o estado mudou após a aprovação, gere e aprove um plano novo. Os checks de pré-requisitos continuam pontuais. O descarte SAM aguarda a rede de Auth/Email por até 20 minutos, consultando a cada 15 segundos e interrompendo diante de erro de leitura. A retomada de Email em DELETE_FAILED pode reconciliar somente o logical ID EmailFunctionOperationalEmail após inventário regional completo provar a ausência do UUID. O workflow repete a exclusão padrão da stack com RetainResources restrito a esse ID ausente e aguarda sua conclusão.

Quando a remoção já ocorreu e somente a confirmação ficou pendente, use `verify-removal` com o ambiente e a etapa. Essa entrada é somente leitura e permite registrar a conclusão sem recriar um plano que dependa de contratos/metadados já removidos. Ela também confirma que uma etapa ainda está bloqueada; não remove nem ignora dependências.

Exemplo de conferência isolada, com a identidade de leitura e a configuração AWS do ambiente:

```sh
python3 -B operations/environment_removal.py check --environment hom --stage base-ready --report removal.json
```

## Validação local

```sh
python3 -B -m unittest discover -s operations
terraform -chdir=bootstrap test
terraform -chdir=terraform test
```

Use os providers simulados e inicialização local sem backend para esses testes. Eles cobrem dependência presente/ausente/desconhecida, reexecução, isolamento dos proprietários e proteção de recursos persistentes. O aceite de remoção real em Hom permanece para uma rodada provisionada.

## Retomada após descarte parcial — REQ-09-13

O adaptador aceita stdout vazio somente quando sqs list-queues termina com exit 0. A confirmação continua consultando GetQueueUrl dos nomes previstos, com conta explícita. Acesso negado, saída malformada e paginação incompleta bloqueiam. As regressões cobrem a camada Commands além das respostas de serviço já convertidas em dicionário.

Se sam delete falhar em Email, operations/sam_removal.py valida novamente a identidade, o ambiente, a fronteira da stack, o ARN e o estado DELETE_FAILED. A recuperação exige exatamente o mapping EmailFunctionOperationalEmail em DELETE_FAILED e inventário completo sem seu UUID. Um vínculo presente ou uma consulta inconclusiva mantém a falha. O script produz o argumento de retomada e o relatório, e o workflow realiza DeleteStack STANDARD seguido de espera. Auth mantém o percurso normal de SAM.

A role de Email ganha somente ListEventSourceMappings na região prevista, junto das leituras regionais existentes. A permissão de excluir mappings continua condicionada à função do ambiente. Bootstrap atualizado deve ser aplicado antes de utilizar a retomada na próxima rodada de Hom.

Após SAM, a espera de rede de Auth e Email usa as mesmas observações de ENIs e regras de saída do verificador comum. O timeout mantém o resultado bloqueado e os relatórios de fronteira, retomada e rede ficam no artefato da execução.

Publique primeiro a revisão de Infraestrutura e confira sua disponibilidade no GitHub. Em seguida fixe esse SHA tanto em uses quanto em infrastructure_revision dos seis repositórios chamadores. Integre Infraestrutura antes dos chamadores. A comprovação OIDC/IAM efetiva e a remoção real dos recursos pertencem à próxima subida e destruição autorizada de Hom.
