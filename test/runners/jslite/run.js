// JSLITE conformance suite - every E2E-* case from test/fixtures/conformance.json
// run against the plain-JS adapter with the real KylinMask js-lite engine (SC8).
// Mirrors test/runners/rust/src/main.rs (same groups/indices/assertions) and
// reads the SAME shared fixtures (test/fixtures/conformance.json).
//
// Run: node test/runners/jslite/run.js
// Exit 0 = "JSLITE CONFORMANCE: ALL GREEN", exit 1 = N FAILED.
'use strict';

const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawnSync } = require('node:child_process');

const kylinlogger = require(path.join(__dirname, '..', '..', '..', 'adapters', 'jslite', 'index.js'));
const { init } = kylinlogger;

const __dirname_ = __dirname;
const FIXTURES = JSON.parse(
  fs.readFileSync(path.join(__dirname_, '..', '..', 'fixtures', 'conformance.json'), 'utf-8')
);
const SERVICE = FIXTURES.service;
const ENVELOPE_FIELDS = FIXTURES.envelope_fields;
// KylinMask is the BINARY package in the gitignored vendor cache (node_modules-style),
// provisioned by `python tools/build.py kylinmask-pull`; KYLINMASK_DIR overrides it.
const DEFAULT_KM_DIR = path.join(__dirname_, '..', '..', '..', 'vendor', 'kylinmask');

// ---------------------------------------------------------------------------
// Tiny helpers
// ---------------------------------------------------------------------------

function matchesTimestamp(s) {
  return typeof s === 'string' && /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$/.test(s);
}

function matchesDeviceId(s) {
  return typeof s === 'string' && /^[0-9a-f]{16}$/.test(s);
}

// Order-insensitive JSON value equality (objects compare by key set + values).
function valEq(a, b) {
  if (a === b) return true;
  if (a === null || b === null) return a === b;
  if (typeof a !== 'object' || typeof b !== 'object') return a === b;
  if (Array.isArray(a) || Array.isArray(b)) {
    return (
      Array.isArray(a) && Array.isArray(b) && a.length === b.length && a.every((v, i) => valEq(v, b[i]))
    );
  }
  const ka = Object.keys(a);
  const kb = Object.keys(b);
  if (ka.length !== kb.length) return false;
  return ka.every((k) => Object.prototype.hasOwnProperty.call(b, k) && valEq(a[k], b[k]));
}

function isLogFile(name) {
  if (name.endsWith('.log')) return true;
  const idx = name.lastIndexOf('.log.');
  if (idx >= 0) return /^\d+$/.test(name.slice(idx + 5));
  return false;
}

// Recursively read all JSON envelope lines from every rotating log file under
// `dir` (never config records such as device_id.json), oldest first.
function readAllLines(dir) {
  const lines = [];
  if (!fs.existsSync(dir)) return lines;
  const walk = (d) => {
    let entries = [];
    try {
      entries = fs.readdirSync(d, { withFileTypes: true });
    } catch {
      return;
    }
    for (const e of entries) {
      const p = path.join(d, e.name);
      if (e.isDirectory()) {
        walk(p);
        continue;
      }
      if (!isLogFile(e.name)) continue;
      let text = '';
      try {
        text = fs.readFileSync(p, 'utf-8');
      } catch {
        continue;
      }
      for (const raw of text.split(/\r?\n/)) {
        const t = raw.trim();
        if (!t) continue;
        try {
          lines.push(JSON.parse(t));
        } catch {
          /* skip non-JSON */
        }
      }
    }
  };
  walk(dir);
  lines.sort((a, b) => String(a.timestamp).localeCompare(String(b.timestamp)));
  return lines;
}

