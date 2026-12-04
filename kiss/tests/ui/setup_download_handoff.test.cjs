const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

// Execute the complete shipped page script. All requests are local fixtures:
// no server, agent, download, installation, or scientific run is started.
const page = fs.readFileSync(path.resolve(__dirname, '../../kiss_cli/web/setup.html'), 'utf8');
const script = page.slice(page.lastIndexOf('<script>') + 8, page.lastIndexOf('</script>'));
const flush = async () => { for (let i = 0; i < 50; i++) await Promise.resolve(); };
const clone = value => JSON.parse(JSON.stringify(value));
const response = (value, status = 200) => ({ ok: status >= 200 && status < 300, status, json: async () => clone(value) });
const providers = { providers: [{ name: 'api:fixture', label: 'Fixture AI', usable: true, models: ['fixture-model'] }], default: 'api:fixture' };
const waiting = () => ({
  name: 'Fixture model', workdir: 'D:/fixture/model', library_scope: 'fixture-ki',
  software: { state: 'setup', can_run: false },
  install_location: { path: 'D:/fixture/model', installation_mode: 'new' },
  job: { id: 'setup-job-1', state: 'waiting_for_user', provider: 'api:fixture' },
  request: { id: 'download-1', created_at: 123, kind: 'download', status: 'waiting',
    title: 'Provide the official model release', message: 'Download the release after completing the official registration.',
    url: 'https://example.test/official-release', expected_path: 'D:/fixture/model/user-files', request_sha256: 'waiting-sha' },
});
function deferred() { let resolve; return { promise: new Promise(yes => { resolve = yes; }), resolve: value => resolve(value) }; }

function harness({ zh = false, initial = waiting(), search = '?model=Fixture', onFetch } = {}) {
  const elements = new Map(), timers = [], requests = [];
  let current = clone(initial), readFailure = false;
  class Element {
    constructor(id) {
      this.id = id; this.value = ''; this.textContent = ''; this.disabled = false; this.hidden = false;
      this.style = {}; this.files = []; this.open = false; this.opens = 0; this.htmlWrites = 0;
      this.scrollTop = 0; this.scrollHeight = 1; this.classList = { toggle() {} }; this.children = new Set();
    }
    set innerHTML(value) {
      this.htmlWrites++; this.html = value;
      for (const selector of this.children) elements.delete(selector);
      this.children.clear();
      for (const [, id] of String(value).matchAll(/id="([^"]+)"/g)) {
        const selector = '#' + id; elements.set(selector, new Element(id)); this.children.add(selector);
      }
    }
    get innerHTML() { return this.html || ''; }
    setAttribute(name, value) { this[name] = value; }
    showModal() { if (this.open) throw new Error('dialog already open'); this.open = true; this.opens++; }
    close() { this.open = false; }
  }
  for (const [, id] of page.slice(0, page.indexOf('<script src=')).matchAll(/id="([^"]+)"/g)) elements.set('#' + id, new Element(id));
  for (const selector of ['.log', '.back', '.install-location']) elements.set(selector, new Element(selector));
  const $ = selector => elements.get(selector) || null;
  const language = { language: zh ? 'zh-CN' : 'en' };
  const api = { $, requests, timers,
    get state() { return current; }, set state(value) { current = clone(value); },
    set readFailure(value) { readFailure = value; },
    accept() {
      const accepted = current.request.request_sha256;
      current.request = { ...current.request, status: 'ready', request_sha256: 'ready-sha', resolved_at: 456, user_note: 'Supplied' };
      return response({ ok: true, request: current.request, accepted_request_sha256: accepted });
    },
  };
  const context = vm.createContext({ console, URLSearchParams, TextDecoder,
    location: { search }, window: { GeoForgeI18n: language }, GeoForgeI18n: language,
    document: { querySelector: $, querySelectorAll: () => [], body: { setAttribute() {} } },
    localStorage: { getItem: () => null }, matchMedia: () => ({ matches: false }),
    GeoForgeKIScope: { get: () => '', set() {}, url: value => value },
    setInterval: (callback, delay) => { timers.push({ callback, delay }); },
    fetch: async (url, options) => {
      const request = { url, method: options?.method || 'GET', options,
        body: options?.headers?.['Content-Type'] === 'application/json' ? JSON.parse(options.body) : options?.body };
      requests.push(request);
      const overridden = onFetch && await onFetch(request, api);
      if (overridden !== undefined) return overridden;
      if (url === '/api/runtime/identity') return response({});
      if (url === '/api/providers') return response(providers);
      if (url.startsWith('/api/setup/')) {
        if (readFailure) throw new Error('Fixture status connection unavailable');
        return response(current);
      }
      if (url === '/api/setup-resume' || url.startsWith('/api/setup-upload?')) return api.accept();
      if (url === '/api/setup-agent') {
        current = { ...current, request: null, job: { ...current.job, id: 'continued-job', state: 'running' } };
        return { ok: true, status: 200, body: { getReader: () => ({ read: async () => ({ done: true }) }) } };
      }
      throw new Error('Unexpected fixture request: ' + url);
    },
  });
  api.run = code => vm.runInContext(code, context);
  api.tick = async () => { for (const timer of timers.filter(t => t.delay === 1500)) timer.callback(); await flush(); };
  api.posts = () => requests.filter(request => request.method === 'POST');
  api.starts = () => requests.filter(request => request.url === '/api/setup-agent');
  vm.runInContext(script, context);
  return api;
}

