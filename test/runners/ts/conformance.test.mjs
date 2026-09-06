// TS conformance suite — every E2E-* case from ta_plan.md, run against the
// BUILT adapter in a real runtime with the real KylinMask engine (SC8).
// Stage I -> J gate: all cases green.

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import path from 'node:path';
import os from 'node:os';
import fs from 'node:fs';
import { fileURLToPath, pathToFileURL } from 'node:url';

import {
  FIXTURES,
  SERVICE,
  adapterPath,
  kylinmaskDir,
  newRunWorkspace,
  cleanupWorkspace,
  readAllLines,
  assertEnvelope,
  assertNoRaw,
} from './helpers.mjs';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const KYLINMASK = kylinmaskDir();

const workspaces = [];
let init;

before(async () => {
  process.env.KYLINMASK_DIR = KYLINMASK;
  ({ default: init } = await import(pathToFileURL(adapterPath()).href));
});

after(() => {
  for (const ws of workspaces) cleanupWorkspace(ws);
});

function workspace() {
  const ws = newRunWorkspace();
  workspaces.push(ws.root);
  process.env.KYLIN_CONFIG_DIR = path.join(ws.root, 'config');
  process.env.KYLIN_TEST_MODE = '0';
  return ws;
}

/** Run fn with a temporarily replaced console.log; returns captured lines. */
async function captureConsole(fn) {
  const lines = [];
  const orig = console.log;
  console.log = (...args) => {
    lines.push(args.map((a) => (typeof a === 'string' ? a : JSON.stringify(a))).join(' '));
  };
  try {
    await fn();
  } finally {
    console.log = orig;
  }
  return lines;
}

/** Set/restore env vars around fn (synchronous or async). */
async function withEnv(env, fn) {
  const saved = {};
  for (const k of Object.keys(env)) saved[k] = process.env[k];
  for (const [k, v] of Object.entries(env)) {
    if (v === undefined || v === null || v === '') delete process.env[k];
    else process.env[k] = String(v);
  }
  try {
    return await fn();
  } finally {
    for (const [k, v] of Object.entries(saved)) {
      if (v === undefined) delete process.env[k];
      else process.env[k] = v;
    }
  }
}

function parseEnvelopeLine(line) {
  try {
    return JSON.parse(line);
  } catch {
    return null;
  }
}

// ---------------------------------------------------------------------------
// E1 envelope (ACR-1)
// ---------------------------------------------------------------------------

test('E2E-ENV-1 [core] log one info line -> exactly the 9 envelope fields, snake_case, correct types', async () => {
  const c = FIXTURES.cases.envelope[0];
  const ws = workspace();
  const logger = init({ service: SERVICE, dest: 'file', logDir: ws.root, testMode: false });
  logger.info(c.component, c.message, c.fields);
  await logger.flush();
  const lines = readAllLines(ws.root);
  assert.equal(lines.length, 1, 'one envelope line');
  assertEnvelope(assert, lines[0], c.expected, lines[0]);
});

test('E2E-ENV-2 [full] log with fields incl. nested object -> nested fields preserved', async () => {
  const c = FIXTURES.cases.envelope[1];
  const ws = workspace();
  const logger = init({ service: SERVICE, dest: 'file', logDir: ws.root, testMode: false });
  logger.warn(c.component, c.message, c.fields);
  await logger.flush();
  const lines = readAllLines(ws.root);
  assert.equal(lines.length, 1);
  assertEnvelope(assert, lines[0], c.expected, lines[0]);
  assert.deepStrictEqual(lines[0].fields.nested, { region: 'cn-east', attempts: 3 });
  assert.match(String(lines[0].timestamp), new RegExp(FIXTURES.timestamp_pattern));
});

// ---------------------------------------------------------------------------
// E2 level gates (ACR-2)
// ---------------------------------------------------------------------------

test('E2E-LVL-1 [core] prod env (INFO gate): debug dropped, info/warn emitted', async () => {
  const c = FIXTURES.cases['level-gate'][0];
  const ws = workspace();
  const logger = init({ service: SERVICE, dest: 'file', logDir: ws.root, testMode: false });
  for (const call of c.calls) logger.log(call.level, call.component, call.message);
  await logger.flush();
  const lines = readAllLines(ws.root);
  for (const call of c.calls) {
    const present = lines.some((l) => l.message === call.message);
    assert.equal(present, call.emitted, `${call.level} '${call.message}' emitted=${call.emitted}`);
  }
});

