// TS wrapper smoke — thin glue over the core. Assertions are driven by the
// shared conformance fixture (KYLIN_CONF_*, injected by scripts/build-script).
// Run: node wrappers/ts/smoke.mjs   (after: npm install && cargo build --release)
import { mkdtempSync, readdirSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

import { init, propagationHeader } from './src/index.mjs';

const FALLBACK_FIELDS = ['timestamp', 'level', 'service', 'trace_id', 'span_id', 'device_id', 'logger', 'message', 'fields'];

function conf() {
  const service = process.env.KYLIN_CONF_SERVICE || 'ts-conformance';
  const fields = process.env.KYLIN_CONF_FIELDS
    ? process.env.KYLIN_CONF_FIELDS.split(',').filter(Boolean)
    : FALLBACK_FIELDS;
  const secret = process.env.KYLIN_CONF_SECRET || 's3cret-raw-value-xyz';
  const denyKey = process.env.KYLIN_CONF_DENY_KEY || 'password';
  const mask = process.env.KYLIN_CONF_MASK || '***';
  return { service, fields, secret, denyKey, mask };
}

function main() {
  const { service, fields, secret, denyKey, mask } = conf();
  if (propagationHeader() !== 'X-Trace-Id') throw new Error('propagation header mismatch');
  const dir = mkdtempSync(join(tmpdir(), 'kylinlogger-ts-smoke-'));
  const logger = init({ service, dest: 'file', logDir: dir });
  try {
    logger.withTrace('a'.repeat(32), 'b'.repeat(16), () => {
      logger.info('component', 'user updated', { [denyKey]: secret, user_id: 42 });
    });
    const child = logger.child('scoped');
    child.warn('scoped', 'from child');
    child.close();
    logger.flush();
  } finally {
    logger.close();
  }

  const files = readdirSync(dir).filter((f) => /\.log(\.\d+)?$/.test(f));
  if (!files.length) throw new Error('no log file written');
  const text = files.map((f) => readFileSync(join(dir, f), 'utf8')).join('\n');
  if (text.includes(secret)) throw new Error('RAW SECRET LEAKED in TS wrapper output');
  const first = JSON.parse(text.trim().split('\n')[0]);
  for (const k of fields) if (!(k in first)) throw new Error(`missing envelope field: ${k}`);
  if (first.service !== service) throw new Error(`service mismatch: ${first.service}`);
  if (first.trace_id !== 'a'.repeat(32)) throw new Error('trace_id not bound');
  if (first.span_id !== 'b'.repeat(16)) throw new Error('span_id not bound');
  if (!/^[0-9a-f]{16}$/.test(first.device_id)) throw new Error('device_id not 16-hex');
  if (first.fields[denyKey] !== mask) throw new Error('deny-listed field not masked');
  console.log('OK — ts wrapper: envelope(9) + trace bind + flush + no-leak verified');
  rmSync(dir, { recursive: true, force: true });
}

main();
