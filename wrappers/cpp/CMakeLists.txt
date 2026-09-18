cmake_minimum_required(VERSION 3.15)
project(kylinlogger_cpp_wrapper CXX)

# Thin C++ wrapper (glue only) over the KylinLogger core C ABI.
# KYLINLOGGER_LIB_DIR is REQUIRED and has no in-tree default: every build lands
# under the single artifact root `build/<platform>/<config>/lib`, whose name
# depends on the host. The engine supplies it for you:
#   python scripts/build.py test --lang cpp --strict
set(KYLINLOGGER_LIB_DIR "" CACHE PATH "Directory containing the built KylinLogger core library")
if(NOT KYLINLOGGER_LIB_DIR)
    message(FATAL_ERROR
        "KYLINLOGGER_LIB_DIR is not set — pass the core library directory, e.g. "
        "-DKYLINLOGGER_LIB_DIR=<repo>/build/<os>-<arch>/release/lib "
        "(or run the repo's scripts/build.py, which supplies it).")
endif()

add_library(kylinlogger_wrapper INTERFACE)
target_include_directories(kylinlogger_wrapper INTERFACE
    "${CMAKE_CURRENT_SOURCE_DIR}/include"
    "${CMAKE_CURRENT_SOURCE_DIR}/../../include")
# The wrapper header + smoke test use C++17 (<filesystem>).
target_compile_features(kylinlogger_wrapper INTERFACE cxx_std_17)

if(WIN32)
    set(_core_lib "${KYLINLOGGER_LIB_DIR}/kylinlogger.dll.lib")
elseif(APPLE)
    set(_core_lib "${KYLINLOGGER_LIB_DIR}/libkylinlogger.dylib")
else()
    set(_core_lib "${KYLINLOGGER_LIB_DIR}/libkylinlogger.so")
endif()
target_link_libraries(kylinlogger_wrapper INTERFACE "${_core_lib}")

option(KYLINLOGGER_BUILD_SMOKE "Build the C++ smoke test" ON)
if(KYLINLOGGER_BUILD_SMOKE)
    add_executable(smoke examples/smoke.cpp)
    target_link_libraries(smoke PRIVATE kylinlogger_wrapper)
    if(WIN32)
        add_custom_command(TARGET smoke POST_BUILD
            COMMAND ${CMAKE_COMMAND} -E copy_if_different
                "${KYLINLOGGER_LIB_DIR}/kylinlogger.dll"
                "$<TARGET_FILE_DIR:smoke>")
    endif()
endif()
