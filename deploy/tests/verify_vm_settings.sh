#!/usr/bin/env bash
set -euo pipefail
umask 077

# Run after the fresh install checks on the disposable GitHub Actions runner.
fixture=$(mktemp -d)
trap 'rm -rf -- "$fixture"' EXIT
compose() { sh deploy/scripts/team-compose.sh "$@"; }
install_settings() {
  set -- -i localhost, deploy/ansible/install.yml --tags "$1"
  if [[ -z "${MGMT_IMAGE_ENV_FILE:-}" ]]; then
    set -- "$@" -e "team_release_version=$installed_version"
  fi
  ansible-playbook "$@"
}

ops=$(cd deploy && python3.12 scripts/compose_settings.py --ops-path)
installed_version=$(jq -er '.version' "$ops/releases/active-compose.json")
database=$(compose ps -q postgres)
test -n "$database"
console_services() {
  sudo docker ps --filter label=com.docker.compose.project=albatross-mgmt \
    --format '{{.Label "com.docker.compose.service"}}' | LC_ALL=C sort | paste -sd, -
}
expected=api,gateway,postgres,worker
initial=$(console_services)
printf 'Installed %s: %s\n' "$installed_version" "$initial"
if [[ -n "${VERIFY_TARGET_VERSION:-}" && "$installed_version" != "$VERIFY_TARGET_VERSION" ]] &&
   [[ "$(compose config --format json | jq '.services["personal-recovery-ingress"].deploy.replicas // 1')" != 0 ]]; then
  test "$initial" = api,gateway,personal-recovery,personal-recovery-ingress,postgres,worker
else
  test "$initial" = "$expected"
fi
branch=$(git symbolic-ref -q HEAD || true)
terraform_source=terraform/target-v2-amazon/terraform.tfvars
terraform_state=$ops/terraform/ubuntu/terraform.tfstate
private_key=$ops/ssh/team-terraform
public_key=$private_key.pub
env_file=deploy/.env

grep -qx '\[profile albatross-team\]' "$ops/aws/config"
sed -i 's|^credential_process = .*|credential_process = /usr/bin/false|' "$ops/aws/config"
printf '[vm-fixture]\n# This fixture contains no AWS credentials.\n' > "$ops/aws/credentials"
printf '\n# Operator input fixture\nvpc_cidr = "10.112.0.0/16"\n' >> "$terraform_source"
printf '%s\n' '{"version":4,"serial":7,"lineage":"e46a2bf7-4792-4ae9-9e54-c6b069f740ab","outputs":{},"resources":[]}' > "$terraform_state"

protected=("$ops/aws/config" "$ops/aws/credentials" "$private_key" "$public_key" "$terraform_source" "$terraform_state")
assert_protected_files() {
  for path in "${protected[@]}"; do
    if ! cmp -s -- "$path" "$fixture/protected/${path##*/}"; then
      printf 'Existing VM file was changed: %s\n' "$path" >&2
      return 1
    fi
  done
}
assert_expected_env() {
  if ! cmp -s -- "$env_file" "$fixture/expected-env"; then
    printf '%s\n' 'The installer or updater changed existing .env values or did not fill a missing value.' >&2
    return 1
  fi
}
mkdir "$fixture/protected"
cp -- "${protected[@]}" "$fixture/protected"

# The installed VM has custom settings and one missing required key.
sed -i '/^MGMT_GID=/d; /^AWS_PROFILE=/d; s/^AWS_REGION=.*/AWS_REGION=eu-west-1/' "$env_file"
printf 'AWS_PROFILE=albatross-team\n' >> "$env_file"
cp "$env_file" "$fixture/expected-env"
printf 'MGMT_GID=%s\n' "$(id -g)" >> "$fixture/expected-env"
install_settings settings,deploy
assert_expected_env
assert_protected_files

# A missing public key can be derived from the existing private key.
rm -- "$public_key"
install_settings settings
# A restored key can have a different comment. Compare the algorithm and key bytes.
cmp -s -- <(awk '{print $1, $2}' "$public_key") <(awk '{print $1, $2}' "$fixture/protected/${public_key##*/}")
cp -- "$public_key" "$fixture/protected/${public_key##*/}"
assert_protected_files

# An existing public key must survive when its matching private key is missing.
mv -- "$private_key" "$fixture/retired-fixture-key"
if install_settings settings > "$fixture/missing-private.log" 2>&1; then
  printf '%s\n' 'Install succeeded despite a public key without its matching private key.' >&2
  exit 1
fi
grep -q '기존 워크로드 공개키에 맞는 개인키를 복원하세요' "$fixture/missing-private.log"
test ! -e "$private_key"
mv -- "$fixture/retired-fixture-key" "$private_key"
assert_protected_files

# The updater can recover a missing profile from the existing web login directory.
mkdir -p "$ops/aws/login-home" terraform/release-update-test
printf '%s\n' 'resource "terraform_data" "working_tree" {}' > terraform/release-update-test/main.tf
sed -i '/^AWS_PROFILE=/d' "$env_file"
cp "$env_file" "$fixture/expected-env"
printf 'AWS_PROFILE=albatross-team\n' >> "$fixture/expected-env"
# 구버전 체크아웃과 그 안의 update 스크립트를 그대로 사용한다.
for attempt in 1 2; do
  if [[ -n "${VERIFY_TARGET_VERSION:-}" ]]; then
    compose update "$VERIFY_TARGET_VERSION"
  else
    compose update
  fi
  current=$(console_services)
  printf 'Update %s: %s\n' "$attempt" "$current"
  test "$current" = "$expected"
  for old in personal-recovery personal-recovery-ingress; do
    test -z "$(sudo docker ps -aq --filter label=com.docker.compose.project=albatross-mgmt \
      --filter "label=com.docker.compose.service=$old")"
  done
  test "$(compose ps -q postgres)" = "$database"
  test "$(sudo docker port "$(compose ps -q gateway)" 80/tcp)" = '127.0.0.1:8080'
  curl -fsS http://127.0.0.1:8080/api/auth/password/recovery | jq -e '.enabled == true'
  assert_expected_env
  assert_protected_files
done
test "$(jq -er '.version' "$ops/releases/active-compose.json")" = "${VERIFY_TARGET_VERSION:-$installed_version}"
test "$(git symbolic-ref -q HEAD || true)" = "$branch"
test -f terraform/release-update-test/main.tf
compose exec -T api test -f /opt/albatross/team-terraform-source/release-update-test/main.tf
test "$(compose ps -q postgres)" = "$database"
config=$(compose config --format json)
for service in gateway api worker; do
  expected=$(jq -er --arg service "$service" '.services[$service].image' <<< "$config")
  running=$(sudo docker inspect --format '{{.Config.Image}}' "$(compose ps -q "$service")")
  test "$running" = "$expected"
done
