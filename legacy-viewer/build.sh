#!/bin/sh
# Builds with a stock MXE/Debian i686 cross toolchain OR Zig 0.14.1 + GNU binutils.
set -eu
cd "$(dirname "$0")"
mkdir -p build out
CFLAGS="-Os -march=i586 -mno-sse -mno-sse2 -fno-exceptions -fno-rtti -fno-stack-protector -fno-builtin -fno-asynchronous-unwind-tables -fno-unwind-tables -ffunction-sections -fdata-sections -DUNICODE -D_UNICODE -DNOMINMAX -D_WIN32_WINNT=0x0501 -DWINVER=0x0501 -D_WIN32_IE=0x0600"
LDFLAGS="-m i386pe --subsystem windows:5.01 --major-os-version 5 --minor-os-version 1 --major-subsystem-version 5 --minor-subsystem-version 1 --nxcompat --dynamicbase --no-insert-timestamp -s -e _app_entry@0"
if [ -n "${ZIG:-}" ]; then
  export ZIG_GLOBAL_CACHE_DIR="${ZIG_GLOBAL_CACHE_DIR:-$PWD/build/cache}"
  export ZIG_LOCAL_CACHE_DIR="${ZIG_LOCAL_CACHE_DIR:-$PWD/build/local}"
  "$ZIG" c++ -target x86-windows-gnu $CFLAGS -c viewer.cpp -o build/viewer.o
  LIBDIR="${ZIG_LIB_DIR:-$(dirname "$ZIG")/lib}"
  for lib in kernel32 user32 gdi32 ole32 oleaut32; do
    "$ZIG" dlltool -m i386 -k -d "$LIBDIR/libc/mingw/lib32/$lib.def" -l "build/lib$lib.a"
  done
  ld $LDFLAGS -o out/ELPDC11-Legacy-x86.exe build/viewer.o -Lbuild -lgdi32 -luser32 -loleaut32 -lole32 -lkernel32
else
  P="${CROSS:-i686-w64-mingw32-}"
  "${P}g++" $CFLAGS -c viewer.cpp -o build/viewer.o
  "${P}ld" $LDFLAGS -o out/ELPDC11-Legacy-x86.exe build/viewer.o -lgdi32 -luser32 -loleaut32 -lole32 -lkernel32
fi
python3 audit.py out/ELPDC11-Legacy-x86.exe
