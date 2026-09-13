// conformance.dart — Dart conformance suite: every E2E-* case from
// ta_plan.md, run against the built adapter with the real KylinMask engine
// (SC8). Mirrors test/runners/rust/src/main.rs and reads the SAME shared
// fixtures (test/fixtures/conformance.json). Stage I -> J gate: all green.
//
// Run: cd test/runners/dart && dart run bin/conformance.dart
import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:kylinlogger/kylinlogger.dart';
import 'package:kylinlogger/src/device_id.dart' as deviceId;

const String service = 'conformance-svc';
const List<String> envelopeFields = <String>[
  'timestamp', 'level', 'service', 'trace_id', 'span_id',
  'device_id', 'logger', 'message', 'fields',
];
// defaultKmDir: the gitignored vendor cache (<repoRoot>/vendor/kylinmask).
// Env KYLINMASK_DIR (exported by tools/build.py) always wins; this only covers
// a direct `dart run bin/conformance.dart` from test/runners/dart (the
// documented invocation).
final String defaultKmDir = File('../../../vendor/kylinmask').absolute.path;

// ---------------------------------------------------------------------------
// Fixtures + tiny helpers
// ---------------------------------------------------------------------------

String joinP(String a, String b) =>
    a.endsWith('/') || a.endsWith('\\') ? '$a$b' : '$a/$b';

String fixturesPath() {
  // <runner>/bin -> ../../.. -> test/fixtures/conformance.json
  final binDir = File.fromUri(Platform.script).parent.path;
  return '$binDir/../../../fixtures/conformance.json';
}

Map<String, dynamic> fixtures() {
  final text = File(fixturesPath()).readAsStringSync();
  return jsonDecode(text) as Map<String, dynamic>;
}

Map<String, dynamic> caseAt(Map<String, dynamic> f, String group, int idx) =>
    ((f['cases'] as Map<String, dynamic>)[group] as List<dynamic>)[idx]
        as Map<String, dynamic>;

bool matchesTimestamp(String s) {
  // ^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$
  if (s.length != 24) return false;
  bool d(String r) => r.isNotEmpty && r.runes.every((c) => c >= 0x30 && c <= 0x39);
  return d(s.substring(0, 4)) &&
      s[4] == '-' &&
      d(s.substring(5, 7)) &&
      s[7] == '-' &&
      d(s.substring(8, 10)) &&
      s[10] == 'T' &&
      d(s.substring(11, 13)) &&
      s[13] == ':' &&
      d(s.substring(14, 16)) &&
      s[16] == ':' &&
      d(s.substring(17, 19)) &&
      s[19] == '.' &&
      d(s.substring(20, 23)) &&
      s[23] == 'Z';
}

bool matchesDeviceId(String s) => RegExp(r'^[0-9a-f]{16}$').hasMatch(s);

bool isLogFile(String name) {
  if (name.endsWith('.log')) return true;
  final idx = name.lastIndexOf('.log.');
  if (idx >= 0) {
    final suffix = name.substring(idx + 5);
    return suffix.runes.every((c) => c >= 0x30 && c <= 0x39);
  }
  return false;
}

bool deepEquals(Object? a, Object? b) {
  if (a is Map && b is Map) {
    if (a.length != b.length) return false;
    for (final k in a.keys) {
      if (!b.containsKey(k)) return false;
      if (!deepEquals(a[k], b[k])) return false;
    }
    return true;
  }
  if (a is List && b is List) {
    if (a.length != b.length) return false;
    for (var i = 0; i < a.length; i++) {
      if (!deepEquals(a[i], b[i])) return false;
    }
    return true;
  }
  return a == b;
}

T? firstOrNull<T>(Iterable<T> it) {
  for (final e in it) {
    return e;
  }
  return null;
}

String rep(String s, int n) => List<String>.filled(n, s).join();