function assertEnvelope(actual, expected) {
  if (actual === null || typeof actual !== 'object' || Array.isArray(actual)) {
    throw new Error('actual line is not an object');
  }
  for (const k of Object.keys(expected)) {
    const ev = expected[k];
    if (!(k in actual)) throw new Error('missing envelope field ' + k);
    if (k === 'timestamp' && ev === '<TS>') {
      if (!matchesTimestamp(actual[k])) throw new Error('timestamp format: ' + actual[k]);
      continue;
    }
    if (k === 'device_id' && ev === '<DEVICE_ID>') {
      if (!matchesDeviceId(actual[k])) throw new Error('device_id pattern: ' + actual[k]);
      continue;
    }
    if (!valEq(actual[k], ev)) {
      throw new Error(
        'envelope field ' + k + ': got ' + JSON.stringify(actual[k]) + ', want ' + JSON.stringify(ev)
      );
    }
  }
  const keys = Object.keys(actual).slice().sort();
  const want = ENVELOPE_FIELDS.slice().sort();
  if (keys.length !== want.length) {
    throw new Error('envelope has ' + keys.length + ' fields, want ' + want.length);
  }
  for (let i = 0; i < keys.length; i++) {
    if (keys[i] !== want[i]) throw new Error('unexpected envelope key ' + keys[i]);
  }
}

function noRaw(text, values, label) {
  for (const v of values) {
    if (text.includes(String(v))) {
      throw new Error(label + ': raw value leaked -> ' + String(v).slice(0, 32));
    }
  }
}

function assertEq(a, b, what) {
  if (a !== b) {
    throw new Error(what + ': ' + JSON.stringify(a) + ' != ' + JSON.stringify(b));
  }
}

function assertTrue(cond, what) {
  if (!cond) throw new Error(String(what));
}

// ---------------------------------------------------------------------------
// Workspace + env handling
// ---------------------------------------------------------------------------

let runCounter = 0;

// Fresh run-scoped workspace; sets KYLIN_CONFIG_DIR + KYLIN_TEST_MODE=0.
function workspace() {
  const n = runCounter++;
  const runId = 'run-' + Date.now() + '-' + process.pid + '-' + n;
  const root = path.join(os.tmpdir(), 'kylinlogger', runId);
  fs.mkdirSync(root, { recursive: true });
  process.env.KYLIN_CONFIG_DIR = path.join(root, 'config');
  process.env.KYLIN_TEST_MODE = '0';
  return root;
}

// Set/restore env vars around fn (sequential runner; guards restore always).
// A null/undefined value means "delete the var" (mirror of the Rust with_env).
async function withEnv(pairs, fn) {
  const saved = pairs.map(([k]) => [k, process.env[k]]);
  for (const [k, v] of pairs) {
    if (v === null || v === undefined) delete process.env[k];
    else process.env[k] = String(v);
  }
  try {
    return await fn();
  } finally {
    for (const [k, v] of saved) {
      if (v === undefined) delete process.env[k];
      else process.env[k] = v;
    }
  }
}

// ---------------------------------------------------------------------------
// Child-mode entry points (cross-process checks: device stability, container
// stdout capture - the runner cannot redirect its own stdout in-process).
// ---------------------------------------------------------------------------

async function childMain(mode) {
  switch (mode) {
    case 'device_probe': {
      process.stdout.write('DEVICE:' + kylinlogger.deviceId.current());
      return;
    }
    case 'ctn_console': {
      const ws = process.env.KYLIN_CTN_DIR || '';
      const logger = init({
        service: SERVICE,
        dest: 'file',
        logDir: ws,
        testMode: false,
      });
      logger.info('app', 'container line');
      await logger.flush();
      return;
    }
    case 'ctn_fallback': {
      const ws = process.env.KYLIN_CTN_DIR || '';
      const logger = init({
        service: SERVICE,
        dest: 'file',
        logDir: ws,
        testMode: false,
      });
      logger.info('app', 'fallback line');
      await logger.flush();
      return;
    }
    default:
      process.exit(2);
  }
}

