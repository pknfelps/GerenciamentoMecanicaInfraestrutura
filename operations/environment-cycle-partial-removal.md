# Continuidade do descarte parcial de Hom

Este roteiro descreve uma execução futura autorizada. A preparação do documento não encerra operações, libera trava, dispara workflow nem remove recursos.

## Correção do gate

No grafo de destroy, a etapa lógica `consumers-removed` usa `stage=email-prereqs`. Essa verificação exige Gateway, workloads e Auth/Authorizer ausentes e permite que Email ainda exista. Depois do destroy de Email, `email-removed` confirma sua ausência e a de seus recursos de consumo/rede. Os proprietários dos dados mantêm seu gate mais restritivo `consumers-removed`, que exige todas as funções ausentes.

A mudança não reduz as verificações de `environment_removal.py`, não altera permissões, aprovações ou travas e não dispensa tratar falhas reais. Os ensaios deliberados de bloqueio/falha continuam dispensados conforme decisão do usuário.

## Por que a operação antiga não recebe o código novo

O coordenador fixa sete SHAs e o contrato no checkpoint S3. `resume` exige o mesmo contrato e as pontas das branches correspondentes; não existe migração de checkpoint nem adoção automática de etapas bem-sucedidas de outra operação. Depois de integrar esta correção, o SHA de Infraestrutura muda. Não editar a revisão dentro do checkpoint e não repetir o controlador antigo esperando que ele execute o código novo.

Também não reiniciar automaticamente um ciclo completo de destroy: `gateway-destroy` lê `/mecanica/hom/gateway/v2/public-openapi-keys` antes de gerar o plano. Esse parâmetro pertence ao Terraform do Gateway e é removido pelo seu destroy. Auth já removida também possui metadados usados como dependência do Gateway. Um Gateway já ausente não implica que repetir seu workflow completo será um no-op. Corrigir a idempotência desse outro percurso exigiria escopo próprio.

Para o descarte parcial aqui descrito, continuar pelos workflows proprietários existentes a partir de Email. Eles mantêm verificações e a mesma trava global, adquirida/liberada por cada entrada avulsa. A sequência de operações deve ser documentada como continuação administrativa, não como um coordenador que terminou com sucesso.

## 1. Integrar e conferir, sem mutações de nuvem

Integrar a correção na develop de Infraestrutura e capturar as sete pontas atuais de develop. Conferir arquivos/pins dos workflows selecionados e sua disponibilidade, com aprovações reais por Environment. O ajuste de gate está apenas no coordenador; ele não muda o conteúdo dos reutilizáveis fixados pelos proprietários.

Guardar checkpoint e recibo originais, ETags/VersionIds, relatórios de remoção, runs e planos anteriores. Ler todos os filhos e possíveis continuações: todos precisam estar terminados. Conferir ausência de operações Terraform, CloudFormation ou Kubernetes em andamento, inclusive locks de estado. Uma execução incerta exige investigação antes de qualquer liberação.

Revalidar o estado parcial por consultas: Gateway/VPC Link, cinco workloads e Auth/Authorizer ausentes; Email/dados/base ainda presentes. Não tomar o snapshot histórico como estado atual.

## 2. Encerrar administrativamente a operação antiga

Somente após autorização operacional e as conferências anteriores:

1. Criar um registro de encerramento administrativo separado, vinculado ao UUID antigo, revisões, checkpoint e motivo da continuidade pelos proprietários. Criação condicional, sem sobrescrever registro preexistente.
2. Preservar o checkpoint bloqueado e sua história. Não trocar `failed` por `success`, mudar SHAs ou importar IDs históricos como se fossem novos dispatches.
3. Confirmar que a trava atual pertence exatamente à operação antiga. Liberar somente por exclusão condicional com o **ETag lido naquele momento**, mantendo o versionamento/histórico. Se UUID/ETag diferirem, parar; não remover trava de outra operação.
4. Confirmar ausência da trava antes da primeira entrada proprietária. Não liberar locks Terraform de forma automática.

## 3. Continuar a partir de Email

