package ai.kylinlab.kylinlogger;

import java.util.Locale;

/**
 * level-gate — six-tier severity vocabulary + per-environment gates (ACR-2).
 * Port of the Rust adapter's {@code level_gate.rs}.
 */
public final class LevelGate {

    /** Canonical six-tier vocabulary (contract §2.1), most-verbose first. */
    public static final String[] LEVELS = {"TRACE", "DEBUG", "INFO", "WARN", "ERROR", "FATAL"};

    /** Native-level synonyms accepted by {@link #mapNative}. */
    private static final String[][] SYNONYMS = {
        {"TRACE", "TRACE"},
        {"DBG", "DEBUG"},
        {"VERBOSE", "DEBUG"},
        {"NOTICE", "INFO"},
        {"ERR", "ERROR"},
        {"CRIT", "FATAL"},
    };

    private LevelGate() {
    }

    private static int rank(String level) {
        if (level == null) {
            return 2;
        }
        for (int i = 0; i < LEVELS.length; i++) {
            if (LEVELS[i].equalsIgnoreCase(level)) {
                return i;
            }
        }
        return 2;
    }

    /** Map a native level string to the nearest six-tier level; never invents a tier. */
    public static String mapNative(String nativeLevel) {
        String up = nativeLevel == null ? "" : nativeLevel.toUpperCase(Locale.ROOT);
        for (String l : LEVELS) {
            if (l.equals(up)) {
                return l;
            }
        }
        for (String[] syn : SYNONYMS) {
            if (up.contains(syn[0])) {
                return syn[1];
            }
        }
        if (up.contains("DEBUG") || up.contains("VERBOSE")) {
            return "DEBUG";
        }
        if (up.contains("INFO") || up.contains("NOTICE")) {
            return "INFO";
        }
        if (up.contains("WARN")) {
            return "WARN";
        }
        if (up.contains("ERROR") || up.contains("ERR")) {
            return "ERROR";
        }
        if (up.contains("FATAL") || up.contains("CRIT")) {
            return "FATAL";
        }
        return "INFO";
    }

    /** Level gate: does {@code level} pass the effective gate? */
    public static boolean passes(String level, String effective) {
        return rank(level) >= rank(effective);
    }

    /** Per-environment default gate (dev=TRACE/DEBUG, test=DEBUG, prod=INFO). */
    public static String envDefault(String env) {
        String v = env == null ? "" : env.toLowerCase(Locale.ROOT);
        if (v.equals("dev") || v.equals("development")) {
            return "TRACE";
        }
        if (v.equals("test")) {
            return "DEBUG";
        }
        return "INFO";
    }

    /** Resolve effective gate: env > explicit > env-derived default. */
    public static String resolveEffective(String envLevel, String explicit) {
        if (envLevel != null) {
            String t = envLevel.trim();
            if (!t.isEmpty()) {
                return mapNative(t);
            }
        }
        if (explicit != null) {
            String t = explicit.trim();
            if (!t.isEmpty()) {
                return mapNative(t);
            }
        }
        return envDefault(Env.get("KYLIN_ENV"));
    }
}
