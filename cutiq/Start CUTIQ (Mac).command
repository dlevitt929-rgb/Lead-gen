#!/bin/bash
cd "$(dirname "$0")" || exit 1
E=.runtime/electron/Electron.app/Contents/MacOS/Electron
[ "$(uname -s)" = Darwin ] || E=.runtime/electron/electron
if [ ! -x "$E" ]; then echo "CUTIQ is not installed yet. Open 'Install CUTIQ (Mac).command' first."; read -r -p "Press Enter to close."; exit 1; fi
nohup "$E" "$PWD/app" "$@" >/dev/null 2>&1 &