/// Recursively read all JSON envelope lines from every rotating log file
/// under [dir] (never config records such as device_id.json), oldest first.
List<Map<String, dynamic>> readAllLines(String dir) {
  final lines = <Map<String, dynamic>>[];
  if (!Directory(dir).existsSync()) return lines;
  final stack = <String>[dir];
  while (stack.isNotEmpty) {
    final d = stack.removeLast();
    for (final e in Directory(d).listSync(followLinks: false)) {
      if (e is Directory) {
        stack.add(e.path);
        continue;
      }
      final name = e.uri.pathSegments.last;
      if (!isLogFile(name)) continue;
      try {
        final text = File(e.path).readAsStringSync();
        for (final raw in text.split('\n')) {
          final t = raw.trim();
          if (t.isEmpty) continue;
          try {
            final v = jsonDecode(t);
            if (v is Map<String, dynamic>) lines.add(v);
          } catch (_) {}
        }
      } catch (_) {}
    }
  }
  // Stable sort by timestamp: original index breaks ties (Dart sort is
  // not stable; the Rust reference relies on a stable sort here).
  final order = List<int>.generate(lines.length, (i) => i)
    ..sort((a, b) {
      final c = (lines[a]['timestamp'] as String).compareTo(lines[b]['timestamp'] as String);
      return c != 0 ? c : a - b;
    });
  return <Map<String, dynamic>>[for (final i in order) lines[i]];
}

String? assertEnvelope(Map<String, dynamic> actual, Map<String, dynamic> expected) {
  for (final entry in expected.entries) {
    final k = entry.key;
    final ev = entry.value;
    if (!actual.containsKey(k)) return 'missing envelope field $k';
    final av = actual[k];
    if (k == 'timestamp' && ev == '<TS>') {
      if (av is! String || !matchesTimestamp(av)) return 'timestamp format: $av';
      continue;
    }
    if (k == 'device_id' && ev == '<DEVICE_ID>') {
      if (av is! String || !matchesDeviceId(av)) return 'device_id pattern: $av';
      continue;
    }
    if (!deepEquals(av, ev)) return 'envelope field $k: got $av, want $ev';
  }
  final keys = actual.keys.toList()..sort();
  final want = List<String>.from(envelopeFields)..sort();
  if (keys.length != want.length) {
    return 'envelope has ${keys.length} fields, want ${want.length}';
  }
  for (var i = 0; i < keys.length; i++) {
    if (keys[i] != want[i]) return 'unexpected envelope key ${keys[i]}';
  }
  return null;
}

String? noRaw(String text, List<String> values, String label) {
  for (final v in values) {
    if (text.contains(v)) {
      final head = v.length > 32 ? v.substring(0, 32) : v;
      return '$label: raw value leaked -> $head';
    }
  }
  return null;
}

void eq<T>(T a, T b, String what) {
  if (a != b) throw ConformanceError('$what: $a != $b');
}

void req(bool cond, String what) {
  if (!cond) throw ConformanceError(what);
}

class ConformanceError implements Exception {
  final String message;
  ConformanceError(this.message);
  @override
  String toString() => message;
}

// ---------------------------------------------------------------------------
// Run workspace + env handling
// ---------------------------------------------------------------------------

int runCounter = 0;

/// Fresh run-scoped workspace; sets KYLIN_CONFIG_DIR + KYLIN_TEST_MODE=0.
String workspace() {
  final n = runCounter++;
  final ms = DateTime.now().millisecondsSinceEpoch;
  final runId = 'run-$ms-$pid-$n';
  final root =
      '${Directory.systemTemp.path}${Platform.pathSeparator}kylinlogger${Platform.pathSeparator}$runId';
  Directory(root).createSync(recursive: true);
  EnvStore.set('KYLIN_CONFIG_DIR', '$root${Platform.pathSeparator}config');
  EnvStore.set('KYLIN_TEST_MODE', '0');
  return root;
}

/// Set/restore env vars around [f] (sequential runner; guards restore always).
Future<T> withEnv<T>(List<(String, String?)> pairs, FutureOr<T> Function() f) async {
  final saved = <(String, String?)>[
    for (final (k, _) in pairs) (k, EnvStore.get(k)),
  ];
  for (final (k, v) in pairs) {
    EnvStore.set(k, v);
  }
  try {
    return await f();
  } finally {
    for (final (k, v) in saved) {
      EnvStore.set(k, v);
    }
  }
}

