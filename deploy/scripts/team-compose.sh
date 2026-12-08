#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
deploy_dir=$(pwd -P)
checkout=$(dirname "$deploy_dir")
release_root=
release_image_file=
release_overlay=
active_version=
release_operator=
ansible_source_mode=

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
    as_operator mkdir -p "$ops_dir"
    as_operator sh -c 'umask 077; : >> "$1"' sh "$ops_dir/.team-compose.lock"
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
        partial_schema=0
        if [ "${1:-}" = install ] && [ -z "$active_version" ]; then
            partial_schema=1
        fi
        idle=$(compose exec -T postgres sh -ec 'exec psql -XAt -v ON_ERROR_STOP=1 -v partial_schema="$1" -U "$POSTGRES_USER" -d "$POSTGRES_DB"' sh "$partial_schema" <<'SQL'
WITH task_tables(relation, state_column) AS (
    VALUES ('albatross_terraform_run', 'status'), ('albatross_audit_run', 'state'), ('albatross_web16_plan', 'state')
)
SELECT CASE WHEN count(*) < 3 AND :'partial_schema' = '0' THEN 'SELECT false'
       ELSE 'SELECT NOT (' || COALESCE(string_agg(
           format('EXISTS (SELECT 1 FROM %I WHERE %I IN (%L, %L))', relation, state_column, 'queued', 'running'),
           ' OR '), 'false') || ')' END
FROM task_tables
WHERE to_regclass(relation) IS NOT NULL
\gexec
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

run_host_playbook() {
    if [ -n "${MGMT_ANSIBLE_PLAYBOOK_PYTHON:-}" ]; then
        "$MGMT_ANSIBLE_PLAYBOOK_PYTHON" -m ansible.cli.playbook "$@"
    else
        ansible-playbook "$@"
    fi
}

ensure_terraform_sandbox() {
    if systemctl is-active --quiet albatross-terraform-sandbox &&
        [ -S /run/albatross-terraform/runner.sock ] &&
        cmp -s scripts/terraform-sandbox.py /usr/local/libexec/albatross-terraform-sandbox.py; then
        return
    fi
    check_idle "$@"
    if sudo -n true 2>/dev/null; then
        run_host_playbook -i localhost, ansible/configure-terraform-sandbox.yml
    else
        run_host_playbook -i localhost, -K ansible/configure-terraform-sandbox.yml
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

ensure_vpc_monitoring() {
    [ -f "$release_root/api/app/stack_state.py" ] || return 0
    python3.12 scripts/compose_settings.py --manages-monitoring || return 0
    unit=$(systemctl show albatross-prometheus-ssm --property=ExecStart --value)
    case "$unit" in
        *'/opt/albatross-prometheus-ssm/prometheus-ssm.py'*|'') ;;
        *) return 0 ;;
    esac
    installed=/opt/albatross-prometheus-ssm
    if systemctl is-active --quiet albatross-prometheus-ssm &&
        cmp -s "$release_root/ansible/management/prometheus-ssm.py" "$installed/prometheus-ssm.py" &&
        cmp -s "$release_root/api/app/stack_state.py" "$installed/stack_state.py" &&
        cmp -s "$release_root/deploy/scripts/ssm-transport.py" "$installed/ssm-transport.py" &&
        { [ ! -f "$release_root/ansible/management/cce_ssm.py" ] ||
            cmp -s "$release_root/ansible/management/cce_ssm.py" "$installed/cce_ssm.py"; } &&
        [ -f /run/albatross-prometheus-ssm/status.json ]; then
        return
    fi
    set -- -i localhost, "$release_root/ansible/management/configure-prometheus-ssm.yml" \
        -e "prometheus_ssm_deploy_dir=$deploy_dir" -e "prometheus_ssm_user=${release_operator:-$(id -un)}" \
        -e prometheus_ssm_preserve_unit=true
    if [ "$(id -u)" -ne 0 ] && ! sudo -n true 2>/dev/null; then
        set -- -K "$@"
    fi
    run_host_playbook "$@"
}

