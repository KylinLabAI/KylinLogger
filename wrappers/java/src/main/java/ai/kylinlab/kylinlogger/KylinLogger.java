package ai.kylinlab.kylinlogger;

import java.lang.foreign.Arena;
import java.lang.foreign.FunctionDescriptor;
import java.lang.foreign.Linker;
import java.lang.foreign.MemorySegment;
import java.lang.foreign.SymbolLookup;
import java.lang.foreign.ValueLayout;
import java.lang.invoke.MethodHandle;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;

/**
 * Thin Java wrapper over the KylinLogger core C ABI (java.lang.foreign, JDK 21+).
 *
 * <p>Glue only (SSoT kylin-sdk-architecture.md §4): type conversion, handle
 * lifecycle, error-code → exception mapping. No business logic lives here. The
 * core binary is loaded at runtime (never embedded).
 *
 * <p>Requires the FFM preview API on JDK 21: compile and run with
 * {@code --enable-preview}.
 */
public final class KylinLogger implements AutoCloseable {

    public static final class KylinLoggerException extends RuntimeException {
        public KylinLoggerException(String message) {
            super(message);
        }
    }

    private static final Linker LINKER = Linker.nativeLinker();
    private static final Arena LIB_ARENA = Arena.ofShared();
    private static final SymbolLookup LIB = loadLibrary();

    private static final MethodHandle CREATE = down("kylinlogger_create",
            FunctionDescriptor.of(ValueLayout.ADDRESS, ValueLayout.ADDRESS));
    private static final MethodHandle DESTROY = down("kylinlogger_destroy",
            FunctionDescriptor.ofVoid(ValueLayout.ADDRESS));
    private static final MethodHandle LOG = down("kylinlogger_log",
            FunctionDescriptor.of(ValueLayout.JAVA_INT, ValueLayout.ADDRESS, ValueLayout.ADDRESS,
                    ValueLayout.ADDRESS, ValueLayout.ADDRESS, ValueLayout.ADDRESS));
    private static final MethodHandle CHILD = down("kylinlogger_child",
            FunctionDescriptor.of(ValueLayout.ADDRESS, ValueLayout.ADDRESS, ValueLayout.ADDRESS));
    private static final MethodHandle SET_LEVEL = down("kylinlogger_set_level",
            FunctionDescriptor.of(ValueLayout.JAVA_INT, ValueLayout.ADDRESS, ValueLayout.ADDRESS));
    private static final MethodHandle FLUSH = down("kylinlogger_flush",
            FunctionDescriptor.of(ValueLayout.JAVA_INT, ValueLayout.ADDRESS));
    private static final MethodHandle QUEUE_DROPPED = down("kylinlogger_queue_dropped",
            FunctionDescriptor.of(ValueLayout.JAVA_LONG, ValueLayout.ADDRESS));
    private static final MethodHandle TRACE_PUSH = down("kylinlogger_trace_push",
            FunctionDescriptor.of(ValueLayout.JAVA_INT, ValueLayout.ADDRESS, ValueLayout.ADDRESS));
    private static final MethodHandle TRACE_POP = down("kylinlogger_trace_pop",
            FunctionDescriptor.of(ValueLayout.JAVA_INT));
    private static final MethodHandle LAST_ERROR = down("kylinlogger_last_error_message",
            FunctionDescriptor.of(ValueLayout.ADDRESS));
    private static final MethodHandle FREE_STRING = down("kylinlogger_free_string",
            FunctionDescriptor.ofVoid(ValueLayout.ADDRESS));
    private static final MethodHandle VERSION = down("kylinlogger_version",
            FunctionDescriptor.of(ValueLayout.ADDRESS));
    private static final MethodHandle PROP_HEADER = down("kylinlogger_propagation_header",
            FunctionDescriptor.of(ValueLayout.ADDRESS));

    private static final int OK = 0;

    private MemorySegment handle;

    private KylinLogger(MemorySegment handle) {
        this.handle = handle;
    }

