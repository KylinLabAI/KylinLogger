// Dart wrapper smoke — thin glue over the core. Assertions are driven by the
// shared conformance fixture (KYLIN_CONF_*, injected by scripts/build-script).
// Run: dart run wrappers/dart/bin/smoke.dart   (after: dart pub get && cargo build --release)
import 'dart:convert';
import 'dart:io';

import 'package:kylinlogger/kylinlogger.dart';

const _fallbackFields = [
  'timestamp', 'level', 'service', 'trace_id', 'span_id',
  'device_id', 'logger', 'message', 'fields',
];

class Conf {
  Conf(this.service, this.fields, this.secret, this.denyKey, this.mask);
  final String service;
  final List<String> fields;
  final String secret;
  final String denyKey;
  final String mask;
}

Conf _conf() {
  final env = Platform.environment;
  final service = env['KYLIN_CONF_SERVICE'] ?? 'dart-conformance';
  final rawFields = env['KYLIN_CONF_FIELDS'];
  final fields = (rawFields != null && rawFields.isNotEmpty)
      ? rawFields.split(',').where((f) => f.isNotEmpty).toList()
      : List<String>.from(_fallbackFields);
  final secret = env['KYLIN_CONF_SECRET'] ?? 's3cret-raw-value-xyz';
  final denyKey = env['KYLIN_CONF_DENY_KEY'] ?? 'password';
  final mask = env['KYLIN_CONF_MASK'] ?? '***';
  return Conf(service, fields, secret, denyKey, mask);
}

void main() {
  final conf = _conf();
  if (propagationHeader() != 'X-Trace-Id') {
    throw StateError('propagation header mismatch');
  }
  final dir = Directory.systemTemp.createTempSync('kylinlogger-dart-smoke-');
  final logger = init(service: conf.service, dest: 'file', logDir: dir.path);
  try {
    logger.withTrace('a' * 32, 'b' * 16, () {
      logger.info('component', 'user updated', {conf.denyKey: conf.secret, 'user_id': 42});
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
  if (text.contains(conf.secret)) throw StateError('RAW SECRET LEAKED in Dart wrapper output');
  final first = jsonDecode(text.trim().split('\n').first) as Map<String, dynamic>;
  for (final k in conf.fields) {
    if (!first.containsKey(k)) throw StateError('missing envelope field: $k');
  }
  if (first['service'] != conf.service) throw StateError('service mismatch: ${first['service']}');
  if (first['trace_id'] != 'a' * 32) throw StateError('trace_id not bound');
  if (first['span_id'] != 'b' * 16) throw StateError('span_id not bound');
  if (!RegExp(r'^[0-9a-f]{16}$').hasMatch('${first['device_id']}')) {
    throw StateError('device_id not 16-hex');
  }
  final fieldsMap = first['fields'] as Map<String, dynamic>;
  if (fieldsMap[conf.denyKey] != conf.mask) throw StateError('deny-listed field not masked');
  stdout.writeln('OK — dart wrapper: envelope(9) + trace bind + flush + no-leak verified');
  dir.deleteSync(recursive: true);
}
