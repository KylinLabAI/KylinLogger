// Package kylinlogger is a thin Go wrapper over the KylinLogger core C ABI.
//
// Glue only (SSoT kylin-sdk-architecture.md §4): type conversion, handle
// lifecycle, error-code -> error mapping. No business logic lives here.
//
// NOTE (deviation): Go binds the core via cgo at **compile time** (the Go
// idiom) rather than dlopen at runtime like the other wrappers. The library
// DIRECTORY is not hard-coded: the core lands under the single artifact root
// (build/<platform>/<config>/lib), whose name depends on the host — run the
// wrapper through the engine, which exports CGO_CFLAGS + CGO_LDFLAGS:
//
//	python scripts/build.py test --lang go --strict
//
// Trace context is thread-local in the core, so WithTrace pins the goroutine to
// its OS thread for the duration (see WithTrace).
package kylinlogger

/*
#cgo CFLAGS: -I${SRCDIR}/../../include
// -L is supplied by the engine via CGO_LDFLAGS (see the note above).
#cgo LDFLAGS: -lkylinlogger
#include <stdlib.h>
#include "kylinlogger.h"
*/
import "C"

import (
	"encoding/json"
	"errors"
	"runtime"
	"unsafe"
)

// Options is the create() option object (mirrors the core).
type Options struct {
	Service  string `json:"service"`
	Level    string `json:"level,omitempty"`
	Dest     string `json:"dest,omitempty"`
	LogDir   string `json:"log_dir,omitempty"`
	TestMode *bool  `json:"test_mode,omitempty"`
}

// Logger is a thin handle wrapper.
type Logger struct {
	h *C.KylinLoggerHandle
}

func lastError() error {
	p := C.kylinlogger_last_error_message()
	if p == nil {
		return errors.New("kylinlogger: unknown error")
	}
	defer C.kylinlogger_free_string(p)
	return errors.New("kylinlogger: " + C.GoString(p))
}

// Init bootstraps the logger. Glue over kylinlogger_create.
func Init(o Options) (*Logger, error) {
	b, err := json.Marshal(o)
	if err != nil {
		return nil, err
	}
	cs := C.CString(string(b))
	defer C.free(unsafe.Pointer(cs))
	h := C.kylinlogger_create(cs)
	if h == nil {
		return nil, lastError()
	}
	return &Logger{h: h}, nil
}

func (l *Logger) emit(level, component, message string, fields any) error {
	cl := C.CString(level)
	cc := C.CString(component)
	cm := C.CString(message)
	defer C.free(unsafe.Pointer(cl))
	defer C.free(unsafe.Pointer(cc))
	defer C.free(unsafe.Pointer(cm))
	var cf *C.char
	if fields != nil {
		b, err := json.Marshal(fields)
		if err != nil {
			return err
		}
		cf = C.CString(string(b))
		defer C.free(unsafe.Pointer(cf))
	}
	if rc := C.kylinlogger_log(l.h, cl, cc, cm, cf); rc != 0 {
		return lastError()
	}
	return nil
}

// Log emits one record at the given level.
func (l *Logger) Log(level, component, message string, fields any) error {
	return l.emit(level, component, message, fields)
}

func (l *Logger) Trace(component, message string, fields any) error { return l.emit("trace", component, message, fields) }
func (l *Logger) Debug(component, message string, fields any) error { return l.emit("debug", component, message, fields) }
func (l *Logger) Info(component, message string, fields any) error  { return l.emit("info", component, message, fields) }
func (l *Logger) Warn(component, message string, fields any) error  { return l.emit("warn", component, message, fields) }
func (l *Logger) Error(component, message string, fields any) error { return l.emit("error", component, message, fields) }
func (l *Logger) Fatal(component, message string, fields any) error { return l.emit("fatal", component, message, fields) }

// Child returns a child logger with a fixed component name.
func (l *Logger) Child(component string) (*Logger, error) {
	cc := C.CString(component)
	defer C.free(unsafe.Pointer(cc))
	h := C.kylinlogger_child(l.h, cc)
	if h == nil {
		return nil, lastError()
	}
	return &Logger{h: h}, nil
}

// SetLevel adjusts the runtime severity gate.
func (l *Logger) SetLevel(level string) error {
	cl := C.CString(level)
	defer C.free(unsafe.Pointer(cl))
	if C.kylinlogger_set_level(l.h, cl) != 0 {
		return lastError()
	}
	return nil
}

// Flush drains the async queue.
func (l *Logger) Flush() error {
	if C.kylinlogger_flush(l.h) != 0 {
		return lastError()
	}
	return nil
}

// QueueDropped returns the bounded-queue overflow counter.
func (l *Logger) QueueDropped() uint64 {
	return uint64(C.kylinlogger_queue_dropped(l.h))
}

// WithTrace binds a trace context for the duration of fn (thread-local).
//
// The core's trace carrier is thread-local while Go schedules goroutines across
// OS threads, so the goroutine is pinned for the duration (LockOSThread).
func (l *Logger) WithTrace(traceID, spanID string, fn func() error) error {
	ct := C.CString(traceID)
	defer C.free(unsafe.Pointer(ct))
	var cs *C.char
	if spanID != "" {
		cs = C.CString(spanID)
		defer C.free(unsafe.Pointer(cs))
	}
	runtime.LockOSThread()
	if C.kylinlogger_trace_push(ct, cs) != 0 {
		runtime.UnlockOSThread()
		return lastError()
	}
	defer func() {
		C.kylinlogger_trace_pop()
		runtime.UnlockOSThread()
	}()
	return fn()
}

// Close destroys the core handle.
func (l *Logger) Close() {
	if l.h != nil {
		C.kylinlogger_destroy(l.h)
		l.h = nil
	}
}

// Version returns the core version string.
func Version() string { return C.GoString(C.kylinlogger_version()) }

// PropagationHeader returns the single-sourced trace propagation header name.
func PropagationHeader() string { return C.GoString(C.kylinlogger_propagation_header()) }
