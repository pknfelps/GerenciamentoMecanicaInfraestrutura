# REQ-11-09 — Postman central da Fase 4

[Tarefa no Notion](https://app.notion.com/p/42490f7d0db681a0b154feba2493cc38) · [Guia de execução](../../postman/README.md)

## Resultado em 16/12/2026

Implementação e verificações locais concluídas no checkout principal de Infraestrutura, branch `feature/req-11-migrar-postman-fase-4`. Aceite integrado **em revisão**: Hom está desmontado; não foi executada chamada ao Gateway, ao provedor de pagamento ou à AWS. O endpoint atual e as credenciais de sessão permanecem vazios no ambiente versionado.

Foram centralizadas 61 requisições em YAML Postman Collection v3, com uma preparação manual e três roteiros independentes: aprovação/pagamento/entrega, recusa definitiva e pedido de alteração. A coleção usa somente rotas públicas do Gateway e os perfis Mechanic/Customer correspondentes. O descritor local não copia IDs de workspace/coleção Cloud.

## Verificações executadas

| Verificação | Evidência / resultado |
| --- | --- |
| Schema oficial Postman v3 | Coleção e variáveis de ambiente válidas; 61 requisições e quatro pastas ordenadas. |
| Contrato público | Métodos/paths/perfis compatíveis com o mapa público; 16 corpos validados contra o OpenAPI consolidado de 43 operações. |
| Ambiente e origem | URL atual, senhas, tokens, desafios/códigos e estado dos cenários vazios; checksums do mapa, contrato e schema conferidos. |
| Links e bytes versionados | 89 links locais conferidos; checksum do snapshot conferido no blob Git, preservando o CRLF original. |
| Scripts reais no sandbox Newman | 61/61 requisições distintas executadas contra mock HTTP em loopback; 129 asserções aprovadas, incluindo preparação. |
| Aprovação/pagamento/entrega | Final `Delivered`, cobrança `PAID`, pagamento `APPROVED`, reserva `COMPLETED` e consumo do saldo. |
| Recusa definitiva | Final `Finished`, proposta `REJECTED`, reserva `RELEASED`, saldo recomposto e ausência de cobrança/pagamento. |
| Pedido de alteração | Retorno ao diagnóstico com reserva editável; nova versão maior e valor revisado; final `WaitingForApproval`, reserva `LOCKED`, sem cobrança/pagamento. |
| Oito falhas injetadas | Valor divergente, OS divergente, Location fora do stage, timeout de estado, timeout de pagamento, versão antiga, Compositor parcial e código Customer inválido foram rejeitados como esperado. |
| Esperas e segurança da sessão | Somente GETs repetidos; timeout interrompe sem repetir criação/conclusão; código inválido limpa código e JWT. |

As falhas injetadas são testes negativos aprovados: a execução confirma a interrupção esperada. Todos os testes pertinentes são locais e usam dados sintéticos; não há testes de Hom ignorados contabilizados como aprovados. Docker não é necessário para esse mock HTTP.

O YAML v3 é validado diretamente pelo schema oficial. Para executar o sandbox, o validador exporta um JSON v2.1 equivalente **somente em `artifacts/postman/`**, porque o Newman utilizado recebe esse formato. Esse teste não certifica abertura nativa da coleção v3 no cliente Postman nem a integração real dos serviços. O runner Newman 6.2.3 em Node 24 emite o aviso de depreciação `DEP0176` de uma dependência; a suíte termina com sucesso.

## Reprodução e rastreabilidade

Os comandos completos estão no [README](../../postman/README.md#validação-local-reproduzível). Dependências npm e Python ficam fixadas em `package-lock.json` e `requirements.txt`. A execução gera `structure-verification.json` e `scripts-verification.json` em `artifacts/postman/`, fora do Git e sem dados reais de sessão.

O [lock](../../postman/contract-lock.json) registra origem legada, revisões imutáveis e checksums. O [snapshot](../../postman/contracts/hom-validation.openapi.json) preserva os bytes do OpenAPI preliminar de Hom de 12/12/2026: SHA-256 `75c7277f75918de7d7d43f5584829437e35d45b507ea24fffef6205d148016e3`. Seus seis contratos de origem estão identificados por commit/hash. O hostname histórico não foi reutilizado como endpoint atual.

## Aceite pendente da próxima entrega

1. Provisionar Hom e preencher localmente o endpoint atual, incluindo `/hom`, e os dados/perfis de teste. O caminho SSM de referência é `/mecanica/hom/gateway/v2/endpoint`.
2. Conferir a abertura da coleção YAML v3 no cliente Postman e executar a preparação com código Customer obtido pelo SMTP4dev privado.
3. Executar os três roteiros pelo Gateway; pagar a cobrança pelo meio autorizado e registrar os estados de negócio, reserva/saldo, versão e correlação sem exportar tokens/códigos.
4. Vincular o contrato e a coleção à release entregue da REQ-11-08; atualizar o snapshot/lock se as revisões ou o contrato mudarem.

Nenhum PR foi aberto e nenhuma CI foi consultada. A próxima tarefa executável do planejamento é **REQ-10-01**, configuração do Collector e exportação por ambiente; a recepção real no destino precisará de evidência própria. REQ-11-10 continua bloqueada pelo vínculo/publicação do contrato da REQ-11-08.


## Validação em Hom — 22/12/2026

O Postman CLI 1.102.0 reconhece o formato nativo da coleção em `postman/Fase4/`. A migração preserva a ordem, ID, método, URL, autenticação, headers e corpo das 61 requisições. Os scripts de três verificações de reserva foram ajustados para exigir os avisos previstos pelo Compositor: `NOT_GENERATED` para cobrança/pagamento e, durante o retorno ao diagnóstico, para a próxima proposta. Uma resposta parcial ou aviso diferente continua a falhar.

- Lint nativo Postman CLI: 61 requisições, zero erros e avisos.
- Validação estrutural e de contrato: 61 requisições e 16 corpos, checksums preservados.
- Newman: 61/61 requisições distintas, 129 asserções aprovadas e nove falhas injetadas rejeitadas como esperado, inclusive aviso inesperado com resposta não parcial.
- Preparação pelo Gateway atual: autenticação Mechanic e Customer, código no SMTP4dev privado e quatro consultas de referência aprovadas.
- Recusa definitiva: `Finished`, proposta `REJECTED`, ausência de cobrança/pagamento, reserva `RELEASED` e saldo reconstituído. A consulta de reserva e saldo foi retomada na mesma OS após corrigir as asserções dos avisos esperados.
- Pedido de alteração: nova versão de orçamento, de 1 para 2, valor de R$ 180,00 para R$ 300,00, reserva `LOCKED` e OS `WaitingForApproval`, sem cobrança.
- Aprovação: proposta aprovada, reparo concluído e QR de cobrança em BRL de R$ 180,00, com estado `PENDING` e validade futura.

Após corrigir a URL de webhook de Hom, foi executado o roteiro de aprovação em uma OS adicional. A cobrança expirada dessa OS foi substituída mediante autorização e quitação de teste. O webhook real `order.processed` foi recebido em 22/12/2026 às 14:49:29 UTC com HTTP 200 e a notificação ficou `PROCESSED` na primeira tentativa.

As seis requisições finais passaram com 11 asserções. A consulta confirmou a cobrança `PAID` e o pagamento `APPROVED` vinculados à mesma OS, cobrança e versão. A entrega foi registrada com estado `Delivered`, reserva `COMPLETED` e saldo disponível reduzido de 4 para 2, com saldo reservado preservado em 2. As 61 requisições distintas foram exercitadas no Postman CLI nativo pelo Gateway atual.

Na OS de uma tentativa anterior, o provedor confirmou o pagamento, mas a entrega da notificação recebeu HTTP 502 pela URL desatualizada. Duas simulações posteriores receberam HTTP 401; a cobrança anterior segue sem conciliação local e deve ser tratada operacionalmente. O resultado bem-sucedido corresponde à OS adicional. O vínculo ao contrato definitivo da release permanece pendente na REQ-11-08.


## Vínculo ao candidato da entrega — 27/12/2026

Atualização local em Infraestrutura, branch `feature/req-11-09-vincular-contrato-entrega`. O lock ativo agora usa diretamente `contracts/release-candidate/openapi.json`, candidato `fase4-2026-12-27-rc1`, SHA-256 `be7485f70b19c6f82fe53223e6e23b970efccbb469a16b550e70caca6c2c0bd3`, introduzido em `7cc6961cda049f901e2be4d00905548561ceeed8` e integrado em `develop`. Versão, estado, mapa, manifesto, seis revisões/fontes e hashes são conferidos pelo validador antes de executar os scripts.

O arquivo `postman/contract-lock.hom-2026-12-22.json` preserva os bytes do lock anterior, e o snapshot histórico continua inalterado. O campo `hom_execution` identifica o aceite integrado anterior e sua revisão de evidência, com `candidate_deployment_validated: false`. Essa atualização não declara novos testes em Hom nem a implantação dos commits atuais.

Validações locais da vinculação:

- 15 testes de contrato/proveniência aprovados, incluindo rejeição de adulteração do OpenAPI, manifesto, fonte, mapa, lock/snapshot históricos, mudança de versão/revisão e atribuição indevida de aceite ao candidato.
- Coleção e environment aprovados no schema oficial v3: 61 requisições, 16 corpos e perfis compatíveis com as 43 operações do candidato.
- Suíte Newman completa: 61/61 requisições distintas, 129 asserções e nove falhas injetadas rejeitadas como esperado, somente mock em loopback. Dependências Python de `requirements.txt` e npm de `package-lock.json`.
- Lint nativo Postman CLI 1.102.0: 61 arquivos, zero erros e zero avisos.
- `operations/openapi_release.py verify` aprovado; contrato externo e suas fontes permanecem inalterados. Hash do snapshot e bytes do lock histórico conferidos contra os blobs anteriores no Git.

Os três critérios mantêm o aceite integrado já documentado, com a compatibilidade local e o vínculo ao candidato agora atualizados. A revisão/integração deste commit e a publicação da versão final da entrega são etapas distintas. Não houve push, PR, consulta de CI, deploy ou nova cobrança. Próxima tarefa executável: preparar o Swagger UI da **REQ-11-10**, para consulta com Try it out desabilitado; a preparação documental não exige AWS provisionada.


Resumo estruturado desta rodada: [req-11-09-vinculo-contrato.json](req-11-09-vinculo-contrato.json); logs locais em `artifacts/req-11-09-candidate/`. A instalação/auditoria das dependências existentes identificou **20 alertas npm (7 moderados, 12 altos e 1 crítico)** na árvore do runner Newman, declarado em `devDependencies`. O lockfile não foi alterado; os alertas não foram corrigidos nesta tarefa e a aprovação funcional dos testes não equivale à resolução deles. O relatório detalhado local é `npm-audit.json`; a atualização do runner requer manutenção específica. O aviso de depreciação `DEP0176` permanece.
