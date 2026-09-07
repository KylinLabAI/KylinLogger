/// destinations — routes masked envelopes to rotating file / console sinks
/// (ACR-6/7, tech_design §2.4/§5.3). Auto-fallback to console when a
/// destination is unavailable; test-mode redirects via path-resolver (temp).
library;

import 'dart:io';

import 'envelope.dart';
import 'path_resolver.dart';

class RotationConfig {
  final int sizeBytes;
  final bool daily;
  final int keep;
  const RotationConfig({required this.sizeBytes, required this.daily, required this.keep});
}

const RotationConfig defaultRotation =
    RotationConfig(sizeBytes: 10 * 1024 * 1024, daily: true, keep: 20);

class DestConfig {
  /// 'file' | 'console' | 'file,console' | 'oslog' | 'logcat'
  final String dest;
  final String service;
  final String? logDir;
  final bool testMode;
  final bool containerMode;
  final RotationConfig rotation;

  const DestConfig({
    required this.dest,
    required this.service,
    this.logDir,
    required this.testMode,
    required this.containerMode,
    this.rotation = defaultRotation,
  });
}

class Destinations {
  final String _service;
  final String _logDirPath;
  final RotationConfig _rotation;
  final List<String> _dests;
  bool _fileFallback = false;

  Destinations(DestConfig cfg)
      : _service = cfg.service,
        // Test-mode redirect wins over any explicit logDir: file sinks go to
        // the run-scoped temp dir, never a real log dir (ACR-6/SC5).
        _logDirPath =
            cfg.testMode ? logDir(cfg.service) : (cfg.logDir ?? logDir(cfg.service)),
        _rotation = cfg.rotation,
        _dests = _resolveDests(cfg);

  /// Resolve dest list; container mode forces stdout/console (contract §11).
  static List<String> _resolveDests(DestConfig cfg) {
    if (cfg.containerMode) return const <String>['console'];
    final parts = cfg.dest
        .split(',')
        .map((s) => s.trim())
        .where((s) => s.isNotEmpty)
        .toList();
    return parts.isEmpty ? const <String>['file'] : parts;
  }

  /// Fan-out one masked envelope to every configured sink.
  void write(Envelope masked) {
    final line = masked.toLine();
    for (final d in _dests) {
      if (d == 'file') {
        _writeFile(line);
      } else {
        // console / oslog / logcat echo — stdout/JSON (ACR-6/7).
        // Fail-closed: a broken stdout must never crash the drain worker,
        // so the record is dropped (never raw, never a crash).
        try {
          stdout.writeln(line);
        } catch (_) {
          // drop on failure — same policy as the file branch
        }
      }
    }
  }

  void _writeFile(String line) {
    if (_fileFallback) {
      try {
        stdout.writeln(line); // ACR-7 fallback; never silently lost
      } catch (_) {
        // drop on failure — fail-closed
      }
      return;
    }
    try {
      ensureDir(_logDirPath);
      final today = isoDate(DateTime.now());
      final base = '$_service-$today.log';
      final filePath = join(_logDirPath, base);
      File(filePath).writeAsStringSync('$line\n', mode: FileMode.append);
      _rotateIfNeeded(filePath, base);
    } catch (_) {
      _fileFallback = true;
      // dest unavailable -> console fallback (ACR-7). Also guarded: a broken
      // stdout while falling back must still drop (fail-closed), never crash.
      try {
        stdout.writeln(line);
      } catch (_) {
        // drop on failure — fail-closed
      }
    }
  }

  /// Size rotation (10 MB split) + daily keep (<= 20 files). Best-effort —
  /// rotation never breaks the log path.
  void _rotateIfNeeded(String filePath, String base) {
    try {
      final size = File(filePath).lengthSync();
      if (size >= _rotation.sizeBytes) {
        for (var n = _rotation.keep - 1; n >= 1; n--) {
          final from = '$filePath.$n';
          final to = '$filePath.${n + 1}';
          if (File(from).existsSync()) {
            File(from).renameSync(to);
          }
        }
        File(filePath).renameSync('$filePath.1');
      }
      if (_rotation.daily) {
        final entries = <(String, int)>[];
        final dir = Directory(_logDirPath);
        if (dir.existsSync()) {
          for (final e in dir.listSync(followLinks: false)) {
            final name = e.uri.pathSegments.last;
            if (!isRotatingLog(name, _service)) continue;
            var mtime = 0;
            try {
              mtime = e.statSync().modified.millisecondsSinceEpoch;
            } catch (_) {
              mtime = 0;
            }
            entries.add((name, mtime));
          }
        }
        entries.sort((a, b) => b.$2.compareTo(a.$2)); // newest first
        for (final entry in entries.skip(_rotation.keep)) {
          try {
            File(join(_logDirPath, entry.$1)).deleteSync();
          } catch (_) {
            // best-effort
          }
        }
      }
    } catch (_) {
      // rotation is best-effort; never breaks the log path
    }
  }
}

/// `true` for `<service>-YYYY-MM-DD.log[.N]` rotating-log names only (never
/// config records such as device_id.json).
bool isRotatingLog(String name, String service) {
  final prefix = '$service-';
  if (!name.startsWith(prefix)) return false;
  final rest = name.substring(prefix.length);
  if (rest.length < 10) return false;
  final date = rest.substring(0, 10);
  final tail = rest.substring(10);
  if (date.length != 10 ||
      date[4] != '-' ||
      date[7] != '-' ||
      !_allDigits(date.substring(0, 4)) ||
      !_allDigits(date.substring(5, 7)) ||
      !_allDigits(date.substring(8, 10))) {
    return false;
  }
  if (tail == '.log') return true;
  return tail.startsWith('.log.') && tail.length > 5 && _allDigits(tail.substring(5));
}

bool _allDigits(String s) => s.isNotEmpty && s.runes.every((r) => r >= 0x30 && r <= 0x39);