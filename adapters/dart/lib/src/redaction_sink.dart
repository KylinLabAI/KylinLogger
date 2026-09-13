/// redaction-sink — delegates masking of the final envelope to KylinMask
/// `logger-v1` (ACR-5, tech_design §4.1/§5.4/§6.4). No local deny-list and no
/// raw fallback exist here: the profile (incl. key_denylist) is read from the
/// KylinMask binary package (`KYLINMASK_DIR` — the vendored package pulled
/// from KylinArtifacts, or a dev override), and the engine is KylinMask's
/// published Dart binding (`MaskEngine`, dart:ffi over the packaged native
/// lib, with a pure-Dart fallback). Fail-closed: on any engine/parse error the
/// caller writes a safe `***` placeholder — never the raw envelope.
library;

import 'dart:convert';
import 'dart:io';

import 'package:kylinmask/kylinmask.dart';

import 'env_store.dart';
import 'envelope.dart';

/// Candidate logger-v1 profile locations, in priority order. The deny-list
/// lives in the KylinMask package, never here (AGENTS.md core-module rule).
List<String> profileCandidates() {
  final out = <String>[];
  final dir = EnvStore.get('KYLINMASK_DIR')?.trim();
  if (dir != null && dir.isNotEmpty) {
    out.add('$dir/configs/profiles/logger-v1.json');
  }
  final p = EnvStore.get('KYLINMASK_PROFILE')?.trim();
  if (p != null && p.isNotEmpty) out.add(p);
  return out;
}

/// Build a KylinMask engine from the first readable logger-v1 profile.
/// Returns null when unavailable OR the profile lacks a structured config —
/// both cases are fail-closed (never a raw passthrough).
MaskEngine? loadEngine() {
  for (final p in profileCandidates()) {
    String text;
    try {
      text = File(p).readAsStringSync();
    } catch (_) {
      continue;
    }
    try {
      final engine = MaskEngine.create(configJson: text);
      engine.maskJson('{}'); // probe: requires a structured config
      return engine;
    } catch (_) {
      continue;
    }
  }
  return null;
}

/// Owns the resolved masking engine for one Logger instance. Resolved at
/// `init()` time so each Logger honors the env state it was created under
/// (deterministic for tests: the logger-v1 profile compiles no regex).
class Redactor {
  final MaskEngine? _engine;
  Redactor() : _engine = loadEngine();

  /// Whether a usable structured engine is present.
  bool get available => _engine != null;

  /// Mask the whole envelope (fixed fields + nested fields) via KylinMask
  /// `logger-v1`. Returns null on any engine/parse error — the caller writes
  /// the fail-closed placeholder, never the raw envelope.
  Envelope? mask(Envelope env) {
    final engine = _engine;
    if (engine == null) return null;
    try {
      final masked = engine.maskJson(env.toLine());
      final decoded = jsonDecode(masked);
      if (decoded is! Map<String, dynamic>) return null;
      return Envelope.fromJson(decoded);
    } catch (_) {
      return null;
    }
  }
}

/// Fail-closed placeholder (ACR-5/SC8): every sensitive surface replaced with
/// `***`, never raw.
Envelope failClosed(Envelope env) {
  return Envelope(
    timestamp: env.timestamp,
    level: env.level,
    service: env.service,
    traceId: env.traceId,
    spanId: env.spanId,
    deviceId: env.deviceId,
    logger: env.logger,
    message: '***',
    fields: <String, dynamic>{for (final k in env.fields.keys) k: '***'},
  );
}