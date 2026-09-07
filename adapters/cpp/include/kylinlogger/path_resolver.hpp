// path-resolver — unified per-OS log/config dir resolution (contract §12).
// No hardcoded literals for OS paths; KYLIN_LOG_DIR / KYLIN_CONFIG_DIR
// override. 1:1 port of adapters/rust/src/path_resolver.rs.
#pragma once

#include <chrono>
#include <filesystem>
#include <string>
#include <system_error>

#include "platform.hpp"

namespace kylinlogger {
namespace path_resolver {

namespace fs = std::filesystem;

/// Deterministic per-process run id for test-mode redirects (cached once).
inline std::string test_mode_run_id() {
    static const std::string cached = []() {
        auto env = platform::get_env("KYLIN_TEST_RUN_ID");
        if (env) return *env;
        auto now = std::chrono::system_clock::now().time_since_epoch();
        long long ms = std::chrono::duration_cast<std::chrono::milliseconds>(now).count();
        return "run-" + std::to_string(ms) + "-" + std::to_string(platform::process_id());
    }();
    return cached;
}

/// Best-effort home directory.
inline fs::path home_dir() {
    auto up = platform::get_env("USERPROFILE");
    if (up && !up->empty()) return fs::path(*up);
    auto h = platform::get_env("HOME");
    if (h && !h->empty()) return fs::path(*h);
    return fs::path(".");
}

/// Root directory for all kylinlogger log output.
inline fs::path default_log_root() {
    // Test-mode redirect has the highest priority (contract §6.7): all writes
    // go to a run-scoped temp dir, never a real log dir.
    auto tm = platform::get_env("KYLIN_TEST_MODE");
    if (tm && *tm == "1") {
        return fs::temp_directory_path() / "kylinlogger" / test_mode_run_id();
    }
    auto dir = platform::get_env("KYLIN_LOG_DIR");
    if (dir && !platform::trim(*dir).empty()) return fs::path(*dir);
#ifdef _WIN32
    fs::path base;
    auto la = platform::get_env("LOCALAPPDATA");
    base = (la && !la->empty()) ? fs::path(*la) : home_dir();
    return base / "kylinlogger" / "logs";
#elif defined(__APPLE__)
    return home_dir() / "Library" / "Logs" / "kylinlogger";
#else
    return home_dir() / ".kylinlogger" / "logs";
#endif
}

/// Per-service log directory.
inline fs::path log_dir(const std::string& service) {
    return default_log_root() / service;
}

/// Config directory (device_id persistence, etc.).
inline fs::path config_dir() {
    auto dir = platform::get_env("KYLIN_CONFIG_DIR");
    if (dir && !platform::trim(*dir).empty()) return fs::path(*dir);
#ifdef _WIN32
    fs::path base;
    auto la = platform::get_env("LOCALAPPDATA");
    base = (la && !la->empty()) ? fs::path(*la) : home_dir();
    return base / "kylinlogger" / "config";
#else
    return home_dir() / ".kylinlogger";
#endif
}

/// Ensure a directory exists (best-effort; never throws to the caller).
inline void ensure_dir(const fs::path& dir) {
    std::error_code ec;
    fs::create_directories(dir, ec);
}

} // namespace path_resolver
} // namespace kylinlogger
