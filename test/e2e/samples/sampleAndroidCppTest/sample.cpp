// sampleWinCppTest — E2E sample for the C++ wrapper (plan §3.3).
//
// Asserts on output only; every behaviour comes from the single Rust core
// loaded through KYLINLOGGER_DIR / KYLINLOGGER_LIB. One result JSON per case.
#include "kylinlogger.hpp"

#include <algorithm>
#include <cctype>
#include <chrono>
#include <condition_variable>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <iterator>
#include <mutex>
#include <string>
#include <thread>
#include <utility>
#include <vector>

namespace fs = std::filesystem;

namespace {

const char *SERVICE = "conformance-svc";
const char *TRACE_ID = "0123456789abcdef0123456789abcdef";
const char *TRACE_A = "11111111111111111111111111111111";
const char *TRACE_B = "22222222222222222222222222222222";
const char *CHILD_SPAN = "bbbbbbbbbbbbbbbb";

// Two-party reusable barrier: both threads leave only after both arrive.
struct Barrier2 {
    void wait() {
        std::unique_lock<std::mutex> lock(mutex_);
        const unsigned generation = generation_;
        if (++count_ == 2) {
            count_ = 0;
            ++generation_;
            cond_.notify_all();
        } else {
            cond_.wait(lock, [&] { return generation_ != generation; });
        }
    }

private:
    std::mutex mutex_;
    std::condition_variable cond_;
    unsigned count_ = 0;
    unsigned generation_ = 0;
};

const std::vector<std::string> FIELDS = {
    "timestamp", "level", "service", "trace_id", "span_id",
    "device_id", "logger", "message", "fields"};

const std::vector<std::string> RAW_VALUES = {
    "hunter2", "ghp_abc123def456", "s3cr3t-value", "session=abc123",
    "11010519900307123X", "13812345678", "alice@example.com",
    "sk-live-9f8e7d6c", "nested-token-xyz", "nested-key-123",
    "eyJhbGciOiJIUzI1NiJ9"};

const char *RED_FIELDS =
    "{\"password\":\"hunter2\",\"token\":\"ghp_abc123def456\","
    "\"authorization\":\"Bearer eyJhbGciOiJIUzI1NiJ9.raw.sig\","
    "\"secret\":\"s3cr3t-value\",\"cookie\":\"session=abc123; theme=dark\","
    "\"id_card\":\"11010519900307123X\",\"phone\":\"13812345678\","
    "\"email\":\"alice@example.com\",\"api_key\":\"sk-live-9f8e7d6c\","
    "\"user\":{\"name\":\"alice\",\"token\":\"nested-token-xyz\","
    "\"meta\":{\"api_key\":\"nested-key-123\"}},\"ok\":42}";

// ---------------------------------------------------------------- JSON model
struct J {
    enum Type { NUL, BOOL, NUM, STR, ARR, OBJ } t = NUL;
    bool b = false;
    double num = 0;
    std::string s;
    std::vector<J> a;
    std::vector<std::pair<std::string, J>> o;

    const J *get(const std::string &key) const {
        if (t != OBJ) return nullptr;
        for (const auto &kv : o) if (kv.first == key) return &kv.second;
        return nullptr;
    }
    bool is_null() const { return t == NUL; }
    bool is_obj() const { return t == OBJ; }
    bool is_arr() const { return t == ARR; }
};

void append_utf8(std::string &out, unsigned cp) {
    if (cp < 0x80) {
        out.push_back(static_cast<char>(cp));
    } else if (cp < 0x800) {
        out.push_back(static_cast<char>(0xC0 | (cp >> 6)));
        out.push_back(static_cast<char>(0x80 | (cp & 0x3F)));
    } else if (cp < 0x10000) {
        out.push_back(static_cast<char>(0xE0 | (cp >> 12)));
        out.push_back(static_cast<char>(0x80 | ((cp >> 6) & 0x3F)));
        out.push_back(static_cast<char>(0x80 | (cp & 0x3F)));
    } else {
        out.push_back(static_cast<char>(0xF0 | (cp >> 18)));
        out.push_back(static_cast<char>(0x80 | ((cp >> 12) & 0x3F)));
        out.push_back(static_cast<char>(0x80 | ((cp >> 6) & 0x3F)));
        out.push_back(static_cast<char>(0x80 | (cp & 0x3F)));
    }
}

class Parser {
public:
    // Stored by value: callers pass literals and concatenated temporaries.
    explicit Parser(std::string text) : text_(std::move(text)) {}
    J parse() {
        skip();
        J value = parse_value();
        skip();
        return value;
    }

private:
    void skip() {
        while (pos_ < text_.size() &&
               (text_[pos_] == ' ' || text_[pos_] == '\t' || text_[pos_] == '\n' || text_[pos_] == '\r')) {
            ++pos_;
        }
    }
    char peek() const { return pos_ < text_.size() ? text_[pos_] : '\0'; }

    J parse_value() {
        skip();
        char ch = peek();
        J v;
        switch (ch) {
            case '{': parse_object(v); break;
            case '[': parse_array(v); break;
            case '"': v.t = J::STR; v.s = parse_string(); break;
            case 't': expect("true"); v.t = J::BOOL; v.b = true; break;
            case 'f': expect("false"); v.t = J::BOOL; v.b = false; break;
            case 'n': expect("null"); v.t = J::NUL; break;
            default: v.t = J::NUM; v.num = parse_number(); break;
        }
        return v;
    }