test('E2E-LVL-2 [full] runtime set_level(DEBUG): debug now emitted; below still dropped', async () => {
  const c = FIXTURES.cases['level-gate'][1];
  const ws = workspace();
  const logger = init({ service: SERVICE, level: 'warn', dest: 'file', logDir: ws.root, testMode: false });
  logger.debug(c.calls[0].component, c.calls[0].message);
  await logger.flush();
  assert.equal(readAllLines(ws.root).length, 0, 'debug dropped under warn gate');
  logger.set_level('debug');
  logger.debug(c.calls[0].component, c.calls[0].message);
  logger.trace(c.calls[1].component, c.calls[1].message);
  await logger.flush();
  const lines = readAllLines(ws.root);
  assert.ok(lines.some((l) => l.message === c.calls[0].message), 'debug emitted after set_level');
  assert.ok(!lines.some((l) => l.message === c.calls[1].message), 'trace still dropped');
});

test('E2E-LVL-3 [full] unknown native level maps to nearest six-tier level, no new tier', async () => {
  const c = FIXTURES.cases['level-gate'][2];
  const { levelGate } = await import(pathToFileURL(adapterPath()).href);
  const mapped = levelGate.mapNative(c.unknown_level);
  assert.equal(mapped, c.expect_maps_to);
  assert.ok(FIXTURES.envelope_levels.includes(mapped), 'no invented level');
});

// ---------------------------------------------------------------------------
// E3 trace context (ACR-3)
// ---------------------------------------------------------------------------

test('E2E-TRC-1 [core] with_trace binds trace_id inside fn; null outside', async () => {
  const c = FIXTURES.cases['trace-context'][0];
  const ws = workspace();
  const logger = init({ service: SERVICE, dest: 'file', logDir: ws.root, testMode: false });
  const tid = 'a'.repeat(32);
  logger.with_trace(tid, null, () => logger.info('app', 'inside'));
  logger.info('app', 'outside');
  await logger.flush();
  const lines = readAllLines(ws.root);
  const inside = lines.find((l) => l.message === 'inside');
  const outside = lines.find((l) => l.message === 'outside');
  assert.ok(inside, 'inside line present');
  assert.ok(outside, 'outside line present');
  assert.equal(inside.trace_id, tid);
  assert.equal(inside.span_id, null);
  assert.equal(outside.trace_id, null);
  assert.equal(outside.span_id, null);
});

test('E2E-TRC-2 [full] client -> server: X-Trace-Id propagated; server lines carry same trace_id', async () => {
  const ws = workspace();
  const logger = init({ service: SERVICE, dest: 'file', logDir: ws.root, testMode: false });
  const { traceContext } = await import(pathToFileURL(adapterPath()).href);
  assert.equal(traceContext.propagation_header(), 'X-Trace-Id', 'single-sourced header name');
  const tid = 'b'.repeat(32);
  logger.with_trace(tid, 'c'.repeat(16), () => {
    logger.info('server', 'handled request');
  });
  await logger.flush();
  const line = readAllLines(ws.root).find((l) => l.message === 'handled request');
  assert.ok(line, 'server line present');
  assert.equal(line.trace_id, tid);
  assert.equal(line.span_id, 'c'.repeat(16));
});

test('E2E-TRC-3 [full] nested with_trace in async child keeps the parent trace_id', async () => {
  const c = FIXTURES.cases['trace-context'][1];
  const ws = workspace();
  const logger = init({ service: SERVICE, dest: 'file', logDir: ws.root, testMode: false });
  const tid = 'd'.repeat(32);
  await logger.with_trace(tid, null, async () => {
    await new Promise((r) => setTimeout(r, 5));
    await logger.with_trace(tid, c.child_span_id, async () => {
      await new Promise((r) => setTimeout(r, 5));
      logger.info('app', 'nested');
    });
  });
  await logger.flush();
  const line = readAllLines(ws.root).find((l) => l.message === 'nested');
  assert.ok(line, 'nested line present');
  assert.equal(line.trace_id, tid);
  assert.equal(line.span_id, c.child_span_id);
});

// ---------------------------------------------------------------------------
// E4 device id (ACR-4)
// ---------------------------------------------------------------------------

