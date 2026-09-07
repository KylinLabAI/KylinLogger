// level-gate — six-tier severity vocabulary + per-environment gates (ACR-2).
// 1:1 port of adapters/rust/src/level_gate.rs.
#pragma once

#include <string>
#include <utility>

#include "platform.hpp"

namespace kylinlogger {
namespace level_gate {

/// Canonical six-tier vocabulary (contract §2.1), most-verbose first.
inline constexpr const char* LEVELS[6] = {"TRACE", "DEBUG", "INFO", "WARN", "ERROR", "FATAL"};

inline size_t rank(const std::string& level) {
    std::string up = platform::to_upper(level);
    for (size_t i = 0; i < 6; ++i) {
        if (up == LEVELS[i]) return i;
    }
    return 2; // INFO
}

/// Map a native level string to the nearest six-tier level; never invents a
/// tier.
inline std::string map_native(const std::string& native) {
    std::string up = platform::to_upper(native);
    for (const char* l : LEVELS) {
        if (up == l) return l;
    }
    static const std::pair<const char*, const char*> SYNONYMS[6] = {
        {"TRACE", "TRACE"}, {"DBG", "DEBUG"},    {"VERBOSE", "DEBUG"},
        {"NOTICE", "INFO"}, {"ERR", "ERROR"},    {"CRIT", "FATAL"},
    };
    for (const auto& syn : SYNONYMS) {
        if (up.find(syn.first) != std::string::npos) return syn.second;
    }
    if (up.find("DEBUG") != std::string::npos || up.find("VERBOSE") != std::string::npos) return "DEBUG";
    if (up.find("INFO") != std::string::npos || up.find("NOTICE") != std::string::npos) return "INFO";
    if (up.find("WARN") != std::string::npos) return "WARN";
    if (up.find("ERROR") != std::string::npos || up.find("ERR") != std::string::npos) return "ERROR";
    if (up.find("FATAL") != std::string::npos || up.find("CRIT") != std::string::npos) return "FATAL";
    return "INFO";
}

/// Level gate: does `level` pass the effective gate?
inline bool passes(const std::string& level, const std::string& effective) {
    return rank(level) >= rank(effective);
}

/// Per-environment default gate (dev=TRACE/DEBUG, test=DEBUG, prod=INFO).
inline std::string env_default(const std::string& env) {
    std::string e = platform::to_lower(env);
    if (e == "dev" || e == "development") return "TRACE";
    if (e == "test") return "DEBUG";
    return "INFO";
}

/// Resolve effective gate: env > explicit > env-derived default.
inline std::string resolve_effective(const std::string* env_level,
                                     const std::string* explicit_level) {
    if (env_level) {
        std::string v = platform::trim(*env_level);
        if (!v.empty()) return map_native(v);
    }
    if (explicit_level) {
        std::string v = platform::trim(*explicit_level);
        if (!v.empty()) return map_native(v);
    }
    return env_default(platform::get_env_or("KYLIN_ENV", ""));
}

} // namespace level_gate
} // namespace kylinlogger
