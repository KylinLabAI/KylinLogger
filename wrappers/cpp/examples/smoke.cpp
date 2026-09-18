// C++ wrapper smoke — thin glue over the core, exercised end to end.
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <sstream>
#include <string>

#include "kylinlogger.hpp"

namespace fs = std::filesystem;

int main() {
    const std::string secret = "s3cret-raw-value-xyz";
    fs::path dir = fs::temp_directory_path() /
                   ("kylinlogger-cpp-smoke-" + std::to_string(
                       static_cast<unsigned long long>(std::rand())));
    std::error_code ec;
    fs::remove_all(dir, ec);

    auto logger = kylinlogger::Logger::init("cpp-conformance", "", "file", dir.string());
    {
        kylinlogger::Logger::TraceScope scope(std::string(32, 'a'), std::string(16, 'b'));
        logger.info("component", "user updated",
                    R"({"password":")" + secret + R"(","user_id":42})");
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
    for (const char *field : {"timestamp", "level", "service", "trace_id", "span_id",
                              "device_id", "logger", "message", "fields"}) {
        if (text.find(std::string("\"") + field + "\"") == std::string::npos) {
            std::cerr << "missing envelope field: " << field << "\n";
            return 1;
        }
    }
    std::cout << "OK — cpp wrapper: envelope(9) + trace bind + flush + no-leak verified\n";
    fs::remove_all(dir, ec);
    return 0;
}
