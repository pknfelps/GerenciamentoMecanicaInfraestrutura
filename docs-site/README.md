# Swagger UI da entrega

Referência estática de consulta para o candidato **fase4-2026-12-27-rc1**, com as 43 operações do [OpenAPI externo](../contracts/release-candidate/openapi.json). O site identifica o estado de candidato, conserva o contrato original e seu checksum e apresenta links para as seis revisões de origem e para a coleção Postman.

Publicado e conferido em 27/12/2026: [pknfelps.github.io/GerenciamentoMecanicaInfraestrutura](https://pknfelps.github.io/GerenciamentoMecanicaInfraestrutura/), candidato fase4-2026-12-27-rc1 com 43 operações e execução desabilitada. [Execução aprovada](https://github.com/pknfelps/GerenciamentoMecanicaInfraestrutura/actions/runs/52129374977). O vínculo nas notas da release final continua pendente.

## Modo de consulta

O Swagger UI 5.36.0 e seu CSS são copiados do pacote fixado no lockfile para o próprio site, com LICENSE e NOTICE. Não há CDN, validador externo ou dependência de disponibilidade da AWS. A página carrega somente o OpenAPI e os metadados locais. Links de navegação para GitHub são externos; não são necessários para renderizar a referência.

`supportedSubmitMethods: []` e `tryItOutEnabled: false` desabilitam a execução; `queryConfigEnabled: false` impede alterar essa configuração pela URL. O interceptor recusa requisições executadas pelo Swagger, a persistência de autorização fica desligada e os controles de autorização não são apresentados. O validador online fica desabilitado. A política CSP limita scripts e conexões à própria origem. Essas opções seguem a [configuração documentada do Swagger UI](https://swagger.io/docs/open-source-tools/swagger-ui/usage/configuration/).

Para exercer operações, use a [coleção Postman](../postman/README.md), com endpoint e sessão preenchidos localmente. A referência não coleta credenciais nem comprova a implantação dos commits do candidato em Hom.

## Build e testes locais

Pré-requisitos: Node.js 24.18.0 e npm; Python com as dependências do validador OpenAPI para conferir o pacote. Na raiz de Infraestrutura:

```powershell
& ./artifacts/openapi-release/venv/Scripts/python.exe -B operations/openapi_release.py verify
npm --prefix docs-site ci --ignore-scripts
npm --prefix docs-site test
npm --prefix docs-site run build
```

Prepare o ambiente Python conforme o [guia OpenAPI](../contracts/README.md). Em Linux, o caminho do executável é `bin/python`. A instalação ignora scripts de dependências, inclusive o postinstall de telemetria do Scarf; nenhum desses scripts é necessário para os arquivos estáticos ou os testes.

O build imprime o diretório novo em `artifacts/swagger-preview-*/site`; sirva esse diretório por HTTP para consultar a prévia:

```powershell
python -m http.server 8080 --bind 127.0.0.1 --directory <diretorio-impresso-pelo-build>
```

É possível indicar um destino novo: `node docs-site/build.cjs --output artifacts/minha-previa`. O build recusa um diretório já existente para não misturar arquivos de execuções diferentes. Ele confere o hash do manifesto/contrato e o vínculo do Postman antes de copiar os arquivos.

A suíte tem seis testes: preservação dos bytes e conteúdo publicado; rejeição de pacote/checksum divergente; proteção de destino existente; renderização das 43 operações pelo bundle real em jsdom; arquivos servidos por HTTP em loopback sob o subpath do repositório; e erros de carregamento/versão. O teste DOM abre todas as operações, confirma a ausência de controles de execução e autorização, rejeita configuração por query string e impede conexões externas. Não abre navegador e não testa layout visual ou compatibilidade de todos os navegadores. Docker não é necessário para esta suíte.

## Revisar e publicar

O [workflow swagger-docs](../.github/workflows/swagger-docs.yml) segue o [fluxo oficial de Pages](https://docs.github.com/en/pages/getting-started-with-github-pages/using-custom-workflows-with-github-pages), com Actions fixadas por commit:

1. Em PR para develop/main, valida formalmente o OpenAPI, instala as dependências do lockfile, executa a suíte e gera o site. Preserva `swagger-site-<sha>` como artefato de revisão, com retenção de 14 dias; não publica em PR.
2. No disparo manual, `publish: false` executa somente a preparação. A publicação exige `publish: true` e uma das branches **main** ou **develop**; outras branches não publicam.
3. Antes da primeira publicação, configure a fonte de Pages como **GitHub Actions** e o Environment `github-pages` para permitir a branch selecionada (main ou develop). O workflow não habilita Pages automaticamente nem altera regras do ambiente.
4. Em **Use workflow from**, selecione **main** ou **develop**, com `publish: true`. A branch selecionada precisa conter o workflow completo, o site e o pacote candidato. Enquanto main contiver somente a entrada mínima, selecione develop; essa entrada não é alterada por esta correção. O job de publicação depende do build aprovado e tem somente `pages: write` e `id-token: write`; não assume roles AWS.
5. Confira a URL emitida no resumo, a versão, as 43 operações e o modo de consulta. Complete o aceite público da REQ-11-10 somente após essa conferência.

O workflow mínimo precisa existir na branch padrão para aparecer no disparo manual. Essa versão em main não faz checkout, build ou publicação e não solicita permissões; apenas informa que é necessário selecionar develop e encerra com erro, seguindo o padrão de Deploy/Destroy do projeto. O GitHub executa a definição da branch selecionada. O workflow completo aceita main e develop; uma entrada mínima apenas orienta a seleção da branch que já contém a implementação. O nome do workflow, o input `publish`, seu tipo e seu padrão são preservados. Não há publicação automática em push nem workflow de deploy AWS nesta tarefa. A validação local não substitui a futura prova da URL pública.

## Link na release e preservação

O build gera `RELEASE-NOTES.md` junto ao site, com versão, estado de candidato, checksum, link para o Postman por SHA e a URL padrão prevista. Ao criar/atualizar a release, confira a URL efetivamente publicada e inclua esse trecho em suas notas. A página também oferece a lista de versões publicadas. Esta implementação não cria tag/release nem altera suas notas automaticamente.

Se a versão selecionada mudar, atualize primeiro o pacote OpenAPI e o lock Postman e repita os testes. O build recusa apresentar outro pacote como se fosse o candidato já avaliado. [Evidências da REQ-11-10](../docs/evidencias/req-11-10.md).

As duas branches publicam no mesmo site Pages: a última publicação bem-sucedida substitui a versão disponível. Elas não representam sites Hom/Prod separados. O grupo de concorrência de publicação é compartilhado e permanece sem cancelamento automático.
