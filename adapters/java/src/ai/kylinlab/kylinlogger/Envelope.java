package ai.kylinlab.kylinlogger;

import java.time.Instant;
import java.time.ZoneOffset;
import java.time.format.DateTimeFormatter;
import java.util.LinkedHashMap;
import java.util.Map;

/**
 * envelope — assembles the 9-field mandatory JSON envelope (ACR-1).
 * Pure transform; never throws on input. Port of the Rust adapter's
 * {@code envelope.rs}.
 */
public final class Envelope {

    /** ISO-8601 UTC with milliseconds (YYYY-MM-DDTHH:MM:SS.mmmZ). */
    private static final DateTimeFormatter TS_FMT =
            DateTimeFormatter.ofPattern("uuuu-MM-dd'T'HH:mm:ss.SSS'Z'").withZone(ZoneOffset.UTC);

    private static final DateTimeFormatter DATE_FMT =
            DateTimeFormatter.ofPattern("uuuu-MM-dd").withZone(ZoneOffset.UTC);

    public String timestamp;
    public String level;
    public String service;
    /** Nullable. */
    public String traceId;
    /** Nullable. */
    public String spanId;
    public String deviceId;
    public String logger;
    public String message;
    /** Always an OBJECT; empty object when no fields were supplied. */
    public Json.Value fields;

    /** ISO-8601 UTC with milliseconds — matches the conformance timestamp regex. */
    public static String isoUtcMs(Instant t) {
        return TS_FMT.format(t);
    }

    /** ISO-8601 date only (YYYY-MM-DD) — used by the rotating file sink. */
    public static String isoDate(Instant t) {
        return DATE_FMT.format(t);
    }

    /** Assemble the envelope. Never throws; sanitises field types. */
    public static Envelope assemble(String level, String service, String component, String message,
                                    Map<String, Json.Value> fields,
                                    String traceId, String spanId, String deviceId) {
        Json.Value f;
        if (fields == null || fields.isEmpty()) {
            f = Json.Value.ofObject(new LinkedHashMap<>());
        } else {
            f = Json.Value.ofObject(new LinkedHashMap<>(fields));
        }
        String svc = (service == null || service.isEmpty()) ? "unknown" : service;
        String logger = (component == null || component.isEmpty()) ? svc : component;
        Envelope e = new Envelope();
        e.timestamp = isoUtcMs(Instant.now());
        e.level = level.toUpperCase(java.util.Locale.ROOT);
        e.service = svc;
        e.traceId = traceId;
        e.spanId = spanId;
        e.deviceId = deviceId;
        e.logger = logger;
        e.message = message == null ? "" : message;
        e.fields = f;
        return e;
    }

    /** Serialise an envelope to a single JSON line (9 keys, snake_case). */
    public String toLine() {
        return Json.write(toValue());
    }

    /** The envelope as a JSON object value. */
    public Json.Value toValue() {
        Map<String, Json.Value> m = new LinkedHashMap<>();
        m.put("timestamp", Json.Value.ofString(timestamp));
        m.put("level", Json.Value.ofString(level));
        m.put("service", Json.Value.ofString(service));
        m.put("trace_id", traceId == null ? Json.Value.ofNull() : Json.Value.ofString(traceId));
        m.put("span_id", spanId == null ? Json.Value.ofNull() : Json.Value.ofString(spanId));
        m.put("device_id", Json.Value.ofString(deviceId));
        m.put("logger", Json.Value.ofString(logger));
        m.put("message", Json.Value.ofString(message));
        m.put("fields", fields == null ? Json.Value.ofObject(new LinkedHashMap<>()) : fields);
        return Json.Value.ofObject(m);
    }

    /** Parse a masked envelope JSON object back into an Envelope (redaction round-trip). */
    public static Envelope fromValue(Json.Value v) {
        if (v == null || !v.isObject()) {
            throw new IllegalArgumentException("envelope is not a JSON object");
        }
        Envelope e = new Envelope();
        e.timestamp = str(v.get("timestamp"));
        e.level = str(v.get("level"));
        e.service = str(v.get("service"));
        e.traceId = strOrNull(v.get("trace_id"));
        e.spanId = strOrNull(v.get("span_id"));
        e.deviceId = str(v.get("device_id"));
        e.logger = str(v.get("logger"));
        e.message = str(v.get("message"));
        Json.Value f = v.get("fields");
        e.fields = (f == null || !f.isObject())
                ? Json.Value.ofObject(new LinkedHashMap<>()) : f;
        return e;
    }

    private static String str(Json.Value v) {
        return (v != null && v.isString()) ? v.asString() : "";
    }

    private static String strOrNull(Json.Value v) {
        return (v != null && v.isString()) ? v.asString() : null;
    }
}
