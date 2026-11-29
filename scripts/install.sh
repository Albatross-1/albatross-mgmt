#!/bin/sh
set -eu
cd "$(dirname "$0")/.."

if [ ! -t 0 ] || [ "$(id -u)" -eq 0 ]; then
    printf 'Run sh scripts/install.sh in a terminal as your normal VM user.\n' >&2
    exit 1
fi

sudo bash scripts/bootstrap-vm.sh
if ! docker info >/dev/null 2>&1; then
    export MGMT_DOCKER_SUDO=1
fi
exec python3.12 scripts/configure-personal-access.py install
