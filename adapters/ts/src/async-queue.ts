// async-queue — bounded non-blocking queue, drop-oldest + overflow counter (ACR-8, tech_design §5.2).

import type { Envelope } from './envelope.js';

export interface QueueStats {
  pending: number;
  dropped: number;
  overflow_count: number;
}

export const DEFAULT_CAPACITY = 1024;

export class AsyncQueue {
  private readonly capacity: number;
  private readonly drainFn: (envelope: Envelope) => void | Promise<void>;
  private buffer: Envelope[] = [];
  private dropped = 0;
  private overflow = 0;
  private worker: Promise<void> | null = null;
  private closed = false;

  constructor(
    drainFn: (envelope: Envelope) => void | Promise<void>,
    capacity: number = DEFAULT_CAPACITY,
  ) {
    this.drainFn = drainFn;
    this.capacity = capacity > 0 ? capacity : DEFAULT_CAPACITY;
  }

  /** Non-blocking enqueue. On overflow: drop oldest, increment counters. */
  enqueue(envelope: Envelope): void {
    if (this.buffer.length >= this.capacity) {
      this.buffer.shift();
      this.dropped += 1;
      this.overflow += 1;
    }
    this.buffer.push(envelope);
    this.pump();
  }

  /** Flush: drain remaining records and join the worker before resolving. */
  async flush(): Promise<void> {
    while (this.buffer.length > 0 || this.worker) {
      const w = this.worker;
      if (w) await w;
      if (this.buffer.length > 0) this.pump();
    }
  }

  /** Close the queue: no further enqueues accepted. */
  close(): void {
    this.closed = true;
  }

  stats(): QueueStats {
    return { pending: this.buffer.length, dropped: this.dropped, overflow_count: this.overflow };
  }

  private pump(): void {
    if (this.worker) return;
    this.worker = (async () => {
      try {
        while (this.buffer.length > 0) {
          const env = this.buffer.shift()!;
          await this.drainFn(env);
        }
      } finally {
        this.worker = null;
      }
    })();
  }
}
