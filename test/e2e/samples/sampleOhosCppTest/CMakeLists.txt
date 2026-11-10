# sampleOhosCppTest — thin NAPI consumer of the PUBLISHED ohos-arm64 asset.
# The native core and the cplusplus-any wrapper header are installed under
# vendor/ by the future self-hosted device runner; nothing resolves core/,
# wrappers/, include/ or build/ from the SDK repository.
cmake_minimum_required(VERSION 3.20)
project(KylinLoggerOhosCpp LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
add_library(KylinLoggerOhosCpp SHARED napi_init.cpp)
target_include_directories(KylinLoggerOhosCpp PRIVATE
    ${CMAKE_CURRENT_SOURCE_DIR}/vendor/include
    ${CMAKE_CURRENT_SOURCE_DIR}/vendor/wrappers/cpp/include
    ${OHOS_SDK_ROOT}/native/sysroot/usr/include)
find_library(KYLINLOGGER_CORE NAMES kylinlogger
    PATHS ${CMAKE_CURRENT_SOURCE_DIR}/vendor/lib/ohos/arm64 REQUIRED)
target_link_libraries(KylinLoggerOhosCpp PRIVATE ${KYLINLOGGER_CORE} libace_napi.z.so)

# Single shared case spec, copied into the app bundle by the device runner.
configure_file(${CMAKE_CURRENT_SOURCE_DIR}/../../cases/catalog.json
               ${CMAKE_CURRENT_BINARY_DIR}/cases.json COPYONLY)
