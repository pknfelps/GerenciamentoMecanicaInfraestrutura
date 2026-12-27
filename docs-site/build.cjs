'use strict';
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const {execFileSync} = require('node:child_process');
const root = path.resolve(__dirname, '..');
const source = path.join(root, 'contracts/release-candidate');
const hash = raw => crypto.createHash('sha256').update(raw).digest('hex');
function build(output, packageDirectory = source) {
  const manifestRaw = fs.readFileSync(path.join(packageDirectory, 'manifest.json'));
  const manifest = JSON.parse(manifestRaw);
  const apiRaw = fs.readFileSync(path.join(packageDirectory, 'openapi.json'));
  const api = JSON.parse(apiRaw);
  const lock = JSON.parse(fs.readFileSync(path.join(root, 'postman/contract-lock.json')));
  if (hash(manifestRaw) !== lock.release.manifest_sha256 || hash(apiRaw) !== lock.contract.sha256 ||
      api.info.version !== manifest.version || manifest.version !== lock.release.version ||
      manifest.status !== 'candidate' || api['x-release-status'] !== manifest.status) {
    throw new Error('Pacote OpenAPI diferente do candidato avaliado no Postman.');
  }
  if (fs.readFileSync(path.join(packageDirectory, 'openapi.json.sha256'), 'utf8').trim() !== `${hash(apiRaw)}  openapi.json`) {
    throw new Error('Checksum do consolidado divergente.');
  }
  // A fresh output avoids publishing leftovers from another build.
  fs.mkdirSync(output);
  const assets = path.join(output, 'assets'); fs.mkdirSync(assets);
  const dist = path.dirname(require.resolve('swagger-ui-dist/package.json'));
  for (const name of ['swagger-ui-bundle.js', 'swagger-ui.css', 'LICENSE', 'NOTICE']) {
    fs.copyFileSync(path.join(dist, name), path.join(assets, name));
  }
  for (const name of ['index.html', 'site.css', 'site.js']) fs.copyFileSync(path.join(__dirname, name), path.join(output, name));
  for (const name of ['openapi.json', 'openapi.json.sha256', 'manifest.json']) fs.copyFileSync(path.join(packageDirectory, name), path.join(output, name));
  const operations = Object.values(api.paths).reduce((total, item) => total + Object.keys(item).filter(m => /^(get|post|put|patch|delete|head|options|trace)$/.test(m)).length, 0);
  const documentationRevision = process.env.GITHUB_SHA || execFileSync('git', ['rev-parse', 'HEAD'], {cwd: root, encoding: 'utf8'}).trim();
  const metadata = {version: manifest.version, status: manifest.status, operations, sha256: hash(apiRaw),
    packageRevision: lock.release.revision,
    sourceRevision: /^[0-9a-f]{40}$/.test(process.env.GITHUB_SHA || '') ? process.env.GITHUB_SHA : null,
    sources: Object.entries(manifest.sources).map(([component, value]) => ({component, repository: value.repository, revision: value.revision})),
    postmanUrl: `https://github.com/pknfelps/GerenciamentoMecanicaInfraestrutura/tree/${documentationRevision}/postman`,
    releasesUrl: 'https://github.com/pknfelps/GerenciamentoMecanicaInfraestrutura/releases'};
  fs.writeFileSync(path.join(output, 'site.json'), JSON.stringify(metadata, null, 2) + '\n');
  fs.writeFileSync(path.join(output, '.nojekyll'), '');
  fs.writeFileSync(path.join(output, 'RELEASE-NOTES.md'), `# Referência da API — ${metadata.version}\n\nEstado: candidato; sem declaração de implantação ou aceite dos commits atuais.\n\nSwagger (conferir a URL produzida pelo workflow antes de publicar estas notas): https://pknfelps.github.io/GerenciamentoMecanicaInfraestrutura/\n\nOpenAPI SHA-256: ${metadata.sha256}\n\nPostman: ${metadata.postmanUrl}\n\nA consulta do Swagger independe da AWS e a execução de operações está desabilitada.\n`);
  return metadata;
}
if (require.main === module) {
  const artifacts = path.join(root, 'artifacts'); fs.mkdirSync(artifacts, {recursive: true});
  let output;
  if (process.argv[2] === '--output' && process.argv.length === 4) output = path.resolve(process.argv[3]);
  else if (process.argv.length === 2) {
    const parent = fs.mkdtempSync(path.join(artifacts, 'swagger-preview-')); output = path.join(parent, 'site');
  } else throw new Error('Uso: node docs-site/build.cjs [--output <diretório novo>]');
  console.log(JSON.stringify({directory: output, ...build(output)}));
}
module.exports = {build};
