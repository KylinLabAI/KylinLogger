// Offline E2E for the js-lite wrapper through its PUBLIC interface.
//
// No browser, no network, no published bytes required: a signature-correct
// synthetic WASM module stands in for the core so the glue can be exercised.
// When KYLINLOGGER_WASM points at a real `kylinlogger.wasm`, an extra case runs
// the same public API against the actual core (string-free C ABI subset).

import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

import { KylinLoggerError, loadCore, REQUIRED_EXPORTS } from '../src/index.mjs';

// A minimal WASM module exporting `memory` + all 13 C ABI symbols with their
// real signatures. Version/header return pointer 1024; handles are 1/2; calls
// that return an error code return OK. Deterministic, no external tooling.
const CORE_FIXTURE_B64 =
  'AGFzbQEAAAABJQdgAAF/YAF/AX9gAX8AYAV/f39/fwF/YAJ/fwF/YAF/AX5gAAADCgkAAAECAwQEBQEFAwEAAQfGAg4G' +
  'bWVtb3J5AgATa3lsaW5sb2dnZXJfdmVyc2lvbgAAHmt5bGlubG9nZ2VyX3Byb3BhZ2F0aW9uX2hlYWRlcgAA' +
  'Emt5bGlubG9nZ2VyX2NyZWF0ZQACE2t5bGlubG9nZ2VyX2Rlc3Ryb3kAAw9reWxpbmxvZ2dlcl9sb2cABB' +
  'FreWxpbmxvZ2dlcl9jaGlsZAAFFWt5bGlubG9nZ2VyX3NldF9sZXZlbAAGEWt5bGlubG9nZ2VyX2ZsdXNoAAg' +
  'Za3lsaW5sb2dnZXJfcXVldWVfZHJvcHBlZAAHFmt5bGlubG9nZ2VyX3RyYWNlX3B1c2gABhVreWxpbmxvZ2dl' +
  'cl90cmFjZV9wb3AAAR5reWxpbmxvZ2dlcl9sYXN0X2Vycm9yX21lc3NhZ2UAARdreWxpbmxvZ2dlcl9mcmVl' +
  'X3N0cmluZwADCi0JBQBBgAgLBABBAAsEAEEBCwIACwQAQQALBABBAgsEAEEACwQAQgALBABBAAs=';

// Exports `memory` only — proves a missing C ABI symbol is a hard error.
const MEMORY_ONLY_B64 = 'AGFzbQEAAAAFAwEAAQcKAQZtZW1vcnkCAA==';

function moduleFromBase64(b64) {
  return new WebAssembly.Module(Buffer.from(b64, 'base64'));
}

function fixtureCore() {
  return moduleFromBase64(CORE_FIXTURE_B64);
}

// The fixture's identity functions return pointer 1024; the string must be
// written into the LOADER's own instance (not a throwaway instance).
function writeFixtureStrings(core, version = '0.1.0') {
  const bytes = Buffer.from(`${version}\0`, 'utf8');
  new Uint8Array(core.exports.memory.buffer, 1024, bytes.length).set(bytes);
}

test('loads the WASM core, asserts native load and reads the C ABI identity', async () => {
  const core = await loadCore({ module: fixtureCore() });
  writeFixtureStrings(core, '0.1.0');
  assert.equal(core.nativeLoaded, true);
  assert.equal(core.version(), '0.1.0');
  assert.equal(core.propagationHeader(), '0.1.0'); // same static pointer in the fixture
  assert.equal(REQUIRED_EXPORTS.length, 14);
});

test('create -> use -> destroy goes through the real C ABI functions', async () => {
  const core = await loadCore({ module: fixtureCore() });
  const handle = core.create({ service: 'browser', level: 'info' });
  assert.equal(handle.nativeLoaded, true);
  assert.equal(handle.queueDropped(), 0);
  handle.flush();
  handle.setLevel('debug');
  handle.log('info', 'component', 'héllo 世界', { n: 42 });
  const child = handle.child('child-component');
  child.flush();
  child.destroy();
  handle.destroy();
  assert.throws(() => handle.flush(), KylinLoggerError);
});

test('string arguments are UTF-8 + NUL-terminated in the WASM linear memory', async () => {
  const core = await loadCore({ module: fixtureCore() });
  const handle = core.create();
  const message = 'héllo 世界';
  handle.log('warn', 'browser', message, null);
  const memory = Buffer.from(new Uint8Array(core.exports.memory.buffer));
  assert.ok(memory.includes(Buffer.from(message, 'utf8')), 'message must reach linear memory');
  assert.ok(memory.includes(Buffer.from('browser\0', 'utf8')), 'component must be NUL-terminated');
  handle.destroy();
});

test('a missing core URL is a HARD error with no pure-JS fallback', async () => {
  const saved = globalThis.KYLINLOGGER_WASM_URL;
  delete globalThis.KYLINLOGGER_WASM_URL;
  try {
    await assert.rejects(() => loadCore({}), KylinLoggerError);
  } finally {
    if (saved !== undefined) globalThis.KYLINLOGGER_WASM_URL = saved;
  }
});

test('an unloadable core is a HARD error with no pure-JS fallback', async () => {
  await assert.rejects(
    () => loadCore({
      wasmUrl: 'https://example.invalid/kylinlogger.wasm',
      fetchImpl: async () => ({ ok: true, arrayBuffer: async () => new Uint8Array([1, 2, 3]).buffer }),
    }),
    KylinLoggerError,
  );
  await assert.rejects(
    () => loadCore({
      wasmUrl: 'https://example.invalid/missing.wasm',
      fetchImpl: async () => ({ ok: false, status: 404 }),
    }),
    KylinLoggerError,
  );
});

test('a core missing C ABI symbols is refused, never replaced by JS logic', async () => {
  await assert.rejects(
    () => loadCore({ module: moduleFromBase64(MEMORY_ONLY_B64) }),
    (error) => error instanceof KylinLoggerError
      && /missing the C ABI symbol/.test(error.message),
  );
});

test('the REAL wasm32 core loads and runs its string-free lifecycle', async (t) => {
  const wasmPath = process.env.KYLINLOGGER_WASM;
  if (!wasmPath) {
    t.skip('set KYLINLOGGER_WASM to a built kylinlogger.wasm to exercise the real core');
    return;
  }
  const module = new WebAssembly.Module(readFileSync(wasmPath));
  const core = await loadCore({ module });
  assert.equal(core.nativeLoaded, true);
  assert.match(core.version(), /^\d+\.\d+\.\d+/);
  assert.equal(core.propagationHeader(), 'X-Trace-Id');
  const handle = core.create();
  assert.equal(handle.queueDropped(), 0);
  handle.flush();
  handle.destroy();
});
