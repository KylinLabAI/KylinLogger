/*
 * kylinlogger NAPI bridge (HarmonyOS / OpenHarmony).
 *
 * Glue only (SSoT kylin-sdk-architecture.md §4): argument conversion, opaque
 * handle plumbing and error-code passthrough. No business logic and no state
 * of its own -- every entry forwards to the core C ABI in include/kylinlogger.h.
 *
 * This module is `libkylinlogger_napi.so`; the core is linked as a private
 * shared library `libkylinlogger.so`. The two SONAMEs must differ, otherwise
 * the loader would resolve the NAPI module onto the core library.
 *
 * Handles are NAPI externals. The caller owns them and must call `destroy`
 * exactly once; a dropped handle leaks, matching the TS wrapper's contract.
 */
#include <napi/native_api.h>

#include <cstddef>
#include <string>
#include <vector>

#include "kylinlogger.h"

namespace {

constexpr const char *kModuleName = "kylinlogger_napi";

// Reads one argv slot as UTF-8. Absent, null, undefined or non-string values
// are reported as "not provided" so optional ABI arguments map to NULL.
bool ReadStringArg(napi_env env, napi_value value, std::string *out) {
  if (value == nullptr) return false;
  napi_valuetype type = napi_undefined;
  if (napi_typeof(env, value, &type) != napi_ok || type != napi_string) return false;
  size_t length = 0;
  if (napi_get_value_string_utf8(env, value, nullptr, 0, &length) != napi_ok) return false;
  std::vector<char> buffer(length + 1, '\0');
  if (napi_get_value_string_utf8(env, value, buffer.data(), buffer.size(), &length) != napi_ok) {
    return false;
  }
  *out = std::string(buffer.data(), length);
  return true;
}

KylinLoggerHandle *ReadHandleArg(napi_env env, napi_value value) {
  if (value == nullptr) return nullptr;
  void *pointer = nullptr;
  if (napi_get_value_external(env, value, &pointer) != napi_ok) return nullptr;
  return static_cast<KylinLoggerHandle *>(pointer);
}

napi_value WrapHandle(napi_env env, KylinLoggerHandle *handle) {
  napi_value out = nullptr;
  if (handle == nullptr) {
    napi_get_null(env, &out);
    return out;
  }
  napi_create_external(env, handle, nullptr, nullptr, &out);
  return out;
}

napi_value Int32Result(napi_env env, int32_t code) {
  napi_value out = nullptr;
  napi_create_int32(env, code, &out);
  return out;
}

napi_value Undefined(napi_env env) {
  napi_value out = nullptr;
  napi_get_undefined(env, &out);
  return out;
}

napi_value Version(napi_env env, napi_callback_info) {
  napi_value out = nullptr;
  const char *version = kylinlogger_version();
  napi_create_string_utf8(env, version == nullptr ? "" : version, NAPI_AUTO_LENGTH, &out);
  return out;
}

napi_value PropHeader(napi_env env, napi_callback_info) {
  napi_value out = nullptr;
  const char *header = kylinlogger_propagation_header();
  napi_create_string_utf8(env, header == nullptr ? "" : header, NAPI_AUTO_LENGTH, &out);
  return out;
}

napi_value Create(napi_env env, napi_callback_info info) {
  size_t argc = 1;
  napi_value argv[1] = {nullptr};
  napi_get_cb_info(env, info, &argc, argv, nullptr, nullptr);
  std::string options;
  const char *options_json = ReadStringArg(env, argv[0], &options) ? options.c_str() : nullptr;
  return WrapHandle(env, kylinlogger_create(options_json));
}

napi_value Destroy(napi_env env, napi_callback_info info) {
  size_t argc = 1;
  napi_value argv[1] = {nullptr};
  napi_get_cb_info(env, info, &argc, argv, nullptr, nullptr);
  kylinlogger_destroy(ReadHandleArg(env, argv[0]));
  return Undefined(env);
}

napi_value Log(napi_env env, napi_callback_info info) {
  size_t argc = 5;
  napi_value argv[5] = {nullptr, nullptr, nullptr, nullptr, nullptr};
  napi_get_cb_info(env, info, &argc, argv, nullptr, nullptr);
  std::string level;
  std::string component;
  std::string message;
  std::string fields;
  const char *level_c = ReadStringArg(env, argv[1], &level) ? level.c_str() : nullptr;
  const char *component_c = ReadStringArg(env, argv[2], &component) ? component.c_str() : nullptr;
  const char *message_c = ReadStringArg(env, argv[3], &message) ? message.c_str() : nullptr;
  const char *fields_c = ReadStringArg(env, argv[4], &fields) ? fields.c_str() : nullptr;
  KylinLoggerHandle *handle = ReadHandleArg(env, argv[0]);
  return Int32Result(env, kylinlogger_log(handle, level_c, component_c, message_c, fields_c));
}

napi_value Child(napi_env env, napi_callback_info info) {
  size_t argc = 2;
  napi_value argv[2] = {nullptr, nullptr};
  napi_get_cb_info(env, info, &argc, argv, nullptr, nullptr);
  std::string component;
  const char *component_c = ReadStringArg(env, argv[1], &component) ? component.c_str() : nullptr;
  return WrapHandle(env, kylinlogger_child(ReadHandleArg(env, argv[0]), component_c));
}

napi_value SetLevel(napi_env env, napi_callback_info info) {
  size_t argc = 2;
  napi_value argv[2] = {nullptr, nullptr};
  napi_get_cb_info(env, info, &argc, argv, nullptr, nullptr);
  std::string level;
  const char *level_c = ReadStringArg(env, argv[1], &level) ? level.c_str() : nullptr;
  return Int32Result(env, kylinlogger_set_level(ReadHandleArg(env, argv[0]), level_c));
}

napi_value Flush(napi_env env, napi_callback_info info) {
  size_t argc = 1;
  napi_value argv[1] = {nullptr};
  napi_get_cb_info(env, info, &argc, argv, nullptr, nullptr);
  return Int32Result(env, kylinlogger_flush(ReadHandleArg(env, argv[0])));
}

napi_value QueueDropped(napi_env env, napi_callback_info info) {
  size_t argc = 1;
  napi_value argv[1] = {nullptr};
  napi_get_cb_info(env, info, &argc, argv, nullptr, nullptr);
  // uint64 -> double: exact up to 2^53, far above any realistic drop count.
  napi_value out = nullptr;
  napi_create_double(env, static_cast<double>(kylinlogger_queue_dropped(ReadHandleArg(env, argv[0]))), &out);
  return out;
}

napi_value TracePush(napi_env env, napi_callback_info info) {
  size_t argc = 2;
  napi_value argv[2] = {nullptr, nullptr};
  napi_get_cb_info(env, info, &argc, argv, nullptr, nullptr);
  std::string trace_id;
  std::string span_id;
  const char *trace_c = ReadStringArg(env, argv[0], &trace_id) ? trace_id.c_str() : nullptr;
  const char *span_c = ReadStringArg(env, argv[1], &span_id) ? span_id.c_str() : nullptr;
  return Int32Result(env, kylinlogger_trace_push(trace_c, span_c));
}

napi_value TracePop(napi_env env, napi_callback_info) {
  return Int32Result(env, kylinlogger_trace_pop());
}

napi_value LastErrorMessage(napi_env env, napi_callback_info) {
  char *message = kylinlogger_last_error_message();
  napi_value out = nullptr;
  if (message == nullptr) {
    napi_get_null(env, &out);
    return out;
  }
  napi_create_string_utf8(env, message, NAPI_AUTO_LENGTH, &out);
  kylinlogger_free_string(message);
  return out;
}

napi_value Init(napi_env env, napi_value exports) {
  napi_property_descriptor descriptors[] = {
      {"version", nullptr, Version, nullptr, nullptr, nullptr, napi_default, nullptr},
      {"propagationHeader", nullptr, PropHeader, nullptr, nullptr, nullptr, napi_default, nullptr},
      {"create", nullptr, Create, nullptr, nullptr, nullptr, napi_default, nullptr},
      {"destroy", nullptr, Destroy, nullptr, nullptr, nullptr, napi_default, nullptr},
      {"log", nullptr, Log, nullptr, nullptr, nullptr, napi_default, nullptr},
      {"child", nullptr, Child, nullptr, nullptr, nullptr, napi_default, nullptr},
      {"setLevel", nullptr, SetLevel, nullptr, nullptr, nullptr, napi_default, nullptr},
      {"flush", nullptr, Flush, nullptr, nullptr, nullptr, napi_default, nullptr},
      {"queueDropped", nullptr, QueueDropped, nullptr, nullptr, nullptr, napi_default, nullptr},
      {"tracePush", nullptr, TracePush, nullptr, nullptr, nullptr, napi_default, nullptr},
      {"tracePop", nullptr, TracePop, nullptr, nullptr, nullptr, napi_default, nullptr},
      {"lastErrorMessage", nullptr, LastErrorMessage, nullptr, nullptr, nullptr, napi_default, nullptr},
  };
  napi_define_properties(env, exports, sizeof(descriptors) / sizeof(descriptors[0]), descriptors);
  return exports;
}

napi_module g_module = {
    .nm_version = 1,
    .nm_flags = 0,
    .nm_filename = nullptr,
    .nm_register_func = Init,
    .nm_modname = kModuleName,
    .nm_priv = nullptr,
    .reserved = {nullptr},
};

}  // namespace

extern "C" __attribute__((constructor)) void RegisterKylinLoggerNapiModule(void) {
  napi_module_register(&g_module);
}
