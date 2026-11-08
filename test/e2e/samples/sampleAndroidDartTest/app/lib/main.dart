// Android shell for the shared Dart sample (lib/sample.dart, copied at build
// time from test/e2e/samples/sampleWinDartTest). The device cannot hand a
// process environment to an app, so MainActivity forwards the runner's
// environment and CLI arguments over a MethodChannel before the sample runs.
import 'dart:async';
import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'sample.dart' as sample;

const MethodChannel _channel = MethodChannel('kylin_e2e');

// The result lines are the whole point of the run, so they go to logcat
// synchronously (debugPrint queues and would lose them to exit) and the process
// outlives the writes by a beat.
void _log(String line) => debugPrintSynchronously(line);

Future<Map<Object?, Object?>> _config() async {
  try {
    return await _channel.invokeMethod<Map<Object?, Object?>>('config') ?? const {};
  } catch (error) {
    _log('KYLIN_E2E_ERROR channel $error');
    return const {};
  }
}

void main() async {
  WidgetsFlutterBinding.ensureInitialized();
  sample.emitLine = _log;
  final config = await _config();
  final rawEnv = config['env'];
  final env = rawEnv is Map
      ? rawEnv.map((key, value) => MapEntry('$key', '$value'))
      : <String, String>{};
  final rawArgs = config['args'];
  final args = rawArgs is String && rawArgs.trim().isNotEmpty
      ? rawArgs.trim().split(RegExp(r'\s+'))
      : <String>[];
  sample.e2eEnvironment = env;
  final tmpDir = config['tmpdir'];

  runZonedGuarded(() async {
    Future<void> body() => sample.main(args);
    if (tmpDir is String && tmpDir.isNotEmpty) {
      // The core redirects test-mode logs under TMPDIR, so Directory.systemTemp
      // is pinned to the same sandbox path instead of trusting the VM's view of it.
      await IOOverrides.runZoned(body, getSystemTempDirectory: () => Directory(tmpDir));
    } else {
      await body();
    }
    _log('KYLIN_E2E_DONE');
    await Future<void>.delayed(const Duration(seconds: 1));
    exit(0);
  }, (error, stack) {
    _log('KYLIN_E2E_ERROR $error');
    exit(1);
  });
}
