# adapters/cpp — KylinLogger C++ adapter (header-only, C++17).
#
# The adapter is a self-contained header-only library: every core module lives
# in include/kylinlogger/*.hpp and mirrors the Rust reference module set
# (adapter, envelope, level-gate, trace-context, device-id, async-queue,
# redaction-sink, destinations, path-resolver) plus a small platform.hpp glue
# (env/pid helpers) and json.hpp (dependency-free JSON).
#
# One-way dependency KylinLogger -> KylinMask: the redaction sink delegates to
# the KylinMask C++ wrapper. Consumers must point KYLINMASK_DIR at a KylinMask
# checkout and link its native lib (see test/runners/cpp/CMakeLists.txt).
cmake_minimum_required(VERSION 3.16)
project(kylinlogger_cpp VERSION 0.1.0 LANGUAGES CXX)

add_library(kylinlogger_cpp INTERFACE)
target_include_directories(kylinlogger_cpp INTERFACE
    $<BUILD_INTERFACE:${CMAKE_CURRENT_SOURCE_DIR}/include>
    $<INSTALL_INTERFACE:include>)
target_compile_features(kylinlogger_cpp INTERFACE cxx_std_17)

# One-way dependency: KylinLogger -> KylinMask (redaction-sink only).
# Guard against a defined-but-empty KYLINMASK_DIR (would yield a broken
# "/wrappers/cpp/include" include path).
if(DEFINED ENV{KYLINMASK_DIR} AND NOT "$ENV{KYLINMASK_DIR}" STREQUAL "")
    target_include_directories(kylinlogger_cpp INTERFACE
        "$ENV{KYLINMASK_DIR}/wrappers/cpp/include"
        "$ENV{KYLINMASK_DIR}/core/include")
endif()
