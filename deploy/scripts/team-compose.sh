#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
deploy_dir=$(pwd -P)
checkout=$(dirname "$deploy_dir")
release_root=
release_image_file=
release_overlay=
active_version=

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

compose() (
    if [ -n "$release_root" ]; then
        unset MGMT_FE_IMAGE MGMT_API_IMAGE MGMT_WORKER_IMAGE MGMT_IMAGE_TAG
        if [ -n "$release_overlay" ]; then
            set -- -f "$release_overlay" "$@"
        fi
        docker_cli compose --project-directory "$deploy_dir" --env-file "$deploy_dir/.env" \
            --env-file "$release_image_file" -f "$release_root/deploy/compose.yaml" "$@"
        return
    fi
    if [ -n "${MGMT_IMAGE_ENV_FILE:-}" ]; then
        set -- --env-file .env --env-file "$MGMT_IMAGE_ENV_FILE" "$@"
    fi
    docker_cli compose "$@"
)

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

load_active_release() {
    ops_dir=$(python3.12 scripts/compose_settings.py --ops-path)
    active_path="$ops_dir/releases/active-compose.json"
    if [ -f "$active_path" ]; then
        active_version=$(jq -er '.version' "$active_path")
        release_root=$(jq -er '.root' "$active_path")
        release_image_file=$(jq -er '.image_file' "$active_path")
        release_overlay=$(jq -er '.overlay' "$active_path")
        test -f "$release_root/deploy/compose.yaml"
        test -f "$release_image_file"
        test -f "$release_overlay"
    fi
}

host_runtime() {
    sudo -n python3.12 "$deploy_dir/scripts/team-ansible-runtime.py" "$1" \
        --release-root "$release_root" --version "$candidate_version" --ops-dir "$ops_dir" \
        --image "$ansible_image" --transaction "$transaction"
}

verify_release_images() {
    for service in api worker gateway; do
        expected=$(jq -er --arg service "$service" '.services[$service].image' "$transaction/candidate.json") || return 1
        container=$(compose ps -q "$service") || return 1
        [ -n "$container" ] &&
            [ "$(docker_cli inspect --format '{{.Config.Image}}' "$container")" = "$expected" ] || {
            printf '%s 서비스가 릴리스의 이미지로 기동되지 않았습니다.\n' "$service" >&2
            return 1
        }
    done
}

restore_previous_release() {
    host_runtime rollback || printf '%s\n' '호스트 Ansible 워커 설정의 이전 상태를 확인하세요.' >&2
    if [ "$compose_pending" = 1 ] && [ -n "$active_version" ]; then
        release_root=$previous_root
        release_image_file=$previous_image_file
        release_overlay=$previous_overlay
        deploy_services --pull never || printf '%s\n' '이전 관리 컨테이너 조합을 복구하지 못했습니다.' >&2
    fi
}

cleanup_release_update() {
    if [ "$host_pending" = 1 ]; then
        if [ -n "$retained_overlay" ] && [ ! -f "$transaction/active.json" ]; then
            host_runtime finish || printf '%s\n' '호스트 Ansible 워커 갱신 기록을 확인하세요.' >&2
        else
            restore_previous_release
        fi
    fi
    rm -f -- "$transaction/previous.json" "$transaction/candidate.json" "$transaction/containers.json" \
        "$transaction/retired" "$transaction/active.json"
    rmdir -- "$transaction"
    if [ -n "$new_overlay" ] && [ "$new_overlay" != "$retained_overlay" ]; then
        rm -f -- "$new_overlay"
    fi
}