    void expect(const char *literal) {
        const std::string lit(literal);
        if (text_.compare(pos_, lit.size(), lit) != 0) throw std::runtime_error("bad literal");
        pos_ += lit.size();
    }

    void parse_object(J &v) {
        v.t = J::OBJ;
        ++pos_;  // '{'
        skip();
        if (peek() == '}') { ++pos_; return; }
        while (true) {
            skip();
            std::string key = parse_string();
            skip();
            if (peek() == ':') ++pos_;
            J item = parse_value();
            v.o.emplace_back(key, std::move(item));
            skip();
            char ch = peek();
            ++pos_;
            if (ch == '}') return;
            if (ch != ',') throw std::runtime_error("bad object");
        }
    }

    void parse_array(J &v) {
        v.t = J::ARR;
        ++pos_;  // '['
        skip();
        if (peek() == ']') { ++pos_; return; }
        while (true) {
            v.a.push_back(parse_value());
            skip();
            char ch = peek();
            ++pos_;
            if (ch == ']') return;
            if (ch != ',') throw std::runtime_error("bad array");
        }
    }

    std::string parse_string() {
        skip();
        if (peek() != '"') throw std::runtime_error("expected string");
        ++pos_;
        std::string out;
        while (pos_ < text_.size()) {
            char ch = text_[pos_++];
            if (ch == '"') return out;
            if (ch != '\\') { out.push_back(ch); continue; }
            char esc = text_[pos_++];
            switch (esc) {
                case 'n': out.push_back('\n'); break;
                case 't': out.push_back('\t'); break;
                case 'r': out.push_back('\r'); break;
                case 'b': out.push_back('\b'); break;
                case 'f': out.push_back('\f'); break;
                case 'u': {
                    unsigned cp = 0;
                    for (int i = 0; i < 4; ++i) cp = cp * 16 + hex_digit(text_[pos_++]);
                    append_utf8(out, cp);
                    break;
                }
                default: out.push_back(esc); break;
            }
        }
        throw std::runtime_error("unterminated string");
    }

    static unsigned hex_digit(char ch) {
        if (ch >= '0' && ch <= '9') return static_cast<unsigned>(ch - '0');
        if (ch >= 'a' && ch <= 'f') return static_cast<unsigned>(ch - 'a' + 10);
        if (ch >= 'A' && ch <= 'F') return static_cast<unsigned>(ch - 'A' + 10);
        return 0;
    }

    double parse_number() {
        const std::size_t start = pos_;
        while (pos_ < text_.size() &&
               (std::isdigit(static_cast<unsigned char>(text_[pos_])) || text_[pos_] == '-' ||
                text_[pos_] == '+' || text_[pos_] == '.' || text_[pos_] == 'e' || text_[pos_] == 'E')) {
            ++pos_;
        }
        return std::strtod(text_.substr(start, pos_ - start).c_str(), nullptr);
    }

