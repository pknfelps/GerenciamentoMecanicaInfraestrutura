# REQ-03-22 — Contexto de usuário no listener do Gateway

## Contrato de confiança

O cliente continua enviando seu JWT ao Gateway. O Authorizer valida assinatura, validade e claims e o Gateway sobrescreve X-Mecanica-User-Id e X-Mecanica-User-Role com esse contexto; valores enviados pelo cliente não são fonte de identidade. Os testes de origem/roteamento em Hom já estão registrados no Notion. A retirada local ainda precisa de um novo deploy e aceite.

Os cinco componentes usam GatewayUserIdentity/GatewayUserAuthenticationHandler, com a mesma implementação: só HTTP no socket local 8080 aceita contexto de usuário. O listener HTTPS/8443, uma porta diferente ou a ausência de socket comprovado não autentica esses cabeçalhos. Headers Forwarded/X-Forwarded-* não determinam esse socket. NetworkPolicies geradas pela base limitam HTTP/8080 aos IPs /32 das duas interfaces do NLB privado; o SG mantém o caminho privado do Gateway. Essa restrição de rede é parte obrigatória da confiança, não um substituto implementado pelo parser de headers. Não expor HTTP/8080 diretamente.

O contexto exige exatamente um UUID não vazio em formato D e um único papel Admin, Mechanic ou Customer, com caixa exata. Ausência, duplicação, listas, identificador inválido ou papel desconhecido falham com 401 nas rotas protegidas. Papéis válidos sem autorização da rota continuam com 403. A aplicação não lê nem interpreta JWT de usuário: Bearer sozinho não autentica e não existe fallback para assinatura local.

As rotas privadas mantêm TokenReview, audience por receptor e autorização por ServiceAccount/escopo. Os testes dessas políticas enviam também headers de usuário forjados em HTTPS/8443: os mesmos sucessos/negações precisam permanecer. O token do usuário não é encaminhado ao Kubernetes; os clientes internos continuam usando seus tokens projetados por destinatário, sem copiar o contexto de usuário.

## Código, configuração e IAM

Atendimento, OS e Catálogo continuam lendo somente sua credencial PostgreSQL. Pagamento conserva dados DynamoDB e Secrets específicos de Mercado Pago. Compositor não lê Secrets e não depende mais do SDK Secrets Manager/JWT. Os cinco executáveis deixam de usar JwtBearer e de exigir Runtime__JwtSecretId/Jwt__Issuer/Jwt__Audience/Jwt__Key. O pacote de token remanescente é exclusivo das fixtures de testes, para demonstrar que o Bearer não é mais a autoridade local.

A base restringe business_runtime_secrets aos três proprietários PostgreSQL, remove a policy JWT de Pagamento e exclui compositor_jwt. A role/associação Pod Identity de Compositor permanece sem essa permissão. O Secret, Auth/Authorizer e API legada não são removidos. A whitelist histórica de descarte ainda reconhece a policy antiga para estados anteriores; não concede acesso em runtime. O plano real da base deve mostrar as reduções de acesso e ser revisado antes do apply.

Imagens anteriores dependem da configuração/permissão JWT antiga; um rollback precisa revisar imagem, overlay e IAM conjuntamente. Não restaurar leitura de chave automaticamente.

Não há novo bootstrap, mudança de trust policy do GitHub App, desativação do Authorizer, flexibilização de NetworkPolicy ou alteração de schemas/dados. Probes preservam sua função; readiness do Compositor depende da consulta autenticada a OS, sem chave JWT.

## Desenvolvimento e integração

Os READMEs usam contexto sintético somente em loopback:8080 para simular o Gateway; ele não representa uma autenticação de produção. TestServer não abre socket: as fixtures modelam explicitamente 8080/8443, e os testes de porta inválida usam o contexto de conexão sem essa adaptação. O ensaio manual de Pagamento continua somente com fixture de orçamento/consulta; não gera cobrança ou QR.