release_update() (
    lock
    load_active_release
    prepare_mount_dirs
    python3.12 scripts/compose_settings.py --runtime-defaults >/dev/null
    mkdir -p "$ops_dir/releases"
    transaction=$(mktemp -d "$ops_dir/releases/transaction.XXXXXX")
    new_overlay=
    retained_overlay=
    host_pending=0
    compose_pending=0
    trap cleanup_release_update EXIT
    trap 'exit 130' INT
    trap 'exit 143' TERM

    previous_root=$release_root
    previous_image_file=$release_image_file
    previous_overlay=$release_overlay
    if [ -n "$active_version" ]; then
        compose --profile '*' config --format json >"$transaction/previous.json"
    fi

    set -- stage --checkout "$checkout" --ops-dir "$ops_dir" "$@"
    if [ -n "${MGMT_IMAGE_ENV_FILE:-}" ]; then
        package=$(realpath -- "$MGMT_IMAGE_ENV_FILE")
        version=$(basename "$package" .env)
        set -- "$@" --version "$version" --package "$package"
    fi
    staged=$(python3.12 scripts/team-release.py "$@")
    candidate_version=$(printf '%s\n' "$staged" | jq -er '.version')
    release_root=$(printf '%s\n' "$staged" | jq -er '.root')
    release_image_file=$(printf '%s\n' "$staged" | jq -er '.image_file')
    ansible_image=$(printf '%s\n' "$staged" | jq -er '.ansible_image')
    release_overlay=
    compose --profile '*' config --format json >"$transaction/candidate.json"
    new_overlay=$(mktemp "$ops_dir/releases/compose-overrides.XXXXXX")
    python3.12 scripts/team-release-compose.py overlay --config "$transaction/candidate.json" \
        --checkout "$checkout" --root "$release_root" --ops "$ops_dir" --pins "$release_image_file" \
        --output "$new_overlay"
    if [ -n "$previous_overlay" ] && cmp -s "$new_overlay" "$previous_overlay"; then
        release_overlay=$previous_overlay
    else
        release_overlay=$new_overlay
    fi
    compose --profile '*' config --format json >"$transaction/candidate.json"
    project=$(jq -er '.name' "$transaction/candidate.json")
    check_project existing
    check_idle
    containers=$(docker_cli ps -aq --filter "label=com.docker.compose.project=$project")
    test -n "$containers"
    # Docker supplies the IDs. Keep only the fields needed for continuity and retirement checks.
    # shellcheck disable=SC2086
    inspected=$(docker_cli inspect $containers)
    printf '%s\n' "$inspected" | jq '[.[] | {
        Id, Name, Config:{Image:.Config.Image,Labels:.Config.Labels},
        service:.Config.Labels["com.docker.compose.service"], mounts:.Mounts,
        environment:[.Config.Env[]? | select(test("^(AWS_PROFILE|MGMT_DB_NAME|MGMT_DB_USER|POSTGRES_DB|POSTGRES_USER)="))]
    }]' >"$transaction/containers.json"
    unset inspected
    python3.12 scripts/team-release-compose.py verify --config "$transaction/candidate.json" \
        --previous "$transaction/containers.json"

    if [ -n "$active_version" ]; then
        set -- --previous "$transaction/previous.json" --previous-compose-file "$previous_root/deploy/compose.yaml" \
            --previous-compose-file "$previous_overlay"
    else
        # A dirty first-adoption checkout cannot prove arbitrary prior release membership.
        set -- --previous "$transaction/candidate.json" --previous-compose-file "$deploy_dir/compose.yaml" \
            --legacy-compose-dir "$deploy_dir"
    fi
    python3.12 scripts/team-retired-services.py select "$@" --candidate "$transaction/candidate.json" \
        --inventory "$transaction/containers.json" >"$transaction/retired"
    if [ -n "$active_version" ]; then
        jq -r --slurpfile candidate "$transaction/candidate.json" --slurpfile active "$active_path" '
            .[] as $container | $container.Id | select(test("^[0-9a-f]{64}$")) |
            select(IN($active[0].retired[]?)) |
            select($container.service != null and ($candidate[0].services | has($container.service) | not))
        ' "$transaction/containers.json" >>"$transaction/retired"
    fi

    printf '팀 릴리스 %s 이미지를 확인합니다.\n' "$candidate_version"
    compose pull --policy always
    if ! docker_cli image inspect "$ansible_image" >/dev/null 2>&1; then
        docker_cli pull "$ansible_image"
    fi
    if ! sudo -n true 2>/dev/null; then
        sudo -v
    fi
    if ! systemctl is-active --quiet albatross-terraform-sandbox || [ ! -S /run/albatross-terraform/runner.sock ]; then
        ensure_terraform_sandbox
    fi
    check_idle
    jq -Rn --arg version "$candidate_version" --arg root "$release_root" --arg image_file "$release_image_file" \
        --arg overlay "$release_overlay" \
        '{version:$version,root:$root,image_file:$image_file,overlay:$overlay,retired:([inputs] | unique)}' \
        <"$transaction/retired" \
        >"$transaction/active.json"
    host_pending=1
    host_runtime prepare
    host_runtime apply
    compose_pending=1
    deploy_services --pull never
    verify_release_images
    retained_overlay=$release_overlay
    mv -f -- "$transaction/active.json" "$active_path"
    host_pending=0
    host_runtime finish
    retired=$(jq -r '.retired[]' "$active_path")
    printf '%s\n' "$retired" | while IFS= read -r container; do
        [ -n "$container" ] || continue
        if ! docker_cli container stop --time 30 "$container" >/dev/null ||
           ! docker_cli container rm "$container" >/dev/null; then
            printf '%s\n' '구형 컨테이너 정리가 남았습니다. 같은 릴리스로 다시 업데이트하면 재시도합니다.' >&2
            exit 1
        fi
    done
    printf '팀 릴리스 %s 적용 완료\n' "$candidate_version"
    compose ps --all
)

case "${1:-}" in
    init|deploy|update) ;;
    *) load_active_release ;;
esac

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
        load_active_release
        prepare_mount_dirs
        ensure_terraform_sandbox
        python3.12 scripts/compose_settings.py --runtime-defaults >/dev/null
        check_project
        deploy_services
        ;;
    update)
        if [ "$(id -u)" -eq 0 ] || [ ! -f .env ]; then
            printf '%s\n' '설치된 VM의 일반 운영자 계정으로 업데이트하세요.' >&2
            exit 1
        fi
        if [ "${MGMT_DOCKER_SUDO:-0}" = 1 ] && ! docker_cli compose version >/dev/null 2>&1; then
            sudo -v
        fi
        shift
        if [ "$#" -gt 1 ] || { [ "$#" -ne 0 ] && [ -n "${MGMT_IMAGE_ENV_FILE:-}" ]; }; then
            printf '%s\n' '사용법: team-compose.sh update [버전]' >&2
            exit 1
        fi
        if [ "$#" -eq 1 ]; then
            set -- --version "$1"
        fi
        release_update "$@"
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
