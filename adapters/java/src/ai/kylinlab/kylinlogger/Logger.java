package ai.kylinlab.kylinlogger;

import java.nio.file.Path;
import java.util.Locale;
import java.util.Map;
import java.util.function.Consumer;

/**
 * adapter — public API surface of the KylinLogger Java adapter.
 *
 * <p>One-line adoption: {@link #init} returns a {@link Logger} whose log
 * statements are identical to the wrapped native logger's, so existing app
 * calls keep working unchanged (ACR-9). The pipeline is:</p>
 *
 * <pre>gate -&gt; envelope -&gt; async-queue -&gt; redaction-sink -&gt; destinations</pre>
 *
 * <p>Every failure on the log path is fail-closed: a safe placeholder
 * ({@code ***}) or a drop — never raw sensitive data, never a crash.
 * Port of the Rust adapter's {@code adapter.rs}.</p>
 */
public final class Logger {

    /** Bootstrap options (mirror of {@code adapters/ts/src/index.ts} InitOptions). */
    public static final class InitOptions {
        /** Logical service name, cross-process constant (required). */
        public String service;
        /** Severity gate override ('trace'..'fatal'); default resolved from env. */
        public String level;
        /** KYLIN_LOG_DEST override: 'file' | 'console' | comma-combined. */
        public String dest;
        /** KYLIN_LOG_DIR override. */
        public Path logDir;
        /** KYLIN_TEST_MODE override; test runs redirect to temp. */
        public Boolean testMode;
    }

    /** Shared runtime state for one Logger (and its children). */
    private static final class Inner {
        final String service;
        volatile String gate;
        final AsyncQueue queue;

        Inner(String service, String gate, AsyncQueue queue) {
            this.service = service;
            this.gate = gate;
            this.queue = queue;
        }
    }

    private final Inner state;
    /** Fixed component for child loggers; null on the root logger. */
    private final String fixedComponent;

    private Logger(Inner state, String fixedComponent) {
        this.state = state;
        this.fixedComponent = fixedComponent;
    }

    /** Detect container environments (contract §11). Env-driven; overridable. */
    public static boolean detectContainer() {
        String forced = Env.get("KYLIN_CONTAINER");
        if (forced != null) {
            String v = forced.trim().toLowerCase(Locale.ROOT);
            return v.equals("1") || v.equals("true");
        }
        return Env.get("KUBERNETES_SERVICE_HOST") != null
                || Env.get("DOCKER_CONTAINER") != null;
    }

    private static Inner buildInner(InitOptions opts) {
        String service = (opts.service == null || opts.service.trim().isEmpty())
                ? "unknown" : opts.service.trim();
        boolean testMode = opts.testMode != null
                ? opts.testMode
                : "1".equals(Env.get("KYLIN_TEST_MODE"));
        boolean containerMode = detectContainer();
        String dest = opts.dest != null
                ? opts.dest
                : (Env.get("KYLIN_LOG_DEST") == null ? "" : Env.get("KYLIN_LOG_DEST"));
        Path logDir = opts.logDir;
        if (logDir == null) {
            String d = Env.get("KYLIN_LOG_DIR");
            if (d != null && !d.trim().isEmpty()) {
                logDir = Path.of(d);
            }
        }

        Destinations.DestConfig cfg = new Destinations.DestConfig();
        cfg.dest = dest;
        cfg.service = service;
        cfg.logDir = logDir;
        cfg.testMode = testMode;
        cfg.containerMode = containerMode;
        cfg.rotation = Destinations.DEFAULT_ROTATION;
        Destinations destinations = new Destinations(cfg);

        // Redactor is resolved NOW: env state at init time decides fail-closed
        // behavior deterministically (no global cache -> tests can flip env).
        RedactionSink.Redactor redactor = new RedactionSink.Redactor();
        AsyncQueue queue = new AsyncQueue(new Consumer<Envelope>() {
            @Override
            public void accept(Envelope env) {
                Envelope out = redactor.mask(env);
                if (out == null) {
                    out = RedactionSink.failClosed(env); // never the raw envelope
                }
                destinations.write(out);
            }
        }, AsyncQueue.DEFAULT_CAPACITY);

        String effective = LevelGate.resolveEffective(Env.get("KYLIN_LOG_LEVEL"), opts.level);
        // Pre-load device_id so the first log call never blocks (ACR-4).
        DeviceId.current();

        return new Inner(service, effective, queue);
    }

