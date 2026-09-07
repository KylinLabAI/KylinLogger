// envelope - assembles the 9-field mandatory JSON envelope (ACR-1, tech_design 2.1).
// Pure transform; never throws.
'use strict';

// ISO-8601 UTC with milliseconds (YYYY-MM-DDTHH:MM:SS.mmmZ) - 24 chars, UTC ms.
function isoUtcMs(date) {
  return date.toISOString();
}

// ISO-8601 date only (YYYY-MM-DD) - used by the rotating file sink.
function isoDate(date) {
  return date.toISOString().slice(0, 10);
}

// Assemble the envelope. Never throws; sanitises field types.
function assemble(input) {
  const fields =
    input.fields && typeof input.fields === 'object' && !Array.isArray(input.fields)
      ? input.fields
      : {};
  const service = String(input.service || 'unknown');
  const component = String(input.component || '');
  return {
    timestamp: isoUtcMs(new Date()),
    level: String(input.level || 'info').toUpperCase(),
    service,
    trace_id: input.trace_id ?? null,
    span_id: input.span_id ?? null,
    device_id: String(input.device_id || ''),
    logger: component !== '' ? component : service,
    message: String(input.message ?? ''),
    fields,
  };
}

// Serialise an envelope to a single JSON line.
function toLine(e) {
  return JSON.stringify(e);
}

module.exports = { assemble, isoUtcMs, isoDate, toLine };