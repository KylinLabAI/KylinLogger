// kylinlogger — thin Dart wrapper over the KylinLogger core C ABI (dart:ffi).
//
// Glue only (SSoT kylin-sdk-architecture.md §4): type conversion, handle
// lifecycle, error-code -> exception mapping. No business logic lives here.
// The core binary is loaded at runtime (never embedded).

import 'dart:ffi' as ffi;
import 'dart:io' show Platform;

import 'package:ffi/ffi.dart';

typedef _CreateNative = ffi.Pointer<ffi.Void> Function(ffi.Pointer<ffi.Char>);
typedef _CreateDart = ffi.Pointer<ffi.Void> Function(ffi.Pointer<ffi.Char>);

typedef _VoidHandleNative = ffi.Void Function(ffi.Pointer<ffi.Void>);
typedef _VoidHandleDart = void Function(ffi.Pointer<ffi.Void>);

typedef _LogNative = ffi.Int32 Function(ffi.Pointer<ffi.Void>, ffi.Pointer<ffi.Char>,
    ffi.Pointer<ffi.Char>, ffi.Pointer<ffi.Char>, ffi.Pointer<ffi.Char>);
typedef _LogDart = int Function(ffi.Pointer<ffi.Void>, ffi.Pointer<ffi.Char>,
    ffi.Pointer<ffi.Char>, ffi.Pointer<ffi.Char>, ffi.Pointer<ffi.Char>);

typedef _ChildNative = ffi.Pointer<ffi.Void> Function(ffi.Pointer<ffi.Void>, ffi.Pointer<ffi.Char>);
typedef _ChildDart = ffi.Pointer<ffi.Void> Function(ffi.Pointer<ffi.Void>, ffi.Pointer<ffi.Char>);

typedef _SetLevelNative = ffi.Int32 Function(ffi.Pointer<ffi.Void>, ffi.Pointer<ffi.Char>);
typedef _SetLevelDart = int Function(ffi.Pointer<ffi.Void>, ffi.Pointer<ffi.Char>);

typedef _HandleNative = ffi.Int32 Function(ffi.Pointer<ffi.Void>);
typedef _HandleDart = int Function(ffi.Pointer<ffi.Void>);

typedef _DroppedNative = ffi.Uint64 Function(ffi.Pointer<ffi.Void>);
typedef _DroppedDart = int Function(ffi.Pointer<ffi.Void>);

typedef _TracePushNative = ffi.Int32 Function(ffi.Pointer<ffi.Char>, ffi.Pointer<ffi.Char>);
typedef _TracePushDart = int Function(ffi.Pointer<ffi.Char>, ffi.Pointer<ffi.Char>);

typedef _TracePopNative = ffi.Int32 Function();
typedef _TracePopDart = int Function();

typedef _StrNative = ffi.Pointer<ffi.Char> Function();
typedef _StrDart = ffi.Pointer<ffi.Char> Function();

typedef _FreeNative = ffi.Void Function(ffi.Pointer<ffi.Char>);
typedef _FreeDart = void Function(ffi.Pointer<ffi.Char>);

class KylinLoggerError implements Exception {
  KylinLoggerError(this.message);
  final String message;
  @override
  String toString() => 'KylinLoggerError: $message';
}

List<String> _libNames() {
  if (Platform.isWindows) return const ['kylinlogger.dll'];
  if (Platform.isMacOS) return const ['libkylinlogger.dylib'];
  return const ['libkylinlogger.so'];
}

