/// async-queue — bounded non-blocking queue, drop-oldest + overflow counter (ACR-8).
///
/// Enqueue never blocks: on overflow the OLDEST record is dropped and the
/// dropped/overflow counters are incremented. A single async worker drains
/// the buffer; `flush()` waits until the buffer is empty and the worker is
/// idle before returning (ACR-8 fail-closed semantics).
library;

import 'dart:async';

import 'envelope.dart';

/// Default queue capacity (matches conformance fixture `queue.capacity`).
const int defaultCapacity = 1024;

/// Snapshot of queue counters.
class QueueStats {
  final int pending;
  final int dropped;
  final int overflowCount;
  const QueueStats({this.pending = 0, this.dropped = 0, this.overflowCount = 0});
}

class AsyncQueue {
  final int capacity;
  final FutureOr<void> Function(Envelope) _drainFn;
  final List<Envelope> _buffer = <Envelope>[];
  int _dropped = 0;
  int _overflow = 0;
  Future<void>? _worker;

  AsyncQueue(this._drainFn, [int? capacity])
      : capacity = (capacity == null || capacity <= 0) ? defaultCapacity : capacity;

  /// Non-blocking enqueue. On overflow: drop oldest, increment counters.
  void enqueue(Envelope envelope) {
    if (_buffer.length >= capacity) {
      _buffer.removeAt(0);
      _dropped++;
      _overflow++;
    }
    _buffer.add(envelope);
    _pump();
  }

  /// Flush: drain remaining records and join the worker before returning.
  Future<void> flush() async {
    while (_buffer.isNotEmpty || _worker != null) {
      final w = _worker;
      if (w != null) await w;
      if (_buffer.isNotEmpty) _pump();
    }
  }

  QueueStats stats() =>
      QueueStats(pending: _buffer.length, dropped: _dropped, overflowCount: _overflow);

  void _pump() {
    if (_worker != null) return;
    _worker = () async {
      try {
        while (_buffer.isNotEmpty) {
          final env = _buffer.removeAt(0);
          await _drainFn(env);
        }
      } finally {
        _worker = null;
      }
    }();
  }
}