#!/usr/bin/env bash
# The ffmpeg.exe that goes into Reliquary's build: only what the app asks of
# it (reliquary/media.py, ytdl.py), from the projects' own sources.
#
#   tools/ffmpeg/build.sh <folder>    -> ffmpeg.exe, ffmpeg.txt, sources/
#
# Runs on Ubuntu (GitHub Actions: .github/workflows/ffmpeg.yml) with
#   gcc-mingw-w64-x86-64 nasm meson ninja-build pkg-config make git curl xz-utils
#
# It can't open files or reach the internet by itself: the only protocols are
# the pipe and plain http (the app's own local server), there is no https.
# GPL-2.0-or-later because of x264; sources/ goes with every release.
set -euo pipefail

FFMPEG=9.0.3
FFMPEG_SHA=ca9648b3add91f598ae8fecdddc18d8e58adc210efff22fd14a3ed39664aa7da  # its PGP signature checked 2026-12-14
DAV1D=1.5.5
DAV1D_SHA=ca96b1d0ba3f01f55de7231d775892b64994ba061aaeeaaa4f662a390b3abf9e
ZLIB=1.4
ZLIB_SHA=4f11c512053d7bab8d9e9b89bde3575add3e4c50a383b42ef6cb837035fc5a7c
X264=b35605ace3ddf7c1a5d67a2eb553f034aef41d55  # branch "stable"; the commit id is the checksum

OUT=$(realpath -m "${1:?where to put the result}")
HERE=$(cd "$(dirname "$0")" && pwd)
WORK=/tmp/reliquary-ffmpeg  # always the same: it is written into the .exe
HOST=x86_64-w64-mingw32
PREFIX=$WORK/prefix
export SOURCE_DATE_EPOCH=0 LC_ALL=C TZ=UTC
export PKG_CONFIG_LIBDIR=$PREFIX/lib/pkgconfig
rm -rf "$WORK"
mkdir -p "$OUT/sources" "$WORK" "$PREFIX/lib/pkgconfig" "$PREFIX/include"

