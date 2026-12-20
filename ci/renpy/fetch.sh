#!/usr/bin/env bash
# Downloads the official Ren'Py SDK + Android kit and generates the renpyandroid module.
set -euo pipefail
VERSION="${RENPY_VERSION:-8.6.2}"
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
DL="$ROOT/ci/renpy/dl"
mkdir -p "$DL"
cd "$DL"
[ -f sdk.tar.bz2 ] || curl -fsSL -o sdk.tar.bz2 "https://www.renpy.org/dl/$VERSION/renpy-$VERSION-sdk.tar.bz2"
[ -f rapt.zip ] || curl -fsSL -o rapt.zip "https://www.renpy.org/dl/$VERSION/renpy-$VERSION-rapt.zip"
rm -rf sdk rapt_x && mkdir sdk rapt_x
tar -xjf sdk.tar.bz2 -C sdk --strip-components=1
unzip -q rapt.zip -d rapt_x
python3 "$ROOT/ci/renpy/prepare.py" "$DL/sdk" "$DL/rapt_x/rapt" "$ROOT/renpyandroid"
