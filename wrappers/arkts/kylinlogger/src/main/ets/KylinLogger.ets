// kylinlogger-arkts — thin ArkTS wrapper over the KylinLogger NAPI bridge.
//
// Glue only (SSoT kylin-sdk-architecture.md §4): type conversion, handle
// lifecycle and error-code -> exception mapping. No business logic lives here;
// every operation forwards to libkylinlogger.so through libkylinlogger_napi.so.

import native from 'libkylinlogger_napi.so';

const KYLOGGER_OK: number = 0;

export class KylinLoggerError extends Error {
  constructor(message: string) {
    super(message);
    this.name = 'KylinLoggerError';
  }
}

/** Structured fields attached to one log record. */
export type Fields = Record<string, string | number | boolean>;

export interface InitOptions {
  service: string;
  level?: string;
  dest?: string;
  logDir?: string;
  testMode?: boolean;
}

class CreateOptions {
  service: string = '';
  level?: string;
  dest?: string;
  log_dir?: string;
  test_mode?: boolean;
}

function lastError(): string {
  const message: string | null = native.lastErrorMessage();
  return message === null ? 'unknown error' : message;
}

function check(code: number): void {
  if (code !== KYLOGGER_OK) {
    throw new KylinLoggerError(lastError());
  }
}

export class Logger {
  private handle: Object | null;

  constructor(handle: Object | null) {
    this.handle = handle;
  }

  private requireHandle(): Object {
    const handle: Object | null = this.handle;
    if (handle === null) {
      throw new KylinLoggerError('logger is closed');
    }
    return handle;
  }

  private emit(level: string, component: string, message: string, fields?: Fields): void {
    const fieldsJson: string | null = fields === undefined ? null : JSON.stringify(fields);
    check(native.log(this.requireHandle(), level, component, message, fieldsJson));
  }

  log(level: string, component: string, message: string, fields?: Fields): void {
    this.emit(level, component, message, fields);
  }

  trace(component: string, message: string, fields?: Fields): void {
    this.emit('trace', component, message, fields);
  }

  debug(component: string, message: string, fields?: Fields): void {
    this.emit('debug', component, message, fields);
  }

  info(component: string, message: string, fields?: Fields): void {
    this.emit('info', component, message, fields);
  }

  warn(component: string, message: string, fields?: Fields): void {
    this.emit('warn', component, message, fields);
  }

  error(component: string, message: string, fields?: Fields): void {
    this.emit('error', component, message, fields);
  }

  fatal(component: string, message: string, fields?: Fields): void {
    this.emit('fatal', component, message, fields);
  }

  child(component: string): Logger {
    const handle: Object | null = native.child(this.requireHandle(), component);
    if (handle === null) {
      throw new KylinLoggerError(lastError());
    }
    return new Logger(handle);
  }

  setLevel(level: string): void {
    check(native.setLevel(this.requireHandle(), level));
  }

  flush(): void {
    check(native.flush(this.requireHandle()));
  }

  queueDropped(): number {
    return native.queueDropped(this.requireHandle());
  }

  /** Bind a trace context for the duration of `fn` (thread-local push/pop). */
  withTrace<T>(traceId: string, spanId: string | null, fn: () => T): T {
    check(native.tracePush(traceId, spanId));
    try {
      return fn();
    } finally {
      native.tracePop();
    }
  }

  close(): void {
    const handle: Object | null = this.handle;
    if (handle !== null) {
      native.destroy(handle);
      this.handle = null;
    }
  }
}

/** Bootstrap the logger. Glue over `kylinlogger_create`. */
export function init(options: InitOptions): Logger {
  const createOptions = new CreateOptions();
  createOptions.service = options.service;
  if (options.level !== undefined) {
    createOptions.level = options.level;
  }
  if (options.dest !== undefined) {
    createOptions.dest = options.dest;
  }
  if (options.logDir !== undefined) {
    createOptions.log_dir = options.logDir;
  }
  if (options.testMode !== undefined) {
    createOptions.test_mode = options.testMode;
  }
  const handle: Object | null = native.create(JSON.stringify(createOptions));
  if (handle === null) {
    throw new KylinLoggerError(lastError());
  }
  return new Logger(handle);
}

export function coreVersion(): string {
  return native.version();
}

export function propagationHeader(): string {
  return native.propagationHeader();
}
