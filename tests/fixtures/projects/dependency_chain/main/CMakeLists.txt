cmake_minimum_required(VERSION 3.20)
project(conansnap_dependency_main C)

find_package(liba CONFIG REQUIRED)

add_executable(conansnap_dependency_main main.c)
target_link_libraries(conansnap_dependency_main PRIVATE liba::liba)
install(TARGETS conansnap_dependency_main RUNTIME DESTINATION bin)
set(CPACK_GENERATOR "TGZ")
set(CPACK_PACKAGE_FILE_NAME "conansnap-dependency-main")
set(CPACK_INCLUDE_TOPLEVEL_DIRECTORY OFF)
include(CPack)