    /**
     * One-line bootstrap. Returns a Logger; init failure is non-fatal — the
     * caller gets a degraded Logger that silently drops (fail-closed, never
     * raw, never crashes; ACR-9).
     */
    public static Logger init(InitOptions opts) {
        try {
            return new Logger(buildInner(opts), null);
        } catch (Throwable t) {
            return new Logger(null, null); // degraded: silent-drop (fail-closed)
        }
    }

    private void emit(String level, String component, String message,
                      Map<String, Json.Value> fields) {
        Inner st = state;
        if (st == null) {
            return; // degraded: silent-drop (fail-closed, never raw)
        }
        String std = LevelGate.mapNative(level);
        if (!LevelGate.passes(std, st.gate)) {
            return; // silent drop below the gate
        }
        TraceContext.TraceCtx ctx = TraceContext.current();
        String comp = fixedComponent != null ? fixedComponent : (component == null ? "" : component);
        Envelope env = Envelope.assemble(
                std,
                st.service,
                comp,
                message == null ? "" : message,
                fields,
                ctx != null ? ctx.traceId : null,
                ctx != null ? ctx.spanId : null,
                DeviceId.current());
        st.queue.enqueue(env); // never blocks (ACR-8)
    }

    public void log(String level, String component, String message,
                    Map<String, Json.Value> fields) {
        emit(level, component, message, fields);
    }

    public void log(String level, String component, String message) {
        emit(level, component, message, null);
    }

    public void trace(String component, String message, Map<String, Json.Value> fields) {
        emit("trace", component, message, fields);
    }

    public void trace(String component, String message) {
        emit("trace", component, message, null);
    }

    public void debug(String component, String message, Map<String, Json.Value> fields) {
        emit("debug", component, message, fields);
    }

    public void debug(String component, String message) {
        emit("debug", component, message, null);
    }

    public void info(String component, String message, Map<String, Json.Value> fields) {
        emit("info", component, message, fields);
    }

    public void info(String component, String message) {
        emit("info", component, message, null);
    }

    public void warn(String component, String message, Map<String, Json.Value> fields) {
        emit("warn", component, message, fields);
    }

    public void warn(String component, String message) {
        emit("warn", component, message, null);
    }

    public void error(String component, String message, Map<String, Json.Value> fields) {
        emit("error", component, message, fields);
    }

    public void error(String component, String message) {
        emit("error", component, message, null);
    }

    public void fatal(String component, String message, Map<String, Json.Value> fields) {
        emit("fatal", component, message, fields);
    }

    public void fatal(String component, String message) {
        emit("fatal", component, message, null);
    }

    /**
     * Run {@code f} with trace_id/span_id bound for the duration of the call
     * (thread-local carrier; ACR-3).
     */
    public void withTrace(String traceId, String spanId, Runnable f) {
        TraceContext.withTrace(traceId, spanId, f);
    }

    /** Child logger with a fixed component name (shares the pipeline state). */
    public Logger child(String component) {
        return new Logger(state, component);
    }

    public void setLevel(String level) {
        Inner st = state;
        if (st != null) {
            st.gate = LevelGate.resolveEffective(Env.get("KYLIN_LOG_LEVEL"), level);
        }
    }

    /** Flush: wait until the queue is drained and the worker is idle. */
    public void flush() {
        Inner st = state;
        if (st != null) {
            st.queue.flush();
        }
    }

    public AsyncQueue.QueueStats queueStats() {
        Inner st = state;
        return st != null
                ? st.queue.stats()
                : new AsyncQueue.QueueStats(0, 0, 0);
    }

    /** Current service name (never null; defaults to "unknown"). */
    public String service() {
        Inner st = state;
        return st != null ? st.service : "unknown";
    }
}
