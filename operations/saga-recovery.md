# Retomada da Saga

## Retomar uma publicação ou notificação em FAILED

1. Corrija a causa da falha e confirme o ambiente e o registro em `FAILED`.
2. Abra **Actions → saga-recovery → Run workflow**. Use `develop` em `hom` ou `main` em `prd`.
3. Selecione o serviço, a ação e o identificador da tabela.

| Ação | Serviço | Identificador |
| --- | --- | --- |
| `resume-outbox` | OS, Catálogo e Estoque ou Pagamento | `message_id` da outbox |
| `resume-notification` | Pagamento | `event_key` da notificação, no formato persistido |

O Job usa a imagem, a ServiceAccount e a configuração do contêiner de aplicação do Deployment. O Deployment, o namespace, o contêiner e a ServiceAccount usam o nome do serviço. A conclusão do Job informa que o registro foi reagendado. Confirme depois, no serviço, a publicação ou o processamento esperado. A retomada preserva o registro e o identificador original.

O resumo da execução registra solicitante, ambiente, ação, identificadores, Job, UID e resultado. Em caso de falha, use o nome e o UID para investigar com a identidade operacional autorizada. O Job é mantido por uma hora após terminar. O workflow tem acesso à criação e consulta de Jobs nos três namespaces e à leitura dos Deployments correspondentes.

### Preparar o acesso

1. Aplique o bootstrap conforme [o procedimento de Infraestrutura](../bootstrap/README.md) e copie `AWS_SAGA_RECOVERY_ROLE_ARN` da saída `github_environment_variables` para o respectivo Environment de Infraestrutura.
2. Provisione a base do ambiente. Ela cria a entrada EKS e os namespaces operacionais e confirma que a política de admissão recusa um Job de teste em cada namespace antes de criar os RoleBindings.
3. Disponibilize os Deployments e suas permissões de runtime. A admissão consulta o Deployment do serviço e exige a mesma imagem, ServiceAccount, configuração e comando de execução. Os argumentos aceitos no cluster correspondem às ações operacionais disponíveis.

A role só autoriza `eks:DescribeCluster` para o cluster do ambiente. A confiança OIDC exige o workflow de recuperação do repositório de Infraestrutura, a branch do ambiente e o ID GitHub do operador. O bootstrap permite configurar esse ID com `saga_recovery_operator_id`. Valide em Hom um Job de retomada e verifique por dry-run que a mesma identidade recebe recusa para imagem ou comando fora da política.

### Cancelar ou substituir uma cobrança

No workflow `saga-recovery`, selecione `pagamento` e informe o `charge_id` da cobrança anterior. O cancelamento opera sobre a cobrança vigente enquanto ela estiver pendente. Em caso de resposta indefinida, o Job consulta a order no provedor. Se a indisponibilidade continuar sem confirmação, verifique a situação e repita a ação com o mesmo `charge_id` para reutilizar a chave de cancelamento.

Para substituir, a OS precisa aguardar o pagamento da mesma versão aprovada. A cobrança anterior deve ter falhado na criação sem gerar recurso ou estar confirmada como cancelada ou expirada pelo provedor. Se for necessário retomar a criação da substituta, use de novo o `charge_id` da cobrança anterior.

| Ação em Pagamento | Entrada | Comando |
| --- | --- | --- |
| `cancel-charge` | `charge_id` | `--cancel-charge <charge_id>` |
| `replace-charge` | `charge_id` | `--replace-charge <charge_id>` |

### Devolver integralmente um crédito excedente

No workflow `saga-recovery`, selecione `pagamento` e `refund-charge`. Informe o `charge_id` da cobrança excedente identificada na revisão. Pagamento consulta as duas orders e pede a devolução integral da order excedente somente depois de comprovar os dois créditos, cada um com sua própria order e transação.

Se o Job terminar com resultado indefinido, repita a ação com o mesmo `charge_id`. Pagamento consulta a order antes de decidir se precisa fazer outro pedido com a chave de idempotência registrada. A cobrança e a tentativa excedentes passam a `REFUNDED` após a confirmação do ID, da transação e do valor da devolução.

### Encerrar uma tentativa de emissão de orçamento

Quando a causa da falha de emissão for inviável de recuperar, selecione `pagamento` e `compensate-quote` no workflow `saga-recovery`. Informe o `order_id` em `identifier` e o `operation_id` do `GenerateQuote` original. Use o mesmo par de UUIDs se precisar repetir o Job.

Pagamento encerra a tentativa pendente e registra `CompensateQuote` na outbox na mesma transação. Uma emissão já confirmada impede o encerramento daquela versão. O Job concluído confirma o registro da compensação em Pagamento. Acompanhe a publicação para Catálogo e Estoque e o retorno da OS ao diagnóstico no histórico do fluxo.

## Redrive pelo console SQS

1. Confirme a conta, a região `us-east-1`, o ambiente, o ARN da DLQ e a fila de origem vinculada. Consulte [o mapa das filas](../config/sqs-queues.json) para identificar os consumidores.
2. Corrija a causa antes de reenviar. No console, confira o conteúdo e as referências de negócio (`message_type`, `schema_version`, `message_id` e, quando aplicável, `order_id` e `quote_version`). Registre somente os identificadores técnicos necessários. A leitura no console pode incrementar a contagem de recebimentos.
3. Verifique se o conjunto da DLQ está apto a retornar. A operação do console atua sobre a fila. Se ainda houver mensagens sem correção, aguarde a decisão operacional antes de iniciar.
4. Selecione **Start DLQ redrive → Redrive to source queue(s)**. Confirme que o destino exibido corresponde à origem. Para teste ou recuperação gradual, use **Custom max velocity** com uma taxa baixa e acompanhe os consumidores.
5. Registre operador, ambiente, origem, destino, tarefa de redrive e resultado. Acompanhe o término, a fila e o histórico do serviço. O SQS atribui um novo ID de transporte. O `message_id` no corpo permanece o mesmo e é usado na deduplicação de negócio.

A identidade do console precisa de acesso de redrive à DLQ e envio à fila de origem. Confira as permissões de criptografia quando a fila usar uma chave gerenciada pelo cliente. [Redrive no console e permissões](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/sqs-configure-dead-letter-queue-redrive.html) · [Contagem de recebimentos no console](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/troubleshooting-dlq-redrive.html)

O [perfil local da Saga](../local/saga/README.md) exercita chegada à DLQ e retorno controlado para conferir o identificador no corpo.
