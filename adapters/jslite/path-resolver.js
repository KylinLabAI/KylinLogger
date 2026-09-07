// path-resolver - unified per-OS log/config dir resolution (contract 12).
// No hardcoded literals for OS paths; KYLIN_LOG_DIR / KYLIN_CONFIG_DIR override.
'use strict';

const os = require('node:os');
const path = require('node:path');
const fs = require('node:fs');

let cachedRunId = null;

// Deterministic per-process run id for test-mode redirects.
function testModeRunId() {
  if (cachedRunId) return cachedRunId;
  cachedRunId =
    process.env.KYLIN_TEST_RUN_ID && String(process.env.KYLIN_TEST_RUN_ID).trim() !== ''
      ? process.env.KYLIN_TEST_RUN_ID
      : 'run-' + Date.now() + '-' + process.pid;
  return cachedRunId;
}

// Root directory for all kylinlogger log output.
function defaultLogRoot() {
  // Test-mode redirect has the highest priority (contract 6.7): all writes
  // go to a run-scoped temp dir, never a real log dir.
  if (process.env.KYLIN_TEST_MODE === '1') {
    return path.join(os.tmpdir(), 'kylinlogger', testModeRunId());
  }
  if (process.env.KYLIN_LOG_DIR && String(process.env.KYLIN_LOG_DIR).trim() !== '') {
    return process.env.KYLIN_LOG_DIR;
  }
  if (process.platform === 'win32') {
    return path.join(process.env.LOCALAPPDATA || os.homedir(), 'kylinlogger', 'logs');
  }
  if (process.platform === 'darwin') {
    return path.join(os.homedir(), 'Library', 'Logs', 'kylinlogger');
  }
  return path.join(os.homedir(), '.kylinlogger', 'logs');
}

// Per-service log directory.
function logDir(service) {
  return path.join(defaultLogRoot(), service);
}

// Config directory (device_id persistence, etc.).
function configDir() {
  if (process.env.KYLIN_CONFIG_DIR && String(process.env.KYLIN_CONFIG_DIR).trim() !== '') {
    return process.env.KYLIN_CONFIG_DIR;
  }
  if (process.platform === 'win32') {
    return path.join(process.env.LOCALAPPDATA || os.homedir(), 'kylinlogger', 'config');
  }
  return path.join(os.homedir(), '.kylinlogger');
}

// Ensure a directory exists (best-effort; never throws to the caller).
function ensureDir(dir) {
  try {
    fs.mkdirSync(dir, { recursive: true });
  } catch {
    /* ignore - destinations fall back to console */
  }
}

module.exports = { testModeRunId, defaultLogRoot, logDir, configDir, ensureDir };