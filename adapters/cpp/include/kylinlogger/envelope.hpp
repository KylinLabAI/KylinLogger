// envelope — assembles the 9-field mandatory JSON envelope (ACR-1).
// Pure transform; never throws on input. 1:1 port of
// adapters/rust/src/envelope.rs (incl. Howard Hinnant's civil_from_days for
// ISO-8601 UTC timestamps — no chrono/date dependency).
#pragma once

#include <chrono>
#include <cstdio>
#include <optional>
#include <string>
#include <utility>

#include "json.hpp"
#include "platform.hpp"

namespace kylinlogger {
namespace envelope {

/// The 9-field mandatory envelope (contract §3.1, snake_case).
struct Envelope {
    std::string timestamp;
    std::string level;
    std::string service;
    std::string trace_id;  // empty == null
    std::string span_id;   // empty == null
    std::string device_id;
    std::string logger;
    std::string message;
    json::Value fields;    // object
};

/// Inputs for assemble().
struct AssembleInput {
    std::string level;
    std::string service;
    std::string component;
    std::string message;
    std::optional<json::Value> fields;
    std::string trace_id;
    std::string span_id;
    std::string device_id;
};

/// Days since 1970-01-01 -> (year, month, day) in the proleptic Gregorian
/// calendar (Howard Hinnant's civil_from_days algorithm).
inline void civil_from_days(long long z, long long& y, unsigned& m, unsigned& d) {
    z += 719468;
    long long era = (z >= 0 ? z : z - 146096) / 146097;
    unsigned long long doe = static_cast<unsigned long long>(z - era * 146097);
    unsigned long long yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    long long yy = static_cast<long long>(yoe) + era * 400;
    unsigned long long doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    unsigned long long mp = (5 * doy + 2) / 153;
    unsigned long long dd = doy - (153 * mp + 2) / 5 + 1;
    unsigned mm = mp < 10 ? static_cast<unsigned>(mp + 3) : static_cast<unsigned>(mp - 9);
    y = mm <= 2 ? yy + 1 : yy;
    m = mm;
    d = static_cast<unsigned>(dd);
}

/// ISO-8601 UTC with milliseconds (`YYYY-MM-DDTHH:MM:SS.mmmZ`).
inline std::string iso_utc_ms_from(std::chrono::system_clock::time_point t) {
    auto dur = t.time_since_epoch();
    long long secs = std::chrono::duration_cast<std::chrono::seconds>(dur).count();
    long long ms = std::chrono::duration_cast<std::chrono::milliseconds>(dur).count() - secs * 1000;
    long long days = secs / 86400;
    long long rem = secs % 86400;
    long long y;
    unsigned m, d;
    civil_from_days(days, y, m, d);
    long long hh = rem / 3600, mi = (rem % 3600) / 60, ss = rem % 60;
    char buf[32];
    std::snprintf(buf, sizeof buf, "%04lld-%02u-%02uT%02lld:%02lld:%02lld.%03lldZ",
                  y, m, d, hh, mi, ss, ms);
    return buf;
}

inline std::string iso_utc_ms_now() {
    return iso_utc_ms_from(std::chrono::system_clock::now());
}

/// ISO-8601 date only (`YYYY-MM-DD`) — used by the rotating file sink.
inline std::string iso_date_from(std::chrono::system_clock::time_point t) {
    auto dur = t.time_since_epoch();
    long long secs = std::chrono::duration_cast<std::chrono::seconds>(dur).count();
    long long days = secs / 86400;
    long long y;
    unsigned m, d;
    civil_from_days(days, y, m, d);
    char buf[16];
    std::snprintf(buf, sizeof buf, "%04lld-%02u-%02u", y, m, d);
    return buf;
}

inline std::string iso_date_now() {
    return iso_date_from(std::chrono::system_clock::now());
}

/// Assemble the envelope. Never throws; sanitises field types.
inline Envelope assemble(const AssembleInput& in) {
    json::Value fields = json::Value::object(json::Value::Object{});
    if (in.fields && in.fields->is_object() && !in.fields->as_object().empty()) {
        fields = *in.fields;
    }
    std::string service = in.service.empty() ? "unknown" : in.service;
    std::string logger = in.component.empty() ? service : in.component;
    Envelope e;
    e.timestamp = iso_utc_ms_now();
    e.level = platform::to_upper(in.level);
    e.service = service;
    e.trace_id = in.trace_id;
    e.span_id = in.span_id;
    e.device_id = in.device_id;
    e.logger = logger;
    e.message = in.message;
    e.fields = std::move(fields);
    return e;
}

/// The envelope as a json::Value (objects in the 9-field order).
inline json::Value to_json_value(const Envelope& e) {
    json::Value::Object o;
    o["timestamp"] = json::Value::str(e.timestamp);
    o["level"] = json::Value::str(e.level);
    o["service"] = json::Value::str(e.service);
    o["trace_id"] = e.trace_id.empty() ? json::Value::null() : json::Value::str(e.trace_id);
    o["span_id"] = e.span_id.empty() ? json::Value::null() : json::Value::str(e.span_id);
    o["device_id"] = json::Value::str(e.device_id);
    o["logger"] = json::Value::str(e.logger);
    o["message"] = json::Value::str(e.message);
    o["fields"] = e.fields;
    return json::Value::object(std::move(o));
}

/// Serialise an envelope to a single JSON line (9-field order, snake_case).
inline std::string to_line(const Envelope& e) {
    return to_json_value(e).to_string();
}

/// Read an envelope back from a parsed json::Value. Returns false when any
/// required field is missing or mistyped.
inline bool envelope_from_value(const json::Value& v, Envelope& out) {
    if (!v.is_object()) return false;
    auto str_field = [&v](const char* key, std::string& dst) -> bool {
        const json::Value* p = v.find(key);
        if (!p || !p->is_string()) return false;
        dst = p->as_string();
        return true;
    };
    if (!str_field("timestamp", out.timestamp)) return false;
    if (!str_field("level", out.level)) return false;
    if (!str_field("service", out.service)) return false;
    const json::Value* tid = v.find("trace_id");
    out.trace_id = (tid && tid->is_string()) ? tid->as_string() : "";
    const json::Value* sid = v.find("span_id");
    out.span_id = (sid && sid->is_string()) ? sid->as_string() : "";
    if (!str_field("device_id", out.device_id)) return false;
    if (!str_field("logger", out.logger)) return false;
    if (!str_field("message", out.message)) return false;
    const json::Value* f = v.find("fields");
    out.fields = (f && f->is_object()) ? *f : json::Value::object(json::Value::Object{});
    return true;
}

/// Parse an envelope from a JSON line. Returns false on any parse error.
inline bool parse_envelope(const std::string& text, Envelope& out) {
    try {
        json::Value v = json::parse(text);
        return envelope_from_value(v, out);
    } catch (...) {
        return false;
    }
}

} // namespace envelope
} // namespace kylinlogger
