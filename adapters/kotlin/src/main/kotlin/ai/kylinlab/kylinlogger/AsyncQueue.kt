// async-queue — bounded non-blocking queue, drop-oldest + overflow counter (ACR-8).
//
// Enqueue never blocks: on overflow the OLDEST record is dropped and the
// dropped/overflow counters are incremented. A single daemon worker thread
// drains the buffer; `flush()` waits until the buffer is empty and the worker
// is idle before returning (ACR-8 fail-closed semantics). The worker is a
// daemon so a JVM process never hangs on exit after main() returns.

package ai.kylinlab.kylinlogger

import java.util.ArrayDeque
import java.util.concurrent.atomic.AtomicLong

/** Default queue capacity (matches conformance fixture `queue.capacity`). */
const val DEFAULT_CAPACITY: Int = 1024

/** Snapshot of queue counters. */
data class QueueStats(
    val pending: Int = 0,
    val dropped: Long = 0,
    val overflowCount: Long = 0,
)

class AsyncQueue(
    private val drainFn: (Envelope) -> Unit,
    capacity: Int,
) {
    private val lock = Object()
    private val buffer = ArrayDeque<Envelope>()
    private val capacity = if (capacity > 0) capacity else DEFAULT_CAPACITY
    @Volatile private var closed = false
    private val active = AtomicLong(0)
    private val dropped = AtomicLong(0)
    private val overflow = AtomicLong(0)
    private val worker: Thread

    init {
        worker = Thread { drainLoop() }.apply {
            name = "kylinlogger-drain"
            isDaemon = true
            start()
        }
    }

    private fun drainLoop() {
        while (true) {
            val env: Envelope
            synchronized(lock) {
                while (buffer.isEmpty() && !closed) lock.wait()
                env = buffer.pollFirst() ?: return // empty AND closed -> worker exits
                // Increment INSIDE the lock: `flush()` decides based on
                // (buffer empty && active == 0). If the poll and the increment
                // were split by the lock boundary, flush could observe
                // empty && active==0 and return before this record is written.
                active.incrementAndGet()
            }
            try {
                drainFn(env)
            } catch (t: Throwable) {
                // a drain failure is fail-closed: drop, never crash the worker
            } finally {
                active.decrementAndGet()
            }
        }
    }

    /** Non-blocking enqueue. On overflow: drop oldest, increment counters. */
    fun enqueue(envelope: Envelope) {
        synchronized(lock) {
            if (buffer.size >= capacity) {
                buffer.removeFirst()
                dropped.incrementAndGet()
                overflow.incrementAndGet()
            }
            buffer.addLast(envelope)
            lock.notifyAll()
        }
    }

    /** Flush: wait until the buffer is empty AND the worker is idle. */
    fun flush() {
        while (true) {
            val empty: Boolean
            synchronized(lock) {
                empty = buffer.isEmpty()
                lock.notifyAll()
            }
            if (empty && active.get() == 0L) return
            Thread.sleep(2)
        }
    }

    /** Close the queue: the worker stops once the buffer drains. */
    fun close() {
        synchronized(lock) {
            closed = true
            lock.notifyAll()
        }
        val w = worker
        if (w !== Thread.currentThread()) {
            try {
                w.join(2000)
            } catch (t: InterruptedException) {
                Thread.currentThread().interrupt()
            }
        }
    }

    fun stats(): QueueStats {
        val pending: Int
        synchronized(lock) { pending = buffer.size }
        return QueueStats(pending, dropped.get(), overflow.get())
    }
}