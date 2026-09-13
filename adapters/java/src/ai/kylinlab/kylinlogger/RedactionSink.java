package ai.kylinlab.kylinlogger;

import java.lang.reflect.Constructor;
import java.lang.reflect.Method;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * redaction-sink — delegates masking of the final envelope to KylinMask
 * {@code logger-v1} (ACR-5, tech_design §4.1/§5.4/§6.4). No local deny-list
 * and no raw fallback exist here: the profile (incl. key_denylist) is read
 * from the KylinMask binary package ({@code KYLINMASK_DIR} — the vendored
 * package pulled from KylinArtifacts, or a dev override), and the engine is
 * KylinMask's published C-FFI core, reached through a JNA facade
 * {@code ai.kylinlab.kylinmask.KylinMask$Engine} supplied on the runtime
 * classpath by the host app / conformance runner (reflection — the adapter
 * itself has zero dependencies). Fail-closed: on any engine/parse error the
 * caller writes a safe {@code ***} placeholder — never the raw envelope.
 *
 * <p>Port of the Rust adapter's {@code redaction_sink.rs}.</p>
 */
public final class RedactionSink {

    private RedactionSink() {
    }

    /** Candidate logger-v1 profile locations, in priority order. */
    static List<Path> profileCandidates() {
        List<Path> out = new ArrayList<>();
        String dir = Env.get("KYLINMASK_DIR");
        if (dir != null && !dir.trim().isEmpty()) {
            out.add(Path.of(dir).resolve("configs").resolve("profiles").resolve("logger-v1.json"));
        }
        String p = Env.get("KYLINMASK_PROFILE");
        if (p != null && !p.trim().isEmpty()) {
            out.add(Path.of(p));
        }
        return out;
    }

    /**
     * Build a KylinMask engine from the first readable logger-v1 profile.
     * Returns null when unavailable OR the profile lacks a structured config —
     * both cases are fail-closed (never a raw passthrough).
     */
    static Object loadEngine() {
        for (Path profile : profileCandidates()) {
            String text;
            try {
                text = Files.readString(profile);
            } catch (Exception e) {
                continue;
            }
            if (!hasStructuredConfig(text)) {
                continue; // mirrors kylinmask Engine::has_structured()
            }
            try {
                Class<?> engineClass = Class.forName("ai.kylinlab.kylinmask.KylinMask$Engine");
                Constructor<?> ctor = engineClass.getConstructor(String.class);
                return ctor.newInstance(text);
            } catch (Throwable t) {
                // class missing, JNA missing, native lib missing, or bad config
                // -> next candidate (all fail-closed)
            }
        }
        return null;
    }

    /** Whether the profile JSON declares a structured (key-based) mode. */
    private static boolean hasStructuredConfig(String profileJson) {
        try {
            Json.Value v = Json.parse(profileJson);
            Json.Value s = v.get("structured");
            return s != null && s.isObject();
        } catch (Exception e) {
            return false;
        }
    }

    /**
     * Owns the resolved masking engine for one Logger instance. Resolved at
     * {@code init()} time so each Logger honors the env state it was created
     * under (deterministic for tests).
     */
    public static final class Redactor {
        private final Object engine;

        public Redactor() {
            this.engine = loadEngine();
        }

        /** Whether a usable structured engine is present. */
        public boolean available() {
            return engine != null;
        }

        /**
         * Mask the whole envelope (fixed fields + nested fields) via KylinMask
         * {@code logger-v1}. Returns null on any engine/parse error — the
         * caller writes the fail-closed placeholder, never the raw envelope.
         */
        public Envelope mask(Envelope env) {
            if (engine == null) {
                return null;
            }
            try {
                Method m = engine.getClass().getMethod("maskJson", String.class);
                Object out = m.invoke(engine, env.toLine());
                if (out == null) {
                    return null;
                }
                return Envelope.fromValue(Json.parse((String) out));
            } catch (Throwable t) {
                return null;
            }
        }
    }

    /**
     * Fail-closed placeholder (ACR-5/SC8): every sensitive surface replaced
     * with {@code ***}, never raw.
     */
    public static Envelope failClosed(Envelope env) {
        Map<String, Json.Value> fields = new LinkedHashMap<>();
        if (env.fields != null && env.fields.isObject()) {
            for (Map.Entry<String, Json.Value> e : env.fields.asObject().entrySet()) {
                fields.put(e.getKey(), Json.Value.ofString("***"));
            }
        }
        Envelope out = new Envelope();
        out.timestamp = env.timestamp;
        out.level = env.level;
        out.service = env.service;
        out.traceId = env.traceId;
        out.spanId = env.spanId;
        out.deviceId = env.deviceId;
        out.logger = env.logger;
        out.message = "***";
        out.fields = Json.Value.ofObject(fields);
        return out;
    }
}
