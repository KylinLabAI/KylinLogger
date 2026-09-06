// TS conformance runner — shared helpers (ta_solution §4/§5).
// Every run creates {system-user-temp}/kylinlogger/<run-id>/ and cleans up in
// teardown. Both runners read the SAME fixtures/conformance.json (SC8).

import os from 'node:os';
import path from 'node:path';
import fs from 'node:fs';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));

export const FIXTURES = JSON.parse(
  fs.readFileSync(path.join(__dirname, '..', '..', 'fixtures', 'conformance.json'), 'utf-8'),
);

export const SERVICE = FIXTURES.service;

/** Absolute path to the built TS adapter entry. */
export function adapterPath() {
  return path.join(__dirname, '..', '..', '..', 'adapters', 'ts', 'dist', 'index.js');
}

/** Where the KylinMask SDK lives (js-lite engine + logger-v1 profile). */
export function kylinmaskDir() {
  return process.env.KYLINMASK_DIR || 'C:/Users/kylin/dev/Workspace/KylinMask/KylinMask';
}

let runCounter = 0;

/** Create a fresh run-scoped workspace; returns { root, runId }. */
export function newRunWorkspace() {
  const runId = `run-${Date.now()}-${process.pid}-${runCounter++}`;
  const root = path.join(os.tmpdir(), 'kylinlogger', runId);
  fs.mkdirSync(root, { recursive: true });
  return { root, runId };
}

/** Recursively remove a run workspace. */
export function cleanupWorkspace(root) {
  try {
    fs.rmSync(root, { recursive: true, force: true });
  } catch {
    /* best-effort */
  }
}

/** Read all JSON lines from every log file under dir (recursive), oldest first. */
export function readAllLines(dir) {
  if (!fs.existsSync(dir)) return [];
  const lines = [];
  const walk = (d) => {
    for (const name of fs.readdirSync(d)) {
      const p = path.join(d, name);
      const st = fs.statSync(p);
      if (st.isDirectory()) {
        walk(p);
        continue;
      }
      // only rotating log files (<service>-YYYY-MM-DD.log[.N]); never config
      // records such as device_id.json (ta_solution §5 temp convention).
      if (!/\.log(\.\d+)?$/i.test(name)) continue;
      for (const raw of fs.readFileSync(p, 'utf-8').split(/\r?\n/)) {
        const t = raw.trim();
        if (!t) continue;
        try {
          lines.push(JSON.parse(t));
        } catch {
          /* skip non-JSON (e.g. pino init lines) */
        }
      }
    }
  };
  walk(dir);
  return lines.sort((a, b) => String(a.timestamp).localeCompare(String(b.timestamp)));
}

/** Replace dynamic placeholder fields with the actual expected values. */
export function resolveExpected(expected, ctx) {
  const out = structuredClone(expected);
  if (out.timestamp === '<TS>') out.timestamp = ctx.ts;
  if (out.device_id === '<DEVICE_ID>') out.device_id = ctx.deviceId;
  if (out.trace_id === '<TRACE_ID>') out.trace_id = ctx.traceId;
  if (out.span_id === '<SPAN_ID>') out.span_id = ctx.spanId;
  return out;
}

/** Assert an emitted envelope against an expected envelope (placeholder-aware). */
export function assertEnvelope(assert, actual, expected, ctx) {
  for (const k of Object.keys(expected)) {
    const ev = expected[k];
    if (k === 'timestamp' && ev === '<TS>') {
      assert.match(String(actual[k] ?? ''), new RegExp(FIXTURES.timestamp_pattern), `timestamp format (${k})`);
      continue;
    }
    if (k === 'device_id' && ev === '<DEVICE_ID>') {
      assert.match(String(actual[k] ?? ''), new RegExp(FIXTURES.device_id_pattern), `device_id pattern (${k})`);
      continue;
    }
    assert.deepStrictEqual(actual[k], ev, `envelope field ${k}`);
  }
  assert.deepStrictEqual(Object.keys(actual).sort(), FIXTURES.envelope_fields.slice().sort(), 'exactly 9 envelope fields');
}

/** Assert that none of the forbidden raw values appears anywhere in `text`. */
export function assertNoRaw(assert, text, rawValues, label) {
  for (const raw of rawValues) {
    assert.ok(
      !text.includes(String(raw)),
      `${label}: raw value leaked -> "${String(raw).slice(0, 32)}"`,
    );
  }
}
