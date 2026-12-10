#!/bin/sh
set -eu
exec "${KISA_PYTHON:-python3}" "$(dirname "$0")/remediate_unix.py" U-20 "$@"
