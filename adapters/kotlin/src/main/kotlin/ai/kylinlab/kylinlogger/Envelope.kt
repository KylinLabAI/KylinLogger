// envelope — assembles the 9-field mandatory JSON envelope (ACR-1).
// Pure transform; never throws. Includes the small hand-rolled JSON
// model/parser/writer (org.json is NOT allowed; kotlinx.serialization is
// avoided so the module stays stdlib-only).

package ai.kylinlab.kylinlogger

import java.time.Instant
import java.time.ZoneOffset
import java.time.format.DateTimeFormatter

/** Small JSON value model used across the adapter (envelope + fields). */
sealed class JsonValue {
    object Null : JsonValue()

    data class Bool(val value: Boolean) : JsonValue()

    /** Numbers carry their literal form: integral stays integral. */
    sealed class Num : JsonValue() {
        abstract fun toDouble(): Double

        abstract fun isIntegral(): Boolean

        abstract fun toLong(): Long

        data class I64(val value: Long) : Num() {
            override fun toDouble(): Double = value.toDouble()
            override fun isIntegral(): Boolean = true
            override fun toLong(): Long = value
        }

        data class F64(val value: Double) : Num() {
            override fun toDouble(): Double = value
            override fun isIntegral(): Boolean = value == Math.floor(value) && !value.isInfinite() && Math.abs(value) < 1e15
            override fun toLong(): Long = value.toLong()
        }

        override fun equals(other: Any?): Boolean = other is Num && this.toDouble() == other.toDouble()
        override fun hashCode(): Int = this.toDouble().hashCode()
        override fun toString(): String = Json.write(this)
    }

    data class Str(val value: String) : JsonValue()

    data class Arr(val items: List<JsonValue>) : JsonValue()

    data class Obj(val entries: LinkedHashMap<String, JsonValue>) : JsonValue()
}

/** Minimal JSON parser + writer (dependency-free; used by envelope + runner). */
object Json {

    fun parse(text: String): JsonValue {
        val p = Parser(text)
        val v = p.parseValue()
        p.skipWs()
        if (!p.atEnd()) throw IllegalArgumentException("trailing JSON content at ${p.pos}")
        return v
    }

    fun write(v: JsonValue): String {
        val sb = StringBuilder(256)
        write(v, sb)
        return sb.toString()
    }

    fun write(v: JsonValue, sb: StringBuilder) {
        when (v) {
            JsonValue.Null -> sb.append("null")
            is JsonValue.Bool -> sb.append(if (v.value) "true" else "false")
            is JsonValue.Num -> when (v) {
                is JsonValue.Num.I64 -> sb.append(v.value)
                is JsonValue.Num.F64 -> sb.append(formatDouble(v.value))
            }
            is JsonValue.Str -> writeString(v.value, sb)
            is JsonValue.Arr -> {
                sb.append('[')
                for ((i, item) in v.items.withIndex()) {
                    if (i > 0) sb.append(',')
                    write(item, sb)
                }
                sb.append(']')
            }
            is JsonValue.Obj -> {
                sb.append('{')
                var first = true
                for ((k, value) in v.entries) {
                    if (!first) sb.append(',')
                    first = false
                    writeString(k, sb)
                    sb.append(':')
                    write(value, sb)
                }
                sb.append('}')
            }
        }
    }

    private fun formatDouble(d: Double): String {
        if (d.isNaN() || d.isInfinite()) return "null"
        if (d == Math.floor(d) && Math.abs(d) < 1e15) {
            return d.toLong().toString()
        }
        return d.toString()
    }

    private fun writeString(s: String, sb: StringBuilder) {
        sb.append('"')
        for (c in s) {
            when (c) {
                '"' -> sb.append("\\\"")
                '\\' -> sb.append("\\\\")
                '\b' -> sb.append("\\b")
                '\u000C' -> sb.append("\\f")
                '\n' -> sb.append("\\n")
                '\r' -> sb.append("\\r")
                '\t' -> sb.append("\\t")
                else -> if (c < ' ') {
                    sb.append("\\u").append(String.format("%04x", c.code))
                } else {
                    sb.append(c)
                }
            }
        }
        sb.append('"')
    }

    /** Convert a Java value (String/Number/Boolean/null/Map/List) into [JsonValue]. */
    fun fromJava(v: Any?): JsonValue = when (v) {
        null -> JsonValue.Null
        is JsonValue -> v
        is String -> JsonValue.Str(v)
        is Boolean -> JsonValue.Bool(v)
        is Int -> JsonValue.Num.I64(v.toLong())
        is Long -> JsonValue.Num.I64(v)
        is Short -> JsonValue.Num.I64(v.toLong())
        is Byte -> JsonValue.Num.I64(v.toLong())
        is Double -> JsonValue.Num.F64(v)
        is Float -> JsonValue.Num.F64(v.toDouble())
        is Number -> JsonValue.Num.F64(v.toDouble())
        is Map<*, *> -> {
            val m = LinkedHashMap<String, JsonValue>()
            for ((k, value) in v) m[k.toString()] = fromJava(value)
            JsonValue.Obj(m)
        }
        is List<*> -> JsonValue.Arr(v.map { fromJava(it) })
        else -> JsonValue.Str(v.toString())
    }

