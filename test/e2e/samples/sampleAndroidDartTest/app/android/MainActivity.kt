package ai.kylinlab.kylin_e2e

import android.os.Bundle
import android.system.Os
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel
import java.io.File

/**
 * Shell for the Dart sample. An Android app inherits no process environment,
 * so the runner passes its environment and CLI arguments as intent extras and
 * this activity forwards them to Dart over a MethodChannel before the sample
 * starts. TMPDIR is exported here so the core's test-mode redirect and Dart's
 * Directory.systemTemp resolve to the same app-private directory.
 */
class MainActivity : FlutterActivity() {

    private var config: Map<String, Any> = emptyMap()
    private var env: Map<String, String> = emptyMap()

    override fun onCreate(savedInstanceState: Bundle?) {
        val tmp = File(filesDir, "e2e-tmp").apply { mkdirs() }
        Os.setenv("TMPDIR", tmp.absolutePath, true)
        val forwarded = mutableMapOf<String, String>()
        intent?.extras?.keySet()?.forEach { key ->
            if (key.startsWith(ENV_PREFIX)) {
                val name = key.removePrefix(ENV_PREFIX)
                val value = intent.getStringExtra(key) ?: ""
                // The core reads the process environment, so every value the
                // sample sees in Dart must also be visible to the native side.
                Os.setenv(name, value, true)
                forwarded[name] = value
            }
        }
        env = forwarded
        config = mapOf(
            "args" to (intent?.getStringExtra("kylin_args") ?: ""),
            "env" to env,
            // The core redirects test-mode logs to TMPDIR; the sample must resolve
            // its temp root to the same directory, so the shell names it explicitly.
            "tmpdir" to tmp.absolutePath,
        )
        super.onCreate(savedInstanceState)
    }

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "kylin_e2e")
            .setMethodCallHandler { call, result ->
                if (call.method == "config") {
                    result.success(config)
                } else {
                    result.notImplemented()
                }
            }
    }

    private companion object {
        const val ENV_PREFIX = "kylin_env_"
    }
}
