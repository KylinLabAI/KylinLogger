package ai.kylinlab.kylinlogger;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Locale;

/**
 * path-resolver — unified per-OS log/config dir resolution (contract §12).
 * No hardcoded literals for OS paths; KYLIN_LOG_DIR / KYLIN_CONFIG_DIR
 * override. Port of the Rust adapter's {@code path_resolver.rs}.
 */
public final class PathResolver {

    private static volatile String testModeRunId;

    private PathResolver() {
    }

    /** Deterministic per-process run id for test-mode redirects. */
    public static String testModeRunId() {
        if (testModeRunId == null) {
            String v = Env.get("KYLIN_TEST_RUN_ID");
            testModeRunId = (v != null && !v.trim().isEmpty())
                    ? v
                    : "run-" + System.currentTimeMillis() + "-" + ProcessHandle.current().pid();
        }
        return testModeRunId;
    }

    /** Best-effort home directory. */
    static Path homeDir() {
        String v = Env.get("USERPROFILE");
        if (v == null || v.isEmpty()) {
            v = Env.get("HOME");
        }
        return (v == null || v.isEmpty()) ? Path.of(".") : Path.of(v);
    }

    static boolean isWindows() {
        return osName().startsWith("win");
    }

    static boolean isMac() {
        return osName().startsWith("mac");
    }

    private static String osName() {
        return System.getProperty("os.name", "").toLowerCase(Locale.ROOT);
    }

    /** Root directory for all kylinlogger log output. */
    public static Path defaultLogRoot() {
        // Test-mode redirect has the highest priority (contract §6.7): all
        // writes go to a run-scoped temp dir, never a real log dir.
        if (isTestMode()) {
            return Path.of(System.getProperty("java.io.tmpdir"))
                    .resolve("kylinlogger").resolve(testModeRunId());
        }
        String dir = Env.get("KYLIN_LOG_DIR");
        if (dir != null && !dir.trim().isEmpty()) {
            return Path.of(dir);
        }
        if (isWindows()) {
            String base = Env.get("LOCALAPPDATA");
            if (base == null || base.isEmpty()) {
                base = homeDir().toString();
            }
            return Path.of(base).resolve("kylinlogger").resolve("logs");
        }
        if (isMac()) {
            return homeDir().resolve("Library").resolve("Logs").resolve("kylinlogger");
        }
        return homeDir().resolve(".kylinlogger").resolve("logs");
    }

    /** Per-service log directory. */
    public static Path logDir(String service) {
        return defaultLogRoot().resolve(service);
    }

    /** Config directory (device_id persistence, etc.). */
    public static Path configDir() {
        String dir = Env.get("KYLIN_CONFIG_DIR");
        if (dir != null && !dir.trim().isEmpty()) {
            return Path.of(dir);
        }
        if (isWindows()) {
            String base = Env.get("LOCALAPPDATA");
            if (base == null || base.isEmpty()) {
                base = homeDir().toString();
            }
            return Path.of(base).resolve("kylinlogger").resolve("config");
        }
        return homeDir().resolve(".kylinlogger");
    }

    /** Ensure a directory exists (best-effort; never throws to the caller). */
    public static void ensureDir(Path dir) {
        try {
            Files.createDirectories(dir);
        } catch (Exception ignored) {
            // best-effort
        }
    }

    /** Whether KYLIN_TEST_MODE=1 (run-scoped temp redirection). */
    public static boolean isTestMode() {
        String v = Env.get("KYLIN_TEST_MODE");
        return "1".equals(v);
    }
}
