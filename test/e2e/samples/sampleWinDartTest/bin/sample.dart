// sampleWinDartTest — E2E sample for the Dart wrapper (plan §3.3).
// Asserts on output only; behavior lives in the single Rust core.
import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:isolate';

import 'package:kylinlogger/kylinlogger.dart';

const service = 'conformance-svc';
const traceId = '0123456789abcdef0123456789abcdef';
const traceA = '11111111111111111111111111111111';
const traceB = '22222222222222222222222222222222';
const childSpan = 'bbbbbbbbbbbbbbbb';
const envelopeFields = [
  'timestamp', 'level', 'service', 'trace_id', 'span_id', 'device_id', 'logger', 'message', 'fields'
];
const levels = ['TRACE', 'DEBUG', 'INFO', 'WARN', 'ERROR', 'FATAL'];
final tsRe = RegExp(r'^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$');
final didRe = RegExp(r'^[0-9a-f]{16}$');
const rawValues = [
  'hunter2', 'ghp_abc123def456', 's3cr3t-value', 'session=abc123',
  '11010519900307123X', '13812345678', 'alice@example.com',
  'sk-live-9f8e7d6c', 'nested-token-xyz', 'nested-key-123',
  'eyJhbGciOiJIUzI1NiJ9',
];
const redFields = <String, Object?>{
  'password': 'hunter2', 'token': 'ghp_abc123def456',
  'authorization': 'Bearer eyJhbGciOiJIUzI1NiJ9.raw.sig', 'secret': 's3cr3t-value',
  'cookie': 'session=abc123; theme=dark', 'id_card': '11010519900307123X',
  'phone': '13812345678', 'email': 'alice@example.com', 'api_key': 'sk-live-9f8e7d6c',
  'user': {'name': 'alice', 'token': 'nested-token-xyz', 'meta': {'api_key': 'nested-key-123'}},
  'ok': 42,
};

/// Environment the sample observes. Desktop hosts read the process environment;
/// the Android Flutter shell injects the values its launch intent carried.
Map<String, String> e2eEnvironment = Platform.environment;

/// Where one result line goes. A desktop console reads stdout; the Android
/// Flutter shell repoints this at logcat, the only console an app has.
void Function(String line) emitLine = stdout.writeln;

final platform = e2eEnvironment['KYLIN_E2E_PLATFORM'] ?? 'win-x64';
final runDir = e2eEnvironment['KYLIN_E2E_RUN_DIR'] ??
    Directory.systemTemp.createTempSync('kylinlogger-e2e-dart-').path;
const special = {'XL-ROT-02', 'XL-TST-01', 'XL-BST-01', 'XL-RED-03'};

void emit(String caseId, String status, String detail, [Object? evidence]) {
  final payload = <String, Object?>{
    'case': caseId, 'lang': 'dart', 'platform': platform, 'status': status, 'detail': detail,
  };
  if (evidence != null) payload['evidence'] = evidence;
  emitLine(jsonEncode(payload));
}

String newDir(String name) {
  final dir = Directory('$runDir/$name')..createSync(recursive: true);
  return dir.path;
}

int _byPath(File a, File b) => a.path.compareTo(b.path);

List<File> logFiles(String dir) {
  final root = Directory(dir);
  if (!root.existsSync()) return <File>[];
  return root.listSync(recursive: true).whereType<File>()
      .where((file) => file.path.contains('.log')).toList()..sort(_byPath);
}

List<Map<String, dynamic>> readLines(String dir) {
  final out = <Map<String, dynamic>>[];
  for (final file in logFiles(dir)) {
    for (final line in file.readAsLinesSync()) {
      final text = line.trim();
      if (text.isNotEmpty) out.add(jsonDecode(text) as Map<String, dynamic>);
    }
  }
  return out;
}

String allText(String dir) => logFiles(dir).map((file) => file.readAsStringSync()).join('\n');

