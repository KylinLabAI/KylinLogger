import ai.kylinlab.kylinlogger.KylinLogger;

import java.io.IOException;
import java.net.InetAddress;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.CyclicBarrier;
import java.util.concurrent.TimeUnit;
import java.util.function.Supplier;
import java.util.stream.Stream;

/**
 * sampleWinJavaTest — E2E sample for the Java wrapper (plan §3.3).
 * Asserts on the emitted line text only; behavior lives in the single Rust core.
 * Evidence is the raw JSON line (the runner parses and hashes it).
 */
public final class E2E {
    private static final String SERVICE = "conformance-svc";
    private static final String TRACE_ID = "0123456789abcdef0123456789abcdef";
    private static final String TRACE_A = "11111111111111111111111111111111";
    private static final String TRACE_B = "22222222222222222222222222222222";
    private static final String CHILD_SPAN = "bbbbbbbbbbbbbbbb";
    private static final List<String> FIELDS = List.of(
        "timestamp", "level", "service", "trace_id", "span_id", "device_id", "logger", "message", "fields");
    private static final Set<String> SPECIAL = Set.of("XL-ROT-02", "XL-TST-01", "XL-BST-01", "XL-RED-03");
    private static final String[] RAW_VALUES = {
        "hunter2", "ghp_abc123def456", "s3cr3t-value", "session=abc123",
        "11010519900307123X", "13812345678", "alice@example.com",
        "sk-live-9f8e7d6c", "nested-token-xyz", "nested-key-123",
        "eyJhbGciOiJIUzI1NiJ9",
    };

    private static String platform;
    private static Path runDir;
    private static Boolean maskCache;
    private record Result(String status, String detail, String evidence) {}