for (const zh of [false, true]) test(`download popup is localized, dismissible and deduplicated (${zh ? 'zh' : 'en'})`, async () => {
  const h = harness({ zh }); await flush();
  const dialog = h.$('#downloadprompt');
  assert.equal(dialog.open, true); assert.equal(dialog.opens, 1);
  assert.equal(h.$('#downloadheading').textContent, zh ? '需要你下载文件' : 'Download needed');
  assert.equal(h.$('#downloadtitle').textContent, waiting().request.title);
  assert.equal(h.$('#downloadlink').href, waiting().request.url);
  assert.match(h.$('#downloadpath').textContent, /D:\/fixture\/model\/user-files/);
  assert.match(h.$('#downloadfollowup').textContent, zh ? /不代表软件已通过验证/ : /does not verify/);
  h.$('#downloaddismiss').onclick(); await h.tick(); await h.tick();
  assert.equal(dialog.open, false); assert.equal(dialog.opens, 1);
  assert.match(h.$('#need').innerHTML, /Provide the official model release/);
  assert.equal(h.posts().length, 0);
  h.$('#showdownload').onclick(); assert.equal(dialog.opens, 2);
  dialog.close(); // Native Escape also closes the dialog without resolving it.
  await h.tick(); assert.equal(dialog.opens, 2);
  h.state = { ...h.state, request: { ...h.state.request, id: 'download-2', request_sha256: 'next-sha' } };
  await h.tick(); assert.equal(dialog.opens, 3); assert.equal(dialog.open, true);
  assert.equal(h.posts().length, 0);
});

test('popup waits for the setup worker to stop and never opens for another request kind', async () => {
  const initial = waiting(); initial.job.state = 'running';
  const h = harness({ initial }); await flush();
  assert.equal(h.$('#downloadprompt').opens, 0);
  h.state = waiting(); await h.tick(); assert.equal(h.$('#downloadprompt').opens, 1);
  h.state = { ...h.state, request: { ...h.state.request, kind: 'permission', id: 'permission-1' } };
  await h.tick(); assert.equal(h.$('#downloadprompt').open, false);
  h.state = { ...h.state, request: null }; await h.tick();
  assert.equal(h.$('#downloadprompt').opens, 1); assert.equal(h.posts().length, 0);
});

