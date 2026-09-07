// adapter — public API surface of the KylinLogger C++ adapter.
//
// One-line adoption (ui_design §5.1): init() returns a Logger whose log
// statements are identical to the wrapped native logger's, so existing app
// calls keep working unchanged (ACR-9). The pipeline is:
//
//   gate -> envelope -> async-queue -> redaction-sink -> destinations
//
// (tech_design §4.1). Every failure on the log path is fail-closed: a safe
// placeholder (`***`) or a drop — never raw sensitive data, never a crash.
// 1:1 port of adapters/rust/src/adapter.rs.
#pragma once

#include <memory>
#include <mutex>
#include <optional>
#include <string>
#include <utility>

#include "async_queue.hpp"
#include "destinations.hpp"
#include "device_id.hpp"
#include "envelope.hpp"
#include "json.hpp"
#include "level_gate.hpp"
#include "path_resolver.hpp"
#include "platform.hpp"
#include "redaction_sink.hpp"
#include "trace_context.hpp"

namespace kylinlogger {

/// Bootstrap options (mirror of `adapters/ts/src/index.ts` InitOptions and
/// `adapters/rust/src/adapter.rs` InitOptions).
struct InitOptions {
    /// Logical service name, cross-process constant (required).
    std::string service;
    /// Severity gate override ('trace'..'fatal'); default resolved from env.
    std::optional<std::string> level;
    /// KYLIN_LOG_DEST override: 'file' | 'console' | comma-combined.
    std::optional<std::string> dest;
    /// KYLIN_LOG_DIR override.
    std::optional<std::string> log_dir;
    /// KYLIN_TEST_MODE override; test runs redirect to temp.
    std::optional<bool> test_mode;
};

/// Detect container environments (contract §11). Env-driven; overridable.
inline bool detect_container() {
    auto forced = platform::get_env("KYLIN_CONTAINER");
    if (forced) {
        std::string v = platform::to_lower(platform::trim(*forced));
        return v == "1" || v == "true";
    }
    return platform::get_env("KUBERNETES_SERVICE_HOST").has_value() ||
           platform::get_env("DOCKER_CONTAINER").has_value();
}

/// The logger handle. Cheap to copy; `child` shares the same pipeline state.
class Logger {
public:
    /// Default-constructed Logger is degraded (silent-drop, fail-closed).
    Logger() = default;

    void log(const std::string& level, const std::string& component,
             const std::string& message, std::optional<json::Value> fields = std::nullopt);
    void trace(const std::string& component, const std::string& message,
               std::optional<json::Value> fields = std::nullopt);
    void debug(const std::string& component, const std::string& message,
               std::optional<json::Value> fields = std::nullopt);
    void info(const std::string& component, const std::string& message,
              std::optional<json::Value> fields = std::nullopt);
    void warn(const std::string& component, const std::string& message,
              std::optional<json::Value> fields = std::nullopt);
    void error(const std::string& component, const std::string& message,
               std::optional<json::Value> fields = std::nullopt);
    void fatal(const std::string& component, const std::string& message,
               std::optional<json::Value> fields = std::nullopt);

    /// Run `f` with trace_id/span_id bound for the duration of the call
    /// (thread-local carrier; ACR-3).
    template <typename F>
    decltype(auto) with_trace(const std::string& trace_id, const std::string* span_id, F&& f) {
        return trace_context::with_trace(trace_id, span_id, std::forward<F>(f));
    }

    /// Child logger with a fixed component name (shares the pipeline state).
    Logger child(const std::string& component) const;

    void set_level(const std::string& level);

    /// Flush: wait until the queue is drained and the worker is idle.
    void flush();

    async_queue::QueueStats queue_stats() const;

    /// Current service name (never empty; defaults to "unknown").
    std::string service() const;

private:
    friend Logger init(const InitOptions& opts);
    void emit(const std::string& level, const std::string& component,
              const std::string& message, std::optional<json::Value> fields);

