// trace-context — trace_id/span_id binding via a thread-local carrier +
// X-Trace-Id (ACR-3). 1:1 port of adapters/rust/src/trace_context.rs.
#pragma once

#include <string>
#include <vector>

namespace kylinlogger {
namespace trace_context {

/// The single-sourced propagation header name.
inline constexpr const char* PROPAGATION_HEADER = "X-Trace-Id";

/// Current trace context.
struct TraceCtx {
    std::string trace_id;
    std::string span_id; // empty == None
};

/// Thread-local stack carrier (nested calls stack; propagation across async
/// boundaries is the app's responsibility — same default as `tracing` spans).
inline thread_local std::vector<TraceCtx> g_stack;

/// Run `f` with trace_id/span_id bound for the duration of the call. An RAII
/// guard pops the pushed context on return AND on exception unwinding — same
/// semantics as Rust's Drop guard.
template <typename F>
decltype(auto) with_trace(const std::string& trace_id, const std::string* span_id, F&& f) {
    struct Guard {
        ~Guard() {
            if (!g_stack.empty()) g_stack.pop_back();
        }
    };
    g_stack.push_back(TraceCtx{trace_id, span_id ? *span_id : ""});
    Guard g;
    return f();
}

/// Current trace context, or nullptr when no context is active.
inline const TraceCtx* current() {
    return g_stack.empty() ? nullptr : &g_stack.back();
}

/// The single-sourced propagation header name.
inline const char* propagation_header() { return PROPAGATION_HEADER; }

} // namespace trace_context
} // namespace kylinlogger
