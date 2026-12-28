cmake_minimum_required(VERSION 3.20)
project(stage13_codegen C)

add_executable(stage13_codegen stage13_codegen.c)
install(TARGETS stage13_codegen RUNTIME DESTINATION bin)
