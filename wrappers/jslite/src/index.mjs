// kylinlogger-jslite — thin browser / JS glue over the KylinLogger WASM core.
//
// Glue only (kylin-sdk-architecture.md §2 / §4): string marshalling into the
// module's linear memory, handle lifecycle and error-code -> exception mapping.
// ALL logging behaviour lives in the Rust core. There is deliberately NO
// pure-JS reimplementation: a missing or unloadable WASM core is a HARD ERROR.

export class KylinLoggerError extends Error {
  constructor(message, options) {
    super(message, options);
    this.name = 'KylinLoggerError';
  }
}

// The browser asset must export the WASM linear memory plus every symbol of the
// stable C ABI declared in include/kylinlogger.h (ABI major 1).
export const REQUIRED_EXPORTS = Object.freeze([
  'memory',
  'kylinlogger_version',
  'kylinlogger_propagation_header',
  'kylinlogger_create',
  'kylinlogger_destroy',
  'kylinlogger_log',
  'kylinlogger_child',
  'kylinlogger_set_level',
  'kylinlogger_flush',
  'kylinlogger_queue_dropped',
  'kylinlogger_trace_push',
  'kylinlogger_trace_pop',
  'kylinlogger_last_error_message',
  'kylinlogger_free_string',
]);

const KYLOGGER_OK = 0;
const ARENA_BYTES = 64 * 1024;

function assertExports(exports) {
  if (!exports || !(exports.memory instanceof WebAssembly.Memory)) {
    throw new KylinLoggerError(
      'KylinLogger WASM core does not export its linear memory; refusing a pure-JS fallback',
    );
  }
  for (const name of REQUIRED_EXPORTS) {
    if (name === 'memory') continue;
    if (typeof exports[name] !== 'function') {
      throw new KylinLoggerError(
        `KylinLogger WASM core is missing the C ABI symbol '${name}'; refusing a pure-JS fallback`,
      );
    }
  }
}

function readCString(memory, ptr) {
  if (!ptr) return '';
  const bytes = new Uint8Array(memory.buffer);
  let out = '';
  for (let i = ptr; i < bytes.length && bytes[i] !== 0; i += 1) {
    out += String.fromCharCode(bytes[i]);
  }
  return new TextDecoder().decode(Uint8Array.from(out, (c) => c.charCodeAt(0)));
}

/**
 * Load the published WASM core and return a thin facade over its C ABI.
 *
 * `wasmUrl` (or globalThis.KYLINLOGGER_WASM_URL) points at the browser asset's
 * `wasm/kylinlogger.wasm`. `module` accepts an already-compiled
 * WebAssembly.Module for offline / test hosts. `fetchImpl` is injectable so a
 * consumer can supply its own transport; nothing here implements core logic.
 * Every failure path throws KylinLoggerError — there is NO fallback.
 */
export async function loadCore(options = {}) {
  const {
    wasmUrl,
    module,
    imports = {},
    fetchImpl = globalThis.fetch,
  } = options;

  let instance;
  if (module !== undefined) {
    try {
      instance = await WebAssembly.instantiate(module, imports);
    } catch (cause) {
      throw new KylinLoggerError('KylinLogger WASM core could not be instantiated', { cause });
    }
  } else {
    const url = wasmUrl ?? globalThis.KYLINLOGGER_WASM_URL;
    if (!url) {
      throw new KylinLoggerError(
        'KylinLogger WASM core URL is not set; declare the published browser asset ' +
          'and pass wasmUrl or set KYLINLOGGER_WASM_URL',
      );
    }
    let bytes;
    try {
      const response = await fetchImpl(url);
      if (!response || response.ok === false) {
        throw new Error(`HTTP ${response ? response.status : 'no response'}`);
      }
      bytes = await response.arrayBuffer();
    } catch (cause) {
      throw new KylinLoggerError(`KylinLogger WASM core could not be fetched from '${url}'`, { cause });
    }
    try {
      instance = await WebAssembly.instantiate(bytes, imports);
    } catch (cause) {
      throw new KylinLoggerError('KylinLogger WASM core could not be instantiated', { cause });
    }
  }
  const exports = instance.instance !== undefined ? instance.instance.exports : instance.exports;
  assertExports(exports);
  return new KylinLoggerCore(exports);
}

export class KylinLoggerCore {
  constructor(exports) {
    assertExports(exports);
    this.exports = exports;
    this._arena = 0;
    this._arenaReady = false;
    this._encoder = new TextEncoder();
  }

