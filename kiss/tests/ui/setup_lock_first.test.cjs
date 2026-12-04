// The Setup page offers a proven lock before any agent, and the agent only on explicit request.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const page = fs.readFileSync(path.resolve(__dirname, '../../kiss_cli/web/setup.html'), 'utf8');
const script = page.slice(page.lastIndexOf('<script>') + 8, page.lastIndexOf('</script>'));
const flush = async () => { for (let i = 0; i < 40; i++) await Promise.resolve(); };
const response = (value, status = 200) => ({ ok: status === 200, status, json: async () => value });
const providers = () => ({ providers: [{ name: 'api:demo', label: 'Demo AI', usable: true, models: ['demo'] }], default: 'api:demo' });
const lock = () => ({ present: true, usable: true, identity: 'Demo windows-x86_64 lock (proven, 2026-11-17)', status: 'proven',
  artifacts: 3, toolchain: 1, build_steps: 2, python_pins: 4, product_kind: 'file', verify: 'bytes', errors: [] });
const state = (extra = {}) => ({ name: 'Demo', software: { state: 'setup', can_run: false },
  install_location: { installation_mode: 'new', path: 'D:/work/demo' }, workdir: 'D:/work/demo', job: null,
  lock: lock(), ...extra });

function harness({ zh = false, fetch } = {}) {
  const elements = new Map(), posts = [], clicks = {};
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
    localStorage: { getItem: () => null }, matchMedia: () => ({ matches: false }), alert: () => {},
    GeoForgeKIScope: { get: () => '', set() {}, url: value => value },
    setInterval: () => {},
    fetch: async (url, options) => {
      if (options && options.method === 'POST') {
        posts.push({ url, body: JSON.parse(options.body) });
        return { ok: false, status: 503, json: async () => ({ error: 'fixture refused the start' }) };
      }
      if (url === '/api/runtime/identity') return response({});
      return fetch(url);
    },
  });
  vm.runInContext(script, context);
  return { $, posts, run: code => vm.runInContext(code, context) };
}

for (const zh of [false, true]) test(`a proven lock is offered first and starts without a provider (${zh ? 'zh' : 'en'})`, async () => {
  const h = harness({ zh, fetch: async url => response(url === '/api/providers' ? providers() : state()) });
  await flush();
  assert.equal(h.run('STATE.lock.usable'), true);
  assert.match(h.$('#start').textContent, zh ? /按已验证的锁定安装/ : /Install from the proven lock \(no agent\)/);
  assert.equal(h.$('#start').disabled, false);
  assert.match(h.$('#needbadge').textContent, zh ? /有已验证的锁定/ : /Proven lock available/);
  assert.match(h.$('#need').innerHTML, /3 pinned artifact|3 个固定产物/);
  assert.match(h.$('#need').innerHTML, zh ? /改用 Agent/ : /Use the agent instead/);
  await h.run('startAgent(false)');
  await flush();
  const start = h.posts.find(p => p.url === '/api/setup-agent');
  assert.ok(start, 'the lock route posts to the same setup endpoint');
  assert.equal(start.body.provider, '');
  assert.equal(start.body.agent_after_lock, undefined);
});

test('choosing the agent sends agent_after_lock and keeps the provider', async () => {
  const h = harness({ fetch: async url => response(url === '/api/providers' ? providers() : state()) });
  await flush();
  h.$('#agentinstead').onclick();
  assert.match(h.$('#start').textContent, /Start agent setup/);
  assert.match(h.$('#need').innerHTML, /Back to the lock/);
  assert.match(h.$('#need').innerHTML, /host's final check is unchanged/);
  await h.run('startAgent(false)');
  await flush();
  const start = h.posts.find(p => p.url === '/api/setup-agent');
  assert.equal(start.body.provider, 'api:demo');
  assert.equal(start.body.agent_after_lock, true);
  h.$('#agentinstead').onclick();
  assert.match(h.$('#start').textContent, /Install from the proven lock/);
});

test('an unusable lock is explained and never offered', async () => {
  const unusable = { ...lock(), usable: false, errors: ['the lock provides its own interpreter; Setup cannot rebind the workspace runtime yet'] };
  const h = harness({ fetch: async url => response(url === '/api/providers' ? providers() : state({ lock: unusable })) });
  await flush();
  // Stage 5: without a usable lock the only agent route is repair mode (the agent authors a lock).
  assert.match(h.$('#start').textContent, /Agent authors a lock \(repair mode\)/);
  assert.match(h.$('#need').innerHTML, /cannot be used yet.*own interpreter/);
  // Stage 8: the legacy "let the agent install directly" option is gone; the page says why.
  assert.doesNotMatch(h.$('#need').innerHTML, /id="lockauthor"/);
  assert.match(h.$('#need').innerHTML, /installs nothing without a lock/);
  assert.match(h.$('#needbadge').textContent, /No lock yet/);
  assert.doesNotMatch(h.$('#need').innerHTML, /Install from the proven lock/);
  await h.run('startAgent(false)');
  await flush();
  const start = h.posts.find(p => p.url === '/api/setup-agent');
  assert.equal(start.body.provider, 'api:demo');
  assert.equal(start.body.agent_after_lock, undefined);
  assert.equal(start.body.agent_mode, 'lock-author');
});

for (const zh of [false, true]) test(`a KI without any lock is unsupported until the agent authors one (${zh ? 'zh' : 'en'})`, async () => {
  const none = { present: false, usable: false, path: null, errors: [] };
  const software = { state: 'setup', can_run: false, label: 'No installation lock for Windows',
    lock_coverage: { covered: false, platform: 'windows', label: 'No installation lock for Windows' } };
  const h = harness({ zh, fetch: async url => response(url === '/api/providers' ? providers() : state({ lock: none, software })) });
  await flush();
  // The badge shows the host's label; the page translator (not loaded in this harness) renders it in Chinese.
  assert.match(h.$('#statusbadge').textContent, /No installation lock for Windows/);
  assert.match(h.$('#start').textContent, zh ? /让 Agent 撰写锁定/ : /Agent authors a lock \(repair mode\)/);
  assert.match(h.$('#needbadge').textContent, zh ? /尚无锁定/ : /No lock yet/);
  assert.match(h.$('#need').innerHTML, zh ? /没有锁定就不会安装任何东西/ : /installs nothing without a lock/);
  assert.doesNotMatch(h.$('#need').innerHTML, /continue working autonomously/);
  await h.run('startAgent(false)');
  await flush();
  const start = h.posts.find(p => p.url === '/api/setup-agent');
  assert.equal(start.body.agent_mode, 'lock-author');
  assert.equal(start.body.agent_after_lock, undefined);
});

test('a usable lock never sends repair mode', async () => {
  const h = harness({ fetch: async url => response(url === '/api/providers' ? providers() : state()) });
  await flush();
  await h.run('startAgent(false)');
  await flush();
  const start = h.posts.find(p => p.url === '/api/setup-agent');
  assert.equal(start.body.provider, '');
  assert.equal(start.body.agent_mode, undefined);
});

test('an installed KI shows no lock offer', async () => {
  const h = harness({ fetch: async url => response(url === '/api/providers' ? providers()
    : state({ software: { state: 'verified', can_run: true, label: 'Installed' } })) });
  await flush();
  assert.equal(h.$('#start').textContent, 'Re-check with agent');
  assert.doesNotMatch(h.$('#need').innerHTML, /proven lock/i);
});
