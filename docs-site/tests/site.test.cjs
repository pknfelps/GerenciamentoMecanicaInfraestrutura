'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const http = require('node:http');
const {JSDOM, VirtualConsole, requestInterceptor} = require('jsdom');
const {build} = require('../build.cjs');
const root = path.resolve(__dirname, '../..');
const artifacts = path.join(root, 'artifacts'); fs.mkdirSync(artifacts, {recursive: true});
const folder = () => fs.mkdtempSync(path.join(artifacts, 'swagger-test-'));
const source = path.join(root, 'contracts/release-candidate');
const hash = raw => crypto.createHash('sha256').update(raw).digest('hex');
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
async function waitFor(condition) { const end = Date.now() + 15000; while (!condition()) { if (Date.now() > end) throw Error('DOM did not become ready'); await sleep(30); } }

test('build preserves exact public contract bytes and includes only static site artifacts', () => {
  const output = path.join(folder(), 'site'); const metadata = build(output);
  assert.equal(metadata.operations, 43); assert.equal(metadata.sources.length, 6);
  assert.equal(hash(fs.readFileSync(path.join(output, 'openapi.json'))), metadata.sha256);
  assert.deepEqual(fs.readFileSync(path.join(output, 'openapi.json')), fs.readFileSync(path.join(source, 'openapi.json')));
  assert.deepEqual(fs.readdirSync(output).sort(), ['.nojekyll', 'RELEASE-NOTES.md', 'assets', 'index.html', 'manifest.json', 'openapi.json', 'openapi.json.sha256', 'site.css', 'site.js', 'site.json'].sort());
  assert.deepEqual(fs.readdirSync(path.join(output, 'assets')).sort(), ['LICENSE', 'NOTICE', 'swagger-ui-bundle.js', 'swagger-ui.css'].sort());
});

test('build rejects changed source bytes, wrong manifest and checksum', () => {
  for (const name of ['openapi.json', 'manifest.json', 'openapi.json.sha256']) {
    const temporary = folder(); const input = path.join(temporary, 'package'); fs.cpSync(source, input, {recursive: true});
    const file = path.join(input, name); fs.appendFileSync(file, name.endsWith('.json') ? '\n ' : 'tampered');
    assert.throws(() => build(path.join(temporary, 'site'), input), /diferente|divergente/);
    assert.equal(fs.existsSync(path.join(temporary, 'site')), false);
  }
});

test('build never mixes files with an existing output directory', () => {
  const output = folder(); fs.writeFileSync(path.join(output, 'unrelated.txt'), 'keep');
  assert.throws(() => build(output), /EEXIST/);
  assert.equal(fs.readFileSync(path.join(output, 'unrelated.txt'), 'utf8'), 'keep');
});

