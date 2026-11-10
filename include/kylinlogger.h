/*
 * kylinlogger.h — KylinLogger core C ABI (the stable cross-language boundary).
 *
 * Per kylin-sdk-architecture.md §2.2 this header is the SDK's API contract:
 * every language wrapper (wrappers/<lang>/) depends ONLY on this file and
 * contains zero business logic. Deleting/changing a signature is a breaking
 * change and requires a major version bump.
 *
 * Conventions:
 *   - Opaque handle: create -> use -> destroy. Never free a handle here.
 *   - Error passing: functions return an int32_t error code (KYLOGGER_OK == 0);
 *     details are read via kylinlogger_last_error_message() (per-thread).
 *   - Strings are UTF-8, NUL-terminated at the boundary. Any string RETURNED by
 *     this library must be released with kylinlogger_free_string().
 *     NOTE: §2.2 of the architecture requires explicit byte lengths; ABI v1
 *     keeps NUL-terminated `const char*` for loader simplicity, so a value with
 *     an embedded NUL is truncated at the boundary — avoid embedded NULs.
 *     Adding a length-carrying entry point changes this contract's surface and
 *     therefore requires KYLOGGER_ABI_VERSION_MAJOR to be bumped together with a
 *     new reviewed case-set version; it is never a silent signature edit.
 *   - Threading: KylinLoggerHandle is Send (a handle created on one thread may
 *     be used on another) and all entry points are safe to call concurrently;
 *     the core serialises access to shared state. The trace-context carrier is
 *     thread-local, so trace_push/trace_pop must be balanced on the SAME thread.
 */
#ifndef KYLOGGER_H
#define KYLOGGER_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/*
 * C ABI major version (kylin-sdk-architecture.md §2.2 / §6). This header is the
 * SDK's API contract: bump this ONLY when an existing exported signature is
 * deleted or changed, together with a new reviewed E2E case-set version. Adding
 * a purely additive declaration keeps the major version unchanged.
 */
#define KYLOGGER_ABI_VERSION_MAJOR 1

/* Error codes (i32). */
#define KYLOGGER_OK 0
#define KYLOGGER_ERR_INVALID_ARG (-1)
#define KYLOGGER_ERR_NULL_HANDLE (-2)
#define KYLOGGER_ERR_INTERNAL (-3)

/* Opaque logger handle. */
typedef struct KylinLoggerHandle KylinLoggerHandle;

/* Core semantic version (static; do NOT free). */
const char *kylinlogger_version(void);

/* The single-sourced propagation header name ("X-Trace-Id"); static, do NOT free. */
const char *kylinlogger_propagation_header(void);

/*
 * Create a logger.
 *   options_json — UTF-8 JSON object (may be NULL/empty for defaults):
 *     { "service": "my-app",
 *       "level": "info",        // trace|debug|info|warn|error|fatal (optional)
 *       "dest": "file",         // file|console, comma-combined (optional);
 *                               //   oslog/logcat currently echo to stdout (reserved)
 *       "log_dir": "/var/log",  // optional
 *       "test_mode": false }    // optional
 * Returns a handle, or NULL on failure (see kylinlogger_last_error_message).
 */
KylinLoggerHandle *kylinlogger_create(const char *options_json);

/* Destroy a handle from kylinlogger_create/kylinlogger_child. NULL is a no-op. */
void kylinlogger_destroy(KylinLoggerHandle *h);

/*
 * Log one record. fields_json is an optional UTF-8 JSON object (NULL/empty = none).
 * Returns KYLOGGER_OK or an error code.
 */
int32_t kylinlogger_log(KylinLoggerHandle *h,
                        const char *level,
                        const char *component,
                        const char *message,
                        const char *fields_json);

/* Create a child logger with a fixed component name. Caller must destroy it. */
KylinLoggerHandle *kylinlogger_child(KylinLoggerHandle *h, const char *component);

/* Adjust the runtime severity gate. */
int32_t kylinlogger_set_level(KylinLoggerHandle *h, const char *level);

/* Drain the async queue (blocks until empty + idle). */
int32_t kylinlogger_flush(KylinLoggerHandle *h);

/* Records dropped by the bounded queue (overflow counter, ACR-8). */
uint64_t kylinlogger_queue_dropped(KylinLoggerHandle *h);

/* Bind/unbind a trace context on the current thread (balance push/pop). */
int32_t kylinlogger_trace_push(const char *trace_id, const char *span_id);
int32_t kylinlogger_trace_pop(void);

/*
 * Last error message on the current thread; caller frees with
 * kylinlogger_free_string. NULL when no error was recorded.
 */
char *kylinlogger_last_error_message(void);

/* Free a string returned by this library. */
void kylinlogger_free_string(char *s);

#ifdef __cplusplus
} /* extern "C" */
#endif

#endif /* KYLOGGER_H */
