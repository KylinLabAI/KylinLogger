package ai.kylinlab.kylinmask;

import com.sun.jna.Library;
import com.sun.jna.Native;
import com.sun.jna.Pointer;

/**
 * Minimal JNA binding over the KylinMask C-FFI core, API-compatible with the
 * structured "mask JSON" entry of the published Java package
 * (KylinMask java-any jar). Lives in the conformance runner so the
 * kylinlogger Java adapter stays dependency-free — the adapter loads this
 * class via reflection by fully-qualified name and only ever calls
 * {@code Engine(String)} + {@code Engine#maskJson(String)}.
 *
 * <p>Requires {@code libkylinmask} on {@code jna.library.path} — the packaged
 * cdylib in the binary package's {@code lib/} directory (the gitignored vendor
 * cache {@code vendor/kylinmask/lib}, provisioned by
 * {@code tools/build.py kylinmask-pull}).</p>
 */
public final class KylinMask {

    public interface Lib extends Library {
        Lib INSTANCE = Native.load("kylinmask", Lib.class);

        Pointer kylinmask_create(String json);

        void kylinmask_destroy(Pointer e);

        Pointer kylinmask_mask_json(Pointer e, String json);

        void kylinmask_free_string(Pointer p);
    }

    private KylinMask() {
    }

    /** The masking engine (structured logger-v1). */
    public static class Engine {
        private Pointer handle;

        public Engine(String jsonConfig) {
            handle = Lib.INSTANCE.kylinmask_create(jsonConfig);
            if (handle == null) {
                throw new IllegalArgumentException("invalid KylinMask config");
            }
        }

        /**
         * Structured (key-based) masking of a JSON string. Requires an engine
         * created with a structured config (e.g. the logger-v1 profile);
         * throws when the engine has no structured config or the input is
         * invalid JSON. Output is byte-identical across all language SDKs.
         */
        public String maskJson(String json) {
            Pointer p = Lib.INSTANCE.kylinmask_mask_json(handle, json);
            if (p == null) {
                throw new RuntimeException("KylinMask: mask_json unsupported or invalid JSON");
            }
            try {
                return p.getString(0);
            } finally {
                Lib.INSTANCE.kylinmask_free_string(p);
            }
        }

        /** Deterministically release the native engine (idempotent). */
        public void destroy() {
            if (handle != null) {
                Lib.INSTANCE.kylinmask_destroy(handle);
                handle = null;
            }
        }
    }
}
