#!/bin/sh
# Open Blender with the add-on enabled from this checkout. Usage: dev/open_blender.sh [file.blend]
cd "$(dirname "$0")/.." || exit 1
BLENDER="${BLENDER:-/Applications/Blender-5.3.app/Contents/MacOS/Blender}"
exec "$BLENDER" "$@" --python dev/open_blender.py
