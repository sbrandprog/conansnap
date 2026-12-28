cmake_minimum_required(VERSION 3.20)
project(conansnap_minimal C)

add_executable(conansnap_minimal main.c)
install(TARGETS conansnap_minimal RUNTIME DESTINATION bin)
set(CPACK_GENERATOR "TGZ")
set(CPACK_PACKAGE_FILE_NAME "conansnap-minimal")
set(CPACK_INCLUDE_TOPLEVEL_DIRECTORY OFF)
include(CPack)
