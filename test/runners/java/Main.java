// Java conformance suite — every E2E-* case from ta_plan.md, run against the
// BUILT Java adapter with the real KylinMask engine (SC8). Port of
// test/runners/rust/src/main.rs; reads the SAME shared fixture
// (test/fixtures/conformance.json). Stage I -> J gate: all cases green.
//
// Run: build.bat   (or: javac ... && java -cp ... Main)

import ai.kylinlab.kylinlogger.AsyncQueue;
import ai.kylinlab.kylinlogger.DeviceId;
import ai.kylinlab.kylinlogger.Envelope;
import ai.kylinlab.kylinlogger.Env;
import ai.kylinlab.kylinlogger.Json;
import ai.kylinlab.kylinlogger.Json.Value;
import ai.kylinlab.kylinlogger.LevelGate;
import ai.kylinlab.kylinlogger.Logger;
import ai.kylinlab.kylinlogger.TraceContext;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Instant;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.Deque;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.Callable;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.stream.Stream;

public class Main {

    static final String SERVICE = "conformance-svc";
    static final String[] ENVELOPE_FIELDS = {
        "timestamp", "level", "service", "trace_id", "span_id",
        "device_id", "logger", "message", "fields",
    };
    // KylinMask binary package root for direct invocations: the gitignored
    // vendor cache relative to the runner CWD (test/runners/java: up 3 to repo
    // root). Env KYLINMASK_DIR (exported by tools/build.py) always wins.
    static final String DEFAULT_KM_DIR = "../../../vendor/kylinmask";

    // ------------------------------------------------------------------
    // Fixtures + tiny helpers
    // ------------------------------------------------------------------

    static Value fixtures() {
        try {
            Path loc = Path.of(Main.class.getProtectionDomain().getCodeSource().getLocation().toURI());
            Path[] candidates = {
                loc.resolve("../../../fixtures/conformance.json").normalize(),
                loc.resolve("../../fixtures/conformance.json").normalize(),
                loc.resolve("../../../../fixtures/conformance.json").normalize(),
            };
            for (Path p : candidates) {
                if (Files.exists(p)) {
                    return Json.parse(Files.readString(p));
                }
            }
            throw new RuntimeException("conformance fixture not found near " + loc);
        } catch (Exception e) {
            throw new RuntimeException("read conformance fixtures: " + e, e);
        }
    }

    static Value caseOf(Value f, String group, int idx) {
        return f.get("cases").get(group).asArray().get(idx);
    }

    static boolean matchesTimestamp(String s) {
        // ^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$
        if (s == null || s.length() != 24) {
            return false;
        }
        for (int i = 0; i < 24; i++) {
            char c = s.charAt(i);
            if (i < 4) {
                if (!Character.isDigit(c)) return false;
            } else if (i == 4) {
                if (c != '-') return false;
            } else if (i <= 6) {
                if (!Character.isDigit(c)) return false;
            } else if (i == 7) {
                if (c != '-') return false;
            } else if (i <= 9) {
                if (!Character.isDigit(c)) return false;
            } else if (i == 10) {
                if (c != 'T') return false;
            } else if (i <= 12) {
                if (!Character.isDigit(c)) return false;
            } else if (i == 13) {
                if (c != ':') return false;
            } else if (i <= 15) {
                if (!Character.isDigit(c)) return false;
            } else if (i == 16) {
                if (c != ':') return false;
            } else if (i <= 18) {
                if (!Character.isDigit(c)) return false;
            } else if (i == 19) {
                if (c != '.') return false;
            } else if (i <= 22) {
                if (!Character.isDigit(c)) return false;
            } else {
                if (c != 'Z') return false;
            }
        }
        return true;
    }