    /// Shared runtime state for one Logger (and its children).
    struct Inner {
        std::string service;
        std::string gate;
        mutable std::mutex gate_mtx;
        std::shared_ptr<async_queue::AsyncQueue> queue;
        std::shared_ptr<destinations::Destinations> destinations;
    };
    std::shared_ptr<Inner> state_;
    std::string fixed_component_;
};

inline void Logger::emit(const std::string& level, const std::string& component,
                         const std::string& message, std::optional<json::Value> fields) {
    if (!state_) return; // degraded: silent-drop (fail-closed, never raw)
    std::string std = level_gate::map_native(level);
    std::string gate;
    {
        std::lock_guard<std::mutex> lk(state_->gate_mtx);
        gate = state_->gate;
    }
    if (!level_gate::passes(std, gate)) return; // silent drop below the gate

    const trace_context::TraceCtx* ctx = trace_context::current();
    std::string comp = fixed_component_.empty() ? component : fixed_component_;
    envelope::AssembleInput in;
    in.level = std;
    in.service = state_->service;
    in.component = comp;
    in.message = message;
    in.fields = std::move(fields);
    if (ctx) {
        in.trace_id = ctx->trace_id;
        in.span_id = ctx->span_id;
    }
    in.device_id = device_id::current();
    state_->queue->enqueue(envelope::assemble(in)); // never blocks (ACR-8)
}

inline void Logger::log(const std::string& level, const std::string& component,
                        const std::string& message, std::optional<json::Value> fields) {
    emit(level, component, message, std::move(fields));
}
inline void Logger::trace(const std::string& component, const std::string& message,
                          std::optional<json::Value> fields) {
    emit("trace", component, message, std::move(fields));
}
inline void Logger::debug(const std::string& component, const std::string& message,
                          std::optional<json::Value> fields) {
    emit("debug", component, message, std::move(fields));
}
inline void Logger::info(const std::string& component, const std::string& message,
                         std::optional<json::Value> fields) {
    emit("info", component, message, std::move(fields));
}
inline void Logger::warn(const std::string& component, const std::string& message,
                         std::optional<json::Value> fields) {
    emit("warn", component, message, std::move(fields));
}
inline void Logger::error(const std::string& component, const std::string& message,
                          std::optional<json::Value> fields) {
    emit("error", component, message, std::move(fields));
}
inline void Logger::fatal(const std::string& component, const std::string& message,
                          std::optional<json::Value> fields) {
    emit("fatal", component, message, std::move(fields));
}

inline Logger Logger::child(const std::string& component) const {
    Logger l;
    l.state_ = state_;
    l.fixed_component_ = component;
    return l;
}

inline void Logger::set_level(const std::string& level) {
    if (!state_) return;
    auto env_level = platform::get_env("KYLIN_LOG_LEVEL");
    std::string effective = level_gate::resolve_effective(env_level ? &*env_level : nullptr, &level);
    std::lock_guard<std::mutex> lk(state_->gate_mtx);
    state_->gate = effective;
}

inline void Logger::flush() {
    if (state_) state_->queue->flush();
}

inline async_queue::QueueStats Logger::queue_stats() const {
    if (state_) return state_->queue->stats();
    return async_queue::QueueStats{};
}

inline std::string Logger::service() const {
    return state_ ? state_->service : "unknown";
}

/// One-line bootstrap. Returns a Logger; init failure is non-fatal — the
/// caller gets a degraded Logger that silently drops (fail-closed, never raw,
/// never crashes; ACR-9).
inline Logger init(const InitOptions& opts) {
    try {
        std::string service = platform::trim(opts.service).empty() ? "unknown"
                                                                   : platform::trim(opts.service);
        bool test_mode;
        if (opts.test_mode) {
            test_mode = *opts.test_mode;
        } else {
            auto tm = platform::get_env("KYLIN_TEST_MODE");
            test_mode = tm && *tm == "1";
        }
        bool container_mode = detect_container();
        std::string dest = opts.dest.value_or(platform::get_env_or("KYLIN_LOG_DEST", ""));
        std::optional<std::string> log_dir = opts.log_dir;
        if (!log_dir) {
            auto v = platform::get_env("KYLIN_LOG_DIR");
            if (v && !platform::trim(*v).empty()) log_dir = v;
        }

        auto destinations = std::make_shared<destinations::Destinations>(
            destinations::DestConfig{dest, service, log_dir, test_mode, container_mode,
                                     destinations::DEFAULT_ROTATION});

        // Redactor is resolved NOW: env state at init time decides fail-closed
        // behavior deterministically (no global cache -> tests can flip env).
        auto redactor = std::make_shared<redaction_sink::Redactor>();
        auto dest_for_drain = destinations;
        auto queue = std::make_shared<async_queue::AsyncQueue>(
            [redactor, dest_for_drain](const envelope::Envelope& env) {
                auto out = redactor->mask(env);
                dest_for_drain->write(out ? *out : redaction_sink::fail_closed(env));
            },
            async_queue::DEFAULT_CAPACITY);

        auto env_level = platform::get_env("KYLIN_LOG_LEVEL");
        std::string effective = level_gate::resolve_effective(env_level ? &*env_level : nullptr,
                                                              opts.level ? &*opts.level : nullptr);
        // Pre-load device_id so init is cheap and the first log call never
        // blocks on identity resolution (ACR-4).
        device_id::current();

        auto inner = std::make_shared<Logger::Inner>();
        inner->service = service;
        inner->gate = effective;
        inner->queue = queue;
        inner->destinations = destinations;

        Logger logger;
        logger.state_ = inner;
        return logger;
    } catch (...) {
        return Logger(); // degraded: silent-drop (fail-closed, never raw)
    }
}

} // namespace kylinlogger
