cmake_minimum_required(VERSION 3.20)
project(stage13_real_graph C)

find_package(stage13_header CONFIG REQUIRED)
find_package(stage13_package_only CONFIG REQUIRED)

add_executable(
    stage13_real_graph
    stage13_main.c
    "${CMAKE_CURRENT_BINARY_DIR}/stage13_generated.c"
)
target_link_libraries(
    stage13_real_graph
    PRIVATE
    stage13_header::stage13_header
    stage13_package_only::stage13_package_only
)
install(TARGETS stage13_real_graph RUNTIME DESTINATION bin)
set(CPACK_GENERATOR "TGZ")
set(CPACK_PACKAGE_FILE_NAME "stage13-real-graph")
set(CPACK_INCLUDE_TOPLEVEL_DIRECTORY OFF)
include(CPack)
