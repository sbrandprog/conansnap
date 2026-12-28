cmake_minimum_required(VERSION 3.20)
project(stage13_package_only C)

add_library(stage13_package_only STATIC stage13_package_only.c)
target_include_directories(
    stage13_package_only
    PUBLIC
    $<BUILD_INTERFACE:${CMAKE_CURRENT_SOURCE_DIR}/include>
    $<INSTALL_INTERFACE:include>
)
install(
    TARGETS stage13_package_only
    ARCHIVE DESTINATION lib
)
install(DIRECTORY include/ DESTINATION include)
