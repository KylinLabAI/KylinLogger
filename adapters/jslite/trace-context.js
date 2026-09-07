// trace-context - trace_id/span_id binding via AsyncLocalStorage + X-Trace-Id (ACR-3, tech_design 3.3/4.4).
'use strict';

const { AsyncLocalStorage } = require('node:async_hooks');

// The single-sourced propagation header name.
const PROPAGATION_HEADER = 'X-Trace-Id';

const storage = new AsyncLocalStorage();

// Run fn with trace_id/span_id bound for its whole async scope.
function with_trace(trace_id, span_id, fn) {
  return storage.run({ trace_id, span_id }, fn);
}

// Current trace context, or null when no context is active.
function current() {
  return storage.getStore() ?? null;
}

// The single-sourced propagation header name.
function propagation_header() {
  return PROPAGATION_HEADER;
}

module.exports = { PROPAGATION_HEADER, with_trace, current, propagation_header };