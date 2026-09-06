// envelope — assembles the 9-field mandatory JSON envelope (ACR-1, tech_design §2.1).
// Pure transform; never throws.

export interface Envelope {
  timestamp: string;
  level: string;
  service: string;
  trace_id: string | null;
  span_id: string | null;
  device_id: string;
  logger: string;
  message: string;
  fields: Record<string, unknown>;
}

export interface AssembleInput {
  level: string;
  service: string;
  component: string;
  message: string;
  fields?: Record<string, unknown> | null;
  trace_id: string | null;
  span_id: string | null;
  device_id: string;
}

function isoUtcMs(d: Date): string {
  return d.toISOString();
}

export function assemble(input: AssembleInput): Envelope {
  const fields =
    input.fields && typeof input.fields === 'object' && !Array.isArray(input.fields)
      ? input.fields
      : {};
  return {
    timestamp: isoUtcMs(new Date()),
    level: String(input.level || 'info').toUpperCase(),
    service: String(input.service || 'unknown'),
    trace_id: input.trace_id ?? null,
    span_id: input.span_id ?? null,
    device_id: String(input.device_id || ''),
    logger: String(input.component || input.service || ''),
    message: String(input.message ?? ''),
    fields,
  };
}