test('real Swagger bundle renders all operations in DOM with no remote requests or execution controls', async () => {
  const output = path.join(folder(), 'site'); build(output);
  const base = 'https://docs.example.invalid/GerenciamentoMecanicaInfraestrutura/';
  const requests = []; const errors = []; const console = new VirtualConsole();
  console.on('jsdomError', error => { if (error.type !== 'css-parsing') errors.push(error.message); });
  console.on('error', (...args) => errors.push(args.join(' ')));
  const serve = url => {
    requests.push(String(url)); const target = new URL(url);
    assert.equal(target.origin, new URL(base).origin, 'No remote origin allowed');
    assert.ok(target.pathname.startsWith(new URL(base).pathname));
    const relative = target.pathname.slice(new URL(base).pathname.length);
    const file = path.resolve(output, relative || 'index.html'); assert.ok(file.startsWith(output + path.sep));
    return new Response(fs.readFileSync(file), {headers: {'Content-Type': file.endsWith('.js') ? 'text/javascript' : file.endsWith('.css') ? 'text/css' : 'application/json'}});
  };
  const dom = new JSDOM(fs.readFileSync(path.join(output, 'index.html')), {
    url: base + '?url=https://attacker.invalid/openapi.json&tryItOutEnabled=true&supportedSubmitMethods=get',
    runScripts: 'dangerously', pretendToBeVisual: true, virtualConsole: console,
    resources: {interceptors: [requestInterceptor(request => serve(request.url))]},
    beforeParse(window) {
      for (const name of ['TextEncoder', 'TextDecoder', 'Request', 'Response', 'Headers', 'structuredClone']) window[name] = globalThis[name];
      window.fetch = async url => serve(new URL(url, window.location.href).href);
      window.matchMedia = () => ({matches: false, addListener() {}, removeListener() {}});
      window.scrollTo = () => {}; // jsdom has no visual viewport; all operation DOM remains tested.
    }
  });
  try {
    await waitFor(() => dom.window.document.body.dataset.ready === 'true' || dom.window.document.querySelector('[role=alert]'));
    assert.equal(dom.window.document.querySelector('[role=alert]'), null);
    await waitFor(() => dom.window.document.querySelectorAll('.opblock').length === 43);
    assert.equal(dom.window.document.querySelector('#version').textContent, 'fase4-2026-12-27-rc1');
    assert.equal(dom.window.document.querySelectorAll('#sources a').length, 6);
    const config = dom.window.ui.getConfigs();
    assert.equal(config.tryItOutEnabled, false); assert.equal(config.queryConfigEnabled, false);
    assert.equal(config.supportedSubmitMethods.length, 0); assert.equal(config.validatorUrl, null);
    assert.equal(config.persistAuthorization, false);
    assert.throws(() => config.requestInterceptor({url: 'https://gateway.invalid/hom/Orders'}), /somente para consulta/);
    for (const button of dom.window.document.querySelectorAll('.opblock-summary-control')) button.click();
    await sleep(100);
    assert.equal(dom.window.document.querySelectorAll('.try-out, .execute, .authorize').length, 0);
    assert.ok(requests.length >= 6); assert.equal(requests.some(url => /attacker|gateway\.invalid|amazonaws|validator\.swagger/.test(url)), false);
    assert.deepEqual(errors, []);
  } finally { dom.window.close(); }
});

test('built files are served successfully over loopback HTTP under the Pages repository subpath', async () => {
  const output = path.join(folder(), 'site'); build(output);
  const prefix = '/GerenciamentoMecanicaInfraestrutura/';
  const server = http.createServer((request, response) => {
    const url = new URL(request.url, 'http://127.0.0.1');
    const relative = url.pathname.startsWith(prefix) ? url.pathname.slice(prefix.length) || 'index.html' : null;
    const file = relative && path.resolve(output, relative);
    if (!file || !file.startsWith(output + path.sep) || !fs.existsSync(file)) { response.writeHead(404); response.end(); return; }
    response.end(fs.readFileSync(file));
  });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  try {
    for (const file of ['', 'openapi.json', 'openapi.json.sha256', 'manifest.json', 'site.json', 'site.js', 'site.css',
      'assets/swagger-ui-bundle.js', 'assets/swagger-ui.css', 'assets/LICENSE', 'assets/NOTICE', 'RELEASE-NOTES.md']) {
      const response = await fetch(`http://127.0.0.1:${server.address().port}${prefix}${file}`);
      assert.equal(response.status, 200, file); assert.ok((await response.arrayBuffer()).byteLength > 0, file);
    }
  } finally { await new Promise(resolve => server.close(resolve)); }
});

test('missing metadata or a mismatched version shows a clear error without starting Swagger', async () => {
  for (const fault of ['missing', 'wrong-version']) {
    const dom = new JSDOM('<p id="status" role="status"></p>', {url: 'https://docs.example.invalid/repository/', runScripts: 'outside-only'});
    dom.window.fetch = async url => fault === 'missing' ? new Response('', {status: 503}) : new Response(JSON.stringify(
      String(url).endsWith('site.json') ? {version: 'wrong', status: 'candidate'} : {info: {version: 'expected'}}));
    let started = false; dom.window.SwaggerUIBundle = () => { started = true; };
    try {
      dom.window.eval(fs.readFileSync(path.join(root, 'docs-site/site.js'), 'utf8'));
      await waitFor(() => dom.window.document.querySelector('[role=alert]'));
      assert.match(dom.window.document.querySelector('#status').textContent, /Falha ao carregar a referência/);
      assert.equal(started, false);
    } finally { dom.window.close(); }
  }
});
