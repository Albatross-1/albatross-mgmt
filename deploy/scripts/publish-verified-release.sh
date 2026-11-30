#!/bin/sh
set -eu

if [ "$#" -ne 2 ] ||
    ! printf '%s\n' "$1" | grep -Eq '^sha256:[0-9a-f]{64}$' ||
    ! printf '%s\n' "$2" | grep -Eq '^sha256:[0-9a-f]{64}$'; then
    printf 'Usage: %s <verified FE sha256:digest> <verified FastAPI sha256:digest>\n' "$0" >&2
    exit 2
fi

docker_cli() {
    if [ "${MGMT_DOCKER_SUDO:-0}" = 1 ]; then
        sudo -n "$(command -v docker)" "$@"
    else
        docker "$@"
    fi
}

registry=ghcr.io/albatross-1
frontend="$registry/albatross-mgmt-web@$1"
api="$registry/albatross-mgmt-api@$2"
channel="$registry/mgmt-compose-release:verified"

docker_cli buildx imagetools inspect "$frontend" >/dev/null
docker_cli buildx imagetools inspect "$api" >/dev/null

umask 077
release=$(mktemp -d)
trap 'rm -f "$release/compose.yaml"; rmdir "$release"' EXIT
cat > "$release/compose.yaml" <<YAML
name: albatross-mgmt

x-api: &api
  image: $api
  pull_policy: always

services:
  api: *api
  worker: *api
  schema: *api
  monitoring-config: *api
  db-recovery: *api
  gateway:
    image: $frontend
    pull_policy: always
YAML

# Publish one override containing both digests. The local production files
# provide service settings, volume definitions and secrets.
docker_cli compose --file "$release/compose.yaml" publish --yes "$channel"