Integrar Infraestrutura e os quatro repositórios de serviços (OS inclui Compositor) antes do próximo ciclo. Na próxima subida autorizada, revisar/aplicar a base sem as permissões JWT e implantar os cinco componentes. Os pins existentes dos reutilizáveis não precisam mudar: interfaces e scripts dos workflows não foram alterados nesta REQ. A integração independente de Serverless permanece necessária para emitir/validar JWT no Gateway; seu código não foi modificado.

## Validação e aceite

As suítes completas pertinentes usam Docker, PostgreSQL e SQS local; Pagamento também usa DynamoDB Local e os perfis adicionais de Saga/WireMock. Cobertura por aplicação deve permanecer >=80%, sem testes falhos/ignorados. Validar também fmt/validate/test da base, testes operacionais, overlays Kubernetes, contratos OpenAPI e o ensaio manual de leitura de Pagamento. Logs/TRX/cobertura e commits ficam nas evidências locais da sessão; o resumo final é registrado no Notion.

Em Hom, repetir a matriz de origem: sem token/token inválido e headers forjados recebem 401 no Gateway; JWT autorizado com headers falsos usa o contexto sobrescrito e papéis/titularidade corretos; HTTP direto de outros pods é bloqueado; HTTPS sem ServiceAccount, com audience errada ou escopo indevido não obtém privilégio de usuário. Comprovar também composição completa/parcial, 503 da dependência principal, probes, ausência de leitura JWT pelas roles reais e listener público correto. Preservar os resultados históricos de mensageria/tempos como históricos, sem alegar que sejam deploy da alteração atual.

O primeiro critério de aceite da REQ-03-22 permanece aberto até essa prova no ambiente. Não houve deploy/apply nem pagamento real durante a implementação. Próximo ciclo integrado relacionado: REQ-08-12, com as pendências de REQ-09-02/09-12 e observabilidade.

## Resultados locais desta implementação

| Componente | Suíte completa aprovada | Cobertura de linhas |
|---|---:|---:|
| Atendimento | 211 | 92,20% |
| OS | 199 | 89,69% |
| Compositor | 87 | 86,85% |
| Catálogo e Estoque | 179 | 87,21% |
| Pagamento, incluindo Saga/WireMock | 362 | 86,95% |

São 1.038 testes nos cinco componentes, sem falhas/ignorados. A solução completa de OS inclui seus 199 e os 87 do Compositor. Pagamento também passou os 355 testes do perfil padrão; a tabela usa a rodada completa final com os sete casos adicionais, sem contar a suíte padrão duas vezes. A cobertura do Compositor foi medida separadamente. Todas as suítes foram executadas sem filtro de testes.

Infraestrutura passou os 205 testes operacionais completos, seis testes Terraform da base com providers simulados, fmt/validate e os dois testes Python do ensaio de leitura de Pagamento. Total das rodadas finais pertinentes: 1.251 testes, zero falhos e zero ignorados. O smoke SQS local comprovou envio/ACK/DLQ/redrive antes das suítes; o perfil foi encerrado depois delas.

Também aprovados: dez overlays Hom/Prd renderizados, cinco contratos OpenAPI/36 operações públicas com Bearer preservado no Gateway, consistência das quatro cópias do handler/compartilhamento no Compositor, links relativos e diff sem erros; cinco imagens Docker construídas localmente, sem push. O ensaio manual de Pagamento iniciou Kestrel real em loopback:8080 e DynamoDB Local, com probes 200, consulta sem contexto 401 e consulta Customer 200 (orçamento fixture versão 1, 20 BRL); nenhum pagamento/QR foi criado.

A primeira rodada de OS encontrou oito falhas em fixtures que copiavam apenas Authorization para hosts secundários. O contexto sintético foi passado explicitamente nesses hosts, sem alterar asserções de negócio; a solução inteira foi reexecutada e passou. As evidências anteriores ficam preservadas como tentativas, e os resultados acima usam somente a rodada aprovada final. Nenhuma falha foi contornada por filtro ou skip.

Artefatos completos: diretório local req0322-implementation da sessão, com TRX, cobertura, logs, contratos/checksums, IDs de imagens locais, revisão-base de cada checkout e registro final dos commits. Esses resultados são locais; não equivalem a CI, deploy ou prova IAM/ingresso em Hom. Um commit por REQ/repositório, sem PR/push/deploy nesta atividade.
