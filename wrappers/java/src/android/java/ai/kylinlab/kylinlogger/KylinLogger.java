package ai.kylinlab.kylinlogger;

import java.io.File;
import java.util.Map;

/**
 * Android backend of the Java wrapper.
 *
 * <p>Same public surface as the JDK 21 {@code java.lang.foreign} backend in
 * {@code src/main/java}, but the C ABI is reached through JNI because Android
 * has no FFM. Glue only: type conversion, handle lifecycle, error-code to
 * exception mapping — no business logic. The Kotlin facade and the samples
 * therefore compile unchanged against either backend.
 *
 * <p>Binary lookup: {@code KYLINLOGGER_JNI_LIB} (file) →
 * {@code KYLINLOGGER_DIR/libkylinlogger_jni.so} → OS loader. The core
 * {@code libkylinlogger.so} is a DT_NEEDED dependency of the JNI bridge and is
 * resolved by the platform loader, so {@code LD_LIBRARY_PATH} must contain the
 * directory that holds both libraries.
 */
public final class KylinLogger implements AutoCloseable {

    public static final class KylinLoggerException extends RuntimeException {
        public KylinLoggerException(String message) {
            super(message);
        }
    }

    private static final int OK = 0;

    static {
        loadNative();
    }

    private long handle;

    private KylinLogger(long handle) {
        this.handle = handle;
    }

    private static void loadNative() {
        String explicit = System.getenv("KYLINLOGGER_JNI_LIB");
        if (explicit != null && !explicit.isBlank()) {
            System.load(new File(explicit).getAbsolutePath());
            return;
        }
        String dir = System.getenv("KYLINLOGGER_DIR");
        if (dir != null && !dir.isBlank()) {
            File candidate = new File(dir, "libkylinlogger_jni.so");
            if (candidate.isFile()) {
                System.load(candidate.getAbsolutePath());
                return;
            }
        }
        System.loadLibrary("kylinlogger_jni");
    }

    private static native String nVersion();

    private static native String nPropagationHeader();

    private static native long nCreate(String optionsJson);

    private static native void nDestroy(long handle);

    private static native int nLog(long handle, String level, String component, String message, String fieldsJson);

    private static native long nChild(long handle, String component);

    private static native int nSetLevel(long handle, String level);

    private static native int nFlush(long handle);

    private static native long nQueueDropped(long handle);

    private static native int nTracePush(String traceId, String spanId);

    private static native int nTracePop();

    private static native String nLastError();

    private static String lastError() {
        try {
            String message = nLastError();
            return message == null || message.isEmpty() ? "unknown error" : message;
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
        try {
            check(nLog(handle, level, component, message,
                    fields == null ? null : Json.encode(fields)));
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
        try {
            long child = nChild(handle, component);
            if (child == 0) {
                throw new KylinLoggerException(lastError());
            }
            return new KylinLogger(child);
        } catch (KylinLoggerException e) {
            throw e;
        } catch (Throwable t) {
            throw new KylinLoggerException("child failed: " + t);
        }
    }

    public void setLevel(String level) {
        try {
            check(nSetLevel(handle, level));
        } catch (KylinLoggerException e) {
            throw e;
        } catch (Throwable t) {
            throw new KylinLoggerException("setLevel failed: " + t);
        }
    }

    public void flush() {
        try {
            check(nFlush(handle));
        } catch (KylinLoggerException e) {
            throw e;
        } catch (Throwable t) {
            throw new KylinLoggerException("flush failed: " + t);
        }
    }

    public long queueDropped() {
        try {
            return nQueueDropped(handle);
        } catch (Throwable t) {
            throw new KylinLoggerException("queueDropped failed: " + t);
        }
    }

    /** Bind a trace context for the duration of {@code fn} (thread-local push/pop). */
    public <T> T withTrace(String traceId, String spanId, java.util.function.Supplier<T> fn) {
        try {
            check(nTracePush(traceId, spanId));
        } catch (KylinLoggerException e) {
            throw e;
        } catch (Throwable t) {
            throw new KylinLoggerException("tracePush failed: " + t);
        }
        try {
            return fn.get();
        } finally {
            try {
                nTracePop();
            } catch (Throwable ignored) {
                // best-effort pop
            }
        }
    }

    @Override
    public void close() {
        if (handle != 0) {
            try {
                nDestroy(handle);
            } catch (Throwable ignored) {
                // best-effort destroy
            }
            handle = 0;
        }
    }

    /** Bootstrap the logger. Glue over {@code kylinlogger_create}. */
    public static KylinLogger init(Map<String, Object> options) {
        try {
            long handle = nCreate(Json.encode(options));
            if (handle == 0) {
                throw new KylinLoggerException(lastError());
            }
            return new KylinLogger(handle);
        } catch (KylinLoggerException e) {
            throw e;
        } catch (Throwable t) {
            throw new KylinLoggerException("init failed: " + t);
        }
    }

    public static String coreVersion() {
        try {
            return nVersion();
        } catch (Throwable t) {
            throw new KylinLoggerException("version failed: " + t);
        }
    }

    public static String propagationHeader() {
        try {
            return nPropagationHeader();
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
