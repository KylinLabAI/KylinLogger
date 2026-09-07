// destinations — routes masked envelopes to rotating file / console sinks
// (ACR-6/7, tech_design §2.4/§5.3). Auto-fallback to console when a
// destination is unavailable; test-mode redirects via path-resolver (temp).
// Thread-safe: `write` may be called from the async-queue drain worker.
// 1:1 port of adapters/rust/src/destinations.rs.
#pragma once

#include <atomic>
#include <chrono>
#include <cstdint>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <optional>
#include <string>
#include <vector>

#include "envelope.hpp"
#include "path_resolver.hpp"
#include "platform.hpp"

namespace kylinlogger {
namespace destinations {

namespace fs = std::filesystem;

struct RotationConfig {
    uint64_t size_bytes;
    bool daily;
    size_t keep;
};

inline constexpr RotationConfig DEFAULT_ROTATION{10 * 1024 * 1024, true, 20};

/// Forward decl (defined below the class; C++ requires the name before the
/// inline member body that calls it — Rust is order-independent).
inline bool is_rotating_log(const std::string& name, const std::string& service);

struct DestConfig {
    /// 'file' | 'console' | 'file,console' | 'oslog' | 'logcat'
    std::string dest;
    std::string service;
    std::optional<std::string> log_dir;
    bool test_mode = false;
    bool container_mode = false;
    RotationConfig rotation = DEFAULT_ROTATION;
};

class Destinations {
public:
    explicit Destinations(const DestConfig& cfg)
        : service_(cfg.service),
          log_dir_path_(cfg.test_mode ? path_resolver::log_dir(cfg.service)
                                      : (cfg.log_dir ? fs::path(*cfg.log_dir)
                                                     : path_resolver::log_dir(cfg.service))),
          rotation_(cfg.rotation),
          dests_(resolve_dests(cfg)) {}

    Destinations(const Destinations&) = delete;
    Destinations& operator=(const Destinations&) = delete;

    /// Fan-out one masked envelope to every configured sink.
    void write(const envelope::Envelope& masked) {
        std::string line = envelope::to_line(masked);
        for (const auto& d : dests_) {
            if (d == "file") {
                write_file(line);
            } else {
                // console / oslog / logcat echo — stdout/JSON (ACR-6/7)
                std::cout << line << "\n" << std::flush;
            }
        }
    }

private:
    static std::vector<std::string> resolve_dests(const DestConfig& cfg) {
        // Container mode forces stdout/console (contract §11).
        if (cfg.container_mode) return {"console"};
        std::vector<std::string> parts;
        std::string cur;
        for (char c : cfg.dest) {
            if (c == ',') {
                std::string t = platform::trim(cur);
                if (!t.empty()) parts.push_back(t);
                cur.clear();
            } else {
                cur.push_back(c);
            }
        }
        std::string t = platform::trim(cur);
        if (!t.empty()) parts.push_back(t);
        if (parts.empty()) return {"file"};
        return parts;
    }

    void write_file(const std::string& line) {
        if (file_fallback_.load(std::memory_order_relaxed)) {
            std::cout << line << "\n" << std::flush; // ACR-7 fallback; never silently lost
            return;
        }
        if (!try_write_file(line)) {
            file_fallback_.store(true, std::memory_order_relaxed);
            std::cout << line << "\n" << std::flush; // dest unavailable -> console fallback (ACR-7)
        }
    }

    bool try_write_file(const std::string& line) {
        try {
            path_resolver::ensure_dir(log_dir_path_);
            std::string today = envelope::iso_date_now();
            std::string base = service_ + "-" + today + ".log";
            fs::path file_path = log_dir_path_ / base;
            {
                std::ofstream f(file_path, std::ios::binary | std::ios::app);
                if (!f) return false;
                f << line << "\n";
            }
            rotate_if_needed(file_path);
            return true;
        } catch (...) {
            return false;
        }
    }

    /// Size rotation (10 MB split) + daily keep (<= 20 files). Best-effort —
    /// rotation never breaks the log path.
    void rotate_if_needed(const fs::path& file_path) {
        try {
            std::error_code ec;
            uintmax_t sz = fs::file_size(file_path, ec);
            if (!ec && sz >= rotation_.size_bytes) {
                if (rotation_.keep > 1) {
                    for (size_t n = rotation_.keep - 1; n >= 1; --n) {
                        fs::path from = numbered(file_path, n);
                        fs::path to = numbered(file_path, n + 1);
                        if (fs::exists(from, ec)) {
                            fs::rename(from, to, ec);
                        }
                    }
                }
                fs::rename(file_path, numbered(file_path, 1), ec);
            }
            if (rotation_.daily) {
                std::vector<std::pair<fs::path, long long>> entries;
                std::error_code it_ec;
                fs::directory_iterator it(log_dir_path_, it_ec);
                for (; !it_ec && it != fs::directory_iterator(); it.increment(it_ec)) {
                    std::string name = it->path().filename().string();
                    if (!is_rotating_log(name, service_)) continue;
                    long long mt = 0;
                    std::error_code m_ec;
                    auto ftime = fs::last_write_time(it->path(), m_ec);
                    if (!m_ec) {
                        mt = std::chrono::duration_cast<std::chrono::milliseconds>(
                                 ftime.time_since_epoch())
                                 .count();
                    }
                    entries.emplace_back(it->path(), mt);
                }
                std::sort(entries.begin(), entries.end(),
                          [](const auto& a, const auto& b) { return a.second > b.second; }); // newest first
                for (size_t i = rotation_.keep; i < entries.size(); ++i) {
                    fs::remove(entries[i].first, ec);
                }
            }
        } catch (...) { /* best-effort; rotation never breaks the log path */ }
    }

    static fs::path numbered(const fs::path& file_path, size_t n) {
        return fs::path(file_path.string() + "." + std::to_string(n));
    }

    std::string service_;
    fs::path log_dir_path_;
    RotationConfig rotation_;
    std::vector<std::string> dests_;
    std::atomic<bool> file_fallback_{false};
};

/// `true` for `<service>-YYYY-MM-DD.log[.N]` rotating-log names only (never
/// config records such as device_id.json).
inline bool is_rotating_log(const std::string& name, const std::string& service) {
    std::string prefix = service + "-";
    if (name.size() < prefix.size() || name.compare(0, prefix.size(), prefix) != 0) {
        return false;
    }
    std::string rest = name.substr(prefix.size());
    if (rest.size() < 10) return false;
    std::string date = rest.substr(0, 10);
    if (date[4] != '-' || date[7] != '-') return false;
    if (!platform::all_digits(date.substr(0, 4)) || !platform::all_digits(date.substr(5, 2)) ||
        !platform::all_digits(date.substr(8, 2))) {
        return false;
    }
    std::string tail = rest.substr(10);
    if (tail == ".log") return true;
    if (tail.size() > 5 && tail.compare(0, 5, ".log.") == 0) {
        return platform::all_digits(tail.substr(5));
    }
    return false;
}

} // namespace destinations
} // namespace kylinlogger
