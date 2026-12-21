#!/usr/bin/env bash
# SPDX-License-Identifier: FSL-1.1-MIT
# Baut den AirPlay-Empfänger UxPlay in MSYS2 (UCRT64) gegen das installierte Bonjour von Apple
# und installiert ihn nach C:\msys64\ucrt64\bin. Aufruf über build.cmd im Repo-Wurzelordner.
# Optionales Argument: Arbeitsordner (Standard: $HOME/uxplay-build).
set -euo pipefail

# Erprobte Stände. UxPlay 1.73.7 lehnt die PIN des aktuellen iOS ab, siehe README.
UXPLAY_URL=https://github.com/FDH2/UxPlay.git
UXPLAY_COMMIT=026f9ba0a59d41002958e32f594c50d4be12c687
MDNS_COMMIT=d4658af3f5f291311c6aee4210aa6d39bda82bbe
DNSSD_H_URL=https://raw.githubusercontent.com/apple-oss-distributions/mDNSResponder/$MDNS_COMMIT/mDNSShared/dns_sd.h

# Ein Pfad mit Leerzeichen bringt Ninja durcheinander, darum liegt der Arbeitsordner unter $HOME.
WORK="${1:-$HOME/uxplay-build}"
SRC="$WORK/UxPlay"
SDK="$WORK/bonjour-sdk"
DNSSD_DLL=/c/Windows/System32/dnssd.dll

if [ "${MSYSTEM:-}" != "UCRT64" ]; then
  echo "Run this in the MSYS2 UCRT64 environment, easiest through build.cmd." >&2
  exit 1
fi
if [ ! -f "$DNSSD_DLL" ]; then
  echo "Bonjour is missing ($DNSSD_DLL not found). Install Bonjour from Apple first, see README." >&2
  exit 1
fi

echo "== Packages"
pacman -S --needed --noconfirm \
  mingw-w64-ucrt-x86_64-gcc mingw-w64-ucrt-x86_64-cmake mingw-w64-ucrt-x86_64-ninja \
  mingw-w64-ucrt-x86_64-pkgconf mingw-w64-ucrt-x86_64-libplist mingw-w64-ucrt-x86_64-openssl \
  mingw-w64-ucrt-x86_64-gstreamer mingw-w64-ucrt-x86_64-gst-plugins-base \
  mingw-w64-ucrt-x86_64-gst-plugins-good mingw-w64-ucrt-x86_64-gst-plugins-bad \
  mingw-w64-ucrt-x86_64-gst-libav git

echo "== Sources"
mkdir -p "$WORK"
if [ ! -d "$SRC/.git" ]; then
  git init -q "$SRC"
  git -C "$SRC" remote add origin "$UXPLAY_URL"
fi
git -C "$SRC" fetch -q --depth 1 origin "$UXPLAY_COMMIT"
git -C "$SRC" checkout -q --force FETCH_HEAD
echo "UxPlay: $(git -C "$SRC" log -1 --format='%h %ad' --date=short)"

mkdir -p "$SDK/Include" "$SDK/Lib/x64"
curl -fsSL -o "$SDK/Include/dns_sd.h" "$DNSSD_H_URL"

# UxPlay lädt dnssd.dll unter Windows zur Laufzeit selbst (LoadLibrary). CMake verlangt trotzdem
# eine Bibliothek im SDK-Ordner. Apples Bonjour SDK gibt es nur mit Entwicklerkonto, darum
# entsteht hier eine Importbibliothek aus den Exporten der installierten DLL.
{
  echo "LIBRARY dnssd.dll"
  echo "EXPORTS"
  objdump -p "$DNSSD_DLL" | awk '
    /\[Ordinal\/Name Pointer\] Table/ { f = 1; next }
    f && /Hint/ { next }
    f && /^[[:space:]]*\[/ { print $NF; next }
    f && NF == 0 { exit }'
} > "$SDK/dnssd.def"
echo "dnssd.dll: $(($(wc -l < "$SDK/dnssd.def") - 2)) exports"
dlltool -d "$SDK/dnssd.def" -D dnssd.dll -l "$SDK/Lib/x64/dnssd.lib"

echo "== Build"
export BONJOUR_SDK_HOME
BONJOUR_SDK_HOME="$(cygpath -m "$SDK")"
rm -rf "$SRC/build"
cmake -S "$SRC" -B "$SRC/build" -G Ninja -DUSE_DNS_SD=1
cmake --build "$SRC/build"

echo "== Installation"
# Ein laufendes uxplay.exe ist gesperrt und liesse sich nur halb ersetzen.
# grep ohne -q, sonst bricht ps mit SIGPIPE ab und pipefail kehrt das Ergebnis um.
if ps -W | grep -i 'uxplay\.exe' > /dev/null; then
  echo "uxplay.exe is still running. Close the window «MirrorHand mirror» and run build.cmd again." >&2
  echo "The finished build is in $SRC/build." >&2
  exit 2
fi
cmake --install "$SRC/build" --prefix "$(cygpath -m /ucrt64)"
/ucrt64/bin/uxplay.exe -v
