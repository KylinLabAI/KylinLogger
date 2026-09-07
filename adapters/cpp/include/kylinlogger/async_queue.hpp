// async-queue — bounded non-blocking queue, drop-oldest + overflow counter
// (ACR-8). Enqueue never blocks: on overflow the OLDEST record is dropped and
// the dropped/overflow counters are incremented. A single worker thread drains
// the buffer; `flush()` waits until the buffer is empty and the worker is
// idle before returning (ACR-8 fail-closed semantics).
// 1:1 port of adapters/rust/src/async_queue.rs.
#pragma once

#include <atomic>
#include <condition_variable>
#include <cstdint>
#include <deque>
#include <functional>
#include <memory>
#include <mutex>
#include <thread>

#include "envelope.hpp"

namespace kylinlogger {
namespace async_queue {

/// Default queue capacity (matches conformance fixture `queue.capacity`).
inline constexpr size_t DEFAULT_CAPACITY = 1024;

/// Snapshot of queue counters.
struct QueueStats {
    size_t pending = 0;
    uint64_t dropped = 0;
    uint64_t overflow_count = 0;
};

class AsyncQueue {
public:
    using DrainFn = std::function<void(const envelope::Envelope&)>;

    AsyncQueue(DrainFn drain, size_t capacity) {
        auto inner = std::make_shared<Inner>();
        inner->capacity = capacity > 0 ? capacity : DEFAULT_CAPACITY;
        inner->drain_fn = std::move(drain);
        inner_ = inner;
        worker_ = std::thread([inner] {
            for (;;) {
                envelope::Envelope env;
                {
                    std::unique_lock<std::mutex> lk(inner->mtx);
                    inner->cv.wait(lk, [&] { return !inner->buffer.empty() || inner->closed; });
                    if (inner->buffer.empty() && inner->closed) break; // empty AND closed -> exit
                    env = std::move(inner->buffer.front());
                    inner->buffer.pop_front();
                    // Mark in-flight WHILE holding the lock so flush() can never
                    // observe an empty buffer with active==0 while a record is
                    // still being drained (flush() may only see buffer-not-empty
                    // or active>0 -> it cannot return early).
                    inner->active.fetch_add(1, std::memory_order_acq_rel);
                }
                try {
                    inner->drain_fn(env);
                } catch (...) {
                    // Fail-closed: a sink error must never kill the drain worker —
                    // otherwise flush() would hang forever. Drop the record (never
                    // raw) and keep draining.
                }
                inner->active.fetch_sub(1, std::memory_order_acq_rel);
            }
        });
    }

    ~AsyncQueue() {
        close();
        if (worker_.joinable()) worker_.join();
    }

    AsyncQueue(const AsyncQueue&) = delete;
    AsyncQueue& operator=(const AsyncQueue&) = delete;

    /// Non-blocking enqueue. On overflow: drop oldest, increment counters.
    void enqueue(const envelope::Envelope& env) {
        {
            std::lock_guard<std::mutex> lk(inner_->mtx);
            if (inner_->buffer.size() >= inner_->capacity) {
                inner_->buffer.pop_front();
                dropped_.fetch_add(1, std::memory_order_relaxed);
                overflow_.fetch_add(1, std::memory_order_relaxed);
            }
            inner_->buffer.push_back(env);
        }
        inner_->cv.notify_one();
    }

    /// Flush: wait until the buffer is empty AND the worker is idle.
    void flush() {
        for (;;) {
            bool empty;
            {
                std::lock_guard<std::mutex> lk(inner_->mtx);
                empty = inner_->buffer.empty();
            }
            if (empty && inner_->active.load(std::memory_order_acquire) == 0) return;
            inner_->cv.notify_one();
            std::this_thread::sleep_for(std::chrono::milliseconds(2));
        }
    }

    /// Close the queue: the worker stops once the buffer drains.
    void close() {
        {
            std::lock_guard<std::mutex> lk(inner_->mtx);
            inner_->closed = true;
        }
        inner_->cv.notify_one();
    }

    QueueStats stats() const {
        size_t pending;
        {
            std::lock_guard<std::mutex> lk(inner_->mtx);
            pending = inner_->buffer.size();
        }
        QueueStats s;
        s.pending = pending;
        s.dropped = dropped_.load(std::memory_order_relaxed);
        s.overflow_count = overflow_.load(std::memory_order_relaxed);
        return s;
    }

private:
    struct Inner {
        size_t capacity = DEFAULT_CAPACITY;
        std::mutex mtx;
        std::condition_variable cv;
        std::deque<envelope::Envelope> buffer;
        bool closed = false;
        std::atomic<uint64_t> active{0};
        DrainFn drain_fn;
    };
    std::shared_ptr<Inner> inner_;
    std::thread worker_;
    std::atomic<uint64_t> dropped_{0};
    std::atomic<uint64_t> overflow_{0};
};

} // namespace async_queue
} // namespace kylinlogger
