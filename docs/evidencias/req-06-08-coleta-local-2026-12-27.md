# REQ-06-08 — Pacotes locais de cobertura por revisão

Coleta em 27/12/2026 após a integração da REQ-11-11. [Manifesto dos quatro pacotes](req-06-08-pacotes.json) · [Checklist atualizada](../documentacao/checklist-artefatos.md) · [Tarefa no Notion](https://app.notion.com/p/42490f7d0db68150a0c7fa887c17d217).

## Resultado completo

| Componente | SHA efetivamente testado | Testes aprovados | Linhas cobertas / executáveis | Cobertura |
| --- | --- | ---: | ---: | ---: |
| atendimento | `838e7ec6831ed7511b00ce6cf88c8dab1a1deb89` | 190 | 1172/1288 | 90.99% |
| os | `ab0ccb7b3987f94c5a08ba3d177b73b3bab5ed4b` | 178 | 1680/1891 | 88.84% |
| compositor | `ab0ccb7b3987f94c5a08ba3d177b73b3bab5ed4b` | 66 | 723/825 | 87.64% |
| catalogo-estoque | `e50ff085977d1bd65961605f87ad8446deba0277` | 156 | 1650/1913 | 86.25% |
| pagamento | `b87f240f3e8092346738ac24d868ecc91b76e4c8` | 337 | 3206/3696 | 86.74% |

As cinco coletas padrão foram aprovadas individualmente por contagens inteiras (cobertas × 5 ≥ executáveis × 4), sem média entre serviços e com o filtro correto de assembly. Todos os TRX conferidos têm total = executados = aprovados, zero falhos/ignorados. OS executou a solução completa com 244 testes (178 OS + 66 Compositor); o Compositor repetiu seus 66 testes em coleta separada para produzir XML individual. Essas repetições não são testes únicos adicionais.

Pagamento também executou o perfil suplementar completo com `SagaIntegration=true` e `BddMercadoPago=true`: **344 testes aprovados**, zero falhos/ignorados, 3206/3696 linhas (86,74%). WireMock simula Mercado Pago. O perfil suplementar fica separado do padrão e não é somado para apresentar uma cobertura maior.

## Proveniência e dependências

- Checkouts rastreados limpos nos SHAs acima; SDK .NET 10.0.402 e dotnet-coverage 18.8.0, plataforma Windows x64, runtime do coletor .NET 8.0.28.
- Docker Engine 29.6.1, Compose 5.3.0; PostgreSQL e DynamoDB descartáveis via Testcontainers. SQS local com filas vazias recriadas entre as suítes, CA/credenciais locais explícitas e telemetria do emulador desabilitada.
- O smoke confirmou envio/recebimento/ACK, cinco recebimentos, DLQ e redrive preservando a mensagem. Imagem do emulador registrada no manifesto; o perfil usa LTS latest, portanto o digest observado é parte da evidência.
- Suítes padrão seguem as configurações e filtros da CI, sem seleção de testes. Esta é execução **local**, não uma nova execução de GitHub Actions, Quality Gate ou rollout.
- As entradas de produção dos SHAs testados são iguais às fontes do OpenAPI candidato; o diff desde a fonte de cada contrato contém somente README.md. O SHA testado foi preservado, sem atribuí-lo ao commit documental posterior.
- Nenhuma chamada ao provedor real, nova cobrança, API de negócio de Hom ou AWS real foi executada. O SQS temporário e suas credenciais foram removidos pelo comando oficial `down`; Docker não tinha containers em execução ao final.

## Pacotes prontos para revisão

Os quatro ZIPs e sidecars estão em `artifacts/req-06-08/release-assets/` de Infraestrutura e copiados para o mesmo caminho no serviço proprietário. Esse diretório é local/ignorado pelo Git. Não foram geradas URLs de releases inexistentes.

| Serviço | Asset | SHA-256 do ZIP | Bytes |
| --- | --- | --- | ---: |
| atendimento | `coverage-atendimento-838e7ec6831ed7511b00ce6cf88c8dab1a1deb89.zip` | `59863b864e29f37a7e47fa8af015c4d66e8ae972598c4b74c4e716ef186a298c` | 101190 |
| os | `coverage-os-ab0ccb7b3987f94c5a08ba3d177b73b3bab5ed4b.zip` | `85ed44950b3304a7322acec54218fab5acf9052ab9816b05182d20110d34547f` | 213718 |
| catalogo-estoque | `coverage-catalogo-estoque-e50ff085977d1bd65961605f87ad8446deba0277.zip` | `70d8fbe5f91b0823cda3b46c1a7cdc6c32d313c135c4f6523bfc1e79e14360be` | 120187 |
| pagamento | `coverage-pagamento-b87f240f3e8092346738ac24d868ecc91b76e4c8.zip` | `9633999257c5676536e530c35785fe617197600e65557c462ffed58c2d70d538` | 431222 |

Cada ZIP contém os XMLs Cobertura e Visual Studio, filtro, TRX completos, resumo, proveniência e SHA256SUMS. OS tem `standard/` e `compositor/`; Pagamento tem `standard/` e `supplemental-integration/`. Os bytes originais dos relatórios foram preservados e verificados após a compactação. Logs brutos, dados binários do coletor e arquivos de credenciais/configuração/CA do emulador ficaram fora dos assets. Os pacotes são determinísticos para esses mesmos arquivos de entrada.

Para verificar um asset recebido, compare primeiro o SHA-256 do ZIP com o manifesto/sidecar e depois os hashes de SHA256SUMS. O XML deve conter apenas o assembly esperado; confirme os inteiros de linhas e os contadores TRX, em vez de inferir aceite pelo nome do pacote.

## Documentação preparada

Branch de Infraestrutura: `feature/req-06-08-preparar-evidencias-cobertura`. Os quatro serviços usam `feature/req-06-08-evidencias-cobertura`, com um commit documental por repositório:

| Serviço | Commit documental local |
| --- | --- |
| atendimento | `d092d2578f1a8bc5021a432e947d94d5d96f0a68` |
| os | `364897bd815a03e24701bd64f017d26a8352c342` |
| catalogo-estoque | `628439aa19e78c8f81b586dff2559021db7557c7` |
| pagamento | `0b4fe00cf81d0aad7f3589cc919624c51213da43` |

Cada README aponta o registro local versionado e mantém explícita a publicação pendente da release. Os XMLs/TRX completos estão nos ZIPs preparados, não foram incorporados ao histórico Git nem publicados automaticamente. Comandos de reprodução constam no registro de cada serviço. Logs/relatórios brutos de coleta em `artifacts/req-06-08/current/`.

## Aceite e próximo passo

Resultado: **Em revisão**. As suítes/relatórios atuais e os quatro pacotes foram preparados; falta escolher as tags/revisões definitivas, anexar os assets às respectivas releases e trocar a indicação pendente por links existentes nos READMEs. Preservar sempre o SHA efetivamente testado, a plataforma e a origem local. Alteração de código de produção exige nova coleta, não atualização apenas do nome da versão.

A checklist REQ-11-11 passa de 40/60 para **48/60 itens aprovados localmente**: A11 (testes) e A12 (cobertura) agora têm evidência atual por serviço. Os 12 itens A08/A13/A14 permanecem pendentes por dependerem de imagem, release e ciclo/deploy da entrega. O anexo definitivo da cobertura na release permanece na REQ-06-08/A13.

Próximo passo executável: revisar/integrar esta documentação e definir/publicar as releases correspondentes com os quatro pacotes. O ciclo da REQ-08-12 e os aceites das novas revisões em Hom continuam separados, mediante próxima subida autorizada. Não houve push, PR, criação de tag/release, upload externo, deploy ou acompanhamento de CI nesta tarefa.
