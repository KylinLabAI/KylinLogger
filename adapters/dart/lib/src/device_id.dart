/// device-id — SHA-256(stable id)[:16], persisted (ACR-4).
library;

import 'dart:convert';
import 'dart:io';

import 'package:crypto/crypto.dart';

import 'env_store.dart';
import 'path_resolver.dart';

/// Stable per-device source, in priority order (env override -> hostname fallback).
String stableSource() {
  for (final key in const <String>['KYLIN_STABLE_ID', 'DEVICE_ID_SOURCE']) {
    final v = EnvStore.get(key)?.trim();
    if (v != null && v.isNotEmpty) return v;
  }
  return EnvStore.get('COMPUTERNAME') ?? EnvStore.get('HOSTNAME') ?? 'unknown-device';
}

/// SHA-256(stable_id)[:16] — hex digest, never reversible.
String hash16(String input) => sha256.convert(utf8.encode(input)).toString().substring(0, 16);

String? _cache;
String _persistedSource = 'env-or-hostname';

String _idFile() => join(configDir(), 'device_id.json');

/// Load the persisted device_id, or create + persist a new one. Idempotent.
String loadOrCreate() {
  if (_cache != null) return _cache!;
  final file = File(_idFile());
  try {
    if (file.existsSync()) {
      final parsed = jsonDecode(file.readAsStringSync());
      if (parsed is Map<String, dynamic>) {
        final id = parsed['device_id'];
        if (id is String && RegExp(r'^[0-9a-f]{16}$').hasMatch(id)) {
          final src = parsed['source'];
          if (src is String) _persistedSource = src;
          _cache = id;
          return _cache!;
        }
      }
    }
  } catch (_) {
    // corrupted store -> regenerate below
  }
  final id = hash16(stableSource());
  try {
    ensureDir(file.parent.path);
    file.writeAsStringSync(
      jsonEncode(<String, String>{'device_id': id, 'source': _persistedSource}),
    );
  } catch (_) {
    // persistence failure -> in-memory fallback, non-fatal
  }
  _cache = id;
  return _cache!;
}

/// In-memory current value; loads if not yet loaded.
String current() => _cache ?? loadOrCreate();