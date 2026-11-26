#!/bin/sh
set -eu
cd "$(dirname "$0")"

umask 077
mkdir -p ops/inventory ops/aws ops/git ops/ssh ops/secrets ops/recovery
for file in audit-aws.json vmware.json; do
    if [ ! -e "ops/inventory/$file" ]; then
        printf '{}\n' > "ops/inventory/$file"
    fi
done
if [ ! -e ops/inventory/ssh-known-hosts ]; then
    touch ops/inventory/ssh-known-hosts
fi
for service in db grafana; do
    file="ops/secrets/${service}_password"
    if [ ! -e "$file" ]; then
        openssl rand -hex 32 > "$file"
    fi
    chmod 0444 "$file"
done
if [ ! -e .env ]; then
    cp .env.example .env
fi
