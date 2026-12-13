#!/bin/bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
[[ "$(uname -s)" == Darwin ]] || { echo "This installer requires macOS." >&2; exit 1; }
xcrun --find swiftc >/dev/null || { echo "Run xcode-select --install first." >&2; exit 1; }
python3 -c 'import sys; assert sys.version_info >= (3,10), "Python 3.10+ is required"'
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
xcrun swiftc -swift-version 5 -O -framework IOBluetooth RFCOMM.swift -o flowtoo-rfcomm
echo 'Ready: ./flowtoo devices'
