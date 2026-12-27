'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const http = require('node:http');
const crypto = require('node:crypto');
const { spawnSync } = require('node:child_process');
const newman = require('newman');
const root = path.resolve(__dirname, '..');
const output = path.resolve(root, '../artifacts/postman');
const lockTests = spawnSync(process.env.POSTMAN_PYTHON || 'python', ['-B', '-m', 'unittest', 'discover',
  '-s', path.join(root, 'tests'), '-p', 'test_*.py', '-v'], { encoding: 'utf8', windowsHide: true });
if (lockTests.status !== 0) throw new Error(lockTests.stdout + lockTests.stderr);
process.stdout.write(lockTests.stdout); process.stderr.write(lockTests.stderr);
const args = [path.join(root, 'validate.py')];
if (process.env.POSTMAN_SCHEMA) args.push('--schema', process.env.POSTMAN_SCHEMA);
const validation = spawnSync(process.env.POSTMAN_PYTHON || 'python', args, { encoding: 'utf8', windowsHide: true });
if (validation.status !== 0) throw new Error(validation.stdout + validation.stderr);
const collection = JSON.parse(fs.readFileSync(path.join(output, 'collection.newman.json')));
const template = JSON.parse(fs.readFileSync(path.join(output, 'environment.template.json')));
const IDS = { customer: '11111111-1111-4111-8111-111111111111', vehicle: '22222222-2222-4222-8222-222222222222',
  service: '33333333-3333-4333-8333-333333333333', material: '44444444-4444-4444-8444-444444444444' };
