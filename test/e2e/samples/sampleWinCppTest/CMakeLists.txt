cmake_minimum_required(VERSION 3.15)
project(kylinlogger_e2e_cpp CXX)

# The harness exports KYLINLOGGER_DIR / KYLINLOGGER_LIB after resolving the core
# artifact (build/dist, vendor/ or --artifact-dir); nothing is hard-coded here.
if(NOT DEFINED KYLINLOGGER_LIB_DIR OR KYLINLOGGER_LIB_DIR STREQUAL "")
    set(KYLINLOGGER_LIB_DIR "$ENV{KYLINLOGGER_DIR}")
endif()
if(NOT KYLINLOGGER_LIB_DIR)
    message(FATAL_ERROR
        "KYLINLOGGER_DIR is not set — the E2E runner supplies the resolved core artifact.")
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
