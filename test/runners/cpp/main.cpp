// C++ conformance suite — every E2E-* case from ta_plan.md, run against the
// BUILT C++ adapter with the real KylinMask engine (SC8). 1:1 port of
// test/runners/rust/src/main.rs; reads the SAME shared fixtures
// (test/fixtures/conformance.json). Stage I -> J gate: all cases green.
//
// Build (preferred — CMake wires the packaged include/ + lib/ automatically):
//   python tools/build.py kylinmask-pull
//   cmake -S test/runners/cpp -B build/cpp-conf
//   cmake --build build/cpp-conf
//
// KYLINMASK_DIR points at the KylinMask BINARY package (gitignored vendor
// cache). The runner links the packaged dynamic lib (libkylinmask.dylib/.so /
// kylinmask.dll.lib); the published darwin static .a is a GNU/SysV archive
// Apple ld64 cannot read.
#include <algorithm>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <functional>
#include <iostream>
#include <iterator>
#include <optional>
#include <sstream>
#include <string>
#include <vector>

#include "kylinlogger/adapter.hpp"

namespace fs = std::filesystem;
using kylinlogger::json::Value;

static const char* SERVICE = "conformance-svc";
static const std::vector<std::string> ENVELOPE_FIELDS = {
    "timestamp", "level", "service", "trace_id", "span_id",
    "device_id", "logger", "message", "fields",
};
static const char* DEFAULT_KM_DIR = "C:/Users/kylin/dev/Workspace/KylinMask/KylinMask";

static std::string g_argv0;
static std::vector<std::string> g_failures;

// ---------------------------------------------------------------------------
// Fixtures + tiny helpers
// ---------------------------------------------------------------------------

static fs::path fixture_path() {
    std::vector<fs::path> candidates;
    // relative to this source file (works regardless of CWD)
    candidates.push_back(fs::absolute(fs::path(__FILE__).parent_path()) /
                         "../../fixtures/conformance.json");
    // relative to the CWD when run from the repo root
    candidates.push_back(fs::absolute("test/fixtures/conformance.json"));
    for (const auto& c : candidates) {
        std::error_code ec;
        if (fs::exists(c, ec)) return c;
    }
    throw std::runtime_error("conformance fixtures not found (tried " +
                             candidates[0].string() + ")");
}

