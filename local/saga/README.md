# SQS local da Saga

O perfil Docker usa o AWS Emulator e [o mapa versionado](../../config/sqs-queues.json) para criar as filas Standard e as DLQs de OS, Catálogo e Estoque e Pagamento. Cada execução começa com um processo novo e filas vazias. O endpoint fica em `https://127.0.0.1:9297`, com a telemetria desativada.

## Executar

Execute os comandos na raiz de Infraestrutura. O perfil usa Docker Compose, Python 3 e AWS CLI v2.

```sh
python local/saga/sqs.py up
python local/saga/sqs.py down
```

O comando `up` monta a imagem com o pacote oficial mais recente, espera a inicialização, verifica a conta local `000000000000` e cria as filas. Após os testes, use `down` para remover o contêiner e descartar o estado da execução.

Para validar as notificações operacionais da REQ-03-16, execute `python local/saga/sqs.py up --include-email`. O manifesto passa a incluir `queues.email`, sua DLQ e a rota `SendEmail`, conforme o mesmo mapa versionado. A CI dos serviços usa esse perfil ampliado. Aponte `SAGA_SQS_TEST_MANIFEST` para o caminho absoluto do manifesto e execute as suítes de OS e `EmailFunctionTests` separadamente: ambas usam a mesma fila vazia. Os testes da EmailFunction exercitam SMTP4dev real e cinco falhas de SMTP até a DLQ; simulam o recebimento do evento e a confirmação do poller a partir de `batchItemFailures`. O vínculo gerenciado Lambda/SQS ainda exige validação em Hom.

## Conectar os serviços

O inicializador grava `.aws-emulator/saga/endpoints.json`. Em `queues`, cada serviço tem a URL e o ARN da fila de entrada e da DLQ. Em `routes`, cada tipo de mensagem da Saga aponta para a URL de destino. Use o mesmo arquivo de configuração para resolver as URLs durante a rodada.

Configure o cliente SQS com o `endpoint`, a `region` e as credenciais do `credentials_file` da execução. No host, o AWS CLI pode usar também o `config_file` com `AWS_CA_BUNDLE` apontando para `ca_bundle`. Para o SDK .NET, use a CA em `SSL_CERT_FILE` em Linux ou configure a confiança da CA no cliente HTTP local em Windows. As credenciais e a CA são temporárias e mudam ao reiniciar a instância. PostgreSQL e DynamoDB Local usam a configuração das próprias suítes.

## Verificar reentrega e redrive

Inicie uma rodada de teste antes de conectar publicadores e consumidores:

```sh
python local/saga/sqs.py up --smoke
python local/saga/sqs.py down
```

O teste publica, recebe e confirma uma mensagem em cada destino. Em Pagamento, ele publica um segundo `GenerateQuote` e libera a visibilidade após cada recebimento para acelerar a reentrega. O teste verifica os cinco recebimentos, a chegada à DLQ e o retorno à fila original por `StartMessageMoveTask` com o mesmo `message_id` do corpo.
