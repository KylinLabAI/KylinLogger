// logger — public API surface of the KylinLogger Go adapter.
//
// One-line adoption (ui_design §5.1): Init returns a Logger whose log
// statements are identical to the wrapped native logger's, so existing app
// calls keep working unchanged (ACR-9). The pipeline is:
//
//   gate -> envelope -> async-queue -> redaction-sink -> destinations
//
// (tech_design §4.1). Every failure on the log path is fail-closed: a safe
// placeholder (`***`) or a drop — never raw sensitive data, never a crash.

package kylinlogger

import (
	"os"
	"strings"
	"sync"
)

// InitOptions is the bootstrap options (mirror of the TS/Rust InitOptions).
type InitOptions struct {
	// Service is the logical service name, cross-process constant (required).
	Service string
	// Level is the severity gate override ('trace'..'fatal'); default resolved
	// from env.
	Level string
	// Dest is the KYLIN_LOG_DEST override: 'file' | 'console' | comma-combined.
	Dest string
	// LogDir is the KYLIN_LOG_DIR override.
	LogDir string
	// TestMode overrides KYLIN_TEST_MODE; test runs redirect to temp.
	TestMode *bool
}

// Logger is the logger handle. Child loggers share the same pipeline state.
type Logger struct {
	state          *inner
	fixedComponent string
}

type inner struct {
	service string
	gateMu  sync.Mutex
	gate    string
	queue   *AsyncQueue
}

// DetectContainer detects container environments (contract §11).
// Env-driven; overridable.
func DetectContainer() bool {
	if v, ok := os.LookupEnv("KYLIN_CONTAINER"); ok {
		v = strings.ToLower(strings.TrimSpace(v))
		return v == "1" || v == "true"
	}
	_, k := os.LookupEnv("KUBERNETES_SERVICE_HOST")
	_, d := os.LookupEnv("DOCKER_CONTAINER")
	return k || d
}

func buildInner(opts *InitOptions) *inner {
	service := strings.TrimSpace(opts.Service)
	if service == "" {
		service = "unknown"
	}
	testMode := false
	if opts.TestMode != nil {
		testMode = *opts.TestMode
	} else {
		testMode = os.Getenv("KYLIN_TEST_MODE") == "1"
	}
	containerMode := DetectContainer()
	dest := opts.Dest
	if dest == "" {
		dest = os.Getenv("KYLIN_LOG_DEST")
	}
	logDir := opts.LogDir
	if logDir == "" {
		logDir = os.Getenv("KYLIN_LOG_DIR")
	}

	destinations := NewDestinations(DestConfig{
		Dest:          dest,
		Service:       service,
		LogDir:        logDir,
		TestMode:      testMode,
		ContainerMode: containerMode,
		Rotation:      DefaultRotation,
	})

	// The redactor is resolved NOW: env state at init time decides fail-closed
	// behavior deterministically (no global cache -> tests can flip env).
	redactor := NewRedactor()
	queue := NewAsyncQueue(func(env Envelope) {
		masked, ok := redactor.Mask(env)
		if !ok {
			masked = FailClosed(env) // never the raw envelope
		}
		destinations.Write(masked)
	}, DefaultCapacity)

	effective := ResolveEffective(os.Getenv("KYLIN_LOG_LEVEL"), opts.Level)
	// Pre-load device_id so init is cheap and the first log call never blocks
	// on identity resolution (ACR-4).
	CurrentDeviceID()

	return &inner{
		service: service,
		gate:    effective,
		queue:   queue,
	}
}

// Init is the one-line bootstrap. Init failure is non-fatal: the caller gets
// a degraded Logger that silently drops (fail-closed, never raw, never
// crashes; ACR-9).
func Init(opts InitOptions) *Logger {
	return &Logger{state: buildInner(&opts)}
}

func (l *Logger) emit(level, component, message string, fields map[string]any) {
	if l.state == nil {
		return // degraded: silent-drop (fail-closed, never raw)
	}
	st := l.state
	std := MapNative(level)
	st.gateMu.Lock()
	gate := st.gate
	st.gateMu.Unlock()
	if !Passes(std, gate) {
		return // silent drop below the gate
	}
	ctx := currentTrace()
	comp := l.fixedComponent
	if comp == "" {
		comp = component
	}
	var traceID, spanID *string
	if ctx != nil {
		t := ctx.TraceID
		traceID = &t
		if ctx.SpanID != nil {
			s := *ctx.SpanID
			spanID = &s
		}
	}
	env := Assemble(AssembleInput{
		Level:     std,
		Service:   st.service,
		Component: comp,
		Message:   message,
		Fields:    fields,
		TraceID:   traceID,
		SpanID:    spanID,
		DeviceID:  CurrentDeviceID(),
	})
	st.queue.Enqueue(env) // never blocks (ACR-8)
}

// Log emits at an arbitrary native level.
func (l *Logger) Log(level, component, message string, fields map[string]any) {
	l.emit(level, component, message, fields)
}

// Trace emits at TRACE (gated).
func (l *Logger) Trace(component, message string, fields map[string]any) {
	l.emit("trace", component, message, fields)
}

// Debug emits at DEBUG (gated).
func (l *Logger) Debug(component, message string, fields map[string]any) {
	l.emit("debug", component, message, fields)
}

// Info emits at INFO (gated).
func (l *Logger) Info(component, message string, fields map[string]any) {
	l.emit("info", component, message, fields)
}

// Warn emits at WARN (gated).
func (l *Logger) Warn(component, message string, fields map[string]any) {
	l.emit("warn", component, message, fields)
}

// Error emits at ERROR (gated).
func (l *Logger) Error(component, message string, fields map[string]any) {
	l.emit("error", component, message, fields)
}

// Fatal emits at FATAL (gated).
func (l *Logger) Fatal(component, message string, fields map[string]any) {
	l.emit("fatal", component, message, fields)
}

// WithTrace runs f with trace_id/span_id bound for the duration of the call
// on the calling goroutine (goroutine-local carrier; ACR-3).
func (l *Logger) WithTrace(traceID string, spanID *string, f func()) {
	withTrace(traceID, spanID, f)
}

// Child returns a child logger with a fixed component name (shares the
// pipeline state).
func (l *Logger) Child(component string) *Logger {
	return &Logger{state: l.state, fixedComponent: component}
}

// SetLevel overrides the severity gate at runtime (env KYLIN_LOG_LEVEL still
// wins when set).
func (l *Logger) SetLevel(level string) {
	if l.state != nil {
		l.state.gateMu.Lock()
		l.state.gate = ResolveEffective(os.Getenv("KYLIN_LOG_LEVEL"), level)
		l.state.gateMu.Unlock()
	}
}

// Flush waits until the queue is drained and the worker is idle.
func (l *Logger) Flush() {
	if l.state != nil {
		l.state.queue.Flush()
	}
}

// QueueStats returns a snapshot of the queue counters.
func (l *Logger) QueueStats() QueueStats {
	if l.state != nil {
		return l.state.queue.Stats()
	}
	return QueueStats{}
}

// Service returns the current service name (never empty; defaults to
// "unknown").
func (l *Logger) Service() string {
	if l.state != nil {
		return l.state.service
	}
	return "unknown"
}