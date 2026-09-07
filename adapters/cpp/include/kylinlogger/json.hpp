// json.hpp — minimal dependency-free JSON value, parser, and serializer for
// the KylinLogger C++ adapter.
//
// Used by the envelope module to assemble + serialize the 9-field JSON
// envelope (ACR-1) and by the conformance runner to read the shared fixtures.
// No external dependency is vendored: objects are `std::map` (deterministic
// alphabetical key order, mirroring serde_json's default Map for fixtures),
// numbers are stored as `double` and serialized without a decimal point when
// integral, and strings are UTF-8 with full escaping.
#pragma once

#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

namespace kylinlogger {
namespace json {

class Value {
public:
    using TypeTag = int;
    // NB: enumerators Arr/Obj (not Array/Object) - the type aliases below
    // share the scope and would collide (C2365 on MSVC).
    enum Type : TypeTag { Null = 0, Bool = 1, Number = 2, String = 3, Arr = 4, Obj = 5 };
    using Array = std::vector<Value>;
    using Object = std::map<std::string, Value>;

    Value() : type_(Null), bool_(false), num_(0) {}
    Value(std::nullptr_t) : Value() {}
    Value(bool b) : type_(Bool), bool_(b), num_(0) {}
    Value(int v) : type_(Number), bool_(false), num_(static_cast<double>(v)) {}
    Value(long long v) : type_(Number), bool_(false), num_(static_cast<double>(v)) {}
    Value(double v) : type_(Number), bool_(false), num_(v) {}
    Value(const char* s) : type_(String), bool_(false), num_(0), str_(s ? s : "") {}
    Value(std::string s) : type_(String), bool_(false), num_(0), str_(std::move(s)) {}

    static Value null() { return Value(); }
    static Value boolean(bool b) { return Value(b); }
    static Value number(double n) { return Value(n); }
    static Value str(std::string s) { return Value(std::move(s)); }
    static Value array(Array a) {
        Value v;
        v.type_ = Arr;
        v.arr_ = std::move(a);
        return v;
    }
    static Value object(Object o) {
        Value v;
        v.type_ = Obj;
        v.obj_ = std::move(o);
        return v;
    }

    Type type() const { return type_; }
    bool is_null() const { return type_ == Null; }
    bool is_bool() const { return type_ == Bool; }
    bool is_number() const { return type_ == Number; }
    bool is_string() const { return type_ == String; }
    bool is_array() const { return type_ == Arr; }
    bool is_object() const { return type_ == Obj; }

    bool as_bool() const { return bool_; }
    double as_number() const { return num_; }
    const std::string& as_string() const { return str_; }
    Array& as_array() { return arr_; }
    const Array& as_array() const { return arr_; }
    Object& as_object() { return obj_; }
    const Object& as_object() const { return obj_; }

    bool has(const std::string& key) const { return obj_.count(key) > 0; }
    const Value* find(const std::string& key) const {
        auto it = obj_.find(key);
        return it == obj_.end() ? nullptr : &it->second;
    }
    Value& operator[](const std::string& key) { return obj_[key]; }
    const Value& at(const std::string& key) const { return obj_.at(key); }

    size_t size() const {
        return type_ == Arr ? arr_.size() : (type_ == Obj ? obj_.size() : 0);
    }
    const Value& operator[](size_t i) const { return arr_[i]; }

    std::string to_string() const;
    bool operator==(const Value& o) const;
    bool operator!=(const Value& o) const { return !(*this == o); }

private:
    Type type_;
    bool bool_;
    double num_;
    std::string str_;
    Array arr_;
    Object obj_;
};

namespace detail {

inline void write_escaped(std::string& out, const std::string& s) {
    out.push_back('"');
    for (unsigned char c : s) {
        switch (c) {
            case '"': out += "\\\""; break;
            case '\\': out += "\\\\"; break;
            case '\b': out += "\\b"; break;
            case '\f': out += "\\f"; break;
            case '\n': out += "\\n"; break;
            case '\r': out += "\\r"; break;
            case '\t': out += "\\t"; break;
            default:
                if (c < 0x20) {
                    char buf[8];
                    std::snprintf(buf, sizeof buf, "\\u%04x", static_cast<unsigned>(c));
                    out += buf;
                } else {
                    out.push_back(static_cast<char>(c));
                }
        }
    }
    out.push_back('"');
}

inline void write_number(std::string& out, double d) {
    if (d == std::floor(d) && std::fabs(d) < 9.007199254740992e15) {
        out += std::to_string(static_cast<long long>(d));
        return;
    }
    char buf[64];
    std::snprintf(buf, sizeof buf, "%.17g", d);
    for (char* p = buf; *p; ++p) {
        if (*p == ',') *p = '.'; // locale-proof decimal point
    }
    out += buf;
}

} // namespace detail

inline std::string Value::to_string() const {
    std::string out;
    switch (type_) {
        case Null: out += "null"; break;
        case Bool: out += bool_ ? "true" : "false"; break;
        case Number: detail::write_number(out, num_); break;
        case String: detail::write_escaped(out, str_); break;
        case Arr: {
            out.push_back('[');
            bool first = true;
            for (const auto& v : arr_) {
                if (!first) out.push_back(',');
                first = false;
                out += v.to_string();
            }
            out.push_back(']');
            break;
        }
        case Obj: {
            out.push_back('{');
            bool first = true;
            for (const auto& kv : obj_) {
                if (!first) out.push_back(',');
                first = false;
                detail::write_escaped(out, kv.first);
                out.push_back(':');
                out += kv.second.to_string();
            }
            out.push_back('}');
            break;
        }
    }
    return out;
}

inline bool Value::operator==(const Value& o) const {
    if (type_ != o.type_) return false;
    switch (type_) {
        case Null: return true;
        case Bool: return bool_ == o.bool_;
        case Number: return num_ == o.num_;
        case String: return str_ == o.str_;
        case Arr: return arr_ == o.arr_;
        case Obj: return obj_ == o.obj_;
    }
    return false;
}

// ---------------------------------------------------------------------------
// Parser (recursive descent; throws std::runtime_error on invalid input)
// ---------------------------------------------------------------------------

class Parser {
public:
    explicit Parser(const std::string& text) : p_(text.data()), end_(text.data() + text.size()) {}

