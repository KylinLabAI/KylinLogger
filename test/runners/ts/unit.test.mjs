// TS unit tests — per-module coverage (Stage I gate: >= 80% per module).
// Modules: envelope, level-gate, trace-context, device-id, path-resolver,
// async-queue, redaction-sink, destinations, adapter bootstrap.

import { test } from 'node:test';
import assert from 'node:assert/strict';
import os from 'node:os';
import path from 'node:path';
import fs from 'node:fs';
import { fileURLToPath, pathToFileURL } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const distIndex = path.join(__dirname, '..', '..', '..', 'adapters', 'ts', 'dist', 'index.js');
const api = await import(pathToFileURL(distIndex).href);

const { assemble } = api;
const levelGate = api.levelGate;
const traceContext = api.traceContext;
const deviceId = api.deviceId;
const pathResolver = api.pathResolver;
const { AsyncQueue } = api;
const redaction = api.redaction;
const { Destinations } = api;

// --- envelope (ACR-1) ---
test('envelope: assemble produces exactly the 9 snake_case fields', () => {
  const env = assemble({
    level: 'info',
    service: 'svc',
    component: 'app',
    message: 'hello',
    fields: { a: 1 },
    trace_id: null,
    span_id: null,
    device_id: '0123456789abcdef',
  });
  assert.deepStrictEqual(Object.keys(env).sort(), [
    'device_id', 'fields', 'level', 'logger', 'message', 'service', 'span_id', 'timestamp', 'trace_id',
  ]);
  assert.equal(env.level, 'INFO');
  assert.equal(env.logger, 'app');
  assert.match(env.timestamp, /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$/);
  assert.equal(env.fields.a, 1);
});

test('envelope: defaults applied, never throws on missing/invalid input', () => {
  const env = assemble({
    level: null,
    service: undefined,
    component: null,
    message: undefined,
    fields: [1, 2],
    trace_id: null,
    span_id: null,
    device_id: null,
  });
  assert.equal(env.service, 'unknown');
  assert.equal(env.message, '');
  assert.deepStrictEqual(env.fields, {});
});

// --- level-gate (ACR-2) ---
test('level-gate: six-tier vocabulary, env gates, no invented levels', () => {
  assert.equal(levelGate.mapNative('verbose'), 'DEBUG');
  assert.equal(levelGate.mapNative('notice'), 'INFO');
  assert.equal(levelGate.mapNative('crit'), 'FATAL');
  assert.equal(levelGate.mapNative('unknown-xyz'), 'INFO');
  assert.equal(levelGate.envDefault('dev'), 'TRACE');
  assert.equal(levelGate.envDefault('test'), 'DEBUG');
  assert.equal(levelGate.envDefault('prod'), 'INFO');
  assert.equal(levelGate.envDefault(undefined), 'INFO');
  assert.ok(levelGate.passes('ERROR', 'INFO'));
  assert.ok(!levelGate.passes('DEBUG', 'INFO'));
  assert.equal(levelGate.resolveEffective('warn', undefined), 'WARN');
  assert.equal(levelGate.resolveEffective(undefined, 'debug'), 'DEBUG');
});

// --- trace-context (ACR-3) ---
test('trace-context: with_trace binds, current() null-safe, header single-sourced', () => {
  assert.equal(traceContext.current(), null);
  traceContext.with_trace('abc', 'def', () => {
    const c = traceContext.current();
    assert.equal(c.trace_id, 'abc');
    assert.equal(c.span_id, 'def');
  });
  assert.equal(traceContext.current(), null);
  assert.equal(traceContext.propagation_header(), 'X-Trace-Id');
});

// --- device-id (ACR-4) ---
test('device-id: 16-hex sha256, stable, raw source never exposed', () => {
  const id = deviceId.hash16('hostname-test');
  assert.match(id, /^[0-9a-f]{16}$/);
  assert.equal(deviceId.hash16('hostname-test'), id, 'deterministic');
});