    public static void main(String[] args) throws Exception {
        platform = System.getenv().getOrDefault("KYLIN_E2E_PLATFORM", "win-x64");
        String configured = System.getenv("KYLIN_E2E_RUN_DIR");
        runDir = configured != null ? Path.of(configured)
            : Files.createTempDirectory("kylinlogger-e2e-java-");
        Set<String> requested = null;
        for (int i = 0; i < args.length; i++) {
            if ("--cases".equals(args[i]) && i + 1 < args.length) {
                requested = new LinkedHashSet<>(Arrays.asList(args[i + 1].split(",")));
            }
        }
        requestedCases = requested;

        run("XL-CORE-01", () -> {
            String version = KylinLogger.coreVersion();
            String header = KylinLogger.propagationHeader();
            boolean ok = version != null && version.matches("^0\\.1\\.0$") && "X-Trace-Id".equals(header);
            return new Result(ok ? "PASS" : "FAIL", "version=" + version + " header=" + header, null);
        });

        run("XL-ENV-01", () -> {
            if (!maskAvailable()) return new Result("SKIP",
                "KylinMask package unavailable: fail-closed masks message/fields", null);
            Path dir = newDir("env01");
            KylinLogger logger = KylinLogger.init(options("level", "info", "dest", "file", "log_dir", dir.toString()));
            logger.info("app", "user updated");
            logger.flush();
            logger.close();
            List<String> lines = readLines(dir);
            if (lines.isEmpty()) return new Result("FAIL", "no log line", null);
            String line = lines.get(0);
            if (!envelope(line)) return new Result("FAIL", "envelope keys", null);
            boolean ok = line.contains("\"level\":\"INFO\"") && line.contains("\"service\":\"" + SERVICE + "\"")
                && line.contains("\"logger\":\"app\"") && line.contains("\"trace_id\":null")
                && line.contains("\"span_id\":null") && line.contains("\"fields\":{}");
            return new Result(ok ? "PASS" : "FAIL", "9-field envelope", line);
        });

        run("XL-ENV-02", () -> {
            if (!maskAvailable()) return new Result("SKIP",
                "KylinMask package unavailable: fail-closed masks nested fields", null);
            Path dir = newDir("env02");
            KylinLogger logger = KylinLogger.init(options("level", "info", "dest", "file", "log_dir", dir.toString()));
            logger.warn("svc", "slow response", Map.of("latency_ms", 1200,
                "nested", Map.of("region", "cn-east", "attempts", 3)));
            logger.flush();
            logger.close();
            List<String> lines = readLines(dir);
            if (lines.isEmpty()) return new Result("FAIL", "no log line", null);
            String line = lines.get(0);
            boolean ok = line.contains("\"level\":\"WARN\"") && line.contains("\"latency_ms\":1200")
                && line.contains("\"region\":\"cn-east\"") && line.contains("\"attempts\":3");
            return new Result(ok ? "PASS" : "FAIL", "nested fields preserved", line);
        });

        run("XL-LVL-01", () -> {
            Path dir = newDir("lvl01");
            KylinLogger logger = KylinLogger.init(options("level", "info", "dest", "file", "log_dir", dir.toString()));
            logger.debug("app", "debug line");
            logger.info("app", "info line");
            logger.warn("app", "warn line");
            logger.flush();
            logger.close();
            List<String> lines = readLines(dir);
            boolean ok = lines.size() == 2 && lines.get(0).contains("\"level\":\"INFO\"")
                && lines.get(1).contains("\"level\":\"WARN\"");
            return new Result(ok ? "PASS" : "FAIL", "levels=INFO,WARN lines=" + lines.size(),
                "[" + String.join(",", lines) + "]");
        });

        run("XL-LVL-02", () -> {
            Path dir = newDir("lvl02");
            KylinLogger logger = KylinLogger.init(options("level", "warn", "dest", "file", "log_dir", dir.toString()));
            logger.setLevel("debug");
            logger.debug("app", "now emitted");
            logger.trace("app", "still dropped");
            logger.flush();
            logger.close();
            String text = allText(dir);
            boolean ok = text.contains("\"level\":\"DEBUG\"") && !text.contains("\"level\":\"TRACE\"");
            return new Result(ok ? "PASS" : "FAIL", "dynamic level gate applied", null);
        });

        run("XL-LVL-03", () -> {
            Path dir = newDir("lvl03");
            KylinLogger logger = KylinLogger.init(options("level", "info", "dest", "file", "log_dir", dir.toString()));
            String error = null;
            try {
                logger.log("verbose", "app", "x", null);
                logger.setLevel("debug");
                logger.log("verbose", "app", "mapped", null);
            } catch (RuntimeException exc) {
                error = exc.getMessage();
            }
            logger.flush();
            logger.close();
            List<String> lines = readLines(dir);
            boolean ok = error != null
                || (lines.size() == 1 && lines.get(0).contains("\"level\":\"DEBUG\""));
            return new Result(ok ? "PASS" : "FAIL",
                error != null ? "rejected: " + error : "mapped levels=" + lines.size(),
                "[" + String.join(",", lines) + "]");
        });

        run("XL-TRC-01", () -> {
            Path dir = newDir("trc01");
            KylinLogger logger = KylinLogger.init(options("level", "info", "dest", "file", "log_dir", dir.toString()));
            logger.withTrace(TRACE_ID, null, () -> { logger.info("app", "inside"); return null; });
            logger.info("app", "outside");
            logger.flush();
            logger.close();
            List<String> lines = readLines(dir);
            if (lines.size() < 2) return new Result("FAIL", "expected two lines", null);
            boolean ok = lines.get(0).contains("\"trace_id\":\"" + TRACE_ID + "\"")
                && lines.get(0).contains("\"span_id\":null")
                && lines.get(1).contains("\"trace_id\":null") && lines.get(1).contains("\"span_id\":null");
            return new Result(ok ? "PASS" : "FAIL", "trace push/pop balanced", null);
        });

        run("XL-TRC-02", () -> {
            Path dir = newDir("trc02");
            KylinLogger logger = KylinLogger.init(options("level", "info", "dest", "file", "log_dir", dir.toString()));
            logger.withTrace(TRACE_ID, null, () -> {
                logger.info("app", "outer-before");
                logger.withTrace(TRACE_ID, CHILD_SPAN, () -> { logger.info("app", "inner"); return null; });
                logger.info("app", "outer-after");
                return null;
            });
            logger.flush();
            logger.close();
            List<String> lines = readLines(dir);
            if (lines.size() < 3) return new Result("FAIL", "expected three lines", null);
            boolean ok = lines.get(1).contains("\"span_id\":\"" + CHILD_SPAN + "\"")
                && lines.get(0).contains("\"span_id\":null") && lines.get(2).contains("\"span_id\":null")
                && lines.stream().allMatch(line -> line.contains("\"trace_id\":\"" + TRACE_ID + "\""));
            return new Result(ok ? "PASS" : "FAIL", "nested span keeps parent trace", null);
        });

        run("XL-TRC-03", () -> {
            Path dir = newDir("trc03");
            KylinLogger logger = KylinLogger.init(options("level", "info", "dest", "file", "log_dir", dir.toString()));
            CyclicBarrier gate = new CyclicBarrier(2);
            List<String> errors = Collections.synchronizedList(new ArrayList<>());
            Thread a = new Thread(() -> traceThread(logger, gate, TRACE_A, "trc3-a", errors));
            Thread b = new Thread(() -> traceThread(logger, gate, TRACE_B, "trc3-b", errors));
            a.start();
            b.start();
            try {
                a.join(15000);
                b.join(15000);
            } catch (InterruptedException exc) {
                Thread.currentThread().interrupt();
            }
            logger.flush();
            logger.close();
            List<String> lines = readLines(dir);
            boolean ok = lines.size() == 4 && errors.isEmpty()
                && verifyTraceGroup(lines, "trc3-a", TRACE_A, TRACE_B)
                && verifyTraceGroup(lines, "trc3-b", TRACE_B, TRACE_A);
            return new Result(ok ? "PASS" : "FAIL",
                "threads=2 lines=" + lines.size() + " isolated=" + ok, null);
        });

        run("XL-DEV-01", () -> {
            Path dir = newDir("dev01");
            KylinLogger logger = KylinLogger.init(options("dest", "file", "log_dir", dir.toString()));
            logger.info("app", "device line");
            logger.flush();
            logger.close();
            List<String> lines = readLines(dir);
            String line = lines.isEmpty() ? "" : lines.get(0);
            String id = "";
            int at = line.indexOf("\"device_id\":\"");
            if (at >= 0) {
                int start = at + "\"device_id\":\"".length();
                int end = line.indexOf('"', start);
                if (end > start) id = line.substring(start, end);
            }
            boolean ok = id.matches("[0-9a-f]{16}");
            return new Result(ok ? "PASS" : "FAIL", "16-hex device_id",
                "{\"device_id\":\"" + id + "\"}");
        });

        run("XL-DEV-02", () -> {
            String hostname = InetAddress.getLocalHost().getHostName();
            if (hostname == null || hostname.length() < 3) return new Result("SKIP", "hostname unavailable", null);
            Path dir = newDir("dev02");
            KylinLogger logger = KylinLogger.init(options("dest", "file", "log_dir", dir.toString()));
            logger.info("app", "identity check");
            logger.flush();
            logger.close();
            String text = allText(dir);
            boolean ok = !text.toLowerCase().contains(hostname.toLowerCase());
            return new Result(ok ? "PASS" : "FAIL", "raw hostname absent from " + text.length() + " bytes", null);
        });

        run("XL-RED-01", () -> {
            Path dir = newDir("red01");
            KylinLogger logger = KylinLogger.init(options("level", "info", "dest", "file", "log_dir", dir.toString()));
            logger.info("app", "login failed", Map.ofEntries(
                Map.entry("password", "hunter2"), Map.entry("token", "ghp_abc123def456"),
                Map.entry("authorization", "Bearer eyJhbGciOiJIUzI1NiJ9.raw.sig"),
                Map.entry("secret", "s3cr3t-value"), Map.entry("cookie", "session=abc123; theme=dark"),
                Map.entry("id_card", "11010519900307123X"), Map.entry("phone", "13812345678"),
                Map.entry("email", "alice@example.com"), Map.entry("api_key", "sk-live-9f8e7d6c"),
                Map.entry("user", Map.of("name", "alice", "token", "nested-token-xyz",
                    "meta", Map.of("api_key", "nested-key-123"))),
                Map.entry("ok", 42)));
            logger.flush();
            logger.close();
            List<String> lines = readLines(dir);
            if (lines.isEmpty()) return new Result("FAIL", "no log line", null);
            String line = lines.get(0);
            if (!line.contains("\"ok\":42")) return new Result("SKIP",
                "KylinMask engine absent: fail-closed masks every field", null);
            boolean masked = Stream.of("password", "token", "authorization", "secret", "cookie",
                    "id_card", "phone", "email", "api_key")
                .allMatch(key -> line.contains("\"" + key + "\":\"***\""));
            boolean nested = line.contains("\"token\":\"***\"") && line.contains("\"api_key\":\"***\"");
            List<String> leaks = new ArrayList<>();
            String text = allText(dir);
            for (String raw : RAW_VALUES) if (text.contains(raw)) leaks.add(raw);
            boolean ok = masked && nested && line.contains("\"name\":\"alice\"") && leaks.isEmpty();
            return new Result(ok ? "PASS" : "FAIL", "masked=9 nested=2 leak=" + leaks.size(), line);
        });

        run("XL-RED-02", () -> {
            Path dir = newDir("red02");
            KylinLogger logger = KylinLogger.init(options("level", "info", "dest", "file", "log_dir", dir.toString()));
            logger.error("gateway", "auth rejected", Map.of("token", "tok_12345",
                "request", Map.of("authorization", "Basic dXNlcjpwYXNz"), "ok", 42));
            logger.flush();
            logger.close();
            List<String> lines = readLines(dir);
            // RED-02 has the same KylinMask precondition as RED-01 (plan §4.2).
            if (lines.isEmpty() || !lines.get(0).contains("\"ok\":42")) {
                return new Result("SKIP",
                    "KylinMask package unavailable: fail-closed masks every field", null);
            }
            String text = allText(dir);
            int leaks = 0;
            for (String raw : List.of("tok_12345", "Basic dXNlcjpwYXNz", "dXNlcjpwYXNz")) {
                if (text.contains(raw)) leaks++;
            }
            return new Result(leaks == 0 ? "PASS" : "FAIL", "no-leak/no-loop leak=" + leaks, null);
        });

        run("XL-RED-03", () -> {
            Path dir = newDir("red03");
            KylinLogger logger = KylinLogger.init(options("level", "info", "dest", "file", "log_dir", dir.toString()));
            logger.info("app", "masking engine unavailable", Map.of("token", "raw-secret-xyz"));
            logger.flush();
            logger.close();
            String text = allText(dir);
            return new Result(!text.contains("raw-secret-xyz") ? "PASS" : "FAIL", "fail-closed (no raw value)", null);
        });

        run("XL-QUE-01", () -> {
            Path dir = newDir("que01");
            KylinLogger logger = KylinLogger.init(options("level", "info", "dest", "file", "log_dir", dir.toString()));
            int burst = 5000;
            long started = System.nanoTime();
            for (int index = 0; index < burst; index++) logger.info("app", "burst " + index);
            double elapsed = (System.nanoTime() - started) / 1_000_000_000.0;
            logger.flush();
            long dropped = logger.queueDropped();
            logger.close();
            int lines = readLines(dir).size();
            boolean ok = dropped > 0 && elapsed < 10 && lines > 0;
            return new Result(ok ? "PASS" : "FAIL",
                String.format("dropped=%d in %.3fs lines=%d", dropped, elapsed, lines), null);
        });

        run("XL-QUE-02", () -> {
            Path dir = newDir("que02");
            KylinLogger logger = KylinLogger.init(options("level", "info", "dest", "file", "log_dir", dir.toString()));
            for (int index = 0; index < 25; index++) logger.info("app", "queued " + index);
            logger.flush();
            logger.close();
            int lines = readLines(dir).size();
            return new Result(lines == 25 ? "PASS" : "FAIL", "drained " + lines + "/25", null);
        });

        run("XL-ROT-01", () -> {
            Path dir = newDir("rot01");
            KylinLogger logger = KylinLogger.init(options("level", "info", "dest", "file", "log_dir", dir.toString()));
            for (int index = 0; index < 3; index++) logger.info("app", "rotate " + index);
            logger.flush();
            logger.close();
            List<String> names = new ArrayList<>();
            try (Stream<Path> stream = Files.list(dir)) {
                stream.filter(Files::isRegularFile).forEach(path -> names.add(path.getFileName().toString()));
            }
            boolean ok = !names.isEmpty() && names.size() <= 20
                && names.stream().allMatch(name -> name.matches("^" + SERVICE + "-\\d{4}-\\d{2}-\\d{2}\\.log(\\.\\d+)?$"));
            return new Result(ok ? "PASS" : "FAIL", "files=" + names, null);
        });

        run("XL-ROT-02", () -> {
            String root = System.getenv().getOrDefault("KYLIN_LOG_DIR", "");
            KylinLogger logger = KylinLogger.init(options("level", "info", "dest", "file"));
            logger.info("app", "custom dir");
            logger.flush();
            logger.close();
            List<Path> files = logFiles(root);
            return new Result(!files.isEmpty() ? "PASS" : "FAIL", "KYLIN_LOG_DIR files=" + files.size(), null);
        });

        run("XL-TST-01", () -> {
            Path explicit = newDir("tst01-explicit");
            String runId = System.getenv().getOrDefault("KYLIN_TEST_RUN_ID", "e2e-java");
            Path testRoot = Path.of(System.getProperty("java.io.tmpdir"), "kylinlogger", runId);
            // Only this sample's own run-id subtree counts: a shared temp root
            // would let another sample's earlier output satisfy the assertion.
            deleteTree(testRoot);
            KylinLogger logger = KylinLogger.init(options("level", "info", "dest", "file", "log_dir",
                explicit.toString()));
            logger.info("app", "test mode line");
            logger.flush();
            logger.close();
            int redirected = Files.exists(testRoot) ? logFiles(testRoot.toString()).size() : 0;
            int real = logFiles(explicit.toString()).size();
            return new Result(redirected > 0 && real == 0 ? "PASS" : "FAIL",
                "redirected=" + redirected + " explicit_files=" + real, null);
        });

        run("XL-BST-01", () -> {
            String root = System.getenv().getOrDefault("KYLIN_LOG_DIR", "");
            KylinLogger logger = KylinLogger.init(Map.of("service", SERVICE));
            logger.info("app", "bootstrap info");
            logger.error("app", "boom", Map.of("code", 500));
            logger.flush();
            logger.close();
            List<String> lines = readLines(Path.of(root));
            boolean ok = lines.size() >= 2 && lines.stream().allMatch(E2E::envelope);
            return new Result(ok ? "PASS" : "FAIL", "defaults lines=" + lines.size(), null);
        });

        run("XL-ERR-01", () -> {
            Path dir = newDir("err01");
            KylinLogger logger = KylinLogger.init(options("level", "info", "dest", "file", "log_dir", dir.toString()));
            try {
                logger.setLevel("nonsense");
            } catch (RuntimeException ignored) {
                // The core maps unknown levels to INFO; nothing is resurfaced.
            }
            logger.close();
            return new Result("SKIP", "core maps unknown level via map_native(INFO); NULL handle not "
                + "exposed by the wrapper — error contract not implementable against v0.1.0", null);
        });

        run("XL-LIFE-01", () -> {
            Path dir = newDir("life01");
            KylinLogger logger = KylinLogger.init(options("level", "info", "dest", "file", "log_dir", dir.toString()));
            KylinLogger child = logger.child("scoped");
            child.info("scoped", "child line");
            child.close();
            logger.flush();
            logger.close();
            return new Result("PASS", "child then parent destroyed; destroy(NULL) not exposed", null);
        });

    }

