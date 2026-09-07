/// env-store — process-local environment indirection.
///
/// Dart's `Platform.environment` is an unmodifiable snapshot, so the adapter
/// and the conformance runner share this tiny store to simulate environment
/// overrides (KYLIN_* vars) for a single process. Child processes spawned by
/// the runner receive a materialized copy of the effective environment via
/// [EnvStore.snapshot].
library;

import 'dart:io';

/// Process-local environment view: reads the real process environment and
/// applies any in-process overrides (set/remove).
class EnvStore {
  EnvStore._();

  static final Map<String, String> _overrides = <String, String>{};
  static final Set<String> _removed = <String>{};

  /// Effective value for [key], or null when unset.
  static String? get(String key) {
    if (_removed.contains(key)) return null;
    final v = _overrides[key];
    if (v != null) return v;
    return Platform.environment[key];
  }

  /// Whether [key] has an effective value.
  static bool has(String key) {
    if (_removed.contains(key)) return false;
    if (_overrides.containsKey(key)) return true;
    return Platform.environment.containsKey(key);
  }

  /// Set [key] to [value], or unset it when [value] is null.
  static void set(String key, String? value) {
    if (value == null) {
      _removed.add(key);
      _overrides.remove(key);
    } else {
      _removed.remove(key);
      _overrides[key] = value;
    }
  }

  /// A materialized copy of the effective environment (for child processes).
  static Map<String, String> snapshot() {
    final env = Map<String, String>.from(Platform.environment);
    for (final k in _removed) {
      env.remove(k);
    }
    env.addAll(_overrides);
    return env;
  }
}