  /** Derived from the validated instance, never a hard-coded constant. */
  get nativeLoaded() {
    return this.exports.memory instanceof WebAssembly.Memory
      && REQUIRED_EXPORTS.every((name) => name === 'memory'
        || typeof this.exports[name] === 'function');
  }

  version() {
    return readCString(this.exports.memory, this.exports.kylinlogger_version());
  }

  propagationHeader() {
    return readCString(this.exports.memory, this.exports.kylinlogger_propagation_header());
  }

  /** Reserve one extra linear-memory page as a scratch arena for UTF-8 strings. */
  _strings(values) {
    const encoded = values.map((v) => (v === null || v === undefined
      ? null
      : this._encoder.encode(String(v))));
    const needed = encoded.reduce((n, b) => n + (b ? b.length + 1 : 0), 0);
    if (needed > ARENA_BYTES) {
      throw new KylinLoggerError('KylinLogger string arguments exceed the 64 KiB WASM arena');
    }
    if (!this._arenaReady) {
      const grown = this.exports.memory.grow(1);
      if (grown < 0) {
        throw new KylinLoggerError('KylinLogger WASM linear memory could not be grown');
      }
      this._arena = grown * 65536;
      this._arenaReady = true;
    }
    const bytes = new Uint8Array(this.exports.memory.buffer);
    let offset = 0;
    return encoded.map((b) => {
      if (!b) return 0;
      const ptr = this._arena + offset;
      bytes.set(b, ptr);
      bytes[ptr + b.length] = 0; // explicit NUL terminator required by ABI v1
      offset += b.length + 1;
      return ptr;
    });
  }

  _lastError() {
    const ptr = this.exports.kylinlogger_last_error_message();
    const message = readCString(this.exports.memory, ptr);
    if (ptr) this.exports.kylinlogger_free_string(ptr);
    return message;
  }

  _check(rc, what) {
    if (rc !== KYLOGGER_OK) {
      throw new KylinLoggerError(`${what} failed with C ABI code ${rc}: ${this._lastError()}`);
    }
  }

  create(options = null) {
    const [json] = this._strings([options === null ? null : JSON.stringify(options)]);
    const handle = this.exports.kylinlogger_create(json);
    if (!handle) {
      throw new KylinLoggerError(`kylinlogger_create failed: ${this._lastError()}`);
    }
    return new KylinLoggerHandle(this, handle);
  }

  withTrace(traceId, spanId, fn) {
    const [t, s] = this._strings([traceId, spanId]);
    this._check(this.exports.kylinlogger_trace_push(t, s), 'kylinlogger_trace_push');
    try {
      return fn();
    } finally {
      this._check(this.exports.kylinlogger_trace_pop(), 'kylinlogger_trace_pop');
    }
  }
}

export class KylinLoggerHandle {
  constructor(core, handle) {
    this.core = core;
    this.handle = handle;
  }

  get nativeLoaded() {
    return this.core.nativeLoaded;
  }

  _alive() {
    if (!this.handle) throw new KylinLoggerError('KylinLogger handle is already destroyed');
    return this.handle;
  }

  log(level, component, message, fields = null) {
    const ex = this.core.exports;
    const [l, c, m, f] = this.core._strings([
      level, component, message,
      fields === null ? null : JSON.stringify(fields),
    ]);
    this.core._check(ex.kylinlogger_log(this._alive(), l, c, m, f), 'kylinlogger_log');
  }

  setLevel(level) {
    const [l] = this.core._strings([level]);
    this.core._check(
      this.core.exports.kylinlogger_set_level(this._alive(), l), 'kylinlogger_set_level',
    );
  }

  child(component) {
    const [c] = this.core._strings([component]);
    const handle = this.core.exports.kylinlogger_child(this._alive(), c);
    if (!handle) throw new KylinLoggerError(`kylinlogger_child failed: ${this.core._lastError()}`);
    return new KylinLoggerHandle(this.core, handle);
  }

  flush() {
    this.core._check(this.core.exports.kylinlogger_flush(this._alive()), 'kylinlogger_flush');
  }

  queueDropped() {
    return Number(this.core.exports.kylinlogger_queue_dropped(this._alive()));
  }

  destroy() {
    if (this.handle) {
      this.core.exports.kylinlogger_destroy(this.handle);
      this.handle = 0;
    }
  }
}

export default loadCore;