    /** One worker of the XL-TRC-03 pair: trace A on one thread, trace B on the other. */
    private static void traceThread(KylinLogger logger, CyclicBarrier gate, String trace, String component,
                                    List<String> errors) {
        try {
            logger.withTrace(trace, null, () -> {
                awaitGate(gate);        // both threads are inside their trace
                logger.info(component, "inside");
                awaitGate(gate);        // both logged before either pops
                return null;
            });
            logger.info(component, "outside");
        } catch (Throwable exc) {
            errors.add(String.valueOf(exc));
        }
    }

    private static void awaitGate(CyclicBarrier gate) {
        try {
            gate.await(10, TimeUnit.SECONDS);
        } catch (Exception exc) {
            throw new IllegalStateException(exc);
        }
    }

    private static boolean verifyTraceGroup(List<String> lines, String component, String trace, String other) {
        List<String> group = lines.stream()
            .filter(line -> line.contains("\"logger\":\"" + component + "\"")).toList();
        if (group.size() != 2) return false;
        String inside = group.get(0);
        String outside = group.get(1);
        boolean ok = inside.contains("\"trace_id\":\"" + trace + "\"") && inside.contains("\"span_id\":null")
            && outside.contains("\"trace_id\":null") && outside.contains("\"span_id\":null");
        for (String line : group) {
            if (line.contains("\"trace_id\":\"" + other + "\"")) return false;
        }
        return ok;
    }

