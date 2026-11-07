cmake_minimum_required(VERSION 3.5.0)
project(kylinlogger_napi)

set(CMAKE_CXX_STANDARD 17)

# The core shared library comes from the repo build entry point:
#   python scripts/build.py --config release build --lang rust --platform ohos-arm64 --allow-cross
# which stages build/ohos-arm64/release/lib/libkylinlogger.so.
# Set KYLINLOGGER_OHOS_LIB to that file, or copy it to libs/arm64-v8a/ first
# (the copy is a build input, never committed -- see .gitignore).
set(KYLINLOGGER_CORE_LIB "$ENV{KYLINLOGGER_OHOS_LIB}")
if(NOT KYLINLOGGER_CORE_LIB)
  set(KYLINLOGGER_CORE_LIB "${CMAKE_CURRENT_SOURCE_DIR}/libs/arm64-v8a/libkylinlogger.so")
endif()
if(NOT EXISTS "${KYLINLOGGER_CORE_LIB}")
  message(FATAL_ERROR
    "KylinLogger core not found at ${KYLINLOGGER_CORE_LIB}. Build it with "
    "scripts/build.py (see README) and point KYLINLOGGER_OHOS_LIB at the produced libkylinlogger.so.")
endif()

add_library(kylinlogger SHARED IMPORTED)
set_target_properties(kylinlogger PROPERTIES
  IMPORTED_LOCATION "${KYLINLOGGER_CORE_LIB}"
  IMPORTED_SONAME "libkylinlogger.so")

add_library(kylinlogger_napi SHARED napi_init.cpp)
target_include_directories(kylinlogger_napi PRIVATE
  "${CMAKE_CURRENT_SOURCE_DIR}/../../../../../../include")
# libace_napi.z.so is the OHOS NAPI runtime; the core is linked privately.
target_link_libraries(kylinlogger_napi PUBLIC libace_napi.z.so kylinlogger)