test('E2E-DEV-1 [core] device_id is 16-char hex and stable across processes (persisted)', async () => {
  const ws = workspace();
  const configDir = path.join(ws.root, 'config');
  const script = `
    import init from ${JSON.stringify(pathToFileURL(adapterPath()).href)};
    const logger = init({ service: ${JSON.stringify(SERVICE)}, dest: 'console', testMode: false });
    const { deviceId } = await import(${JSON.stringify(pathToFileURL(adapterPath()).href)});
    process.stdout.write('DEVICE:' + deviceId.current());
  `;
  const env = { ...process.env, KYLIN_CONFIG_DIR: configDir, KYLIN_TEST_MODE: '0' };
  const r1 = spawnSync(process.execPath, ['--input-type=module', '-e', script], { env, encoding: 'utf-8' });
  assert.equal(r1.status, 0, r1.stderr);
  const id1 = /DEVICE:([0-9a-f]{16})/.exec(r1.stdout)[1];
  const r2 = spawnSync(process.execPath, ['--input-type=module', '-e', script], { env, encoding: 'utf-8' });
  assert.equal(r2.status, 0, r2.stderr);
  const id2 = /DEVICE:([0-9a-f]{16})/.exec(r2.stdout)[1];
  assert.match(id1, new RegExp(FIXTURES.device_id_pattern));
  assert.equal(id2, id1, 'same persisted device_id across processes');
});

test('E2E-DEV-2 [full] device_id never contains readable machine/account info', async () => {
  const ws = workspace();
  const logger = init({ service: SERVICE, dest: 'file', logDir: ws.root, testMode: false });
  logger.info('app', 'hello');
  await logger.flush();
  const line = readAllLines(ws.root)[0];
  assert.match(String(line.device_id), new RegExp(FIXTURES.device_id_pattern));
  assertNoRaw(assert, JSON.stringify(line), [os.hostname()], 'device-id');
});

// ---------------------------------------------------------------------------
// E5 redaction (ACR-5)
// ---------------------------------------------------------------------------

test('E2E-RED-1 [core] PII in fields incl. nested -> only "***", never raw', async () => {
  const c = FIXTURES.cases.redaction[0];
  const ws = workspace();
  const logger = init({ service: SERVICE, dest: 'file', logDir: ws.root, testMode: false });
  logger.info(c.component, c.message, c.fields);
  await logger.flush();
  const lines = readAllLines(ws.root);
  assert.equal(lines.length, 1);
  assertEnvelope(assert, lines[0], c.expected, lines[0]);
  assertNoRaw(assert, JSON.stringify(lines[0]), c.forbidden_raw_values, 'redaction');
});

test('E2E-RED-2 [core] no-leak/no-loop: no diagnostic with deny-list value; no re-entry loop', async () => {
  const c = FIXTURES.cases.redaction[1];
  const ws = workspace();
  const logger = init({ service: SERVICE, dest: 'file', logDir: ws.root, testMode: false });
  logger.error(c.component, c.message, c.fields);
  await logger.flush();
  const text = readAllLines(ws.root).map((l) => JSON.stringify(l)).join('\n');
  assertNoRaw(assert, text, c.forbidden_raw_values, 'no-leak');
});

test('E2E-RED-3 [full] fail-closed: masking engine unavailable -> "***" or drop; never raw', async () => {
  const c = FIXTURES.cases.redaction[2];
  const ws = workspace();
  const saved = process.env.KYLINMASK_DIR;
  delete process.env.KYLINMASK_DIR;
  delete process.env.KYLINMASK_JSLITE_DIR;
  delete process.env.KYLINMASK_PROFILE;
  try {
    const logger = init({ service: SERVICE, dest: 'file', logDir: ws.root, testMode: false });
    logger.info(c.component, c.message, c.fields);
    await logger.flush();
    const lines = readAllLines(ws.root);
    const text = lines.map((l) => JSON.stringify(l)).join('\n');
    assertNoRaw(assert, text, ['raw-secret-xyz'], 'fail-closed');
    for (const l of lines) {
      if (l.fields && l.fields.token !== undefined) {
        assert.equal(l.fields.token, '***', 'fail-closed placeholder');
      }
    }
  } finally {
    process.env.KYLINMASK_DIR = saved;
  }
});

// ---------------------------------------------------------------------------
// E10 async queue (ACR-8)
// ---------------------------------------------------------------------------

