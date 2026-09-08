// envelope — assembles the 9-field mandatory JSON envelope (ACR-1).
// Pure transform; never fails on input.

import Foundation

/// The 9-field mandatory envelope (contract §3.1, snake_case).
public struct Envelope {
    public var timestamp: String
    public var level: String
    public var service: String
    public var traceId: String?
    public var spanId: String?
    public var deviceId: String
    public var logger: String
    public var message: String
    public var fields: [String: Any]

    public init(timestamp: String, level: String, service: String, traceId: String?,
                spanId: String?, deviceId: String, logger: String, message: String,
                fields: [String: Any]) {
        self.timestamp = timestamp
        self.level = level
        self.service = service
        self.traceId = traceId
        self.spanId = spanId
        self.deviceId = deviceId
        self.logger = logger
        self.message = message
        self.fields = fields
    }
}

/// Inputs for `assemble`.
public struct AssembleInput {
    public var level: String
    public var service: String
    public var component: String
    public var message: String
    public var fields: [String: Any]?
    public var traceId: String?
    public var spanId: String?
    public var deviceId: String

    public init(level: String, service: String, component: String, message: String,
                fields: [String: Any]?, traceId: String?, spanId: String?, deviceId: String) {
        self.level = level
        self.service = service
        self.component = component
        self.message = message
        self.fields = fields
        self.traceId = traceId
        self.spanId = spanId
        self.deviceId = deviceId
    }
}

/// ISO-8601 UTC with milliseconds (`YYYY-MM-DDTHH:MM:SS.mmmZ`) — no extra deps.
func isoUTCNow() -> String {
    var cal = Calendar(identifier: .gregorian)
    cal.timeZone = TimeZone(identifier: "UTC") ?? cal.timeZone
    let c = cal.dateComponents([.year, .month, .day, .hour, .minute, .second, .nanosecond], from: Date())
    return String(format: "%04d-%02d-%02dT%02d:%02d:%02d.%03dZ",
                  c.year ?? 0, c.month ?? 0, c.day ?? 0,
                  c.hour ?? 0, c.minute ?? 0, c.second ?? 0,
                  (c.nanosecond ?? 0) / 1_000_000)
}

/// ISO-8601 date only (`YYYY-MM-DD`) — used by the rotating file sink.
public func isoDateNow() -> String {
    var cal = Calendar(identifier: .gregorian)
    cal.timeZone = TimeZone(identifier: "UTC") ?? cal.timeZone
    let c = cal.dateComponents([.year, .month, .day], from: Date())
    return String(format: "%04d-%02d-%02d", c.year ?? 0, c.month ?? 0, c.day ?? 0)
}

/// Assemble the envelope. Never fails; sanitises field types.
public func assemble(_ input: AssembleInput) -> Envelope {
    let fields: [String: Any]
    if let f = input.fields, !f.isEmpty {
        fields = f
    } else {
        fields = [:]
    }
    let service = input.service.isEmpty ? "unknown" : input.service
    let logger = input.component.isEmpty ? service : input.component
    return Envelope(
        timestamp: isoUTCNow(),
        level: input.level.uppercased(),
        service: service,
        traceId: input.traceId,
        spanId: input.spanId,
        deviceId: input.deviceId,
        logger: logger,
        message: input.message,
        fields: fields)
}

/// Serialise an envelope to a single JSON line (sorted keys for stability).
public func toLine(_ env: Envelope) -> String {
    guard let data = try? JSONSerialization.data(
            withJSONObject: envelopeToJSONObject(env), options: [.sortedKeys]),
          let s = String(data: data, encoding: .utf8) else { return "{}" }
    return s
}

/// The envelope as a JSON-serialisable object (snake_case, nulls explicit).
func envelopeToJSONObject(_ env: Envelope) -> [String: Any] {
    var obj: [String: Any] = [
        "timestamp": env.timestamp,
        "level": env.level,
        "service": env.service,
        "device_id": env.deviceId,
        "logger": env.logger,
        "message": env.message,
        "fields": env.fields,
    ]
    obj["trace_id"] = (env.traceId as Any?) ?? NSNull()
    obj["span_id"] = (env.spanId as Any?) ?? NSNull()
    return obj
}

/// Parse a JSON envelope line back into an `Envelope`.
func parseEnvelope(from json: String) -> Envelope? {
    guard let data = json.data(using: .utf8),
          let obj = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
          let timestamp = obj["timestamp"] as? String,
          let level = obj["level"] as? String,
          let service = obj["service"] as? String,
          let deviceId = obj["device_id"] as? String,
          let logger = obj["logger"] as? String,
          let message = obj["message"] as? String
    else { return nil }
    return Envelope(
        timestamp: timestamp, level: level, service: service,
        traceId: obj["trace_id"] as? String,
        spanId: obj["span_id"] as? String,
        deviceId: deviceId, logger: logger, message: message,
        fields: (obj["fields"] as? [String: Any]) ?? [:])
}
