// C++ wrapper smoke — thin glue over the core. Assertions are driven by the
// shared conformance fixture (KYLIN_CONF_*, injected by `scripts/build.py test`).
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <sstream>
#include <string>
#include <vector>

#include "kylinlogger.hpp"

namespace fs = std::filesystem;

static std::string env(const char *key, const std::string &fallback) {
    const char *v = std::getenv(key);
    return (v && *v) ? std::string(v) : fallback;
}

static std::vector<std::string> split(const std::string &s, char sep) {
    std::vector<std::string> out;
    std::string cur;
    for (char c : s) {
        if (c == sep) {
            if (!cur.empty()) out.push_back(cur);
            cur.clear();
        } else {
            cur.push_back(c);
        }
    }
    if (!cur.empty()) out.push_back(cur);
    return out;
}

static bool hasHex16(const std::string &line, const std::string &key) {
    const std::string needle = "\"" + key + "\":\"";
    auto i = line.find(needle);
    if (i == std::string::npos) return false;
    std::size_t start = i + needle.size();
    if (start + 16 > line.size()) return false;
    for (std::size_t k = start; k < start + 16; k++) {
        char c = line[k];
        if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'))) return false;
    }
    return true;
}

int main() {
    const std::string service = env("KYLIN_CONF_SERVICE", "cpp-conformance");
    const std::string fieldsEnv = env("KYLIN_CONF_FIELDS",
        "timestamp,level,service,trace_id,span_id,device_id,logger,message,fields");
    const std::vector<std::string> fields = split(fieldsEnv, ',');
    const std::string secret = env("KYLIN_CONF_SECRET", "s3cret-raw-value-xyz");
    const std::string denyKey = env("KYLIN_CONF_DENY_KEY", "password");
    const std::string mask = env("KYLIN_CONF_MASK", "***");

    fs::path dir = fs::temp_directory_path() /
                   ("kylinlogger-cpp-smoke-" + std::to_string(static_cast<unsigned long long>(std::rand())));
    std::error_code ec;
    fs::remove_all(dir, ec);

    auto logger = kylinlogger::Logger::init(service, "", "file", dir.string());
    {
        kylinlogger::Logger::TraceScope scope(std::string(32, 'a'), std::string(16, 'b'));
        logger.info("component", "user updated",
                    "{\"" + denyKey + "\":\"" + secret + "\",\"user_id\":42}");
    }
    auto child = logger.child("scoped");
    child.warn("scoped", "from child");
    logger.flush();

    std::string text;
    for (auto &entry : fs::recursive_directory_iterator(dir)) {
        if (entry.is_regular_file()) {
            std::ifstream in(entry.path(), std::ios::binary);
            std::stringstream ss;
            ss << in.rdbuf();
            text += ss.str();
        }
    }
    if (text.find(secret) != std::string::npos) {
        std::cerr << "RAW SECRET LEAKED in C++ wrapper output\n";
        return 1;
    }
    for (const auto &f : fields) {
        if (text.find("\"" + f + "\"") == std::string::npos) {
            std::cerr << "missing envelope field: " << f << "\n";
            return 1;
        }
    }
    if (text.find("\"service\":\"" + service + "\"") == std::string::npos) {
        std::cerr << "service mismatch\n";
        return 1;
    }
    const std::string first = text.substr(0, text.find('\n'));
    if (first.find("\"trace_id\":\"" + std::string(32, 'a') + "\"") == std::string::npos) {
        std::cerr << "trace_id not bound\n";
        return 1;
    }
    if (first.find("\"span_id\":\"" + std::string(16, 'b') + "\"") == std::string::npos) {
        std::cerr << "span_id not bound\n";
        return 1;
    }
    if (!hasHex16(first, "device_id")) {
        std::cerr << "device_id not 16-hex\n";
        return 1;
    }
    if (first.find("\"" + denyKey + "\":\"" + mask + "\"") == std::string::npos) {
        std::cerr << "deny-listed field not masked\n";
        return 1;
    }
    if (kylinlogger::Logger::propagation_header() != "X-Trace-Id") {
        std::cerr << "propagation header mismatch\n";
        return 1;
    }
    std::cout << "OK — cpp wrapper: envelope(9) + trace bind + flush + no-leak verified\n";
    fs::remove_all(dir, ec);
    return 0;
}
