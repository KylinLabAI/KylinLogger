/// KylinLogger — brand-agnostic logging SDK (Dart adapter).
///
/// The log pipeline is:
///
/// ```text
/// gate -> envelope -> async-queue -> redaction-sink -> destinations
/// ```
///
/// (tech_design §4.1). Every failure on the log path is fail-closed: a safe
/// placeholder (`***`) or a drop — never raw sensitive data, never a crash.
/// Sink redaction is **always** delegated to KylinMask `logger-v1` (one-way
/// dependency KylinLogger → KylinMask; no local deny-list, no reverse import).
library;

export 'src/adapter.dart';
export 'src/async_queue.dart';
export 'src/destinations.dart';
export 'src/device_id.dart';
export 'src/envelope.dart';
export 'src/env_store.dart';
export 'src/level_gate.dart';
export 'src/path_resolver.dart';
export 'src/redaction_sink.dart';
export 'src/trace_context.dart' hide current;