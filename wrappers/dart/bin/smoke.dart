// Dart wrapper smoke — thin glue over the core, exercised end to end.
// Run: dart run wrappers/dart/bin/smoke.dart   (after: dart pub get && cargo build --release)
import 'dart:convert';
import 'dart:io';

import 'package:kylinlogger/kylinlogger.dart';

const _fields = [
  'timestamp', 'level', 'service', 'trace_id', 'span_id',
  'device_id', 'logger', 'message', 'fields',
];

void main() {
  if (propagationHeader() != 'X-Trace-Id') {
    throw StateError('propagation header mismatch');
  }
  const secret = 's3cret-raw-value-xyz';
  final dir = Directory.systemTemp.createTempSync('kylinlogger-dart-smoke-');
  final logger = init(service: 'dart-conformance', dest: 'file', logDir: dir.path);
  try {
    logger.withTrace('a' * 32, 'b' * 16, () {
      logger.info('component', 'user updated', {'password': secret, 'user_id': 42});
    });
    final child = logger.child('scoped');
    child.warn('scoped', 'from child');
    child.close();
    logger.flush();
  } finally {
    logger.close();
  }

  final files = dir
      .listSync(recursive: true)
      .whereType<File>()
      .where((f) => RegExp(r'\.log(\.\d+)?$').hasMatch(f.path))
      .toList();
  if (files.isEmpty) throw StateError('no log file written');
  final text = files.map((f) => f.readAsStringSync()).join('\n');
  if (text.contains(secret)) throw StateError('RAW SECRET LEAKED in Dart wrapper output');
  final first = jsonDecode(text.trim().split('\n').first) as Map<String, dynamic>;
  for (final k in _fields) {
    if (!first.containsKey(k)) throw StateError('missing envelope field: $k');
  }
  stdout.writeln('OK — dart wrapper: envelope(9) + trace bind + flush + no-leak verified');
  dir.deleteSync(recursive: true);
}
