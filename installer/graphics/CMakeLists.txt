# Builds transcriptor-graphics, the program that runs part of Whisper on the graphics chip.
# scripts/graphics.sh (Mac, Linux) and scripts/graphics.ps1 (Windows) fetch ggml and call this:
#
#     cmake -S installer/graphics -B build/graphics -DGGML_DIR=<the "ggml" folder of whisper.cpp>
cmake_minimum_required(VERSION 3.19)
project(transcriptor-graphics C CXX)

set(GGML_DIR "" CACHE PATH "The ggml source folder")
if(NOT EXISTS "${GGML_DIR}/CMakeLists.txt")
    message(FATAL_ERROR "Set GGML_DIR to the ggml source folder")
endif()

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
if(NOT CMAKE_BUILD_TYPE AND NOT CMAKE_CONFIGURATION_TYPES)
    set(CMAKE_BUILD_TYPE Release)
endif()
set(CMAKE_MSVC_RUNTIME_LIBRARY MultiThreaded)      # one file that needs no other DLLs

# One self-contained program for any computer, not just the one building it.
set(BUILD_SHARED_LIBS OFF CACHE BOOL "" FORCE)
set(GGML_NATIVE OFF CACHE BOOL "" FORCE)
set(GGML_OPENMP OFF CACHE BOOL "" FORCE)
set(GGML_LLAMAFILE OFF CACHE BOOL "" FORCE)
set(GGML_BUILD_TESTS OFF CACHE BOOL "" FORCE)
set(GGML_BUILD_EXAMPLES OFF CACHE BOOL "" FORCE)
if(APPLE)
    set(GGML_METAL ON CACHE BOOL "" FORCE)
    set(GGML_METAL_EMBED_LIBRARY ON CACHE BOOL "" FORCE)
    set(GGML_BLAS OFF CACHE BOOL "" FORCE)
else()
    set(GGML_VULKAN ON CACHE BOOL "" FORCE)
    foreach(feature AVX AVX2 FMA F16C)
        set(GGML_${feature} ON CACHE BOOL "" FORCE)
    endforeach()
endif()
add_subdirectory("${GGML_DIR}" ggml EXCLUDE_FROM_ALL)

add_executable(transcriptor-graphics encoder.cpp)
target_link_libraries(transcriptor-graphics PRIVATE ggml)
if(WIN32)
    # Computers without a graphics driver have no vulkan-1.dll: look for it only when it is needed.
    target_link_libraries(transcriptor-graphics PRIVATE delayimp)
    target_link_options(transcriptor-graphics PRIVATE /DELAYLOAD:vulkan-1.dll)
endif()
