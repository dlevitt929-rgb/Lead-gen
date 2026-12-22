#!/bin/bash
# Double-click to install, repair or update CUTIQ. Everything stays in this folder.
cd "$(dirname "$0")" || exit 1
UV=0.14.0
if [ "$(uname -s)" = Darwin ]; then
  [ "$(uname -m)" = arm64 ] || { echo "CUTIQ needs a Mac with an M1 chip or newer. Intel Macs are not supported."; read -r -p "Press Enter to close."; exit 1; }
  T=aarch64-apple-darwin; SHA=9f29a3f22aff771cb5695eb5e3f77e359177e6d09ea0278b0aa3928ec6b63fb1
else
  T=x86_64-unknown-linux-gnu; SHA=5ef099434875a9c9178db4c6d058b829f9b0619aaf9258ee38dec848acc216b9
fi
fail() { echo; echo "Installation stopped: $1"; [ -t 0 ] && read -r -p "Press Enter to close."; exit 1; }
B=.runtime/uv-$UV
if [ ! -x "$B/uv" ]; then
  echo "Fetching the installer helper (uv)"
  mkdir -p "$B" || fail "this folder cannot be written to."
  curl -fsSL --retry 3 -o "$B/uv.tar.gz" "https://github.com/astral-sh/uv/releases/download/$UV/uv-$T.tar.gz" || fail "no connection to github.com."
  [ "$( (shasum -a 256 "$B/uv.tar.gz" 2>/dev/null || sha256sum "$B/uv.tar.gz") | cut -d' ' -f1)" = "$SHA" ] || { rm -f "$B/uv.tar.gz"; fail "the download was damaged. Please try again."; }
  tar -xzf "$B/uv.tar.gz" -C "$B" --strip-components 1 && rm -f "$B/uv.tar.gz" || fail "the helper could not be unpacked."
fi
export UV_CACHE_DIR="$PWD/.runtime/cache" UV_PYTHON_INSTALL_DIR="$PWD/.runtime/python"
"$B/uv" run --no-project --python 3.12 installer/install.py --uv "$PWD/$B/uv" "$@" || { [ -t 0 ] && read -r -p "Press Enter to close."; exit 1; }
if [ -t 0 ]; then read -r -p "Press Enter to start CUTIQ."; exec "./Start CUTIQ (Mac).command"; fi
