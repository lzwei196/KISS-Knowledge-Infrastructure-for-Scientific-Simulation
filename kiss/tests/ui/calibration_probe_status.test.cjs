const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const page = fs.readFileSync(path.resolve(__dirname, '../../kiss_cli/web/app.html'), 'utf8');
const start = page.indexOf('  const calibrationAdapters=');
const end = page.indexOf('  const calibrationLatest=', start);
assert.ok(start >= 0 && end > start, 'shipped calibration status rendering exists');
function render(calibration, zh = false) {
  const context = vm.createContext({ calibration, chineseUI: () => zh });
  vm.runInContext(page.slice(start, end) + '\nglobalThis.result={label:calibrationLabel,style:calibrationClass,hint:calibrationHint}', context);
  return context.result;
}

for (const kind of ['timeout', 'launch_error', 'invalid_response']) {
  for (const zh of [false, true]) test(`${kind} reports an unverified check (${zh ? 'zh' : 'en'})`, () => {
    const result = render({ ready: false, dependencies: {}, probe_state: 'error',
      probe_error: { kind, message: '<private worker details>' } }, zh);
    assert.equal(result.label, zh ? '校准检查暂不可用' : 'Calibration check unavailable');
    assert.equal(result.style, 'warn');
    assert.match(result.hint, zh ? /重试检查/ : /Retry the check/);
    assert.doesNotMatch(result.hint, /private worker details|cannot load|引擎不可用/);
  });
}

test('a completed inspection with unavailable dependencies retains the engine failure state', () => {
  const result = render({ ready: false, probe_state: 'complete', dependencies: { numpy: { available: false } } });
  assert.equal(result.label, 'Engine unavailable');
  assert.equal(result.style, 'block');
  assert.match(result.hint, /cannot load the shared calibration engine/);
});

test('a ready engine still reports the separate project-case requirement', () => {
  const result = render({ ready: true, probe_state: 'complete', adapters: [{ ki: 'Demo', status: 'ready' }], case_count: 0 });
  assert.equal(result.label, 'Project case needed');
  assert.match(result.hint, /observations and a holdout/);
});

test('a ready engine and saved case preserve workflow status without claiming calibration passed', () => {
  const result = render({ ready: true, probe_state: 'complete', adapters: [{ ki: 'Demo', status: 'ready' }], case_count: 1 });
  assert.equal(result.label, 'Workflow prepared');
  assert.match(result.hint, /before starting the optimizer/);
});
