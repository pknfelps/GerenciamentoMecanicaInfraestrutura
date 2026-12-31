# REQ-08-12 — Roteiro de publicação pendente

Este arquivo prepara a revisão. Não autoriza criar tag/release, upload ou workflow. [Índice e checksums](req-08-12.json) · [Ciclo](req-08-12.md) · [Cobertura](req-06-08.md).

1. Integrar a documentação dos cinco repositórios. Registrar os SHAs finais selecionados dos sete repositórios e uma versão aprovada; os candidatos do índice são a base observada antes dos commits documentais. Não usar automaticamente a ponta da branch como target de tag.
2. Conferir o diff da seleção final: se somente documentação, registrar equivalência dos inputs já verificados; se código/testes/projetos/dependências mudarem, executar a validação local pertinente e atualizar a cobertura. Não reabrir os aceites remotos dispensados nem subir Hom.
3. Revisar os nove ZIPs locais e seus sidecars com os hashes do índice. O nome do candidato OpenAPI permanece histórico até existir uma decisão explícita sobre a versão; não alterar metadados de testes/deploy para fazer coincidir com tags.
4. Após autorização específica, criar tags/releases nos targets aprovados. Infraestrutura recebe o ZIP central + sidecar; Atendimento, OS, Catálogo e Pagamento recebem seu ZIP de entrega e seu ZIP de cobertura + os dois sidecars. OS inclui o Compositor nos seus anexos. Não há anexo novo de teste para Banco/Serverless: as revisões e workflows reais estão no relatório central.
5. Para cada release registrar URL real da tag/release e URLs reais dos downloads. Preencher `finalVersion`, `finalTagTargets`, `releaseUrl`/`downloadUrl` do índice e dos manifestos proprietários, com associação explícita arquivo→hash→repositório→target. Conferir download byte a byte, filename e hash, sem depender da retenção dos artefatos Actions originais.
6. Atualizar os READMEs para apontar à release proprietária e seus anexos, além do relatório central de Infraestrutura. Manter os links permanentes a CI/deploy/commit/digest. Conferir o Swagger/OpenAPI/Postman contra a seleção documental publicada, sem executar chamadas com efeito ou gerar cobrança.
7. Somente depois da publicação e da conferência das URLs reais, concluir os critérios de publicação da REQ-06-08 e REQ-08-12 e revisar os dependentes REQ-09-17/11-11/01-07 no Notion. REQ-12 continua posterior ao fechamento das anteriores.

## Corpo-base das releases

Infraestrutura: “Evidências do ciclo Hom: subida coordenada e prontidão, BDD integrado 2/2 com provedor simulado, rollout isolado de Pagamento e descarte concluído por continuidade administrativa/workflows proprietários, com recursos persistentes preservados. Inclui recibos originais e checksums, revisões efetivamente testadas/implantadas e dispensa explícita de novas provas remotas. Não representa novo deploy.”

Serviços: “Anexos de deploy/CI por commit e digest, BDD e vínculo ao relatório central, mais cobertura individual preservada e sua proveniência. SHA da tag pode diferir do testado e implantado por integração documental; ver manifestos. Pagamento conserva separadamente a CI do último deploy e a fonte do pacote de cobertura. Nenhuma nova execução remota acompanha esta publicação.”

Versão, targets e links definitivos ainda não foram escolhidos. Não publicar este texto com campos nulos como se fossem URLs existentes.
