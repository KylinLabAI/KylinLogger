// async-queue — bounded non-blocking queue, drop-oldest + overflow counter
// (ACR-8).
//
// Enqueue never blocks: on overflow the OLDEST record is dropped (the FIFO
// head of the buffered channel) and the dropped/overflow counters are
// incremented. A single worker goroutine drains the buffer; Flush() waits
// until the buffer is empty and the worker is idle before returning (ACR-8
// fail-closed semantics).

package kylinlogger

import (
	"sync"
	"sync/atomic"
	"time"
)

// DefaultCapacity matches the conformance fixture `queue.capacity`.
const DefaultCapacity = 1024

// QueueStats is a snapshot of the queue counters.
type QueueStats struct {
	Pending       int
	Dropped       uint64
	OverflowCount uint64
}

// AsyncQueue is a bounded non-blocking FIFO with a single drain worker.
//
// Flush() synchronizes on counters rather than an in-flight flag. The
// `enqueued` counter is marked BEFORE a record becomes visible to the worker
// (Enqueue() increments it while holding the producer mutex, then sends —
// never the other way around), and the worker increments `drained` only after
// drainFn completes. Flush() therefore returns only when every accepted
// record has been fully drained: there is no receive->mark or send->mark
// window where Flush() could observe drained == enqueued while a record is
// still mid-drain (unlike an `active` counter incremented after the channel
// receive). Overflow evictions decrement `enqueued` atomically with the
// eviction, so an evicted record is never waited on.
type AsyncQueue struct {
	mu       sync.Mutex // serializes producers (Enqueue accept-mark + evict)
	buf      chan Envelope
	closed   atomic.Bool
	enqueued atomic.Int64
	drained  atomic.Int64
	dropped  atomic.Uint64
	overflow atomic.Uint64
	drainFn  func(Envelope)
	done     chan struct{}

	closeOnce sync.Once
}

// NewAsyncQueue starts a queue with a drain worker. capacity <= 0 falls back
// to DefaultCapacity.
func NewAsyncQueue(drainFn func(Envelope), capacity int) *AsyncQueue {
	if capacity <= 0 {
		capacity = DefaultCapacity
	}
	q := &AsyncQueue{
		buf:     make(chan Envelope, capacity),
		drainFn: drainFn,
		done:    make(chan struct{}),
	}
	go q.worker()
	return q
}

func (q *AsyncQueue) worker() {
	defer close(q.done)
	for env := range q.buf {
		q.drainFn(env)
		q.drained.Add(1)
	}
}

// Enqueue appends one envelope. Never blocks; on overflow the oldest record
// is dropped and the counters are incremented. After Close, enqueues are
// silently dropped (fail-closed).
func (q *AsyncQueue) Enqueue(env Envelope) {
	if q.closed.Load() {
		return
	}
	q.mu.Lock()
	if len(q.buf) >= cap(q.buf) {
		select {
		case <-q.buf:
			// Evicted the FIFO head (oldest): it will never be drained, so
			// un-count it — Flush() must not wait for it.
			q.dropped.Add(1)
			q.overflow.Add(1)
			q.enqueued.Add(-1)
		default:
			// The worker drained a slot concurrently; the buffer now has
			// space, so no eviction is needed (and none was dropped).
		}
	}
	// Mark BEFORE the send so the record is counted the instant it becomes
	// visible to the worker. The send cannot block: a free slot was
	// guaranteed above (eviction or concurrent worker drain), and producers
	// are serialized by the mutex.
	q.enqueued.Add(1)
	q.buf <- env
	q.mu.Unlock()
}

// Flush waits until every accepted record has been fully drained
// (drained == enqueued).
func (q *AsyncQueue) Flush() {
	for {
		if q.drained.Load() == q.enqueued.Load() {
			return
		}
		time.Sleep(2 * time.Millisecond)
	}
}

// Close stops the queue: the worker drains the remaining buffer and exits.
// Must not race with Enqueue.
func (q *AsyncQueue) Close() {
	q.closeOnce.Do(func() {
		q.closed.Store(true)
		close(q.buf)
	})
	<-q.done
}

// Stats returns a snapshot of the queue counters.
func (q *AsyncQueue) Stats() QueueStats {
	return QueueStats{
		Pending:       len(q.buf),
		Dropped:       q.dropped.Load(),
		OverflowCount: q.overflow.Load(),
	}
}