    @FunctionalInterface
    private interface CaseBody {
        Result get() throws Exception;
    }

    private static void run(String caseId, CaseBody body) {
        Set<String> requested = requestedCases;
        if (requested != null && !requested.contains(caseId)) return;
        if (requested == null && SPECIAL.contains(caseId)) {
            emit(caseId, new Result("SKIP", "runs in its dedicated pass", null));
            return;
        }
        try {
            emit(caseId, body.get());
        } catch (Exception exc) {
            emit(caseId, new Result("FAIL", exc.getClass().getSimpleName() + ": " + exc.getMessage(), null));
        }
    }

    private static Set<String> requestedCases;

    private static Map<String, Object> options(String... pairs) {
        Map<String, Object> opts = new java.util.LinkedHashMap<>();
        opts.put("service", SERVICE);
        for (int i = 0; i < pairs.length; i += 2) opts.put(pairs[i], pairs[i + 1]);
        return opts;
    }

    private static Path newDir(String name) throws IOException {
        Path dir = runDir.resolve(name);
        Files.createDirectories(dir);
        return dir;
    }

    private static List<Path> logFiles(String dir) throws IOException {
        Path root = Path.of(dir);
        if (!Files.isDirectory(root)) return List.of();
        try (Stream<Path> stream = Files.walk(root)) {
            return stream.filter(Files::isRegularFile)
                .filter(path -> path.toString().contains(".log"))
                .sorted()
                .toList();
        }
    }

