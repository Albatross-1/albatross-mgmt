#!/bin/sh
set -eu
cd "$(dirname "$0")"

umask 077
ops_dir=${MGMT_OPS_DIR:-./ops}
mkdir -p "$ops_dir/inventory/ansible-progress" "$ops_dir/aws" "$ops_dir/git" \
    "$ops_dir/ssh" "$ops_dir/secrets" "$ops_dir/recovery"
for file in audit-aws.json vmware.json; do
    if [ ! -e "$ops_dir/inventory/$file" ]; then
        printf '{}\n' > "$ops_dir/inventory/$file"
    fi
done
if [ ! -e "$ops_dir/inventory/ssh-known-hosts" ]; then
    touch "$ops_dir/inventory/ssh-known-hosts"
fi
for service in db grafana; do
    file="$ops_dir/secrets/${service}_password"
    if [ ! -e "$file" ]; then
        openssl rand -hex 32 > "$file"
    fi
    chmod 0444 "$file"
done
if [ ! -e .env ]; then
    cp .env.example .env
fi