function spawnChild(mode, extra) {
  const env = Object.assign({}, process.env, { KYLIN_CONFORM_CHILD: mode, KYLIN_TEST_MODE: '0' });
  for (const [k, v] of extra) {
    if (v === null || v === undefined) delete env[k];
    else env[k] = String(v);
  }
  const out = spawnSync(process.execPath, [__filename], {
    env,
    encoding: 'utf-8',
    timeout: 60000,
  });
  if (out.error) throw new Error('spawn ' + mode + ': ' + out.error.message);
  if (out.status !== 0) throw new Error('spawn ' + mode + ' exited ' + out.status + ': ' + out.stderr);
  return out;
}

// ---------------------------------------------------------------------------
// Harness
// ---------------------------------------------------------------------------

const failures = [];

function check(name, fn) {
  return Promise.resolve()
    .then(fn)
    .then(
      () => {
        console.log('  PASS ' + name);
      },
      (e) => {
        console.log('  FAIL ' + name + ': ' + e.message);
        failures.push(name + ': ' + e.message);
      }
    );
}

// ---------------------------------------------------------------------------
// The suite
// ---------------------------------------------------------------------------

async function runSuite() {
  // The whole suite runs against the real KylinMask engine (SC8).
  process.env.KYLINMASK_DIR = process.env.KYLINMASK_DIR || DEFAULT_KM_DIR;

  // --------------------------------------------------------------- E1
  await check('E2E-ENV-1 [core]', async () => {
    const c = FIXTURES.cases.envelope[0];
    const ws = workspace();
    const logger = init({ service: SERVICE, dest: 'file', logDir: ws, testMode: false });
    logger.info(c.component, c.message, c.fields);
    await logger.flush();
    const lines = readAllLines(ws);
    assertEq(lines.length, 1, 'one envelope line');
    assertEnvelope(lines[0], c.expected);
  });

  await check('E2E-ENV-2 [full]', async () => {
    const c = FIXTURES.cases.envelope[1];
    const ws = workspace();
    const logger = init({ service: SERVICE, dest: 'file', logDir: ws, testMode: false });
    logger.warn(c.component, c.message, c.fields);
    await logger.flush();
    const lines = readAllLines(ws);
    assertEq(lines.length, 1, 'one envelope line');
    assertEnvelope(lines[0], c.expected);
    assertTrue(
      valEq(lines[0].fields.nested, { region: 'cn-east', attempts: 3 }),
      'nested fields preserved'
    );
    assertTrue(matchesTimestamp(lines[0].timestamp), 'timestamp pattern');
  });

  // --------------------------------------------------------------- E2
  await check('E2E-LVL-1 [core]', async () => {
    const c = FIXTURES.cases['level-gate'][0];
    const ws = workspace();
    await withEnv([['KYLIN_LOG_LEVEL', 'info']], async () => {
      const logger = init({ service: SERVICE, dest: 'file', logDir: ws, testMode: false });
      for (const call of c.calls) {
        logger.log(call.level, call.component, call.message);
      }
      await logger.flush();
      const lines = readAllLines(ws);
      for (const call of c.calls) {
        const msg = call.message;
        const present = lines.some((l) => l.message === msg);
        assertEq(present, call.emitted, msg + ' emitted=' + call.emitted);
      }
    });
  });

  await check('E2E-LVL-2 [full]', async () => {
    const c = FIXTURES.cases['level-gate'][1];
    const ws = workspace();
    const logger = init({ service: SERVICE, dest: 'file', logDir: ws, testMode: false, level: 'warn' });
    const calls = c.calls;
    logger.debug(calls[0].component, calls[0].message);
    await logger.flush();
    assertEq(readAllLines(ws).length, 0, 'debug dropped under warn gate');
    logger.set_level('debug');
    logger.debug(calls[0].component, calls[0].message);
    logger.trace(calls[1].component, calls[1].message);
    await logger.flush();
    const lines = readAllLines(ws);
    const m0 = calls[0].message;
    const m1 = calls[1].message;
    assertTrue(lines.some((l) => l.message === m0), 'debug emitted after set_level');
    assertTrue(!lines.some((l) => l.message === m1), 'trace still dropped');
  });

  await check('E2E-LVL-3 [full]', async () => {
    const c = FIXTURES.cases['level-gate'][2];
    const mapped = kylinlogger.levelGate.mapNative(c.unknown_level);
    assertEq(mapped, c.expect_maps_to, 'map_native');
    assertTrue(
      FIXTURES.envelope_levels.some((l) => l === mapped),
      'no invented level'
    );
  });

  // --------------------------------------------------------------- E3
  await check('E2E-TRC-1 [core]', async () => {
    const ws = workspace();
    const logger = init({ service: SERVICE, dest: 'file', logDir: ws, testMode: false });
    const tid = 'a'.repeat(32);
    logger.with_trace(tid, null, () => logger.info('app', 'inside'));
    logger.info('app', 'outside');
    await logger.flush();
    const lines = readAllLines(ws);
    const inside = lines.find((l) => l.message === 'inside');
    const outside = lines.find((l) => l.message === 'outside');
    assertTrue(!!inside, 'inside line present');
    assertTrue(!!outside, 'outside line present');
    assertEq(inside.trace_id, tid, 'inside trace_id');
    assertEq(inside.span_id, null, 'inside span_id');
    assertEq(outside.trace_id, null, 'outside trace_id');
    assertEq(outside.span_id, null, 'outside span_id');
  });

  await check('E2E-TRC-2 [full]', async () => {
    const ws = workspace();
    const logger = init({ service: SERVICE, dest: 'file', logDir: ws, testMode: false });
    assertEq(kylinlogger.traceContext.propagation_header(), 'X-Trace-Id', 'single-sourced header name');
    const tid = 'b'.repeat(32);
    const span = 'c'.repeat(16);
    logger.with_trace(tid, span, () => logger.info('server', 'handled request'));
    await logger.flush();
    const line = readAllLines(ws).find((l) => l.message === 'handled request');
    assertTrue(!!line, 'server line present');
    assertEq(line.trace_id, tid, 'server trace_id');
    assertEq(line.span_id, span, 'server span_id');
  });

  await check('E2E-TRC-3 [full]', async () => {
    const c = FIXTURES.cases['trace-context'][1];
    const ws = workspace();
    const logger = init({ service: SERVICE, dest: 'file', logDir: ws, testMode: false });
    const tid = 'd'.repeat(32);
    const childSpan = c.child_span_id;
    logger.with_trace(tid, null, () => {
      logger.with_trace(tid, childSpan, () => logger.info('app', 'nested'));
    });
    await logger.flush();
    const line = readAllLines(ws).find((l) => l.message === 'nested');
    assertTrue(!!line, 'nested line present');
    assertEq(line.trace_id, tid, 'nested trace_id');
    assertEq(line.span_id, childSpan, 'nested span_id');
  });

  // --------------------------------------------------------------- E4
  await check('E2E-DEV-1 [core]', async () => {
    const ws = workspace();
    const configDir = path.join(ws, 'config');
    const probe = () => {
      const out = spawnChild('device_probe', [['KYLIN_CONFIG_DIR', configDir]]);
      const idx = out.stdout.indexOf('DEVICE:');
      if (idx < 0) throw new Error('device probe output');
      return out.stdout.slice(idx + 7).trim();
    };
    const id1 = probe();
    const id2 = probe();
    assertTrue(matchesDeviceId(id1), 'device_id pattern');
    assertEq(id2, id1, 'same persisted device_id across processes');
  });

  await check('E2E-DEV-2 [full]', async () => {
    const ws = workspace();
    const logger = init({ service: SERVICE, dest: 'file', logDir: ws, testMode: false });
    logger.info('app', 'hello');
    await logger.flush();
    const line = readAllLines(ws)[0];
    assertTrue(!!line, 'line present');
    assertTrue(matchesDeviceId(line.device_id), 'device_id pattern');
    const host = process.env.COMPUTERNAME || process.env.HOSTNAME || '';
    if (host) noRaw(JSON.stringify(line), [host], 'device-id');
  });

  // --------------------------------------------------------------- E5
  await check('E2E-RED-1 [core]', async () => {
    const c = FIXTURES.cases.redaction[0];
    const ws = workspace();
    const logger = init({ service: SERVICE, dest: 'file', logDir: ws, testMode: false });
    logger.info(c.component, c.message, c.fields);
    await logger.flush();
    const lines = readAllLines(ws);
    assertEq(lines.length, 1, 'one line');
    assertEnvelope(lines[0], c.expected);
    noRaw(JSON.stringify(lines[0]), c.forbidden_raw_values, 'redaction');
  });

  await check('E2E-RED-2 [core]', async () => {
    const c = FIXTURES.cases.redaction[1];
    const ws = workspace();
    const logger = init({ service: SERVICE, dest: 'file', logDir: ws, testMode: false });
    logger.error(c.component, c.message, c.fields);
    await logger.flush();
    const text = readAllLines(ws)
      .map((l) => JSON.stringify(l))
      .join('\n');
    noRaw(text, c.forbidden_raw_values, 'no-leak');
  });

  await check('E2E-RED-3 [full]', async () => {
    const c = FIXTURES.cases.redaction[2];
    const ws = workspace();
    await withEnv([['KYLINMASK_DIR', null], ['KYLINMASK_PROFILE', null], ['KYLINMASK_JSLITE_DIR', null]], async () => {
      const logger = init({ service: SERVICE, dest: 'file', logDir: ws, testMode: false });
      logger.info(c.component, c.message, c.fields);
      await logger.flush();
      const lines = readAllLines(ws);
      const text = lines
        .map((l) => JSON.stringify(l))
        .join('\n');
      noRaw(text, ['raw-secret-xyz'], 'fail-closed');
      for (const l of lines) {
        if (l.fields && l.fields.token !== undefined) {
          assertEq(l.fields.token, '***', 'fail-closed placeholder');
        }
      }
    });
  });

  // --------------------------------------------------------------- E10
  await check('E2E-QUE-1 [core]', async () => {
    const ws = workspace();
    const logger = init({ service: SERVICE, dest: 'file', logDir: ws, testMode: false });
    const burst = 200;
    const t0 = Date.now();
    for (let i = 0; i < burst; i++) logger.info('app', 'burst-' + i);
    const elapsedMs = Date.now() - t0;
    assertTrue(elapsedMs < 2000, 'enqueue never blocks');
    await logger.flush();
    const stats = logger.queue_stats();
    const lines = readAllLines(ws);
    assertEq(lines.length, burst - stats.dropped, 'oldest dropped counted');
    assertEq(stats.dropped, stats.overflow_count, 'dropped == overflow_count');
  });

  await check('E2E-QUE-2 [full]', async () => {
    const ws = workspace();
    const logger = init({ service: SERVICE, dest: 'file', logDir: ws, testMode: false });
    for (let i = 0; i < 25; i++) logger.info('app', 'flush-' + i);
    await logger.flush();
    assertEq(readAllLines(ws).length, 25, 'all flushed lines reached destination');
  });

  // --------------------------------------------------------------- E6
  await check('E2E-ROT-1 [core]', async () => {
    const c = FIXTURES.cases['destinations-rotation'][0];
    const ws = workspace();
    const logger = init({ service: SERVICE, dest: c.dest, logDir: ws, testMode: false });
    for (let i = 0; i < 20; i++) logger.info('app', 'rot-' + i);
    await logger.flush();
    const keep = c.keep;
    let files = [];
    try {
      files = fs.readdirSync(ws).filter((n) => isLogFile(n));
    } catch {
      files = [];
    }
    assertTrue(files.length > 0, 'daily log file created');
    assertTrue(files.length <= keep, 'keep <= ' + keep);
    assertTrue(readAllLines(ws).length >= 20, 'all 20 lines landed');
  });

  await check('E2E-ROT-2 [full]', async () => {
    const ws = workspace();
    const custom = path.join(ws, 'custom-logs');
    const logger = init({ service: SERVICE, dest: 'file', logDir: custom, testMode: false });
    logger.info('app', 'custom dir');
    await logger.flush();
    const today = kylinlogger.envelope.isoDate(new Date());
    assertTrue(fs.existsSync(path.join(custom, SERVICE + '-' + today + '.log')), 'override dir used');
  });

  // --------------------------------------------------------------- E7
  await check('E2E-CTN-1 [core]', async () => {
    const ws = workspace();
    const out = spawnChild('ctn_console', [['KYLIN_CONTAINER', '1'], ['KYLIN_CTN_DIR', ws]]);
    const envelope = out.stdout
      .split(/\r?\n/)
      .map((l) => {
        try {
          return JSON.parse(l);
        } catch {
          return null;
        }
      })
      .filter((v) => v && v.message === 'container line');
    assertTrue(envelope.length > 0, 'envelope line on stdout');
    let hasLog = false;
    try {
      hasLog = fs.readdirSync(ws).some((f) => isLogFile(f));
    } catch {
      hasLog = false;
    }
    assertTrue(!hasLog, 'no log file created in container');
  });

  await check('E2E-CTN-2 [full]', async () => {
    const ws = workspace();
    const out = spawnChild('ctn_fallback', [
      ['KYLIN_CONTAINER', '1'],
      ['KYLIN_LOG_DEST', 'file'],
      ['KYLIN_CTN_DIR', ws],
    ]);
    const envelope = out.stdout
      .split(/\r?\n/)
      .map((l) => {
        try {
          return JSON.parse(l);
        } catch {
          return null;
        }
      })
      .filter((v) => v && v.message === 'fallback line');
    assertTrue(envelope.length > 0, 'record not lost - console fallback');
  });

  // --------------------------------------------------------------- E8
  await check('E2E-TST-1 [core]', async () => {
    const ws = workspace();
    const runId = 'tst-' + process.pid;
    const realDir = path.join(ws, 'real-dir');
    const runRoot = path.join(os.tmpdir(), 'kylinlogger', runId);
    fs.rmSync(runRoot, { recursive: true, force: true });
    await withEnv([['KYLIN_TEST_MODE', '1'], ['KYLIN_TEST_RUN_ID', runId]], async () => {
      const logger = init({ service: SERVICE, dest: 'file', logDir: realDir, testMode: true });
      logger.info('app', 'test mode line');
      await logger.flush();
    });
    assertTrue(!fs.existsSync(realDir), 'real log dir untouched');
    assertTrue(fs.existsSync(runRoot), 'temp run dir exists under {temp}/kylinlogger/');
  });

  await check('E2E-TST-2 [full]', async () => {
    const c = FIXTURES.cases['test-mode'][1];
    const runId = 'tst-' + process.pid;
    const runRoot = path.join(os.tmpdir(), 'kylinlogger', runId);
    fs.rmSync(runRoot, { recursive: true, force: true });
    await withEnv([['KYLIN_TEST_MODE', '1'], ['KYLIN_TEST_RUN_ID', runId]], async () => {
      const logger = init({ service: SERVICE, dest: 'file', testMode: true });
      logger.info('app', 'masked in test', c.fields);
      await logger.flush();
    });
    const text = readAllLines(runRoot)
      .map((l) => JSON.stringify(l))
      .join('\n');
    noRaw(text, ['test-secret-1', '13800000000'], 'test-mode redaction');
  });

  // --------------------------------------------------------------- E11
  await check('E2E-BST-1 [core]', async () => {
    const ws = workspace();
    const logger = init({ service: SERVICE, dest: 'file', logDir: ws, testMode: false });
    // exactly the app's pre-existing statements - only init changed (ACR-9)
    logger.info('app', 'user updated');
    logger.error('app', 'boom', { code: 500 });
    await logger.flush();
    const lines = readAllLines(ws);
    assertEq(lines.length, 2, 'two lines');
    assertEq(lines[0].message, 'user updated', 'line 0 message');
    assertEq(lines[1].message, 'boom', 'line 1 message');
    assertEq(lines[1].fields.code, 500, 'fields.code');
    for (const l of lines) {
      for (const field of ENVELOPE_FIELDS) {
        assertTrue(field in l, 'line has field ' + field);
      }
    }
  });

  await check('E2E-BST-2 [full]', async () => {
    const runId = 'tst-' + process.pid;
    const runRoot = path.join(os.tmpdir(), 'kylinlogger', runId);
    fs.rmSync(runRoot, { recursive: true, force: true });
    await withEnv(
      [
        ['KYLIN_TEST_MODE', '1'],
        ['KYLIN_TEST_RUN_ID', runId],
        ['KYLIN_LOG_LEVEL', null],
        ['KYLIN_LOG_DEST', null],
      ],
      async () => {
        const logger = init({ service: SERVICE });
        logger.info('app', 'defaults work');
        logger.debug('app', 'dropped at info gate');
        await logger.flush();
      }
    );
    const lines = readAllLines(runRoot);
    const hit = lines.find((l) => l.message === 'defaults work');
    assertTrue(!!hit, 'default init logs via env-derived dest');
    assertEq(hit.level, 'INFO', 'default level = info');
    assertTrue(!lines.some((l) => l.message === 'dropped at info gate'), 'info gate default');
  });

  await check('E2E-BST-3 [full]', async () => {
    // one-way dependency: KylinLogger imports KylinMask; no reverse import.
    const kmRoot = process.env.KYLINMASK_DIR;
    if (!kmRoot) throw new Error('KYLINMASK_DIR unset');
    const root = path.resolve(kmRoot);
    const skip = ['target', 'node_modules', '.git'];
    let scanned = 0;
    const stack = [root];
    while (stack.length > 0) {
      if (scanned > 300) break;
      const d = stack.pop();
      let entries = [];
      try {
        entries = fs.readdirSync(d, { withFileTypes: true });
      } catch {
        continue;
      }
      for (const e of entries) {
        const p = path.join(d, e.name);
        if (e.isDirectory()) {
          if (skip.includes(e.name)) continue;
          stack.push(p);
        } else if (
          e.name.endsWith('.rs') ||
          e.name.endsWith('.toml') ||
          e.name.endsWith('.go') ||
          e.name.endsWith('.py') ||
          e.name.endsWith('.ts') ||
          e.name.endsWith('.js') ||
          e.name.endsWith('.json')
        ) {
          let text = '';
          try {
            text = fs.readFileSync(p, 'utf-8');
          } catch {
            continue;
          }
          if (text.toLowerCase().includes('kylinlogger')) {
            throw new Error('reverse import in ' + p);
          }
          scanned += 1;
        }
      }
    }
    assertTrue(scanned > 0, 'KylinMask sources scanned');
  });

  // -----------------------------------------------------------------
  console.log('');
  if (failures.length === 0) {
    console.log('JSLITE CONFORMANCE: ALL GREEN');
    return 0;
  }
  console.log('JSLITE CONFORMANCE: ' + failures.length + ' FAILED');
  for (const f of failures) {
    console.log('  - ' + f);
  }
  return 1;
}

// ---------------------------------------------------------------------------
// Entry
// ---------------------------------------------------------------------------

if (process.env.KYLIN_CONFORM_CHILD) {
  childMain(process.env.KYLIN_CONFORM_CHILD).then(
    () => process.exit(0),
    (e) => {
      console.error('child failed: ' + (e && e.stack ? e.stack : e));
      process.exit(2);
    }
  );
} else {
  runSuite().then(
    (code) => process.exit(code),
    (e) => {
      console.error('suite failed: ' + (e && e.stack ? e.stack : e));
      process.exit(1);
    }
  );
}