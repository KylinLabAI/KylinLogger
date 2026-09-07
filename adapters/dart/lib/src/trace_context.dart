/// trace-context — trace_id/span_id binding via Zone + X-Trace-Id (ACR-3).
library;

import 'dart:async';

/// The single-sourced propagation header name.
const String propagationHeader = 'X-Trace-Id';

/// Current trace context.
class TraceCtx {
  final String traceId;
  final String? spanId;
  const TraceCtx(this.traceId, this.spanId);
}

const Symbol _ctxKey = Symbol('kylinlogger.trace_ctx');

/// Run [f] with trace_id/span_id bound for the duration of the call.
/// Zone carrier: nested calls stack; the binding propagates through async
/// continuations inside [f] (Dart zones are the async analogue of the Rust
/// thread-local carrier).
T withTrace<T>(String traceId, String? spanId, T Function() f) {
  return runZoned<T>(f, zoneValues: <Object?, Object?>{_ctxKey: TraceCtx(traceId, spanId)});
}

/// Current trace context, or null when no context is active.
TraceCtx? current() => Zone.current[_ctxKey] as TraceCtx?;

/// The single-sourced propagation header name.
String propagation_header() => propagationHeader;