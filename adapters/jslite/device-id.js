// device-id - SHA-256(stable id)[:16], persisted (ACR-4, tech_design 2.2).
'use strict';

const { createHash } = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const { configDir, ensureDir } = require('./path-resolver.js');

// Stable per-device source, in priority order (env override -> hostname fallback).
function stableSource() {
  for (const key of ['KYLIN_STABLE_ID', 'DEVICE_ID_SOURCE']) {
    const v = process.env[key];
    if (v && String(v).trim() !== '') return String(v).trim();
  }
  return process.env.COMPUTERNAME || process.env.HOSTNAME || 'unknown-device';
}

// SHA-256(stable_id)[:16] - hex digest, never reversible.
function hash16(input) {
  return createHash('sha256').update(String(input)).digest('hex').slice(0, 16);
}

let cached = null;

function idFile() {
  return path.join(configDir(), 'device_id.json');
}

// Load the persisted device_id, or create + persist a new one. Idempotent.
function load_or_create() {
  if (cached) return cached;
  const file = idFile();
  try {
    if (fs.existsSync(file)) {
      const parsed = JSON.parse(fs.readFileSync(file, 'utf-8'));
      if (
        parsed &&
        typeof parsed.device_id === 'string' &&
        /^[0-9a-f]{16}$/.test(parsed.device_id)
      ) {
        cached = parsed.device_id;
        return cached;
      }
    }
  } catch {
    /* corrupted store -> regenerate below */
  }
  const id = hash16(stableSource());
  try {
    ensureDir(path.dirname(file));
    fs.writeFileSync(file, JSON.stringify({ device_id: id, source: 'env-or-hostname' }));
  } catch {
    /* persistence failure -> in-memory fallback, non-fatal */
  }
  cached = id;
  return cached;
}

// In-memory current value; loads if not yet loaded.
function current() {
  return cached ?? load_or_create();
}

module.exports = { stableSource, hash16, load_or_create, current };