// envelope — assembles the 9-field mandatory JSON envelope (ACR-1).
// Pure transform; never panics on input.

package kylinlogger

import (
	"encoding/json"
	"strings"
	"time"
)

// Envelope is the 9-field mandatory envelope (contract §3.1, snake_case).
// Serialized with encoding/json; key order follows field order (the contract
// only requires exactly these 9 keys — order is irrelevant).
type Envelope struct {
	Timestamp string         `json:"timestamp"`
	Level     string         `json:"level"`
	Service   string         `json:"service"`
	TraceID   *string        `json:"trace_id"`
	SpanID    *string        `json:"span_id"`
	DeviceID  string         `json:"device_id"`
	Logger    string         `json:"logger"`
	Message   string         `json:"message"`
	Fields    map[string]any `json:"fields"`
}

// AssembleInput mirrors the Rust AssembleInput (and TS AssembleInput).
type AssembleInput struct {
	Level     string
	Service   string
	Component string
	Message   string
	Fields    map[string]any
	TraceID   *string
	SpanID    *string
	DeviceID  string
}

// isoUtcMs renders ISO-8601 UTC with milliseconds (YYYY-MM-DDTHH:MM:SS.mmmZ) —
// 24 chars, matches the conformance timestamp_pattern.
func isoUtcMs(t time.Time) string {
	return t.UTC().Format("2006-01-02T15:04:05.000Z")
}

// Assemble builds the envelope. Never fails; sanitises field/service/logger.
func Assemble(input AssembleInput) Envelope {
	fields := input.Fields
	if len(fields) == 0 {
		fields = map[string]any{}
	}
	service := input.Service
	if service == "" {
		service = "unknown"
	}
	logger := input.Component
	if logger == "" {
		logger = service
	}
	return Envelope{
		Timestamp: isoUtcMs(time.Now()),
		Level:     strings.ToUpper(input.Level),
		Service:   service,
		TraceID:   input.TraceID,
		SpanID:    input.SpanID,
		DeviceID:  input.DeviceID,
		Logger:    logger,
		Message:   input.Message,
		Fields:    fields,
	}
}

// IsoDate renders the ISO-8601 date only (YYYY-MM-DD) — used by the rotating
// file sink.
func IsoDate(t time.Time) string {
	return t.UTC().Format("2006-01-02")
}

// ToLine serialises an envelope to a single JSON line; never fails.
func ToLine(e *Envelope) string {
	b, err := json.Marshal(e)
	if err != nil {
		return "{}"
	}
	return string(b)
}