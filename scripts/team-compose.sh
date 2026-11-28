#!/bin/sh
set -eu
cd "$(dirname "$0")/.."

compose() {
    export MGMT_ENV=prod
    if [ -n "${MGMT_TERRAFORM_ENV:-}" ]; then
        set -- --env-file "$MGMT_TERRAFORM_ENV" "$@"
    fi
    docker compose --env-file .env --env-file .env.images \
        -f compose.yaml -f compose.ghcr.yaml "$@"
}

lock() {
    umask 077
    mkdir -p ops
    exec 9>ops/.team-compose.lock
    flock 9
}

case "${1:-}" in
    init)
        if [ "$(id -u)" -eq 0 ]; then
            printf 'Run init as the operator account.\n' >&2
            exit 1
        fi
        lock
        if [ ! -e .env ]; then
            sed -e "s/^MGMT_UID=.*/MGMT_UID=$(id -u)/" \
                -e "s/^MGMT_GID=.*/MGMT_GID=$(id -g)/" \
                -e 's|^MGMT_AUDIT_REPO_DIR=.*|MGMT_AUDIT_REPO_DIR=./ops/ansible|' \
                .env.example > .env
        fi
        sh init.sh
        mkdir -p ops/ansible ops/inventory/ansible-progress
        if [ ! -e .env.images ]; then
            cp images.env.example .env.images
        fi
        ;;
    deploy)
        lock
        compose pull
        compose up --detach --no-build --pull never --wait --wait-timeout 180
        ;;
    '')
        printf 'Usage: %s init|deploy|<docker compose arguments>\n' "$0" >&2
        exit 1
        ;;
    *) compose "$@" ;;
esac