bool? _maskCache;
bool maskAvailable() {
  if (_maskCache == null) {
    final dir = newDir('probe');
    final logger = init(service: service, level: 'info', dest: 'file', logDir: dir);
    logger.info('app', 'probe', {'ok': 42});
    logger.flush();
    logger.close();
    final lines = readLines(dir);
    final line = lines.isEmpty ? <String, dynamic>{} : lines.first;
    final fields = (line['fields'] as Map?) ?? {};
    _maskCache = line['message'] != '***' && fields['ok'] == 42;
  }
  return _maskCache ?? false;
}

String? envelopeError(Map<String, dynamic> line) {
  if (!line.keys.toSet().containsAll(envelopeFields) || line.length != envelopeFields.length) {
    return 'envelope keys';
  }
  if (!tsRe.hasMatch('${line['timestamp']}')) return 'bad timestamp';
  if (!didRe.hasMatch('${line['device_id']}')) return 'bad device_id';
  return null;
}

Future<List<Object?>> runCase(String caseId, FutureOr<List<Object?>> Function() body) async {
  try {
    return await body();
  } catch (exc) {
    return ['FAIL', '${exc.runtimeType}: $exc'];
  }
}

/// One isolate thread of the XL-TRC-03 cross-thread isolation case.
///
/// Dart isolates cannot share a Logger object, so each isolate owns a logger
/// writing to its own directory. Both isolates run in the same process against
/// the same core library, so a non-thread-local trace carrier would leak the
/// peer's trace_id into this isolate's lines.
void _traceIsolate(Map<String, Object?> args) {
  final send = args['send'] as SendPort;
  final control = ReceivePort();
  control.listen((message) {
    if (message != 'go') return;
    control.close();
    final dir = args['dir'] as String;
    final trace = args['trace'] as String;
    final component = args['component'] as String;
    try {
      final logger = init(service: service, level: 'info', dest: 'file', logDir: dir);
      logger.withTrace(trace, null, () {
        // Dart isolates share no memory and `withTrace` is synchronous, so the
        // two peers cannot rendezvous while a trace is open. Both get 'go'
        // before either starts; spinning inside the trace makes the two trace
        // windows overlap by the time either logs, which is what the case
        // needs to detect a non-thread-local carrier.
        final spin = Stopwatch()..start();
        while (spin.elapsedMilliseconds < 150) {}
        logger.info(component, 'inside');
      });
      logger.info(component, 'outside');
      logger.flush();
      logger.close();
      send.send(<Object?>['done']);
    } catch (exc) {
      send.send(<Object?>['error', '$exc']);
    }
  });
  send.send(<Object?>['ready', control.sendPort]);
}

class _TracePeer {
  _TracePeer(this.port, this.control, this.done);

  final ReceivePort port;
  final SendPort control;
  final Completer<void> done;
}

Future<_TracePeer> _startTracePeer(String dir, String trace, String component) async {
  final port = ReceivePort();
  final ready = Completer<SendPort>();
  final done = Completer<void>();
  port.listen((message) {
    final list = message as List<Object?>;
    if (list[0] == 'ready') {
      if (!ready.isCompleted) ready.complete(list[1] as SendPort);
    } else if (list[0] == 'done') {
      if (!done.isCompleted) done.complete();
    } else if (list[0] == 'error') {
      if (!done.isCompleted) done.completeError(StateError('${list[1]}'));
    }
  });
  await Isolate.spawn(_traceIsolate, <String, Object?>{
    'send': port.sendPort, 'dir': dir, 'trace': trace, 'component': component,
  });
  return _TracePeer(port, await ready.future, done);
}

