// kylinlogger.hpp — thin C++ wrapper (header-only) over the KylinLogger core C ABI.
//
// Per kylin-sdk-architecture.md §4 this is glue only: RAII over the opaque
// handle + std::string <-> const char* conversion. No business logic lives
// here — the core owns all behavior. Link against the core import/static lib
// (kylinlogger) and include the C header (kylinlogger.h) on the include path.
#pragma once

#include <stdexcept>
#include <string>
#include <utility>

#include "kylinlogger.h"

namespace kylinlogger {

class Error : public std::runtime_error {
public:
    explicit Error(const std::string &msg) : std::runtime_error(msg) {}
};

class Logger {
public:
    Logger() = default;
    explicit Logger(KylinLoggerHandle *h) : handle_(h) {
        if (!handle_) throw Error(last_error());
    }
    Logger(Logger &&o) noexcept : handle_(o.handle_) { o.handle_ = nullptr; }
    Logger &operator=(Logger &&o) noexcept {
        if (this != &o) { reset(); handle_ = o.handle_; o.handle_ = nullptr; }
        return *this;
    }
    Logger(const Logger &) = delete;
    Logger &operator=(const Logger &) = delete;
    ~Logger() { reset(); }

    static Logger init(const std::string &service,
                       const std::string &level = "",
                       const std::string &dest = "",
                       const std::string &log_dir = "",
                       int test_mode = -1) {  // -1 unset, 0 false, 1 true
        std::string json = "{\"service\":\"" + escape(service) + "\"";
        if (!level.empty()) json += ",\"level\":\"" + escape(level) + "\"";
        if (!dest.empty()) json += ",\"dest\":\"" + escape(dest) + "\"";
        if (!log_dir.empty()) json += ",\"log_dir\":\"" + escape(log_dir) + "\"";
        if (test_mode >= 0) json += std::string(",\"test_mode\":") + (test_mode ? "true" : "false");
        json += "}";
        return Logger(kylinlogger_create(json.c_str()));
    }

    void log(const std::string &level, const std::string &component,
             const std::string &message, const std::string &fields_json = "") {
        const char *fields = fields_json.empty() ? nullptr : fields_json.c_str();
        check(kylinlogger_log(handle_, level.c_str(), component.c_str(), message.c_str(), fields));
    }
    void trace(const std::string &c, const std::string &m, const std::string &f = "") { log("trace", c, m, f); }
    void debug(const std::string &c, const std::string &m, const std::string &f = "") { log("debug", c, m, f); }
    void info(const std::string &c, const std::string &m, const std::string &f = "") { log("info", c, m, f); }
    void warn(const std::string &c, const std::string &m, const std::string &f = "") { log("warn", c, m, f); }
    void error(const std::string &c, const std::string &m, const std::string &f = "") { log("error", c, m, f); }
    void fatal(const std::string &c, const std::string &m, const std::string &f = "") { log("fatal", c, m, f); }

    Logger child(const std::string &component) {
        return Logger(kylinlogger_child(handle_, component.c_str()));
    }

    void set_level(const std::string &level) { check(kylinlogger_set_level(handle_, level.c_str())); }
    void flush() { check(kylinlogger_flush(handle_)); }
    unsigned long long queue_dropped() const { return kylinlogger_queue_dropped(handle_); }

    /// RAII trace binding (thread-local push/pop).
    class TraceScope {
    public:
        TraceScope(const std::string &trace_id, const std::string &span_id = "") {
            const char *span = span_id.empty() ? nullptr : span_id.c_str();
            check(kylinlogger_trace_push(trace_id.c_str(), span));
            active_ = true;
        }
        ~TraceScope() { if (active_) kylinlogger_trace_pop(); }
        TraceScope(const TraceScope &) = delete;
        TraceScope &operator=(const TraceScope &) = delete;
    private:
        bool active_ = false;
    };

    static std::string propagation_header() { return kylinlogger_propagation_header(); }
    static std::string version() { return kylinlogger_version(); }

private:
    static void check(int32_t rc) { if (rc != KYLOGGER_OK) throw Error(last_error()); }
    static std::string last_error() {
        char *p = kylinlogger_last_error_message();
        if (!p) return "unknown error";
        std::string s(p);
        kylinlogger_free_string(p);
        return s;
    }
    static std::string escape(const std::string &in) {
        static const char *hex = "0123456789abcdef";
        std::string out;
        out.reserve(in.size() + 8);
        for (unsigned char ch : in) {
            switch (ch) {
                case '"':  out += "\\\""; break;
                case '\\': out += "\\\\"; break;
                case '\n': out += "\\n"; break;
                case '\r': out += "\\r"; break;
                case '\t': out += "\\t"; break;
                case '\b': out += "\\b"; break;
                case '\f': out += "\\f"; break;
                default:
                    if (ch < 0x20) {
                        out += "\\u00";
                        out.push_back(hex[(ch >> 4) & 0x0F]);
                        out.push_back(hex[ch & 0x0F]);
                    } else {
                        out.push_back(static_cast<char>(ch));
                    }
            }
        }
        return out;
    }
    void reset() { if (handle_) { kylinlogger_destroy(handle_); handle_ = nullptr; } }

    KylinLoggerHandle *handle_ = nullptr;
};

}  // namespace kylinlogger