test('status polls retain selected files and notes for the same request', async () => {
  const h = harness(); await flush();
  const card = h.$('#need'), input = h.$('#userfile'), note = h.$('#note'), writes = card.htmlWrites;
  const file = { name: 'release.zip' }; input.files = [file]; note.value = 'Local selection';
  h.$('#downloadfile').files = [file]; h.$('#downloadnote').value = 'Popup selection';
  h.$('#downloaddismiss').onclick(); await h.tick(); await h.tick(); h.$('#showdownload').onclick();
  assert.equal(card.htmlWrites, writes); assert.equal(h.$('#userfile'), input);
  assert.equal(h.$('#userfile').files[0], file); assert.equal(h.$('#note').value, 'Local selection');
  assert.equal(h.$('#downloadfile').files[0], file); assert.equal(h.$('#downloadnote').value, 'Popup selection');
  h.state = { ...h.state, job: { ...h.state.job, id: 'different-setup-job' } }; await h.tick();
  assert.notEqual(h.$('#userfile'), input); assert.equal(h.$('#note').value, '');
});

test('upload resumes once in the saved case context, with file, note and request identity', async () => {
  const initial = waiting(); initial.setup_intent = { kind: 'case_repair', session: 'case-1', goal: 'Use the saved build', job_id: 'setup-job-1', state: 'waiting_for_user', case_outcome: 'unverified', detail: 'Still blocked' };
  const h = harness({ initial, search: '?model=Fixture&case_session=case-1' }); await flush();
  h.$('#llm').value = 'chosen-model'; h.$('#casegoal').value = 'Unsaved edited goal';
  h.$('#installpath').value = 'D:/other-place'; h.run('installPathDirty=true');
  const file = { name: '官方下载.zip' }; h.$('#downloadfile').files = [file]; h.$('#downloadnote').value = '官方 Windows 安装包';
  await h.$('#downloadupload').onclick(); await flush(); await h.tick(); await h.tick();
  const upload = h.posts().find(request => request.url.startsWith('/api/setup-upload?'));
  const query = new URL(upload.url, 'http://fixture.test').searchParams;
  assert.equal(query.get('session'), 'case-1'); assert.equal(query.get('expected_request_sha256'), 'waiting-sha');
  assert.equal(query.get('name'), file.name); assert.equal(upload.body, file);
  assert.equal(decodeURIComponent(upload.options.headers['X-GeoForge-Setup-Note']), '官方 Windows 安装包');
  assert.equal(h.starts().length, 1);
  assert.deepEqual(h.starts()[0].body, { model: 'Fixture', provider: 'api:fixture', llm_model: 'chosen-model', discover_existing: false, session: 'case-1', setup_intent: { kind: 'case_repair', session: 'case-1', goal: 'Use the saved build' } });
  assert.equal(h.requests.some(request => request.url === '/api/setup-location'), false);
  assert.equal(h.$('#downloadprompt').open, false); assert.equal(h.run('STATE.software.can_run'), false);
});

test('placed-file confirmation uses the existing resume endpoint and starts once', async () => {
  const h = harness(); await flush(); h.$('#downloadnote').value = 'Already placed at the requested path';
  await h.$('#downloaddone').onclick(); await h.tick();
  const resume = h.posts().find(request => request.url === '/api/setup-resume');
  assert.deepEqual(resume.body, { model: 'Fixture', note: 'Already placed at the requested path', expected_request_sha256: 'waiting-sha' });
  assert.equal(h.starts().length, 1); assert.equal(h.run('STATE.software.can_run'), false);
});

test('pending upload locks both handoff surfaces and ignores duplicate clicks', async () => {
  const pending = deferred();
  const h = harness({ onFetch: request => request.url.startsWith('/api/setup-upload?') ? pending.promise : undefined });
  await flush(); h.$('#downloadfile').files = [{ name: 'release.zip' }];
  const action = h.$('#downloadupload').onclick(); await flush();
  assert.equal(h.$('#downloadupload').disabled, true); assert.equal(h.$('#resume').disabled, true);
  await h.$('#downloaddone').onclick(); await h.$('#downloadupload').onclick(); await h.tick();
  assert.equal(h.posts().length, 1); assert.equal(h.starts().length, 0);
  pending.resolve(h.accept()); await action; await flush();
  assert.equal(h.starts().length, 1);
});

test('a poll observing the exact ready response during upload still continues once', async () => {
  const pending = deferred();
  const h = harness({ onFetch: request => request.url.startsWith('/api/setup-upload?') ? pending.promise : undefined });
  await flush(); h.$('#userfile').files = [{ name: 'release.zip' }];
  const action = h.$('#upload').onclick(); await flush();
  const accepted = h.accept(); await h.tick(); assert.equal(h.run('STATE.request.status'), 'ready');
  pending.resolve(accepted); await action; assert.equal(h.starts().length, 1);
});

