package ai.kylinlab.kylinlogger;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Arrays;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.stream.Stream;

/** Java wrapper smoke — thin glue over the core. Assertions are driven by the
 * shared conformance fixture (KYLIN_CONF_*, injected by `scripts/build.py test`). */
public final class Smoke {
    private static final List<String> FALLBACK_FIELDS = List.of(
            "timestamp", "level", "service", "trace_id", "span_id", "device_id", "logger", "message", "fields");

    private static String env(String key, String fallback) {
        String v = System.getenv(key);
        return (v == null || v.isEmpty()) ? fallback : v;
    }

    public static void main(String[] args) throws Exception {
        String service = env("KYLIN_CONF_SERVICE", "java-conformance");
        List<String> fieldNames = Arrays.asList(env("KYLIN_CONF_FIELDS", String.join(",", FALLBACK_FIELDS)).split(","));
        String secret = env("KYLIN_CONF_SECRET", "s3cret-raw-value-xyz");
        String denyKey = env("KYLIN_CONF_DENY_KEY", "password");
        String mask = env("KYLIN_CONF_MASK", "***");

        if (!"X-Trace-Id".equals(KylinLogger.propagationHeader())) {
            throw new IllegalStateException("propagation header mismatch");
        }
        Path dir = Files.createTempDirectory("kylinlogger-java-smoke-");

        Map<String, Object> opts = new HashMap<>();
        opts.put("service", service);
        opts.put("dest", "file");
        opts.put("log_dir", dir.toString());
        KylinLogger logger = KylinLogger.init(opts);
        try {
            logger.withTrace("a".repeat(32), "b".repeat(16), () -> {
                Map<String, Object> fields = new HashMap<>();
                fields.put(denyKey, secret);
                fields.put("user_id", 42);
                logger.info("component", "user updated", fields);
                return null;
            });
            KylinLogger child = logger.child("scoped");
            child.warn("scoped", "from child");
            child.close();
            logger.flush();
        } finally {
            logger.close();
        }

        String text;
        try (Stream<Path> walk = Files.walk(dir)) {
            List<Path> logs = walk.filter(Files::isRegularFile)
                    .filter(p -> p.getFileName().toString().matches(".*\\.log(\\.\\d+)?$"))
                    .toList();
            if (logs.isEmpty()) {
                throw new IllegalStateException("no log file written");
            }
            StringBuilder sb = new StringBuilder();
            for (Path p : logs) {
                sb.append(Files.readString(p)).append('\n');
            }
            text = sb.toString();
        }
        if (text.contains(secret)) {
            throw new IllegalStateException("RAW SECRET LEAKED in Java wrapper output");
        }
        String first = text.trim().split("\n")[0];
        for (String f : fieldNames) {
            if (!first.contains("\"" + f + "\"")) {
                throw new IllegalStateException("missing envelope field: " + f);
            }
        }
        if (!first.contains("\"service\":\"" + service + "\"")) {
            throw new IllegalStateException("service mismatch");
        }
        if (!first.contains("\"trace_id\":\"" + "a".repeat(32) + "\"")) {
            throw new IllegalStateException("trace_id not bound");
        }
        if (!first.contains("\"span_id\":\"" + "b".repeat(16) + "\"")) {
            throw new IllegalStateException("span_id not bound");
        }
        if (!hasHex16(first, "device_id")) {
            throw new IllegalStateException("device_id not 16-hex");
        }
        if (!first.contains("\"" + denyKey + "\":\"" + mask + "\"")) {
            throw new IllegalStateException("deny-listed field not masked");
        }
        System.out.println("OK — java wrapper: envelope(9) + trace bind + flush + no-leak verified");
    }

    /** True when `line` contains "key":"<16 lowercase hex>". */
    private static boolean hasHex16(String line, String key) {
        String needle = "\"" + key + "\":\"";
        int i = line.indexOf(needle);
        if (i < 0) return false;
        int start = i + needle.length();
        if (start + 16 >= line.length() || line.charAt(start + 16) != '"') return false;
        for (int k = start; k < start + 16; k++) {
            char c = line.charAt(k);
            if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'))) return false;
        }
        return true;
    }

    private Smoke() {
    }
}
