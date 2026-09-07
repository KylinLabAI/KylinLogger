/// path-resolver — unified per-OS log/config dir resolution (contract §12).
/// No hardcoded literals for OS paths; KYLIN_LOG_DIR / KYLIN_CONFIG_DIR override.
library;

import 'dart:io';

import 'env_store.dart';

String? _testRunId;

/// Deterministic per-process run id for test-mode redirects.
String testModeRunId() {
  return _testRunId ??= () {
    final envId = EnvStore.get('KYLIN_TEST_RUN_ID');
    if (envId != null && envId.isNotEmpty) return envId;
    return 'run-${DateTime.now().millisecondsSinceEpoch}-$pid';
  }();
}

/// Best-effort home directory.
String homeDir() => EnvStore.get('USERPROFILE') ?? EnvStore.get('HOME') ?? '.';

/// Join path segments with the platform separator.
String join(String a, String b) =>
    a.endsWith('/') || a.endsWith('\\') ? '$a$b' : '$a${Platform.pathSeparator}$b';

/// Root directory for all kylinlogger log output.
String defaultLogRoot() {
  // Test-mode redirect has the highest priority (contract §6.7): all writes
  // go to a run-scoped temp dir, never a real log dir.
  if (EnvStore.get('KYLIN_TEST_MODE') == '1') {
    return join(join(Directory.systemTemp.path, 'kylinlogger'), testModeRunId());
  }
  final logDirEnv = EnvStore.get('KYLIN_LOG_DIR')?.trim();
  if (logDirEnv != null && logDirEnv.isNotEmpty) return logDirEnv;
  if (Platform.isWindows) {
    final base = EnvStore.get('LOCALAPPDATA') ?? homeDir();
    return join(join(base, 'kylinlogger'), 'logs');
  }
  if (Platform.isMacOS) {
    return join(join(join(homeDir(), 'Library'), 'Logs'), 'kylinlogger');
  }
  return join(join(homeDir(), '.kylinlogger'), 'logs');
}

/// Per-service log directory.
String logDir(String service) => join(defaultLogRoot(), service);

/// Config directory (device_id persistence, etc.).
String configDir() {
  final cfg = EnvStore.get('KYLIN_CONFIG_DIR')?.trim();
  if (cfg != null && cfg.isNotEmpty) return cfg;
  if (Platform.isWindows) {
    final base = EnvStore.get('LOCALAPPDATA') ?? homeDir();
    return join(join(base, 'kylinlogger'), 'config');
  }
  return join(homeDir(), '.kylinlogger');
}

/// Ensure a directory exists (best-effort; never throws to the caller).
void ensureDir(String dir) {
  try {
    Directory(dir).createSync(recursive: true);
  } catch (_) {
    // destinations fall back to console
  }
}