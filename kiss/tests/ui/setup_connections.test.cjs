const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const page = fs.readFileSync(path.resolve(__dirname, '../../kiss_cli/web/setup.html'), 'utf8');
const script = page.slice(page.lastIndexOf('<script>') + 8, page.lastIndexOf('</script>'));
const flush = async () => { for (let i = 0; i < 30; i++) await Promise.resolve(); };
const response = (value, status = 200) => ({ ok: status === 200, status, json: async () => value });
const state = () => ({ name: 'Demo', software: { state: 'setup', can_run: false }, install_location: {}, job: null });
const providers = () => ({ providers: [{ name: 'api:demo', label: 'Demo AI', usable: true, models: ['demo'] }], default: 'api:demo' });
function deferred() {
  let resolve;
  const promise = new Promise(yes => { resolve = yes; });
  return { promise, resolve };
}
function harness({ zh = false, fetch } = {}) {
  const elements = new Map(), timers = [], requests = [];
  function $(selector) {
    if (!elements.has(selector)) elements.set(selector, {
      value: '', textContent: '', innerHTML: '', disabled: false, hidden: false, style: {},
      scrollTop: 0, scrollHeight: 1, classList: { toggle() {} }, setAttribute() {},
    });
    return elements.get(selector);
  }
  const language = { language: zh ? 'zh-CN' : 'en' };
  const context = vm.createContext({ console, URLSearchParams, TextDecoder,
    location: { search: '?model=Demo' }, window: { GeoForgeI18n: language }, GeoForgeI18n: language,
    document: { querySelector: $, querySelectorAll: () => [], body: { setAttribute() {} } },
    localStorage: { getItem: () => null }, matchMedia: () => ({ matches: false }),
    GeoForgeKIScope: { get: () => '', set() {}, url: value => value },
    setInterval: (callback, delay) => { timers.push({ callback, delay }); },
    fetch: async (url, options) => {
      requests.push({ url, method: options?.method || 'GET' });
      if (url === '/api/runtime/identity') return response({});
      return fetch(url, options);
    },
  });
  vm.runInContext(script, context);
  return { $, requests, timers, run: code => vm.runInContext(code, context),
    async tick(delay) { for (const timer of timers.filter(t => t.delay === delay)) timer.callback(); await flush(); } };
}

for (const zh of [false, true]) test(`initial connection failures are visible and recover without reloading (${zh ? 'zh' : 'en'})`, async () => {
  let offline = true;
  const h = harness({ zh, fetch: async url => {
    if (offline) throw new Error('fixture backend unavailable');
    return response(url === '/api/providers' ? providers() : state());
  } });
  await flush();
  assert.equal(h.run('STATE'), null);
  assert.equal(h.$('#start').disabled, true);
  assert.match(h.$('#jobnotice').textContent, zh ? /无法读取设置状态.*自动重试/ : /Cannot load setup status.*Retrying automatically/);
  assert.match(h.$('#providernotice').textContent, zh ? /无法检查 AI 连接/ : /Cannot check AI connections/);
  assert.match(h.$('#provider').innerHTML, zh ? /AI 连接检查失败/ : /Could not check AI connections/);
  assert.deepEqual(h.timers.map(t => t.delay).sort(), [1000, 1500, 5000]);
  offline = false;
  await h.tick(1500); await h.tick(5000);
  assert.equal(h.run('STATE.name'), 'Demo');
  assert.equal(h.$('#provider').value, 'api:demo');
  assert.equal(h.$('#start').disabled, false);
  assert.equal(h.$('#jobnotice').textContent, '');
  assert.equal(h.$('#providernotice').textContent, '');
  assert.ok(h.requests.every(request => request.method === 'GET'));
});

test('a pending provider check cannot prevent state polling and shares one request', async () => {
  const pending = deferred(); let stateReads = 0;
  const h = harness({ fetch: async url => {
    if (url === '/api/providers') return pending.promise;
    if (!stateReads++) throw new Error('fixture temporary status failure');
    return response(state());
  } });
  await flush();
  const repeated = h.run('loadProviders()');
  await h.tick(1500);
  assert.equal(stateReads, 2);
  assert.equal(h.run('STATE.name'), 'Demo');
  assert.equal(h.$('#start').disabled, true);
  assert.equal(h.requests.filter(r => r.url === '/api/providers').length, 1);
  pending.resolve(response(providers())); await repeated; await flush();
  assert.equal(h.$('#start').disabled, false);
});

test('a pending status read cannot prevent a failed provider check from recovering', async () => {
  const pending = deferred(); let providerReads = 0;
  const h = harness({ fetch: async url => {
    if (url !== '/api/providers') return pending.promise;
    if (!providerReads++) throw new Error('fixture temporary provider failure');
    return response(providers());
  } });
  await flush(); await h.tick(5000); await h.tick(1500);
  assert.equal(providerReads, 2);
  assert.equal(h.$('#provider').value, 'api:demo');
  assert.equal(h.$('#providernotice').textContent, '');
  assert.equal(h.$('#start').disabled, true);
  assert.equal(h.requests.filter(r => r.url.startsWith('/api/setup/')).length, 1);
  pending.resolve(response(state())); await flush();
  assert.equal(h.$('#start').disabled, false);
});

for (const [name, bad] of [
  ['HTTP failure', () => response(providers(), 503)],
  ['invalid JSON', () => ({ ok: true, json: async () => { throw new Error('fixture malformed JSON'); } })],
  ['invalid schema', () => response({ providers: [null] })],
]) test(`${name} preserves the previously loaded AI choice and retries`, async () => {
  let failed = false;
  const h = harness({ fetch: async url => url === '/api/providers' ? (failed ? bad() : response(providers())) : response(state()) });
  await flush();
  failed = true;
  assert.equal(await h.run('loadProviders()'), false);
  assert.equal(h.$('#provider').value, 'api:demo');
  assert.equal(h.run('PROVIDERS.length'), 1);
  assert.match(h.$('#providernotice').textContent, /Cannot check AI connections/);
  failed = false;
  await h.tick(5000);
  assert.equal(h.$('#providernotice').textContent, '');
  assert.equal(h.$('#provider').value, 'api:demo');
});

test('a successful empty provider list does not trigger endless error retries', async () => {
  const h = harness({ fetch: async url => response(url === '/api/providers' ? { providers: [] } : state()) });
  await flush(); await h.tick(5000); await h.tick(5000);
  assert.equal(h.requests.filter(r => r.url === '/api/providers').length, 1);
  assert.equal(h.$('#start').disabled, true);
  assert.equal(h.$('#providernotice').textContent, '');
});