ffi.DynamicLibrary _loadCore() {
  final env = Platform.environment;
  final names = _libNames();
  final candidates = <String>[];
  final explicit = env['KYLINLOGGER_LIB'];
  if (explicit != null && explicit.isNotEmpty) candidates.add(explicit);
  final dir = env['KYLINLOGGER_DIR'];
  if (dir != null && dir.isNotEmpty) {
    for (final n in names) {
      candidates.add('$dir/lib/$n');
      candidates.add('$dir/$n');
    }
  }
  // The repo has a single artifact root (`build/<platform>/<config>/lib`), whose
  // name depends on the host — so no in-tree path is hard-coded here: the library
  // file is located through KYLINLOGGER_LIB / KYLINLOGGER_DIR, both exported by
  // `scripts/build.py build` and `scripts/build.py test`.
  for (final c in candidates) {
    try {
      return ffi.DynamicLibrary.open(c);
    } catch (_) {
      // try next candidate
    }
  }
  for (final n in names) {
    try {
      return ffi.DynamicLibrary.open(n);
    } catch (_) {
      // try OS loader path
    }
  }
  throw KylinLoggerError(
      'KylinLogger core library not found. Set KYLINLOGGER_LIB / KYLINLOGGER_DIR '
      'or build it with: python scripts/build.py build --lang rust --strict. '
      'Tried: $candidates');
}

final _lib = _loadCore();
final _create = _lib.lookupFunction<_CreateNative, _CreateDart>('kylinlogger_create');
final _destroy = _lib.lookupFunction<_VoidHandleNative, _VoidHandleDart>('kylinlogger_destroy');
final _log = _lib.lookupFunction<_LogNative, _LogDart>('kylinlogger_log');
final _child = _lib.lookupFunction<_ChildNative, _ChildDart>('kylinlogger_child');
final _setLevel = _lib.lookupFunction<_SetLevelNative, _SetLevelDart>('kylinlogger_set_level');
final _flush = _lib.lookupFunction<_HandleNative, _HandleDart>('kylinlogger_flush');
final _dropped = _lib.lookupFunction<_DroppedNative, _DroppedDart>('kylinlogger_queue_dropped');
final _tracePush = _lib.lookupFunction<_TracePushNative, _TracePushDart>('kylinlogger_trace_push');
final _tracePop = _lib.lookupFunction<_TracePopNative, _TracePopDart>('kylinlogger_trace_pop');
final _lastErrorFn = _lib.lookupFunction<_StrNative, _StrDart>('kylinlogger_last_error_message');
final _freeString = _lib.lookupFunction<_FreeNative, _FreeDart>('kylinlogger_free_string');
final _version = _lib.lookupFunction<_StrNative, _StrDart>('kylinlogger_version');
final _propHeader = _lib.lookupFunction<_StrNative, _StrDart>('kylinlogger_propagation_header');

const int _ok = 0;

String _takeString(ffi.Pointer<ffi.Char> ptr) {
  if (ptr.address == 0) return '';
  final s = ptr.cast<Utf8>().toDartString();
  _freeString(ptr);
  return s;
}

/// Read a STATIC (do-not-free) C string, e.g. `kylinlogger_version`.
String _takeStaticString(ffi.Pointer<ffi.Char> ptr) =>
    ptr.address == 0 ? '' : ptr.cast<Utf8>().toDartString();

String? _lastError() {
  final s = _takeString(_lastErrorFn());
  return s.isEmpty ? null : s;
}

void _check(int rc) {
  if (rc != _ok) throw KylinLoggerError(_lastError() ?? 'unknown error');
}

ffi.Pointer<ffi.Char> _cstr(String? s) =>
    s == null ? ffi.nullptr : s.toNativeUtf8().cast<ffi.Char>();

class Logger {
  Logger(this._handle);
  ffi.Pointer<ffi.Void> _handle;

  void _emit(String level, String component, String message, Map<String, Object?>? fields) {
    final l = _cstr(level);
    final c = _cstr(component);
    final m = _cstr(message);
    final f = _cstr(fields == null ? null : _jsonEncode(fields));
    try {
      _check(_log(_handle, l, c, m, f));
    } finally {
      malloc.free(l);
      malloc.free(c);
      malloc.free(m);
      if (f.address != 0) malloc.free(f);
    }
  }

