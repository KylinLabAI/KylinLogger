// async-queue — bounded non-blocking queue, drop-oldest + overflow counter (ACR-8).
//
// Enqueue never blocks: on overflow the OLDEST record is dropped and the
// dropped/overflow counters are incremented. A single worker thread drains
// the buffer; `flush()` waits until the buffer is empty and the worker is
// idle before returning (ACR-8 fail-closed semantics).

import Dispatch
import Foundation

/// Default queue capacity (matches conformance fixture `queue.capacity`).
public let DEFAULT_CAPACITY = 1024

/// Snapshot of queue counters.
public struct QueueStats {
    public var pending: Int
    public var dropped: UInt64
    public var overflowCount: UInt64

    public init(pending: Int, dropped: UInt64, overflowCount: UInt64) {
        self.pending = pending
        self.dropped = dropped
        self.overflowCount = overflowCount
    }
}

/// Bounded non-blocking queue with a dedicated drain worker thread.
public final class AsyncQueue {
    private let cond = NSCondition()
    private var buffer: [Envelope] = []
    private let capacity: Int
    private var closed = false
    private var draining = false
    private var dropped: UInt64 = 0
    private var overflowCount: UInt64 = 0
    private let drainFn: (Envelope) -> Void
    private var worker: Thread?
    private let workerExited = DispatchSemaphore(value: 0)

    public init(capacity: Int, drain: @escaping (Envelope) -> Void) {
        self.capacity = capacity > 0 ? capacity : DEFAULT_CAPACITY
        self.drainFn = drain
        startWorker()
    }

    private func startWorker() {
        let t = Thread { [weak self] in
            self?.workerLoop()
            self?.workerExited.signal()
        }
        t.name = "kylinlogger-drain"
        t.start()
        worker = t
    }

    private func workerLoop() {
        while true {
            var env: Envelope?
            cond.lock()
            while buffer.isEmpty && !closed {
                cond.wait()
            }
            if buffer.isEmpty {
                // empty AND closed -> worker exits
                cond.unlock()
                break
            }
            env = buffer.removeFirst()
            draining = true
            cond.unlock()
            if let e = env {
                drainFn(e)
            }
            cond.lock()
            draining = false
            cond.unlock()
        }
    }

    /// Non-blocking enqueue. On overflow: drop oldest, increment counters.
    public func enqueue(_ envelope: Envelope) {
        cond.lock()
        if buffer.count >= capacity {
            buffer.removeFirst()
            dropped += 1
            overflowCount += 1
        }
        buffer.append(envelope)
        cond.signal()
        cond.unlock()
    }

    /// Flush: wait until the buffer is empty AND the worker is idle.
    public func flush() {
        while true {
            cond.lock()
            let empty = buffer.isEmpty
            let idle = !draining
            cond.signal()
            cond.unlock()
            if empty && idle {
                return
            }
            Thread.sleep(forTimeInterval: 0.002)
        }
    }

    /// Close the queue: the worker stops once the buffer drains.
    public func close() {
        cond.lock()
        closed = true
        cond.broadcast()
        cond.unlock()
    }

    public func stats() -> QueueStats {
        cond.lock()
        let s = QueueStats(pending: buffer.count, dropped: dropped, overflowCount: overflowCount)
        cond.unlock()
        return s
    }

    deinit {
        // Join the drain worker: close wakes it; it exits once the buffer is
        // empty and closed. Mirrors the Rust adapter's `Drop` (join).
        close()
        workerExited.wait()
    }
}
