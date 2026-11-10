# sampleIOSCppTest — thin ObjC++ consumer of the PUBLISHED ios-arm64 asset.
# The XCFramework and the cplusplus-any wrapper header are extracted into
# vendor/ by the CI cell; nothing here resolves core/, wrappers/ or build/.
cmake_minimum_required(VERSION 3.20)
project(KylinLoggerIOSCpp LANGUAGES CXX OBJCXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_OSX_SYSROOT "iphonesimulator")

add_executable(KylinLoggerIOSCpp main.mm)
target_include_directories(KylinLoggerIOSCpp PRIVATE
    ${CMAKE_CURRENT_SOURCE_DIR}/vendor/include
    ${CMAKE_CURRENT_SOURCE_DIR}/vendor/wrappers/cpp/include)
find_library(KYLINLOGGER_XCFRAMEWORK
    NAMES KylinLogger
    PATHS ${CMAKE_CURRENT_SOURCE_DIR}/vendor/xcframework
    REQUIRED)
target_link_libraries(KylinLoggerIOSCpp PRIVATE ${KYLINLOGGER_XCFRAMEWORK})

# Single shared case spec, copied into the bundle by the CI cell.
configure_file(${CMAKE_CURRENT_SOURCE_DIR}/../../cases/catalog.json
               ${CMAKE_CURRENT_BINARY_DIR}/cases.json COPYONLY)
