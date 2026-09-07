package ai.kylinlab.kylinlogger;

import java.io.IOException;
import java.io.Writer;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.time.Instant;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.stream.Stream;

/**
 * destinations — routes masked envelopes to rotating file / console sinks
 * (ACR-6/7, tech_design §2.4/§5.3). Auto-fallback to console when a
 * destination is unavailable; test-mode redirects via path-resolver (temp).
 * Thread-safe: {@code write} may be called from the async-queue drain worker.
 * Port of the Rust adapter's {@code destinations.rs}.
 */
public final class Destinations {

    /** Rotation config: size split (10 MB) + daily keep (<= 20 files). */
    public static final class RotationConfig {
        public final long sizeBytes;
        public final boolean daily;
        public final int keep;

        public RotationConfig(long sizeBytes, boolean daily, int keep) {
            this.sizeBytes = sizeBytes;
            this.daily = daily;
            this.keep = keep;
        }
    }

    public static final RotationConfig DEFAULT_ROTATION =
            new RotationConfig(10 * 1024 * 1024, true, 20);

    /** Sink configuration for one logger. */
    public static final class DestConfig {
        /** 'file' | 'console' | 'file,console' | 'oslog' | 'logcat'. */
        public String dest;
        public String service;
        /** Nullable. */
        public Path logDir;
        public boolean testMode;
        public boolean containerMode;
        public RotationConfig rotation;
    }

    private final String service;
    private final Path logDirPath;
    private final RotationConfig rotation;
    private final List<String> dests;
    private final AtomicBoolean fileFallback = new AtomicBoolean(false);

    public Destinations(DestConfig cfg) {
        // Test-mode redirect wins over any explicit logDir: file sinks go to
        // the run-scoped temp dir, never a real log dir (ACR-6/SC5).
        this.logDirPath = cfg.testMode
                ? PathResolver.logDir(cfg.service)
                : (cfg.logDir != null ? cfg.logDir : PathResolver.logDir(cfg.service));
        List<String> parts;
        if (cfg.containerMode) {
            // Container mode forces stdout/console (contract §11).
            parts = Collections.singletonList("console");
        } else {
            List<String> p = new ArrayList<>();
            if (cfg.dest != null) {
                for (String s : cfg.dest.split(",")) {
                    s = s.trim();
                    if (!s.isEmpty()) {
                        p.add(s);
                    }
                }
            }
            parts = p.isEmpty() ? Collections.singletonList("file") : p;
        }
        this.dests = parts;
        this.service = cfg.service;
        this.rotation = cfg.rotation != null ? cfg.rotation : DEFAULT_ROTATION;
    }

    /** Fan-out one masked envelope to every configured sink. */
    public void write(Envelope masked) {
        String line = masked.toLine();
        for (String d : dests) {
            if (d.equals("file")) {
                writeFile(line);
            } else {
                // console / oslog / logcat echo — stdout/JSON (ACR-6/7)
                System.out.println(line);
            }
        }
    }

    private void writeFile(String line) {
        if (fileFallback.get()) {
            System.out.println(line); // ACR-7 fallback; never silently lost
            return;
        }
        try {
            tryWriteFile(line);
        } catch (Exception e) {
            fileFallback.set(true);
            System.out.println(line); // dest unavailable -> console fallback (ACR-7)
        }
    }

    private void tryWriteFile(String line) throws IOException {
        PathResolver.ensureDir(logDirPath);
        String today = Envelope.isoDate(Instant.now());
        String base = service + "-" + today + ".log";
        Path filePath = logDirPath.resolve(base);
        try (Writer w = Files.newBufferedWriter(filePath, StandardCharsets.UTF_8,
                StandardOpenOption.CREATE, StandardOpenOption.APPEND)) {
            w.write(line);
            w.write("\n");
        }
        rotateIfNeeded(filePath);
    }

    /**
     * Size rotation (10 MB split) + daily keep (<= keep files). Best-effort —
     * rotation never breaks the log path.
     */
    private void rotateIfNeeded(Path filePath) {
        try {
            long len = Files.size(filePath);
            if (len >= rotation.sizeBytes) {
                for (int n = rotation.keep - 1; n >= 1; n--) {
                    Path from = numbered(filePath, n);
                    Path to = numbered(filePath, n + 1);
                    if (Files.exists(from)) {
                        if (Files.exists(to)) {
                            Files.delete(to);
                        }
                        Files.move(from, to);
                    }
                }
                if (Files.exists(filePath)) {
                    Files.move(filePath, numbered(filePath, 1));
                }
            }
            if (rotation.daily) {
                List<Path> entries = new ArrayList<>();
                List<Long> mtimes = new ArrayList<>();
                try (Stream<Path> s = Files.list(logDirPath)) {
                    for (Path p : (Iterable<Path>) s::iterator) {
                        String name = p.getFileName().toString();
                        if (!isRotatingLog(name, service)) {
                            continue;
                        }
                        long mtime = 0;
                        try {
                            mtime = Files.getLastModifiedTime(p).toMillis();
                        } catch (Exception ignored) {
                            // treat as oldest
                        }
                        entries.add(p);
                        mtimes.add(mtime);
                    }
                }
                // newest first (stable for ties -> insertion order)
                Integer[] idx = new Integer[entries.size()];
                for (int i = 0; i < idx.length; i++) {
                    idx[i] = i;
                }
                java.util.Arrays.sort(idx,
                        (a, b) -> Long.compare(mtimes.get(b), mtimes.get(a)));
                for (int i = rotation.keep; i < idx.length; i++) {
                    try {
                        Files.delete(entries.get(idx[i]));
                    } catch (Exception ignored) {
                        // best-effort
                    }
                }
            }
        } catch (Exception ignored) {
            // rotation never breaks the log path
        }
    }

    private static Path numbered(Path filePath, int n) {
        return Path.of(filePath + "." + n);
    }

    /** True for {@code <service>-YYYY-MM-DD.log[.N]} rotating-log names only. */
    static boolean isRotatingLog(String name, String service) {
        String prefix = service + "-";
        if (!name.startsWith(prefix)) {
            return false;
        }
        String rest = name.substring(prefix.length());
        if (rest.length() < 10) {
            return false;
        }
        String date = rest.substring(0, 10);
        if (date.charAt(4) != '-' || date.charAt(7) != '-') {
            return false;
        }
        for (int i = 0; i < 10; i++) {
            if (i != 4 && i != 7 && !Character.isDigit(date.charAt(i))) {
                return false;
            }
        }
        String tail = rest.substring(10);
        if (tail.equals(".log")) {
            return true;
        }
        if (tail.startsWith(".log.")) {
            for (int i = 5; i < tail.length(); i++) {
                if (!Character.isDigit(tail.charAt(i))) {
                    return false;
                }
            }
            return true;
        }
        return false;
    }
}