for (const failure of ['HTTP rejection', 'ok false', 'network failure']) test(`${failure} retains the request and permits retry without starting`, async () => {
  let fail = true;
  const h = harness({ onFetch: request => {
    if (!request.url.startsWith('/api/setup-upload?') || !fail) return;
    if (failure === 'network failure') throw new Error('Fixture upload interrupted');
    return response({ ok: false, error: 'Fixture handoff rejected' }, failure === 'HTTP rejection' ? 409 : 200);
  } });
  await flush(); h.$('#downloadfile').files = [{ name: 'release.zip' }];
  await h.$('#downloadupload').onclick(); await h.tick();
  assert.equal(h.starts().length, 0); assert.equal(h.run('STATE.request.status'), 'waiting');
  assert.equal(h.$('#downloadupload').disabled, false); assert.equal(h.$('#downloadprompt').open, true);
  assert.match(h.$('#downloaderror').textContent, failure === 'network failure' ? /Could not supply/ : /Fixture handoff rejected/);
  fail = false; await h.$('#downloadupload').onclick(); assert.equal(h.starts().length, 1);
});

for (const changed of ['request', 'job', 'workspace', 'scope', 'case intent']) test(`stale upload completion cannot continue a different ${changed}`, async () => {
  const pending = deferred();
  const h = harness({ onFetch: request => request.url.startsWith('/api/setup-upload?') ? pending.promise : undefined });
  await flush(); h.$('#userfile').files = [{ name: 'release.zip' }];
  const action = h.$('#upload').onclick(); await flush();
  const accepted = h.accept(), replacement = clone(h.state);
  if (changed === 'request') replacement.request = { ...waiting().request, id: 'replacement-request', request_sha256: 'replacement-sha' };
  if (changed === 'job') replacement.job.id = 'replacement-job';
  if (changed === 'workspace') replacement.workdir = 'D:/replacement';
  if (changed === 'scope') replacement.library_scope = 'replacement-ki';
  if (changed === 'case intent') replacement.setup_intent = { kind: 'case_repair', session: 'other', goal: 'Changed context' };
  h.state = replacement; await h.tick(); pending.resolve(accepted); await action; await h.tick();
  assert.equal(h.starts().length, 0); assert.match(h.$('#jobnotice').textContent, /request changed/);
});

test('fresh ready status with a different request token does not auto-continue', async () => {
  const h = harness({ onFetch: (request, api) => {
    if (request.url !== '/api/setup-resume') return;
    const accepted = api.accept(); api.state = { ...api.state, request: { ...api.state.request, request_sha256: 'replacement-ready-sha' } }; return accepted;
  } });
  await flush(); await h.$('#downloaddone').onclick(); await h.tick();
  assert.equal(h.starts().length, 0); assert.match(h.$('#jobnotice').textContent, /continuation could not be confirmed/);
});

test('failed fresh status leaves continuation explicit even after polling recovers', async () => {
  const h = harness({ onFetch: (request, api) => {
    if (request.url !== '/api/setup-resume') return;
    const accepted = api.accept(); api.readFailure = true; return accepted;
  } });
  await flush(); await h.$('#downloaddone').onclick();
  assert.equal(h.starts().length, 0); assert.equal(h.$('#resume').disabled, true);
  h.readFailure = false; await h.tick(); await h.tick();
  assert.equal(h.starts().length, 0); assert.equal(h.$('#retryhandoff').disabled, false);
  await h.$('#retryhandoff').onclick(); await h.tick(); assert.equal(h.starts().length, 1);
});

test('no selected file and opening the official page never resolve a request', async () => {
  const h = harness(); await flush(); await h.$('#downloadupload').onclick();
  assert.equal(h.posts().length, 0); assert.equal(h.run('STATE.request.status'), 'waiting');
  assert.equal(h.$('#downloadlink').onclick, undefined); await h.tick(); assert.equal(h.starts().length, 0);
});
