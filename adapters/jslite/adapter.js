// adapter - public API surface of the KylinLogger jslite adapter.
// One-line adoption (ui_design 5.1): init() returns a Logger whose log
// statements are identical to the wrapped native logger's, so existing app
// calls keep working unchanged (ACR-9). The pipeline is:
//
//   gate -> envelope -> async-queue -> redaction-sink -> destinations
//
// (tech_design 4.1). Every failure on the log path is fail-closed: a safe
// placeholder (***) or a drop - never raw sensitive data, never a crash.
'use strict';

const levelGate = require('./level-gate.js');
const traceContext = require('./trace-context.js');
const deviceId = require('./device-id.js');
const { AsyncQueue, DEFAULT_CAPACITY } = require('./async-queue.js');
const redaction = require('./redaction-sink.js');
const { Destinations, DEFAULT_ROTATION } = require('./destinations.js');
const envelope = require('./envelope.js');

// Detect container environments (contract 11). Env-driven; overridable.
function detectContainer() {
  const forced = process.env.KYLIN_CONTAINER;
  if (forced !== undefined) {
    const v = String(forced).trim().toLowerCase();
    return v === '1' || v === 'true';
  }
  return !!process.env.KUBERNETES_SERVICE_HOST || !!process.env.DOCKER_CONTAINER;
}

function buildInner(opts) {
  const service = String(opts.service || '').trim() || 'unknown';
  const testMode = opts.testMode !== undefined ? !!opts.testMode : process.env.KYLIN_TEST_MODE === '1';
  const containerMode = detectContainer();
  const dest = opts.dest ?? process.env.KYLIN_LOG_DEST ?? '';
  const logDirOpt =
    opts.logDir ??
    (process.env.KYLIN_LOG_DIR && String(process.env.KYLIN_LOG_DIR).trim() !== ''
      ? process.env.KYLIN_LOG_DIR
      : undefined);

  const destinations = new Destinations({
    dest,
    service,
    logDir: logDirOpt,
    testMode,
    containerMode,
    rotation: DEFAULT_ROTATION,
  });

  // Redactor sources are resolved NOW: env state at init time decides
  // fail-closed behavior deterministically (no global cache -> tests can flip
  // env), mirroring the Rust adapter.
  const sources = redaction.resolveEngineSources();

  const queue = new AsyncQueue(
    async (env) => {
      const masked = await redaction.mask(env, sources);
      destinations.write(masked ?? redaction.failClosed(env)); // never the raw envelope
    },
    DEFAULT_CAPACITY
  );

  const gate = levelGate.resolveEffective(process.env.KYLIN_LOG_LEVEL, opts.level);

  // Pre-load device_id so the first log call never blocks on identity
  // resolution (ACR-4).
  deviceId.current();

  return { service, gate, queue };
}

// One-line bootstrap. Returns a Logger; init failure is non-fatal - the caller
// gets a degraded Logger that silently drops (fail-closed, never raw, never
// crashes; ACR-9).
function init(opts = {}) {
  const service = String(opts.service || '').trim() || 'unknown';
  let state = null;
  try {
    state = buildInner(opts);
  } catch {
    state = null; // degraded: silent-drop (fail-closed, never raw)
  }
  return makeLogger(state, service);
}

function makeLogger(state, service, fixedComponent) {
  const emit = (level, component, message, fields) => {
    if (!state) return; // degraded: silent-drop (fail-closed, never raw)
    const std = levelGate.mapNative(level);
    if (!levelGate.passes(std, state.gate)) return; // silent drop below the gate
    const ctx = traceContext.current();
    const comp = fixedComponent ?? component ?? service;
    const env = envelope.assemble({
      level: std,
      service,
      component: comp,
      message,
      fields,
      trace_id: ctx ? ctx.trace_id : null,
      span_id: ctx ? ctx.span_id : null,
      device_id: deviceId.current(),
    });
    state.queue.enqueue(env); // never blocks (ACR-8)
  };

  const logger = {
    log: emit,
    trace: (c, m, f) => emit('trace', c, m, f),
    debug: (c, m, f) => emit('debug', c, m, f),
    info: (c, m, f) => emit('info', c, m, f),
    warn: (c, m, f) => emit('warn', c, m, f),
    error: (c, m, f) => emit('error', c, m, f),
    fatal: (c, m, f) => emit('fatal', c, m, f),

    // Run fn with trace_id/span_id bound for the duration of the call
    // (AsyncLocalStorage carrier; ACR-3).
    with_trace: (trace_id, span_id, fn) => traceContext.with_trace(trace_id, span_id, fn),

    // Child logger with a fixed component name (shares the pipeline state).
    child: (component) => makeLogger(state, service, component),

    set_level: (level) => {
      if (state) state.gate = levelGate.resolveEffective(process.env.KYLIN_LOG_LEVEL, level);
    },

    // Flush: wait until the queue is drained and the worker is idle.
    flush: async () => {
      if (state) await state.queue.flush();
    },

    queue_stats: () =>
      state ? state.queue.stats() : { pending: 0, dropped: 0, overflow_count: 0 },

    // Current service name (never null; defaults to "unknown").
    service: () => service,
  };
  return logger;
}

module.exports = { init, detectContainer, makeLogger };