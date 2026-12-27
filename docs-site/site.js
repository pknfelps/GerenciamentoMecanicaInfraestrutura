'use strict';
window.addEventListener('DOMContentLoaded', async () => {
  const status = document.querySelector('#status');
  try {
    const read = async name => {
      const response = await fetch(new URL(name, window.location.href), {credentials: 'omit'});
      if (!response.ok) throw new Error(`Não foi possível carregar ${name}.`);
      return response.json();
    };
    const [spec, metadata] = await Promise.all([read('./openapi.json'), read('./site.json')]);
    if (spec.info.version !== metadata.version || metadata.status !== 'candidate') throw new Error('Versão do contrato divergente.');
    document.querySelector('#version').textContent = metadata.version;
    document.querySelector('#operations').textContent = `${metadata.operations} operações públicas`;
    document.querySelector('#postman-link').href = metadata.postmanUrl;
    document.querySelector('#releases-link').href = metadata.releasesUrl;
    for (const source of metadata.sources) {
      const item = document.createElement('li'); const link = document.createElement('a');
      link.textContent = `${source.component} · ${source.revision.slice(0, 7)}`;
      link.href = `https://github.com/${source.repository}/commit/${source.revision}`;
      item.append(link); document.querySelector('#sources').append(item);
    }
    const readonly = () => ({components: {authorizeBtn: () => null, auths: () => null}});
    window.ui = SwaggerUIBundle({
      spec, dom_id: '#swagger-ui', deepLinking: true, filter: true, docExpansion: 'list',
      supportedSubmitMethods: [], tryItOutEnabled: false, queryConfigEnabled: false,
      validatorUrl: null, persistAuthorization: false, withCredentials: false,
      plugins: [readonly],
      requestInterceptor: () => { throw new Error('Referência somente para consulta. Execute pela coleção Postman.'); },
      onComplete: () => { status.textContent = 'Contrato carregado · somente consulta'; document.body.dataset.ready = 'true'; }
    });
  } catch (error) { status.textContent = `Falha ao carregar a referência: ${error.message}`; status.setAttribute('role', 'alert'); }
});
