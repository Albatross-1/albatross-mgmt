#!/bin/sh
set -eu
cd "$(dirname "$0")/.."

docker_cli() {
    if [ "${MGMT_DOCKER_SUDO:-0}" = 1 ]; then
        if [ -n "${DOCKER_CONFIG:-}" ]; then
            set -- --config "$DOCKER_CONFIG" "$@"
        fi
        sudo -n "$(command -v docker)" "$@"
    else
        docker "$@"
    fi
}

team_aws_enabled() {
    grep -q '^MGMT_TEAM_AWS_CLI_HOST=/' .env 2>/dev/null
}

personal_recovery_enabled() {
    case "${MGMT_PERSONAL_RECOVERY:-}" in
        1) return 0 ;;
        0) return 1 ;;
    esac
    grep -q '^MGMT_PERSONAL_RECOVERY=1$' .env 2>/dev/null
}

prometheus_ssm_enabled() {
    case "${MGMT_PROMETHEUS_SSM:-}" in
        1) return 0 ;;
        0) return 1 ;;
    esac
    grep -q '^MGMT_PROMETHEUS_SSM=1$' .env 2>/dev/null
}

compose() {
    export MGMT_ENV=prod
    if prometheus_ssm_enabled; then
        set -- -f compose.prometheus-ssm.yaml "$@"
    fi
    if personal_recovery_enabled; then
        set -- -f compose.personal-recovery.yaml "$@"
    fi
    if [ "${MGMT_TERRAFORM_ENABLED:-0}" = 1 ]; then
        set -- -f compose.terraform.yaml "$@"
        if [ -n "${MGMT_TERRAFORM_CONFIGURATIONS_HOST:-}" ]; then
            set -- -f compose.terraform-configurations.yaml "$@"
        fi
    fi
    if team_aws_enabled; then
        set -- -f compose.team.yaml "$@"
    fi
    if [ -n "${MGMT_TERRAFORM_ENV:-}" ]; then
        set -- --env-file "$MGMT_TERRAFORM_ENV" "$@"
    fi
    ansible_env=${MGMT_ANSIBLE_ENV:-}
    if [ -z "$ansible_env" ] && [ -f .env ]; then
        team_ops=$(sed -n 's/^MGMT_OPS_DIR=//p' .env | tail -n 1)
        if [ -f "${team_ops:-./ops}/ansible-team.env" ]; then
            ansible_env="${team_ops:-./ops}/ansible-team.env"
        fi
    fi
    if [ -n "$ansible_env" ]; then
        set -- --env-file "$ansible_env" -f compose.ansible.yaml "$@"
    fi
    docker_cli compose --env-file .env --env-file "${MGMT_IMAGE_ENV_FILE:-.env.images}" \
        -f compose.yaml -f compose.ghcr.yaml "$@"
}

check_terraform_exposure() {
    if [ "${MGMT_TERRAFORM_ENABLED:-0}" != 1 ] && ! team_aws_enabled; then
        return
    fi
    compose config --format json | jq -e '
        (.services.gateway.ports | length > 0 and
          all(.[]; .host_ip == "127.0.0.1" or .host_ip == "::1")) and
        (.services.api.ports | length == 0)
    ' >/dev/null || {
        printf 'Terraform execution and team AWS setup require a loopback gateway and no published API port.\n' >&2
        exit 1
    }
}

lock() {
    umask 077
    mkdir -p ops
    exec 9>ops/.team-compose.lock
    flock 9
}

check_bind_sources() {
    config=$(compose config --format json)
    sources=$(printf '%s\n' "$config" | jq -r '[.services[].volumes[]? | select(.type == "bind") | .source] | unique[]')
    printf '%s\n' "$sources" | while IFS= read -r source; do
        if [ ! -e "$source" ]; then
            printf 'Bind source does not exist: %s\n' "$source" >&2
            exit 1
        fi
    done
}

check_project_ownership() {
    config=$(compose config --format json)
    project=$(printf '%s\n' "$config" | jq -er '.name')
    database_bind=$(printf '%s\n' "$config" | jq -er '
        .services.postgres.volumes[] |
        select(.type == "bind" and .target == "/run/secrets/db_password") |
        .source')
    databases=$(docker_cli ps --all --quiet \
        --filter "label=com.docker.compose.project=$project" \
        --filter "label=com.docker.compose.service=postgres")
    for container in $databases; do
        current_bind=$(docker_cli inspect --format '
            {{- range .Mounts -}}
              {{- if eq .Destination "/run/secrets/db_password" -}}
                {{- .Source -}}
              {{- end -}}
            {{- end -}}' "$container")
        if [ -z "$current_bind" ] ||
            [ "$(realpath -- "$current_bind")" != "$(realpath -- "$database_bind")" ]; then
            printf 'Project %s uses a different database password file. Pick a different Compose project for a fresh install.\n' "$project" >&2
            exit 1
        fi
    done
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
            cp images.team.env .env.images
        fi
        ;;
    deploy)
        lock
        check_bind_sources
        check_project_ownership
        check_terraform_exposure
        compose pull --policy missing
        compose up --detach --no-build --pull never --wait --wait-timeout 180
        project=$(compose config --format json | jq -er '.name')
        if [ "${MGMT_DOCKER_SUDO:-0}" = 1 ]; then
            set -- sudo -n "$(command -v docker)"
            if [ -n "${DOCKER_CONFIG:-}" ]; then
                set -- "$@" --config "$DOCKER_CONFIG"
            fi
        else
            set -- docker
        fi
        sh scripts/remove-local-monitoring.sh "$project" "$@"
        ;;
    access|pull-interactive|deploy-interactive)
        if [ "$(id -u)" -eq 0 ] || [ ! -f .env ] || [ ! -f .env.images ]; then
            printf 'Run init first as the operator account.\n' >&2
            exit 1
        fi
        if [ "$1" = access ]; then
            lock
        fi
        exec python3.12 scripts/configure-personal-access.py "$1"
        ;;
    '')
        printf 'Usage: %s init|access|pull-interactive|deploy-interactive|deploy|<docker compose arguments>\n' "$0" >&2
        exit 1
        ;;
    *) compose "$@" ;;
esac