get() {  # url sha256
    local file=$OUT/sources/${1##*/}
    [ -f "$file" ] || curl -fsSL --retry 5 --proto '=https' -o "$file" "$1"
    echo "$2  $file" | sha256sum -c -
    tar -xf "$file" -C "$WORK"
}
get "https://ffmpeg.org/releases/ffmpeg-$FFMPEG.tar.xz" $FFMPEG_SHA
get "https://downloads.videolan.org/pub/videolan/dav1d/$DAV1D/dav1d-$DAV1D.tar.xz" $DAV1D_SHA
get "https://github.com/madler/zlib/releases/download/v$ZLIB/zlib-$ZLIB.tar.xz" $ZLIB_SHA
git init -q "$WORK/x264-git"
git -C "$WORK/x264-git" fetch -q --depth 1 https://code.videolan.org/videolan/x264.git $X264
git -C "$WORK/x264-git" archive --prefix="x264-${X264:0:8}/" $X264 | xz > "$OUT/sources/x264-${X264:0:8}.tar.xz"
tar -xf "$OUT/sources/x264-${X264:0:8}.tar.xz" -C "$WORK"
cp "$HERE/build.sh" "$OUT/sources/"

# files from the internet are its daily bread: overflows must not pass
HARD="-O2 -fstack-protector-strong -ffile-prefix-map=$WORK=."

cd "$WORK/zlib-$ZLIB"
make -j"$(nproc)" -f win32/Makefile.gcc PREFIX=$HOST- LOC="$HARD" libz.a
cp libz.a "$PREFIX/lib/"
cp zlib.h zconf.h "$PREFIX/include/"

cd "$WORK/dav1d-$DAV1D"
meson setup build --cross-file package/crossfiles/$HOST.meson --prefix "$PREFIX" \
    --libdir lib --buildtype release --default-library static \
    -Denable_tools=false -Denable_tests=false -Dc_args="$HARD"
ninja -C build install

# only what ugoira becomes: 8 bits, yuv420p
cd "$WORK/x264-${X264:0:8}"
./configure --host=$HOST --cross-prefix=$HOST- --prefix="$PREFIX" \
    --enable-static --disable-cli --disable-opencl --bit-depth=8 \
    --chroma-format=420 --extra-cflags="$HARD"
make -j"$(nproc)" install-lib-static

list() { local IFS=,; echo "$*"; }
cd "$WORK/ffmpeg-$FFMPEG"
./configure --fatal-warnings \
    --arch=x86_64 --target-os=mingw32 --cross-prefix=$HOST- --enable-cross-compile \
    --pkg-config=pkg-config --pkg-config-flags=--static \
    --extra-cflags="-I$PREFIX/include -fstack-protector-strong -ffile-prefix-map=$WORK=." \
    --extra-ldflags="-L$PREFIX/lib -static -fstack-protector-strong -Wl,--no-insert-timestamp" \
    --extra-version=reliquary --disable-debug --disable-doc \
    --disable-everything --disable-autodetect --disable-programs --enable-ffmpeg \
    --disable-avdevice --disable-swresample \
    --enable-gpl --enable-libx264 --enable-libdav1d --enable-zlib \
    --enable-protocol="$(list pipe http tcp)" \
    --enable-demuxer="$(list mov matroska gif hls mpegts image2pipe)" \
    --enable-decoder="$(list h264 hevc vp8 vp9 libdav1d mpeg4 h263 mjpeg png gif aac)" \
    --enable-parser="$(list h264 hevc vp8 vp9 av1 mpeg4video h263 mjpeg png gif aac opus vorbis ac3 mpegaudio)" \
    --enable-bsf="$(list extract_extradata aac_adtstoasc vp9_superframe)" \
    --enable-encoder="$(list libx264 mjpeg gif)" \
    --enable-muxer="$(list mp4 gif image2pipe)" \
    --enable-filter="$(list scale format fps split palettegen paletteuse)" \
    || { tail -60 ffbuild/config.log; exit 1; }
make -j"$(nproc)" ffmpeg.exe
$HOST-strip ffmpeg.exe
cp ffmpeg.exe "$OUT/"

# nothing but Windows' own libraries, and no way out but http and the pipe
$HOST-objdump -p ffmpeg.exe | grep "DLL Name" | sort | tee "$WORK/dlls"
if grep -iE 'lib|pthread|gcc' "$WORK/dlls"; then echo "a library is missing inside" >&2; exit 1; fi
protocols=$(grep -oE '^#define CONFIG_[A-Z0-9_]+_PROTOCOL 1$' config_components.h | awk '{print $2}' | sort | xargs)
[ "$protocols" = "CONFIG_HTTP_PROTOCOL CONFIG_PIPE_PROTOCOL CONFIG_TCP_PROTOCOL" ] \
    || { echo "protocols: $protocols" >&2; exit 1; }

{
    echo "ffmpeg.exe of Reliquary: built by tools/ffmpeg/build.sh"
    echo "License: GPL-2.0-or-later (FFmpeg with x264)"
    echo
    echo "FFmpeg $FFMPEG, dav1d $DAV1D, zlib $ZLIB, x264 $X264"
    echo "Compiler: $($HOST-gcc --version | head -1)"
    echo "SHA-256 of ffmpeg.exe: $(sha256sum ffmpeg.exe | cut -d' ' -f1)"
    echo
    echo "Inside:"
    grep -hoE '^#define CONFIG_[A-Z0-9_]+_(PROTOCOL|DEMUXER|MUXER|DECODER|ENCODER|FILTER|BSF|PARSER) 1$' \
        config_components.h | awk '{print "  " tolower(substr($2, 8))}' | sort
} | tee "$OUT/ffmpeg.txt"
ls -l "$OUT" "$OUT/sources"
