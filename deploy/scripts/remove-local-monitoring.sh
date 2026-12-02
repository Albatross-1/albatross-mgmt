#!/bin/sh
set -eu

docker_cli=$1
project=${2:?Set the existing Compose project}

for service in grafana prometheus monitoring-config; do
    containers=$("$docker_cli" container ls --all --quiet \
        --filter "label=com.docker.compose.project=$project" \
        --filter "label=com.docker.compose.service=$service")
    for container in $containers; do
        "$docker_cli" container stop --time 30 "$container" >/dev/null
        "$docker_cli" container rm "$container" >/dev/null
        printf 'Removed retired local monitoring container %s (%s).\n' "$container" "$service"
    done
done
