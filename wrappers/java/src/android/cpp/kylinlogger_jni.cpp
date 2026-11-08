// JNI bridge between the Android Java backend and the core C ABI.
//
// Glue only: every function converts arguments, calls one core symbol and
// converts the result back. No business logic, no state of its own — the core
// handle stays a raw pointer owned by the Java object.
//
// Address/pointer values cross JNI as jlong (intptr_t); 0 means NULL.
#include <jni.h>

#include <cstdint>
#include <string>

#include "kylinlogger.h"

namespace {

std::string ToUtf8(JNIEnv* env, jstring value) {
    if (value == nullptr) {
        return std::string();
    }
    const char* chars = env->GetStringUTFChars(value, nullptr);
    std::string out(chars == nullptr ? "" : chars);
    if (chars != nullptr) {
        env->ReleaseStringUTFChars(value, chars);
    }
    return out;
}

jstring ToJava(JNIEnv* env, const char* value) {
    return env->NewStringUTF(value == nullptr ? "" : value);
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
    return kylinlogger_trace_push(trace_s.c_str(), span_s.c_str());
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