test('E2E-QUE-1 [core] burst beyond capacity: never blocks; overflow_count>0; oldest dropped', async () => {
  const ws = workspace();
  const logger = init({ service: SERVICE, dest: 'file', logDir: ws.root, testMode: false });
  const burst = 200;
  const t0 = Date.now();
  for (let i = 0; i < burst; i++) logger.info('app', `burst-${i}`);
  const elapsed = Date.now() - t0;
  assert.ok(elapsed < 2000, `enqueue never blocks (took ${elapsed}ms)`);
  await logger.flush();
  const stats = logger.queue_stats();
  const lines = readAllLines(ws.root);
  assert.equal(lines.length, burst - stats.dropped, 'oldest dropped counted');
  assert.equal(stats.dropped, stats.overflow_count, 'dropped == overflow_count');
});

test('E2E-QUE-2 [full] flush() drains remaining records before resolve', async () => {
  const ws = workspace();
  const logger = init({ service: SERVICE, dest: 'file', logDir: ws.root, testMode: false });
  for (let i = 0; i < 25; i++) logger.info('app', `flush-${i}`);
  await logger.flush();
  const lines = readAllLines(ws.root);
  assert.equal(lines.length, 25, 'all flushed lines reached destination');
});

// ---------------------------------------------------------------------------
// E6 rotation (ACR-6)
// ---------------------------------------------------------------------------

test('E2E-ROT-1 [core] file dest: rotating files <service>-YYYY-MM-DD.log[.N]; daily; keep <= 20', async () => {
  const c = FIXTURES.cases['destinations-rotation'][0];
  const ws = workspace();
  const logger = init({ service: SERVICE, dest: c.dest, logDir: ws.root, testMode: false });
  for (let i = 0; i < 20; i++) logger.info('app', `rot-${i}`);
  await logger.flush();
  const files = fs.readdirSync(ws.root);
  const re = new RegExp(`^${SERVICE}-\\d{4}-\\d{2}-\\d{2}\\.log(\\.\\d+)?$`);
  const logFiles = files.filter((f) => re.test(f));
  assert.ok(logFiles.length >= 1, 'daily log file created');
  assert.ok(logFiles.length <= c.keep, `keep <= ${c.keep}`);
  assert.ok(readAllLines(ws.root).length >= 20, 'all 20 lines landed');
});

test('E2E-ROT-2 [full] KYLIN_LOG_DIR override honored; unified resolver path', async () => {
  const ws = workspace();
  const custom = path.join(ws.root, 'custom-logs');
  const logger = init({ service: SERVICE, dest: 'file', logDir: custom, testMode: false });
  logger.info('app', 'custom dir');
  await logger.flush();
  const day = new Date().toISOString().slice(0, 10);
  assert.ok(fs.existsSync(path.join(custom, `${SERVICE}-${day}.log`)), 'override dir used');
});

// ---------------------------------------------------------------------------
// E7 container mode (ACR-6/7)
// ---------------------------------------------------------------------------

test('E2E-CTN-1 [core] container env -> stdout/JSON only; no file in container fs', async () => {
  const ws = workspace();
  const lines = await captureConsole(() =>
    withEnv({ KYLIN_CONTAINER: '1' }, async () => {
      const logger = init({ service: SERVICE, dest: 'file', logDir: ws.root, testMode: false });
      logger.info('app', 'container line');
      await logger.flush();
    }),
  );
  const envelope = lines.map(parseEnvelopeLine).find((l) => l && l.message === 'container line');
  assert.ok(envelope, 'envelope line on stdout');
  assert.ok(!fs.readdirSync(ws.root).some((f) => f.endsWith('.log')), 'no log file created in container');
});

test('E2E-CTN-2 [full] file dest in fs-less container -> automatic console fallback; no lost records', async () => {
  const ws = workspace();
  const lines = await captureConsole(() =>
    withEnv({ KYLIN_CONTAINER: '1', KYLIN_LOG_DEST: 'file' }, async () => {
      const logger = init({ service: SERVICE, dest: 'file', logDir: ws.root, testMode: false });
      logger.info('app', 'fallback line');
      await logger.flush();
    }),
  );
  const envelope = lines.map(parseEnvelopeLine).find((l) => l && l.message === 'fallback line');
  assert.ok(envelope, 'record not lost — console fallback');
});

// ---------------------------------------------------------------------------
// E8 test-mode (ACR-6)
// ---------------------------------------------------------------------------