// ---------------------------------------------------------------------------
// Child-mode entry points (cross-process checks: device stability, container
// stdout capture — the Dart runner cannot redirect its own stdout in-process).
// ---------------------------------------------------------------------------

Future<void> childMain(String mode) async {
  switch (mode) {
    case 'device_probe':
      stdout.writeln('DEVICE:${deviceId.current()}');
      break;
    case 'ctn_console':
      final ws = EnvStore.get('KYLIN_CTN_DIR') ?? '';
      final logger = init(
          InitOptions(service: service, dest: 'file', logDir: ws, testMode: false));
      logger.info('app', 'container line');
      await logger.flush();
      break;
    case 'ctn_fallback':
      final ws = EnvStore.get('KYLIN_CTN_DIR') ?? '';
      final logger = init(
          InitOptions(service: service, dest: 'file', logDir: ws, testMode: false));
      logger.info('app', 'fallback line');
      await logger.flush();
      break;
    default:
      exit(2);
  }
}

Future<ProcessResult> spawnChild(String mode, List<(String, String?)> extra) async {
  final env = EnvStore.snapshot()
    ..['KYLIN_CONFORM_CHILD'] = mode
    ..['KYLIN_TEST_MODE'] = '0';
  for (final (k, v) in extra) {
    if (v == null) {
      env.remove(k);
    } else {
      env[k] = v;
    }
  }
  final script = Platform.script.toFilePath();
  return Process.run(
    Platform.resolvedExecutable,
    <String>[script],
    workingDirectory: File.fromUri(Platform.script).parent.path,
    environment: env,
  );
}

// ---------------------------------------------------------------------------
// Harness
// ---------------------------------------------------------------------------

Future<void> check(
  List<String> failures,
  String name,
  FutureOr<void> Function() f,
) async {
  try {
    final r = f();
    if (r is Future<void>) await r;
    print('  PASS $name');
  } catch (e) {
    final msg = e is ConformanceError ? e.message : '$e';
    print('  FAIL $name: $msg');
    failures.add('$name: $msg');
  }
}// ---------------------------------------------------------------------------
// The suite
// ---------------------------------------------------------------------------

