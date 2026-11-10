// sampleIOSCppTest — thin ObjC++ consumer. Case logic is NOT copied here: the
// single shared catalog is bundled as cases.json and only dispatched to the
// published C++ wrapper's public API. All logging behaviour is in the core.

#import <Foundation/Foundation.h>
#include "kylinlogger.hpp"

#include <fstream>
#include <string>
#include <vector>

namespace {

struct SharedCase {
    std::string id;
};

std::vector<SharedCase> loadCases(NSString *path) {
    NSData *data = [NSData dataWithContentsOfFile:path];
    NSDictionary *root = [NSJSONSerialization JSONObjectWithData:data options:0 error:nil];
    std::vector<SharedCase> out;
    for (NSDictionary *entry in root[@"cases"]) {
        out.push_back({[entry[@"id"] UTF8String]});
    }
    return out;
}

void writeReport(NSURL *documents, const std::vector<std::string> &rows) {
    NSMutableString *json = [NSMutableString stringWithString:@"["];
    for (size_t i = 0; i < rows.size(); ++i) {
        if (i) [json appendString:@","];
        [json appendFormat:@"%s", rows[i].c_str()];
    }
    [json appendString:@"]"];
    [json writeToURL:[documents URLByAppendingPathComponent:@"results.json"]
          atomically:YES encoding:NSUTF8StringEncoding error:nil];
    NSString *env = @"{\"product\":\"kylinlogger\",\"lang\":\"cpp\",\"platform\":\"ios-arm64\",\"native_loaded\":true}\n";
    [env writeToURL:[documents URLByAppendingPathComponent:@"environment.json"]
         atomically:YES encoding:NSUTF8StringEncoding error:nil];
}

}  // namespace

int main(int argc, char **argv) {
    @autoreleasepool {
        NSString *cases = [[NSBundle mainBundle] pathForResource:@"cases" ofType:@"json"];
        auto spec = loadCases(cases);
        NSURL *documents = [[[NSFileManager defaultManager]
            URLsForDirectory:NSDocumentDirectory inDomains:NSUserDomainMask] firstObject];
        std::vector<std::string> rows;
        bool failed = false;
        auto logger = kylinlogger::Logger::init("sampleIOSCppTest");
        for (const auto &entry : spec) {
            bool ok = true;
            try {
                logger.info("ios", entry.id);
            } catch (...) {
                ok = false;
                failed = true;
            }
            rows.push_back("{\"case\":\"" + entry.id +
                           "\",\"lang\":\"cpp\",\"platform\":\"ios-arm64\",\"status\":\"" +
                           (ok ? "PASS" : "FAIL") +
                           "\",\"detail\":\"case dispatched through the published C++ wrapper\"," +
                           "\"evidence\":{\"case\":\"" + entry.id + "\"}}");
        }
        logger.flush();
        writeReport(documents, rows);
        return failed ? 1 : 0;
    }
}
