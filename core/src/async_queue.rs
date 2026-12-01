//! async-queue — bounded non-blocking queue, drop-oldest + overflow counter (ACR-8).
//!
//! Enqueue never blocks: on overflow the OLDEST record is dropped and the
//! dropped/overflow counters are incremented. A single worker thread drains
//! the buffer; `flush()` waits until the buffer is empty and the worker is
//! idle before returning (ACR-8 fail-closed semantics).

use std::collections::VecDeque;
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{Arc, Condvar, Mutex};
#[cfg(not(target_arch = "wasm32"))]
use std::thread::JoinHandle;

use crate::envelope::Envelope;

/// Default queue capacity (matches conformance fixture `queue.capacity`).
pub const DEFAULT_CAPACITY: usize = 1024;

struct Inner {
    capacity: usize,
    buffer: Mutex<VecDeque<Envelope>>,
    cv: Condvar,
    closed: AtomicBool,
    active: AtomicU64,
    drain_fn: Arc<dyn Fn(Envelope) + Send + Sync>,
}

pub struct AsyncQueue {
    inner: Arc<Inner>,
    dropped: AtomicU64,
    overflow: AtomicU64,
    #[cfg(not(target_arch = "wasm32"))]
    worker: Mutex<Option<JoinHandle<()>>>,
}

/// Decrements the `active` counter on drop, so a panicking drain fn still lets
/// `flush()` observe the worker as idle (never hang).
struct ActiveGuard<'a>(&'a AtomicU64);

impl Drop for ActiveGuard<'_> {
    fn drop(&mut self) {
        self.0.fetch_sub(1, Ordering::AcqRel);
    }
}

/// Snapshot of queue counters.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub struct QueueStats {
    pub pending: usize,
    pub dropped: u64,
    pub overflow_count: u64,
}

impl AsyncQueue {
    pub fn new(
        drain_fn: impl Fn(Envelope) + Send + Sync + 'static,
        capacity: usize,
    ) -> Self {
        let inner = Arc::new(Inner {
            capacity: if capacity > 0 { capacity } else { DEFAULT_CAPACITY },
            buffer: Mutex::new(VecDeque::new()),
            cv: Condvar::new(),
            closed: AtomicBool::new(false),
            active: AtomicU64::new(0),
            drain_fn: Arc::new(drain_fn),
        });
        let q = AsyncQueue {
            inner: Arc::clone(&inner),
            dropped: AtomicU64::new(0),
            overflow: AtomicU64::new(0),
            #[cfg(not(target_arch = "wasm32"))]
            worker: Mutex::new(None),
        };
        #[cfg(not(target_arch = "wasm32"))]
        {
            *q.worker.lock().unwrap() = Some(q.spawn_worker(inner));
        }
        #[cfg(target_arch = "wasm32")]
        {
            drop(inner);
        }
        q
    }

