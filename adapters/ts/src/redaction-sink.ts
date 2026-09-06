// redaction-sink — delegates masking of the final envelope to KylinMask `logger-v1`,
// fail-closed (ACR-5, tech_design §4.1/§5.4/§6.4). No local deny-list and no raw
// fallback exist here: the profile (incl. key_denylist) is read from the KylinMask
// package (`KYLINMASK_DIR`), and the engine is KylinMask's own js-lite engine.

import { pathToFileURL } from 'node:url';
import * as path from 'node:path';
import * as fs from 'node:fs';
import type { Envelope } from './envelope.js';

interface MaskEngine {
  maskJson(json: string): string;
}

interface EngineModule {
  LiteEngine?: new (config?: string) => MaskEngine;
}

function kylinmaskProfile(dir: string): string {
  return path.join(dir, 'configs', 'profiles', 'logger-v1.json');
}

function jsliteEngine(dir: string): string {
  return path.join(dir, 'wrappers', 'js-lite', 'lib', 'engine.js');
}

/** Resolve { engine file, profile file } from env; null when KylinMask is unavailable. */
export function resolveEngineSources(): { engine: string; profile: string } | null {
  const base = process.env.KYLINMASK_DIR;
  if (base) {
    const engine = jsliteEngine(base);
    const profile = kylinmaskProfile(base);
    if (fs.existsSync(engine) && fs.existsSync(profile)) {
      return { engine, profile };
    }
    return null;
  }
  const engineDir = process.env.KYLINMASK_JSLITE_DIR;
  const profile = process.env.KYLINMASK_PROFILE;
  if (engineDir && profile) {
    const engine = path.join(engineDir, 'engine.js');
    if (fs.existsSync(engine) && fs.existsSync(profile)) {
      return { engine, profile };
    }
  }
  return null;
}

let enginePromise: Promise<MaskEngine | null> | null = null;

/** Load the KylinMask js-lite engine with the logger-v1 profile (once, cached). */
export function loadEngine(): Promise<MaskEngine | null> {
  if (!enginePromise) {
    enginePromise = (async () => {
      try {
        const sources = resolveEngineSources();
        if (!sources) return null;
        const mod = (await import(pathToFileURL(sources.engine).href)) as EngineModule;
        const LiteEngine = mod.LiteEngine;
        if (!LiteEngine) return null;
        const config = fs.readFileSync(sources.profile, 'utf-8');
        return new LiteEngine(config);
      } catch {
        return null;
      }
    })();
  }
  return enginePromise;
}

/** Fail-closed placeholder: every sensitive surface replaced, never raw (ACR-5/SC8). */
export function failClosed(envelope: Envelope): Envelope {
  const fields: Record<string, unknown> = {};
  for (const k of Object.keys(envelope.fields ?? {})) {
    fields[k] = '***';
  }
  return { ...envelope, message: '***', fields };
}

/**
 * Mask the whole envelope (fixed fields + nested fields) via KylinMask logger-v1.
 * Returns null on any engine/parse error — the caller writes the fail-closed
 * placeholder, never the raw envelope.
 */
export async function mask(envelope: Envelope): Promise<Envelope | null> {
  let engine: MaskEngine | null;
  try {
    engine = await loadEngine();
  } catch {
    engine = null;
  }
  if (!engine) return null;
  try {
    const maskedJson = engine.maskJson(JSON.stringify(envelope));
    const masked = JSON.parse(maskedJson) as Envelope;
    return masked && typeof masked === 'object' ? masked : null;
  } catch {
    return null;
  }
}
