// device-id — SHA-256(stable id)[:16], persisted (ACR-4, tech_design §2.2).

import { createHash } from 'node:crypto';
import * as fs from 'node:fs';
import * as path from 'node:path';
import * as os from 'node:os';
import { configDir, ensureDir } from './path-resolver.js';

/** Stable per-device source, in priority order (env override -> hostname fallback). */
export function stableSource(): string {
  for (const key of ['KYLIN_STABLE_ID', 'DEVICE_ID_SOURCE']) {
    const v = process.env[key];
    if (v && v.trim() !== '') return v.trim();
  }
  return os.hostname() || 'unknown-device';
}

/** SHA-256(stable_id)[:16] — hex digest, never reversible. */
export function hash16(input: string): string {
  return createHash('sha256').update(input).digest('hex').slice(0, 16);
}

let cached: string | null = null;
let persistedSource = 'env-or-hostname';

function idFile(): string {
  return path.join(configDir(), 'device_id.json');
}

/** Load the persisted device_id, or create + persist a new one. Idempotent. */
export function load_or_create(): string {
  if (cached) return cached;
  const file = idFile();
  try {
    if (fs.existsSync(file)) {
      const parsed = JSON.parse(fs.readFileSync(file, 'utf-8')) as {
        device_id?: unknown;
        source?: unknown;
      };
      if (parsed && typeof parsed.device_id === 'string' && /^[0-9a-f]{16}$/.test(parsed.device_id)) {
        cached = parsed.device_id;
        persistedSource = typeof parsed.source === 'string' ? parsed.source : persistedSource;
        return cached;
      }
    }
  } catch {
    /* corrupted store -> regenerate below */
  }
  const id = hash16(stableSource());
  try {
    ensureDir(path.dirname(file));
    fs.writeFileSync(file, JSON.stringify({ device_id: id, source: persistedSource }));
  } catch {
    /* persistence failure -> in-memory fallback, non-fatal */
  }
  cached = id;
  return cached;
}

/** In-memory current value; loads if not yet loaded. */
export function current(): string {
  return cached ?? load_or_create();
}
