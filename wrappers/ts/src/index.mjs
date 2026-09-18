// kylinlogger — thin Node wrapper over the KylinLogger core C ABI (koffi).
//
// Glue only (SSoT kylin-sdk-architecture.md §4): type conversion, handle
// lifecycle, error-code -> exception mapping. No business logic lives here.
// The core binary is loaded at runtime (never embedded).

import { existsSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

import koffi from 'koffi';

const HERE = dirname(fileURLToPath(import.meta.url));

export class KylinLoggerError extends Error {}

function libNames() {
  if (process.platform === 'win32') return ['kylinlogger.dll'];
  if (process.platform === 'darwin') return ['libkylinlogger.dylib'];
  return ['libkylinlogger.so'];
}

function candidatePaths() {
  const out = [];
  if (process.env.KYLINLOGGER_LIB) out.push(process.env.KYLINLOGGER_LIB);
  const names = libNames();
  const dir = process.env.KYLINLOGGER_DIR;
  if (dir) for (const n of names) out.push(join(dir, 'lib', n), join(dir, n));
  // Repo build tree: wrappers/ts/src -> <repo>
  const repo = join(HERE, '..', '..', '..');
  for (const n of names) {
    out.push(join(repo, 'core', 'target', 'release', n));
    out.push(join(repo, 'core', 'target', 'debug', n));
  }
  return out;
}

function loadCore() {
  const tried = [];
  for (const p of candidatePaths()) {
    tried.push(p);
    if (existsSync(p)) return koffi.load(p);
  }
  for (const n of libNames()) {
    try {
      return koffi.load(n);
    } catch {
      tried.push(n);
    }
  }
  throw new KylinLoggerError(
    `KylinLogger core library not found. Set KYLINLOGGER_LIB / KYLINLOGGER_DIR ` +
      `or build it with: cargo build --release --manifest-path core/Cargo.toml. Tried: ${tried}`,
  );
}

const lib = loadCore();

const _create = lib.func('void *kylinlogger_create(const char *options_json)');
const _destroy = lib.func('void kylinlogger_destroy(void *h)');
const _log = lib.func(
  'int32 kylinlogger_log(void *h, const char *level, const char *component, const char *message, const char *fields_json)',
);
const _child = lib.func('void *kylinlogger_child(void *h, const char *component)');
const _setLevel = lib.func('int32 kylinlogger_set_level(void *h, const char *level)');
const _flush = lib.func('int32 kylinlogger_flush(void *h)');
const _dropped = lib.func('uint64 kylinlogger_queue_dropped(void *h)');
const _tracePush = lib.func('int32 kylinlogger_trace_push(const char *trace_id, const char *span_id)');
const _tracePop = lib.func('int32 kylinlogger_trace_pop()');
const _lastErrorPtr = lib.func('void *kylinlogger_last_error_message()');
const _freeString = lib.func('void kylinlogger_free_string(void *p)');
const _version = lib.func('const char *kylinlogger_version()');
const _propHeader = lib.func('const char *kylinlogger_propagation_header()');

const OK = 0;

function lastError() {
  const ptr = _lastErrorPtr();
  if (!ptr) return 'unknown error';
  try {
    // last_error_message returns an owned C string -> decode + free it.
    return String(koffi.decode(ptr, 'char', -1));
  } finally {
    _freeString(ptr);
  }
}

function check(rc) {
  if (rc !== OK) throw new KylinLoggerError(lastError());
}

export class Logger {
  constructor(handle) {
    this._handle = handle;
  }

  _emit(level, component, message, fields) {
    const fieldsJson = fields ? JSON.stringify(fields) : null;
    check(_log(this._handle, level, component, message, fieldsJson));
  }

  log(level, component, message, fields) {
    this._emit(level, component, message, fields);
  }
  trace(c, m, f) { this._emit('trace', c, m, f); }
  debug(c, m, f) { this._emit('debug', c, m, f); }
  info(c, m, f) { this._emit('info', c, m, f); }
  warn(c, m, f) { this._emit('warn', c, m, f); }
  error(c, m, f) { this._emit('error', c, m, f); }
  fatal(c, m, f) { this._emit('fatal', c, m, f); }

  child(component) {
    const h = _child(this._handle, component);
    if (!h) throw new KylinLoggerError(lastError());
    return new Logger(h);
  }

  setLevel(level) { check(_setLevel(this._handle, level)); }
  flush() { check(_flush(this._handle)); }
  queueDropped() { return Number(_dropped(this._handle)); }

  /** Bind a trace context for the duration of `fn` (thread-local push/pop). */
  withTrace(traceId, spanId, fn) {
    check(_tracePush(traceId, spanId ?? null));
    try {
      return fn();
    } finally {
      _tracePop();
    }
  }

  close() {
    if (this._handle) {
      _destroy(this._handle);
      this._handle = null;
    }
  }
}

/** Bootstrap the logger. Glue over `kylinlogger_create`. */
export function init({ service, level, dest, logDir, testMode } = {}) {
  const options = { service };
  if (level !== undefined) options.level = level;
  if (dest !== undefined) options.dest = dest;
  if (logDir !== undefined) options.log_dir = logDir;
  if (testMode !== undefined) options.test_mode = testMode;
  const h = _create(JSON.stringify(options));
  if (!h) throw new KylinLoggerError(lastError());
  return new Logger(h);
}

export function coreVersion() {
  const v = _version();
  return v ? String(v) : '';
}

export function propagationHeader() {
  const v = _propHeader();
  return v ? String(v) : '';
}
