package ai.kylinlab.kylinlogger;

import java.util.ArrayDeque;
import java.util.concurrent.atomic.AtomicLong;
import java.util.function.Consumer;

/**
 * async-queue — bounded non-blocking queue, drop-oldest + overflow counter
 * (ACR-8). Enqueue never blocks: on overflow the OLDEST record is dropped and
 * the dropped/overflow counters are incremented. A single worker thread drains
 * the buffer; {@code flush()} waits until the buffer is empty and the worker
 * is idle before returning. Port of the Rust adapter's {@code async_queue.rs}.
 */
public final class AsyncQueue {

    /** Default queue capacity (matches conformance fixture {@code queue.capacity}). */
    public static final int DEFAULT_CAPACITY = 1024;

    /** Snapshot of queue counters. */
    public record QueueStats(int pending, long dropped, long overflowCount) {
    }

    private final int capacity;
    private final Object lock = new Object();
    private final ArrayDeque<Envelope> buffer = new ArrayDeque<>();
    private final AtomicLong dropped = new AtomicLong();
    private final AtomicLong overflow = new AtomicLong();
    private final Consumer<Envelope> drainFn;
    private boolean closed;
    private long active;

    public AsyncQueue(Consumer<Envelope> drainFn, int capacity) {
        this.drainFn = drainFn;
        this.capacity = capacity > 0 ? capacity : DEFAULT_CAPACITY;
        Thread t = new Thread(this::run, "kylinlogger-drain");
        t.setDaemon(true);
        t.start();
    }

    private void run() {
        while (true) {
            Envelope env;
            synchronized (lock) {
                while (buffer.isEmpty() && !closed) {
                    try {
                        lock.wait();
                    } catch (InterruptedException e) {
                        Thread.currentThread().interrupt();
                        return;
                    }
                }
                env = buffer.pollFirst();
                if (env == null) {
                    break; // empty AND closed -> worker exits
                }
                active++;
            }
            try {
                drainFn.accept(env);
            } catch (Throwable t) {
                // Fail-closed: a sink error must never kill the drain worker —
                // otherwise flush() would hang forever. Drop the record (never
                // raw) and keep draining. Catch Throwable (not just RuntimeException)
                // so even a JVM Error (e.g. StackOverflowError from pathological
                // fields nesting) cannot strand flush().
                System.err.println("kylinlogger drain error: " + t.getMessage());
            } finally {
                synchronized (lock) {
                    active--;
                    lock.notifyAll();
                }
            }
        }
    }

    /** Non-blocking enqueue. On overflow: drop oldest, increment counters. */
    public void enqueue(Envelope envelope) {
        synchronized (lock) {
            if (buffer.size() >= capacity) {
                buffer.pollFirst();
                dropped.incrementAndGet();
                overflow.incrementAndGet();
            }
            buffer.addLast(envelope);
            lock.notifyAll();
        }
    }

    /** Flush: wait until the buffer is empty AND the worker is idle. */
    public void flush() {
        while (true) {
            synchronized (lock) {
                if (buffer.isEmpty() && active == 0) {
                    return;
                }
            }
            try {
                Thread.sleep(2);
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
                return;
            }
        }
    }

    /** Close the queue: the worker stops once the buffer drains. */
    public void close() {
        synchronized (lock) {
            closed = true;
            lock.notifyAll();
        }
    }

    public QueueStats stats() {
        synchronized (lock) {
            return new QueueStats(buffer.size(), dropped.get(), overflow.get());
        }
    }
}
