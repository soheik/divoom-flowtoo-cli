#!/bin/bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
OS="$(uname -s)"
case "$OS" in
  Darwin) xcrun --find swiftc >/dev/null || { echo "Run xcode-select --install first." >&2; exit 1; } ;;
  Linux) command -v bluetoothctl >/dev/null || { echo "Install BlueZ first (e.g. sudo apt install bluez)." >&2; exit 1; } ;;
  *) echo "This installer supports macOS and Linux." >&2; exit 1 ;;
esac
python3 -c 'import sys; assert sys.version_info >= (3,10), "Python 3.10+ is required"'
python3 -m venv .venv
# The pip bundled with older venvs (e.g. Raspberry Pi OS bookworm) rejects Pillow wheels and falls back to a source build.
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt
[[ "$OS" == Darwin ]] && xcrun swiftc -swift-version 5 -O -framework IOBluetooth RFCOMM.swift -o flowtoo-rfcomm
echo 'Ready: ./flowtoo devices'