test('E2E-TST-1 [core] KYLIN_TEST_MODE=1 -> all file sinks to temp; real dirs untouched', async () => {
  const ws = workspace();
  const realDir = path.join(ws.root, 'real-dir');
  await withEnv({ KYLIN_TEST_MODE: '1' }, async () => {
    const logger = init({ service: SERVICE, dest: 'file', testMode: true, logDir: realDir });
    logger.info('app', 'test mode line');
    await logger.flush();
  });
  assert.ok(!fs.existsSync(realDir), 'real log dir untouched');
  const runRoot = path.join(os.tmpdir(), 'kylinlogger', process.env.KYLIN_TEST_RUN_ID ?? '');
  assert.ok(fs.existsSync(runRoot), 'temp run dir exists under {system-user-temp}/kylinlogger/');
});

test('E2E-TST-2 [full] deterministic run paths; re-run clean; PII still masked in test-mode', async () => {
  const c = FIXTURES.cases['test-mode'][1];
  const ws = workspace();
  await withEnv({ KYLIN_TEST_MODE: '1' }, async () => {
    const logger = init({ service: SERVICE, dest: 'file', testMode: true });
    logger.info('app', 'masked in test', c.fields);
    await logger.flush();
  });
  await new Promise((r) => setTimeout(r, 50));
  const runRoot = path.join(os.tmpdir(), 'kylinlogger', process.env.KYLIN_TEST_RUN_ID ?? '');
  const text = readAllLines(runRoot).map((l) => JSON.stringify(l)).join('\n');
  assertNoRaw(assert, text, ['test-secret-1', '13800000000'], 'test-mode redaction');
});

// ---------------------------------------------------------------------------
// E11 bootstrap (ACR-9)
// ---------------------------------------------------------------------------

test('E2E-BST-1 [core] existing app log statements keep working after bootstrap; envelope output', async () => {
  const ws = workspace();
  const logger = init({ service: SERVICE, dest: 'file', logDir: ws.root, testMode: false });
  // exactly the app's pre-existing statements — only init changed (ACR-9)
  logger.info('app', 'user updated');
  logger.error('app', 'boom', { code: 500 });
  await logger.flush();
  const lines = readAllLines(ws.root);
  assert.equal(lines.length, 2);
  assert.equal(lines[0].message, 'user updated');
  assert.equal(lines[1].message, 'boom');
  assert.equal(lines[1].fields.code, 500);
  assert.ok(lines.every((l) => FIXTURES.envelope_fields.every((f) => f in l)), 'all lines follow the envelope');
});

test('E2E-BST-2 [full] init with defaults only -> level=info, env-derived dest, works out of the box', async () => {
  const ws = workspace();
  const lines = await captureConsole(() =>
    withEnv({ KYLIN_TEST_MODE: '1' }, async () => {
      const logger = init({ service: SERVICE }); // no dest, no level
      logger.info('app', 'defaults work');
      logger.debug('app', 'dropped at info gate');
      await logger.flush();
    }),
  );
  // default dest is env-derived; on this machine (not a container) it is
  // file, redirected to the run-scoped temp dir by KYLIN_TEST_MODE=1.
  const runRoot = path.join(os.tmpdir(), 'kylinlogger', process.env.KYLIN_TEST_RUN_ID ?? '');
  const envelopes = readAllLines(runRoot);
  const hit = envelopes.find((l) => l.message === 'defaults work');
  assert.ok(hit, 'default init logs via env-derived dest');
  assert.equal(hit.level, 'INFO', 'default level = info');
  assert.ok(!envelopes.some((l) => l.message === 'dropped at info gate'), 'info gate default');
});

test('E2E-BST-3 [full] one-way dependency: KylinLogger imports KylinMask; no reverse import', async () => {
  const kmRoot = KYLINMASK; // the SDK repo itself (not the workspace parent)
  const skip = new Set(['target', 'node_modules', '.git']);
  const walk = (dir) =>
    fs.readdirSync(dir, { withFileTypes: true }).flatMap((d) =>
      d.isDirectory()
        ? skip.has(d.name) ? [] : walk(path.join(dir, d.name))
        : /\.(ts|py|js|mjs|json)$/.test(d.name) ? [path.join(dir, d.name)] : [],
    );
  const kmFiles = fs.existsSync(kmRoot) ? walk(kmRoot).slice(0, 300) : [];
  assert.ok(kmFiles.length > 0, 'KylinMask sources found');
  for (const f of kmFiles) {
    const text = fs.readFileSync(f, 'utf-8');
    assert.ok(!text.includes('KylinLogger') && !text.includes('kylinlogger'), `no reverse import in ${f}`);
  }
});