as_operator() {
    if [ -n "$release_operator" ]; then
        runuser -u "$release_operator" -- "$@"
    else
        "$@"
    fi
}

host_runtime() {
    worker_action=$1
    set -- python3.12 "$deploy_dir/scripts/team-ansible-runtime.py" "$worker_action" \
        --release-root "$release_root" --version "$candidate_version" --ops-dir "$ops_dir" \
        --image "$ansible_image" --transaction "$transaction" --deploy-dir "$deploy_dir" \
        --docker "${MGMT_DOCKER_CLI:-$(command -v docker)}"
    if [ "$worker_action" = prepare ] && [ -n "$ansible_source_mode" ]; then
        set -- "$@" --ansible-source-mode "$ansible_source_mode"
        if [ "$ansible_source_mode" = worktree ]; then
            if ! worktree_source=$(jq -er '.services.api |
                ((.environment.MGMT_ANSIBLE_WORKTREE_DIR // "") |
                  if . == "" then "/opt/albatross/team-ansible-source" else . end) as $target |
                .volumes[] | select(.type == "bind" and .target == $target).source' \
                "$transaction/candidate.json"); then
                printf '%s\n' 'API의 Ansible 작업 트리 마운트를 확인하세요.' >&2
                return 1
            fi
            set -- "$@" --worktree-source "$worktree_source"
        fi
    fi
    if [ "$(id -u)" -ne 0 ]; then
        set -- sudo -n "$@"
    fi
    "$@"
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
    mode=$1
    shift
    lock
    load_active_release
    prepare_mount_dirs
    as_operator python3.12 scripts/compose_settings.py --runtime-defaults >/dev/null
    set -- stage --checkout "$checkout" --ops-dir "$ops_dir" "$@"
    if [ -n "${MGMT_IMAGE_ENV_FILE:-}" ]; then
        package=$(realpath -- "$MGMT_IMAGE_ENV_FILE")
        version=$(basename "$package" .env)
        set -- "$@" --version "$version" --package "$package"
    fi
    staged=$(as_operator python3.12 scripts/team-release.py "$@")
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

    candidate_version=$(printf '%s\n' "$staged" | jq -er '.version')
    release_root=$(printf '%s\n' "$staged" | jq -er '.root')
    release_image_file=$(printf '%s\n' "$staged" | jq -er '.image_file')
    ansible_image=$(printf '%s\n' "$staged" | jq -er '.ansible_image')
    ensure_vpc_monitoring
    as_operator python3.12 scripts/compose_settings.py --runtime-defaults >/dev/null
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
    database=$(jq -ce '{project: .name, volume: .volumes.database.name,
        password_file: (.services.postgres.volumes[] | select(.type == "bind" and .target == "/run/secrets/db_password") | .source),
        name: .services.postgres.environment.POSTGRES_DB, user: .services.postgres.environment.POSTGRES_USER}' \
        "$transaction/candidate.json")
    if [ -n "$active_version" ] && ! jq -e --argjson database "$database" \
        '.database == null or .database == $database' "$active_path" >/dev/null; then
        printf '%s\n' '이전 릴리스에서 사용한 Compose 프로젝트와 DB 설정을 유지하세요.' >&2
        return 1
    fi
    containers=$(docker_cli ps -aq --filter "label=com.docker.compose.project=$project")
    if [ "$mode" = install ] && [ -z "$containers" ]; then
        check_project
        if [ -n "$active_version" ] && ! jq -e '.database != null' "$active_path" >/dev/null; then
            printf '%s\n' '이전 릴리스의 DB 설정을 확인할 수 없습니다. 기존 Compose 프로젝트를 기동한 뒤 다시 실행하세요.' >&2
            return 1
        fi
        name=$(printf '%s\n' "$database" | jq -er '.volume')
        if volume=$(docker_cli volume inspect "$name" 2>/dev/null); then
            printf '%s\n' "$volume" | jq -e --arg project "$project" '.[0].Labels |
                .["com.docker.compose.project"] == $project and .["com.docker.compose.volume"] == "database"' >/dev/null || {
                printf '%s\n' '현재 Compose 프로젝트가 소유한 관리 DB 볼륨인지 확인하세요.' >&2
                return 1
            }
        fi
    else
        check_project existing
    fi
    check_idle "$mode"
    if [ -n "$containers" ]; then
        # Docker supplies the IDs. Keep only the fields needed for continuity and retirement checks.
        # shellcheck disable=SC2086
        inspected=$(docker_cli inspect $containers)
        printf '%s\n' "$inspected" | jq '[.[] | {
            Id, Name, Config:{Image:.Config.Image,Labels:.Config.Labels},
            service:.Config.Labels["com.docker.compose.service"], mounts:.Mounts,
            environment:[.Config.Env[]? | select(test("^(AWS_PROFILE|MGMT_DB_NAME|MGMT_DB_USER|POSTGRES_DB|POSTGRES_USER)="))]
        }]' >"$transaction/containers.json"
        unset inspected
    else
        printf '[]\n' >"$transaction/containers.json"
    fi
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
    if [ "$(id -u)" -ne 0 ] && ! sudo -n true 2>/dev/null; then
        sudo -v
    fi
    if ! systemctl is-active --quiet albatross-terraform-sandbox || [ ! -S /run/albatross-terraform/runner.sock ] ||
        ! cmp -s scripts/terraform-sandbox.py /usr/local/libexec/albatross-terraform-sandbox.py; then
        ensure_terraform_sandbox "$mode"
    fi
    check_idle "$mode"
    jq -Rn --arg version "$candidate_version" --arg root "$release_root" --arg image_file "$release_image_file" \
        --arg overlay "$release_overlay" --argjson database "$database" \
        '{version:$version,root:$root,image_file:$image_file,overlay:$overlay,database:$database,retired:([inputs] | unique)}' \
        <"$transaction/retired" \
        >"$transaction/active.json"
    host_pending=1
    host_runtime prepare
    host_runtime apply
    compose_pending=1
    deploy_services --pull never
    verify_release_images
    if [ -n "$release_operator" ]; then
        chown --reference="$ops_dir" -- "$new_overlay" "$transaction/active.json"
    fi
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
    init|deploy|install-release|update) ;;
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
    install-release|update)
        action=$1
        case "$action" in
            install-release)
                mode=install
                release_operator=${MGMT_RELEASE_OPERATOR:-}
                if [ "$(id -u)" -ne 0 ] || [ -z "$release_operator" ] ||
                   ! operator_uid=$(id -u "$release_operator") ||
                   [ "$operator_uid" -ne "$(stat -c %u -- "$checkout")" ] || [ "$operator_uid" -eq 0 ]; then
                    printf '%s\n' '일반 운영자가 체크아웃한 저장소에서 Ansible로 설치하세요.' >&2
                    exit 1
                fi
                ;;
            update)
                mode=update
                if [ "$(id -u)" -eq 0 ]; then
                    printf '%s\n' '설치된 VM의 일반 운영자 계정으로 업데이트하세요.' >&2
                    exit 1
                fi
                ;;
        esac
        if [ ! -f .env ]; then
            printf '%s\n' 'Ansible로 관리 VM의 설정을 먼저 준비하세요.' >&2
            exit 1
        fi
        if [ "${MGMT_DOCKER_SUDO:-0}" = 1 ] && ! docker_cli compose version >/dev/null 2>&1; then
            sudo -v
        fi
        shift
        case "${1:-}" in
            --ansible-source=worktree|--ansible-source=release)
                ansible_source_mode=${1#*=}
                shift
                ;;
            --ansible-source=*)
                printf '%s\n' 'Ansible 소스는 worktree 또는 release로 지정하세요.' >&2
                exit 1
                ;;
        esac
        if [ "$#" -gt 1 ] || { [ "$#" -ne 0 ] && [ -n "${MGMT_IMAGE_ENV_FILE:-}" ]; }; then
            printf '사용법: team-compose.sh %s [--ansible-source=worktree|release] [버전]\n' "$action" >&2
            exit 1
        fi
        if [ "$#" -eq 1 ]; then
            set -- --version "$1"
        fi
        release_update "$mode" "$@"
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