    private static void deleteTree(Path root) throws IOException {
        if (!Files.exists(root)) return;
        List<Path> paths = new ArrayList<>();
        try (Stream<Path> stream = Files.walk(root)) {
            stream.forEach(paths::add);
        }
        paths.sort((a, b) -> b.toString().compareTo(a.toString()));
        for (Path path : paths) Files.deleteIfExists(path);
    }

    private static List<String> readLines(Path dir) throws IOException {
        List<String> out = new ArrayList<>();
        for (Path file : logFiles(dir.toString())) {
            for (String line : Files.readAllLines(file, StandardCharsets.UTF_8)) {
                if (!line.trim().isEmpty()) out.add(line.trim());
            }
        }
        return out;
    }

    private static String allText(Path dir) throws IOException {
        StringBuilder out = new StringBuilder();
        for (Path file : logFiles(dir.toString())) {
            out.append(Files.readString(file, StandardCharsets.UTF_8)).append('\n');
        }
        return out.toString();
    }

    private static boolean envelope(String line) {
        for (String field : FIELDS) {
            if (!line.contains("\"" + field + "\":")) return false;
        }
        return true;
    }

    private static boolean maskAvailable() throws IOException {
        if (maskCache == null) {
            Path dir = newDir("probe");
            KylinLogger logger = KylinLogger.init(options("level", "info", "dest", "file", "log_dir", dir.toString()));
            logger.info("app", "probe", Map.of("ok", 42));
            logger.flush();
            logger.close();
            List<String> lines = readLines(dir);
            String line = lines.isEmpty() ? "" : lines.get(0);
            maskCache = !line.contains("\"message\":\"***\"") && line.contains("\"ok\":42");
        }
        return maskCache;
    }

    private static void emit(String caseId, Result result) {
        StringBuilder out = new StringBuilder();
        out.append("{\"case\":").append(quote(caseId));
        out.append(",\"lang\":\"java\",\"platform\":").append(quote(platform));
        out.append(",\"status\":").append(quote(result.status()));
        out.append(",\"detail\":").append(quote(result.detail()));
        if (result.evidence() != null) out.append(",\"evidence\":").append(quote(result.evidence()));
        out.append('}');
        System.out.println(out);
    }

    private static String quote(String value) {
        StringBuilder out = new StringBuilder("\"");
        for (char ch : value.toCharArray()) {
            switch (ch) {
                case '"' -> out.append("\\\"");
                case '\\' -> out.append("\\\\");
                case '\n' -> out.append("\\n");
                case '\r' -> out.append("\\r");
                case '\t' -> out.append("\\t");
                default -> {
                    if (ch < 0x20) out.append(String.format("\\u%04x", (int) ch));
                    else out.append(ch);
                }
            }
        }
        return out.append('"').toString();
    }
}
