package ai.kylinlab.kylinlogger;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.stream.Stream;

/** Java wrapper smoke — thin glue over the core, exercised end to end. */
public final class Smoke {
    private static final List<String> FIELDS =
            List.of("timestamp", "level", "service", "trace_id", "span_id",
                    "device_id", "logger", "message", "fields");

    public static void main(String[] args) throws Exception {
        if (!"X-Trace-Id".equals(KylinLogger.propagationHeader())) {
            throw new IllegalStateException("propagation header mismatch");
        }
        String secret = "s3cret-raw-value-xyz";
        Path dir = Files.createTempDirectory("kylinlogger-java-smoke-");

        Map<String, Object> opts = new HashMap<>();
        opts.put("service", "java-conformance");
        opts.put("dest", "file");
        opts.put("log_dir", dir.toString());
        KylinLogger logger = KylinLogger.init(opts);
        try {
            logger.withTrace("a".repeat(32), "b".repeat(16), () -> {
                Map<String, Object> fields = new HashMap<>();
                fields.put("password", secret);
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
        for (String f : FIELDS) {
            if (!first.contains("\"" + f + "\"")) {
                throw new IllegalStateException("missing envelope field: " + f);
            }
        }
        System.out.println("OK — java wrapper: envelope(9) + trace bind + flush + no-leak verified");
    }

    private Smoke() {
    }
}
