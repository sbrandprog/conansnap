cmake_minimum_required(VERSION 3.20)
project(liba C)

find_package(libb CONFIG REQUIRED)

add_library(liba src/liba.c)
target_include_directories(liba PUBLIC include)
target_link_libraries(liba PRIVATE libb::libb)
install(TARGETS liba ARCHIVE DESTINATION lib)
install(FILES include/liba.h DESTINATION include)
