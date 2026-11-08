// JNI bridge between the Android Java backend and the core C ABI.
//
// Glue only: every function converts arguments, calls one core symbol and
// converts the result back. No business logic, no state of its own — the core
// handle stays a raw pointer owned by the Java object.
//
// Address/pointer values cross JNI as jlong (intptr_t); 0 means NULL.
#include <jni.h>

#include <cstdint>
#include <cstring>
#include <mutex>
#include <string>

#include "kylinlogger.h"

namespace {

// JNI's own string helpers speak *modified* UTF-8 (supplementary characters are
// split into surrogate pairs), which diverges from the standard UTF-8 the C ABI
// carries. Both directions therefore go through java.lang.String byte arrays with
// the "UTF-8" charset, the same bytes the FFM backend allocates.
//
// The class, its method ids and the charset string are resolved once and held as
// global refs: `log` is the hot path and those lookups are per-record work
// otherwise. The ids are process-wide, so a single cache serves every thread.
struct Utf8Handles {
    jclass string_class = nullptr;
    jmethodID get_bytes = nullptr;
    jmethodID ctor = nullptr;
    jstring charset = nullptr;
};

Utf8Handles& Handles(JNIEnv* env) {
    static Utf8Handles handles;
    static std::once_flag once;
    std::call_once(once, [env] {
        jclass local_class = env->FindClass("java/lang/String");
        handles.string_class = static_cast<jclass>(env->NewGlobalRef(local_class));
        env->DeleteLocalRef(local_class);
        handles.get_bytes = env->GetMethodID(handles.string_class, "getBytes", "(Ljava/lang/String;)[B");
        handles.ctor = env->GetMethodID(handles.string_class, "<init>", "([BLjava/lang/String;)V");
        jstring local_charset = env->NewStringUTF("UTF-8");
        handles.charset = static_cast<jstring>(env->NewGlobalRef(local_charset));
        env->DeleteLocalRef(local_charset);
    });
    return handles;
}

std::string ToUtf8(JNIEnv* env, jstring value) {
    if (value == nullptr) {
        return std::string();
    }
    Utf8Handles& handles = Handles(env);
    jbyteArray bytes = static_cast<jbyteArray>(
            env->CallObjectMethod(value, handles.get_bytes, handles.charset));
    if (bytes == nullptr || env->ExceptionCheck()) {
        env->ExceptionClear();
        return std::string();
    }
    jsize length = env->GetArrayLength(bytes);
    std::string out(static_cast<size_t>(length), '\0');
    env->GetByteArrayRegion(bytes, 0, length, reinterpret_cast<jbyte*>(&out[0]));
    env->DeleteLocalRef(bytes);
    return out;
}

jstring ToJava(JNIEnv* env, const char* value) {
    const char* text = value == nullptr ? "" : value;
    size_t length = std::strlen(text);
    Utf8Handles& handles = Handles(env);
    jbyteArray bytes = env->NewByteArray(static_cast<jsize>(length));
    env->SetByteArrayRegion(bytes, 0, static_cast<jsize>(length),
                            reinterpret_cast<const jbyte*>(text));
    jstring out = static_cast<jstring>(
            env->NewObject(handles.string_class, handles.ctor, bytes, handles.charset));
    env->DeleteLocalRef(bytes);
    return out;
}

KylinLoggerHandle* HandleOf(jlong handle) {
    return reinterpret_cast<KylinLoggerHandle*>(static_cast<intptr_t>(handle));
}

}  // namespace

extern "C" {

JNIEXPORT jstring JNICALL
Java_ai_kylinlab_kylinlogger_KylinLogger_nVersion(JNIEnv* env, jclass) {
    return ToJava(env, kylinlogger_version());
}

JNIEXPORT jstring JNICALL
Java_ai_kylinlab_kylinlogger_KylinLogger_nPropagationHeader(JNIEnv* env, jclass) {
    return ToJava(env, kylinlogger_propagation_header());
}

JNIEXPORT jlong JNICALL
Java_ai_kylinlab_kylinlogger_KylinLogger_nCreate(JNIEnv* env, jclass, jstring options_json) {
    std::string json = ToUtf8(env, options_json);
    return static_cast<jlong>(reinterpret_cast<intptr_t>(kylinlogger_create(json.c_str())));
}

JNIEXPORT void JNICALL
Java_ai_kylinlab_kylinlogger_KylinLogger_nDestroy(JNIEnv*, jclass, jlong handle) {
    kylinlogger_destroy(HandleOf(handle));
}

JNIEXPORT jint JNICALL
Java_ai_kylinlab_kylinlogger_KylinLogger_nLog(JNIEnv* env, jclass, jlong handle,
                                              jstring level, jstring component,
                                              jstring message, jstring fields_json) {
    std::string level_s = ToUtf8(env, level);
    std::string component_s = ToUtf8(env, component);
    std::string message_s = ToUtf8(env, message);
    std::string fields_s = ToUtf8(env, fields_json);
    const char* fields = fields_json == nullptr ? nullptr : fields_s.c_str();
    return kylinlogger_log(HandleOf(handle), level_s.c_str(), component_s.c_str(),
                           message_s.c_str(), fields);
}

JNIEXPORT jlong JNICALL
Java_ai_kylinlab_kylinlogger_KylinLogger_nChild(JNIEnv* env, jclass, jlong handle,
                                                jstring component) {
    std::string component_s = ToUtf8(env, component);
    return static_cast<jlong>(
        reinterpret_cast<intptr_t>(kylinlogger_child(HandleOf(handle), component_s.c_str())));
}

JNIEXPORT jint JNICALL
Java_ai_kylinlab_kylinlogger_KylinLogger_nSetLevel(JNIEnv* env, jclass, jlong handle,
                                                   jstring level) {
    std::string level_s = ToUtf8(env, level);
    return kylinlogger_set_level(HandleOf(handle), level_s.c_str());
}

JNIEXPORT jint JNICALL
Java_ai_kylinlab_kylinlogger_KylinLogger_nFlush(JNIEnv*, jclass, jlong handle) {
    return kylinlogger_flush(HandleOf(handle));
}

JNIEXPORT jlong JNICALL
Java_ai_kylinlab_kylinlogger_KylinLogger_nQueueDropped(JNIEnv*, jclass, jlong handle) {
    return static_cast<jlong>(kylinlogger_queue_dropped(HandleOf(handle)));
}

JNIEXPORT jint JNICALL
Java_ai_kylinlab_kylinlogger_KylinLogger_nTracePush(JNIEnv* env, jclass, jstring trace_id,
                                                    jstring span_id) {
    std::string trace_s = ToUtf8(env, trace_id);
    std::string span_s = ToUtf8(env, span_id);
    // A null span must reach the core as NULL, exactly as the FFM backend's
    // cstr() does; an empty string would be a different span.
    const char* span = span_id == nullptr ? nullptr : span_s.c_str();
    return kylinlogger_trace_push(trace_s.c_str(), span);
}

JNIEXPORT jint JNICALL
Java_ai_kylinlab_kylinlogger_KylinLogger_nTracePop(JNIEnv*, jclass) {
    return kylinlogger_trace_pop();
}

JNIEXPORT jstring JNICALL
Java_ai_kylinlab_kylinlogger_KylinLogger_nLastError(JNIEnv* env, jclass) {
    const char* raw = kylinlogger_last_error_message();
    std::string copy = raw == nullptr ? "" : raw;
    if (raw != nullptr) {
        kylinlogger_free_string(const_cast<char*>(raw));
    }
    return ToJava(env, copy.c_str());
}

}  // extern "C"
