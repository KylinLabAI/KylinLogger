// level-gate - six-tier severity vocabulary + per-environment gates (ACR-2, tech_design 2.3).
'use strict';

// Canonical six-tier vocabulary (contract 2.1), most-verbose first.
const LEVELS = ['TRACE', 'DEBUG', 'INFO', 'WARN', 'ERROR', 'FATAL'];

// Native-level synonyms accepted by mapNative (mirror of the Rust adapter).
const SYNONYMS = [
  ['TRACE', 'TRACE'],
  ['DBG', 'DEBUG'],
  ['VERBOSE', 'DEBUG'],
  ['NOTICE', 'INFO'],
  ['ERR', 'ERROR'],
  ['CRIT', 'FATAL'],
];

function rank(level) {
  const i = LEVELS.indexOf(String(level || '').toUpperCase());
  return i >= 0 ? i : 2;
}

// Map a native level string to the nearest six-tier level; never invents a tier.
function mapNative(nativeLevel) {
  const up = String(nativeLevel || '').toUpperCase();
  if (LEVELS.includes(up)) return up;
  for (const [syn, std] of SYNONYMS) {
    if (up.includes(syn)) return std;
  }
  if (up.includes('DEBUG') || up.includes('VERBOSE')) return 'DEBUG';
  if (up.includes('INFO') || up.includes('NOTICE')) return 'INFO';
  if (up.includes('WARN')) return 'WARN';
  if (up.includes('ERROR') || up.includes('ERR')) return 'ERROR';
  if (up.includes('FATAL') || up.includes('CRIT')) return 'FATAL';
  return 'INFO';
}

// Level gate: does `level` pass the effective gate?
function passes(level, effective) {
  return rank(level) >= rank(effective);
}

// Per-environment default gate (dev=TRACE/DEBUG, test=DEBUG, prod=INFO).
function envDefault(env) {
  const e = String(env || '').toLowerCase();
  if (e === 'dev' || e === 'development') return 'TRACE';
  if (e === 'test') return 'DEBUG';
  return 'INFO';
}

// Resolve effective gate: env > explicit > env-derived default.
function resolveEffective(envLevel, explicit) {
  if (envLevel && String(envLevel).trim() !== '') return mapNative(envLevel);
  if (explicit && String(explicit).trim() !== '') return mapNative(explicit);
  return envDefault(process.env.KYLIN_ENV);
}

module.exports = { LEVELS, rank, mapNative, passes, envDefault, resolveEffective };