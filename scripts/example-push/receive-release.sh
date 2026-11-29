#!/bin/bash
set -eu
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
role=${1:-}
revision=${SSH_ORIGINAL_COMMAND:-}
[[ $role == web || $role == api ]]
[[ $revision =~ ^[0-9a-f]{40}$ ]]
exec sudo -n /opt/albatross-example-deploy/deploy-release.py "$role" "$revision"
