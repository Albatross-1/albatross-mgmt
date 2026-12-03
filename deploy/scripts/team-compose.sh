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

prepare_mount_dirs() {
    for directory in "$ops_dir/ansible-workspace" "$ops_dir/empty"; do
        if [ ! -d "$directory" ]; then
            mkdir -p -- "$directory"
            if [ "$(id -u)" -eq 0 ]; then
                chown --no-dereference --reference="$ops_dir" -- "$directory"
            fi
        fi
    done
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
    if [ "${1:-}" = existing ] && [ -z "$databases" ]; then
        printf 'Compose 프로젝트 %s에 기존 PostgreSQL 컨테이너가 없습니다. COMPOSE_PROJECT_NAME을 확인하세요.\n' "$project" >&2
        return 1
    fi
    for container in $databases; do
        current_bind=$(docker_cli inspect --format '{{range .Mounts}}{{if eq .Destination "/run/secrets/db_password"}}{{.Source}}{{end}}{{end}}' "$container")
        if [ -z "$current_bind" ] || [ "$(realpath -- "$current_bind")" != "$(realpath -- "$password_path")" ]; then
            printf '기존 프로젝트 %s의 DB 비밀번호 파일 경로가 다릅니다. 기존 MGMT_OPS_DIR을 확인하세요.\n' "$project" >&2
            exit 1
        fi
        if [ "${1:-}" = existing ]; then
            expected_volume=$(printf '%s\n' "$config" | jq -er '.volumes.database.name')
            current_volume=$(docker_cli inspect --format '{{range .Mounts}}{{if and (eq .Type "volume") (eq .Destination "/var/lib/postgresql")}}{{.Name}}{{end}}{{end}}' "$container")
            if [ "$current_volume" != "$expected_volume" ]; then
                printf '프로젝트 %s의 기존 DB 볼륨과 Compose 설정이 다릅니다.\n' "$project" >&2
                return 1
            fi
        fi
    done
}

check_idle() {
    runtime_roots=$(compose config --format json | jq -r '
        [.services.api.volumes[]? | select(.type == "bind" and
            (.target | IN("/srv/team-terraform", "/var/lib/albatross-terraform",
                "/srv/terraform/amazon", "/srv/terraform/ubuntu"))) | .source] | unique[]
    ')
    busy_lock=$(printf '%s\n' "$runtime_roots" | while IFS= read -r root; do
        if [ -d "$root" ]; then
            find "$root" -type f \( -name '.terraform.tfstate.lock.info' -o \
                \( -name 'execution.lock' ! -exec flock -n '{}' true \; \) \) -print -quit || exit 1
        fi
    done)
    if [ -n "$busy_lock" ]; then
        printf '%s\n' 'Terraform 또는 서비스 작업이 진행 중입니다. 완료한 뒤 다시 실행하세요.' >&2
        return 75
    fi

    running_database=$(compose ps --status running --quiet postgres)
    if [ -n "$running_database" ]; then
        idle=$(compose exec -T postgres sh -ec 'exec psql -XAt -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' <<'SQL'
SELECT NOT (
    EXISTS (SELECT 1 FROM albatross_terraform_run WHERE status IN ('queued', 'running'))
    OR EXISTS (SELECT 1 FROM albatross_audit_run WHERE state IN ('queued', 'running'))
    OR EXISTS (SELECT 1 FROM albatross_web16_plan WHERE state IN ('queued', 'running'))
);
SQL
        )
        if [ "$idle" != t ]; then
            printf '%s\n' 'Terraform 또는 CCE 작업이 대기 중이거나 실행 중입니다. 완료한 뒤 다시 실행하세요.' >&2
            return 75
        fi
    fi
}

deploy_services() {
    compose up --detach --no-build --wait --wait-timeout 180 "$@"
}

ensure_terraform_sandbox() {
    if systemctl is-active --quiet albatross-terraform-sandbox &&
        [ -S /run/albatross-terraform/runner.sock ] &&
        cmp -s scripts/terraform-sandbox.py /usr/local/libexec/albatross-terraform-sandbox.py; then
        return
    fi
    check_idle
    if sudo -n true 2>/dev/null; then
        ansible-playbook -i localhost, ansible/configure-terraform-sandbox.yml
    else
        ansible-playbook -i localhost, -K ansible/configure-terraform-sandbox.yml
    fi
    test -S /run/albatross-terraform/runner.sock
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
        prepare_mount_dirs
        ensure_terraform_sandbox
        python3.12 scripts/compose_settings.py --aws-profile-only >/dev/null
        check_project
        deploy_services
        ;;
    update)
        if [ "$(id -u)" -eq 0 ] || [ ! -f .env ]; then
            printf '%s\n' '설치된 VM의 일반 운영자 계정으로 업데이트하세요.' >&2
            exit 1
        fi
        checkout_status=$(git status --porcelain)
        if [ -n "$checkout_status" ]; then
            printf '%s\n' '저장소의 수정 파일을 확인하고 작업을 정리한 뒤 다시 실행하세요.' >&2
            exit 1
        fi
        if [ "${MGMT_DOCKER_SUDO:-0}" = 1 ] && ! docker_cli compose version >/dev/null 2>&1; then
            sudo -v
        fi
        lock
        prepare_mount_dirs
        check_idle
        ensure_terraform_sandbox
        check_project existing
        git pull --ff-only
        python3.12 scripts/compose_settings.py --aws-profile-only >/dev/null
        ensure_terraform_sandbox
        check_project existing
        compose pull --policy always
        check_idle
        deploy_services --pull never
        compose ps --all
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
        printf '사용법: %s init|check|deploy|update|access|pull-interactive|deploy-interactive|<docker compose 인수>\n' "$0" >&2
        exit 1
        ;;
    *) compose "$@" ;;
esac