    static boolean matchesDeviceId(String s) {
        if (s == null || s.length() != 16) {
            return false;
        }
        for (int i = 0; i < 16; i++) {
            char c = s.charAt(i);
            boolean hex = (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F');
            if (!hex) {
                return false;
            }
        }
        return true;
    }

    static boolean isLogFile(String name) {
        if (name.endsWith(".log")) {
            return true;
        }
        int idx = name.lastIndexOf(".log.");
        if (idx >= 0) {
            for (int i = idx + 5; i < name.length(); i++) {
                if (!Character.isDigit(name.charAt(i))) {
                    return false;
                }
            }
            return true;
        }
        return false;
    }

    /** Recursively read all JSON envelope lines from every rotating log file. */
    static List<Value> readAllLines(Path dir) {
        List<Value> lines = new ArrayList<>();
        if (!Files.exists(dir)) {
            return lines;
        }
        try (Stream<Path> s = Files.walk(dir)) {
            for (Path p : (Iterable<Path>) s::iterator) {
                if (Files.isDirectory(p)) {
                    continue;
                }
                String name = p.getFileName().toString();
                if (!isLogFile(name)) {
                    continue;
                }
                String text;
                try {
                    text = Files.readString(p);
                } catch (Exception e) {
                    continue;
                }
                for (String raw : text.split("\n", -1)) {
                    String t = raw.trim();
                    if (t.isEmpty()) {
                        continue;
                    }
                    try {
                        lines.add(Json.parse(t));
                    } catch (Exception e) {
                        // non-JSON line -> skip
                    }
                }
            }
        } catch (Exception e) {
            // no dir -> empty
        }
        lines.sort((a, b) -> {
            String ta = a.get("timestamp") == null ? "" : a.get("timestamp").asString();
            String tb = b.get("timestamp") == null ? "" : b.get("timestamp").asString();
            return ta.compareTo(tb);
        });
        return lines;
    }

    static String assertEnvelope(Value actual, Value expected) {
        if (actual == null || !actual.isObject()) {
            return "actual line is not an object";
        }
        if (expected == null || !expected.isObject()) {
            return "expected envelope is not an object";
        }
        for (Map.Entry<String, Value> e : expected.asObject().entrySet()) {
            String k = e.getKey();
            Value ev = e.getValue();
            Value av = actual.get(k);
            if (av == null) {
                return "missing envelope field " + k;
            }
            if (k.equals("timestamp") && ev.isString() && ev.asString().equals("<TS>")) {
                if (!matchesTimestamp(av.asString())) {
                    return "timestamp format: " + av.asString();
                }
                continue;
            }
            if (k.equals("device_id") && ev.isString() && ev.asString().equals("<DEVICE_ID>")) {
                if (!matchesDeviceId(av.asString())) {
                    return "device_id pattern: " + av.asString();
                }
                continue;
            }
            if (!av.equals(ev)) {
                return "envelope field " + k + ": got " + av + ", want " + ev;
            }
        }
        List<String> keys = new ArrayList<>(actual.asObject().keySet());
        Collections.sort(keys);
        List<String> want = new ArrayList<>(Arrays.asList(ENVELOPE_FIELDS));
        Collections.sort(want);
        if (keys.size() != want.size()) {
            return "envelope has " + keys.size() + " fields, want " + want.size();
        }
        for (int i = 0; i < keys.size(); i++) {
            if (!keys.get(i).equals(want.get(i))) {
                return "unexpected envelope key " + keys.get(i);
            }
        }
        return null;
    }

    static String noRaw(String text, String[] values, String label) {
        for (String v : values) {
            if (text.contains(v)) {
                String head = v.length() > 32 ? v.substring(0, 32) : v;
                return label + ": raw value leaked -> " + head;
            }
        }
        return null;
    }

    static String assertEq(Object a, Object b, String what) {
        if (java.util.Objects.equals(a, b)) {
            return null;
        }
        return what + ": " + a + " != " + b;
    }

    static String assertTrue(boolean cond, String what) {
        return cond ? null : what;
    }

    /** String value of a JSON string field, or null for null/missing/non-string. */
    static String str(Value v) {
        return (v != null && v.isString()) ? v.asString() : null;
    }

    /** Fields map from a fixture fields object (empty when absent/non-object). */
    static Map<String, Value> fieldsOf(Value v) {
        Map<String, Value> m = new LinkedHashMap<>();
        if (v != null && v.isObject()) {
            m.putAll(v.asObject());
        }
        return m;
    }

    // ------------------------------------------------------------------
    // Run workspace + env handling
    // ------------------------------------------------------------------

    static final AtomicInteger RUN_COUNTER = new AtomicInteger(0);

    /** Fresh run-scoped workspace; sets KYLIN_CONFIG_DIR + KYLIN_TEST_MODE=0. */
    static Path workspace() {
        int n = RUN_COUNTER.getAndIncrement();
        String runId = "run-" + System.currentTimeMillis()
                + "-" + ProcessHandle.current().pid() + "-" + n;
        Path root = Path.of(System.getProperty("java.io.tmpdir"), "kylinlogger", runId);
        try {
            Files.createDirectories(root);
        } catch (IOException e) {
            throw new RuntimeException(e);
        }
        Env.put("KYLIN_CONFIG_DIR", root.resolve("config").toString());
        Env.put("KYLIN_TEST_MODE", "0");
        return root;
    }

    /** Set/restore env vars around f (sequential runner; guards restore always). */
    static String withEnv(String[][] pairs, Callable<String> f) {
        Map<String, String> saved = new LinkedHashMap<>();
        for (String[] p : pairs) {
            saved.put(p[0], Env.get(p[0]));
        }
        for (String[] p : pairs) {
            Env.put(p[0], p[1]);
        }
        try {
            return f.call();
        } catch (Exception e) {
            return "exception: " + e;
        } finally {
            for (Map.Entry<String, String> e : saved.entrySet()) {
                Env.put(e.getKey(), e.getValue());
            }
        }
    }

    static void deleteTree(Path root) {
        if (!Files.exists(root)) {
            return;
        }
        try (Stream<Path> s = Files.walk(root)) {
            for (Path p : (Iterable<Path>) s.sorted(Collections.reverseOrder())::iterator) {
                try {
                    Files.deleteIfExists(p);
                } catch (Exception ignored) {
                    // best-effort
                }
            }
        } catch (Exception ignored) {
            // best-effort
        }
    }

    static Logger.InitOptions fileOpts(Path logDir) {
        Logger.InitOptions o = new Logger.InitOptions();
        o.service = SERVICE;
        o.dest = "file";
        o.logDir = logDir;
        o.testMode = false;
        return o;
    }

    // ------------------------------------------------------------------
    // Child-mode entry points (cross-process checks: device stability,
    // container stdout capture — a Java process cannot redirect its own
    // stdout in-process, so the runner spawns child JVMs like the Rust one).
    // ------------------------------------------------------------------

    static void childMain(String mode) {
        switch (mode) {
            case "device_probe":
                System.out.println("DEVICE:" + DeviceId.current());
                break;
            case "ctn_console":
            case "ctn_fallback": {
                String d = Env.get("KYLIN_CTN_DIR");
                Path ws = Path.of(d == null ? "" : d);
                Logger.InitOptions o = fileOpts(ws);
                Logger logger = Logger.init(o);
                logger.info("app", mode.equals("ctn_console") ? "container line" : "fallback line", null);
                logger.flush();
                break;
            }
            default:
                System.exit(2);
        }
    }

    static String spawnChild(String mode, String[][] extra) throws IOException, InterruptedException {
        List<String> cmd = new ArrayList<>();
        cmd.add(javaBin());
        String jna = System.getProperty("jna.library.path");
        if (jna == null || jna.isEmpty()) {
            String km = Env.get("KYLINMASK_DIR");
            if (km != null && !km.isEmpty()) {
                // Binary package layout: the cdylib ships in <root>/lib.
                jna = Path.of(km, "lib").toString();
            }
        }
        if (jna != null && !jna.isEmpty()) {
            cmd.add("-Djna.library.path=" + jna);
        }
        cmd.add("-cp");
        cmd.add(System.getProperty("java.class.path"));
        cmd.add("Main");
        ProcessBuilder pb = new ProcessBuilder(cmd);
        Map<String, String> env = pb.environment();
        Env.applyTo(env); // propagate effective env (incl. in-process overrides)
        env.put("KYLIN_CONFORM_CHILD", mode);
        env.put("KYLIN_TEST_MODE", "0");
        for (String[] p : extra) {
            if (p[1] == null) {
                env.remove(p[0]);
            } else {
                env.put(p[0], p[1]);
            }
        }
        Process proc = pb.start();
        String stdout = new String(proc.getInputStream().readAllBytes(), StandardCharsets.UTF_8);
        proc.waitFor();
        return stdout;
    }

    static String javaBin() {
        boolean win = System.getProperty("os.name", "").toLowerCase().contains("win");
        return Path.of(System.getProperty("java.home"), "bin",
                win ? "java.exe" : "java").toString();
    }

    static String deviceFromProbe(String stdout) {
        int idx = stdout.indexOf("DEVICE:");
        if (idx < 0) {
            throw new RuntimeException("device probe output");
        }
        return stdout.substring(idx + "DEVICE:".length()).trim();
    }

    // ------------------------------------------------------------------
    // Harness
    // ------------------------------------------------------------------

    static void check(List<String> failures, String name, Callable<String> f) {
        try {
            String err = f.call();
            if (err == null) {
                System.out.println("  PASS " + name);
            } else {
                System.out.println("  FAIL " + name + ": " + err);
                failures.add(name + ": " + err);
            }
        } catch (Exception e) {
            System.out.println("  FAIL " + name + ": exception " + e);
            failures.add(name + ": " + e);
        }
    }

    // ------------------------------------------------------------------
    // The suite
    // ------------------------------------------------------------------

    static int runSuite() throws IOException {
        Value f = fixtures();
        List<String> failures = new ArrayList<>();

        // The whole suite runs against the real KylinMask engine (SC8).
        String kmDir = Env.get("KYLINMASK_DIR");
        if (kmDir == null) {
            kmDir = DEFAULT_KM_DIR;
        }
        Env.put("KYLINMASK_DIR", kmDir);

        // ------------------------------------------------------- E1
        check(failures, "E2E-ENV-1 [core]", () -> {
            Value c = caseOf(f, "envelope", 0);
            Path ws = workspace();
            Logger logger = Logger.init(fileOpts(ws));
            logger.info(c.get("component").asString(), c.get("message").asString(), null);
            logger.flush();
            List<Value> lines = readAllLines(ws);
            String e1 = assertEq(lines.size(), 1, "one envelope line");
            if (e1 != null) {
                return e1;
            }
            return assertEnvelope(lines.get(0), c.get("expected"));
        });

        check(failures, "E2E-ENV-2 [full]", () -> {
            Value c = caseOf(f, "envelope", 1);
            Path ws = workspace();
            Logger logger = Logger.init(fileOpts(ws));
            Map<String, Value> fields = fieldsOf(c.get("fields"));
            logger.warn(c.get("component").asString(), c.get("message").asString(), fields);
            logger.flush();
            List<Value> lines = readAllLines(ws);
            String e1 = assertEq(lines.size(), 1, "one envelope line");
            if (e1 != null) {
                return e1;
            }
            String e2 = assertEnvelope(lines.get(0), c.get("expected"));
            if (e2 != null) {
                return e2;
            }
            Value wantNested = Json.parse("{\"region\": \"cn-east\", \"attempts\": 3}");
            String e3 = assertEq(lines.get(0).get("fields").get("nested"), wantNested,
                    "nested fields preserved");
            if (e3 != null) {
                return e3;
            }
            return assertTrue(matchesTimestamp(str(lines.get(0).get("timestamp"))),
                    "timestamp pattern");
        });

        // ------------------------------------------------------- E2
        check(failures, "E2E-LVL-1 [core]", () -> withEnv(
                new String[][]{{"KYLIN_LOG_LEVEL", "info"}}, () -> {
                    Value c = caseOf(f, "level-gate", 0);
                    Path ws = workspace();
                    Logger logger = Logger.init(fileOpts(ws));
                    for (Value call : c.get("calls").asArray()) {
                        logger.log(call.get("level").asString(),
                                call.get("component").asString(),
                                call.get("message").asString(), null);
                    }
                    logger.flush();
                    List<Value> lines = readAllLines(ws);
                    for (Value call : c.get("calls").asArray()) {
                        String msg = call.get("message").asString();
                        boolean present = lines.stream()
                                .anyMatch(l -> msg.equals(str(l.get("message"))));
                        boolean emitted = call.get("emitted").asBool();
                        String e = assertEq(present, emitted, msg + " emitted=" + emitted);
                        if (e != null) {
                            return e;
                        }
                    }
                    return null;
                }));

        check(failures, "E2E-LVL-2 [full]", () -> {
            Value c = caseOf(f, "level-gate", 1);
            Path ws = workspace();
            Logger.InitOptions o = fileOpts(ws);
            o.level = "warn";
            Logger logger = Logger.init(o);
            List<Value> calls = c.get("calls").asArray();
            logger.debug(calls.get(0).get("component").asString(),
                    calls.get(0).get("message").asString(), null);
            logger.flush();
            String e1 = assertEq(readAllLines(ws).size(), 0, "debug dropped under warn gate");
            if (e1 != null) {
                return e1;
            }
            logger.setLevel("debug");
            logger.debug(calls.get(0).get("component").asString(),
                    calls.get(0).get("message").asString(), null);
            logger.trace(calls.get(1).get("component").asString(),
                    calls.get(1).get("message").asString(), null);
            logger.flush();
            List<Value> lines = readAllLines(ws);
            String m0 = calls.get(0).get("message").asString();
            String m1 = calls.get(1).get("message").asString();
            boolean hasM0 = lines.stream().anyMatch(l -> m0.equals(str(l.get("message"))));
            boolean hasM1 = lines.stream().anyMatch(l -> m1.equals(str(l.get("message"))));
            String e2 = assertTrue(hasM0, "debug emitted after set_level");
            if (e2 != null) {
                return e2;
            }
            return assertTrue(!hasM1, "trace still dropped");
        });

        check(failures, "E2E-LVL-3 [full]", () -> {
            Value c = caseOf(f, "level-gate", 2);
            String mapped = LevelGate.mapNative(c.get("unknown_level").asString());
            String e1 = assertEq(mapped, c.get("expect_maps_to").asString(), "map_native");
            if (e1 != null) {
                return e1;
            }
            boolean inLevels = false;
            for (Value l : f.get("envelope_levels").asArray()) {
                if (l.asString().equals(mapped)) {
                    inLevels = true;
                }
            }
            return assertTrue(inLevels, "no invented level");
        });

        // ------------------------------------------------------- E3
        check(failures, "E2E-TRC-1 [core]", () -> {
            Path ws = workspace();
            Logger logger = Logger.init(fileOpts(ws));
            String tid = "a".repeat(32);
            logger.withTrace(tid, null, () -> logger.info("app", "inside", null));
            logger.info("app", "outside", null);
            logger.flush();
            List<Value> lines = readAllLines(ws);
            Value inside = lines.stream()
                    .filter(l -> "inside".equals(str(l.get("message")))).findFirst().orElse(null);
            if (inside == null) {
                return "inside line present";
            }
            Value outside = lines.stream()
                    .filter(l -> "outside".equals(str(l.get("message")))).findFirst().orElse(null);
            if (outside == null) {
                return "outside line present";
            }
            String e1 = assertEq(inside.get("trace_id"), Value.ofString(tid), "inside trace_id");
            if (e1 != null) {
                return e1;
            }
            String e2 = assertEq(inside.get("span_id"), Value.ofNull(), "inside span_id");
            if (e2 != null) {
                return e2;
            }
            String e3 = assertEq(outside.get("trace_id"), Value.ofNull(), "outside trace_id");
            if (e3 != null) {
                return e3;
            }
            return assertEq(outside.get("span_id"), Value.ofNull(), "outside span_id");
        });

        check(failures, "E2E-TRC-2 [full]", () -> {
            Path ws = workspace();
            Logger logger = Logger.init(fileOpts(ws));
            String e1 = assertEq(TraceContext.propagationHeader(), "X-Trace-Id",
                    "single-sourced header name");
            if (e1 != null) {
                return e1;
            }
            String tid = "b".repeat(32);
            String span = "c".repeat(16);
            logger.withTrace(tid, span, () -> logger.info("server", "handled request", null));
            logger.flush();
            Value line = readAllLines(ws).stream()
                    .filter(l -> "handled request".equals(str(l.get("message"))))
                    .findFirst().orElse(null);
            if (line == null) {
                return "server line present";
            }
            String e2 = assertEq(line.get("trace_id"), Value.ofString(tid), "server trace_id");
            if (e2 != null) {
                return e2;
            }
            return assertEq(line.get("span_id"), Value.ofString(span), "server span_id");
        });

        check(failures, "E2E-TRC-3 [full]", () -> {
            Value c = caseOf(f, "trace-context", 1);
            Path ws = workspace();
            Logger logger = Logger.init(fileOpts(ws));
            String tid = "d".repeat(32);
            String childSpan = c.get("child_span_id").asString();
            logger.withTrace(tid, null, () ->
                    logger.withTrace(tid, childSpan, () -> logger.info("app", "nested", null)));
            logger.flush();
            Value line = readAllLines(ws).stream()
                    .filter(l -> "nested".equals(str(l.get("message"))))
                    .findFirst().orElse(null);
            if (line == null) {
                return "nested line present";
            }
            String e1 = assertEq(line.get("trace_id"), Value.ofString(tid), "nested trace_id");
            if (e1 != null) {
                return e1;
            }
            return assertEq(line.get("span_id"), Value.ofString(childSpan), "nested span_id");
        });

        // ------------------------------------------------------- E4
        check(failures, "E2E-DEV-1 [core]", () -> {
            Path ws = workspace();
            Path configDir = ws.resolve("config");
            String id1 = deviceFromProbe(spawnChild("device_probe",
                    new String[][]{{"KYLIN_CONFIG_DIR", configDir.toString()}}));
            String id2 = deviceFromProbe(spawnChild("device_probe",
                    new String[][]{{"KYLIN_CONFIG_DIR", configDir.toString()}}));
            String e1 = assertTrue(matchesDeviceId(id1), "device_id pattern");
            if (e1 != null) {
                return e1;
            }
            return assertEq(id2, id1, "same persisted device_id across processes");
        });

        check(failures, "E2E-DEV-2 [full]", () -> {
            Path ws = workspace();
            Logger logger = Logger.init(fileOpts(ws));
            logger.info("app", "hello", null);
            logger.flush();
            List<Value> lines = readAllLines(ws);
            if (lines.isEmpty()) {
                return "line present";
            }
            Value line = lines.get(0);
            String e1 = assertTrue(matchesDeviceId(str(line.get("device_id"))),
                    "device_id pattern");
            if (e1 != null) {
                return e1;
            }
            String host = Env.get("COMPUTERNAME");
            if (host == null) {
                host = Env.get("HOSTNAME");
            }
            // HOSTNAME is a *shell* variable that is not exported on macOS and
            // on most non-bash shells, so it resolves to "" and every string
            // contains "" — an unguarded check reports a false leak. Assert
            // only when the machine name is actually known.
            if (host == null || host.isEmpty()) {
                return null;
            }
            return noRaw(line.toString(), new String[]{host}, "device-id");
        });

        // ------------------------------------------------------- E5
        check(failures, "E2E-RED-1 [core]", () -> {
            Value c = caseOf(f, "redaction", 0);
            Path ws = workspace();
            Logger logger = Logger.init(fileOpts(ws));
            Map<String, Value> fields = fieldsOf(c.get("fields"));
            logger.info(c.get("component").asString(), c.get("message").asString(), fields);
            logger.flush();
            List<Value> lines = readAllLines(ws);
            String e1 = assertEq(lines.size(), 1, "one line");
            if (e1 != null) {
                return e1;
            }
            String e2 = assertEnvelope(lines.get(0), c.get("expected"));
            if (e2 != null) {
                return e2;
            }
            List<String> forbidden = new ArrayList<>();
            for (Value v : c.get("forbidden_raw_values").asArray()) {
                forbidden.add(v.asString());
            }
            return noRaw(lines.get(0).toString(), forbidden.toArray(new String[0]), "redaction");
        });

        check(failures, "E2E-RED-2 [core]", () -> {
            Value c = caseOf(f, "redaction", 1);
            Path ws = workspace();
            Logger logger = Logger.init(fileOpts(ws));
            Map<String, Value> fields = fieldsOf(c.get("fields"));
            logger.error(c.get("component").asString(), c.get("message").asString(), fields);
            logger.flush();
            List<String> text = new ArrayList<>();
            for (Value l : readAllLines(ws)) {
                text.add(l.toString());
            }
            List<String> forbidden = new ArrayList<>();
            for (Value v : c.get("forbidden_raw_values").asArray()) {
                forbidden.add(v.asString());
            }
            return noRaw(String.join("\n", text), forbidden.toArray(new String[0]), "no-leak");
        });

        check(failures, "E2E-RED-3 [full]", () -> {
            Value c = caseOf(f, "redaction", 2);
            Path ws = workspace();
            return withEnv(new String[][]{{"KYLINMASK_DIR", null}, {"KYLINMASK_PROFILE", null}}, () -> {
                Logger logger = Logger.init(fileOpts(ws));
                Map<String, Value> fields = fieldsOf(c.get("fields"));
                logger.info(c.get("component").asString(), c.get("message").asString(), fields);
                logger.flush();
                List<String> text = new ArrayList<>();
                for (Value l : readAllLines(ws)) {
                    text.add(l.toString());
                }
                String e1 = noRaw(String.join("\n", text), new String[]{"raw-secret-xyz"}, "fail-closed");
                if (e1 != null) {
                    return e1;
                }
                for (Value l : readAllLines(ws)) {
                    Value tok = l.get("fields").get("token");
                    if (tok != null && tok.isString()) {
                        String e2 = assertEq(tok.asString(), "***", "fail-closed placeholder");
                        if (e2 != null) {
                            return e2;
                        }
                    }
                }
                return null;
            });
        });

        // ------------------------------------------------------- E10
        check(failures, "E2E-QUE-1 [core]", () -> {
            Path ws = workspace();
            Logger logger = Logger.init(fileOpts(ws));
            int burst = 200;
            long t0 = System.currentTimeMillis();
            for (int i = 0; i < burst; i++) {
                logger.info("app", "burst-" + i, null);
            }
            long elapsed = System.currentTimeMillis() - t0;
            String e1 = assertTrue(elapsed < 2000, "enqueue never blocks");
            if (e1 != null) {
                return e1;
            }
            logger.flush();
            AsyncQueue.QueueStats stats = logger.queueStats();
            List<Value> lines = readAllLines(ws);
            long expected = burst - stats.dropped();
            String e2 = assertEq((long) lines.size(), expected, "oldest dropped counted");
            if (e2 != null) {
                return e2;
            }
            return assertEq(stats.dropped(), stats.overflowCount(), "dropped == overflow_count");
        });

        check(failures, "E2E-QUE-2 [full]", () -> {
            Path ws = workspace();
            Logger logger = Logger.init(fileOpts(ws));
            for (int i = 0; i < 25; i++) {
                logger.info("app", "flush-" + i, null);
            }
            logger.flush();
            return assertEq(readAllLines(ws).size(), 25, "all flushed lines reached destination");
        });

        // ------------------------------------------------------- E6
        check(failures, "E2E-ROT-1 [core]", () -> {
            Value c = caseOf(f, "destinations-rotation", 0);
            Path ws = workspace();
            Logger.InitOptions o = new Logger.InitOptions();
            o.service = SERVICE;
            o.dest = c.get("dest").asString();
            o.logDir = ws;
            o.testMode = false;
            Logger logger = Logger.init(o);
            for (int i = 0; i < 20; i++) {
                logger.info("app", "rot-" + i, null);
            }
            logger.flush();
            int keep = Integer.parseInt(c.get("keep").raw);
            List<String> files = new ArrayList<>();
            try (Stream<Path> s = Files.list(ws)) {
                for (Path p : (Iterable<Path>) s::iterator) {
                    String name = p.getFileName().toString();
                    if (isLogFile(name)) {
                        files.add(name);
                    }
                }
            }
            String e1 = assertTrue(!files.isEmpty(), "daily log file created");
            if (e1 != null) {
                return e1;
            }
            String e2 = assertTrue(files.size() <= keep, "keep <= " + keep);
            if (e2 != null) {
                return e2;
            }
            return assertTrue(readAllLines(ws).size() >= 20, "all 20 lines landed");
        });

        check(failures, "E2E-ROT-2 [full]", () -> {
            Path ws = workspace();
            Path custom = ws.resolve("custom-logs");
            Logger logger = Logger.init(fileOpts(custom));
            logger.info("app", "custom dir", null);
            logger.flush();
            String today = Envelope.isoDate(Instant.now());
            return assertTrue(Files.exists(custom.resolve(SERVICE + "-" + today + ".log")),
                    "override dir used");
        });

        // ------------------------------------------------------- E7
        check(failures, "E2E-CTN-1 [core]", () -> {
            Path ws = workspace();
            String out = spawnChild("ctn_console",
                    new String[][]{{"KYLIN_CONTAINER", "1"}, {"KYLIN_CTN_DIR", ws.toString()}});
            List<Value> envelope = new ArrayList<>();
            for (String raw : out.split("\n", -1)) {
                String t = raw.trim();
                if (t.isEmpty()) {
                    continue;
                }
                try {
                    Value v = Json.parse(t);
                    if ("container line".equals(str(v.get("message")))) {
                        envelope.add(v);
                    }
                } catch (Exception ignored) {
                    // non-JSON line -> skip
                }
            }
            String e1 = assertTrue(!envelope.isEmpty(), "envelope line on stdout");
            if (e1 != null) {
                return e1;
            }
            boolean hasLog = false;
            if (Files.exists(ws)) {
                try (Stream<Path> s = Files.list(ws)) {
                    for (Path p : (Iterable<Path>) s::iterator) {
                        if (isLogFile(p.getFileName().toString())) {
                            hasLog = true;
                        }
                    }
                }
            }
            return assertTrue(!hasLog, "no log file created in container");
        });

        check(failures, "E2E-CTN-2 [full]", () -> {
            Path ws = workspace();
            String out = spawnChild("ctn_fallback",
                    new String[][]{{"KYLIN_CONTAINER", "1"}, {"KYLIN_LOG_DEST", "file"},
                                   {"KYLIN_CTN_DIR", ws.toString()}});
            List<Value> envelope = new ArrayList<>();
            for (String raw : out.split("\n", -1)) {
                String t = raw.trim();
                if (t.isEmpty()) {
                    continue;
                }
                try {
                    Value v = Json.parse(t);
                    if ("fallback line".equals(str(v.get("message")))) {
                        envelope.add(v);
                    }
                } catch (Exception ignored) {
                    // non-JSON line -> skip
                }
            }
            return assertTrue(!envelope.isEmpty(), "record not lost — console fallback");
        });

        // ------------------------------------------------------- E8
        check(failures, "E2E-TST-1 [core]", () -> {
            Path ws = workspace();
            String runId = "tst-" + ProcessHandle.current().pid();
            Path realDir = ws.resolve("real-dir");
            Path runRoot = Path.of(System.getProperty("java.io.tmpdir"), "kylinlogger", runId);
            deleteTree(runRoot);
            return withEnv(new String[][]{{"KYLIN_TEST_MODE", "1"}, {"KYLIN_TEST_RUN_ID", runId}}, () -> {
                Logger.InitOptions o = new Logger.InitOptions();
                o.service = SERVICE;
                o.dest = "file";
                o.logDir = realDir;
                o.testMode = true;
                Logger logger = Logger.init(o);
                logger.info("app", "test mode line", null);
                logger.flush();
                String e1 = assertTrue(!Files.exists(realDir), "real log dir untouched");
                if (e1 != null) {
                    return e1;
                }
                return assertTrue(Files.exists(runRoot),
                        "temp run dir exists under {temp}/kylinlogger/");
            });
        });

        check(failures, "E2E-TST-2 [full]", () -> {
            Value c = caseOf(f, "test-mode", 1);
            String runId = "tst-" + ProcessHandle.current().pid();
            Path runRoot = Path.of(System.getProperty("java.io.tmpdir"), "kylinlogger", runId);
            deleteTree(runRoot);
            return withEnv(new String[][]{{"KYLIN_TEST_MODE", "1"}, {"KYLIN_TEST_RUN_ID", runId}}, () -> {
                Logger.InitOptions o = new Logger.InitOptions();
                o.service = SERVICE;
                o.dest = "file";
                o.testMode = true;
                Logger logger = Logger.init(o);
                Map<String, Value> fields = fieldsOf(c.get("fields"));
                logger.info("app", "masked in test", fields);
                logger.flush();
                List<String> text = new ArrayList<>();
                for (Value l : readAllLines(runRoot)) {
                    text.add(l.toString());
                }
                return noRaw(String.join("\n", text),
                        new String[]{"test-secret-1", "13800000000"}, "test-mode redaction");
            });
        });

        // ------------------------------------------------------- E11
        check(failures, "E2E-BST-1 [core]", () -> {
            Path ws = workspace();
            Logger logger = Logger.init(fileOpts(ws));
            // exactly the app's pre-existing statements — only init changed (ACR-9)
            logger.info("app", "user updated", null);
            Map<String, Value> fields = new LinkedHashMap<>();
            fields.put("code", Json.Value.ofNumber("500"));
            logger.error("app", "boom", fields);
            logger.flush();
            List<Value> lines = readAllLines(ws);
            String e1 = assertEq(lines.size(), 2, "two lines");
            if (e1 != null) {
                return e1;
            }
            String e2 = assertEq(str(lines.get(0).get("message")), "user updated", "line 0 message");
            if (e2 != null) {
                return e2;
            }
            String e3 = assertEq(str(lines.get(1).get("message")), "boom", "line 1 message");
            if (e3 != null) {
                return e3;
            }
            String e4 = assertEq(lines.get(1).get("fields").get("code"),
                    Json.Value.ofNumber("500"), "fields.code");
            if (e4 != null) {
                return e4;
            }
            for (Value l : lines) {
                for (String field : ENVELOPE_FIELDS) {
                    if (l.get(field) == null) {
                        return "line has field " + field;
                    }
                }
            }
            return null;
        });

        check(failures, "E2E-BST-2 [full]", () -> {
            String runId = "tst-" + ProcessHandle.current().pid();
            Path runRoot = Path.of(System.getProperty("java.io.tmpdir"), "kylinlogger", runId);
            deleteTree(runRoot);
            return withEnv(new String[][]{
                    {"KYLIN_TEST_MODE", "1"}, {"KYLIN_TEST_RUN_ID", runId},
                    {"KYLIN_LOG_LEVEL", null}, {"KYLIN_LOG_DEST", null}}, () -> {
                Logger.InitOptions o = new Logger.InitOptions();
                o.service = SERVICE;
                Logger logger = Logger.init(o);
                logger.info("app", "defaults work", null);
                logger.debug("app", "dropped at info gate", null);
                logger.flush();
                List<Value> lines = readAllLines(runRoot);
                Value hit = null;
                for (Value l : lines) {
                    if ("defaults work".equals(str(l.get("message")))) {
                        hit = l;
                    }
                }
                if (hit == null) {
                    return "default init logs via env-derived dest";
                }
                String e1 = assertEq(str(hit.get("level")), "INFO", "default level = info");
                if (e1 != null) {
                    return e1;
                }
                boolean dropped = false;
                for (Value l : lines) {
                    if ("dropped at info gate".equals(str(l.get("message")))) {
                        dropped = true;
                    }
                }
                return assertTrue(!dropped, "info gate default");
            });
        });

        check(failures, "E2E-BST-3 [full]", () -> {
            // one-way dependency: KylinLogger imports KylinMask; no reverse import.
            String kmRoot = Env.get("KYLINMASK_DIR");
            if (kmRoot == null) {
                return "KYLINMASK_DIR unset";
            }
            Path root = Path.of(kmRoot);
            List<String> skip = Arrays.asList("target", "node_modules", ".git");
            String[] exts = {".rs", ".toml", ".go", ".py", ".ts", ".js", ".json"};
            int scanned = 0;
            Deque<Path> stack = new ArrayDeque<>();
            stack.push(root);
            while (!stack.isEmpty() && scanned <= 300) {
                Path d = stack.pop();
                List<Path> children = new ArrayList<>();
                try (Stream<Path> s = Files.list(d)) {
                    for (Path p : (Iterable<Path>) s::iterator) {
                        children.add(p);
                    }
                } catch (Exception ignored) {
                    continue;
                }
                for (Path p : children) {
                    String name = p.getFileName().toString();
                    if (Files.isDirectory(p)) {
                        if (!skip.contains(name)) {
                            stack.push(p);
                        }
                    } else {
                        boolean src = false;
                        for (String ext : exts) {
                            if (name.endsWith(ext)) {
                                src = true;
                                break;
                            }
                        }
                        if (!src) {
                            continue;
                        }
                        String text;
                        try {
                            text = Files.readString(p);
                        } catch (Exception e) {
                            continue;
                        }
                        if (text.toLowerCase().contains("kylinlogger")) {
                            return "reverse import in " + p;
                        }
                        scanned++;
                    }
                }
            }
            return assertTrue(scanned > 0, "KylinMask sources scanned");
        });

        // -----------------------------------------------------------------
        System.out.println();
        if (failures.isEmpty()) {
            System.out.println("JAVA CONFORMANCE: ALL GREEN");
            return 0;
        }
        System.out.println("JAVA CONFORMANCE: " + failures.size() + " FAILED");
        for (String fl : failures) {
            System.out.println("  - " + fl);
        }
        return 1;
    }

    public static void main(String[] args) throws IOException {
        String mode = Env.get("KYLIN_CONFORM_CHILD");
        if (mode != null && !mode.isEmpty()) {
            childMain(mode);
            return;
        }
        int code = runSuite();
        System.exit(code);
    }
}
