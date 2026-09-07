package ai.kylinlab.kylinlogger;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * Minimal hand-rolled JSON model + recursive-descent parser + writer
 * (the JDK standard library has no JSON support). Numbers keep their raw
 * literal so values round-trip byte-identically (e.g. 1200 never becomes
 * 1200.0).
 *
 * <p>Port of the serde_json usage in the Rust adapter (envelope assembly,
 * fixture parsing, redaction round-trip).</p>
 */
public final class Json {

    private Json() {
    }

    /** A JSON value: null, bool, number (raw literal), string, object, array. */
    public static final class Value {
        public enum Kind { NULL, BOOL, NUMBER, STRING, OBJECT, ARRAY }

        public final Kind kind;
        public final boolean bool;
        /** NUMBER literal or STRING content. */
        public final String raw;
        /** OBJECT payload (LinkedHashMap, insertion order). */
        public final Map<String, Value> object;
        /** ARRAY payload. */
        public final List<Value> array;

        private Value(Kind kind, boolean bool, String raw,
                      Map<String, Value> object, List<Value> array) {
            this.kind = kind;
            this.bool = bool;
            this.raw = raw;
            this.object = object;
            this.array = array;
        }

        public static Value ofNull() {
            return new Value(Kind.NULL, false, null, null, null);
        }

        public static Value ofBool(boolean b) {
            return new Value(Kind.BOOL, b, null, null, null);
        }

        public static Value ofNumber(String raw) {
            return new Value(Kind.NUMBER, false, raw, null, null);
        }

        public static Value ofString(String s) {
            return new Value(Kind.STRING, false, s, null, null);
        }

        public static Value ofObject(Map<String, Value> m) {
            return new Value(Kind.OBJECT, false, null, m, null);
        }

        public static Value ofArray(List<Value> a) {
            return new Value(Kind.ARRAY, false, null, null, a);
        }

        public boolean isNull() {
            return kind == Kind.NULL;
        }

        public boolean isBool() {
            return kind == Kind.BOOL;
        }

        public boolean isNumber() {
            return kind == Kind.NUMBER;
        }

        public boolean isString() {
            return kind == Kind.STRING;
        }

        public boolean isObject() {
            return kind == Kind.OBJECT;
        }

        public boolean isArray() {
            return kind == Kind.ARRAY;
        }

        public boolean asBool() {
            return bool;
        }

        /** String content; for NUMBER returns the raw literal. */
        public String asString() {
            return raw;
        }

        /** Object payload (never null when {@link #isObject()}). */
        public Map<String, Value> asObject() {
            return object;
        }

        /** Array payload (never null when {@link #isArray()}). */
        public List<Value> asArray() {
            return array;
        }

        /** Child value by key, or null when not an object / key absent. */
        public Value get(String key) {
            if (!isObject()) {
                return null;
            }
            return object.get(key);
        }

        @Override
        public boolean equals(Object o) {
            if (this == o) {
                return true;
            }
            if (!(o instanceof Value)) {
                return false;
            }
            Value v = (Value) o;
            if (kind != v.kind) {
                return false;
            }
            switch (kind) {
                case NULL:
                    return true;
                case BOOL:
                    return bool == v.bool;
                case NUMBER:
                case STRING:
                    return raw.equals(v.raw);
                case OBJECT:
                    // Map.equals is order-insensitive -> structural equality.
                    return object.equals(v.object);
                case ARRAY:
                    return array.equals(v.array);
                default:
                    return false;
            }
        }

        @Override
        public int hashCode() {
            switch (kind) {
                case NULL:
                    return 0;
                case BOOL:
                    return Boolean.hashCode(bool);
                case NUMBER:
                case STRING:
                    return raw.hashCode();
                case OBJECT:
                    return object.hashCode();
                case ARRAY:
                    return array.hashCode();
                default:
                    return 0;
            }
        }

        @Override
        public String toString() {
            return Json.write(this);
        }
    }

    // ------------------------------------------------------------------
    // Parser
    // ------------------------------------------------------------------

    public static Value parse(String text) {
        if (text == null) {
            throw new IllegalArgumentException("null JSON");
        }
        Parser p = new Parser(text);
        Value v = p.parseValue();
        p.skipWs();
        if (!p.eof()) {
            throw new IllegalArgumentException("trailing characters at " + p.pos);
        }
        return v;
    }

    private static final class Parser {
        private final String s;
        private int pos;

        Parser(String s) {
            this.s = s;
        }

        boolean eof() {
            return pos >= s.length();
        }

        char peek() {
            return s.charAt(pos);
        }

        void skipWs() {
            while (!eof()) {
                char c = peek();
                if (c == ' ' || c == '\t' || c == '\n' || c == '\r') {
                    pos++;
                } else {
                    break;
                }
            }
        }

        Value parseValue() {
            skipWs();
            if (eof()) {
                throw new IllegalArgumentException("unexpected end of input");
            }
            char c = peek();
            switch (c) {
                case '{':
                    return parseObject();
                case '[':
                    return parseArray();
                case '"':
                    return Value.ofString(parseString());
                case 't':
                    expect("true");
                    return Value.ofBool(true);
                case 'f':
                    expect("false");
                    return Value.ofBool(false);
                case 'n':
                    expect("null");
                    return Value.ofNull();
                default:
                    return Value.ofNumber(parseNumber());
            }
        }

        void expect(String word) {
            if (!s.startsWith(word, pos)) {
                throw new IllegalArgumentException("expected " + word + " at " + pos);
            }
            pos += word.length();
        }

