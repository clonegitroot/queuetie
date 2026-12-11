#!/bin/sh
set -eu

runtime="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
case "${1:-}" in
    manager|worker|queue_copy) role="$1" ;;
    *) printf '%s\n' 'Choose the manager or worker launcher.' >&2; exit 2 ;;
esac

blender="${QUEUETIE_BLENDER:-}"
if [ -z "$blender" ] && [ "$(uname -s)" = Darwin ]; then
    for app in /Applications/Blender.app "$HOME/Applications/Blender.app"; do
        if [ -x "$app/Contents/MacOS/Blender" ]; then
            blender="$app/Contents/MacOS/Blender"
            break
        fi
    done
fi
if [ -z "$blender" ]; then
    blender="$(command -v blender || true)"
fi
if [ -z "$blender" ] || [ ! -x "$blender" ]; then
    printf '%s\n' 'Blender was not found. Enter the full path to its executable, or press Enter to exit.'
    IFS= read -r blender || exit 1
fi
if [ ! -x "$blender" ]; then
    printf '%s\n' 'Choose the Blender executable, or set QUEUETIE_BLENDER to its path.' >&2
    exit 1
fi
if [ "$role" = queue_copy ]; then
    exec "$blender" --background --factory-startup --disable-autoexec --python-exit-code 1 --python "$runtime/queue_copy.py"
fi
exec "$blender" --background --factory-startup --disable-autoexec --python-exit-code 1 --python "$runtime/${role}_start.py"
