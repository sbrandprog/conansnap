cmake_minimum_required(VERSION 3.20)
project(conansnap_file_operations C)

add_executable(conansnap_file_operations main.c)
install(TARGETS conansnap_file_operations RUNTIME DESTINATION bin)
set(CPACK_GENERATOR "TGZ")
set(CPACK_PACKAGE_FILE_NAME "conansnap-file-operations")
set(CPACK_INCLUDE_TOPLEVEL_DIRECTORY OFF)
include(CPack)