        Value parseObject() {
            pos++; // '{'
            Map<String, Value> m = new LinkedHashMap<>();
            skipWs();
            if (!eof() && peek() == '}') {
                pos++;
                return Value.ofObject(m);
            }
            while (true) {
                skipWs();
                if (eof() || peek() != '"') {
                    throw new IllegalArgumentException("expected string key at " + pos);
                }
                String key = parseString();
                skipWs();
                if (eof() || peek() != ':') {
                    throw new IllegalArgumentException("expected ':' at " + pos);
                }
                pos++;
                m.put(key, parseValue());
                skipWs();
                if (eof()) {
                    throw new IllegalArgumentException("unterminated object");
                }
                char c = peek();
                if (c == ',') {
                    pos++;
                    continue;
                }
                if (c == '}') {
                    pos++;
                    return Value.ofObject(m);
                }
                throw new IllegalArgumentException("expected ',' or '}' at " + pos);
            }
        }

        Value parseArray() {
            pos++; // '['
            List<Value> a = new ArrayList<>();
            skipWs();
            if (!eof() && peek() == ']') {
                pos++;
                return Value.ofArray(a);
            }
            while (true) {
                a.add(parseValue());
                skipWs();
                if (eof()) {
                    throw new IllegalArgumentException("unterminated array");
                }
                char c = peek();
                if (c == ',') {
                    pos++;
                    continue;
                }
                if (c == ']') {
                    pos++;
                    return Value.ofArray(a);
                }
                throw new IllegalArgumentException("expected ',' or ']' at " + pos);
            }
        }

        String parseString() {
            pos++; // opening quote
            StringBuilder sb = new StringBuilder();
            while (true) {
                if (eof()) {
                    throw new IllegalArgumentException("unterminated string");
                }
                char c = s.charAt(pos);
                if (c == '"') {
                    pos++;
                    return sb.toString();
                }
                if (c == '\\') {
                    pos++;
                    if (eof()) {
                        throw new IllegalArgumentException("bad escape");
                    }
                    char e = s.charAt(pos);
                    switch (e) {
                        case '"': sb.append('"'); break;
                        case '\\': sb.append('\\'); break;
                        case '/': sb.append('/'); break;
                        case 'b': sb.append('\b'); break;
                        case 'f': sb.append('\f'); break;
                        case 'n': sb.append('\n'); break;
                        case 'r': sb.append('\r'); break;
                        case 't': sb.append('\t'); break;
                        case 'u': {
                            if (pos + 4 >= s.length()) {
                                throw new IllegalArgumentException("bad \\u escape");
                            }
                            String hex = s.substring(pos + 1, pos + 5);
                            try {
                                sb.append((char) Integer.parseInt(hex, 16));
                            } catch (NumberFormatException nfe) {
                                throw new IllegalArgumentException("bad \\u escape");
                            }
                            pos += 4;
                            break;
                        }
                        default:
                            throw new IllegalArgumentException("bad escape \\" + e);
                    }
                    pos++;
                } else {
                    sb.append(c);
                    pos++;
                }
            }
        }

        String parseNumber() {
            int start = pos;
            if (!eof() && peek() == '-') {
                pos++;
            }
            digits();
            if (!eof() && peek() == '.') {
                pos++;
                digits();
            }
            if (!eof() && (peek() == 'e' || peek() == 'E')) {
                pos++;
                if (!eof() && (peek() == '+' || peek() == '-')) {
                    pos++;
                }
                digits();
            }
            if (pos == start || (pos == start + 1 && s.charAt(start) == '-')) {
                throw new IllegalArgumentException("bad number at " + start);
            }
            return s.substring(start, pos);
        }

        void digits() {
            while (!eof() && Character.isDigit(peek())) {
                pos++;
            }
        }
    }

    // ------------------------------------------------------------------
    // Writer
    // ------------------------------------------------------------------

    public static String write(Value v) {
        StringBuilder sb = new StringBuilder();
        writeValue(sb, v);
        return sb.toString();
    }

    private static void writeValue(StringBuilder sb, Value v) {
        switch (v.kind) {
            case NULL:
                sb.append("null");
                break;
            case BOOL:
                sb.append(v.bool ? "true" : "false");
                break;
            case NUMBER:
                sb.append(v.raw);
                break;
            case STRING:
                writeString(sb, v.raw);
                break;
            case OBJECT:
                sb.append('{');
                boolean first = true;
                for (Map.Entry<String, Value> e : v.object.entrySet()) {
                    if (!first) {
                        sb.append(',');
                    }
                    first = false;
                    writeString(sb, e.getKey());
                    sb.append(':');
                    writeValue(sb, e.getValue());
                }
                sb.append('}');
                break;
            case ARRAY:
                sb.append('[');
                first = true;
                for (Value item : v.array) {
                    if (!first) {
                        sb.append(',');
                    }
                    first = false;
                    writeValue(sb, item);
                }
                sb.append(']');
                break;
            default:
                throw new IllegalStateException("unknown kind");
        }
    }

    private static void writeString(StringBuilder sb, String s) {
        sb.append('"');
        for (int i = 0; i < s.length(); i++) {
            char c = s.charAt(i);
            switch (c) {
                case '"': sb.append("\\\""); break;
                case '\\': sb.append("\\\\"); break;
                case '\b': sb.append("\\b"); break;
                case '\f': sb.append("\\f"); break;
                case '\n': sb.append("\\n"); break;
                case '\r': sb.append("\\r"); break;
                case '\t': sb.append("\\t"); break;
                default:
                    if (c < 0x20) {
                        sb.append(String.format("\\u%04x", (int) c));
                    } else {
                        sb.append(c);
                    }
            }
        }
        sb.append('"');
    }
}
