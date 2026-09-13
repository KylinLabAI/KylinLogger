// redaction-sink - delegates masking of the final envelope to KylinMask
// logger-v1 (ACR-5, tech_design 4.1/5.4/6.4). No local deny-list and no raw
// fallback exist here: the profile (incl. key_denylist) is read from the
// KylinMask BINARY package (KYLINMASK_DIR - the gitignored vendor cache pulled
// from KylinArtifacts, or a dev override), and the engine is KylinMask's
// published js-lite engine (wrappers/js-lite/lib/engine.js, loaded by path -
// zero-dep). Fail-closed: on any engine/parse error the caller writes a safe
// `***` placeholder - never the raw envelope.
'use strict';

const fs = require('node:fs');
const path = require('node:path');
const { pathToFileURL } = require('node:url');

function kylinmaskProfile(dir) {
  return path.join(dir, 'configs', 'profiles', 'logger-v1.json');
}

function jsliteEngine(dir) {
  return path.join(dir, 'wrappers', 'js-lite', 'lib', 'engine.js');
}

// Resolve { engine file, profile file } from env; null when KylinMask is
// unavailable. KYLINMASK_DIR is the primary source; KYLINMASK_PROFILE may
// override the profile path (mirror of the Rust profile_candidates). A
// KYLINMASK_JSLITE_DIR + KYLINMASK_PROFILE pair is the fallback (TS reference).
function resolveEngineSources() {
  const base = process.env.KYLINMASK_DIR;
  if (base && String(base).trim() !== '') {
    const engine = jsliteEngine(base);
    const profileEnv = process.env.KYLINMASK_PROFILE;
    const profile =
      profileEnv && String(profileEnv).trim() !== '' ? profileEnv : kylinmaskProfile(base);
    if (fs.existsSync(engine) && fs.existsSync(profile)) return { engine, profile };
    return null;
  }
  const engineDir = process.env.KYLINMASK_JSLITE_DIR;
  const profile2 = process.env.KYLINMASK_PROFILE;
  if (engineDir && profile2) {
    const engine = path.join(engineDir, 'engine.js');
    if (fs.existsSync(engine) && fs.existsSync(profile2)) return { engine, profile: profile2 };
  }
  return null;
}

// Per-process cache of the ESM LiteEngine class (Node caches ESM imports).
// The *decision* of whether an engine is usable is captured per-Logger from
// the sources resolved at init(), so env flips between tests stay deterministic.
let engineClass = null;
let engineLoaded = false;

// Load the KylinMask js-lite engine with the logger-v1 profile.
async function loadEngine(sources) {
  if (!sources) return null;
  try {
    if (!engineLoaded) {
      const mod = await import(pathToFileURL(sources.engine).href);
      engineClass = mod.LiteEngine || null;
      engineLoaded = true;
    }
    if (!engineClass) return null;
    const config = fs.readFileSync(sources.profile, 'utf-8');
    return new engineClass(config);
  } catch {
    return null;
  }
}

// Fail-closed placeholder (ACR-5/SC8): every sensitive surface replaced with
// `***`, never raw.
function failClosed(envelope) {
  const fields = {};
  for (const k of Object.keys(envelope.fields || {})) fields[k] = '***';
  return Object.assign({}, envelope, { message: '***', fields });
}

// Mask the whole envelope (fixed fields + nested fields) via KylinMask
// logger-v1. Returns null on any engine/parse error - the caller writes the
// fail-closed placeholder, never the raw envelope.
async function mask(envelope, sources) {
  const engine = await loadEngine(sources);
  if (!engine) return null;
  try {
    const maskedJson = engine.maskJson(JSON.stringify(envelope));
    const masked = JSON.parse(maskedJson);
    return masked && typeof masked === 'object' && !Array.isArray(masked) ? masked : null;
  } catch {
    return null;
  }
}

module.exports = { kylinmaskProfile, jsliteEngine, resolveEngineSources, loadEngine, failClosed, mask };