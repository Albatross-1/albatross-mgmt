#!/bin/sh
set -eu

if [ -z "${ALBATROSS_RUNTIME_UID:-}${ALBATROSS_RUNTIME_GID:-}" ]; then
    exec "$@"
fi

uid=${ALBATROSS_RUNTIME_UID:-}
gid=${ALBATROSS_RUNTIME_GID:-}
for id in "$uid" "$gid"; do
    case "$id" in
        ''|0*|*[!0-9]*)
            echo 'Set ALBATROSS_RUNTIME_UID and ALBATROSS_RUNTIME_GID to positive numeric IDs.' >&2
            exit 1
            ;;
    esac
done

if [ "$(id -u)" -ne 0 ]; then
    echo 'Runtime ID mapping requires the entrypoint to start as root.' >&2
    exit 1
fi

if [ "$(id -g albatross)" -ne "$gid" ]; then
    if ! getent group "$gid" >/dev/null; then
        groupmod --gid "$gid" albatross
    fi
    usermod --gid "$gid" albatross
fi
if [ "$(id -u albatross)" -ne "$uid" ]; then
    usermod --uid "$uid" albatross
fi

export HOME=/home/albatross
exec gosu albatross "$@"
