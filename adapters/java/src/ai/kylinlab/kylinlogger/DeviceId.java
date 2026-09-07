package ai.kylinlab.kylinlogger;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.util.Locale;

/**
 * device-id — SHA-256(stable id)[:16], persisted (ACR-4).
 * Port of the Rust adapter's {@code device_id.rs}. The ID is stored in the
 * config dir ({@code device_id.json}) so it stays stable across processes.
 */
public final class DeviceId {

    private static volatile String cache;

    private DeviceId() {
    }

    /** Stable per-device source, in priority order (env override -> hostname fallback). */
    public static String stableSource() {
        for (String key : new String[]{"KYLIN_STABLE_ID", "DEVICE_ID_SOURCE"}) {
            String v = Env.get(key);
            if (v != null && !v.trim().isEmpty()) {
                return v;
            }
        }
        String v = Env.get("COMPUTERNAME");
        if (v == null) {
            v = Env.get("HOSTNAME");
        }
        return v == null ? "unknown-device" : v;
    }

    /** SHA-256(stable_id)[:16] — hex digest, never reversible. */
    public static String hash16(String input) {
        try {
            MessageDigest md = MessageDigest.getInstance("SHA-256");
            byte[] out = md.digest(input.getBytes(StandardCharsets.UTF_8));
            StringBuilder sb = new StringBuilder(64);
            for (byte b : out) {
                sb.append(String.format("%02x", b & 0xff));
            }
            return sb.substring(0, 16);
        } catch (Exception e) {
            // SHA-256 is guaranteed on every JDK; keep the method total.
            throw new IllegalStateException("SHA-256 unavailable", e);
        }
    }

    static Path idFile() {
        return PathResolver.configDir().resolve("device_id.json");
    }

    /** Load the persisted device_id, or create + persist a new one. Idempotent. */
    public static synchronized String loadOrCreate() {
        if (cache != null) {
            return cache;
        }
        Path file = idFile();
        String id = null;
        try {
            String text = Files.readString(file);
            Json.Value v = Json.parse(text);
            Json.Value dv = v.get("device_id");
            if (dv != null && dv.isString()) {
                String s = dv.asString();
                if (s.length() == 16 && isHex(s)) {
                    id = s;
                }
            }
        } catch (Exception ignored) {
            // not present / unreadable / malformed -> create below
        }
        if (id == null) {
            id = hash16(stableSource());
            // Persist best-effort; a failure degrades to in-memory only (non-fatal).
            try {
                Files.createDirectories(file.getParent());
                Files.writeString(file,
                        "{\"device_id\":\"" + id + "\",\"source\":\"env-or-hostname\"}");
            } catch (Exception ignored) {
                // non-fatal
            }
        }
        cache = id;
        return id;
    }

    private static boolean isHex(String s) {
        for (int i = 0; i < s.length(); i++) {
            char c = s.charAt(i);
            boolean hex = (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F');
            if (!hex) {
                return false;
            }
        }
        return true;
    }

    /** In-memory current value; loads if not yet loaded. */
    public static String current() {
        return loadOrCreate();
    }

    /** Lowercased hex digest (used by the conformance runner for pattern checks). */
    static String lower(String s) {
        return s.toLowerCase(Locale.ROOT);
    }
}
