/// adapter — public API surface of the KylinLogger Dart adapter.
///
/// One-line adoption (ui_design §5.1): [init] returns a [Logger] whose log
/// statements are identical to the wrapped native logger's, so existing app
/// calls keep working unchanged (ACR-9). The pipeline is:
///
///   gate -> envelope -> async-queue -> redaction-sink -> destinations
///
/// (tech_design §4.1). Every failure on the log path is fail-closed: a safe
/// placeholder (`***`) or a drop — never raw sensitive data, never a crash.
library;

import 'async_queue.dart';
import 'destinations.dart';
import 'device_id.dart' as deviceId;
import 'envelope.dart';
import 'env_store.dart';
import 'level_gate.dart';
import 'redaction_sink.dart';
import 'trace_context.dart' as traceContext;

/// Bootstrap options (mirror of `adapters/ts/src/index.ts` `InitOptions`).
class InitOptions {
  /// Logical service name, cross-process constant (required).
  final String service;

  /// Severity gate override ('trace'..'fatal'); default resolved from env.
  final String? level;

  /// KYLIN_LOG_DEST override: 'file' | 'console' | comma-combined.
  final String? dest;

  /// KYLIN_LOG_DIR override.
  final String? logDir;

  /// KYLIN_TEST_MODE override; test runs redirect to temp.
  final bool? testMode;

  const InitOptions({
    this.service = '',
    this.level,
    this.dest,
    this.logDir,
    this.testMode,
  });
}

/// Shared runtime state for one Logger (and its children).
class _Inner {
  final String service;
  String gate;
  final AsyncQueue queue;
  _Inner({required this.service, required this.gate, required this.queue});
}

/// Detect container environments (contract §11). Env-driven; overridable.
bool detectContainer() {
  final v = EnvStore.get('KYLIN_CONTAINER')?.trim().toLowerCase();
  if (v != null) {
    return v == '1' || v == 'true';
  }
  return EnvStore.has('KUBERNETES_SERVICE_HOST') || EnvStore.has('DOCKER_CONTAINER');
}

_Inner _buildInner(InitOptions opts) {
  final service = opts.service.trim().isEmpty ? 'unknown' : opts.service.trim();
  final testMode = opts.testMode ?? EnvStore.get('KYLIN_TEST_MODE') == '1';
  final containerMode = detectContainer();
  final dest = opts.dest ?? EnvStore.get('KYLIN_LOG_DEST') ?? '';
  String? logDir;
  final envLogDir = EnvStore.get('KYLIN_LOG_DIR')?.trim();
  if (opts.logDir != null) {
    logDir = opts.logDir;
  } else if (envLogDir != null && envLogDir.isNotEmpty) {
    logDir = envLogDir;
  }

  final destinations = Destinations(DestConfig(
    dest: dest,
    service: service,
    logDir: logDir,
    testMode: testMode,
    containerMode: containerMode,
  ));

  // Redactor is resolved NOW: env state at init time decides fail-closed
  // behavior deterministically (no global cache -> tests can flip env).
  final redactor = Redactor();
  final queue = AsyncQueue((envelope) {
    final out = redactor.mask(envelope) ?? failClosed(envelope); // never raw
    destinations.write(out);
  }, defaultCapacity);

  final effective = resolveEffective(EnvStore.get('KYLIN_LOG_LEVEL'), opts.level);
  // Pre-load device_id + (no-op) trace context so init is cheap and the
  // first log call never blocks on identity resolution (ACR-4).
  deviceId.current();

  return _Inner(service: service, gate: effective, queue: queue);
}

/// One-line bootstrap. Returns a Logger; init failure is non-fatal — the
/// caller gets a degraded Logger that silently drops (fail-closed, never raw,
/// never crashes; ACR-9).
Logger init(InitOptions opts) {
  _Inner? state;
  try {
    state = _buildInner(opts);
  } catch (_) {
    state = null; // degraded: silent-drop (fail-closed, never raw)
  }
  return Logger._(state, null);
}

/// The logger handle. Cheap to hold; `child` shares the same pipeline state.
class Logger {
  final _Inner? _state;
  final String? _fixedComponent;
  Logger._(this._state, this._fixedComponent);

  void _emit(String level, String component, String message, Map<String, dynamic>? fields) {
    final state = _state;
    if (state == null) return; // degraded: silent-drop (fail-closed, never raw)
    final std = mapNative(level);
    if (!passes(std, state.gate)) return; // silent drop below the gate
    final ctx = traceContext.current();
    final comp = _fixedComponent ?? component;
    final env = assemble(AssembleInput(
      level: std,
      service: state.service,
      component: comp,
      message: message,
      fields: fields,
      traceId: ctx?.traceId,
      spanId: ctx?.spanId,
      deviceId: deviceId.current(),
    ));
    state.queue.enqueue(env); // never blocks (ACR-8)
  }

  void log(String level, String component, String message, [Map<String, dynamic>? fields]) =>
      _emit(level, component, message, fields);

  void trace(String component, String message, [Map<String, dynamic>? fields]) =>
      _emit('trace', component, message, fields);

  void debug(String component, String message, [Map<String, dynamic>? fields]) =>
      _emit('debug', component, message, fields);

  void info(String component, String message, [Map<String, dynamic>? fields]) =>
      _emit('info', component, message, fields);

  void warn(String component, String message, [Map<String, dynamic>? fields]) =>
      _emit('warn', component, message, fields);

  void error(String component, String message, [Map<String, dynamic>? fields]) =>
      _emit('error', component, message, fields);

  void fatal(String component, String message, [Map<String, dynamic>? fields]) =>
      _emit('fatal', component, message, fields);

  /// Run [f] with trace_id/span_id bound for the duration of the call
  /// (Zone carrier; ACR-3).
  T withTrace<T>(String traceId, String? spanId, T Function() f) =>
      traceContext.withTrace(traceId, spanId, f);

  /// Child logger with a fixed component name (shares the pipeline state).
  Logger child(String component) => Logger._(_state, component);

  void setLevel(String level) {
    final state = _state;
    if (state != null) {
      state.gate = resolveEffective(EnvStore.get('KYLIN_LOG_LEVEL'), level);
    }
  }

  /// Flush: wait until the queue is drained and the worker is idle.
  Future<void> flush() async {
    final state = _state;
    if (state != null) {
      await state.queue.flush();
    }
  }

  QueueStats queueStats() => _state?.queue.stats() ?? const QueueStats();

  /// Current service name (never null; defaults to 'unknown').
  String get service => _state?.service ?? 'unknown';
}