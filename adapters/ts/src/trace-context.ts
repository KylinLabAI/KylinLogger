// trace-context — trace_id/span_id binding via AsyncLocalStorage + X-Trace-Id (ACR-3, tech_design §3.3/§4.4).

import { AsyncLocalStorage } from 'node:async_hooks';

export interface TraceCtx {
  trace_id: string;
  span_id: string | null;
}

export const PROPAGATION_HEADER = 'X-Trace-Id';

const storage = new AsyncLocalStorage<TraceCtx>();

/** Run fn with trace_id/span_id bound for its whole async scope. */
export function with_trace<T>(trace_id: string, span_id: string | null, fn: () => T): T {
  return storage.run({ trace_id, span_id }, fn);
}

/** Current trace context, or null when no context is active. */
export function current(): TraceCtx | null {
  return storage.getStore() ?? null;
}

/** The single-sourced propagation header name. */
export function propagation_header(): string {
  return PROPAGATION_HEADER;
}
