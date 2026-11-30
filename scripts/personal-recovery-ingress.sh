#!/bin/sh
set -eu

for port in "$MGMT_RECOVERY_PORT" "$MGMT_RECOVERY_BACKEND_PORT"; do
    case "$port" in
        ''|*[!0-9]*) printf 'Recovery ingress ports must be integers.\n' >&2; exit 2 ;;
    esac
    if ! [ "$port" -ge 1024 ] || ! [ "$port" -le 65535 ]; then
        printf 'Recovery ingress ports must be in the range 1024–65535.\n' >&2
        exit 2
    fi
done
if [ "$MGMT_RECOVERY_PORT" -eq "$MGMT_RECOVERY_BACKEND_PORT" ]; then
    printf 'The recovery ingress and gateway upstream need different loopback ports.\n' >&2
    exit 2
fi

envsubst '$MGMT_RECOVERY_PORT $MGMT_RECOVERY_BACKEND_PORT' \
    </opt/albatross-recovery/nginx.conf.template >/tmp/albatross-recovery-nginx.conf
exec nginx -c /tmp/albatross-recovery-nginx.conf -g 'daemon off;'
