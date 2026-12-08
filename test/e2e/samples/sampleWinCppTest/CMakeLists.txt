cmake_minimum_required(VERSION 3.15)
project(kylinlogger_e2e_cpp CXX)

# The harness selects the binary under test with KYLINLOGGER_BUNDLE; the build
# helper passes it as a CMake cache variable (a link-time input, not a runtime
# module-location variable).
if(NOT DEFINED KYLINLOGGER_LIB_DIR OR KYLINLOGGER_LIB_DIR STREQUAL "")
    set(KYLINLOGGER_LIB_DIR "$ENV{KYLINLOGGER_BUNDLE}")
endif()
if(NOT KYLINLOGGER_LIB_DIR)
    message(FATAL_ERROR
        "KYLINLOGGER_BUNDLE is not set — the E2E runner supplies the resolved sample bundle.")
endif()

add_executable(kylinlogger_e2e sample.cpp)
target_include_directories(kylinlogger_e2e PRIVATE
    "${CMAKE_CURRENT_SOURCE_DIR}/../../../../include"
    "${CMAKE_CURRENT_SOURCE_DIR}/../../../../wrappers/cpp/include")
target_compile_features(kylinlogger_e2e PRIVATE cxx_std_17)

if(WIN32)
    target_link_libraries(kylinlogger_e2e PRIVATE "${KYLINLOGGER_LIB_DIR}/kylinlogger.dll.lib")
    add_custom_command(TARGET kylinlogger_e2e POST_BUILD
        COMMAND ${CMAKE_COMMAND} -E copy_if_different
            "${KYLINLOGGER_LIB_DIR}/kylinlogger.dll" "$<TARGET_FILE_DIR:kylinlogger_e2e>")
elseif(APPLE)
    target_link_libraries(kylinlogger_e2e PRIVATE "${KYLINLOGGER_LIB_DIR}/libkylinlogger.dylib")
    set_target_properties(kylinlogger_e2e PROPERTIES BUILD_RPATH "${KYLINLOGGER_LIB_DIR}")
else()
    target_link_libraries(kylinlogger_e2e PRIVATE "${KYLINLOGGER_LIB_DIR}/libkylinlogger.so")
    set_target_properties(kylinlogger_e2e PROPERTIES BUILD_RPATH "${KYLINLOGGER_LIB_DIR}")
endif()