static Value fixtures() {
    fs::path p = fixture_path();
    std::ifstream in(p, std::ios::binary);
    if (!in) throw std::runtime_error("cannot open " + p.string());
    std::string text((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
    return kylinlogger::json::parse(text);
}

static const Value& case_of(const Value& f, const std::string& group, size_t idx) {
    return f.at("cases").at(group).as_array()[idx];
}

static bool matches_timestamp(const std::string& s) {
    // ^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$
    if (s.size() != 24) return false;
    auto dig = [](char c) { return c >= '0' && c <= '9'; };
    return dig(s[0]) && dig(s[1]) && dig(s[2]) && dig(s[3]) && s[4] == '-' &&
           dig(s[5]) && dig(s[6]) && s[7] == '-' && dig(s[8]) && dig(s[9]) &&
           s[10] == 'T' && dig(s[11]) && dig(s[12]) && s[13] == ':' &&
           dig(s[14]) && dig(s[15]) && s[16] == ':' && dig(s[17]) && dig(s[18]) &&
           s[19] == '.' && dig(s[20]) && dig(s[21]) && dig(s[22]) && s[23] == 'Z';
}

static bool matches_device_id(const std::string& s) {
    if (s.size() != 16) return false;
    for (char c : s) {
        if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F'))) {
            return false;
        }
    }
    return true;
}

static bool is_log_file(const std::string& name) {
    if (kylinlogger::platform::ends_with(name, ".log")) return true;
    size_t idx = name.rfind(".log.");
    if (idx != std::string::npos) {
        return kylinlogger::platform::all_digits(name.substr(idx + 5));
    }
    return false;
}

/// Recursively read all JSON envelope lines from every rotating log file under
/// `dir` (never config records such as device_id.json), oldest first.
static std::vector<Value> read_all_lines(const fs::path& dir) {
    std::vector<Value> lines;
    std::error_code ec;
    if (!fs::exists(dir, ec)) return lines;
    fs::recursive_directory_iterator it(dir, fs::directory_options::skip_permission_denied, ec);
    fs::recursive_directory_iterator end;
    for (; !ec && it != end; it.increment(ec)) {
        if (it->is_directory()) continue;
        std::string name = it->path().filename().string();
        if (!is_log_file(name)) continue;
        std::ifstream in(it->path(), std::ios::binary);
        if (!in) continue;
        std::string text((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
        std::string line;
        for (char c : text) {
            if (c == '\n') {
                std::string t = kylinlogger::platform::trim(line);
                if (!t.empty()) {
                    try {
                        lines.push_back(kylinlogger::json::parse(t));
                    } catch (...) { /* non-JSON line ignored */ }
                }
                line.clear();
            } else {
                line.push_back(c);
            }
        }
        std::string t = kylinlogger::platform::trim(line);
        if (!t.empty()) {
            try {
                lines.push_back(kylinlogger::json::parse(t));
            } catch (...) { /* non-JSON line ignored */ }
        }
    }
    std::stable_sort(lines.begin(), lines.end(), [](const Value& a, const Value& b) {
        const Value* ta = a.find("timestamp");
        const Value* tb = b.find("timestamp");
        std::string sa = (ta && ta->is_string()) ? ta->as_string() : "";
        std::string sb = (tb && tb->is_string()) ? tb->as_string() : "";
        return sa < sb;
    });
    return lines;
}

static std::optional<std::string> assert_envelope(const Value& actual, const Value& expected) {
    if (!actual.is_object()) return "actual line is not an object";
    if (!expected.is_object()) return "expected envelope is not an object";
    for (const auto& kv : expected.as_object()) {
        const std::string& k = kv.first;
        const Value& ev = kv.second;
        const Value* av = actual.find(k);
        if (!av) return "missing envelope field " + k;
        if (k == "timestamp" && ev.is_string() && ev.as_string() == "<TS>") {
            if (!av->is_string()) return "timestamp not a string";
            if (!matches_timestamp(av->as_string())) return "timestamp format: " + av->as_string();
            continue;
        }
        if (k == "device_id" && ev.is_string() && ev.as_string() == "<DEVICE_ID>") {
            if (!av->is_string()) return "device_id not a string";
            if (!matches_device_id(av->as_string())) return "device_id pattern: " + av->as_string();
            continue;
        }
        if (!(*av == ev)) {
            return "envelope field " + k + ": got " + av->to_string() + ", want " + ev.to_string();
        }
    }
    std::vector<std::string> keys;
    for (const auto& kv : actual.as_object()) keys.push_back(kv.first);
    std::sort(keys.begin(), keys.end());
    std::vector<std::string> want = ENVELOPE_FIELDS;
    std::sort(want.begin(), want.end());
    if (keys.size() != want.size()) {
        return "envelope has " + std::to_string(keys.size()) + " fields, want " +
               std::to_string(want.size());
    }
    for (size_t i = 0; i < keys.size(); ++i) {
        if (keys[i] != want[i]) return "unexpected envelope key " + keys[i];
    }
    return std::nullopt;
}

static std::optional<std::string> no_raw(const std::string& text,
                                         const std::vector<std::string>& values,
                                         const std::string& label) {
    for (const auto& v : values) {
        if (text.find(v) != std::string::npos) {
            std::string head = v.substr(0, 32);
            return label + ": raw value leaked -> " + head;
        }
    }
    return std::nullopt;
}

template <typename A, typename B>
static std::optional<std::string> assert_eq(const A& a, const B& b, const std::string& what) {
    if (a == b) return std::nullopt;
    std::ostringstream oss;
    oss << what << ": " << a << " != " << b;
    return oss.str();
}

static std::optional<std::string> assert_value_eq(const Value& a, const Value& b,
                                                  const std::string& what) {
    if (a == b) return std::nullopt;
    return what + ": " + a.to_string() + " != " + b.to_string();
}

static std::optional<std::string> assert_true(bool cond, const std::string& what) {
    if (cond) return std::nullopt;
    return what;
}

// ---------------------------------------------------------------------------
// Run workspace + env handling
// ---------------------------------------------------------------------------

static int g_run_counter = 0;

/// Fresh run-scoped workspace; sets KYLIN_CONFIG_DIR + KYLIN_TEST_MODE=0.
static fs::path workspace() {
    int n = g_run_counter++;
    auto now = std::chrono::system_clock::now().time_since_epoch();
    long long ms = std::chrono::duration_cast<std::chrono::milliseconds>(now).count();
    std::string run_id = "run-" + std::to_string(ms) + "-" +
                         std::to_string(kylinlogger::platform::process_id()) + "-" +
                         std::to_string(n);
    fs::path root = fs::temp_directory_path() / "kylinlogger" / run_id;
    fs::create_directories(root);
    kylinlogger::platform::set_env("KYLIN_CONFIG_DIR", (root / "config").string());
    kylinlogger::platform::set_env("KYLIN_TEST_MODE", "0");
    return root;
}

/// Set/restore env vars around `f` (sequential runner; guards restore always).
template <typename F>
static std::optional<std::string> with_env(
    const std::vector<std::pair<std::string, std::optional<std::string>>>& pairs, F&& f) {
    std::vector<std::pair<std::string, std::optional<std::string>>> saved;
    for (const auto& kv : pairs) {
        saved.emplace_back(kv.first, kylinlogger::platform::get_env(kv.first));
    }
    for (const auto& kv : pairs) {
        if (kv.second) {
            kylinlogger::platform::set_env(kv.first, *kv.second);
        } else {
            kylinlogger::platform::unset_env(kv.first);
        }
    }
    auto result = f();
    for (const auto& kv : saved) {
        if (kv.second) {
            kylinlogger::platform::set_env(kv.first, *kv.second);
        } else {
            kylinlogger::platform::unset_env(kv.first);
        }
    }
    return result;
}

// ---------------------------------------------------------------------------
// Child-mode entry points (cross-process checks: device stability, container
// stdout capture — the C++ runner cannot redirect its own stdout in-process).
// ---------------------------------------------------------------------------

static void child_main(const std::string& mode) {
    using namespace kylinlogger;
    if (mode == "device_probe") {
        std::cout << "DEVICE:" << device_id::current() << std::endl;
        return;
    }
    if (mode == "ctn_console" || mode == "ctn_fallback") {
        InitOptions o;
        o.service = SERVICE;
        o.dest = "file";
        auto ctn = platform::get_env("KYLIN_CTN_DIR");
        o.log_dir = ctn ? *ctn : "";
        o.test_mode = false;
        Logger logger = init(o);
        logger.info("app", mode == "ctn_console" ? "container line" : "fallback line");
        logger.flush();
        return;
    }
    std::exit(2);
}

static std::string current_exe() {
#ifdef _WIN32
    char buf[32768];
    DWORD n = GetModuleFileNameA(nullptr, buf, sizeof buf);
    if (n > 0 && n < sizeof buf) return std::string(buf, n);
    return g_argv0;
#else
    char buf[4096];
    ssize_t n = readlink("/proc/self/exe", buf, sizeof buf - 1);
    if (n > 0) {
        buf[n] = '\0';
        return std::string(buf);
    }
    return fs::absolute(g_argv0).string();
#endif
}

/// Re-run this executable with `KYLIN_CONFORM_CHILD=mode` plus extra env vars;
/// returns the child's stdout. Env is set on the child via the inherited
/// environment and restored afterwards (sequential runner).
static std::optional<std::string> spawn_child(
    const std::string& mode, const std::vector<std::pair<std::string, std::string>>& extra) {
    std::vector<std::string> keys = {"KYLIN_CONFORM_CHILD", "KYLIN_TEST_MODE"};
    for (const auto& kv : extra) keys.push_back(kv.first);
    std::vector<std::pair<std::string, std::optional<std::string>>> saved;
    for (const auto& k : keys) {
        saved.emplace_back(k, kylinlogger::platform::get_env(k));
    }

    kylinlogger::platform::set_env("KYLIN_CONFORM_CHILD", mode);
    kylinlogger::platform::set_env("KYLIN_TEST_MODE", "0");
    for (const auto& kv : extra) {
        kylinlogger::platform::set_env(kv.first, kv.second);
    }

    std::string cmd = "\"" + current_exe() + "\"";
#ifdef _WIN32
    FILE* pipe = _popen(cmd.c_str(), "r");
#else
    FILE* pipe = popen(cmd.c_str(), "r");
#endif
    std::string stdout_text;
    if (pipe) {
        char buf[4096];
        size_t n;
        while ((n = fread(buf, 1, sizeof buf, pipe)) > 0) stdout_text.append(buf, n);
#ifdef _WIN32
        _pclose(pipe);
#else
        pclose(pipe);
#endif
    }

    for (const auto& kv : saved) {
        if (kv.second) {
            kylinlogger::platform::set_env(kv.first, *kv.second);
        } else {
            kylinlogger::platform::unset_env(kv.first);
        }
    }
    if (stdout_text.empty() && !pipe) return std::nullopt; // spawn failure
    return stdout_text;
}

static std::vector<std::string> split_lines(const std::string& text) {
    std::vector<std::string> out;
    std::string cur;
    for (char c : text) {
        if (c == '\n') {
            out.push_back(cur);
            cur.clear();
        } else {
            cur.push_back(c);
        }
    }
    if (!cur.empty()) out.push_back(cur);
    return out;
}

// ---------------------------------------------------------------------------
// Harness
// ---------------------------------------------------------------------------

static void check(const char* name, const std::function<std::optional<std::string>()>& f) {
    try {
        auto err = f();
        if (err) {
            std::cout << "  FAIL " << name << ": " << *err << "\n";
            g_failures.push_back(std::string(name) + ": " + *err);
        } else {
            std::cout << "  PASS " << name << "\n";
        }
    } catch (const std::exception& e) {
        std::cout << "  FAIL " << name << ": exception: " << e.what() << "\n";
        g_failures.push_back(std::string(name) + ": exception: " + e.what());
    } catch (...) {
        std::cout << "  FAIL " << name << ": unknown exception\n";
        g_failures.push_back(std::string(name) + ": unknown exception");
    }
}

static kylinlogger::InitOptions file_logger_opts(const std::string& log_dir,
                                                 const std::string& dest = "file") {
    kylinlogger::InitOptions o;
    o.service = SERVICE;
    o.dest = dest;
    o.log_dir = log_dir;
    o.test_mode = false;
    return o;
}

// ---------------------------------------------------------------------------
// The suite
// ---------------------------------------------------------------------------

static int run_suite() {
    Value f = fixtures();

    // The whole suite runs against the real KylinMask engine (SC8).
    std::string km_dir = kylinlogger::platform::get_env("KYLINMASK_DIR").value_or(DEFAULT_KM_DIR);
    kylinlogger::platform::set_env("KYLINMASK_DIR", km_dir);

    // ----------------------------------------------------------------- E1
    check("E2E-ENV-1 [core]", [&]() -> std::optional<std::string> {
        const Value& c = case_of(f, "envelope", 0);
        fs::path ws = workspace();
        auto logger = kylinlogger::init(file_logger_opts(ws.string()));
        logger.info(c.at("component").as_string(), c.at("message").as_string());
        logger.flush();
        auto lines = read_all_lines(ws);
        if (auto e = assert_eq(lines.size(), size_t(1), "one envelope line")) return e;
        return assert_envelope(lines[0], c.at("expected"));
    });

    check("E2E-ENV-2 [full]", [&]() -> std::optional<std::string> {
        const Value& c = case_of(f, "envelope", 1);
        fs::path ws = workspace();
        auto logger = kylinlogger::init(file_logger_opts(ws.string()));
        Value fields = c.at("fields");
        logger.warn(c.at("component").as_string(), c.at("message").as_string(),
                    std::optional<Value>(fields));
        logger.flush();
        auto lines = read_all_lines(ws);
        if (auto e = assert_eq(lines.size(), size_t(1), "one envelope line")) return e;
        if (auto e = assert_envelope(lines[0], c.at("expected"))) return e;
        Value nested_expected = Value::object({{"region", Value::str("cn-east")},
                                               {"attempts", Value(3)}});
        if (auto e = assert_value_eq(lines[0].at("fields").at("nested"), nested_expected,
                                     "nested fields preserved")) {
            return e;
        }
        return assert_true(matches_timestamp(lines[0].at("timestamp").as_string()),
                           "timestamp pattern");
    });

    // ----------------------------------------------------------------- E2
    check("E2E-LVL-1 [core]", [&]() -> std::optional<std::string> {
        const Value& c = case_of(f, "level-gate", 0);
        fs::path ws = workspace();
        return with_env({{"KYLIN_LOG_LEVEL", std::optional<std::string>("info")}},
                        [&]() -> std::optional<std::string> {
            auto logger = kylinlogger::init(file_logger_opts(ws.string()));
            for (const Value& call : c.at("calls").as_array()) {
                logger.log(call.at("level").as_string(), call.at("component").as_string(),
                           call.at("message").as_string());
            }
            logger.flush();
            auto lines = read_all_lines(ws);
            for (const Value& call : c.at("calls").as_array()) {
                std::string msg = call.at("message").as_string();
                bool present = false;
                for (const auto& l : lines) {
                    const Value* m = l.find("message");
                    if (m && m->is_string() && m->as_string() == msg) {
                        present = true;
                        break;
                    }
                }
                bool emitted = call.at("emitted").as_bool();
                if (auto e = assert_eq(present, emitted, "emitted=" + msg)) return e;
            }
            return std::nullopt;
        });
    });

    check("E2E-LVL-2 [full]", [&]() -> std::optional<std::string> {
        const Value& c = case_of(f, "level-gate", 1);
        fs::path ws = workspace();
        kylinlogger::InitOptions o = file_logger_opts(ws.string());
        o.level = "warn";
        auto logger = kylinlogger::init(o);
        const auto& calls = c.at("calls").as_array();
        logger.debug(calls[0].at("component").as_string(), calls[0].at("message").as_string());
        logger.flush();
        if (auto e = assert_eq(read_all_lines(ws).size(), size_t(0),
                               "debug dropped under warn gate")) {
            return e;
        }
        logger.set_level("debug");
        logger.debug(calls[0].at("component").as_string(), calls[0].at("message").as_string());
        logger.trace(calls[1].at("component").as_string(), calls[1].at("message").as_string());
        logger.flush();
        auto lines = read_all_lines(ws);
        std::string m0 = calls[0].at("message").as_string();
        std::string m1 = calls[1].at("message").as_string();
        bool has_m0 = false;
        bool has_m1 = false;
        for (const auto& l : lines) {
            const Value* m = l.find("message");
            if (!m || !m->is_string()) continue;
            if (m->as_string() == m0) has_m0 = true;
            if (m->as_string() == m1) has_m1 = true;
        }
        if (!has_m0) return "debug emitted after set_level";
        if (has_m1) return "trace still dropped";
        return std::nullopt;
    });

    check("E2E-LVL-3 [full]", [&]() -> std::optional<std::string> {
        const Value& c = case_of(f, "level-gate", 2);
        std::string mapped = kylinlogger::level_gate::map_native(c.at("unknown_level").as_string());
        if (auto e = assert_eq(mapped, c.at("expect_maps_to").as_string(), "map_native")) return e;
        bool in_levels = false;
        for (const Value& lv : f.at("envelope_levels").as_array()) {
            if (lv.as_string() == mapped) {
                in_levels = true;
                break;
            }
        }
        return assert_true(in_levels, "no invented level");
    });

    // ----------------------------------------------------------------- E3
    check("E2E-TRC-1 [core]", [&]() -> std::optional<std::string> {
        fs::path ws = workspace();
        auto logger = kylinlogger::init(file_logger_opts(ws.string()));
        std::string tid(32, 'a');
        logger.with_trace(tid, nullptr, [&] { logger.info("app", "inside"); });
        logger.info("app", "outside");
        logger.flush();
        auto lines = read_all_lines(ws);
        const Value* inside = nullptr;
        const Value* outside = nullptr;
        for (const auto& l : lines) {
            const Value* m = l.find("message");
            if (!m || !m->is_string()) continue;
            if (m->as_string() == "inside") inside = &l;
            else if (m->as_string() == "outside") outside = &l;
        }
        if (!inside) return "inside line present";
        if (!outside) return "outside line present";
        if (auto e = assert_value_eq(inside->at("trace_id"), Value(tid), "inside trace_id")) return e;
        if (auto e = assert_value_eq(inside->at("span_id"), Value::null(), "inside span_id")) return e;
        if (auto e = assert_value_eq(outside->at("trace_id"), Value::null(), "outside trace_id")) return e;
        return assert_value_eq(outside->at("span_id"), Value::null(), "outside span_id");
    });

    check("E2E-TRC-2 [full]", [&]() -> std::optional<std::string> {
        fs::path ws = workspace();
        auto logger = kylinlogger::init(file_logger_opts(ws.string()));
        if (auto e = assert_eq(std::string(kylinlogger::trace_context::propagation_header()),
                               std::string("X-Trace-Id"), "single-sourced header name")) {
            return e;
        }
        std::string tid(32, 'b');
        std::string span(16, 'c');
        logger.with_trace(tid, &span, [&] { logger.info("server", "handled request"); });
        logger.flush();
        auto lines = read_all_lines(ws);
        const Value* line = nullptr;
        for (const auto& l : lines) {
            const Value* m = l.find("message");
            if (m && m->is_string() && m->as_string() == "handled request") {
                line = &l;
                break;
            }
        }
        if (!line) return "server line present";
        if (auto e = assert_value_eq(line->at("trace_id"), Value(tid), "server trace_id")) return e;
        return assert_value_eq(line->at("span_id"), Value(span), "server span_id");
    });

    check("E2E-TRC-3 [full]", [&]() -> std::optional<std::string> {
        const Value& c = case_of(f, "trace-context", 1);
        fs::path ws = workspace();
        auto logger = kylinlogger::init(file_logger_opts(ws.string()));
        std::string tid(32, 'd');
        std::string child_span = c.at("child_span_id").as_string();
        logger.with_trace(tid, nullptr, [&] {
            logger.with_trace(tid, &child_span, [&] { logger.info("app", "nested"); });
        });
        logger.flush();
        auto lines = read_all_lines(ws);
        const Value* line = nullptr;
        for (const auto& l : lines) {
            const Value* m = l.find("message");
            if (m && m->is_string() && m->as_string() == "nested") {
                line = &l;
                break;
            }
        }
        if (!line) return "nested line present";
        if (auto e = assert_value_eq(line->at("trace_id"), Value(tid), "nested trace_id")) return e;
        return assert_value_eq(line->at("span_id"), Value(child_span), "nested span_id");
    });

    // ----------------------------------------------------------------- E4
    check("E2E-DEV-1 [core]", [&]() -> std::optional<std::string> {
        fs::path ws = workspace();
        fs::path config_dir = ws / "config";
        auto probe = [&]() -> std::optional<std::string> {
            auto out = spawn_child("device_probe", {{"KYLIN_CONFIG_DIR", config_dir.string()}});
            if (!out) return std::nullopt;
            std::string marker = "DEVICE:";
            size_t idx = out->find(marker);
            if (idx == std::string::npos) return std::nullopt;
            return kylinlogger::platform::trim(out->substr(idx + marker.size()));
        };
        auto id1 = probe();
        auto id2 = probe();
        if (!id1) return "device probe output";
        if (!matches_device_id(*id1)) return "device_id pattern";
        return assert_eq(*id2, *id1, "same persisted device_id across processes");
    });

    check("E2E-DEV-2 [full]", [&]() -> std::optional<std::string> {
        fs::path ws = workspace();
        auto logger = kylinlogger::init(file_logger_opts(ws.string()));
        logger.info("app", "hello");
        logger.flush();
        auto lines = read_all_lines(ws);
        if (lines.empty()) return "line present";
        Value line = lines[0];
        if (!matches_device_id(line.at("device_id").as_string())) return "device_id pattern";
        auto host = kylinlogger::platform::get_env("COMPUTERNAME");
        if (!host) host = kylinlogger::platform::get_env("HOSTNAME");
        std::string hostname = host ? *host : "";
        // HOSTNAME is a *shell* variable that is not exported on macOS and on
        // most non-bash shells, so it resolves to "" and every string contains
        // "" — an unguarded check reports a false leak. Assert only when the
        // machine name is actually known.
        if (hostname.empty()) return std::nullopt;
        return no_raw(line.to_string(), {hostname}, "device-id");
    });

    // ----------------------------------------------------------------- E5
    check("E2E-RED-1 [core]", [&]() -> std::optional<std::string> {
        const Value& c = case_of(f, "redaction", 0);
        fs::path ws = workspace();
        auto logger = kylinlogger::init(file_logger_opts(ws.string()));
        Value fields = c.at("fields");
        logger.info(c.at("component").as_string(), c.at("message").as_string(),
                    std::optional<Value>(fields));
        logger.flush();
        auto lines = read_all_lines(ws);
        if (auto e = assert_eq(lines.size(), size_t(1), "one line")) return e;
        if (auto e = assert_envelope(lines[0], c.at("expected"))) return e;
        std::vector<std::string> forbidden;
        for (const Value& v : c.at("forbidden_raw_values").as_array()) {
            forbidden.push_back(v.as_string());
        }
        return no_raw(lines[0].to_string(), forbidden, "redaction");
    });

    check("E2E-RED-2 [core]", [&]() -> std::optional<std::string> {
        const Value& c = case_of(f, "redaction", 1);
        fs::path ws = workspace();
        auto logger = kylinlogger::init(file_logger_opts(ws.string()));
        Value fields = c.at("fields");
        logger.error(c.at("component").as_string(), c.at("message").as_string(),
                     std::optional<Value>(fields));
        logger.flush();
        std::string joined;
        for (const auto& l : read_all_lines(ws)) joined += l.to_string() + "\n";
        std::vector<std::string> forbidden;
        for (const Value& v : c.at("forbidden_raw_values").as_array()) {
            forbidden.push_back(v.as_string());
        }
        return no_raw(joined, forbidden, "no-leak");
    });

    check("E2E-RED-3 [full]", [&]() -> std::optional<std::string> {
        const Value& c = case_of(f, "redaction", 2);
        fs::path ws = workspace();
        return with_env({{"KYLINMASK_DIR", std::nullopt}, {"KYLINMASK_PROFILE", std::nullopt}},
                        [&]() -> std::optional<std::string> {
            auto logger = kylinlogger::init(file_logger_opts(ws.string()));
            Value fields = c.at("fields");
            logger.info(c.at("component").as_string(), c.at("message").as_string(),
                        std::optional<Value>(fields));
            logger.flush();
            auto lines = read_all_lines(ws);
            std::string joined;
            for (const auto& l : lines) joined += l.to_string() + "\n";
            if (auto e = no_raw(joined, {"raw-secret-xyz"}, "fail-closed")) return e;
            for (const auto& l : lines) {
                const Value* tok = l.find("fields");
                if (tok && tok->is_object()) {
                    const Value* tv = tok->find("token");
                    if (tv && tv->is_string()) {
                        if (auto e = assert_eq(tv->as_string(), std::string("***"),
                                               "fail-closed placeholder")) {
                            return e;
                        }
                    }
                }
            }
            return std::nullopt;
        });
    });

    // ----------------------------------------------------------------- E10
    check("E2E-QUE-1 [core]", [&]() -> std::optional<std::string> {
        fs::path ws = workspace();
        auto logger = kylinlogger::init(file_logger_opts(ws.string()));
        int burst = 200;
        auto t0 = std::chrono::steady_clock::now();
        for (int i = 0; i < burst; ++i) {
            logger.info("app", "burst-" + std::to_string(i));
        }
        auto elapsed_ms = std::chrono::duration_cast<std::chrono::milliseconds>(
                              std::chrono::steady_clock::now() - t0)
                              .count();
        if (elapsed_ms >= 2000) return "enqueue never blocks";
        logger.flush();
        auto stats = logger.queue_stats();
        auto lines = read_all_lines(ws);
        if (auto e = assert_eq(lines.size(),
                               static_cast<size_t>(static_cast<uint64_t>(burst) - stats.dropped),
                               "oldest dropped counted")) {
            return e;
        }
        return assert_eq(stats.dropped, stats.overflow_count, "dropped == overflow_count");
    });

    check("E2E-QUE-2 [full]", [&]() -> std::optional<std::string> {
        fs::path ws = workspace();
        auto logger = kylinlogger::init(file_logger_opts(ws.string()));
        for (int i = 0; i < 25; ++i) {
            logger.info("app", "flush-" + std::to_string(i));
        }
        logger.flush();
        return assert_eq(read_all_lines(ws).size(), size_t(25),
                         "all flushed lines reached destination");
    });

    // ----------------------------------------------------------------- E6
    check("E2E-ROT-1 [core]", [&]() -> std::optional<std::string> {
        const Value& c = case_of(f, "destinations-rotation", 0);
        fs::path ws = workspace();
        auto logger = kylinlogger::init(file_logger_opts(ws.string(), c.at("dest").as_string()));
        for (int i = 0; i < 20; ++i) {
            logger.info("app", "rot-" + std::to_string(i));
        }
        logger.flush();
        size_t keep = static_cast<size_t>(c.at("keep").as_number());
        std::vector<std::string> files;
        std::error_code ec;
        for (fs::directory_iterator it(ws, ec), end; !ec && it != end; it.increment(ec)) {
            std::string name = it->path().filename().string();
            if (is_log_file(name)) files.push_back(name);
        }
        if (files.empty()) return "daily log file created";
        if (files.size() > keep) return "keep <= " + std::to_string(keep);
        if (read_all_lines(ws).size() < 20) return "all 20 lines landed";
        return std::nullopt;
    });

    check("E2E-ROT-2 [full]", [&]() -> std::optional<std::string> {
        fs::path ws = workspace();
        fs::path custom = ws / "custom-logs";
        auto logger = kylinlogger::init(file_logger_opts(custom.string()));
        logger.info("app", "custom dir");
        logger.flush();
        std::string today = kylinlogger::envelope::iso_date_now();
        fs::path expected_file = custom / (std::string(SERVICE) + "-" + today + ".log");
        if (!fs::exists(expected_file)) return "override dir used";
        return std::nullopt;
    });

    // ----------------------------------------------------------------- E7
    check("E2E-CTN-1 [core]", [&]() -> std::optional<std::string> {
        fs::path ws = workspace();
        auto out = spawn_child("ctn_console",
                               {{"KYLIN_CONTAINER", "1"}, {"KYLIN_CTN_DIR", ws.string()}});
        if (!out) return "spawn ctn_console failed";
        std::vector<Value> envelopes;
        for (const auto& raw : split_lines(*out)) {
            std::string t = kylinlogger::platform::trim(raw);
            if (t.empty()) continue;
            try {
                Value v = kylinlogger::json::parse(t);
                const Value* m = v.find("message");
                if (m && m->is_string() && m->as_string() == "container line") {
                    envelopes.push_back(v);
                }
            } catch (...) { /* non-JSON stdout line ignored */ }
        }
        if (envelopes.empty()) return "envelope line on stdout";
        bool has_log = false;
        std::error_code ec;
        if (fs::exists(ws, ec)) {
            for (fs::directory_iterator it(ws, ec), end; !ec && it != end; it.increment(ec)) {
                if (is_log_file(it->path().filename().string())) {
                    has_log = true;
                    break;
                }
            }
        }
        if (has_log) return "no log file created in container";
        return std::nullopt;
    });

    check("E2E-CTN-2 [full]", [&]() -> std::optional<std::string> {
        fs::path ws = workspace();
        auto out = spawn_child("ctn_fallback",
                               {{"KYLIN_CONTAINER", "1"},
                                {"KYLIN_LOG_DEST", "file"},
                                {"KYLIN_CTN_DIR", ws.string()}});
        if (!out) return "spawn ctn_fallback failed";
        std::vector<Value> envelopes;
        for (const auto& raw : split_lines(*out)) {
            std::string t = kylinlogger::platform::trim(raw);
            if (t.empty()) continue;
            try {
                Value v = kylinlogger::json::parse(t);
                const Value* m = v.find("message");
                if (m && m->is_string() && m->as_string() == "fallback line") {
                    envelopes.push_back(v);
                }
            } catch (...) { /* non-JSON stdout line ignored */ }
        }
        if (envelopes.empty()) return "record not lost — console fallback";
        return std::nullopt;
    });

    // ----------------------------------------------------------------- E8
    check("E2E-TST-1 [core]", [&]() -> std::optional<std::string> {
        fs::path ws = workspace();
        std::string run_id = "tst-" + std::to_string(kylinlogger::platform::process_id());
        fs::path real_dir = ws / "real-dir";
        fs::path run_root = fs::temp_directory_path() / "kylinlogger" / run_id;
        std::error_code rm_ec;
        fs::remove_all(run_root, rm_ec);
        auto err = with_env(
            {{"KYLIN_TEST_MODE", std::optional<std::string>("1")},
             {"KYLIN_TEST_RUN_ID", std::optional<std::string>(run_id)}},
            [&]() -> std::optional<std::string> {
                kylinlogger::InitOptions o;
                o.service = SERVICE;
                o.dest = "file";
                o.log_dir = real_dir.string();
                o.test_mode = true;
                auto logger = kylinlogger::init(o);
                logger.info("app", "test mode line");
                logger.flush();
                return std::nullopt;
            });
        if (err) return err;
        if (fs::exists(real_dir)) return "real log dir untouched";
        if (!fs::exists(run_root)) return "temp run dir exists under {temp}/kylinlogger/";
        return std::nullopt;
    });

    check("E2E-TST-2 [full]", [&]() -> std::optional<std::string> {
        const Value& c = case_of(f, "test-mode", 1);
        std::string run_id = "tst-" + std::to_string(kylinlogger::platform::process_id());
        fs::path run_root = fs::temp_directory_path() / "kylinlogger" / run_id;
        std::error_code rm_ec;
        fs::remove_all(run_root, rm_ec);
        auto err = with_env(
            {{"KYLIN_TEST_MODE", std::optional<std::string>("1")},
             {"KYLIN_TEST_RUN_ID", std::optional<std::string>(run_id)}},
            [&]() -> std::optional<std::string> {
                kylinlogger::InitOptions o;
                o.service = SERVICE;
                o.dest = "file";
                o.test_mode = true;
                auto logger = kylinlogger::init(o);
                Value fields = c.at("fields");
                logger.info("app", "masked in test", std::optional<Value>(fields));
                logger.flush();
                return std::nullopt;
            });
        if (err) return err;
        std::string joined;
        for (const auto& l : read_all_lines(run_root)) joined += l.to_string() + "\n";
        return no_raw(joined, {"test-secret-1", "13800000000"}, "test-mode redaction");
    });

    // ----------------------------------------------------------------- E11
    check("E2E-BST-1 [core]", [&]() -> std::optional<std::string> {
        fs::path ws = workspace();
        auto logger = kylinlogger::init(file_logger_opts(ws.string()));
        // exactly the app's pre-existing statements — only init changed (ACR-9)
        logger.info("app", "user updated");
        Value::Object fo;
        fo["code"] = Value(500);
        logger.error("app", "boom", std::optional<Value>(Value::object(std::move(fo))));
        logger.flush();
        auto lines = read_all_lines(ws);
        if (auto e = assert_eq(lines.size(), size_t(2), "two lines")) return e;
        if (auto e = assert_eq(lines[0].at("message").as_string(), std::string("user updated"),
                               "line 0 message")) {
            return e;
        }
        if (auto e = assert_eq(lines[1].at("message").as_string(), std::string("boom"),
                               "line 1 message")) {
            return e;
        }
        if (auto e = assert_value_eq(lines[1].at("fields").at("code"), Value(500), "fields.code")) {
            return e;
        }
        for (const auto& l : lines) {
            for (const auto& fld : ENVELOPE_FIELDS) {
                if (!l.has(fld)) return "line has field " + fld;
            }
        }
        return std::nullopt;
    });

    check("E2E-BST-2 [full]", [&]() -> std::optional<std::string> {
        std::string run_id = "tst-" + std::to_string(kylinlogger::platform::process_id());
        fs::path run_root = fs::temp_directory_path() / "kylinlogger" / run_id;
        std::error_code rm_ec;
        fs::remove_all(run_root, rm_ec);
        auto err = with_env(
            {{"KYLIN_TEST_MODE", std::optional<std::string>("1")},
             {"KYLIN_TEST_RUN_ID", std::optional<std::string>(run_id)},
             {"KYLIN_LOG_LEVEL", std::nullopt},
             {"KYLIN_LOG_DEST", std::nullopt}},
            [&]() -> std::optional<std::string> {
                kylinlogger::InitOptions o;
                o.service = SERVICE;
                auto logger = kylinlogger::init(o);
                logger.info("app", "defaults work");
                logger.debug("app", "dropped at info gate");
                logger.flush();
                return std::nullopt;
            });
        if (err) return err;
        auto lines = read_all_lines(run_root);
        const Value* hit = nullptr;
        for (const auto& l : lines) {
            const Value* m = l.find("message");
            if (m && m->is_string() && m->as_string() == "defaults work") {
                hit = &l;
                break;
            }
        }
        if (!hit) return "default init logs via env-derived dest";
        if (auto e = assert_eq(hit->at("level").as_string(), std::string("INFO"),
                               "default level = info")) {
            return e;
        }
        for (const auto& l : lines) {
            const Value* m = l.find("message");
            if (m && m->is_string() && m->as_string() == "dropped at info gate") {
                return "info gate default";
            }
        }
        return std::nullopt;
    });

    check("E2E-BST-3 [full]", [&]() -> std::optional<std::string> {
        // one-way dependency: KylinLogger imports KylinMask; no reverse import.
        auto km_opt = kylinlogger::platform::get_env("KYLINMASK_DIR");
        if (!km_opt) return "KYLINMASK_DIR unset";
        fs::path root(*km_opt);
        std::vector<std::string> skip = {"target", "node_modules", ".git"};
        std::vector<std::string> exts = {".rs", ".toml", ".go", ".py", ".ts", ".js", ".json"};
        int scanned = 0;
        std::vector<fs::path> stack{root};
        while (!stack.empty() && scanned <= 300) {
            fs::path d = stack.back();
            stack.pop_back();
            std::error_code ec;
            fs::directory_iterator it(d, ec);
            fs::directory_iterator end;
            for (; !ec && it != end; it.increment(ec)) {
                std::string name = it->path().filename().string();
                if (it->is_directory()) {
                    if (std::find(skip.begin(), skip.end(), name) != skip.end()) continue;
                    stack.push_back(it->path());
                } else {
                    bool ext_ok = false;
                    for (const auto& x : exts) {
                        if (kylinlogger::platform::ends_with(name, x)) {
                            ext_ok = true;
                            break;
                        }
                    }
                    if (!ext_ok) continue;
                    std::ifstream in(it->path(), std::ios::binary);
                    std::string text((std::istreambuf_iterator<char>(in)),
                                     std::istreambuf_iterator<char>());
                    if (kylinlogger::platform::to_lower(text).find("kylinlogger") !=
                        std::string::npos) {
                        return "reverse import in " + it->path().string();
                    }
                    scanned++;
                }
            }
        }
        return assert_true(scanned > 0, "KylinMask sources scanned");
    });

    // -----------------------------------------------------------------
    std::cout << "\n";
    if (g_failures.empty()) {
        std::cout << "CPP CONFORMANCE: ALL GREEN\n";
        return 0;
    }
    std::cout << "CPP CONFORMANCE: " << g_failures.size() << " FAILED\n";
    for (const auto& m : g_failures) {
        std::cout << "  - " << m << "\n";
    }
    return 1;
}

int main(int argc, char** argv) {
    (void)argc;
    std::cout << std::unitbuf; // line-flush: a crash must not swallow diagnostics
    g_argv0 = argv[0];
    auto mode = kylinlogger::platform::get_env("KYLIN_CONFORM_CHILD");
    if (mode) {
        child_main(*mode);
        return 0;
    }
    try {
        return run_suite();
    } catch (const std::exception& e) {
        std::cout << "FATAL: " << e.what() << "\n";
        return 2;
    } catch (...) {
        std::cout << "FATAL: unknown exception\n";
        return 2;
    }
}
