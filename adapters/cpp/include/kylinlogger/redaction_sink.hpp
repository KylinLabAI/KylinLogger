// redaction-sink — delegates masking of the final envelope to KylinMask
// `logger-v1` (ACR-5, tech_design §4.1/§5.4/§6.4). No local deny-list and no
// raw fallback exist here: the profile (incl. key_denylist) is read from the
// KylinMask binary package (`KYLINMASK_DIR` — the vendored package pulled
// from KylinArtifacts, or a dev override), and the engine is the packaged
// native lib reached directly over its stable C ABI (kylinmask.h — policy:
// consume libraries, never source). Fail-closed: on any engine/parse error
// the caller writes a safe `***` placeholder — never the raw envelope.
// 1:1 port of adapters/rust/src/redaction_sink.rs.
#pragma once

#include <fstream>
#include <iterator>
#include <memory>
#include <optional>
#include <stdexcept>
#include <string>
#include <vector>

#include "kylinmask.h" // KylinMask stable C ABI (binary package include/), one-way dep
#include "envelope.hpp"
#include "platform.hpp"

namespace kylinlogger {
namespace redaction_sink {

namespace fs = std::filesystem;

/// RAII wrapper over one KylinMask native engine (kylinmask.h C ABI). The
/// host links the packaged lib (libkylinmask.a / .so / .dylib — the binary
/// package's `lib/`); this header only declares the calls it makes.
class KmEngine {
public:
    explicit KmEngine(const std::string& json_config) {
        handle_ = kylinmask_create(json_config.c_str());
        if (handle_ == nullptr) {
            throw std::runtime_error("kylinmask: invalid config");
        }
    }
    ~KmEngine() {
        if (handle_ != nullptr) kylinmask_destroy(handle_);
    }
    KmEngine(const KmEngine&) = delete;
    KmEngine& operator=(const KmEngine&) = delete;

    /// Structured (key-based) masking of a JSON string. Returns false when the
    /// engine has no structured config or the input is invalid JSON (the C
    /// ABI returns NULL) — callers treat both as fail-closed.
    bool mask_json(const std::string& json, std::string& out) const {
        char* p = kylinmask_mask_json(handle_, json.c_str());
        if (p == nullptr) return false;
        out.assign(p);
        kylinmask_free_string(p);
        return true;
    }

private:
    KylinMaskEngine* handle_ = nullptr;
};

/// Candidate logger-v1 profile locations, in priority order. The deny-list
/// lives in the KylinMask package, never here (AGENTS.md core-module rule).
inline std::vector<fs::path> profile_candidates() {
    std::vector<fs::path> out;
    auto dir = platform::get_env("KYLINMASK_DIR");
    if (dir && !platform::trim(*dir).empty()) {
        out.push_back(fs::path(*dir) / "configs" / "profiles" / "logger-v1.json");
    }
    auto p = platform::get_env("KYLINMASK_PROFILE");
    if (p && !platform::trim(*p).empty()) {
        out.push_back(fs::path(*p));
    }
    return out;
}

inline bool read_file(const fs::path& p, std::string& out) {
    std::ifstream in(p, std::ios::binary);
    if (!in) return false;
    out.assign((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
    return true;
}

/// Owns the resolved masking engine for one Logger instance. Resolved at
/// init() time so each Logger honors the env state it was created under
/// (deterministic for tests, cheap: the logger-v1 profile compiles no regex).
class Redactor {
public:
    Redactor() {
        for (const auto& p : profile_candidates()) {
            std::string text;
            if (!read_file(p, text)) continue;
            try {
                auto candidate = std::make_shared<KmEngine>(text);
                // Structured config required (mirrors the Rust `has_structured`
                // gate): mask_json returns false on a non-structured engine.
                std::string probe;
                if (candidate->mask_json("{}", probe)) {
                    engine_ = std::move(candidate);
                    break; // first usable structured profile wins
                }
            } catch (...) {
                // bad config / engine error -> try the next candidate
            }
        }
    }

    /// Whether a usable structured engine is present.
    bool available() const { return static_cast<bool>(engine_); }

    /// Mask the whole envelope (fixed fields + nested fields) via KylinMask
    /// `logger-v1`. Returns nullopt on any engine/parse error — the caller
    /// writes the fail-closed placeholder, never the raw envelope.
    std::optional<envelope::Envelope> mask(const envelope::Envelope& env) const {
        if (!engine_) return std::nullopt;
        try {
            std::string json = envelope::to_line(env);
            std::string masked;
            if (!engine_->mask_json(json, masked)) return std::nullopt;
            envelope::Envelope out;
            if (!envelope::parse_envelope(masked, out)) return std::nullopt;
            return out;
        } catch (...) {
            return std::nullopt;
        }
    }

private:
    std::shared_ptr<KmEngine> engine_;
};

/// Fail-closed placeholder (ACR-5/SC8): every sensitive surface replaced with
/// `***`, never raw.
inline envelope::Envelope fail_closed(const envelope::Envelope& env) {
    envelope::Envelope out = env;
    out.message = "***";
    json::Value::Object fields;
    for (const auto& kv : env.fields.as_object()) {
        fields[kv.first] = json::Value::str("***");
    }
    out.fields = json::Value::object(std::move(fields));
    return out;
}

} // namespace redaction_sink
} // namespace kylinlogger
