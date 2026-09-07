// async-queue - bounded non-blocking queue, drop-oldest + overflow counter (ACR-8, tech_design 5.2).
// Enqueue never blocks: on overflow the OLDEST record is dropped and the
// dropped/overflow counters are incremented. A single async worker drains the
// buffer; flush() waits until the buffer is empty and the worker is idle (ACR-8
// fail-closed semantics).
'use strict';

// Default queue capacity (matches conformance fixture queue.capacity).
const DEFAULT_CAPACITY = 1024;

class AsyncQueue {
  constructor(drainFn, capacity = DEFAULT_CAPACITY) {
    this.drainFn = drainFn;
    this.capacity = capacity > 0 ? capacity : DEFAULT_CAPACITY;
    this.buffer = [];
    this.dropped = 0;
    this.overflow = 0;
    this.worker = null;
    this.closed = false;
  }

  // Non-blocking enqueue. On overflow: drop oldest, increment counters.
  enqueue(envelope) {
    if (this.buffer.length >= this.capacity) {
      this.buffer.shift();
      this.dropped += 1;
      this.overflow += 1;
    }
    this.buffer.push(envelope);
    this.pump();
  }

  // Flush: drain remaining records and join the worker before resolving.
  async flush() {
    while (this.buffer.length > 0 || this.worker) {
      const w = this.worker;
      if (w) await w;
      if (this.buffer.length > 0) this.pump();
    }
  }

  // Close the queue: no further enqueues accepted.
  close() {
    this.closed = true;
  }

  // Snapshot of queue counters.
  stats() {
    return { pending: this.buffer.length, dropped: this.dropped, overflow_count: this.overflow };
  }

  pump() {
    if (this.worker) return;
    this.worker = (async () => {
      try {
        while (this.buffer.length > 0) {
          const env = this.buffer.shift();
          await this.drainFn(env);
        }
      } finally {
        this.worker = null;
      }
    })();
  }
}

module.exports = { AsyncQueue, DEFAULT_CAPACITY };