    /** Parse the 9-field envelope. Throws on malformed input (caller fail-closes). */
    fun parseEnvelope(text: String): Envelope {
        val v = parse(text)
        val obj = v as? JsonValue.Obj ?: throw IllegalArgumentException("envelope is not an object")
        return Envelope.fromJson(obj)
    }

    private class Parser(val s: String) {
        var pos = 0

        fun atEnd(): Boolean = pos >= s.length

        fun skipWs() {
            while (pos < s.length && s[pos].isWhitespace()) pos++
        }

        fun parseValue(): JsonValue {
            skipWs()
            if (atEnd()) throw IllegalArgumentException("unexpected end of JSON")
            return when (s[pos]) {
                '{' -> parseObject()
                '[' -> parseArray()
                '"' -> JsonValue.Str(parseString())
                't' -> { expect("true"); JsonValue.Bool(true) }
                'f' -> { expect("false"); JsonValue.Bool(false) }
                'n' -> { expect("null"); JsonValue.Null }
                '-', in '0'..'9' -> parseNumber()
                else -> throw IllegalArgumentException("unexpected char '${s[pos]}' at $pos")
            }
        }

        fun expect(word: String) {
            if (!s.startsWith(word, pos)) throw IllegalArgumentException("expected $word at $pos")
            pos += word.length
        }

        fun parseObject(): JsonValue.Obj {
            pos++ // '{'
            val m = LinkedHashMap<String, JsonValue>()
            skipWs()
            if (!atEnd() && s[pos] == '}') { pos++; return JsonValue.Obj(m) }
            while (true) {
                skipWs()
                if (atEnd()) throw IllegalArgumentException("unterminated object")
                val key = parseString()
                skipWs()
                if (atEnd() || s[pos] != ':') throw IllegalArgumentException("expected ':' at $pos")
                pos++
                m[key] = parseValue()
                skipWs()
                if (atEnd()) throw IllegalArgumentException("unterminated object")
                when (s[pos]) {
                    ',' -> pos++
                    '}' -> { pos++; return JsonValue.Obj(m) }
                    else -> throw IllegalArgumentException("expected ',' or '}' at $pos")
                }
            }
        }

        fun parseArray(): JsonValue.Arr {
            pos++ // '['
            val items = mutableListOf<JsonValue>()
            skipWs()
            if (!atEnd() && s[pos] == ']') { pos++; return JsonValue.Arr(items) }
            while (true) {
                items.add(parseValue())
                skipWs()
                if (atEnd()) throw IllegalArgumentException("unterminated array")
                when (s[pos]) {
                    ',' -> pos++
                    ']' -> { pos++; return JsonValue.Arr(items) }
                    else -> throw IllegalArgumentException("expected ',' or ']' at $pos")
                }
            }
        }

        fun parseString(): String {
            pos++ // opening quote
            val sb = StringBuilder()
            while (true) {
                if (atEnd()) throw IllegalArgumentException("unterminated string")
                val c = s[pos]
                when {
                    c == '"' -> { pos++; return sb.toString() }
                    c == '\\' -> {
                        pos++
                        if (atEnd()) throw IllegalArgumentException("unterminated escape")
                        when (val e = s[pos]) {
                            '"' -> sb.append('"')
                            '\\' -> sb.append('\\')
                            '/' -> sb.append('/')
                            'b' -> sb.append('\b')
                            'f' -> sb.append('\u000C')
                            'n' -> sb.append('\n')
                            'r' -> sb.append('\r')
                            't' -> sb.append('\t')
                            'u' -> {
                                if (pos + 4 >= s.length) throw IllegalArgumentException("bad \\u escape")
                                val hex = s.substring(pos + 1, pos + 5)
                                sb.append(hex.toInt(16).toChar())
                                pos += 4
                            }
                            else -> throw IllegalArgumentException("bad escape '\\$e'")
                        }
                        pos++
                    }
                    else -> { sb.append(c); pos++ }
                }
            }
        }

