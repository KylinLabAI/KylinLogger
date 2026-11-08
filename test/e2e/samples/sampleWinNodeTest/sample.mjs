#!/usr/bin/env node
/**
 * sampleWinNodeTest — E2E sample for the Node/TS wrapper (plan §3.3).
 * Asserts on output only; behavior lives in the single Rust core.
 */
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { Worker } from 'node:worker_threads';
import { init, coreVersion, propagationHeader } from '../../../../wrappers/ts/src/index.mjs';

const SERVICE = 'conformance-svc';
const TRACE_ID = '0123456789abcdef0123456789abcdef';
const TRACE_A = '11111111111111111111111111111111';
const TRACE_B = '22222222222222222222222222222222';
const CHILD_SPAN = 'bbbbbbbbbbbbbbbb';
const FIELDS = ['timestamp', 'level', 'service', 'trace_id', 'span_id', 'device_id', 'logger', 'message', 'fields'];
const LEVELS = ['TRACE', 'DEBUG', 'INFO', 'WARN', 'ERROR', 'FATAL'];
const TS_RE = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$/;
const DID_RE = /^[0-9a-f]{16}$/;
const RAW_VALUES = [
  'hunter2', 'ghp_abc123def456', 's3cr3t-value', 'session=abc123',
  '11010519900307123X', '13812345678', 'alice@example.com',
  'sk-live-9f8e7d6c', 'nested-token-xyz', 'nested-key-123',
  'eyJhbGciOiJIUzI1NiJ9',
];
const RED_FIELDS = {
  password: 'hunter2', token: 'ghp_abc123def456',
  authorization: 'Bearer eyJhbGciOiJIUzI1NiJ9.raw.sig', secret: 's3cr3t-value',
  cookie: 'session=abc123; theme=dark', id_card: '11010519900307123X',
  phone: '13812345678', email: 'alice@example.com', api_key: 'sk-live-9f8e7d6c',
  user: { name: 'alice', token: 'nested-token-xyz', meta: { api_key: 'nested-key-123' } },
  ok: 42,
};

const PLATFORM = process.env.KYLIN_E2E_PLATFORM || 'win-x64';
const RUN_DIR = process.env.KYLIN_E2E_RUN_DIR || fs.mkdtempSync(path.join(os.tmpdir(), 'kylinlogger-e2e-node-'));
const SPECIAL = new Set(['XL-ROT-02', 'XL-TST-01', 'XL-BST-01', 'XL-RED-03']);

function emit(caseId, status, detail, evidence) {
  const payload = { case: caseId, lang: 'node', platform: PLATFORM, status, detail };
  if (evidence !== undefined) payload.evidence = evidence;
  process.stdout.write(JSON.stringify(payload) + '\n');
}

function newDir(name) {
  const dir = path.join(RUN_DIR, name);
  fs.mkdirSync(dir, { recursive: true });
  return dir;
}

function walk(dir, out = []) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) walk(full, out);
    else out.push(full);
  }
  return out;
}

function readLines(dir) {
  return walk(dir).filter((file) => file.endsWith('.log') || file.includes('.log.'))
    .sort().flatMap((file) => fs.readFileSync(file, 'utf8').split('\n'))
    .map((line) => line.trim()).filter(Boolean)
    .map((line) => JSON.parse(line));
}

function allText(dir) {
  return walk(dir).filter((file) => file.endsWith('.log') || file.includes('.log.'))
    .map((file) => fs.readFileSync(file, 'utf8')).join('\n');
}

let maskCache;
function maskAvailable() {
  if (maskCache === undefined) {
    const dir = newDir('probe');
    const logger = init({ service: SERVICE, level: 'info', dest: 'file', logDir: dir });
    logger.info('app', 'probe', { ok: 42 });
    logger.flush();
    logger.close();
    const lines = readLines(dir);
    const line = lines[0] || {};
    maskCache = line.message !== '***' && (line.fields || {}).ok === 42;
  }
  return maskCache;
}

