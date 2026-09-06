// path-resolver — unified per-OS log/config dir resolution (contract §12).
// No hardcoded literals for OS paths; KYLIN_LOG_DIR / KYLIN_CONFIG_DIR override.

import * as os from 'node:os';
import * as path from 'node:path';
import * as fs from 'node:fs';

function userTemp(): string {
  return os.tmpdir();
}

function testModeRunId(): string {
  // deterministic per process lifetime; re-runs get a fresh id
  if (!process.env.KYLIN_TEST_RUN_ID) {
    process.env.KYLIN_TEST_RUN_ID = `run-${Date.now()}-${process.pid}`;
  }
  return process.env.KYLIN_TEST_RUN_ID;
}

/** Root directory for all kylinlogger log output. */
export function defaultLogRoot(): string {
  // Test-mode redirect has the highest priority (contract §6.7/SC5):
  // all writes go to a run-scoped temp dir, never a real log dir.
  if (process.env.KYLIN_TEST_MODE === '1') {
    return path.join(userTemp(), 'kylinlogger', testModeRunId());
  }
  if (process.env.KYLIN_LOG_DIR) return process.env.KYLIN_LOG_DIR;
  const platform = process.platform;
  if (platform === 'win32') {
    return path.join(process.env.LOCALAPPDATA || os.homedir(), 'kylinlogger', 'logs');
  }
  if (platform === 'darwin') {
    return path.join(os.homedir(), 'Library', 'Logs', 'kylinlogger');
  }
  return path.join(os.homedir(), '.kylinlogger', 'logs');
}

/** Per-service log directory. */
export function logDir(service: string): string {
  return path.join(defaultLogRoot(), service);
}

/** Config directory (device_id persistence, etc.). */
export function configDir(): string {
  if (process.env.KYLIN_CONFIG_DIR) return process.env.KYLIN_CONFIG_DIR;
  const platform = process.platform;
  if (platform === 'win32') {
    return path.join(process.env.LOCALAPPDATA || os.homedir(), 'kylinlogger', 'config');
  }
  return path.join(os.homedir(), '.kylinlogger');
}

/** Ensure a directory exists (best-effort; never throws to the caller). */
export function ensureDir(dir: string): void {
  try {
    fs.mkdirSync(dir, { recursive: true });
  } catch {
    /* ignore — destinations fall back to console */
  }
}
