# OpenAPI externo

O pacote [release-candidate](release-candidate/manifest.json) identifica o candidato **fase4-2026-12-27-rc1**. Seu [OpenAPI consolidado](release-candidate/openapi.json) contém as 43 operações do [mapa público](../config/public-routes.json), com autenticação explícita por operação, perfis em `x-allowed-roles` e origem em `x-source-component`/`x-source-commit`.

Este pacote é uma entrada verificável para o Swagger UI da REQ-11-10. A identificação de candidato não declara um novo deploy em Hom nem uma release final publicada. O servidor `https://gateway.invalid/hom` é um placeholder reservado, sem vínculo com um ambiente ativo. A página pública deverá operar somente para consulta; a execução pertence à coleção Postman, configurada localmente com o endpoint provisionado.

## Conteúdo e proveniência

- `manifest.json`: versão, estado, repositórios, commits completos, caminho de geração e SHA-256 de cada entrada e do mapa.
- `sources/<componente>/openapi.json` e sidecar: os bytes preservados dos seis documentos de origem.
- `public-routes.json`: cópia do mapa no commit de Infraestrutura indicado no manifesto.
- `openapi.json` e sidecar: documento consolidado reproduzível, com links para os commits das fontes.
- `hom-contract-compatibility.json`: comparação offline com a evidência preservada da rodada anterior de Hom, incluindo revisão, checksum e VersionId S3 históricos. Não registra uma nova consulta à AWS.

Auth provém de `contracts/openapi.json` do commit fixado de Serverless. Atendimento, Catálogo e Estoque, OS, Compositor e Pagamento foram regenerados com .NET SDK 10.0.402, `Release`, `OpenApiGenerateDocuments=true`, `OpenApiDocumentsDirectory=<saída>` e os projetos registrados em `sourcePath`. Os cinco checkouts não tinham alterações rastreadas na geração. As entradas de configuração foram as mesmas do export da CI: conexão descartável em `127.0.0.1:1`, issuer/audience `openapi-build`, chave JWT aleatória apenas no processo, Inbox/Outbox/Notifications desabilitados e metadata EC2 desabilitada. Nenhum segredo real ou endpoint AWS é necessário para a geração.

As seis fontes têm JSON idêntico ao das fontes da última conferência de Hom; diferenças de bytes por formatação têm checksums próprios. Isso demonstra compatibilidade documental, sem transferir a evidência de execução para os commits recém-integrados. O lock ativo do Postman aponta este candidato; o snapshot e o lock históricos permanecem preservados separadamente para rastrear o aceite anterior de Hom.

## Verificar e regenerar o consolidado

Na raiz do repositório, em Linux/macOS:

```sh
python3 -m venv artifacts/openapi-release/venv
artifacts/openapi-release/venv/bin/python -m pip install -r operations/requirements-openapi-release.txt
artifacts/openapi-release/venv/bin/python -B operations/openapi_release.py verify
```

No PowerShell, substitua `bin/python` por `Scripts/python.exe`; pode usar `python` para criar o ambiente virtual. O comando é offline depois de instalar as dependências e não baixa contratos ou acessa a AWS. `build` regenera o consolidado a partir das mesmas entradas; `verify` exige exatamente os bytes e o sidecar esperados. Para outro pacote, informe `--manifest <diretório>/manifest.json`.

O validador exige mapa atual igual ao mapa fixado, seis componentes exatos, repositórios esperados, SHAs completos, checksums, métodos/paths/security iguais ao mapa e OpenAPI 3.0 formalmente válido nas seis fontes e no resultado. Ele rejeita referências externas/quebradas, JSON com chaves duplicadas, perfis conflitantes, colisões de componentes e operationIds, rotas internas e overrides de servidor em operações. Schemas recebem prefixo por componente; o Bearer compartilhado deve ser idêntico. Parâmetros herdados de path são preservados por operação. Não há resolução de referências pela rede.

As verificações de regressão rodam com:

```sh
artifacts/openapi-release/venv/bin/python -B -m unittest discover -s operations -v
```

A suíte operacional completa também exige Docker iniciado, kubectl e OpenSSL nativo no PATH. Ela testa o Collector em containers e usa simulações locais para serviços externos. A CI instala o validador, confere o pacote e executa essa suíte.

## Atualizar as fontes para outra versão

Selecione os commits completos de todos os componentes e do mapa. Para os serviços, exporte novamente os contratos com os projetos/configuração acima; para Auth, obtenha os bytes do arquivo versionado. Em uma entrega implantada, os contratos imutáveis podem ser obtidos pelo fluxo existente de `operations/openapi_contract.py download-release`, usando o objeto de revisões efetivamente implantadas e a evidência do Gateway. Preserve os bytes, registre os novos hashes e revise o manifesto antes de executar `build` e `verify`. Não troque apenas o SHA de origem mantendo um contrato de outro commit.

O contrato avaliado já está vinculado ao [lock da coleção Postman](../postman/contract-lock.json). Para fechar a entrega, publique a documentação conforme a REQ-11-10 e revise o vínculo se a versão final selecionada mudar. Se a versão de entrega mudar, gere outro candidato e repita a conferência. A preparação deste pacote não publica Pages, tag, release ou PR.

O [site Swagger UI](../docs-site/README.md) está preparado para consulta estática desse candidato, com workflow manual de Pages. A página já foi publicada e conferida; o vínculo nas notas da release final continua pendente.
