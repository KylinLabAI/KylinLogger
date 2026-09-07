// platform.hpp — C++ portability glue for the KylinLogger C++ adapter.
//
// The Rust reference uses std::env / std::process directly; this file supplies
// the equivalent for C++17 (env var get/set/unset, process id, small string
// helpers). No external dependency.
#pragma once

#include <algorithm>
#include <cctype>
#include <cstdint>
#include <optional>
#include <string>
#include <vector>

#ifdef _WIN32
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#include <process.h>
#else
#include <unistd.h>
#include <cstdlib>
#endif

namespace kylinlogger {
namespace platform {

// ---- environment ---------------------------------------------------------

/// Current value of `key`, or nullopt when unset. A variable that is present
/// but empty yields an (empty) string — same observable behavior as
/// `std::env::var` in Rust.
inline std::optional<std::string> get_env(const std::string& key) {
#ifdef _WIN32
    char buf[32767];
    DWORD n = GetEnvironmentVariableA(key.c_str(), buf, sizeof buf);
    if (n == 0) {
        if (GetLastError() == ERROR_ENVVAR_NOT_FOUND) return std::nullopt;
        return std::string(); // present but empty
    }
    if (n >= sizeof buf) return std::nullopt; // oversized; treat as unset
    return std::string(buf, n);
#else
    const char* v = std::getenv(key.c_str());
    return v ? std::optional<std::string>(v) : std::nullopt;
#endif
}

inline std::string get_env_or(const std::string& key, const std::string& def) {
    auto v = get_env(key);
    return v ? *v : def;
}

inline void set_env(const std::string& key, const std::string& value) {
#ifdef _WIN32
    _putenv_s(key.c_str(), value.c_str());
#else
    setenv(key.c_str(), value.c_str(), 1);
#endif
}

inline void unset_env(const std::string& key) {
#ifdef _WIN32
    _putenv_s(key.c_str(), "");
#else
    unsetenv(key.c_str());
#endif
}

// ---- process -------------------------------------------------------------

inline long process_id() {
#ifdef _WIN32
    return static_cast<long>(_getpid());
#else
    return static_cast<long>(getpid());
#endif
}

// ---- string helpers ------------------------------------------------------

inline std::string trim(const std::string& s) {
    size_t b = 0, e = s.size();
    while (b < e && std::isspace(static_cast<unsigned char>(s[b]))) ++b;
    while (e > b && std::isspace(static_cast<unsigned char>(s[e - 1]))) --e;
    return s.substr(b, e - b);
}

inline std::string to_lower(const std::string& s) {
    std::string out = s;
    std::transform(out.begin(), out.end(), out.begin(),
                   [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
    return out;
}

inline std::string to_upper(const std::string& s) {
    std::string out = s;
    std::transform(out.begin(), out.end(), out.begin(),
                   [](unsigned char c) { return static_cast<char>(std::toupper(c)); });
    return out;
}

inline bool ends_with(const std::string& s, const std::string& suffix) {
    return s.size() >= suffix.size() &&
           s.compare(s.size() - suffix.size(), suffix.size(), suffix) == 0;
}

inline bool all_digits(const std::string& s) {
    if (s.empty()) return false;
    for (char c : s) {
        if (c < '0' || c > '9') return false;
    }
    return true;
}

} // namespace platform
} // namespace kylinlogger
