# Filas SQS de integração

O [mapa de filas e rotas](../config/sqs-queues.json) identifica o produtor, a fila de entrada, a DLQ e o limite de recebimentos. Para os testes locais da Saga, selecione as filas com `saga: true`. A fila de e-mail operacional tem `saga: false`.

Cada fila é Standard e pertence ao repositório do consumidor. Os nomes usam o prefixo `mecanica-<ambiente>-` e os sufixos do mapa.

| Consumidor | Onde as filas são provisionadas | Identidade de consumo |
| --- | --- | --- |
| OS | Terraform do repositório GerenciamentoMecanicaOS | Namespace e ServiceAccount `os` |
| Catálogo e Estoque | Terraform do repositório GerenciamentoMecanicaCatalogoEstoque | Namespace e ServiceAccount `catalogo-estoque` |
| Pagamento | Terraform do repositório GerenciamentoMecanicaPagamento, junto das tabelas | Namespace e ServiceAccount `pagamento` |
| EmailFunction | Stack SAM `email` do repositório GerenciamentoMecanicaServerless | Role `mecanica-<ambiente>-email-runtime` |

O limite é de cinco recebimentos. A entrada mantém as mensagens por quatro dias e a DLQ, por 14 dias. O tempo de invisibilidade é de 60 segundos e o de long polling, de 20 segundos. As filas usam criptografia gerenciada pelo SQS. Cada DLQ só aceita sua fila de entrada como origem do redrive.

## Provisionamento e consumo

Aplique primeiro as permissões persistentes do bootstrap. A base associa as identidades de runtime e fornece os nomes dos destinos em `terraform -chdir=terraform output -json sqs_runtime`. As filas dos três serviços no EKS podem ser provisionadas independentemente da base. A fila do e-mail acompanha o provisionamento da stack SAM, que depende da base.

No Terraform de cada serviço, inicialize com `terraform -chdir=terraform init -backend-config=backends/hom.hcl` e gere o plano com `-var-file=environments/hom.tfvars`. Use os arquivos equivalentes de `prd` para produção. O output `sqs_inbox` fornece nome, URL e ARN da fila de entrada e da DLQ. A stack de e-mail fornece o URL da entrada e os ARNs das duas filas.

Cada workload no EKS resolve as URLs com `GetQueueUrl`. Sua identidade pode consumir a própria fila e publicar nos destinos do mapa. A EmailFunction pode receber, consultar atributos e confirmar mensagens na fila de e-mail. O redrive manual usa identidade operacional.

## Validação em Hom

Com as filas provisionadas, confira `RedrivePolicy` na entrada e `RedriveAllowPolicy` na DLQ. Com as identidades de runtime, confirme que cada produtor só envia aos destinos do mapa e que cada consumidor só recebe e exclui na própria entrada. Em uma rodada controlada, deixe uma mensagem de teste completar cinco recebimentos sem exclusão, confira sua transferência para a DLQ e valide o redrive para a fila de origem.