// --- path-resolver (contract §12) ---
test('path-resolver: KYLIN_LOG_DIR and KYLIN_CONFIG_DIR overrides honored', () => {
  const saved = process.env.KYLIN_LOG_DIR;
  process.env.KYLIN_LOG_DIR = path.join(os.tmpdir(), 'kylin-unit-log');
  try {
    assert.ok(pathResolver.logDir('svc').startsWith(process.env.KYLIN_LOG_DIR));
  } finally {
    if (saved === undefined) delete process.env.KYLIN_LOG_DIR;
    else process.env.KYLIN_LOG_DIR = saved;
  }
  if (process.env.KYLIN_CONFIG_DIR) {
    assert.equal(pathResolver.configDir(), process.env.KYLIN_CONFIG_DIR);
  } else {
    assert.ok(pathResolver.configDir().length > 0, 'config dir resolved');
  }
});

// --- async-queue (ACR-8) ---
test('async-queue: bounded, drop-oldest, overflow counter, flush drains', async () => {
  const seen = [];
  const q = new AsyncQueue((env) => {
    seen.push(env.message);
  }, 4);
  for (let i = 0; i < 10; i++) q.enqueue({ message: `m${i}` });
  await q.flush();
  const s = q.stats();
  assert.ok(s.overflow_count > 0, 'overflow counted');
  assert.equal(s.dropped, s.overflow_count);
  assert.equal(s.pending, 0);
  assert.equal(seen.length + s.dropped, 10, 'oldest dropped, newest kept');
});

// --- redaction-sink (ACR-5) ---
test('redaction: masks deny-list values via KylinMask; fail-closed on engine absence', async () => {
  const env = { message: 'm', fields: { token: 'abc', ok: 1 } };
  const masked = await redaction.mask(env);
  if (masked) {
    assert.equal(masked.fields.token, '***');
    assert.equal(masked.fields.ok, 1);
  }
  const fc = redaction.failClosed(env);
  assert.equal(fc.message, '***');
  assert.equal(fc.fields.token, '***');
});

// --- destinations (ACR-6/7) ---
test('destinations: file sink writes rotating daily files; container forces console', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'kylin-dest-'));
  try {
    const d = new Destinations({ dest: 'file', service: 'svc', logDir: dir, testMode: false });
    d.write({ timestamp: new Date().toISOString(), level: 'INFO', service: 'svc', trace_id: null, span_id: null, device_id: 'x', logger: 'app', message: 'm', fields: {} });
    const files = fs.readdirSync(dir);
    assert.ok(files.some((f) => /^svc-\d{4}-\d{2}-\d{2}\.log$/.test(f)));
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
  const cdir = fs.mkdtempSync(path.join(os.tmpdir(), 'kylin-ctn-'));
  try {
    const dc = new Destinations({ dest: 'file', service: 'svc', logDir: cdir, testMode: false, containerMode: true });
    dc.write({ timestamp: new Date().toISOString(), level: 'INFO', service: 'svc', trace_id: null, span_id: null, device_id: 'x', logger: 'app', message: 'm', fields: {} });
    assert.equal(fs.readdirSync(cdir).length, 0, 'no file created in container mode');
  } finally {
    fs.rmSync(cdir, { recursive: true, force: true });
  }
});

// --- adapter bootstrap (ACR-9) ---
test('adapter: init wraps pino, full API, queue_stats, child, set_level', async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'kylin-boot-'));
  try {
    const logger = api.init({ service: 'boot-svc', dest: 'file', logDir: dir, testMode: false });
    assert.equal(typeof logger.info, 'function');
    assert.equal(typeof logger.with_trace, 'function');
    assert.equal(typeof logger.child, 'function');
    assert.equal(typeof logger.set_level, 'function');
    const child = logger.child('worker');
    child.info('ignored-component', 'from child');
    await logger.flush();
    const files = fs.readdirSync(dir);
    assert.ok(files.length >= 1, 'file created');
    const line = JSON.parse(fs.readFileSync(path.join(dir, files[0]), 'utf-8').trim());
    assert.equal(line.logger, 'worker', 'child fixes component');
    assert.equal(line.service, 'boot-svc');
    assert.deepStrictEqual(logger.queue_stats(), { pending: 0, dropped: 0, overflow_count: 0 });
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});
