cmake_minimum_required(VERSION 3.20)
project(libb C)

add_library(libb src/libb.c)
target_include_directories(libb PUBLIC include)
install(TARGETS libb ARCHIVE DESTINATION lib)
install(FILES include/libb.h DESTINATION include)
