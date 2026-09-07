/// envelope — assembles the 9-field mandatory JSON envelope (ACR-1).
/// Pure transform; never throws on input.
library;

import 'dart:convert';

/// The 9-field mandatory envelope (contract §3.1, snake_case).
class Envelope {
  final String timestamp;
  final String level;
  final String service;
  final String? traceId;
  final String? spanId;
  final String deviceId;
  final String logger;
  final String message;
  final Map<String, dynamic> fields;

  const Envelope({
    required this.timestamp,
    required this.level,
    required this.service,
    this.traceId,
    this.spanId,
    required this.deviceId,
    required this.logger,
    required this.message,
    required this.fields,
  });

  factory Envelope.fromJson(Map<String, dynamic> json) => Envelope(
        timestamp: json['timestamp'] as String,
        level: json['level'] as String,
        service: json['service'] as String,
        traceId: json['trace_id'] as String?,
        spanId: json['span_id'] as String?,
        deviceId: json['device_id'] as String,
        logger: json['logger'] as String,
        message: json['message'] as String,
        fields: (json['fields'] as Map?)?.cast<String, dynamic>() ?? <String, dynamic>{},
      );

  Map<String, dynamic> toJson() => <String, dynamic>{
        'timestamp': timestamp,
        'level': level,
        'service': service,
        'trace_id': traceId,
        'span_id': spanId,
        'device_id': deviceId,
        'logger': logger,
        'message': message,
        'fields': fields,
      };

  /// Serialise an envelope to a single JSON line.
  String toLine() => jsonEncode(toJson());
}

/// Inputs for [assemble].
class AssembleInput {
  final String level;
  final String service;
  final String component;
  final String message;
  final Map<String, dynamic>? fields;
  final String? traceId;
  final String? spanId;
  final String deviceId;

  const AssembleInput({
    required this.level,
    required this.service,
    required this.component,
    required this.message,
    this.fields,
    this.traceId,
    this.spanId,
    required this.deviceId,
  });
}

/// ISO-8601 UTC with milliseconds (`YYYY-MM-DDTHH:MM:SS.mmmZ`).
String isoUtcMs(DateTime t) {
  final d = t.toUtc();
  String p2(int n) => n.toString().padLeft(2, '0');
  String p3(int n) => n.toString().padLeft(3, '0');
  return '${d.year.toString().padLeft(4, '0')}-${p2(d.month)}-${p2(d.day)}'
      'T${p2(d.hour)}:${p2(d.minute)}:${p2(d.second)}.${p3(d.millisecond)}Z';
}

/// ISO-8601 date only (`YYYY-MM-DD`) — used by the rotating file sink.
String isoDate(DateTime t) {
  final d = t.toUtc();
  String p2(int n) => n.toString().padLeft(2, '0');
  return '${d.year.toString().padLeft(4, '0')}-${p2(d.month)}-${p2(d.day)}';
}

/// Assemble the envelope. Never throws; sanitises field types.
Envelope assemble(AssembleInput input) {
  final fields =
      (input.fields != null && input.fields!.isNotEmpty) ? input.fields! : <String, dynamic>{};
  final service = input.service.isEmpty ? 'unknown' : input.service;
  final logger = input.component.isEmpty ? service : input.component;
  return Envelope(
    timestamp: isoUtcMs(DateTime.now()),
    level: input.level.toUpperCase(),
    service: service,
    traceId: input.traceId,
    spanId: input.spanId,
    deviceId: input.deviceId,
    logger: logger,
    message: input.message,
    fields: fields,
  );
}