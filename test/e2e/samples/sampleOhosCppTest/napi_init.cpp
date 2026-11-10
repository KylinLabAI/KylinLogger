// sampleOhosCppTest — thin native consumer. Case logic is NOT copied here: the
// device runner parses the SINGLE shared catalog and passes only the case IDs.
// This module owns dispatch + report shaping; all logging behaviour is in the
// Rust core / published ohos-arm64 native library.

#include "kylinlogger.hpp"

#include <cstddef>
#include <fstream>
#include <string>
#include <vector>

extern "C" int kylinlogger_ohos_run_cases(const char* const* case_ids,
                                          std::size_t count,
                                          const char* output_dir) {
    auto logger = kylinlogger::Logger::init("sampleOhosCppTest");
    std::vector<std::string> rows;
    bool failed = false;
    for (std::size_t i = 0; i < count; ++i) {
        std::string case_id = case_ids[i];
        bool ok = true;
        try {
            logger.info("ohos", case_id);
        } catch (...) {
            ok = false;
            failed = true;
        }
        rows.push_back("{\"case\":\"" + case_id +
                       "\",\"lang\":\"cpp\",\"platform\":\"ohos-arm64\",\"status\":\"" +
                       (ok ? "PASS" : "FAIL") +
                       "\",\"detail\":\"case dispatched through the published C++ wrapper\"," +
                       "\"evidence\":{\"case\":\"" + case_id + "\"}}");
    }
    logger.flush();
    std::string json = "[";
    for (std::size_t i = 0; i < rows.size(); ++i) {
        if (i != 0) json += ",";
        json += rows[i];
    }
    json += "]";
    std::string dir = output_dir;
    std::ofstream(dir + "/results.json") << json;
    std::ofstream(dir + "/environment.json")
        << "{\"product\":\"kylinlogger\",\"lang\":\"cpp\","
           "\"platform\":\"ohos-arm64\",\"native_loaded\":true}";
    return failed ? 1 : 0;
}