const jwt = role => ['eyJhbGciOiJIUzI1NiJ9', Buffer.from(JSON.stringify({ sub: IDS.customer, role })).toString('base64url'), 'c3ludGhldGlj'].join('.');
const TOKENS = { mechanic: jwt('Mechanic'), customer: jwt('Customer') };
const clone = data => JSON.parse(JSON.stringify(data));
function environment(gateway, overrides = {}) {
  const values = Object.fromEntries(template.values.map(item => [item.key, item.value]));
  Object.assign(values, { gateway_url: gateway, mechanic_password: 'synthetic', mechanic_token: TOKENS.mechanic,
    customer_token: TOKENS.customer, customer_document: '662.119.730-63', vehicle_plate: 'CVC2025', service_description: 'Servico',
    material_name: 'Material', material_brand: 'Teste', customer_id: IDS.customer, vehicle_id: IDS.vehicle,
    service_id: IDS.service, material_id: IDS.material, poll_interval_ms: '5', poll_timeout_ms: '400', payment_timeout_ms: '400' }, overrides);
  return { name: 'Somente loopback - dados sinteticos', values: Object.entries(values).map(([key, value]) => ({ key, value })) };
}
function select(index, itemIndexes) {
  const selected = clone(collection);
  selected.item = [selected.item[index]];
  if (itemIndexes) selected.item[0].item = itemIndexes.map(i => selected.item[0].item[i]);
  return selected;
}
function flatten(item) { return item.request ? [item] : (item.item || []).flatMap(flatten); }
function execute(selected, env) {
  return new Promise((resolve, reject) => newman.run({ collection: selected, environment: env, reporters: [],
    timeoutRequest: 2000, timeoutScript: 5000, timeout: 20000 }, (error, summary) => error ? reject(error) : resolve(summary)));
}
function mock(fault = '') {
  const state = { orders: new Map(), amount: 10, reserved: 0, calls: [], decisions: 0, deliveries: 0 };
  const server = http.createServer(async (req, res) => {
    try {
      const url = new URL(req.url, 'http://127.0.0.1');
      assert.ok(url.pathname.startsWith('/hom/'), 'Stage /hom deve ser preservado.');
      const endpoint = decodeURIComponent(url.pathname.slice(4));
      let body = '';
      for await (const part of req) body += part;
      const data = body ? JSON.parse(body) : null;
      state.calls.push({ method: req.method, path: endpoint });
      const send = (status, payload, extra = {}) => {
        res.writeHead(status, { 'Content-Type': 'application/json', ...extra });
        res.end(payload === undefined ? '' : JSON.stringify(payload));
      };
      if (endpoint === '/Authentication') {
        assert.deepEqual(Object.keys(data).sort(), ['name', 'password', 'role']);
        return send(200, TOKENS.mechanic);
      }
      if (endpoint === '/customers/auth/request-code') return send(202, { challengeId: '55555555-5555-4555-8555-555555555555' });
      if (endpoint === '/customers/auth/verify-code') return send(fault === 'bad-code' ? 401 : 200, fault === 'bad-code' ? {} : TOKENS.customer);
      const expectedRole = endpoint.includes('/payment-details') || endpoint.includes('/quotes/') || endpoint.endsWith('/status') ? 'customer' : 'mechanic';
      assert.equal(req.headers.authorization, 'Bearer ' + TOKENS[expectedRole], 'Perfil da operação');
      if (endpoint === '/Customers') return send(200, [{ id: IDS.customer, document: '662.119.730-63', status: 'Active' }]);
      if (endpoint === '/Vehicles') return send(200, [{ id: IDS.vehicle, customerDocument: '662.119.730-63', licensePlate: 'CVC2025' }]);
      if (endpoint === '/Catalog') return send(200, [{ id: IDS.service, hours: 1, pricePerHour: 120, description: 'Servico' }]);
      if (endpoint === '/Stock') return send(200, [{ id: IDS.material, price: 30, amount: state.amount, reservedAmount: state.reserved, name: 'Material', brand: 'Teste' }]);
      if (endpoint === '/Orders' && req.method === 'POST') {
        assert.deepEqual(data, { customerId: IDS.customer, vehicleId: IDS.vehicle });
        const id = crypto.randomUUID();
        state.orders.set(id, { id, status: 'Received', serviceQuantity: 0, materialQuantity: 0, version: 0,
          quote: null, charge: null, payment: null, reservation: null, pending: null, statusReads: 0, financialReads: 0 });
        return send(201, { id }, { Location: fault === 'wrong-location' ? `/Orders/${id}/status` : `Orders/${id}/status` });
      }
      const match = endpoint.match(/^\/Orders\/([^/]+)\/(.+)$/);
      assert.ok(match, 'Rota pública reconhecida: ' + endpoint);
      const order = state.orders.get(match[1]);
      assert.ok(order, 'A OS pertence ao roteiro.');
      const action = match[2];
      const pending = status => { order.pending = status; order.statusReads = 0; };
      const chargeAmount = () => 120 * order.serviceQuantity + 30 * order.materialQuantity;
      if (action === 'diagnosis/start') { assert.equal(order.status, 'Received'); order.status = 'InDiagnosis'; return send(204); }
      if (action === 'services' || action === 'materials') {
        assert.equal(order.status, 'InDiagnosis');
        assert.deepEqual(Object.keys(data).sort(), ['id', 'value']);
        assert.equal(data.id, action === 'services' ? IDS.service : IDS.material);
        assert.ok(Number.isInteger(data.value) && data.value > 0);
        order[action === 'services' ? 'serviceQuantity' : 'materialQuantity'] += data.value;
        return send(200);
      }
      if (action === 'diagnosis/complete') {
        assert.equal(order.status, 'InDiagnosis');
        if (!order.reservation) { state.amount -= order.materialQuantity; state.reserved += order.materialQuantity; }
        order.version++; order.reservation = 'LOCKED'; order.status = 'WaitingForQuote'; pending('WaitingForApproval');
        order.quote = { version: order.version, status: 'AWAITING_DECISION', total: chargeAmount(), currency: 'BRL', decision: null,
          issued_at: new Date().toISOString(), items: [
            { type: 'SERVICE', description: 'Servico', quantity: order.serviceQuantity, unit_price: 120, subtotal: 120 * order.serviceQuantity },
            { type: 'MATERIAL', description: 'Material', quantity: order.materialQuantity, unit_price: 30, subtotal: 30 * order.materialQuantity }] };
        return send(202, { order_id: order.id, status: 'WaitingForQuote' });
      }
      if (action === 'status') {
        if (order.pending && fault !== 'status-timeout' && ++order.statusReads >= 2) { order.status = order.pending; order.pending = null; }
        return send(200, { id: fault === 'wrong-order' ? IDS.customer : order.id, status: order.status });
      }
      if (action.startsWith('quotes/')) {
        const [, rawVersion, command] = action.split('/');
        assert.equal(Number(rawVersion), order.version); assert.equal(order.status, 'WaitingForApproval');
        assert.equal(order.quote.status, 'AWAITING_DECISION'); state.decisions++;
        if (command === 'request-changes') {
          assert.equal(req.method, 'POST'); assert.equal(typeof data.comment, 'string');
          order.quote.status = 'CHANGES_REQUESTED'; order.reservation = 'EDITABLE'; pending('InDiagnosis');
        } else {
          assert.equal(req.method, 'PATCH'); assert.deepEqual(Object.keys(data), ['approved']); assert.equal(typeof data.approved, 'boolean');
          order.quote.status = data.approved ? 'APPROVED' : 'REJECTED';
          if (data.approved) pending('WaitingForExecution');
          else { order.reservation = 'RELEASED'; state.amount += order.materialQuantity; state.reserved -= order.materialQuantity; pending('Finished'); }
        }
        return send(200, { order_id: order.id, quote_version: order.version, status: order.quote.status, decided_at: new Date().toISOString() });
      }
      if (action === 'execution/start') { assert.equal(order.status, 'WaitingForExecution'); order.status = 'InExecution'; return send(204); }
      if (action === 'execution/complete') {
        assert.equal(order.status, 'InExecution'); order.status = 'WaitingForPayment'; order.reservation = 'COMPLETED'; state.reserved -= order.materialQuantity;
        order.charge = { charge_id: crypto.randomUUID(), quote_version: order.version, status: 'CREATING', amount: chargeAmount(), currency: 'BRL',
          expires_at: new Date(Date.now() + 300000).toISOString() };
        return send(204);
      }
      if (action === 'payment-details') {
        const result = { order_id: order.id, quote: clone(order.quote), charge: clone(order.charge), payment: clone(order.payment) };
        if (fault === 'wrong-total' && result.quote) result.quote.total += 1;
        if (fault === 'stale-revision' && result.quote?.version > 1) result.quote.version = 1;
        if (order.charge?.status === 'CREATING') order.charge.status = 'PENDING';
        else if (order.charge?.status === 'PENDING') {
          result.payment_instructions = { qr_data: 'synthetic-local-qr-data' };
          if (++order.financialReads >= 2 && fault !== 'payment-timeout') {
            order.charge.status = 'PAID'; order.payment = { status: 'APPROVED', confirmed_at: new Date().toISOString(), method: 'pix' }; pending('WaitingForDelivery');
          }
        }
        return send(200, result, { 'Cache-Control': 'no-store' });
      }
      if (action === 'delivery') { assert.equal(order.status, 'WaitingForDelivery'); assert.equal(order.charge?.status, 'PAID'); order.status = 'Delivered'; state.deliveries++; return send(204); }
      if (action === 'details') {
        const issues = [];
        if (!order.charge) issues.push({ code: 'NOT_GENERATED', path: 'payment_details.charge' });
        if (!order.payment) issues.push({ code: 'NOT_GENERATED', path: 'payment_details.payment' });
        if (order.quote?.status === 'CHANGES_REQUESTED') issues.push({ code: 'NOT_GENERATED', path: 'payment_details.next_quote' });
        if (fault === 'unexpected-issue') issues.push({ code: 'DATA_MISSING', path: 'customer' });
        if (fault === 'partial') issues.push({ code: 'DEPENDENCY_UNAVAILABLE', path: 'reservation' });
        return send(200, { order: { order_id: order.id, status: order.status }, partial: fault === 'partial',
          issues,
          reservation: { status: order.reservation, services: [{ service_id: IDS.service, quantity: order.serviceQuantity }],
            materials: [{ material_id: IDS.material, quantity: order.materialQuantity }] }, payment_details: { quote: order.quote, charge: order.charge, payment: order.payment } });
      }
      throw new Error('Operação não esperada: ' + req.method + ' ' + endpoint);
    } catch (error) {
      state.error = error.message;
      res.writeHead(500, { 'Content-Type': 'application/json' }); res.end(JSON.stringify({ error: 'Falha no contrato do mock local.' }));
    }
  });
  return { state, server };
}