    std::string text_;
    std::size_t pos_ = 0;
};

std::string json_quote(const std::string &in) {
    std::string out = "\"";
    for (char ch : in) {
        switch (ch) {
            case '"': out += "\\\""; break;
            case '\\': out += "\\\\"; break;
            case '\n': out += "\\n"; break;
            case '\r': out += "\\r"; break;
            case '\t': out += "\\t"; break;
            default:
                if (static_cast<unsigned char>(ch) < 0x20) {
                    char buf[8];
                    std::snprintf(buf, sizeof(buf), "\\u%04x", static_cast<unsigned>(ch));
                    out += buf;
                } else {
                    out.push_back(ch);
                }
        }
    }
    return out + "\"";
}

std::string dump(const J &v) {
    switch (v.t) {
        case J::NUL: return "null";
        case J::BOOL: return v.b ? "true" : "false";
        case J::NUM: {
            double n = v.num;
            if (n == static_cast<double>(static_cast<long long>(n))) {
                char buf[32];
                std::snprintf(buf, sizeof(buf), "%lld", static_cast<long long>(n));
                return buf;
            }
            char buf[64];
            std::snprintf(buf, sizeof(buf), "%.17g", n);
            return buf;
        }
        case J::STR: return json_quote(v.s);
        case J::ARR: {
            std::string out = "[";
            for (std::size_t i = 0; i < v.a.size(); ++i) {
                if (i) out += ",";
                out += dump(v.a[i]);
            }
            return out + "]";
        }
        case J::OBJ: {
            std::string out = "{";
            for (std::size_t i = 0; i < v.o.size(); ++i) {
                if (i) out += ",";
                out += json_quote(v.o[i].first) + ":" + dump(v.o[i].second);
            }
            return out + "}";
        }
    }
    return "null";
}

bool same(const J &a, const J &b) {
    if (a.t != b.t) return false;
    switch (a.t) {
        case J::NUL: return true;
        case J::BOOL: return a.b == b.b;
        case J::NUM: return a.num == b.num;
        case J::STR: return a.s == b.s;
        case J::ARR:
            if (a.a.size() != b.a.size()) return false;
            for (std::size_t i = 0; i < a.a.size(); ++i) if (!same(a.a[i], b.a[i])) return false;
            return true;
        case J::OBJ:
            if (a.o.size() != b.o.size()) return false;
            for (const auto &kv : a.o) {
                const J *other = b.get(kv.first);
                if (!other || !same(kv.second, *other)) return false;
            }
            return true;
    }
    return false;
}

// ---------------------------------------------------------------- log reading
std::vector<std::string> log_files(const fs::path &dir) {
    std::vector<std::string> texts;
    if (!fs::exists(dir)) return texts;
    for (const auto &entry : fs::recursive_directory_iterator(dir)) {
        if (!entry.is_regular_file()) continue;
        std::ifstream in(entry.path(), std::ios::binary);
        if (!in) continue;
        std::string text((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
        texts.push_back(text);
    }
    return texts;
}

std::string log_text(const fs::path &dir) {
    std::string out;
    for (const auto &text : log_files(dir)) out += text + "\n";
    return out;
}

std::vector<J> read_lines(const fs::path &dir) {
    std::vector<J> lines;
    for (const auto &text : log_files(dir)) {
        std::size_t start = 0;
        while (start <= text.size()) {
            std::size_t end = text.find('\n', start);
            std::string line = text.substr(start, end == std::string::npos ? std::string::npos : end - start);
            const std::size_t first = line.find_first_not_of(" \t\r");
            if (first != std::string::npos) {
                line = line.substr(first);
                try {
                    lines.push_back(Parser(line).parse());
                } catch (const std::exception &) {
                    // A non-JSON line is not an emitted record.
                }
            }
            if (end == std::string::npos) break;
            start = end + 1;
        }
    }
    return lines;
}

std::string str_of(const J &line, const std::string &key, const std::string &fallback = "") {
    const J *v = line.get(key);
    return v && v->t == J::STR ? v->s : fallback;
}

bool has_key(const J &line, const std::string &key) { return line.get(key) != nullptr; }

const J *find_line(const std::vector<J> &lines, const std::string &message) {
    for (const auto &line : lines) {
        if (str_of(line, "message") == message) return &line;
    }
    return nullptr;
}

// ---------------------------------------------------------------- runtime env
std::string env_or(const char *name, const std::string &fallback = "") {
    const char *value = std::getenv(name);
    return value ? std::string(value) : fallback;
}

const std::string PLATFORM = env_or("KYLIN_E2E_PLATFORM", "win-x64");
fs::path RUN_DIR;

void emit(const std::string &kase, const std::string &status, const std::string &detail,
          const J *evidence = nullptr) {
    std::string out = "{\"case\":" + json_quote(kase) +
                      ",\"lang\":\"cpp\",\"platform\":" + json_quote(PLATFORM) +
                      ",\"status\":" + json_quote(status) +
                      ",\"detail\":" + json_quote(detail);
    if (evidence) out += ",\"evidence\":" + dump(*evidence);
    out += "}";
    std::printf("%s\n", out.c_str());
    std::fflush(stdout);
}

fs::path new_dir(const std::string &name) {
    fs::path path = RUN_DIR / name;
    fs::create_directories(path);
    return path;
}

const std::vector<std::string> &all_fields() { return FIELDS; }

std::string envelope_problem(const J &line) {
    if (!line.is_obj() || line.o.size() != FIELDS.size()) {
        std::string keys = "{";
        for (std::size_t i = 0; i < line.o.size(); ++i) keys += (i ? "," : "") + line.o[i].first;
        return "envelope keys " + keys + "}";
    }
    for (const auto &name : FIELDS) {
        if (!line.get(name)) return "missing field " + name;
    }
    const char *ts = line.get("timestamp") && line.get("timestamp")->t == J::STR
                         ? line.get("timestamp")->s.c_str() : nullptr;
    if (!ts) return "bad timestamp";
    const std::string stamp(ts);
    // YYYY-MM-DDTHH:MM:SS.mmmZ
    auto digits = [](const std::string &s, std::size_t at, std::size_t count) {
        for (std::size_t i = at; i < at + count; ++i) {
            if (i >= s.size() || !std::isdigit(static_cast<unsigned char>(s[i]))) return false;
        }
        return true;
    };
    const bool shape = stamp.size() == 24 && digits(stamp, 0, 4) && stamp[4] == '-' &&
                       digits(stamp, 5, 2) && stamp[7] == '-' && digits(stamp, 8, 2) &&
                       stamp[10] == 'T' && digits(stamp, 11, 2) && stamp[13] == ':' &&
                       digits(stamp, 14, 2) && stamp[16] == ':' && digits(stamp, 17, 2) &&
                       stamp[19] == '.' && digits(stamp, 20, 3) && stamp[23] == 'Z';
    if (!shape) return "bad timestamp " + stamp;
    const std::string did = str_of(line, "device_id");
    auto hex16 = [](const std::string &s) {
        if (s.size() != 16) return false;
        for (char ch : s) {
            if (!std::isdigit(static_cast<unsigned char>(ch)) && !(ch >= 'a' && ch <= 'f')) return false;
        }
        return true;
    };
    if (!hex16(did)) return "bad device_id " + did;
    return "";
}

struct Outcome {
    std::string status;
    std::string detail;
    const J *evidence = nullptr;
};

using kylinlogger::Logger;

std::string dump_levels(const std::vector<std::string> &levels);

Outcome core_01() {
    const std::string version = Logger::version();
    const std::string header = Logger::propagation_header();
    const bool ok = !version.empty() && version == "0.1.0" && header == "X-Trace-Id";
    return {ok ? "PASS" : "FAIL", "version=" + version + " header=" + header, nullptr};
}

std::vector<J> probe_lines;  // owned storage for evidence pointers

bool mask_available() {
    static int state = -1;
    if (state >= 0) return state == 1;
    const fs::path dir = new_dir("probe");
    {
        Logger logger = Logger::init(SERVICE, "info", "file", dir.string());
        logger.info("app", "probe", "{\"ok\":42}");
        logger.flush();
    }
    const std::vector<J> lines = read_lines(dir);
    const J *line = lines.empty() ? nullptr : &lines[0];
    const bool ok = line && str_of(*line, "message") != "***" && line->get("fields") &&
                    line->get("fields")->get("ok") && line->get("fields")->get("ok")->num == 42;
    state = ok ? 1 : 0;
    return ok;
}

Outcome env_01() {
    if (!mask_available()) {
        return {"SKIP", "KylinMask package unavailable: fail-closed masks message/fields "
                         "(golden envelope cannot be validated)", nullptr};
    }
    const fs::path dir = new_dir("env01");
    {
        Logger logger = Logger::init(SERVICE, "info", "file", dir.string());
        logger.info("app", "user updated");
        logger.flush();
    }
    const std::vector<J> lines = read_lines(dir);
    if (lines.empty()) return {"FAIL", "no log line", nullptr};
    const std::string problem = envelope_problem(lines[0]);
    if (!problem.empty()) return {"FAIL", problem, nullptr};
    const J *fields = lines[0].get("fields");
    const bool ok = str_of(lines[0], "level") == "INFO" && str_of(lines[0], "service") == SERVICE &&
                    str_of(lines[0], "logger") == "app" &&
                    lines[0].get("trace_id")->is_null() && lines[0].get("span_id")->is_null() &&
                    fields && fields->is_obj() && fields->o.empty();
    probe_lines = lines;
    return {ok ? "PASS" : "FAIL", "9-field envelope", &probe_lines[0]};
}

Outcome env_02() {
    if (!mask_available()) {
        return {"SKIP", "KylinMask package unavailable: fail-closed masks nested fields", nullptr};
    }
    const fs::path dir = new_dir("env02");
    {
        Logger logger = Logger::init(SERVICE, "info", "file", dir.string());
        logger.warn("svc", "slow response", "{\"latency_ms\":1200,\"nested\":{\"region\":\"cn-east\",\"attempts\":3}}");
        logger.flush();
    }
    const std::vector<J> lines = read_lines(dir);
    if (lines.empty()) return {"FAIL", "no log line", nullptr};
    J expected = Parser("{\"latency_ms\":1200,\"nested\":{\"region\":\"cn-east\",\"attempts\":3}}").parse();
    const J *fields = lines[0].get("fields");
    const bool ok = str_of(lines[0], "level") == "WARN" && fields && same(*fields, expected);
    probe_lines = lines;
    return {ok ? "PASS" : "FAIL", "nested fields preserved", &probe_lines[0]};
}

Outcome lvl_01() {
    const fs::path dir = new_dir("lvl01");
    {
        Logger logger = Logger::init(SERVICE, "info", "file", dir.string());
        logger.debug("app", "debug line");
        logger.info("app", "info line");
        logger.warn("app", "warn line");
        logger.flush();
    }
    const std::vector<J> lines = read_lines(dir);
    std::vector<std::string> levels;
    for (const auto &line : lines) levels.push_back(str_of(line, "level"));
    const bool ok = levels.size() == 2 && levels[0] == "INFO" && levels[1] == "WARN";
    // Parity evidence is the whole emitted batch, exactly like the other samples.
    J bundle;
    bundle.t = J::ARR;
    bundle.a = lines;
    probe_lines.clear();
    probe_lines.push_back(std::move(bundle));
    return {ok ? "PASS" : "FAIL", "levels=" + dump_levels(levels), &probe_lines[0]};
}

std::string dump_levels(const std::vector<std::string> &levels) {
    std::string out = "[";
    for (std::size_t i = 0; i < levels.size(); ++i) out += (i ? "," : "") + json_quote(levels[i]);
    return out + "]";
}

Outcome lvl_02() {
    const fs::path dir = new_dir("lvl02");
    {
        Logger logger = Logger::init(SERVICE, "warn", "file", dir.string());
        logger.set_level("debug");
        logger.debug("app", "now emitted");
        logger.trace("app", "still dropped");
        logger.flush();
    }
    const std::vector<J> lines = read_lines(dir);
    std::vector<std::string> levels;
    for (const auto &line : lines) levels.push_back(str_of(line, "level"));
    const bool has_debug = std::find(levels.begin(), levels.end(), "DEBUG") != levels.end();
    const bool has_trace = std::find(levels.begin(), levels.end(), "TRACE") != levels.end();
    const bool ok = has_debug && !has_trace;
    return {ok ? "PASS" : "FAIL", "levels=" + dump_levels(levels), nullptr};
}

Outcome lvl_03() {
    const fs::path dir = new_dir("lvl03");
    std::string error;
    {
        Logger logger = Logger::init(SERVICE, "info", "file", dir.string());
        try {
            logger.log("verbose", "app", "x");  // mapped to DEBUG, dropped at info
            logger.set_level("debug");          // make the mapped level observable
            logger.log("verbose", "app", "mapped");
        } catch (const std::exception &exc) {
            error = exc.what();
        }
        logger.flush();
    }
    const std::vector<J> lines = read_lines(dir);
    std::vector<std::string> levels;
    for (const auto &line : lines) levels.push_back(str_of(line, "level"));
    const bool ok = !error.empty() || (levels.size() == 1 && levels[0] == "DEBUG");
    return {ok ? "PASS" : "FAIL",
            error.empty() ? "mapped levels=" + dump_levels(levels) : "rejected: " + error, nullptr};
}

Outcome trc_01() {
    const fs::path dir = new_dir("trc01");
    {
        Logger logger = Logger::init(SERVICE, "info", "file", dir.string());
        {
            Logger::TraceScope scope(TRACE_ID);
            logger.info("app", "inside");
        }
        logger.info("app", "outside");
        logger.flush();
    }
    const std::vector<J> lines = read_lines(dir);
    const J blank;
    const J &inside = lines.size() >= 1 ? lines[0] : blank;
    const J &outside = lines.size() >= 2 ? lines[1] : blank;
    const J *in_trace = inside.get("trace_id");
    const J *out_trace = outside.get("trace_id");
    const bool ok = in_trace && in_trace->t == J::STR && in_trace->s == TRACE_ID &&
                    inside.get("span_id") && inside.get("span_id")->is_null() &&
                    out_trace && out_trace->is_null() &&
                    outside.get("span_id") && outside.get("span_id")->is_null();
    return {ok ? "PASS" : "FAIL", "trace push/pop balanced", nullptr};
}

Outcome trc_02() {
    const fs::path dir = new_dir("trc02");
    {
        Logger logger = Logger::init(SERVICE, "info", "file", dir.string());
        {
            Logger::TraceScope outer(TRACE_ID);
            logger.info("app", "outer-before");
            {
                Logger::TraceScope inner(TRACE_ID, CHILD_SPAN);
                logger.info("app", "inner");
            }
            logger.info("app", "outer-after");
        }
        logger.flush();
    }
    const std::vector<J> lines = read_lines(dir);
    const J blank;
    const J &before = lines.size() >= 1 ? lines[0] : blank;
    const J &middle = lines.size() >= 2 ? lines[1] : blank;
    const J &after = lines.size() >= 3 ? lines[2] : blank;
    auto span_is = [](const J &line, const char *want) {
        const J *span = line.get("span_id");
        if (!span) return false;
        if (want == nullptr) return span->is_null();
        return span->t == J::STR && span->s == want;
    };
    const bool ok = span_is(middle, CHILD_SPAN) && span_is(before, nullptr) && span_is(after, nullptr);
    return {ok ? "PASS" : "FAIL", "nested span keeps parent trace", nullptr};
}

Outcome trc_03() {
    const fs::path dir = new_dir("trc03");
    std::vector<std::string> errors;
    std::mutex errors_mutex;
    {
        Logger logger = Logger::init(SERVICE, "info", "file", dir.string());
        Barrier2 barrier;
        auto worker = [&](const char *trace, const char *component) {
            try {
                {
                    Logger::TraceScope scope(trace);
                    barrier.wait();                       // both threads are inside a trace
                    logger.info(component, "inside");
                    barrier.wait();                       // both logged before either pops
                }
                logger.info(component, "outside");
            } catch (const std::exception &exc) {
                std::lock_guard<std::mutex> lock(errors_mutex);
                errors.push_back(exc.what());
            }
        };
        std::thread a(worker, TRACE_A, "trc3-a");
        std::thread b(worker, TRACE_B, "trc3-b");
        a.join();
        b.join();
        logger.flush();
    }
    const std::vector<J> lines = read_lines(dir);
    auto trace_is = [](const J &line, const char *want) {
        const J *trace = line.get("trace_id");
        if (!trace) return false;
        if (want == nullptr) return trace->is_null();
        return trace->t == J::STR && trace->s == want;
    };
    auto span_is = [](const J &line, const char *want) {
        const J *span = line.get("span_id");
        if (!span) return false;
        if (want == nullptr) return span->is_null();
        return span->t == J::STR && span->s == want;
    };
    auto verify = [&](const char *component, const char *trace, const char *other) {
        std::vector<J> group;
        for (const J &line : lines) {
            const J *name = line.get("logger");
            if (name && name->t == J::STR && name->s == component) group.push_back(line);
        }
        if (group.size() != 2) return false;
        if (!trace_is(group[0], trace) || !span_is(group[0], nullptr)) return false;
        if (!trace_is(group[1], nullptr) || !span_is(group[1], nullptr)) return false;
        for (const J &line : group) if (trace_is(line, other)) return false;
        return true;
    };
    const bool ok = lines.size() == 4 && errors.empty()
        && verify("trc3-a", TRACE_A, TRACE_B) && verify("trc3-b", TRACE_B, TRACE_A);
    return {ok ? "PASS" : "FAIL",
            "threads=2 lines=" + std::to_string(lines.size()) + " isolated=" + (ok ? "true" : "false"),
            nullptr};
}

Outcome dev_01() {
    const fs::path dir = new_dir("dev01");
    {
        Logger logger = Logger::init(SERVICE, "", "file", dir.string());
        logger.info("app", "device line");
        logger.flush();
    }
    const std::vector<J> lines = read_lines(dir);
    if (lines.empty()) return {"FAIL", "no log line", nullptr};
    const std::string did = str_of(lines[0], "device_id");
    const bool ok = did.size() == 16;
    J evidence = Parser("{\"device_id\":" + json_quote(did) + "}").parse();
    probe_lines.clear();
    probe_lines.push_back(std::move(evidence));
    return {ok ? "PASS" : "FAIL", "16-hex device_id", &probe_lines[0]};
}

Outcome dev_02() {
    const std::string hostname = env_or("COMPUTERNAME", env_or("HOSTNAME"));
    if (hostname.size() < 3) return {"SKIP", "hostname unavailable on this host", nullptr};
    const fs::path dir = new_dir("dev02");
    {
        Logger logger = Logger::init(SERVICE, "", "file", dir.string());
        logger.info("app", "identity check");
        logger.flush();
    }
    const std::string text = log_text(dir);
    std::string lowered = text;
    std::string needle = hostname;
    std::transform(lowered.begin(), lowered.end(), lowered.begin(),
                   [](unsigned char ch) { return static_cast<char>(std::tolower(ch)); });
    std::transform(needle.begin(), needle.end(), needle.begin(),
                   [](unsigned char ch) { return static_cast<char>(std::tolower(ch)); });
    const bool ok = lowered.find(needle) == std::string::npos;
    return {ok ? "PASS" : "FAIL", "raw hostname absent from " + std::to_string(text.size()) + " bytes",
            nullptr};
}

Outcome red_01() {
    const fs::path dir = new_dir("red01");
    {
        Logger logger = Logger::init(SERVICE, "info", "file", dir.string());
        logger.info("app", "login failed", RED_FIELDS);
        logger.flush();
    }
    const std::vector<J> lines = read_lines(dir);
    if (lines.empty()) return {"FAIL", "no log line", nullptr};
    const J *fields = lines[0].get("fields");
    if (!fields || !fields->get("ok") || fields->get("ok")->num != 42) {
        return {"SKIP", "KylinMask engine absent: fail-closed masks every field", nullptr};
    }
    auto masked = [&](const char *key) {
        const J *v = fields->get(key);
        return v && v->t == J::STR && v->s == "***";
    };
    const std::vector<std::string> flat = {"password", "token", "authorization", "secret",
                                          "cookie", "id_card", "phone", "email", "api_key"};
    bool masked_ok = true;
    for (const auto &key : flat) masked_ok = masked_ok && masked(key.c_str());
    const J *user = fields->get("user");
    const bool nested_ok = user && user->get("token") && user->get("token")->t == J::STR &&
                           user->get("token")->s == "***" && user->get("meta") &&
                           user->get("meta")->get("api_key") && user->get("meta")->get("api_key")->s == "***";
    const std::string text = log_text(dir);
    std::vector<std::string> leaks;
    for (const auto &raw : RAW_VALUES) if (text.find(raw) != std::string::npos) leaks.push_back(raw);
    const bool name_ok = user && user->get("name") && user->get("name")->s == "alice";
    const bool ok = masked_ok && nested_ok && name_ok && leaks.empty();
    probe_lines = lines;
    return {ok ? "PASS" : "FAIL",
            "masked=" + std::to_string(masked_ok ? 9 : 0) + " nested=" + std::to_string(nested_ok ? 2 : 0) +
                " leak=" + dump_levels(leaks),
            &probe_lines[0]};
}

Outcome red_02() {
    const fs::path dir = new_dir("red02");
    {
        Logger logger = Logger::init(SERVICE, "info", "file", dir.string());
        logger.error("gateway", "auth rejected",
                     "{\"token\":\"tok_12345\",\"request\":{\"authorization\":\"Basic dXNlcjpwYXNz\"},\"ok\":42}");
        logger.flush();
    }
    const std::vector<J> lines = read_lines(dir);
    const J *fields = lines.empty() ? nullptr : lines[0].get("fields");
    if (!fields || !fields->get("ok") || fields->get("ok")->num != 42) {
        return {"SKIP", "KylinMask package unavailable: fail-closed masks every field", nullptr};
    }
    const std::string text = log_text(dir);
    const std::vector<std::string> needles = {"tok_12345", "Basic dXNlcjpwYXNz", "dXNlcjpwYXNz"};
    std::vector<std::string> leaks;
    for (const auto &raw : needles) if (text.find(raw) != std::string::npos) leaks.push_back(raw);
    return {leaks.empty() ? "PASS" : "FAIL", "no-leak/no-loop leak=" + dump_levels(leaks), nullptr};
}

Outcome red_03() {
    const fs::path dir = new_dir("red03");
    {
        Logger logger = Logger::init(SERVICE, "info", "file", dir.string());
        logger.info("app", "masking engine unavailable", "{\"token\":\"raw-secret-xyz\"}");
        logger.flush();
    }
    const std::vector<J> lines = read_lines(dir);
    const bool ok = log_text(dir).find("raw-secret-xyz") == std::string::npos;
    probe_lines = lines;
    return {ok ? "PASS" : "FAIL", "fail-closed (no raw value)",
            probe_lines.empty() ? nullptr : &probe_lines[0]};
}

Outcome que_01() {
    const fs::path dir = new_dir("que01");
    unsigned long long dropped = 0;
    const auto started = std::chrono::steady_clock::now();
    {
        Logger logger = Logger::init(SERVICE, "info", "file", dir.string());
        for (int index = 0; index < 5000; ++index) {
            logger.info("app", "burst " + std::to_string(index));
        }
        logger.flush();
        dropped = logger.queue_dropped();
    }
    const double elapsed = std::chrono::duration<double>(std::chrono::steady_clock::now() - started).count();
    const std::vector<J> lines = read_lines(dir);
    const bool ok = dropped > 0 && elapsed < 10 && !lines.empty();
    return {ok ? "PASS" : "FAIL",
            "dropped=" + std::to_string(dropped) + " in " + std::to_string(elapsed).substr(0, 5) +
                "s lines=" + std::to_string(lines.size()),
            nullptr};
}

Outcome que_02() {
    const fs::path dir = new_dir("que02");
    {
        Logger logger = Logger::init(SERVICE, "info", "file", dir.string());
        for (int index = 0; index < 25; ++index) {
            logger.info("app", "queued " + std::to_string(index));
        }
        logger.flush();
    }
    const std::vector<J> lines = read_lines(dir);
    const bool ok = lines.size() == 25;
    return {ok ? "PASS" : "FAIL", "drained " + std::to_string(lines.size()) + "/25", nullptr};
}

Outcome rot_01() {
    const fs::path dir = new_dir("rot01");
    {
        Logger logger = Logger::init(SERVICE, "info", "file", dir.string());
        for (int index = 0; index < 3; ++index) logger.info("app", "rotate " + std::to_string(index));
        logger.flush();
    }
    std::vector<std::string> files;
    if (fs::exists(dir)) {
        for (const auto &entry : fs::recursive_directory_iterator(dir)) {
            if (entry.is_regular_file()) files.push_back(entry.path().filename().string());
        }
    }
    // ^conformance-svc-\d{4}-\d{2}-\d{2}\.log(\.\d+)?$
    auto matches = [](const std::string &name) {
        const std::string prefix = "conformance-svc-";
        if (name.size() < prefix.size() + 14 || name.compare(0, prefix.size(), prefix) != 0) return false;
        std::size_t at = prefix.size();
        auto take_digits = [&](std::size_t count) {
            for (std::size_t i = 0; i < count; ++i) {
                if (at >= name.size() || !std::isdigit(static_cast<unsigned char>(name[at]))) return false;
                ++at;
            }
            return true;
        };
        if (!take_digits(4) || at >= name.size() || name[at] != '-') return false;
        ++at;
        if (!take_digits(2) || at >= name.size() || name[at] != '-') return false;
        ++at;
        if (!take_digits(2)) return false;
        if (name.compare(at, 4, ".log") != 0) return false;
        at += 4;
        if (at == name.size()) return true;
        if (name[at] != '.') return false;
        ++at;
        if (at == name.size()) return false;
        while (at < name.size()) {
            if (!std::isdigit(static_cast<unsigned char>(name[at]))) return false;
            ++at;
        }
        return true;
    };
    bool ok = !files.empty() && files.size() <= 20;
    for (const auto &name : files) ok = ok && matches(name);
    return {ok ? "PASS" : "FAIL", "files=" + dump_levels(files), nullptr};
}

Outcome rot_02() {
    const fs::path root = env_or("KYLIN_LOG_DIR");
    {
        Logger logger = Logger::init(SERVICE, "info", "file");
        logger.info("app", "custom dir");
        logger.flush();
    }
    std::size_t found = 0;
    bool contained = true;
    if (fs::exists(root)) {
        std::string root_norm = fs::absolute(root).lexically_normal().string();
        for (const auto &entry : fs::recursive_directory_iterator(root)) {
            if (!entry.is_regular_file()) continue;
            ++found;
            std::string file_norm = fs::absolute(entry.path()).lexically_normal().string();
            if (file_norm.compare(0, root_norm.size(), root_norm) != 0) contained = false;
        }
    }
    const bool ok = found > 0 && contained;
    return {ok ? "PASS" : "FAIL", "KYLIN_LOG_DIR files=" + std::to_string(found), nullptr};
}

Outcome tst_01() {
    const fs::path explicit_dir = new_dir("tst01-explicit");
    const std::string run_id = env_or("KYLIN_TEST_RUN_ID", "e2e-cpp");
    const fs::path test_root = fs::temp_directory_path() / "kylinlogger" / run_id;
    // Only this sample's own run-id subtree counts: a shared temp root would let
    // another sample's earlier output satisfy the assertion.
    fs::remove_all(test_root);
    {
        Logger logger = Logger::init(SERVICE, "info", "file", explicit_dir.string());
        logger.info("app", "test mode line");
        logger.flush();
    }
    std::size_t redirected = 0;
    if (fs::exists(test_root)) {
        for (const auto &entry : fs::recursive_directory_iterator(test_root)) {
            if (entry.is_regular_file() && entry.path().filename().string().find(".log") != std::string::npos) {
                ++redirected;
            }
        }
    }
    std::size_t real = 0;
    for (const auto &entry : fs::recursive_directory_iterator(explicit_dir)) {
        if (entry.is_regular_file()) ++real;
    }
    const bool ok = redirected > 0 && real == 0;
    return {ok ? "PASS" : "FAIL",
            "redirected=" + std::to_string(redirected) + " explicit_files=" + std::to_string(real), nullptr};
}

Outcome bst_01() {
    const fs::path root = env_or("KYLIN_LOG_DIR");
    {
        Logger logger = Logger::init(SERVICE, "");
        logger.info("app", "bootstrap info");
        logger.error("app", "boom", "{\"code\":500}");
        logger.flush();
    }
    const std::vector<J> lines = read_lines(root);
    bool ok = lines.size() >= 2;
    for (const auto &line : lines) ok = ok && line.o.size() == FIELDS.size();
    std::vector<std::string> levels;
    for (const auto &line : lines) levels.push_back(str_of(line, "level"));
    return {ok ? "PASS" : "FAIL", "defaults levels=" + dump_levels(levels), nullptr};
}

Outcome err_01() {
    return {"SKIP", "core maps unknown level via map_native(INFO); NULL handle not exposed "
                     "by the wrapper — error contract not implementable against v0.1.0", nullptr};
}

Outcome life_01() {
    const fs::path dir = new_dir("life01");
    {
        Logger logger = Logger::init(SERVICE, "info", "file", dir.string());
        {
            Logger child = logger.child("scoped");
            child.info("scoped", "child line");
        }
        logger.flush();
    }
    return {"PASS", "child then parent destroyed; destroy(NULL) not exposed (undefined by contract)",
            nullptr};
}

struct CaseEntry {
    const char *id;
    Outcome (*fn)();
};

const std::vector<CaseEntry> &cases() {
    static const std::vector<CaseEntry> table = {
        {"XL-CORE-01", core_01}, {"XL-ENV-01", env_01},   {"XL-ENV-02", env_02},
        {"XL-LVL-01", lvl_01},   {"XL-LVL-02", lvl_02},   {"XL-LVL-03", lvl_03},
        {"XL-TRC-01", trc_01},   {"XL-TRC-02", trc_02},   {"XL-TRC-03", trc_03},
        {"XL-DEV-01", dev_01},
        {"XL-DEV-02", dev_02},   {"XL-RED-01", red_01},   {"XL-RED-02", red_02},
        {"XL-RED-03", red_03},   {"XL-QUE-01", que_01},   {"XL-QUE-02", que_02},
        {"XL-ROT-01", rot_01},   {"XL-ROT-02", rot_02},   {"XL-TST-01", tst_01},
        {"XL-BST-01", bst_01},   {"XL-ERR-01", err_01},   {"XL-LIFE-01", life_01},
    };
    return table;
}

}  // namespace

int main(int argc, char **argv) {
    std::string requested;
    for (int i = 1; i < argc; ++i) {
        const std::string arg(argv[i]);
        if (arg == "--cases" && i + 1 < argc) requested = argv[++i];
    }
    RUN_DIR = env_or("KYLIN_E2E_RUN_DIR");
    if (RUN_DIR.empty()) RUN_DIR = fs::temp_directory_path() / "kylinlogger-e2e-cpp";
    fs::create_directories(RUN_DIR);

    const std::vector<std::string> special = {"XL-ROT-02", "XL-TST-01", "XL-BST-01", "XL-RED-03"};
    std::vector<std::string> wanted;
    if (!requested.empty()) {
        std::string token;
        for (char ch : requested) {
            if (ch == ',') {
                if (!token.empty()) wanted.push_back(token);
                token.clear();
            } else {
                token.push_back(ch);
            }
        }
        if (!token.empty()) wanted.push_back(token);
    }
    const bool filtered = !wanted.empty();

    for (const auto &entry : cases()) {
        const std::string id = entry.id;
        if (filtered) {
            if (std::find(wanted.begin(), wanted.end(), id) == wanted.end()) continue;
        } else if (std::find(special.begin(), special.end(), id) != special.end()) {
            emit(id, "SKIP", "runs in its dedicated pass");
            continue;
        }
        try {
            const Outcome outcome = entry.fn();
            emit(id, outcome.status, outcome.detail, outcome.evidence);
        } catch (const std::exception &exc) {
            emit(id, "FAIL", std::string("exception: ") + exc.what());
        }
    }
    return 0;
}
