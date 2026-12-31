# Cross-compile EPANET for 64-bit Windows with MinGW-w64:
#   cmake -S SRC_engines -B build-windows \
#     -DCMAKE_TOOLCHAIN_FILE=SRC_engines/packaging/windows/mingw-toolchain.cmake \
#     -DCMAKE_BUILD_TYPE=Release
set(CMAKE_SYSTEM_NAME Windows)
set(CMAKE_SYSTEM_PROCESSOR x86_64)

set(CMAKE_C_COMPILER x86_64-w64-mingw32-gcc)
set(CMAKE_CXX_COMPILER x86_64-w64-mingw32-g++)
set(CMAKE_RC_COMPILER x86_64-w64-mingw32-windres)

set(CMAKE_FIND_ROOT_PATH /usr/x86_64-w64-mingw32)
set(CMAKE_FIND_ROOT_PATH_MODE_PROGRAM NEVER)
set(CMAKE_FIND_ROOT_PATH_MODE_LIBRARY ONLY)
set(CMAKE_FIND_ROOT_PATH_MODE_INCLUDE ONLY)

# Keep the shipped binaries free of MinGW runtime DLL dependencies.
add_link_options(-static-libgcc -static-libstdc++)
