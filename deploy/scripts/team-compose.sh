#!/bin/sh
set -eu
cd "$(dirname "$0")/.."

docker_cli() {
    bin=${MGMT_DOCKER_CLI:-$(command -v docker)}
    if [ "${MGMT_DOCKER_SUDO:-0}" = 1 ]; then
        if [ -n "${DOCKER_CONFIG:-}" ]; then
            set -- --config "$DOCKER_CONFIG" "$@"
        fi
        sudo -n "$bin" "$@"
    else
        "$bin" "$@"
    fi
}

compose() {
    if [ -n "${MGMT_IMAGE_ENV_FILE:-}" ]; then
        set -- --env-file .env --env-file "$MGMT_IMAGE_ENV_FILE" "$@"
    fi
    docker_cli compose "$@"
}

lock() {
    umask 077
    ops_dir=$(python3.12 scripts/compose_settings.py --ops-path)
    mkdir -p "$ops_dir"
    exec 9>"$ops_dir/.team-compose.lock"
    flock 9
}

check_project() {
    config=$(compose config --format json)
    printf '%s\n' "$config" | jq -e '
        (.services.gateway.ports | length == 1 and all(.[]; .host_ip == "127.0.0.1"))
        and ((.services.api.ports // []) | length == 0)
        and (.services["personal-recovery-ingress"] as $recovery |
             $recovery == null or
             ($recovery.environment.MGMT_RECOVERY_BACKEND_PORT != $recovery.environment.MGMT_RECOVERY_PORT))
    ' >/dev/null || {
        printf '%s\n' '게이트웨이는 루프백을 사용하고 API는 내부 포트만 사용해야 합니다. 개인 복구 포트와 게이트웨이 포트는 서로 달라야 합니다.' >&2
        exit 1
    }

    mounts=$(printf '%s\n' "$config" | jq -r '[.services[].volumes[]? | select(.type == "bind") | .source] | unique[]')
    printf '%s\n' "$mounts" | while IFS= read -r source; do
        if [ -n "$source" ] && [ ! -e "$source" ]; then
            printf '마운트 원본이 없습니다. %s\n' "$source" >&2
            exit 1
        fi
    done

    project=$(printf '%s\n' "$config" | jq -er '.name')
    password_path=$(printf '%s\n' "$config" | jq -er '.services.postgres.volumes[] |
        select(.type == "bind" and .target == "/run/secrets/db_password") | .source')
    test -f "$password_path"
    databases=$(docker_cli ps --all --quiet \
        --filter "label=com.docker.compose.project=$project" \
        --filter "label=com.docker.compose.service=postgres")
    for container in $databases; do
        current_bind=$(docker_cli inspect --format '{{range .Mounts}}{{if eq .Destination "/run/secrets/db_password"}}{{.Source}}{{end}}{{end}}' "$container")
        if [ -z "$current_bind" ] || [ "$(realpath -- "$current_bind")" != "$(realpath -- "$password_path")" ]; then
            printf '기존 프로젝트 %s의 DB 비밀번호 파일 경로가 다릅니다. 기존 MGMT_OPS_DIR을 확인하세요.\n' "$project" >&2
            exit 1
        fi
    done
}

case "${1:-}" in
    init)
        if [ "$(id -u)" -eq 0 ]; then
            printf '%s\n' '초기화는 일반 운영자 계정으로 실행하세요.' >&2
            exit 1
        fi
        lock
        sh init.sh
        python3.12 scripts/compose_settings.py >/dev/null
        ;;
    check)
        check_project
        ;;
    deploy)
        lock
        check_project
        compose up --detach --no-build --wait --wait-timeout 180
        ;;
    access|pull-interactive|deploy-interactive)
        if [ "$(id -u)" -eq 0 ] || [ ! -f .env ]; then
            printf '%s\n' '먼저 운영자 계정으로 초기화하세요.' >&2
            exit 1
        fi
        if [ "$1" = access ]; then
            lock
        fi
        exec python3.12 scripts/configure-personal-access.py "$1"
        ;;
    '')
        printf '사용법: %s init|check|deploy|access|pull-interactive|deploy-interactive|<docker compose 인수>\n' "$0" >&2
        exit 1
        ;;
    *) compose "$@" ;;
esac