Future<int> runSuite() async {
  final f = fixtures();
  final failures = <String>[];

  // The whole suite runs against the real KylinMask engine (SC8).
  final kmDir = EnvStore.get('KYLINMASK_DIR') ?? defaultKmDir;
  EnvStore.set('KYLINMASK_DIR', kmDir);
  // Prefer the native KylinMask core when a release build exists; otherwise
  // the wrapper's pure-Dart fallback engine (byte-identical on structured
  // masking) is used. Either way the fail-closed path (RED-3) still passes.
  final kmNorm = kmDir.replaceAll('\\', '/');
  final libName = Platform.isWindows
      ? 'kylinmask.dll'
      : (Platform.isMacOS ? 'libkylinmask.dylib' : 'libkylinmask.so');
  final libPath = '$kmNorm/lib/$libName';
  if (File(libPath).existsSync()) {
    EnvStore.set('KYLINMASK_LIB', libPath);
  }

  // ----------------------------------------------------------------- E1
  await check(failures, 'E2E-ENV-1 [core]', () async {
    final c = caseAt(f, 'envelope', 0);
    final ws = workspace();
    final logger = init(
        InitOptions(service: service, dest: 'file', logDir: ws, testMode: false));
    logger.info(c['component'] as String, c['message'] as String);
    await logger.flush();
    final lines = readAllLines(ws);
    eq(lines.length, 1, 'one envelope line');
    final err = assertEnvelope(lines[0], c['expected'] as Map<String, dynamic>);
    if (err != null) throw ConformanceError(err);
  });

  await check(failures, 'E2E-ENV-2 [full]', () async {
    final c = caseAt(f, 'envelope', 1);
    final ws = workspace();
    final logger = init(
        InitOptions(service: service, dest: 'file', logDir: ws, testMode: false));
    final fields = (c['fields'] as Map<String, dynamic>?) ?? <String, dynamic>{};
    logger.warn(c['component'] as String, c['message'] as String, fields);
    await logger.flush();
    final lines = readAllLines(ws);
    eq(lines.length, 1, 'one envelope line');
    final err = assertEnvelope(lines[0], c['expected'] as Map<String, dynamic>);
    if (err != null) throw ConformanceError(err);
    final nested = (lines[0]['fields'] as Map<String, dynamic>)['nested'];
    if (!deepEquals(nested, <String, dynamic>{'region': 'cn-east', 'attempts': 3})) {
      throw ConformanceError('nested fields preserved: $nested');
    }
    req(matchesTimestamp(lines[0]['timestamp'] as String), 'timestamp pattern');
  });

  // ----------------------------------------------------------------- E2
  await check(failures, 'E2E-LVL-1 [core]', () async {
    final c = caseAt(f, 'level-gate', 0);
    final ws = workspace();
    await withEnv(<(String, String?)>[('KYLIN_LOG_LEVEL', 'info')], () async {
      final logger = init(
          InitOptions(service: service, dest: 'file', logDir: ws, testMode: false));
      for (final call in c['calls'] as List<dynamic>) {
        final m = call as Map<String, dynamic>;
        logger.log(m['level'] as String, m['component'] as String, m['message'] as String);
      }
      await logger.flush();
      final lines = readAllLines(ws);
      for (final call in c['calls'] as List<dynamic>) {
        final m = call as Map<String, dynamic>;
        final msg = m['message'] as String;
        final present = lines.any((l) => l['message'] == msg);
        final emitted = m['emitted'] as bool;
        eq(present, emitted, '$msg emitted=$emitted');
      }
    });
  });

  await check(failures, 'E2E-LVL-2 [full]', () async {
    final c = caseAt(f, 'level-gate', 1);
    final ws = workspace();
    final logger = init(InitOptions(
        service: service, dest: 'file', logDir: ws, testMode: false, level: 'warn'));
    final calls = (c['calls'] as List<dynamic>).cast<Map<String, dynamic>>();
    logger.debug(calls[0]['component'] as String, calls[0]['message'] as String);
    await logger.flush();
    eq(readAllLines(ws).length, 0, 'debug dropped under warn gate');
    logger.setLevel('debug');
    logger.debug(calls[0]['component'] as String, calls[0]['message'] as String);
    logger.trace(calls[1]['component'] as String, calls[1]['message'] as String);
    await logger.flush();
    final lines = readAllLines(ws);
    final m0 = calls[0]['message'] as String;
    final m1 = calls[1]['message'] as String;
    req(lines.any((l) => l['message'] == m0), 'debug emitted after set_level');
    req(!lines.any((l) => l['message'] == m1), 'trace still dropped');
  });

  await check(failures, 'E2E-LVL-3 [full]', () async {
    final c = caseAt(f, 'level-gate', 2);
    final mapped = mapNative(c['unknown_level'] as String);
    eq(mapped, c['expect_maps_to'] as String, 'map_native');
    final envelopeLevels = (f['envelope_levels'] as List<dynamic>).cast<String>();
    req(envelopeLevels.contains(mapped), 'no invented level');
  });

  // ----------------------------------------------------------------- E3
  await check(failures, 'E2E-TRC-1 [core]', () async {
    final ws = workspace();
    final logger = init(
        InitOptions(service: service, dest: 'file', logDir: ws, testMode: false));
    final tid = rep('a', 32);
    logger.withTrace(tid, null, () => logger.info('app', 'inside'));
    logger.info('app', 'outside');
    await logger.flush();
    final lines = readAllLines(ws);
    final inside = firstOrNull(lines.where((l) => l['message'] == 'inside'));
    final outside = firstOrNull(lines.where((l) => l['message'] == 'outside'));
    req(inside != null, 'inside line present');
    req(outside != null, 'outside line present');
    eq(inside!['trace_id'], tid, 'inside trace_id');
    eq(inside['span_id'], null, 'inside span_id');
    eq(outside!['trace_id'], null, 'outside trace_id');
    eq(outside['span_id'], null, 'outside span_id');
  });

  await check(failures, 'E2E-TRC-2 [full]', () async {
    final ws = workspace();
    final logger = init(
        InitOptions(service: service, dest: 'file', logDir: ws, testMode: false));
    eq(propagationHeader, 'X-Trace-Id', 'single-sourced header name');
    final tid = rep('b', 32);
    final span = rep('c', 16);
    logger.withTrace(tid, span, () => logger.info('server', 'handled request'));
    await logger.flush();
    final line = firstOrNull(readAllLines(ws).where((l) => l['message'] == 'handled request'));
    req(line != null, 'server line present');
    eq(line!['trace_id'], tid, 'server trace_id');
    eq(line['span_id'], span, 'server span_id');
  });

  await check(failures, 'E2E-TRC-3 [full]', () async {
    final c = caseAt(f, 'trace-context', 1);
    final ws = workspace();
    final logger = init(
        InitOptions(service: service, dest: 'file', logDir: ws, testMode: false));
    final tid = rep('d', 32);
    final childSpan = c['child_span_id'] as String;
    logger.withTrace(tid, null, () {
      logger.withTrace(tid, childSpan, () => logger.info('app', 'nested'));
    });
    await logger.flush();
    final line = firstOrNull(readAllLines(ws).where((l) => l['message'] == 'nested'));
    req(line != null, 'nested line present');
    eq(line!['trace_id'], tid, 'nested trace_id');
    eq(line['span_id'], childSpan, 'nested span_id');
  });

  // ----------------------------------------------------------------- E4
  await check(failures, 'E2E-DEV-1 [core]', () async {
    final ws = workspace();
    final configDir = '$ws${Platform.pathSeparator}config';
    Future<String> probe() async {
      final out = await spawnChild(
          'device_probe', <(String, String?)>[('KYLIN_CONFIG_DIR', configDir)]);
      final stdoutText = out.stdout as String;
      const re = 'DEVICE:';
      final idx = stdoutText.indexOf(re);
      if (idx < 0) throw ConformanceError('device probe output: $stdoutText');
      return stdoutText.substring(idx + re.length).trim();
    }

    final id1 = await probe();
    final id2 = await probe();
    req(matchesDeviceId(id1), 'device_id pattern');
    eq(id2, id1, 'same persisted device_id across processes');
  });

  await check(failures, 'E2E-DEV-2 [full]', () async {
    final ws = workspace();
    final logger = init(
        InitOptions(service: service, dest: 'file', logDir: ws, testMode: false));
    logger.info('app', 'hello');
    await logger.flush();
    final line = firstOrNull(readAllLines(ws));
    req(line != null, 'line present');
    req(matchesDeviceId(line!['device_id'] as String), 'device_id pattern');
    // Platform.localHostname is the reliable cross-platform hostname source;
    // the HOSTNAME env var is a *shell* variable that is not exported on macOS
    // and on most non-bash shells, so it resolves to "" and every string
    // contains "" — an unguarded check reports a false leak. Assert only when
    // the machine name is actually known.
    final host = Platform.localHostname;
    if (host.isNotEmpty) {
      final err = noRaw(jsonEncode(line), <String>[host], 'device-id');
      if (err != null) throw ConformanceError(err);
    }
  });  // ----------------------------------------------------------------- E5
  await check(failures, 'E2E-RED-1 [core]', () async {
    final c = caseAt(f, 'redaction', 0);
    final ws = workspace();
    final logger = init(
        InitOptions(service: service, dest: 'file', logDir: ws, testMode: false));
    final fields = (c['fields'] as Map<String, dynamic>?) ?? <String, dynamic>{};
    logger.info(c['component'] as String, c['message'] as String, fields);
    await logger.flush();
    final lines = readAllLines(ws);
    eq(lines.length, 1, 'one line');
    final err = assertEnvelope(lines[0], c['expected'] as Map<String, dynamic>);
    if (err != null) throw ConformanceError(err);
    final forbidden = (c['forbidden_raw_values'] as List<dynamic>).cast<String>();
    final err2 = noRaw(jsonEncode(lines[0]), forbidden, 'redaction');
    if (err2 != null) throw ConformanceError(err2);
  });

  await check(failures, 'E2E-RED-2 [core]', () async {
    final c = caseAt(f, 'redaction', 1);
    final ws = workspace();
    final logger = init(
        InitOptions(service: service, dest: 'file', logDir: ws, testMode: false));
    final fields = (c['fields'] as Map<String, dynamic>?) ?? <String, dynamic>{};
    logger.error(c['component'] as String, c['message'] as String, fields);
    await logger.flush();
    final text = readAllLines(ws).map(jsonEncode).join('\n');
    final forbidden = (c['forbidden_raw_values'] as List<dynamic>).cast<String>();
    final err = noRaw(text, forbidden, 'no-leak');
    if (err != null) throw ConformanceError(err);
  });

  await check(failures, 'E2E-RED-3 [full]', () async {
    final c = caseAt(f, 'redaction', 2);
    final ws = workspace();
    await withEnv(<(String, String?)>[('KYLINMASK_DIR', null), ('KYLINMASK_PROFILE', null)],
        () async {
      final logger = init(
          InitOptions(service: service, dest: 'file', logDir: ws, testMode: false));
      final fields = (c['fields'] as Map<String, dynamic>?) ?? <String, dynamic>{};
      logger.info(c['component'] as String, c['message'] as String, fields);
      await logger.flush();
      final lines = readAllLines(ws);
      final text = lines.map(jsonEncode).join('\n');
      final err = noRaw(text, <String>['raw-secret-xyz'], 'fail-closed');
      if (err != null) throw ConformanceError(err);
      for (final l in lines) {
        final tok = ((l['fields'] as Map<String, dynamic>?) ?? <String, dynamic>{})['token'];
        if (tok is String) eq(tok, '***', 'fail-closed placeholder');
      }
    });
  });

  // ----------------------------------------------------------------- E10
  await check(failures, 'E2E-QUE-1 [core]', () async {
    final ws = workspace();
    final logger = init(
        InitOptions(service: service, dest: 'file', logDir: ws, testMode: false));
    const burst = 200;
    final sw = Stopwatch()..start();
    for (var i = 0; i < burst; i++) {
      logger.info('app', 'burst-$i');
    }
    sw.stop();
    req(sw.elapsedMilliseconds < 2000, 'enqueue never blocks');
    await logger.flush();
    final stats = logger.queueStats();
    final lines = readAllLines(ws);
    eq(lines.length, burst - stats.dropped, 'oldest dropped counted');
    eq(stats.dropped, stats.overflowCount, 'dropped == overflow_count');
  });

  await check(failures, 'E2E-QUE-2 [full]', () async {
    final ws = workspace();
    final logger = init(
        InitOptions(service: service, dest: 'file', logDir: ws, testMode: false));
    for (var i = 0; i < 25; i++) {
      logger.info('app', 'flush-$i');
    }
    await logger.flush();
    eq(readAllLines(ws).length, 25, 'all flushed lines reached destination');
  });

  // ----------------------------------------------------------------- E6
  await check(failures, 'E2E-ROT-1 [core]', () async {
    final c = caseAt(f, 'destinations-rotation', 0);
    final ws = workspace();
    final logger = init(InitOptions(
        service: service, dest: c['dest'] as String, logDir: ws, testMode: false));
    for (var i = 0; i < 20; i++) {
      logger.info('app', 'rot-$i');
    }
    await logger.flush();
    final keep = (c['keep'] as num).toInt();
    final files = Directory(ws).existsSync()
        ? Directory(ws)
            .listSync(followLinks: false)
            .map((e) => e.uri.pathSegments.last)
            .where(isLogFile)
            .toList()
        : <String>[];
    req(files.isNotEmpty, 'daily log file created');
    req(files.length <= keep, 'keep <= $keep');
    req(readAllLines(ws).length >= 20, 'all 20 lines landed');
  });

  await check(failures, 'E2E-ROT-2 [full]', () async {
    final ws = workspace();
    final custom = joinP(ws, 'custom-logs');
    final logger = init(
        InitOptions(service: service, dest: 'file', logDir: custom, testMode: false));
    logger.info('app', 'custom dir');
    await logger.flush();
    final today = isoDate(DateTime.now());
    req(File(joinP(custom, '$service-$today.log')).existsSync(), 'override dir used');
  });

  // ----------------------------------------------------------------- E7
  await check(failures, 'E2E-CTN-1 [core]', () async {
    final ws = workspace();
    final out = await spawnChild(
        'ctn_console', <(String, String?)>[('KYLIN_CONTAINER', '1'), ('KYLIN_CTN_DIR', ws)]);
    final stdoutText = out.stdout as String;
    final envelopes = stdoutText
        .split('\n')
        .map((l) {
          try {
            return jsonDecode(l);
          } catch (_) {
            return null;
          }
        })
        .whereType<Map<String, dynamic>>()
        .where((v) => v['message'] == 'container line')
        .toList();
    req(envelopes.isNotEmpty, 'envelope line on stdout');
    final hasLog = Directory(ws).existsSync() &&
        Directory(ws)
            .listSync(followLinks: false)
            .any((e) => isLogFile(e.uri.pathSegments.last));
    req(!hasLog, 'no log file created in container');
  });

  await check(failures, 'E2E-CTN-2 [full]', () async {
    final ws = workspace();
    final out = await spawnChild('ctn_fallback', <(String, String?)>[
      ('KYLIN_CONTAINER', '1'),
      ('KYLIN_LOG_DEST', 'file'),
      ('KYLIN_CTN_DIR', ws),
    ]);
    final stdoutText = out.stdout as String;
    final envelopes = stdoutText
        .split('\n')
        .map((l) {
          try {
            return jsonDecode(l);
          } catch (_) {
            return null;
          }
        })
        .whereType<Map<String, dynamic>>()
        .where((v) => v['message'] == 'fallback line')
        .toList();
    req(envelopes.isNotEmpty, 'record not lost — console fallback');
  });

  // ----------------------------------------------------------------- E8
  await check(failures, 'E2E-TST-1 [core]', () async {
    final ws = workspace();
    final runId = 'tst-$pid';
    final realDir = joinP(ws, 'real-dir');
    final runRoot =
        joinP('${Directory.systemTemp.path}${Platform.pathSeparator}kylinlogger', runId);
    if (Directory(runRoot).existsSync()) {
      Directory(runRoot).deleteSync(recursive: true);
    }
    await withEnv(<(String, String?)>[
      ('KYLIN_TEST_MODE', '1'),
      ('KYLIN_TEST_RUN_ID', runId),
    ], () async {
      final logger = init(
          InitOptions(service: service, dest: 'file', logDir: realDir, testMode: true));
      logger.info('app', 'test mode line');
      await logger.flush();
    });
    req(!Directory(realDir).existsSync(), 'real log dir untouched');
    req(Directory(runRoot).existsSync(), 'temp run dir exists under {temp}/kylinlogger/');
  });

  await check(failures, 'E2E-TST-2 [full]', () async {
    final c = caseAt(f, 'test-mode', 1);
    final runId = 'tst-$pid';
    final runRoot =
        joinP('${Directory.systemTemp.path}${Platform.pathSeparator}kylinlogger', runId);
    if (Directory(runRoot).existsSync()) {
      Directory(runRoot).deleteSync(recursive: true);
    }
    await withEnv(<(String, String?)>[
      ('KYLIN_TEST_MODE', '1'),
      ('KYLIN_TEST_RUN_ID', runId),
    ], () async {
      final logger = init(InitOptions(service: service, dest: 'file', testMode: true));
      final fields = (c['fields'] as Map<String, dynamic>?) ?? <String, dynamic>{};
      logger.info('app', 'masked in test', fields);
      await logger.flush();
    });
    final text = readAllLines(runRoot).map(jsonEncode).join('\n');
    final err = noRaw(text, <String>['test-secret-1', '13800000000'], 'test-mode redaction');
    if (err != null) throw ConformanceError(err);
  });

  // ----------------------------------------------------------------- E11
  await check(failures, 'E2E-BST-1 [core]', () async {
    final ws = workspace();
    final logger = init(
        InitOptions(service: service, dest: 'file', logDir: ws, testMode: false));
    // exactly the app's pre-existing statements — only init changed (ACR-9)
    logger.info('app', 'user updated');
    logger.error('app', 'boom', <String, dynamic>{'code': 500});
    await logger.flush();
    final lines = readAllLines(ws);
    eq(lines.length, 2, 'two lines');
    eq(lines[0]['message'], 'user updated', 'line 0 message');
    eq(lines[1]['message'], 'boom', 'line 1 message');
    eq((lines[1]['fields'] as Map<String, dynamic>)['code'], 500, 'fields.code');
    for (final l in lines) {
      for (final field in envelopeFields) {
        req(l.containsKey(field), 'line has field $field');
      }
    }
  });

  await check(failures, 'E2E-BST-2 [full]', () async {
    final runId = 'tst-$pid';
    final runRoot =
        joinP('${Directory.systemTemp.path}${Platform.pathSeparator}kylinlogger', runId);
    if (Directory(runRoot).existsSync()) {
      Directory(runRoot).deleteSync(recursive: true);
    }
    await withEnv(<(String, String?)>[
      ('KYLIN_TEST_MODE', '1'),
      ('KYLIN_TEST_RUN_ID', runId),
      ('KYLIN_LOG_LEVEL', null),
      ('KYLIN_LOG_DEST', null),
    ], () async {
      final logger = init(InitOptions(service: service));
      logger.info('app', 'defaults work');
      logger.debug('app', 'dropped at info gate');
      await logger.flush();
    });
    final lines = readAllLines(runRoot);
    final hit = firstOrNull(lines.where((l) => l['message'] == 'defaults work'));
    req(hit != null, 'default init logs via env-derived dest');
    eq(hit!['level'], 'INFO', 'default level = info');
    req(!lines.any((l) => l['message'] == 'dropped at info gate'), 'info gate default');
  });

  await check(failures, 'E2E-BST-3 [full]', () async {
    // one-way dependency: KylinLogger imports KylinMask; no reverse import.
    final kmRoot = EnvStore.get('KYLINMASK_DIR');
    if (kmRoot == null || kmRoot.isEmpty) throw ConformanceError('KYLINMASK_DIR unset');
    const skip = <String>{'target', 'node_modules', '.git', '.dart_tool'};
    const exts = <String>['.rs', '.toml', '.go', '.py', '.ts', '.js', '.json', '.dart', '.yaml'];
    var scanned = 0;
    final stack = <String>[kmRoot];
    while (stack.isNotEmpty) {
      if (scanned > 300) break;
      final d = stack.removeLast();
      final dir = Directory(d);
      if (!dir.existsSync()) continue;
      for (final e in dir.listSync(followLinks: false)) {
        final name = e.uri.pathSegments.last;
        if (e is Directory) {
          if (skip.contains(name)) continue;
          stack.add(e.path);
        } else {
          if (!exts.any(name.endsWith)) continue;
          String text;
          try {
            text = File(e.path).readAsStringSync();
          } catch (_) {
            continue; // unreadable file — skip
          }
          if (text.toLowerCase().contains('kylinlogger')) {
            throw ConformanceError('reverse import in ${e.path}');
          }
          scanned++;
        }
      }
    }
    req(scanned > 0, 'KylinMask sources scanned');
  });

  // -----------------------------------------------------------------
  print('');
  if (failures.isEmpty) {
    print('DART CONFORMANCE: ALL GREEN');
    return 0;
  }
  print('DART CONFORMANCE: ${failures.length} FAILED');
  for (final f in failures) {
    print('  - $f');
  }
  return 1;
}

Future<void> main() async {
  final mode = EnvStore.get('KYLIN_CONFORM_CHILD');
  if (mode != null && mode.isNotEmpty) {
    await childMain(mode);
    return;
  }
  final code = await runSuite();
  exit(code);
}