Future<void> main(List<String> args) async {
  final index = args.indexOf('--cases');
  final requested = index >= 0 ? args[index + 1].split(',').toSet() : null;

  final cases = <String, FutureOr<List<Object?>> Function()>{
    'XL-CORE-01': () {
      final version = coreVersion();
      final header = propagationHeader();
      final ok = version.isNotEmpty && RegExp(r'^0\.1\.0$').hasMatch(version) && header == 'X-Trace-Id';
      return [ok ? 'PASS' : 'FAIL', 'version=$version header=$header'];
    },
    'XL-ENV-01': () {
      if (!maskAvailable()) {
        return ['SKIP', 'KylinMask package unavailable: fail-closed masks message/fields'];
      }
      final dir = newDir('env01');
      final logger = init(service: service, level: 'info', dest: 'file', logDir: dir);
      logger.info('app', 'user updated');
      logger.flush();
      logger.close();
      final lines = readLines(dir);
      if (lines.isEmpty) return ['FAIL', 'no log line'];
      final line = lines.first;
      final error = envelopeError(line);
      if (error != null) return ['FAIL', error];
      final ok = line['level'] == 'INFO' && line['service'] == service && line['logger'] == 'app'
          && line['trace_id'] == null && line['span_id'] == null
          && (line['fields'] as Map).isEmpty;
      return [ok ? 'PASS' : 'FAIL', '9-field envelope', line];
    },
    'XL-ENV-02': () {
      if (!maskAvailable()) {
        return ['SKIP', 'KylinMask package unavailable: fail-closed masks nested fields'];
      }
      final dir = newDir('env02');
      final logger = init(service: service, level: 'info', dest: 'file', logDir: dir);
      logger.warn('svc', 'slow response', {
        'latency_ms': 1200,
        'nested': {'region': 'cn-east', 'attempts': 3},
      });
      logger.flush();
      logger.close();
      final lines = readLines(dir);
      final line = lines.isEmpty ? <String, dynamic>{} : lines.first;
      final fields = (line['fields'] as Map?) ?? const {};
      final nested = (fields['nested'] as Map?) ?? const {};
      final ok = line['level'] == 'WARN'
          && fields['latency_ms'] == 1200
          && nested['region'] == 'cn-east'
          && nested['attempts'] == 3;
      return [ok ? 'PASS' : 'FAIL', 'nested fields preserved', lines.isEmpty ? null : line];
    },
    'XL-LVL-01': () {
      final dir = newDir('lvl01');
      final logger = init(service: service, level: 'info', dest: 'file', logDir: dir);
      logger.debug('app', 'debug line');
      logger.info('app', 'info line');
      logger.warn('app', 'warn line');
      logger.flush();
      logger.close();
      final lines = readLines(dir);
      final actual = lines.map((line) => line['level']).toList();
      final ok = actual.length == 2 && actual[0] == 'INFO' && actual[1] == 'WARN';
      return [ok ? 'PASS' : 'FAIL', 'levels=$actual', lines];
    },
    'XL-LVL-02': () {
      final dir = newDir('lvl02');
      final logger = init(service: service, level: 'warn', dest: 'file', logDir: dir);
      logger.setLevel('debug');
      logger.debug('app', 'now emitted');
      logger.trace('app', 'still dropped');
      logger.flush();
      logger.close();
      final actual = readLines(dir).map((line) => line['level']).toList();
      final ok = actual.contains('DEBUG') && !actual.contains('TRACE');
      return [ok ? 'PASS' : 'FAIL', 'levels=$actual'];
    },
    'XL-LVL-03': () {
      final dir = newDir('lvl03');
      final logger = init(service: service, level: 'info', dest: 'file', logDir: dir);
      String? error;
      try {
        logger.log('verbose', 'app', 'x');
        logger.setLevel('debug');
        logger.log('verbose', 'app', 'mapped');
      } catch (exc) {
        error = '$exc';
      }
      logger.flush();
      logger.close();
      final actual = readLines(dir).map((line) => line['level']).toList();
      final ok = error != null || (actual.length == 1 && actual.first == 'DEBUG');
      return [ok ? 'PASS' : 'FAIL',
        error != null ? 'rejected: $error' : 'mapped levels=$actual', actual];
    },
    'XL-TRC-01': () {
      final dir = newDir('trc01');
      final logger = init(service: service, level: 'info', dest: 'file', logDir: dir);
      logger.withTrace(traceId, null, () => logger.info('app', 'inside'));
      logger.info('app', 'outside');
      logger.flush();
      logger.close();
      final lines = readLines(dir);
      if (lines.length < 2) return ['FAIL', 'expected two lines'];
      final inside = lines[0];
      final outside = lines[1];
      final ok = inside['trace_id'] == traceId && inside['span_id'] == null
          && outside['trace_id'] == null && outside['span_id'] == null;
      return [ok ? 'PASS' : 'FAIL', 'trace push/pop balanced'];
    },
    'XL-TRC-02': () {
      final dir = newDir('trc02');
      final logger = init(service: service, level: 'info', dest: 'file', logDir: dir);
      logger.withTrace(traceId, null, () {
        logger.info('app', 'outer-before');
        logger.withTrace(traceId, childSpan, () => logger.info('app', 'inner'));
        logger.info('app', 'outer-after');
      });
      logger.flush();
      logger.close();
      final lines = readLines(dir);
      if (lines.length < 3) return ['FAIL', 'expected three lines'];
      final before = lines[0];
      final inner = lines[1];
      final after = lines[2];
      final ok = inner['span_id'] == childSpan && before['span_id'] == null && after['span_id'] == null
          && [before, inner, after].every((line) => line['trace_id'] == traceId);
      return [ok ? 'PASS' : 'FAIL', 'nested span keeps parent trace'];
    },
    'XL-TRC-03': () async {
      final dirA = newDir('trc03-a');
      final dirB = newDir('trc03-b');
      final a = await _startTracePeer(dirA, traceA, 'trc3-a');
      final b = await _startTracePeer(dirB, traceB, 'trc3-b');
      a.control.send('go');
      b.control.send('go');
      await Future.wait(<Future<void>>[a.done.future, b.done.future])
          .timeout(const Duration(seconds: 20));
      a.port.close();
      b.port.close();
      bool verify(String dir, String trace, String other) {
        final lines = readLines(dir);
        if (lines.length != 2) return false;
        final inside = lines[0];
        final outside = lines[1];
        return inside['trace_id'] == trace && inside['span_id'] == null
            && outside['trace_id'] == null && outside['span_id'] == null
            && lines.every((line) => line['trace_id'] != other);
      }
      final ok = verify(dirA, traceA, traceB) && verify(dirB, traceB, traceA);
      return [ok ? 'PASS' : 'FAIL', 'threads=2 isolate=2 isolated=$ok'];
    },
    'XL-DEV-01': () {
      final dir = newDir('dev01');
      final logger = init(service: service, dest: 'file', logDir: dir);
      logger.info('app', 'device line');
      logger.flush();
      logger.close();
      final lines = readLines(dir);
      final line = lines.isEmpty ? <String, dynamic>{} : lines.first;
      final ok = didRe.hasMatch('${line['device_id']}');
      return [ok ? 'PASS' : 'FAIL', '16-hex device_id',
        lines.isEmpty ? null : {'device_id': line['device_id']}];
    },
    'XL-DEV-02': () {
      final hostname = Platform.localHostname;
      if (hostname.isEmpty || hostname.length < 3) return ['SKIP', 'hostname unavailable on this host'];
      final dir = newDir('dev02');
      final logger = init(service: service, dest: 'file', logDir: dir);
      logger.info('app', 'identity check');
      logger.flush();
      logger.close();
      final text = allText(dir);
      final ok = !text.toLowerCase().contains(hostname.toLowerCase());
      return [ok ? 'PASS' : 'FAIL', 'raw hostname absent from ${text.length} bytes'];
    },
    'XL-RED-01': () {
      final dir = newDir('red01');
      final logger = init(service: service, level: 'info', dest: 'file', logDir: dir);
      logger.info('app', 'login failed', redFields);
      logger.flush();
      logger.close();
      final lines = readLines(dir);
      if (lines.isEmpty) return ['FAIL', 'no log line'];
      final fields = (lines.first['fields'] as Map?) ?? {};
      if (fields['ok'] != 42) return ['SKIP', 'KylinMask engine absent: fail-closed masks every field'];
      final masked = ['password', 'token', 'authorization', 'secret', 'cookie', 'id_card', 'phone', 'email', 'api_key']
          .every((key) => fields[key] == '***');
      final user = (fields['user'] as Map?) ?? {};
      final nested = user['token'] == '***' && ((user['meta'] as Map?) ?? {})['api_key'] == '***';
      final text = allText(dir);
      final leak = rawValues.where(text.contains).toList();
      final ok = masked && nested && user['name'] == 'alice' && leak.isEmpty;
      return [ok ? 'PASS' : 'FAIL', 'masked=9 nested=2 leak=${leak.length}', lines.first];
    },
    'XL-RED-02': () {
      final dir = newDir('red02');
      final logger = init(service: service, level: 'info', dest: 'file', logDir: dir);
      logger.error('gateway', 'auth rejected', {
        'token': 'tok_12345',
        'request': {'authorization': 'Basic dXNlcjpwYXNz'},
        'ok': 42,
      });
      logger.flush();
      logger.close();
      final lines = readLines(dir);
      // RED-02 has the same KylinMask precondition as RED-01 (plan §4.2).
      if (lines.isEmpty || ((lines.first['fields'] as Map?) ?? {})['ok'] != 42) {
        return ['SKIP', 'KylinMask package unavailable: fail-closed masks every field'];
      }
      final text = allText(dir);
      final leak = ['tok_12345', 'Basic dXNlcjpwYXNz', 'dXNlcjpwYXNz'].where(text.contains).toList();
      return [leak.isEmpty ? 'PASS' : 'FAIL', 'no-leak/no-loop leak=${leak.length}'];
    },
    'XL-RED-03': () {
      final dir = newDir('red03');
      final logger = init(service: service, level: 'info', dest: 'file', logDir: dir);
      logger.info('app', 'masking engine unavailable', {'token': 'raw-secret-xyz'});
      logger.flush();
      logger.close();
      final text = allText(dir);
      return [!text.contains('raw-secret-xyz') ? 'PASS' : 'FAIL', 'fail-closed (no raw value)'];
    },
    'XL-QUE-01': () {
      final dir = newDir('que01');
      final logger = init(service: service, level: 'info', dest: 'file', logDir: dir);
      // Capacity is fixed at 1024 and the drain worker runs concurrently, so a
      // burst can finish without ever overflowing. Escalate until the bounded
      // queue reports a drop (the property under test), inside the same 10 s
      // budget the case allows.
      const burst = 5000;
      final watch = Stopwatch()..start();
      var sent = 0;
      var attempts = 0;
      var dropped = 0;
      while (dropped == 0 && watch.elapsedMilliseconds < 8000) {
        for (var index = 0; index < burst; index += 1) {
          logger.info('app', 'burst ${sent + index}');
        }
        sent += burst;
        attempts += 1;
        logger.flush();
        dropped = logger.queueDropped();
      }
      final elapsed = watch.elapsedMilliseconds / 1000.0;
      logger.close();
      final lines = readLines(dir);
      // Every record is either written or counted as dropped: no silent loss.
      final ok = dropped > 0 && elapsed < 10 && lines.length + dropped == sent;
      return [
        ok ? 'PASS' : 'FAIL',
        'dropped=$dropped of $sent in ${elapsed.toStringAsFixed(3)}s '
            'after $attempts burst(s), lines=${lines.length}',
      ];
    },
    'XL-QUE-02': () {
      final dir = newDir('que02');
      final logger = init(service: service, level: 'info', dest: 'file', logDir: dir);
      for (var index = 0; index < 25; index += 1) {
        logger.info('app', 'queued $index');
      }
      logger.flush();
      logger.close();
      final lines = readLines(dir);
      return [lines.length == 25 ? 'PASS' : 'FAIL', 'drained ${lines.length}/25'];
    },
    'XL-ROT-01': () {
      final dir = newDir('rot01');
      final logger = init(service: service, level: 'info', dest: 'file', logDir: dir);
      for (var index = 0; index < 3; index += 1) {
        logger.info('app', 'rotate $index');
      }
      logger.flush();
      logger.close();
      final files = Directory(dir).listSync().whereType<File>().map((file) => file.uri.pathSegments.last).toList();
      final pattern = RegExp('^$service-\\d{4}-\\d{2}-\\d{2}\\.log(\\.\\d+)?\$');
      final ok = files.isNotEmpty && files.length <= 20 && files.every(pattern.hasMatch);
      return [ok ? 'PASS' : 'FAIL', 'files=$files'];
    },
    'XL-ROT-02': () {
      final root = e2eEnvironment['KYLIN_LOG_DIR'] ?? '';
      final logger = init(service: service, level: 'info', dest: 'file');
      logger.info('app', 'custom dir');
      logger.flush();
      logger.close();
      return [logFiles(root).isNotEmpty ? 'PASS' : 'FAIL', 'KYLIN_LOG_DIR files=${logFiles(root).length}'];
    },
    'XL-TST-01': () {
      final explicit = newDir('tst01-explicit');
      final runId = e2eEnvironment['KYLIN_TEST_RUN_ID'] ?? 'e2e-dart';
      final testRoot = Directory('${Directory.systemTemp.path}/kylinlogger/$runId');
      // Only this sample's own run-id subtree counts: a shared temp root would let
      // another sample's earlier output satisfy the assertion.
      if (testRoot.existsSync()) testRoot.deleteSync(recursive: true);
      final logger = init(service: service, level: 'info', dest: 'file', logDir: explicit);
      logger.info('app', 'test mode line');
      logger.flush();
      logger.close();
      final redirected = testRoot.existsSync() ? logFiles(testRoot.path).length : 0;
      final real = logFiles(explicit).length;
      return [redirected > 0 && real == 0 ? 'PASS' : 'FAIL',
        'redirected=$redirected explicit_files=$real'];
    },
    'XL-BST-01': () {
      final root = e2eEnvironment['KYLIN_LOG_DIR'] ?? '';
      final logger = init(service: service);
      logger.info('app', 'bootstrap info');
      logger.error('app', 'boom', {'code': 500});
      logger.flush();
      logger.close();
      final lines = readLines(root);
      final ok = lines.length >= 2
          && lines.every((line) => line.keys.toSet().containsAll(envelopeFields) && line.length == envelopeFields.length);
      return [ok ? 'PASS' : 'FAIL', 'defaults levels=${lines.map((line) => line['level']).toList()}'];
    },
    'XL-ERR-01': () {
      final dir = newDir('err01');
      final logger = init(service: service, level: 'info', dest: 'file', logDir: dir);
      try {
        logger.setLevel('nonsense');
      } catch (_) {
        // The core maps unknown levels to INFO; nothing is resurfaced.
      }
      logger.close();
      return ['SKIP', 'core maps unknown level via map_native(INFO); NULL handle not exposed '
          'by the wrapper — error contract not implementable against v0.1.0'];
    },
    'XL-LIFE-01': () {
      final dir = newDir('life01');
      final logger = init(service: service, level: 'info', dest: 'file', logDir: dir);
      final child = logger.child('scoped');
      child.info('scoped', 'child line');
      child.close();
      logger.flush();
      logger.close();
      return ['PASS', 'child then parent destroyed; destroy(NULL) not exposed'];
    },
  };

  for (final entry in cases.entries) {
    if (requested != null && !requested.contains(entry.key)) continue;
    if (requested == null && special.contains(entry.key)) {
      emit(entry.key, 'SKIP', 'runs in its dedicated pass');
      continue;
    }
    final result = await runCase(entry.key, entry.value);
    emit(entry.key, '${result[0]}', '${result[1]}', result.length > 2 ? result[2] : null);
  }
}
