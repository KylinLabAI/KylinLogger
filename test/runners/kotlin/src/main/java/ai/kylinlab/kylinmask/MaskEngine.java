package ai.kylinlab.kylinmask;

/**
 * Thin facade over the JNA C-FFI binding — the class the KylinLogger Kotlin
 * adapter resolves REFLECTIVELY ({@code Class.forName(
 * "ai.kylinlab.kylinmask.MaskEngine")}, ctor {@code (String)} +
 * {@code #maskJson(String)}). Keeping it in the conformance runner means the
 * adapter itself ships with zero dependencies beyond kotlin-stdlib; hosts
 * supply their own KylinMask engine on the runtime classpath.
 */
public final class MaskEngine {

    private final KylinMask.Engine engine;

    public MaskEngine(String jsonConfig) {
        this.engine = new KylinMask.Engine(jsonConfig);
    }

    /** Structured (key-based) masking of a JSON string (logger-v1 profile). */
    public String maskJson(String json) {
        return engine.maskJson(json);
    }

    /** Deterministically release the native engine (idempotent). */
    public void destroy() {
        engine.destroy();
    }
}
