const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const page = fs.readFileSync(path.resolve(__dirname, '../../kiss_cli/web/app.html'), 'utf8').replaceAll('\r\n', '\n');
const scopeHelper = fs.readFileSync(path.resolve(__dirname, '../../kiss_cli/web/ki-scope.js'), 'utf8');
const flush = async () => { for (let i = 0; i < 60; i++) await Promise.resolve(); };
function deferred() { let resolve; const promise = new Promise(done => { resolve = done; }); return {promise, resolve}; }
function fn(name) {
  const start = page.search(new RegExp(`(?:async )?function ${name}\\(`));
  if (start < 0) return '';
  return page.slice(start, page.indexOf('\n}', start) + 2);
}
function fixture(options = {}) {
  const elements = new Map(), requests = [], pending = deferred();
  const scopes = {A: 'a'.repeat(32), B: 'b'.repeat(32), C: options.sameScope ? 'b'.repeat(32) : 'c'.repeat(32)};
  const sessions = Object.fromEntries(Object.entries(scopes).map(([id, library_scope]) => [id, {id, library_scope, title: `Chat ${id}`, models: ['Demo'], messages: [{role: 'user', content: id}]}]));
  const element = name => {
    if (!elements.has(name)) elements.set(name, {hidden: true, textContent: '', innerHTML: '', value: '', style: {}, scrollHeight: 10,
      classList: {contains: () => false}, focus() {}});
    return elements.get(name);
  };
  element('#msg').value = 'unsent A draft'; element('#title').textContent = 'Chat A';
  const location = new URL(`http://127.0.0.1:8799/?session=A&library_scope=${scopes.A}`);
  const response = value => ({ok: true, json: async () => value});
  let denied = !!options.denied, rendered = [];
  const context = vm.createContext({console, Date, URL, URLSearchParams, Headers, Promise, location,
    history: {replaceState(_a, _b, value) { location.href = new URL(value, location).href; }},
    document: {addEventListener() {}}, $: element, chineseUI: () => false, esc: String,
    OPEN_SEQ: 0, CUR: sessions.A, SESSIONS: Object.values(sessions), ACTION_SESSION: null, INVESTIGATION: null,
    DRAFTS: new Map(), INFLIGHT: new Map([['A', {raw: 'active A stream'}]]), CHAT_FOLLOW: true,
    MODELS: [{name: 'OLD'}], STATUS: {OLD: {state: 'verified'}}, LAST_STATUS_CHECK: 0, KI_UPDATE_REVISION: 'revision',
    SESSION_CATALOGUE_READS: new Map(), SESSION_CATALOGUE_NOTICE: 0,
    VIEW: {panels: [{id: 'old-A'}]}, VIEW_RENDERED_KEY: 'A:old', mediaPaused: false,
    closeActionPicker() {}, rememberSessionSummary() {}, mergeSessionSummaries: rows => rows,
    invalidateProjectStatus() {}, drawSessions() {}, drawModelLabel() {}, drawSkillButton() {},
    addTurn() { const turn = {innerHTML: ''}; rendered.push(turn); return turn; }, messageHtml: message => message.content,
    renderLiveTurn() {}, renderAttachments() {}, drawProviders() {}, drawRunStatus() {}, drawCatalogStatus() {},
    drawViewStatus(view) { context.VIEW = view; }, pauseProjectMedia() { context.mediaPaused = true; },
    refreshRun: async () => {}, refreshViewStatus: async () => {}, refreshProjectView: async () => {},
    setControls() {}, maybeShowAction: async () => {},
    fetch: async (url, init) => {
      const scope = new Headers(init?.headers).get('X-GeoForge-KI-Scope') || '';
      requests.push({url, scope});
      if (url.startsWith('/api/session/')) {
        const id = url.split('/').at(-1);
        if (options.slowSession && id === 'B') await pending.promise;
        if (denied && id === 'B') return {ok: false, json: async () => ({error: 'private backend diagnostic'})};
        return response(sessions[id]);
      }
      if (['/api/models', '/api/status'].includes(url)) {
        if (options.slow && scope === scopes.B) await pending.promise;
        if (options.failed && scope === scopes.B && url === '/api/status') return {ok: false, json: async () => ({error: 'private metadata diagnostic'})};
        if (options.malformed && scope === scopes.B && url === '/api/models') return response(null);
        return response(url === '/api/models' ? [{name: scope}] : {[scope]: {state: 'unverified'}});
      }
      throw new Error(`Unexpected request ${url}`);
    }});
  context.window = context;
  vm.runInContext(scopeHelper, context);
  vm.runInContext(['showSessionNotice', 'refreshSessionCatalogue', 'openSession'].map(fn).join('\n'), context);
  return {context, element, requests, pending, scopes, location, rendered, allow() { denied = false; }};
}

test('a saved chat opens before slow whole-library verification finishes', async () => {
  const f = fixture({slow: true});
  const opening = f.context.openSession('B'); opening.catch(() => {});
  await flush();
  assert.equal(f.context.CUR.id, 'B');
  assert.equal(f.element('#title').textContent, 'Chat B');
  assert.equal(f.rendered[0].innerHTML, 'B');
  assert.equal(f.location.searchParams.get('session'), 'B');
  assert.equal(Object.keys(f.context.STATUS).length, 0, 'readiness is unknown during metadata loading');
  assert.equal(f.context.DRAFTS.get('A'), 'unsent A draft');
  assert.equal(f.context.INFLIGHT.get('A').raw, 'active A stream');
  await opening;
  f.pending.resolve(); await flush();
  assert.equal(f.context.MODELS[0].name, f.scopes.B);
});

