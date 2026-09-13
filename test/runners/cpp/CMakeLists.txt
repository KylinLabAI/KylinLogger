# test/runners/cpp — KylinLogger C++ conformance suite (24 E2E cases).
#
# Builds `kylinlogger-conformance` against the header-only C++ adapter and the
# KylinMask native lib (one-way dependency). KYLINMASK_DIR points at the
# KylinMask BINARY package (vendor cache pulled from KylinArtifacts via
# `tools/build.py kylinmask-pull`).
#
#   python tools/build.py kylinmask-pull
#   cmake -S test/runners/cpp -B build/cpp-conformance
#   cmake --build build/cpp-conformance --config Release
#   ./build/cpp-conformance/kylinlogger-conformance
cmake_minimum_required(VERSION 3.16)
project(kylinlogger_conformance LANGUAGES CXX)

if(NOT DEFINED ENV{KYLINMASK_DIR})
    message(FATAL_ERROR "KYLINMASK_DIR must point at the KylinMask binary package (vendor cache — see tools/build.py kylinmask-pull)")
endif()
set(KYLINMASK_DIR "$ENV{KYLINMASK_DIR}")

add_subdirectory("${CMAKE_CURRENT_SOURCE_DIR}/../../../adapters/cpp" kylinlogger_cpp)

add_executable(kylinlogger-conformance main.cpp)
target_link_libraries(kylinlogger-conformance PRIVATE kylinlogger_cpp)
target_compile_features(kylinlogger-conformance PRIVATE cxx_std_17)

# KylinMask headers come via kylinlogger_cpp (KYLINMASK_DIR was set when that
# target was configured); link the packaged native lib. Prefer the DYNAMIC
# lib on every platform: the published darwin libkylinmask.a is a GNU/SysV
# archive Apple ld64 cannot read, and on Windows the 20MB+ static kylinmask.lib
# drags in Rust std's system deps (ws2_32/ntdll) and fails under MSVC. The
# static lib stays a last-resort fallback (e.g. linux glibc consumers).
set(KM_LIB_DIR "${KYLINMASK_DIR}/lib")
if(WIN32 AND EXISTS "${KM_LIB_DIR}/kylinmask.dll.lib")
    target_link_libraries(kylinlogger-conformance PRIVATE "${KM_LIB_DIR}/kylinmask.dll.lib")
elseif(APPLE AND EXISTS "${KM_LIB_DIR}/libkylinmask.dylib")
    target_link_libraries(kylinlogger-conformance PRIVATE "${KM_LIB_DIR}/libkylinmask.dylib")
elseif(UNIX AND EXISTS "${KM_LIB_DIR}/libkylinmask.so")
    target_link_libraries(kylinlogger-conformance PRIVATE "${KM_LIB_DIR}/libkylinmask.so")
elseif(EXISTS "${KM_LIB_DIR}/libkylinmask.a")
    target_link_libraries(kylinlogger-conformance PRIVATE "${KM_LIB_DIR}/libkylinmask.a")
elseif(EXISTS "${KM_LIB_DIR}/kylinmask.lib")
    target_link_libraries(kylinlogger-conformance PRIVATE "${KM_LIB_DIR}/kylinmask.lib")
else()
    message(FATAL_ERROR "KylinMask native lib not found in ${KM_LIB_DIR}")
endif()

# Resolve a packaged @rpath dylib / $ORIGIN-less .so at run time even without
# DYLD_LIBRARY_PATH/LD_LIBRARY_PATH (build.py exports those as well).
if(APPLE OR UNIX)
    set_target_properties(kylinlogger-conformance PROPERTIES
        BUILD_RPATH "${KM_LIB_DIR}"
        INSTALL_RPATH "${KM_LIB_DIR}")
endif()

if(WIN32)
    # Find the built DLL at runtime.
    target_compile_definitions(kylinlogger-conformance PRIVATE KYLINMASK_DLL_DIR="${KM_LIB_DIR}")
endif()
