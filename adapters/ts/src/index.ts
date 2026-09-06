// kylinlogger — TS/Node adapter bootstrap.
//
// One-line adoption (ui_design §5.1): init() returns a Logger whose log
// statements are identical to the wrapped native logger's, so existing app
// calls keep working unchanged (ACR-9). The pipeline is:
//
//   gate -> envelope -> async-queue -> redaction-sink -> destinations
//
// (tech_design §4.1). Every failure on the log path is fail-closed: a safe
// placeholder (`***`) or a drop — never raw sensitive data, never a crash.

import pino, { type Logger as PinoLogger } from 'pino';
import * as levelGate from './level-gate.js';
import type { Level } from './level-gate.js';
import { assemble } from './envelope.js';
import * as traceContext from './trace-context.js';
import * as deviceId from './device-id.js';
import { AsyncQueue } from './async-queue.js';
import * as redaction from './redaction-sink.js';
import { Destinations } from './destinations.js';

export type { Level } from './level-gate.js';
export type { Envelope } from './envelope.js';
export { assemble } from './envelope.js';
export * as levelGate from './level-gate.js';
export * as traceContext from './trace-context.js';
export * as deviceId from './device-id.js';
export { AsyncQueue } from './async-queue.js';
export * as redaction from './redaction-sink.js';
export { Destinations } from './destinations.js';
export * as pathResolver from './path-resolver.js';

export interface InitOptions {
  /** Logical service name, cross-process constant (required). */
  service: string;
  /** Severity gate override ('trace'..'fatal'); default resolved from env. */
  level?: Level;
  /** KYLIN_LOG_DEST override: 'file' | 'console' | comma-combined. */
  dest?: string;
  /** KYLIN_LOG_DIR override. */
  logDir?: string;
  /** KYLIN_TEST_MODE override; test runs redirect to temp. */
  testMode?: boolean;
  /** Redaction profile — fixed to 'logger-v1' (never a custom list). */
  redactProfile?: 'logger-v1';
  /** Optional existing pino handle to wrap (wrap-don't-rewrite, ACR-9). */
  pino?: PinoLogger;
}

export interface QueueStats {
  pending: number;
  dropped: number;
  overflow_count: number;
}

export interface Logger {
  log(level: Level, component: string, message: string, fields?: Record<string, unknown>): void;
  trace(component: string, message: string, fields?: Record<string, unknown>): void;
  debug(component: string, message: string, fields?: Record<string, unknown>): void;
  info(component: string, message: string, fields?: Record<string, unknown>): void;
  warn(component: string, message: string, fields?: Record<string, unknown>): void;
  error(component: string, message: string, fields?: Record<string, unknown>): void;
  fatal(component: string, message: string, fields?: Record<string, unknown>): void;
  with_trace<T>(trace_id: string, span_id: string | null, fn: () => T): T;
  child(component: string): Logger;
  set_level(level: Level): void;
  flush(): Promise<void>;
  queue_stats(): QueueStats;
}

/** Detect container environments (contract §11). Env-driven; overridable. */
export function detectContainer(): boolean {
  const forced = process.env.KYLIN_CONTAINER;
  if (forced !== undefined) return forced === '1' || forced.toLowerCase() === 'true';
  return !!process.env.KUBERNETES_SERVICE_HOST || !!process.env.DOCKER_CONTAINER;
}

export interface LoggerState {
  service: string;
  gate: { effective: levelGate.StandardLevel; set(level: Level): void };
  queue: AsyncQueue;
  destinations: Destinations;
  native: PinoLogger;
}

/**
 * One-line bootstrap. Returns a Logger wrapping the (internal or provided)
 * pino handle; every existing log statement keeps working unchanged (ACR-9).
 * Init failure is non-fatal: the caller gets a degraded Logger that echoes a
 * safe fallback line to console (ui_design §5.1).
 */
export function init(opts: InitOptions): Logger {
  const service = String(opts.service || 'unknown');
  let state: LoggerState | null = null;
  try {
    const dest = opts.dest ?? process.env.KYLIN_LOG_DEST ?? '';
    const testMode = opts.testMode ?? process.env.KYLIN_TEST_MODE === '1';
    const containerMode = detectContainer();
    const native = opts.pino ?? pino({ level: 'trace', base: null, timestamp: false });

    const destinations = new Destinations({
      dest,
      service,
      logDir: opts.logDir ?? process.env.KYLIN_LOG_DIR ?? undefined,
      testMode,
      containerMode,
    });

    const queue = new AsyncQueue(async (envelope) => {
      const masked = await redaction.mask(envelope);
      // Fail-closed: never the raw envelope when masking is unavailable.
      destinations.write(masked ?? redaction.failClosed(envelope));
    });

    // device_id + trace-context are single-sourced here; loaded lazily on the
    // first log call so init stays cheap and non-fatal.
    deviceId.current();

    state = {
      service,
      gate: {
        effective: levelGate.resolveEffective(process.env.KYLIN_LOG_LEVEL, opts.level),
        set(l) {
          this.effective = levelGate.resolveEffective(process.env.KYLIN_LOG_LEVEL, l);
        },
      },
      queue,
      destinations,
      native,
    };
  } catch {
    // degraded init -> safe fallback line to console; app continues (ACR-9).
  }

  const logger = makeLogger(state, service);
  if (state) {
    state.native.info({ service, event: 'kylinlogger_init' }, 'kylinlogger ready');
  } else {
    const fb = pino({ level: 'info', base: null, timestamp: false });
    fb.info({ service, event: 'kylinlogger_init_degraded' }, 'kylinlogger degraded: init failed');
  }
  return logger;
}

function makeLogger(
  state: LoggerState | null,
  service: string,
  fixedComponent?: string,
): Logger {
  const emit = (
    level: Level,
    component: string,
    message: string,
    fields?: Record<string, unknown>,
  ) => {
    if (!state) return; // degraded: silent-drop (fail-closed, never raw)
    const std = levelGate.mapNative(level);
    if (!levelGate.passes(std, state.gate.effective)) return; // silent drop
    const ctx = traceContext.current();
    const env = assemble({
      level: std,
      service,
      component: fixedComponent ?? component ?? service,
      message,
      fields,
      trace_id: ctx ? ctx.trace_id : null,
      span_id: ctx ? ctx.span_id : null,
      device_id: deviceId.current(),
    });
    state.queue.enqueue(env); // never blocks (ACR-8)
  };

  const api: Logger = {
    log: emit,
    trace: (c, m, f) => emit('trace', c, m, f),
    debug: (c, m, f) => emit('debug', c, m, f),
    info: (c, m, f) => emit('info', c, m, f),
    warn: (c, m, f) => emit('warn', c, m, f),
    error: (c, m, f) => emit('error', c, m, f),
    fatal: (c, m, f) => emit('fatal', c, m, f),
    with_trace: (trace_id, span_id, fn) => traceContext.with_trace(trace_id, span_id, fn),
    child: (component) => makeLogger(state, service, component),
    set_level: (level) => {
      if (state) state.gate.set(level);
    },
    flush: async () => {
      if (state) await state.queue.flush();
    },
    queue_stats: () => (state ? state.queue.stats() : { pending: 0, dropped: 0, overflow_count: 0 }),
  };
  return api;
}

export default init;