test('metadata failures keep the selected chat open and offer a redacted retry', async () => {
  const f = fixture({failed: true});
  assert.equal(await f.context.openSession('B'), true); await flush();
  assert.equal(f.context.CUR.id, 'B');
  assert.equal(Object.keys(f.context.STATUS).length, 0);
  assert.match(f.element('#session-notice-text').textContent, /could not|unavailable/i);
  assert.doesNotMatch(f.element('#session-notice-text').textContent, /private/);
  assert.equal(f.element('#session-retry').hidden, false);
  assert.equal(typeof f.element('#session-retry').onclick, 'function');
});

test('a denied session leaves current scope and draft intact with a working Retry', async () => {
  const f = fixture({denied: true});
  assert.equal(await f.context.openSession('B'), false);
  assert.equal(f.context.CUR.id, 'A');
  assert.equal(f.context.GeoForgeKIScope.get(), f.scopes.A);
  assert.equal(f.location.searchParams.get('session'), 'A');
  assert.equal(f.element('#msg').value, 'unsent A draft');
  assert.match(f.element('#session-notice-text').textContent, /could not.*chat/i);
  assert.doesNotMatch(f.element('#session-notice-text').textContent, /private/);
  f.allow(); await f.element('#session-retry').onclick(); await flush();
  assert.equal(f.context.CUR.id, 'B');
});

test('slow session loading gives immediate feedback and ignores a superseded reply', async () => {
  const f = fixture({slowSession: true});
  const old = f.context.openSession('B'); await flush();
  assert.match(f.element('#session-notice-text').textContent, /Loading chat/);
  await f.context.openSession('C');
  f.pending.resolve(); await old; await flush();
  assert.equal(f.context.CUR.id, 'C');
  assert.equal(f.location.searchParams.get('session'), 'C');
  assert.equal(f.context.GeoForgeKIScope.get(), f.scopes.C);
});

test('delayed metadata cannot overwrite a later chat or its scope', async () => {
  const f = fixture({slow: true});
  const old = f.context.openSession('B'); await flush();
  await f.context.openSession('C'); await flush();
  f.pending.resolve(); await old; await flush();
  assert.equal(f.context.CUR.id, 'C');
  assert.equal(f.context.MODELS[0].name, f.scopes.C);
  assert.equal(f.context.STATUS[f.scopes.B], undefined);
  assert.equal(f.context.GeoForgeKIScope.get(), f.scopes.C);
});

test('a late metadata failure cannot replace a newer chat notice', async () => {
  const f = fixture({slow: true, failed: true});
  const old = f.context.openSession('B'); old.catch(() => {}); await flush();
  await f.context.openSession('C'); await flush();
  f.pending.resolve(); await old; await flush();
  assert.equal(f.context.CUR.id, 'C');
  assert.equal(f.element('#session-notice').hidden, true);
});

test('overlapping same-scope opens share a single metadata scan', async () => {
  const f = fixture({slow: true, sameScope: true});
  const old = f.context.openSession('B'); await flush();
  const latest = f.context.openSession('C'); await flush();
  assert.equal(f.context.CUR.id, 'C');
  assert.equal(f.requests.filter(r => r.url === '/api/status').length, 1);
  assert.equal(f.requests.filter(r => r.url === '/api/models').length, 1);
  f.pending.resolve(); await Promise.all([old, latest]); await flush();
  assert.equal(f.context.MODELS[0].name, f.scopes.C);
});

test('malformed metadata stays unknown without blocking conversation history', async () => {
  const f = fixture({malformed: true});
  assert.equal(await f.context.openSession('B'), true); await flush();
  assert.equal(f.context.CUR.id, 'B');
  assert.equal(Object.keys(f.context.STATUS).length, 0);
  assert.match(f.element('#session-notice-text').textContent, /could not|unavailable/i);
});

test('editing the outgoing draft during a delayed session read does not lose the new text', async () => {
  const f = fixture({slowSession: true});
  const opening = f.context.openSession('B'); await flush();
  f.element('#msg').value = 'new text while loading';
  f.pending.resolve(); await opening;
  assert.equal(f.context.DRAFTS.get('A'), 'new text while loading');
});

test('the previous project view and media are cleared as soon as another chat opens', async () => {
  const f = fixture({slow: true});
  f.element('#viewbody').innerHTML = 'Old A panels';
  const opening = f.context.openSession('B'); await flush();
  assert.equal(f.context.VIEW, null);
  assert.equal(f.context.VIEW_RENDERED_KEY, '');
  assert.equal(f.context.mediaPaused, true);
  assert.match(f.element('#viewbody').innerHTML, /Loading Project View/);
  await opening; f.pending.resolve(); await flush();
});

test('a catalogue started before a KI update cannot replace the new revision evidence', async () => {
  const f = fixture({slow: true});
  await f.context.openSession('B');
  f.context.KI_UPDATE_REVISION = 'new-revision';
  f.context.MODELS = [{name: 'new-revision'}];
  f.context.STATUS = {NEW: {state: 'unverified'}};
  f.pending.resolve(); await flush();
  assert.equal(f.context.MODELS[0].name, 'new-revision');
  assert.equal(f.context.STATUS[f.scopes.B], undefined);
});

test('project-detail failures are handled without rejecting a successfully opened chat', async () => {
  const f = fixture();
  f.context.maybeShowAction = async () => { throw new Error('private action failure'); };
  assert.equal(await f.context.openSession('B'), true);
  assert.equal(f.context.CUR.id, 'B');
  assert.match(f.element('#hint').textContent, /project details could not be refreshed/);
  assert.doesNotMatch(f.element('#hint').textContent, /private/);
});
