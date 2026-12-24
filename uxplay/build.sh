#!/usr/bin/env bash
# SPDX-License-Identifier: FSL-1.1-MIT OR GPL-3.0-or-later
# Builds the AirPlay receiver UxPlay in MSYS2 (UCRT64): a fixed commit, our patches, its own network discovery (mDNS).
# Called by build.cmd and installer/build.py. Arguments: folder for the result, work folder.
# The GPL counts these scripts as part of the source of UxPlay, so they are also available under its license.
set -euo pipefail

# Tested state. UxPlay 1.73.7 refuses the PIN of the current iOS.
UXPLAY_URL=https://github.com/FDH2/UxPlay.git
UXPLAY_COMMIT=026f9ba0a59d41002958e32f594c50d4be12c687
PACKAGES=(git mingw-w64-ucrt-x86_64-{gcc,cmake,ninja,pkgconf,libplist,openssl,gstreamer,gst-plugins-base,gst-plugins-good,gst-plugins-bad,gst-libav})

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OUT="${1:-$HERE/out}"
# Ninja cannot handle a space in the path, so the work folder is under $HOME.
SRC="${2:-$HOME/uxplay-build}/UxPlay"

if [ "${MSYSTEM:-}" != "UCRT64" ]; then
  echo "Run this in the MSYS2 UCRT64 environment, easiest through build.cmd." >&2
  exit 1
fi

echo "== Packages"
mapfile -t missing < <(pacman -T "${PACKAGES[@]}" || true)
if [ "${#missing[@]}" -gt 0 ]; then
  pacman -S --needed --noconfirm "${missing[@]}"
fi

echo "== Source"
git init -q "$SRC"
git -C "$SRC" config core.autocrlf false # the patch only fits the lines as they are in the repository
if ! git -C "$SRC" cat-file -e "$UXPLAY_COMMIT^{commit}" 2> /dev/null; then
  git -C "$SRC" fetch -q --depth 1 "$UXPLAY_URL" "$UXPLAY_COMMIT"
fi
git -C "$SRC" checkout -q --force --detach "$UXPLAY_COMMIT"
git -C "$SRC" clean -q -fdx
git -C "$SRC" apply "$HERE"/*.patch

echo "== Build"
# Without NO_MARCH_NATIVE the program only runs on processors like the one of this PC. The prefix map keeps the name of the person who
# builds it out of the program.
export CFLAGS="-ffile-prefix-map=$(cygpath -m "$SRC")=." CXXFLAGS="-ffile-prefix-map=$(cygpath -m "$SRC")=."
cmake -S "$SRC" -B "$SRC/build" -G Ninja -DUSE_DNS_SD=0 -DNO_MARCH_NATIVE=ON
cmake --build "$SRC/build"

echo "== Result"
mkdir -p "$OUT"
strip -o "$OUT/uxplay.exe" "$SRC/build/uxplay.exe"
git -C "$SRC" archive --format=tar.gz --prefix=uxplay/ -o "$(cygpath -a "$OUT/uxplay.tar.gz")" "$UXPLAY_COMMIT"
PATH="/ucrt64/bin:$PATH" "$OUT/uxplay.exe" -v
