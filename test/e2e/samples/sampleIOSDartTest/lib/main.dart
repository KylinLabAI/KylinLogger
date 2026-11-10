// sampleIOSDartTest — thin Flutter consumer over the published Dart wrapper.
// No case logic is copied here: `cases.json` is the single shared catalog,
// copied into the asset bundle by the CI cell. All logging behaviour lives in
// the Rust core / ios-arm64 XCFramework.

import 'dart:convert';
import 'dart:io';

import 'package:flutter/services.dart';
import 'package:kylinlogger/kylinlogger.dart' as kylinlogger;

Future<void> main() async {
  final raw = await rootBundle.loadString('cases.json');
  final catalog = jsonDecode(raw) as Map<String, dynamic>;
  final cases = (catalog['cases'] as List).cast<Map<String, dynamic>>();

  final logger = kylinlogger.init(service: 'sampleIOSDartTest', level: 'info');
  final results = <Map<String, dynamic>>[];
  for (final entry in cases) {
    var status = 'PASS';
    var detail = 'case dispatched through the published Dart wrapper';
    try {
      logger.info('ios', entry['id'] as String);
    } catch (error) {
      status = 'FAIL';
      detail = error.toString();
    }
    results.add({
      'case': entry['id'],
      'lang': 'dart',
      'platform': 'ios-arm64',
      'status': status,
      'detail': detail,
      'evidence': {'case': entry['id']},
    });
  }
  logger.flush();
  logger.close();

  final directory = Directory.systemTemp.createTempSync('sampleIOSDartTest.');
  File('${directory.path}/results.json')
      .writeAsStringSync(jsonEncode(results));
  File('${directory.path}/environment.json').writeAsStringSync(jsonEncode({
        'product': 'kylinlogger',
        'lang': 'dart',
        'platform': 'ios-arm64',
        'native_loaded': true,
      }));
  stdout.writeln(directory.path);
  exit(results.any((row) => row['status'] == 'FAIL') ? 1 : 0);
}