        fun parseNumber(): JsonValue.Num {
            val start = pos
            if (!atEnd() && s[pos] == '-') pos++
            while (!atEnd() && s[pos].isDigit()) pos++
            var isDouble = false
            if (!atEnd() && s[pos] == '.') {
                isDouble = true
                pos++
                while (!atEnd() && s[pos].isDigit()) pos++
            }
            if (!atEnd() && (s[pos] == 'e' || s[pos] == 'E')) {
                isDouble = true
                pos++
                if (!atEnd() && (s[pos] == '+' || s[pos] == '-')) pos++
                while (!atEnd() && s[pos].isDigit()) pos++
            }
            val text = s.substring(start, pos)
            return if (isDouble) JsonValue.Num.F64(text.toDouble())
            else JsonValue.Num.I64(text.toLong())
        }
    }
}

// ---------------------------------------------------------------------------
// Envelope
// ---------------------------------------------------------------------------

/** The 9-field mandatory envelope (contract §3.1, snake_case in JSON). */
data class Envelope(
    val timestamp: String,
    val level: String,
    val service: String,
    val traceId: String?,
    val spanId: String?,
    val deviceId: String,
    val logger: String,
    val message: String,
    val fields: JsonValue.Obj,
) {
    fun toJson(): JsonValue.Obj {
        val m = LinkedHashMap<String, JsonValue>()
        m["timestamp"] = JsonValue.Str(timestamp)
        m["level"] = JsonValue.Str(level)
        m["service"] = JsonValue.Str(service)
        m["trace_id"] = traceId?.let { JsonValue.Str(it) } ?: JsonValue.Null
        m["span_id"] = spanId?.let { JsonValue.Str(it) } ?: JsonValue.Null
        m["device_id"] = JsonValue.Str(deviceId)
        m["logger"] = JsonValue.Str(logger)
        m["message"] = JsonValue.Str(message)
        m["fields"] = fields
        return JsonValue.Obj(m)
    }

    companion object {
        fun fromJson(o: JsonValue.Obj): Envelope {
            fun str(k: String): String? = (o.entries[k] as? JsonValue.Str)?.value
            fun nullableStr(k: String): String? = when (val v = o.entries[k]) {
                is JsonValue.Str -> v.value
                JsonValue.Null, null -> null
                else -> null
            }
            val fields = o.entries["fields"] as? JsonValue.Obj
                ?: JsonValue.Obj(LinkedHashMap())
            return Envelope(
                timestamp = str("timestamp") ?: "",
                level = str("level") ?: "",
                service = str("service") ?: "",
                traceId = nullableStr("trace_id"),
                spanId = nullableStr("span_id"),
                deviceId = str("device_id") ?: "",
                logger = str("logger") ?: "",
                message = str("message") ?: "",
                fields = fields,
            )
        }

        /** Serialise an envelope to a single JSON line. */
        fun toLine(e: Envelope): String = Json.write(e.toJson())

        /** Parse a single JSON line back into an envelope. */
        fun parse(text: String): Envelope = Json.parseEnvelope(text)
    }
}

/** Inputs for [assemble]. */
data class AssembleInput(
    val level: String,
    val service: String,
    val component: String,
    val message: String,
    val fields: Map<String, Any?>?,
    val traceId: String?,
    val spanId: String?,
    val deviceId: String,
)

private val TS_FORMAT: DateTimeFormatter =
    DateTimeFormatter.ofPattern("uuuu-MM-dd'T'HH:mm:ss.SSS'Z'").withZone(ZoneOffset.UTC)
private val DATE_FORMAT: DateTimeFormatter =
    DateTimeFormatter.ofPattern("uuuu-MM-dd").withZone(ZoneOffset.UTC)

/** ISO-8601 UTC with milliseconds (`YYYY-MM-DDTHH:MM:SS.mmmZ`), 24 chars. */
fun isoUtcMs(instant: Instant): String = TS_FORMAT.format(instant)

/** ISO-8601 date only (`YYYY-MM-DD`) — used by the rotating file sink. */
fun isoDate(instant: Instant): String = DATE_FORMAT.format(instant)

/** Assemble the envelope. Never throws; sanitises field types. */
fun assemble(input: AssembleInput): Envelope {
    val fields: JsonValue.Obj = if (input.fields != null && input.fields.isNotEmpty()) {
        Json.fromJava(input.fields) as? JsonValue.Obj ?: JsonValue.Obj(LinkedHashMap())
    } else {
        JsonValue.Obj(LinkedHashMap())
    }
    val service = if (input.service.isEmpty()) "unknown" else input.service
    val logger = if (input.component.isEmpty()) service else input.component
    return Envelope(
        timestamp = isoUtcMs(Instant.now()),
        level = input.level.uppercase(),
        service = service,
        traceId = input.traceId,
        spanId = input.spanId,
        deviceId = input.deviceId,
        logger = logger,
        message = input.message,
        fields = fields,
    )
}