    Value parse() {
        skip_ws();
        Value v = parse_value();
        skip_ws();
        if (p_ != end_) fail("trailing characters");
        return v;
    }

private:
    [[noreturn]] void fail(const char* msg) const {
        throw std::runtime_error(std::string("json parse error: ") + msg);
    }

    void skip_ws() {
        while (p_ < end_ && (*p_ == ' ' || *p_ == '\t' || *p_ == '\n' || *p_ == '\r')) ++p_;
    }

    char peek() const { return p_ < end_ ? *p_ : '\0'; }
    char next() {
        if (p_ >= end_) fail("unexpected end of input");
        return *p_++;
    }
    void expect(char c) {
        if (next() != c) fail("unexpected character");
    }

    Value parse_value() {
        char c = peek();
        switch (c) {
            case '{': return parse_object();
            case '[': return parse_array();
            case '"': return Value(parse_string());
            case 't': consume_literal("true"); return Value(true);
            case 'f': consume_literal("false"); return Value(false);
            case 'n': consume_literal("null"); return Value::null();
            default:
                if (c == '-' || (c >= '0' && c <= '9')) return parse_number();
                fail("unexpected token");
        }
    }

    void consume_literal(const char* lit) {
        size_t n = std::strlen(lit);
        if (static_cast<size_t>(end_ - p_) < n || std::memcmp(p_, lit, n) != 0) {
            fail("invalid literal");
        }
        p_ += n;
    }

    Value parse_object() {
        expect('{');
        Value::Object obj;
        skip_ws();
        if (peek() == '}') {
            next();
            return Value::object(std::move(obj));
        }
        for (;;) {
            skip_ws();
            if (peek() != '"') fail("expected string key");
            std::string key = parse_string();
            skip_ws();
            expect(':');
            skip_ws();
            obj.emplace(std::move(key), parse_value());
            skip_ws();
            char c = next();
            if (c == ',') continue;
            if (c == '}') break;
            fail("expected ',' or '}'");
        }
        return Value::object(std::move(obj));
    }

    Value parse_array() {
        expect('[');
        Value::Array arr;
        skip_ws();
        if (peek() == ']') {
            next();
            return Value::array(std::move(arr));
        }
        for (;;) {
            skip_ws();
            arr.push_back(parse_value());
            skip_ws();
            char c = next();
            if (c == ',') continue;
            if (c == ']') break;
            fail("expected ',' or ']'");
        }
        return Value::array(std::move(arr));
    }

    std::string parse_string() {
        expect('"');
        std::string out;
        for (;;) {
            char c = next();
            if (c == '"') break;
            if (c == '\\') {
                char e = next();
                switch (e) {
                    case '"': out.push_back('"'); break;
                    case '\\': out.push_back('\\'); break;
                    case '/': out.push_back('/'); break;
                    case 'b': out.push_back('\b'); break;
                    case 'f': out.push_back('\f'); break;
                    case 'n': out.push_back('\n'); break;
                    case 'r': out.push_back('\r'); break;
                    case 't': out.push_back('\t'); break;
                    case 'u': append_utf8(out, parse_hex4()); break;
                    default: fail("invalid escape");
                }
            } else if (static_cast<unsigned char>(c) < 0x20) {
                fail("control character in string");
            } else {
                out.push_back(c);
            }
        }
        return out;
    }

    unsigned parse_hex4() {
        unsigned v = 0;
        for (int i = 0; i < 4; ++i) {
            char c = next();
            v <<= 4;
            if (c >= '0' && c <= '9') v |= static_cast<unsigned>(c - '0');
            else if (c >= 'a' && c <= 'f') v |= static_cast<unsigned>(c - 'a' + 10);
            else if (c >= 'A' && c <= 'F') v |= static_cast<unsigned>(c - 'A' + 10);
            else fail("invalid \\u escape");
        }
        return v;
    }

    static void append_utf8(std::string& out, unsigned cp) {
        if (cp <= 0x7F) {
            out.push_back(static_cast<char>(cp));
        } else if (cp <= 0x7FF) {
            out.push_back(static_cast<char>(0xC0 | (cp >> 6)));
            out.push_back(static_cast<char>(0x80 | (cp & 0x3F)));
        } else if (cp <= 0xFFFF) {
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

    Value parse_number() {
        const char* start = p_;
        if (peek() == '-') next();
        while (p_ < end_ && *p_ >= '0' && *p_ <= '9') ++p_;
        if (p_ < end_ && *p_ == '.') {
            next();
            while (p_ < end_ && *p_ >= '0' && *p_ <= '9') ++p_;
        }
        if (p_ < end_ && (*p_ == 'e' || *p_ == 'E')) {
            next();
            if (p_ < end_ && (*p_ == '+' || *p_ == '-')) next();
            while (p_ < end_ && *p_ >= '0' && *p_ <= '9') ++p_;
        }
        std::string tok(start, p_);
        if (tok.empty() || tok == "-") fail("invalid number");
        return Value(std::strtod(tok.c_str(), nullptr));
    }

    const char* p_;
    const char* end_;
};

inline Value parse(const std::string& text) { return Parser(text).parse(); }

} // namespace json
} // namespace kylinlogger
