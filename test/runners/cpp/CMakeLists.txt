# test/runners/cpp — KylinLogger C++ conformance suite (24 E2E cases).
#
# Builds `kylinlogger-conformance` against the header-only C++ adapter and the
# KylinMask native lib (one-way dependency). Point KYLINMASK_DIR at a KylinMask
# checkout with its native lib already built (`cargo build --release`).
#
#   cmake -S test/runners/cpp -B build/cpp-conformance
#   cmake --build build/cpp-conformance --config Release
#   KYLINMASK_DIR=<kylinmask checkout> ./build/cpp-conformance/kylinlogger-conformance
cmake_minimum_required(VERSION 3.16)
project(kylinlogger_conformance LANGUAGES CXX)

if(NOT DEFINED ENV{KYLINMASK_DIR})
    message(FATAL_ERROR "KYLINMASK_DIR must point at a KylinMask checkout (one-way dependency)")
endif()
set(KYLINMASK_DIR "$ENV{KYLINMASK_DIR}")

add_subdirectory("${CMAKE_CURRENT_SOURCE_DIR}/../../../adapters/cpp" kylinlogger_cpp)

add_executable(kylinlogger-conformance main.cpp)
target_link_libraries(kylinlogger-conformance PRIVATE kylinlogger_cpp)
target_compile_features(kylinlogger-conformance PRIVATE cxx_std_17)

# KylinMask headers come via kylinlogger_cpp (KYLINMASK_DIR was set when that
# target was configured); link the native import/static lib. Prefer the DLL
# import lib on Windows (kylinmask.dll.lib): linking the 20MB+ static
# kylinmask.lib drags in Rust std's Windows system deps (ws2_32/ntdll) and
# fails under MSVC.
set(KM_LIB_DIR "${KYLINMASK_DIR}/target/release")
if(WIN32 AND EXISTS "${KM_LIB_DIR}/kylinmask.dll.lib")
    target_link_libraries(kylinlogger-conformance PRIVATE "${KM_LIB_DIR}/kylinmask.dll.lib")
elseif(EXISTS "${KM_LIB_DIR}/kylinmask.lib")
    target_link_libraries(kylinlogger-conformance PRIVATE "${KM_LIB_DIR}/kylinmask.lib")
elseif(EXISTS "${KM_LIB_DIR}/libkylinmask.a")
    target_link_libraries(kylinlogger-conformance PRIVATE "${KM_LIB_DIR}/libkylinmask.a")
else()
    message(FATAL_ERROR "KylinMask native lib not found in ${KM_LIB_DIR}")
endif()

if(WIN32)
    # Find the built DLL at runtime.
    target_compile_definitions(kylinlogger-conformance PRIVATE KYLINMASK_DLL_DIR="${KM_LIB_DIR}")
endif()