    private static SymbolLookup loadLibrary() {
        List<String> names = new ArrayList<>();
        String os = System.getProperty("os.name", "").toLowerCase();
        if (os.contains("win")) {
            names.add("kylinlogger.dll");
        } else if (os.contains("mac")) {
            names.add("libkylinlogger.dylib");
        } else {
            names.add("libkylinlogger.so");
        }
        List<Path> candidates = new ArrayList<>();
        String explicit = System.getenv("KYLINLOGGER_LIB");
        if (explicit != null && !explicit.isBlank()) {
            candidates.add(Path.of(explicit));
        }
        String dir = System.getenv("KYLINLOGGER_DIR");
        if (dir != null && !dir.isBlank()) {
            for (String n : names) {
                candidates.add(Path.of(dir, "lib", n));
                candidates.add(Path.of(dir, n));
            }
        }
        // No in-tree fallback path: the repo has a single artifact root
        // (build/<platform>/<config>/lib) whose name depends on the host, so the
        // library is located through KYLINLOGGER_LIB / KYLINLOGGER_DIR — both
        // exported by `scripts/build.py build` and `scripts/build.py test`.
        for (Path p : candidates) {
            if (Files.isRegularFile(p)) {
                return SymbolLookup.libraryLookup(p, LIB_ARENA);
            }
        }
        for (String n : names) {
            try {
                return SymbolLookup.libraryLookup(n, LIB_ARENA);
            } catch (IllegalArgumentException ignored) {
                // try next
            }
        }
        throw new KylinLoggerException("KylinLogger core library not found. Set KYLINLOGGER_LIB / "
                + "KYLINLOGGER_DIR or build it with: python scripts/build.py build --lang rust --strict. "
                + "Tried: " + candidates);
    }

    private static MethodHandle down(String name, FunctionDescriptor fd) {
        return LINKER.downcallHandle(
                LIB.find(name).orElseThrow(() -> new KylinLoggerException("missing core symbol: " + name)), fd);
    }

    private static MemorySegment cstr(Arena arena, String s) {
        return s == null ? MemorySegment.NULL : arena.allocateUtf8String(s);
    }

    private static String takeString(MemorySegment seg) {
        if (seg.equals(MemorySegment.NULL)) {
            return "";
        }
        // An ADDRESS return has no known size; reinterpret as unbounded to read.
        String s = seg.reinterpret(Long.MAX_VALUE).getUtf8String(0);
        try {
            FREE_STRING.invoke(seg);
        } catch (Throwable t) {
            throw new KylinLoggerException("free_string failed: " + t);
        }
        return s;
    }

    /** Read a STATIC (do-not-free) C string, e.g. {@code kylinlogger_version}. */
    private static String takeStaticString(MemorySegment seg) {
        if (seg.equals(MemorySegment.NULL)) {
            return "";
        }
        return seg.reinterpret(Long.MAX_VALUE).getUtf8String(0);
    }

    private static String lastError() {
        try {
            String s = takeString((MemorySegment) LAST_ERROR.invoke());
            return s.isEmpty() ? "unknown error" : s;
        } catch (KylinLoggerException e) {
            throw e;
        } catch (Throwable t) {
            return "unknown error";
        }
    }

    private static void check(int rc) {
        if (rc != OK) {
            throw new KylinLoggerException(lastError());
        }
    }

    private void emit(String level, String component, String message, Map<String, Object> fields) {
        try (Arena arena = Arena.ofConfined()) {
            MemorySegment l = cstr(arena, level);
            MemorySegment c = cstr(arena, component);
            MemorySegment m = cstr(arena, message);
            MemorySegment f = cstr(arena, fields == null ? null : Json.encode(fields));
            int rc = (int) LOG.invoke(handle, l, c, m, f);
            check(rc);
        } catch (KylinLoggerException e) {
            throw e;
        } catch (Throwable t) {
            throw new KylinLoggerException("log failed: " + t);
        }
    }

    public void log(String level, String component, String message, Map<String, Object> fields) {
        emit(level, component, message, fields);
    }

    public void trace(String component, String message) { emit("trace", component, message, null); }
    public void trace(String component, String message, Map<String, Object> fields) { emit("trace", component, message, fields); }
    public void debug(String component, String message) { emit("debug", component, message, null); }
    public void debug(String component, String message, Map<String, Object> fields) { emit("debug", component, message, fields); }
    public void info(String component, String message) { emit("info", component, message, null); }
    public void info(String component, String message, Map<String, Object> fields) { emit("info", component, message, fields); }
    public void warn(String component, String message) { emit("warn", component, message, null); }
    public void warn(String component, String message, Map<String, Object> fields) { emit("warn", component, message, fields); }
    public void error(String component, String message) { emit("error", component, message, null); }
    public void error(String component, String message, Map<String, Object> fields) { emit("error", component, message, fields); }
    public void fatal(String component, String message) { emit("fatal", component, message, null); }
    public void fatal(String component, String message, Map<String, Object> fields) { emit("fatal", component, message, fields); }

