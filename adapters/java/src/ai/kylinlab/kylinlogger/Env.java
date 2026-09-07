package ai.kylinlab.kylinlogger;

import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;

/**
 * Environment seam. The JVM cannot mutate its own process environment
 * (unlike Rust's {@code std::env::set_var}), so every adapter module reads
 * configuration through this class: it checks a run-time override map first
 * and falls back to the real process environment. The conformance runner uses
 * {@link #put}/{@link #remove} to flip env state between E2E cases in-process
 * (mirroring the Rust runner's {@code with_env}); child processes spawned by
 * the runner get the effective values applied via {@link #applyTo}.
 */
public final class Env {

    /** Sentinel stored in the override map for "explicitly removed". */
    private static final String REMOVED = "\u0000KYLIN_ENV_REMOVED";

    private static final ConcurrentHashMap<String, String> OVERRIDES = new ConcurrentHashMap<>();

    private Env() {
    }

    /** Read an env var: override first, then the real process environment. */
    public static String get(String name) {
        String v = OVERRIDES.get(name);
        if (v == null) {
            return System.getenv(name);
        }
        return REMOVED.equals(v) ? null : v;
    }

    /** Override an env var; a null value removes it (falls back to real env). */
    public static void put(String name, String value) {
        if (value == null) {
            OVERRIDES.put(name, REMOVED);
        } else {
            OVERRIDES.put(name, value);
        }
    }

    /** Drop the override so reads fall back to the real process environment. */
    public static void remove(String name) {
        OVERRIDES.remove(name);
    }

    /** Effective value including overrides (used by with_env save/restore). */
    public static String effective(String name) {
        return get(name);
    }

    /** Apply all overrides to a child-process environment map. */
    public static void applyTo(Map<String, String> target) {
        for (Map.Entry<String, String> e : OVERRIDES.entrySet()) {
            if (REMOVED.equals(e.getValue())) {
                target.remove(e.getKey());
            } else {
                target.put(e.getKey(), e.getValue());
            }
        }
    }

    /** Names currently overridden in this process. */
    public static java.util.Set<String> overriddenNames() {
        return OVERRIDES.keySet();
    }
}
