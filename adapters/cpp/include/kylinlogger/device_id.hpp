// device-id — SHA-256(stable id)[:16], persisted (ACR-4).
// 1:1 port of adapters/rust/src/device_id.rs. SHA-256 is implemented inline
// (compact, public-domain-style) so the adapter stays dependency-free.
#pragma once

#include <cstdint>
#include <cstdio>
#include <cstring>
#include <fstream>
#include <iterator>
#include <string>

#include "json.hpp"
#include "path_resolver.hpp"
#include "platform.hpp"

namespace kylinlogger {
namespace device_id {

namespace sha256 {

inline uint32_t rotr(uint32_t x, unsigned n) { return (x >> n) | (x << (32 - n)); }

/// Hex SHA-256 digest of `msg` (64 lowercase hex chars).
inline std::string hex(const std::string& msg) {
    static const uint32_t K[64] = {
        0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1,
        0x923f82a4, 0xab1c5ed5, 0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3,
        0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174, 0xe49b69c1, 0xefbe4786,
        0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
        0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147,
        0x06ca6351, 0x14292967, 0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13,
        0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85, 0xa2bfe8a1, 0xa81a664b,
        0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
        0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a,
        0x5b9cca4f, 0x682e6ff3, 0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208,
        0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2};
    uint32_t h0 = 0x6a09e667, h1 = 0xbb67ae85, h2 = 0x3c6ef372, h3 = 0xa54ff53a,
             h4 = 0x510e527f, h5 = 0x9b05688c, h6 = 0x1f83d9ab, h7 = 0x5be0cd19;

    size_t l = msg.size();
    uint64_t bitlen = static_cast<uint64_t>(l) * 8;
    size_t total = ((l + 8) / 64 + 1) * 64;
    std::string padded(total, '\0');
    std::memcpy(&padded[0], msg.data(), l);
    padded[l] = static_cast<char>(0x80);
    for (int i = 0; i < 8; ++i) {
        padded[total - 1 - i] = static_cast<char>((bitlen >> (8 * i)) & 0xff);
    }

    for (size_t off = 0; off < total; off += 64) {
        uint32_t w[64];
        for (int i = 0; i < 16; ++i) {
            w[i] = (static_cast<uint32_t>(static_cast<unsigned char>(padded[off + 4 * i])) << 24) |
                   (static_cast<uint32_t>(static_cast<unsigned char>(padded[off + 4 * i + 1])) << 16) |
                   (static_cast<uint32_t>(static_cast<unsigned char>(padded[off + 4 * i + 2])) << 8) |
                   (static_cast<uint32_t>(static_cast<unsigned char>(padded[off + 4 * i + 3])));
        }
        for (int i = 16; i < 64; ++i) {
            uint32_t s0 = rotr(w[i - 15], 7) ^ rotr(w[i - 15], 18) ^ (w[i - 15] >> 3);
            uint32_t s1 = rotr(w[i - 2], 17) ^ rotr(w[i - 2], 19) ^ (w[i - 2] >> 10);
            w[i] = w[i - 16] + s0 + w[i - 7] + s1;
        }
        uint32_t a = h0, b = h1, c = h2, d = h3, e = h4, f = h5, g = h6, h = h7;
        for (int i = 0; i < 64; ++i) {
            uint32_t S1 = rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25);
            uint32_t ch = (e & f) ^ (~e & g);
            uint32_t t1 = h + S1 + ch + K[i] + w[i];
            uint32_t S0 = rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22);
            uint32_t maj = (a & b) ^ (a & c) ^ (b & c);
            uint32_t t2 = S0 + maj;
            h = g; g = f; f = e; e = d + t1; d = c; c = b; b = a; a = t1 + t2;
        }
        h0 += a; h1 += b; h2 += c; h3 += d; h4 += e; h5 += f; h6 += g; h7 += h;
    }

    uint32_t hs[8] = {h0, h1, h2, h3, h4, h5, h6, h7};
    char out[65]; // 64 hex chars + NUL (snprintf writes a terminator)
    for (int i = 0; i < 8; ++i) {
        std::snprintf(out + i * 8, 9, "%08x", hs[i]);
    }
    return std::string(out, 64);
}

} // namespace sha256

/// Stable per-device source, in priority order (env override -> hostname
/// fallback).
inline std::string stable_source() {
    for (const char* key : {"KYLIN_STABLE_ID", "DEVICE_ID_SOURCE"}) {
        auto v = platform::get_env(key);
        if (v && !platform::trim(*v).empty()) return *v;
    }
    auto cn = platform::get_env("COMPUTERNAME");
    if (cn && !cn->empty()) return *cn;
    auto hn = platform::get_env("HOSTNAME");
    if (hn && !hn->empty()) return *hn;
    return "unknown-device";
}

/// SHA-256(stable_id)[:16] — hex digest, never reversible.
inline std::string hash16(const std::string& input) {
    return sha256::hex(input).substr(0, 16);
}

inline bool is_hex16(const std::string& s) {
    if (s.size() != 16) return false;
    for (char c : s) {
        if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F'))) {
            return false;
        }
    }
    return true;
}

inline std::string id_file() {
    return (path_resolver::config_dir() / "device_id.json").string();
}

/// Load the persisted device_id, or create + persist a new one. Idempotent and
/// thread-safe (magic-static cache).
inline std::string load_or_create() {
    static const std::string cached = []() {
        std::string file = id_file();
        std::string id;
        // Reuse an existing valid persisted id when present.
        {
            std::ifstream in(file, std::ios::binary);
            if (in) {
                std::string text((std::istreambuf_iterator<char>(in)),
                                 std::istreambuf_iterator<char>());
                try {
                    json::Value parsed = json::parse(text);
                    const json::Value* did = parsed.find("device_id");
                    if (did && did->is_string() && is_hex16(did->as_string())) {
                        id = did->as_string();
                    }
                } catch (...) { /* corrupt file -> regenerate */ }
            }
        }
        if (id.empty()) {
            id = hash16(stable_source());
            // Persist best-effort; a failure degrades to in-memory only
            // (non-fatal).
            std::error_code ec;
            std::filesystem::create_directories(std::filesystem::path(file).parent_path(), ec);
            std::ofstream out(file, std::ios::binary | std::ios::trunc);
            if (out) {
                out << "{\"device_id\":\"" << id << "\",\"source\":\"env-or-hostname\"}";
            }
        }
        return id;
    }();
    return cached;
}

/// In-memory current value; loads if not yet loaded.
inline std::string current() { return load_or_create(); }

} // namespace device_id
} // namespace kylinlogger