    public KylinLogger child(String component) {
        try (Arena arena = Arena.ofConfined()) {
            MemorySegment c = cstr(arena, component);
            MemorySegment h = (MemorySegment) CHILD.invoke(handle, c);
            if (h.equals(MemorySegment.NULL)) {
                throw new KylinLoggerException(lastError());
            }
            return new KylinLogger(h);
        } catch (KylinLoggerException e) {
            throw e;
        } catch (Throwable t) {
            throw new KylinLoggerException("child failed: " + t);
        }
    }

    public void setLevel(String level) {
        try (Arena arena = Arena.ofConfined()) {
            check((int) SET_LEVEL.invoke(handle, cstr(arena, level)));
        } catch (KylinLoggerException e) {
            throw e;
        } catch (Throwable t) {
            throw new KylinLoggerException("setLevel failed: " + t);
        }
    }

    public void flush() {
        try {
            check((int) FLUSH.invoke(handle));
        } catch (KylinLoggerException e) {
            throw e;
        } catch (Throwable t) {
            throw new KylinLoggerException("flush failed: " + t);
        }
    }

    public long queueDropped() {
        try {
            return (long) QUEUE_DROPPED.invoke(handle);
        } catch (Throwable t) {
            throw new KylinLoggerException("queueDropped failed: " + t);
        }
    }

    /** Bind a trace context for the duration of {@code fn} (thread-local push/pop). */
    public <T> T withTrace(String traceId, String spanId, java.util.function.Supplier<T> fn) {
        try (Arena arena = Arena.ofConfined()) {
            check((int) TRACE_PUSH.invoke(cstr(arena, traceId), cstr(arena, spanId)));
        } catch (KylinLoggerException e) {
            throw e;
        } catch (Throwable t) {
            throw new KylinLoggerException("tracePush failed: " + t);
        }
        try {
            return fn.get();
        } finally {
            try {
                TRACE_POP.invoke();
            } catch (Throwable ignored) {
                // best-effort pop
            }
        }
    }

    @Override
    public void close() {
        if (handle != null && !handle.equals(MemorySegment.NULL)) {
            try {
                DESTROY.invoke(handle);
            } catch (Throwable ignored) {
                // best-effort destroy
            }
            handle = MemorySegment.NULL;
        }
    }

    /** Bootstrap the logger. Glue over {@code kylinlogger_create}. */
    public static KylinLogger init(Map<String, Object> options) {
        try (Arena arena = Arena.ofConfined()) {
            MemorySegment json = cstr(arena, Json.encode(options));
            MemorySegment h = (MemorySegment) CREATE.invoke(json);
            if (h.equals(MemorySegment.NULL)) {
                throw new KylinLoggerException(lastError());
            }
            return new KylinLogger(h);
        } catch (KylinLoggerException e) {
            throw e;
        } catch (Throwable t) {
            throw new KylinLoggerException("init failed: " + t);
        }
    }

    public static String coreVersion() {
        try {
            return takeStaticString((MemorySegment) VERSION.invoke());
        } catch (Throwable t) {
            throw new KylinLoggerException("version failed: " + t);
        }
    }

    public static String propagationHeader() {
        try {
            return takeStaticString((MemorySegment) PROP_HEADER.invoke());
        } catch (Throwable t) {
            throw new KylinLoggerException("propagationHeader failed: " + t);
        }
    }

    /** Minimal JSON encoder (glue only). */
    static final class Json {
        static String encode(Map<String, Object> map) {
            StringBuilder b = new StringBuilder("{");
            boolean first = true;
            for (Map.Entry<String, Object> e : map.entrySet()) {
                if (!first) {
                    b.append(',');
                }
                first = false;
                b.append('"').append(escape(e.getKey())).append("\":").append(value(e.getValue()));
            }
            return b.append('}').toString();
        }

        private static String value(Object v) {
            if (v == null) {
                return "null";
            }
            if (v instanceof Number || v instanceof Boolean) {
                return v.toString();
            }
            if (v instanceof Map) {
                @SuppressWarnings("unchecked")
                Map<String, Object> m = (Map<String, Object>) v;
                return encode(m);
            }
            return '"' + escape(v.toString()) + '"';
        }

        private static String escape(String s) {
            StringBuilder b = new StringBuilder(s.length() + 8);
            for (int i = 0; i < s.length(); i++) {
                char ch = s.charAt(i);
                switch (ch) {
                    case '"': b.append("\\\""); break;
                    case '\\': b.append("\\\\"); break;
                    case '\n': b.append("\\n"); break;
                    case '\r': b.append("\\r"); break;
                    case '\t': b.append("\\t"); break;
                    default:
                        if (ch < 0x20) {
                            b.append(String.format("\\u%04x", (int) ch));
                        } else {
                            b.append(ch);
                        }
                }
            }
            return b.toString();
        }
    }
}
