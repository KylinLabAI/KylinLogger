// level-gate — six-tier severity vocabulary + per-environment gates (ACR-2, tech_design §2.3).

export const LEVELS = ['TRACE', 'DEBUG', 'INFO', 'WARN', 'ERROR', 'FATAL'] as const;
export type StandardLevel = (typeof LEVELS)[number];
export type Level = 'trace' | 'debug' | 'info' | 'warn' | 'error' | 'fatal';

const RANK: Record<string, number> = { TRACE: 0, DEBUG: 1, INFO: 2, WARN: 3, ERROR: 4, FATAL: 5 };

/** Map a native/pino level to the nearest six-tier level; never invents a new tier. */
export function mapNative(nativeLevel: string): StandardLevel {
  const upper = String(nativeLevel || '').toUpperCase();
  if (upper in RANK) return upper as StandardLevel;
  if (/TRACE/i.test(nativeLevel)) return 'TRACE';
  if (/DEBUG|DBG|VERBOSE/i.test(nativeLevel)) return 'DEBUG';
  if (/INFO|NOTICE/i.test(nativeLevel)) return 'INFO';
  if (/WARN/i.test(nativeLevel)) return 'WARN';
  if (/ERROR|ERR/i.test(nativeLevel)) return 'ERROR';
  if (/FATAL|CRIT/i.test(nativeLevel)) return 'FATAL';
  return 'INFO';
}

/** Level gate: does `level` pass the effective gate? */
export function passes(level: StandardLevel, effective: StandardLevel): boolean {
  return (RANK[level] ?? 2) >= (RANK[effective] ?? 2);
}

/** Per-environment default gate (dev=TRACE/DEBUG, test=DEBUG, prod=INFO). */
export function envDefault(env: string | undefined): StandardLevel {
  const e = String(env || '').toLowerCase();
  if (e === 'dev' || e === 'development') return 'TRACE';
  if (e === 'test') return 'DEBUG';
  return 'INFO';
}

/** Resolve effective gate: env > explicit > env-derived default. */
export function resolveEffective(envLevel: string | undefined, explicit: Level | undefined): StandardLevel {
  if (envLevel && envLevel.trim() !== '') {
    return mapNative(envLevel);
  }
  if (explicit) {
    return mapNative(explicit);
  }
  return envDefault(process.env.KYLIN_ENV);
}

export function rank(level: StandardLevel): number {
  return RANK[level] ?? 2;
}