Todos os disparos abaixo são em `ref=develop`, `environment=hom`. Informar `expected_revision` com o SHA completo do **repositório proprietário** selecionado e reconferido. Para as verificações manuais, usar o SHA de Infraestrutura. Não fornecer o `operation_id`, `operation_step` ou `environment_lock` da operação encerrada.

**Executar uma operação mutante por vez.** Aguardar sua conclusão, relatórios e liberação de sua própria trava antes da próxima. As entradas avulsas adquirem a trava global; dispará-las em paralelo produziria disputa. Não repetir POST de resultado incerto nem remover dependências manualmente para forçar um gate.

| Ordem | Repositório / workflow | Inputs específicos | Evidência exigida antes de prosseguir |
| --- | --- | --- | --- |
| 1 | Infraestrutura / `verify-removal.yml` | `stage=email-prereqs` | Gateway, workloads e Auth/Authorizer ausentes; Email pode existir |
| 2 | Serverless / `serverless-destroy.yml` | `component=email` | Função, mapping, fila/DLQ e resíduos de rede removidos; relatório e trava liberada |
| 3 | Infraestrutura / `verify-removal.yml` | `stage=email-removed` | Gate positivo de Email |
| 4 | OS / `destroy.yml` | `phase=resources` | Filas/DLQs próprias ausentes; sem repetir workload |
| 5 | Catálogo/Estoque / `destroy.yml` | `phase=resources` | Filas/DLQs próprias ausentes |
| 6 | Pagamento / `destroy.yml` | `phase=resources` | Filas/DLQs e tabelas próprias ausentes |
| 7 | BancoDados / `database-destroy.yml` | Nenhum adicional | RDS e recursos próprios ausentes |
| 8 | Infraestrutura / `verify-removal.yml` | `stage=base-ready` | Consumidores, dados, filas, Jobs e resíduos de rede ausentes |
| 9 | Infraestrutura / `base-destroy.yml` | Nenhum adicional | Plano aprovado aplicado; base removida |
| 10 | Infraestrutura / `verify-removal.yml` | `stage=base-removed` | Remoção final confirmada |

Exemplo de payload **para revisão**, não execução automática:

```json
{
  "ref": "develop",
  "inputs": {
    "environment": "hom",
    "component": "email",
    "expected_revision": "<SHA completo de Serverless reconferido antes do POST>"
  }
}
```

As aprovações humanas observadas na rodada original eram BancoDados e Base entre as etapas restantes. OS/Catálogo/Pagamento tinham `hom-approval` sem revisores e avançavam automaticamente; Email não tinha aprovação separada. Conferir a configuração real novamente e informar o operador antes de executar. Este roteiro não altera esses controles.

## 4. Conferência final e rastreabilidade

Guardar o run ID retornado por cada POST, identidade repo/branch/SHA/workflow, resultado terminal, plano revisado e relatório do gate. Conferir ausência de Gateway/VPC Link, funções, workloads, filas/DLQs, DynamoDB, RDS, EKS, NLB e VPC nos escopos de Hom.

Comparar os recursos persistentes com o inventário inicial: bootstrap, bucket/estados/artefatos versionados, imagens ECR, IAM e Secrets compartilhados, configuração persistente do New Relic. Roles/configurações de runtime pertencentes à base podem ser removidas pelo proprietário; não confundir com IAM compartilhado. Não executar destroy dos estados compartilhados/bootstrap/New Relic. Segredos sintéticos BDD já marcados para exclusão mantêm sua janela de recuperação.

Verificar liberação da última trava e ausência de operações restantes. Registrar no Notion o ciclo original parcialmente concluído, o encerramento administrativo e todos os runs avulsos de continuidade. A REQ-08-10 não deve ser descrita como tendo um único run `complete` se o fechamento ocorreu por continuidade administrativa. Avaliar os aceites de REQ-08-10/09-13/08-12 com essas evidências; o fechamento de releases/anexos e suas dependências continua separado.

Em qualquer falha real, parar novas operações, conservar trava/checkpoint/artefatos e investigar o proprietário. Esta regra não introduz novos ensaios negativos deliberados.
