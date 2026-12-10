#!/bin/sh
set -eu
exec /usr/bin/python3 "$(dirname "$0")/remediate_unix.py" linux.auditd.service "$@"