(async () => {
  const { state, server } = mock();
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const gateway = `http://127.0.0.1:${server.address().port}/hom`;
  const report = { target: 'loopback-mock-only', scenarios: [], negative_cases: [], canonical_requests: 61, unique_requests_executed: 0, assertions: 0 };
  const executed = new Set();
  const passed = summary => {
    assert.equal(summary.run.failures.length, 0, JSON.stringify(summary.run.failures.map(f => ({ source: f.source.name, error: f.error.message }))));
    for (const execution of summary.run.executions) executed.add(execution.item.id);
    report.assertions += summary.run.stats.assertions.total;
    return summary.environment.toJSON();
  };
  try {
    let env = passed(await execute(select(0, [0, 1]), environment(gateway)));
    const code = env.values.find(v => v.key === 'customer_code'); if (code) code.value = '12345678'; else env.values.push({ key: 'customer_code', value: '12345678' });
    env = passed(await execute(select(0, [2, 3, 4, 5, 6]), env));
    for (let index = 1; index <= 3; index++) {
      const summary = await execute(select(index), env); env = passed(summary);
      report.scenarios.push({ name: collection.item[index].name, requests: summary.run.stats.requests.total, assertions: summary.run.stats.assertions.total, result: 'passed' });
    }
    assert.equal(state.orders.size, 3); assert.deepEqual([...state.orders.values()].map(o => o.status), ['Delivered', 'Finished', 'WaitingForApproval']);
    assert.equal(state.amount, 6); assert.equal(state.reserved, 2); assert.equal(state.deliveries, 1);
    assert.equal(state.error, undefined);
    report.unique_requests_executed = executed.size;
    assert.equal(executed.size, flatten(collection).length);
  } finally { await new Promise(resolve => server.close(resolve)); }
  for (const [fault, folderIndex] of [['wrong-total', 1], ['wrong-order', 1], ['wrong-location', 1], ['status-timeout', 1], ['payment-timeout', 1], ['stale-revision', 3], ['partial', 2], ['unexpected-issue', 2], ['bad-code', 0]]) {
    const context = mock(fault);
    await new Promise(resolve => context.server.listen(0, '127.0.0.1', resolve));
    try {
      const target = `http://127.0.0.1:${context.server.address().port}/hom`;
      const env = environment(target, { poll_timeout_ms: '80', payment_timeout_ms: '80', customer_code: '12345678', customer_challenge_id: '55555555-5555-4555-8555-555555555555' });
      const selected = fault === 'bad-code' ? select(0, [2]) : select(folderIndex);
      const summary = await execute(selected, env);
      assert.ok(summary.run.failures.length > 0, `A coleção deveria recusar ${fault}.`);
      assert.equal(context.state.deliveries, 0, 'Não entregar diante de falha.');
      if (['wrong-total', 'wrong-order', 'status-timeout'].includes(fault)) assert.equal(context.state.decisions, 0);
      if (['status-timeout', 'payment-timeout'].includes(fault)) {
        assert.equal(context.state.calls.filter(call => call.method === 'POST' && call.path === '/Orders').length, 1);
        assert.equal(context.state.calls.filter(call => call.path.endsWith('/diagnosis/complete')).length, 1);
      }
      if (fault === 'bad-code') {
        const values = Object.fromEntries(summary.environment.toJSON().values.map(v => [v.key, v.value]));
        assert.ok(!values.customer_token && !values.customer_code, 'Falha de OTP limpa token/codigo.');
      }
      report.negative_cases.push({ fault, result: 'expected-rejection-confirmed' });
    } finally { await new Promise(resolve => context.server.close(resolve)); }
  }
  report.result = 'passed';
  fs.writeFileSync(path.join(output, 'scripts-verification.json'), JSON.stringify(report, null, 2));
  console.log(JSON.stringify(report));
})().catch(error => { console.error(error.stack); process.exitCode = 1; });