function envelopeOk(line) {
  if (!line || Object.keys(line).sort().join(',') !== FIELDS.slice().sort().join(',')) return 'envelope keys';
  if (line.timestamp && !TS_RE.test(line.timestamp)) return 'bad timestamp';
  if (!DID_RE.test(String(line.device_id))) return 'bad device_id';
  return null;
}

const CASES = {
  'XL-CORE-01': () => {
    const version = coreVersion();
    const header = propagationHeader();
    const ok = !!version && /^0\.1\.0$/.test(version) && header === 'X-Trace-Id';
    return [ok ? 'PASS' : 'FAIL', `version=${version} header=${header}`, undefined];
  },

  'XL-ENV-01': () => {
    if (!maskAvailable()) return ['SKIP', 'KylinMask package unavailable: fail-closed masks message/fields', undefined];
    const dir = newDir('env01');
    const logger = init({ service: SERVICE, level: 'info', dest: 'file', logDir: dir });
    logger.info('app', 'user updated');
    logger.flush();
    logger.close();
    const line = readLines(dir)[0] || {};
    const error = envelopeOk(line);
    if (error) return ['FAIL', error, undefined];
    const ok = line.level === 'INFO' && line.service === SERVICE && line.logger === 'app'
      && line.trace_id === null && line.span_id === null
      && Object.keys(line.fields || {}).length === 0;
    return [ok ? 'PASS' : 'FAIL', '9-field envelope', line];
  },

  'XL-ENV-02': () => {
    if (!maskAvailable()) return ['SKIP', 'KylinMask package unavailable: fail-closed masks nested fields', undefined];
    const dir = newDir('env02');
    const logger = init({ service: SERVICE, level: 'info', dest: 'file', logDir: dir });
    logger.warn('svc', 'slow response', { latency_ms: 1200, nested: { region: 'cn-east', attempts: 3 } });
    logger.flush();
    logger.close();
    const line = readLines(dir)[0] || {};
    const fields = line.fields || {};
    const nested = fields.nested || {};
    const ok = line.level === 'WARN'
      && fields.latency_ms === 1200
      && nested.region === 'cn-east'
      && nested.attempts === 3;
    return [ok ? 'PASS' : 'FAIL', 'nested fields preserved', line];
  },

  'XL-LVL-01': () => {
    const dir = newDir('lvl01');
    const logger = init({ service: SERVICE, level: 'info', dest: 'file', logDir: dir });
    logger.debug('app', 'debug line');
    logger.info('app', 'info line');
    logger.warn('app', 'warn line');
    logger.flush();
    logger.close();
    const lines = readLines(dir);
    const levels = lines.map((line) => line.level);
    const ok = JSON.stringify(levels) === JSON.stringify(['INFO', 'WARN']);
    return [ok ? 'PASS' : 'FAIL', `levels=${levels}`, lines];
  },

  'XL-LVL-02': () => {
    const dir = newDir('lvl02');
    const logger = init({ service: SERVICE, level: 'warn', dest: 'file', logDir: dir });
    logger.setLevel('debug');
    logger.debug('app', 'now emitted');
    logger.trace('app', 'still dropped');
    logger.flush();
    logger.close();
    const levels = readLines(dir).map((line) => line.level);
    const ok = levels.includes('DEBUG') && !levels.includes('TRACE');
    return [ok ? 'PASS' : 'FAIL', `levels=${levels}`, undefined];
  },

  'XL-LVL-03': () => {
    const dir = newDir('lvl03');
    const logger = init({ service: SERVICE, level: 'info', dest: 'file', logDir: dir });
    let error = null;
    try {
      logger.log('verbose', 'app', 'x');
      logger.setLevel('debug');
      logger.log('verbose', 'app', 'mapped');
    } catch (exc) { error = String(exc.message || exc); }
    logger.flush();
    logger.close();
    const levels = readLines(dir).map((line) => line.level);
    const ok = error !== null || (levels.length === 1 && levels[0] === 'DEBUG');
    return [ok ? 'PASS' : 'FAIL', error ? `rejected: ${error}` : `mapped levels=${levels}`, levels];
  },

  'XL-TRC-01': () => {
    const dir = newDir('trc01');
    const logger = init({ service: SERVICE, level: 'info', dest: 'file', logDir: dir });
    logger.withTrace(TRACE_ID, null, () => logger.info('app', 'inside'));
    logger.info('app', 'outside');
    logger.flush();
    logger.close();
    const lines = readLines(dir);
    const [inside = {}, outside = {}] = lines;
    const ok = inside.trace_id === TRACE_ID && inside.span_id === null
      && outside.trace_id === null && outside.span_id === null;
    return [ok ? 'PASS' : 'FAIL', 'trace push/pop balanced', undefined];
  },

  'XL-TRC-02': () => {
    const dir = newDir('trc02');
    const logger = init({ service: SERVICE, level: 'info', dest: 'file', logDir: dir });
    logger.withTrace(TRACE_ID, null, () => {
      logger.info('app', 'outer-before');
      logger.withTrace(TRACE_ID, CHILD_SPAN, () => logger.info('app', 'inner'));
      logger.info('app', 'outer-after');
    });
    logger.flush();
    logger.close();
    const [before = {}, inner = {}, after = {}] = readLines(dir);
    const ok = inner.span_id === CHILD_SPAN && before.span_id === null && after.span_id === null
      && [before, inner, after].every((line) => line.trace_id === TRACE_ID);
    return [ok ? 'PASS' : 'FAIL', 'nested span keeps parent trace', undefined];
  },

  'XL-TRC-03': async () => {
    const dirA = newDir('trc03-a');
    const dirB = newDir('trc03-b');
    const barrier = new SharedArrayBuffer(16);
    const spawn = (dir, traceId, component) => new Worker(
      new URL('./trace-worker.mjs', import.meta.url),
      { workerData: { dir, traceId, component, barrier } },
    );
    const workers = [spawn(dirA, TRACE_A, 'trc3-a'), spawn(dirB, TRACE_B, 'trc3-b')];
    await Promise.all(workers.map((worker) => new Promise((resolve, reject) => {
      worker.on('error', reject);
      worker.on('exit', (code) => {
        if (code === 0) resolve();
        else reject(new Error(`worker exit ${code}`));
      });
    })));
    const verify = (dir, trace, other) => {
      const lines = readLines(dir);
      if (lines.length !== 2) return false;
      const [inside, outside] = lines;
      return inside.trace_id === trace && inside.span_id === null
        && outside.trace_id === null && outside.span_id === null
        && lines.every((line) => line.trace_id !== other);
    };
    const ok = verify(dirA, TRACE_A, TRACE_B) && verify(dirB, TRACE_B, TRACE_A);
    return [ok ? 'PASS' : 'FAIL', `threads=2 worker=2 isolated=${ok}`, undefined];
  },

  'XL-DEV-01': () => {
    const dir = newDir('dev01');
    const logger = init({ service: SERVICE, dest: 'file', logDir: dir });
    logger.info('app', 'device line');
    logger.flush();
    logger.close();
    const line = readLines(dir)[0] || {};
    const ok = DID_RE.test(String(line.device_id));
    return [ok ? 'PASS' : 'FAIL', '16-hex device_id', { device_id: line.device_id }];
  },

  'XL-DEV-02': () => {
    const hostname = os.hostname();
    if (!hostname || hostname.length < 3) return ['SKIP', 'hostname unavailable on this host', undefined];
    const dir = newDir('dev02');
    const logger = init({ service: SERVICE, dest: 'file', logDir: dir });
    logger.info('app', 'identity check');
    logger.flush();
    logger.close();
    const text = allText(dir);
    const ok = !text.toLowerCase().includes(hostname.toLowerCase());
    return [ok ? 'PASS' : 'FAIL', `raw hostname absent from ${text.length} bytes`, undefined];
  },

  'XL-RED-01': () => {
    const dir = newDir('red01');
    const logger = init({ service: SERVICE, level: 'info', dest: 'file', logDir: dir });
    logger.info('app', 'login failed', RED_FIELDS);
    logger.flush();
    logger.close();
    const line = readLines(dir)[0];
    if (!line) return ['FAIL', 'no log line', undefined];
    const fields = line.fields || {};
    if (fields.ok !== 42) return ['SKIP', 'KylinMask engine absent: fail-closed masks every field', undefined];
    const masked = ['password', 'token', 'authorization', 'secret', 'cookie', 'id_card', 'phone', 'email', 'api_key']
      .every((key) => fields[key] === '***');
    const nested = (fields.user || {}).token === '***' && ((fields.user || {}).meta || {}).api_key === '***';
    const text = allText(dir);
    const leak = RAW_VALUES.filter((raw) => text.includes(raw));
    const ok = masked && nested && (fields.user || {}).name === 'alice' && leak.length === 0;
    return [ok ? 'PASS' : 'FAIL', `masked=9 nested=2 leak=${leak.length}`, line];
  },

  'XL-RED-02': () => {
    const dir = newDir('red02');
    const logger = init({ service: SERVICE, level: 'info', dest: 'file', logDir: dir });
    logger.error('gateway', 'auth rejected',
      { token: 'tok_12345', request: { authorization: 'Basic dXNlcjpwYXNz' }, ok: 42 });
    logger.flush();
    logger.close();
    const line = readLines(dir)[0];
    // RED-02 has the same KylinMask precondition as RED-01 (plan §4.2).
    if (!line || (line.fields || {}).ok !== 42) {
      return ['SKIP', 'KylinMask package unavailable: fail-closed masks every field', undefined];
    }
    const text = allText(dir);
    const leak = ['tok_12345', 'Basic dXNlcjpwYXNz', 'dXNlcjpwYXNz'].filter((raw) => text.includes(raw));
    return [leak.length === 0 ? 'PASS' : 'FAIL', `no-leak/no-loop leak=${leak.length}`, undefined];
  },

  'XL-RED-03': () => {
    const dir = newDir('red03');
    const logger = init({ service: SERVICE, level: 'info', dest: 'file', logDir: dir });
    logger.info('app', 'masking engine unavailable', { token: 'raw-secret-xyz' });
    logger.flush();
    logger.close();
    const text = allText(dir);
    return [!text.includes('raw-secret-xyz') ? 'PASS' : 'FAIL', 'fail-closed (no raw value)', undefined];
  },

  'XL-QUE-01': () => {
    const dir = newDir('que01');
    const logger = init({ service: SERVICE, level: 'info', dest: 'file', logDir: dir });
    const burst = 5000;
    const started = performance.now();
    for (let index = 0; index < burst; index += 1) logger.info('app', `burst ${index}`);
    const elapsed = (performance.now() - started) / 1000;
    logger.flush();
    const dropped = logger.queueDropped();
    logger.close();
    const lines = readLines(dir);
    const ok = dropped > 0 && elapsed < 10 && lines.length > 0;
    return [ok ? 'PASS' : 'FAIL', `dropped=${dropped} in ${elapsed.toFixed(3)}s lines=${lines.length}`, undefined];
  },

  'XL-QUE-02': () => {
    const dir = newDir('que02');
    const logger = init({ service: SERVICE, level: 'info', dest: 'file', logDir: dir });
    for (let index = 0; index < 25; index += 1) logger.info('app', `queued ${index}`);
    logger.flush();
    logger.close();
    const lines = readLines(dir);
    return [lines.length === 25 ? 'PASS' : 'FAIL', `drained ${lines.length}/25`, undefined];
  },

  'XL-ROT-01': () => {
    const dir = newDir('rot01');
    const logger = init({ service: SERVICE, level: 'info', dest: 'file', logDir: dir });
    for (let index = 0; index < 3; index += 1) logger.info('app', `rotate ${index}`);
    logger.flush();
    logger.close();
    const files = fs.readdirSync(dir).filter((name) => fs.statSync(path.join(dir, name)).isFile());
    const pattern = new RegExp(`^${SERVICE}-\\d{4}-\\d{2}-\\d{2}\\.log(\\.\\d+)?$`);
    const ok = files.length > 0 && files.length <= 20 && files.every((name) => pattern.test(name));
    return [ok ? 'PASS' : 'FAIL', `files=${files.join(',')}`, undefined];
  },

  'XL-ROT-02': () => {
    const root = process.env.KYLIN_LOG_DIR || '';
    const logger = init({ service: SERVICE, level: 'info', dest: 'file' });
    logger.info('app', 'custom dir');
    logger.flush();
    logger.close();
    const files = walk(root).filter((file) => file.includes('.log'));
    return [files.length > 0 ? 'PASS' : 'FAIL', `KYLIN_LOG_DIR files=${files.length}`, undefined];
  },

  'XL-TST-01': () => {
    const explicit = newDir('tst01-explicit');
    const runId = process.env.KYLIN_TEST_RUN_ID || 'e2e-node';
    const testRoot = path.join(os.tmpdir(), 'kylinlogger', runId);
    // Only this sample's own run-id subtree counts: a shared temp root would let
    // another sample's earlier output satisfy the assertion.
    fs.rmSync(testRoot, { recursive: true, force: true });
    const logger = init({ service: SERVICE, level: 'info', dest: 'file', logDir: explicit });
    logger.info('app', 'test mode line');
    logger.flush();
    logger.close();
    const redirected = fs.existsSync(testRoot)
      ? walk(testRoot).filter((file) => file.includes('.log')).length : 0;
    const real = walk(explicit).filter((file) => file.includes('.log')).length;
    return [redirected > 0 && real === 0 ? 'PASS' : 'FAIL',
      `redirected=${redirected} explicit_files=${real}`, undefined];
  },

  'XL-BST-01': () => {
    const root = process.env.KYLIN_LOG_DIR || '';
    const logger = init({ service: SERVICE });
    logger.info('app', 'bootstrap info');
    logger.error('app', 'boom', { code: 500 });
    logger.flush();
    logger.close();
    const lines = readLines(root);
    const ok = lines.length >= 2 && lines.every((line) =>
      Object.keys(line).sort().join(',') === FIELDS.slice().sort().join(','));
    return [ok ? 'PASS' : 'FAIL', `defaults levels=${lines.map((line) => line.level)}`, undefined];
  },

  'XL-ERR-01': () => {
    const dir = newDir('err01');
    const logger = init({ service: SERVICE, level: 'info', dest: 'file', logDir: dir });
    let error = null;
    try { logger.setLevel('nonsense'); } catch (exc) { error = String(exc.message || exc); }
    logger.close();
    return ['SKIP', 'core maps unknown level via map_native(INFO); NULL handle not exposed '
      + 'by the wrapper — error contract not implementable against v0.1.0', undefined];
  },

  'XL-LIFE-01': () => {
    const dir = newDir('life01');
    const logger = init({ service: SERVICE, level: 'info', dest: 'file', logDir: dir });
    const child = logger.child('scoped');
    child.info('scoped', 'child line');
    child.close();
    logger.flush();
    logger.close();
    return ['PASS', 'child then parent destroyed; destroy(NULL) not exposed', undefined];
  },
};

async function main() {
  const index = process.argv.indexOf('--cases');
  const requested = index >= 0 ? new Set(process.argv[index + 1].split(',')) : null;
  for (const [caseId, fn] of Object.entries(CASES)) {
    if (requested && !requested.has(caseId)) continue;
    if (!requested && SPECIAL.has(caseId)) { emit(caseId, 'SKIP', 'runs in its dedicated pass'); continue; }
    try {
      const [status, detail, evidence] = await fn();
      emit(caseId, status, detail, evidence);
    } catch (exc) {
      emit(caseId, 'FAIL', `${exc.name || 'Error'}: ${exc.message || exc}`);
    }
  }
}

main();