  void log(String level, String component, String message, [Map<String, Object?>? fields]) =>
      _emit(level, component, message, fields);
  void trace(String c, String m, [Map<String, Object?>? f]) => _emit('trace', c, m, f);
  void debug(String c, String m, [Map<String, Object?>? f]) => _emit('debug', c, m, f);
  void info(String c, String m, [Map<String, Object?>? f]) => _emit('info', c, m, f);
  void warn(String c, String m, [Map<String, Object?>? f]) => _emit('warn', c, m, f);
  void error(String c, String m, [Map<String, Object?>? f]) => _emit('error', c, m, f);
  void fatal(String c, String m, [Map<String, Object?>? f]) => _emit('fatal', c, m, f);

  Logger child(String component) {
    final c = _cstr(component);
    try {
      final h = _child(_handle, c);
      if (h.address == 0) throw KylinLoggerError(_lastError() ?? 'unknown error');
      return Logger(h);
    } finally {
      malloc.free(c);
    }
  }

  void setLevel(String level) {
    final l = _cstr(level);
    try {
      _check(_setLevel(_handle, l));
    } finally {
      malloc.free(l);
    }
  }

  void flush() => _check(_flush(_handle));
  int queueDropped() => _dropped(_handle).toInt();

  /// Bind a trace context for the duration of [fn] (thread-local push/pop).
  T withTrace<T>(String traceId, String? spanId, T Function() fn) {
    final t = _cstr(traceId);
    final s = _cstr(spanId);
    try {
      _check(_tracePush(t, s));
    } finally {
      malloc.free(t);
      if (s.address != 0) malloc.free(s);
    }
    try {
      return fn();
    } finally {
      _tracePop();
    }
  }

  void close() {
    if (_handle.address != 0) {
      _destroy(_handle);
      _handle = ffi.nullptr;
    }
  }
}

/// Bootstrap the logger. Glue over `kylinlogger_create`.
Logger init({
  required String service,
  String? level,
  String? dest,
  String? logDir,
  bool? testMode,
}) {
  final opts = <String, Object?>{'service': service};
  if (level != null) opts['level'] = level;
  if (dest != null) opts['dest'] = dest;
  if (logDir != null) opts['log_dir'] = logDir;
  if (testMode != null) opts['test_mode'] = testMode;
  final json = _cstr(_jsonEncode(opts));
  try {
    final h = _create(json);
    if (h.address == 0) throw KylinLoggerError(_lastError() ?? 'unknown error');
    return Logger(h);
  } finally {
    malloc.free(json);
  }
}

String coreVersion() => _takeStaticString(_version());
String propagationHeader() => _takeStaticString(_propHeader());

/// Minimal JSON encoder (avoids a package dependency; glue only).
String _jsonEncode(Map<String, Object?> map) {
  final buf = StringBuffer('{');
  var first = true;
  map.forEach((k, v) {
    if (!first) buf.write(',');
    first = false;
    buf.write('"');
    buf.write(_escape(k));
    buf.write('":');
    buf.write(_encodeValue(v));
  });
  buf.write('}');
  return buf.toString();
}

String _encodeValue(Object? v) {
  if (v == null) return 'null';
  if (v is num || v is bool) return '$v';
  if (v is List) return '[${v.map(_encodeValue).join(',')}]';
  if (v is Map) {
    final m = <String, Object?>{};
    v.forEach((k, value) => m['$k'] = value);
    return _jsonEncode(m);
  }
  return '"${_escape('$v')}"';
}

String _escape(String s) {
  final b = StringBuffer();
  for (final r in s.runes) {
    switch (r) {
      case 0x22:
        b.write(r'\"');
      case 0x5c:
        b.write(r'\\');
      case 0x0a:
        b.write(r'\n');
      case 0x0d:
        b.write(r'\r');
      case 0x09:
        b.write(r'\t');
      default:
        if (r < 0x20) {
          b.write('\\u${r.toRadixString(16).padLeft(4, '0')}');
        } else {
          b.writeCharCode(r);
        }
    }
  }
  return b.toString();
}
