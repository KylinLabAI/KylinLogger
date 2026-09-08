// trace-context — trace_id/span_id binding via a goroutine-local carrier +
// X-Trace-Id (ACR-3). Go has no thread-local storage in stdlib, so the
// carrier is keyed by goroutine ID (parsed from runtime.Stack — the same
// technique production Go libs use). Nested with_trace calls stack; the
// carrier is scoped to the calling goroutine, so propagation across async
// boundaries is the app's responsibility (same default as `tracing` spans).

package kylinlogger

import (
	"runtime"
	"strconv"
	"strings"
	"sync"
)

// PropagationHeader is the single-sourced propagation header name.
const PropagationHeader = "X-Trace-Id"

// TraceCtx is the current trace context.
type TraceCtx struct {
	TraceID string
	SpanID  *string
}

var (
	traceMu    sync.Mutex
	traceStack = map[uint64][]TraceCtx{}
)

// goroutineID returns the current goroutine's ID via the standard
// "goroutine <id> [<state>]:" header emitted by runtime.Stack.
func goroutineID() uint64 {
	var buf [64]byte
	n := runtime.Stack(buf[:], false)
	if n == 0 {
		return 0
	}
	s := string(buf[:n])
	const prefix = "goroutine "
	if !strings.HasPrefix(s, prefix) {
		return 0
	}
	s = s[len(prefix):]
	i := 0
	for i < len(s) && s[i] >= '0' && s[i] <= '9' {
		i++
	}
	id, _ := strconv.ParseUint(s[:i], 10, 64)
	return id
}

// withTrace runs f with trace_id/span_id bound for the duration of the call
// on the current goroutine; nested calls stack and the outer context is
// restored when f returns (even on panic, via defer).
func withTrace(traceID string, spanID *string, f func()) {
	id := goroutineID()
	traceMu.Lock()
	traceStack[id] = append(traceStack[id], TraceCtx{TraceID: traceID, SpanID: spanID})
	traceMu.Unlock()
	defer func() {
		traceMu.Lock()
		st := traceStack[id]
		if n := len(st); n > 1 {
			traceStack[id] = st[:n-1]
		} else {
			delete(traceStack, id)
		}
		traceMu.Unlock()
	}()
	f()
}

// currentTrace returns the current goroutine's active trace context, or nil
// when no context is bound.
func currentTrace() *TraceCtx {
	id := goroutineID()
	traceMu.Lock()
	defer traceMu.Unlock()
	st := traceStack[id]
	if n := len(st); n > 0 {
		c := st[n-1]
		return &c
	}
	return nil
}

// PropagationHeaderName returns the single-sourced propagation header name.
func PropagationHeaderName() string {
	return PropagationHeader
}