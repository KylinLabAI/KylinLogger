/// level-gate — six-tier severity vocabulary + per-environment gates (ACR-2).
library;

import 'env_store.dart';

/// Canonical six-tier vocabulary (contract §2.1), most-verbose first.
const List<String> levels = <String>['TRACE', 'DEBUG', 'INFO', 'WARN', 'ERROR', 'FATAL'];

/// Native-level synonyms accepted by [mapNative].
const List<List<String>> _synonyms = <List<String>>[
  <String>['TRACE', 'TRACE'],
  <String>['DBG', 'DEBUG'],
  <String>['VERBOSE', 'DEBUG'],
  <String>['NOTICE', 'INFO'],
  <String>['ERR', 'ERROR'],
  <String>['CRIT', 'FATAL'],
];

int rank(String level) {
  final lower = level.toLowerCase();
  for (var i = 0; i < levels.length; i++) {
    if (levels[i].toLowerCase() == lower) return i;
  }
  return 2;
}

/// Map a native level string to the nearest six-tier level; never invents a tier.
String mapNative(String native) {
  final up = native.toUpperCase();
  for (final l in levels) {
    if (l == up) return l;
  }
  for (final s in _synonyms) {
    if (up.contains(s[0])) return s[1];
  }
  if (up.contains('DEBUG') || up.contains('VERBOSE')) return 'DEBUG';
  if (up.contains('INFO') || up.contains('NOTICE')) return 'INFO';
  if (up.contains('WARN')) return 'WARN';
  if (up.contains('ERROR') || up.contains('ERR')) return 'ERROR';
  if (up.contains('FATAL') || up.contains('CRIT')) return 'FATAL';
  return 'INFO';
}

/// Level gate: does [level] pass the effective gate?
bool passes(String level, String effective) => rank(level) >= rank(effective);

/// Per-environment default gate (dev=TRACE/DEBUG, test=DEBUG, prod=INFO).
String envDefault(String? env) {
  switch (env?.toLowerCase() ?? '') {
    case 'dev':
    case 'development':
      return 'TRACE';
    case 'test':
      return 'DEBUG';
    default:
      return 'INFO';
  }
}

/// Resolve effective gate: env > explicit > env-derived default.
String resolveEffective(String? envLevel, String? explicit) {
  final e = envLevel?.trim();
  if (e != null && e.isNotEmpty) return mapNative(e);
  final x = explicit?.trim();
  if (x != null && x.isNotEmpty) return mapNative(x);
  return envDefault(EnvStore.get('KYLIN_ENV'));
}