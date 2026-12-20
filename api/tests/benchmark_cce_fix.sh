#!/usr/bin/env bash
# 실서비스와 네트워크를 공유하지 않는 임시 DB와 워커에서만 측정한다.
set -euo pipefail
cd "$(dirname "$0")/../.."
engine=(docker)
if [[ ${MGMT_DOCKER_SUDO:-0} == 1 ]]; then
    engine=(sudo -n "$(command -v docker)")
fi
image=${CCE_BENCH_IMAGE:-}
if [[ -z $image ]]; then
    image=$("${engine[@]}" inspect -f '{{.Image}}' albatross-mgmt-worker-1)
fi
db=$("${engine[@]}" run --rm --pull never --network none --tmpfs /var/lib/postgresql \
    -e POSTGRES_HOST_AUTH_METHOD=trust -e POSTGRES_DB=audit_test -d postgres:18.6)
trap '"${engine[@]}" rm -f "$db" >/dev/null' EXIT
for attempt in {1..40}; do
    if "${engine[@]}" exec "$db" pg_isready -h 127.0.0.1 -U postgres -d audit_test >/dev/null; then break; fi
    sleep 0.4
done

# 기본은 현재 체크아웃이다. 이미지 검증 시에만 내장 소스와 플레이북을 꺼낸다.
mounts=(-v "$PWD/api/tests:/work/api/tests:ro")
if [[ ${CCE_BENCH_BUNDLED:-0} != 1 ]]; then
    mounts+=(-v "$PWD/api/app:/work/api/app:ro" -v "$PWD/ansible/audit:/work/ansible/audit:ro")
fi
"${engine[@]}" run --rm --pull never --network "container:$db" "${mounts[@]}" \
    -w /work/api -e ALBATROSS_AUDIT_TEST_DSN=postgresql://postgres@127.0.0.1:5432/audit_test \
    -e CCE_BENCH_DRIFT="${CCE_BENCH_DRIFT:-0}" -e HOME=/tmp --user 0:0 --entrypoint sh "$image" -ec '
    if [ ! -x /usr/bin/python3 ]; then ln -s /usr/local/bin/python3 /usr/bin/python3; fi
    if [ ! -d /work/api/app ]; then
        ln -s /srv/mgmt/app /work/api/app
        mkdir -p /work/ansible/audit
        git clone -q -b albatross-cce-release /opt/albatross/image-deploy/cce-audit.bundle /tmp/bundle
        git -C /tmp/bundle archive HEAD | tar -x -C /work/ansible/audit
    fi
    exec gosu albatross python -B -m tests.benchmark_cce_fix'
