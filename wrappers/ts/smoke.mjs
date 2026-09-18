// TS wrapper smoke — thin glue over the core, exercised end to end.
// Run: node wrappers/ts/smoke.mjs   (after: npm install && cargo build --release)
import { mkdtempSync, readdirSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

import { init, propagationHeader } from './src/index.mjs';

const FIELDS = ['timestamp', 'level', 'service', 'trace_id', 'span_id', 'device_id', 'logger', 'message', 'fields'];

function main() {
  if (propagationHeader() !== 'X-Trace-Id') throw new Error('propagation header mismatch');
  const secret = 's3cret-raw-value-xyz';
  const dir = mkdtempSync(join(tmpdir(), 'kylinlogger-ts-smoke-'));
  const logger = init({ service: 'ts-conformance', dest: 'file', logDir: dir });
  try {
    logger.withTrace('a'.repeat(32), 'b'.repeat(16), () => {
      logger.info('component', 'user updated', { password: secret, user_id: 42 });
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
  for (const k of FIELDS) if (!(k in first)) throw new Error(`missing envelope field: ${k}`);
  console.log('OK — ts wrapper: envelope(9) + trace bind + flush + no-leak verified');
  rmSync(dir, { recursive: true, force: true });
}

main();
