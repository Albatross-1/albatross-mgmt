#!/bin/sh
set -eu
cd "$(dirname "$0")"

umask 077
if [ ! -e .env ]; then
    cp .env.example .env
    printf '\nMGMT_UID=%s\nMGMT_GID=%s\n' "$(id -u)" "$(id -g)" >> .env
fi

ops_dir=$(python3.12 scripts/compose_settings.py --ops-path)
mkdir -p "$ops_dir/ansible" "$ops_dir/ansible-workspace" "$ops_dir/aws" "$ops_dir/empty" \
    "$ops_dir/git" "$ops_dir/inventory/ansible-progress" "$ops_dir/recovery" \
    "$ops_dir/secrets" "$ops_dir/ssh" "$ops_dir/terraform/amazon" \
    "$ops_dir/terraform/ubuntu" "$ops_dir/terraform/runs"

for file in audit-aws.json vmware.json; do
    if [ ! -e "$ops_dir/inventory/$file" ]; then
        printf '{}\n' > "$ops_dir/inventory/$file"
    fi
done
if [ ! -e "$ops_dir/inventory/ssh-known-hosts" ]; then
    touch "$ops_dir/inventory/ssh-known-hosts"
fi
if [ ! -e "$ops_dir/terraform/targets.json" ]; then
    printf '[]\n' > "$ops_dir/terraform/targets.json"
fi
if [ ! -e "$ops_dir/ssh/team-terraform" ]; then
    ssh-keygen -q -t ed25519 -N '' -f "$ops_dir/ssh/team-terraform"
fi
if [ ! -e "$ops_dir/ssh/team-terraform.pub" ]; then
    ssh-keygen -y -f "$ops_dir/ssh/team-terraform" > "$ops_dir/ssh/team-terraform.pub"
fi
file="$ops_dir/secrets/db_password"
if [ ! -e "$file" ]; then
    openssl rand -hex 32 > "$file"
fi
chmod 0444 "$file"
python3.12 scripts/prepare-console-auth.py "$ops_dir/secrets" --generate