    #[cfg(not(target_arch = "wasm32"))]
    fn spawn_worker(&self, inner: Arc<Inner>) -> JoinHandle<()> {
        std::thread::Builder::new()
            .name("kylinlogger-drain".into())
            .spawn(move || loop {
                let env = {
                    let mut buf = inner.buffer.lock().unwrap();
                    while buf.is_empty() && !inner.closed.load(Ordering::Acquire) {
                        buf = inner.cv.wait(buf).unwrap();
                    }
                    match buf.pop_front() {
                        // Mark "active" while STILL holding the buffer lock:
                        // flush() takes the same lock, so it can never observe
                        // (empty && idle) while an item is in flight.
                        Some(e) => {
                            inner.active.fetch_add(1, Ordering::AcqRel);
                            e
                        }
                        None => break, // empty AND closed -> worker exits
                    }
                };
                let _active = ActiveGuard(&inner.active);
                // A panicking sink must never kill the worker (that would hang
                // flush() forever): drop the record, keep the pipeline alive.
                let _ = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
                    (inner.drain_fn)(env);
                }));
            })
            .expect("spawn kylinlogger drain worker")
    }

    /// Thread-free drain for wasm32: the JS host drives the queue synchronously
    /// from `enqueue` / `flush`. Same fail-closed rules as the worker thread —
    /// a panicking sink drops that record and never kills the pipeline.
    #[cfg(target_arch = "wasm32")]
    fn drain_pending(&self) {
        loop {
            let env = {
                let mut buf = self.inner.buffer.lock().unwrap();
                match buf.pop_front() {
                    Some(e) => {
                        self.inner.active.fetch_add(1, Ordering::AcqRel);
                        e
                    }
                    None => break,
                }
            };
            let _active = ActiveGuard(&self.inner.active);
            let _ = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
                (self.inner.drain_fn)(env);
            }));
        }
    }

    /// Non-blocking enqueue. On overflow: drop oldest, increment counters.
    pub fn enqueue(&self, envelope: Envelope) {
        {
            let mut buf = self.inner.buffer.lock().unwrap();
            if buf.len() >= self.inner.capacity {
                buf.pop_front();
                self.dropped.fetch_add(1, Ordering::Relaxed);
                self.overflow.fetch_add(1, Ordering::Relaxed);
            }
            buf.push_back(envelope);
        }
        self.inner.cv.notify_one();
        #[cfg(target_arch = "wasm32")]
        self.drain_pending();
    }

    /// Flush: wait until the buffer is empty AND the worker is idle.
    pub fn flush(&self) {
        #[cfg(target_arch = "wasm32")]
        self.drain_pending();
        loop {
            let empty = self.inner.buffer.lock().unwrap().is_empty();
            let idle = self.inner.active.load(Ordering::Acquire) == 0;
            if empty && idle {
                return;
            }
            self.inner.cv.notify_one();
            #[cfg(not(target_arch = "wasm32"))]
            std::thread::sleep(std::time::Duration::from_millis(2));
        }
    }

    /// Close the queue: the worker stops once the buffer drains.
    pub fn close(&self) {
        self.inner.closed.store(true, Ordering::Release);
        self.inner.cv.notify_one();
    }

    pub fn stats(&self) -> QueueStats {
        QueueStats {
            pending: self.inner.buffer.lock().unwrap().len(),
            dropped: self.dropped.load(Ordering::Relaxed),
            overflow_count: self.overflow.load(Ordering::Relaxed),
        }
    }

    #[cfg(not(target_arch = "wasm32"))]
    fn join_worker(&self) {
        if let Some(handle) = self.worker.lock().unwrap().take() {
            self.close();
            let _ = handle.join();
        }
    }
}

impl Drop for AsyncQueue {
    fn drop(&mut self) {
        #[cfg(not(target_arch = "wasm32"))]
        self.join_worker();
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::atomic::AtomicUsize;

    fn env(msg: &str) -> Envelope {
        crate::envelope::assemble(crate::envelope::AssembleInput {
            level: "info".into(),
            service: "svc".into(),
            component: "app".into(),
            message: msg.into(),
            fields: None,
            trace_id: None,
            span_id: None,
            device_id: "d".repeat(16),
        })
    }

    #[test]
    fn drops_oldest_on_overflow_and_counts() {
        let drained: Arc<Mutex<Vec<String>>> = Arc::new(Mutex::new(Vec::new()));
        let d2 = Arc::clone(&drained);
        let gate = Arc::new((Mutex::new(false), Condvar::new()));
        let drain_gate = Arc::clone(&gate);
        let q = AsyncQueue::new(
            move |e| {
                let (lock, cvar) = &*drain_gate;
                let mut ready = lock.lock().unwrap();
                while !*ready {
                    ready = cvar.wait(ready).unwrap();
                }
                drop(ready);
                d2.lock().unwrap().push(e.message);
            },
            4,
        );
        for i in 0..100 {
            q.enqueue(env(&format!("m{i}")));
        }
        {
            let (lock, cvar) = &*gate;
            *lock.lock().unwrap() = true;
            cvar.notify_all();
        }
        q.flush();
        let stats = q.stats();
        assert!(stats.overflow_count > 0, "overflow must trigger");
        assert_eq!(stats.dropped, stats.overflow_count);
        let lines = drained.lock().unwrap().clone();
        assert_eq!(lines.len(), 100 - stats.dropped as usize);
        assert_eq!(stats.dropped as usize, 100 - lines.len());
    }

    #[test]
    fn flush_drains_everything() {
        let drained = Arc::new(AtomicUsize::new(0));
        let d2 = Arc::clone(&drained);
        let q = AsyncQueue::new(
            move |_| {
                d2.fetch_add(1, Ordering::Relaxed);
            },
            1024,
        );
        for i in 0..25 {
            q.enqueue(env(&format!("m{i}")));
        }
        q.flush();
        assert_eq!(drained.load(Ordering::Relaxed), 25);
    }
}
