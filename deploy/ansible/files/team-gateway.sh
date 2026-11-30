#!/bin/sh
set -eu

config=/etc/nginx/conf.d/default.conf
callback_include='include /etc/nginx/team-aws-callback.conf;'
if ! grep -Fq "$callback_include" "$config"; then
    sed -i '/^    location \/api\/ {[[:space:]]*$/i\    include /etc/nginx/team-aws-callback.conf;' "$config"
    grep -Fq "$callback_include" "$config"
fi
exec /docker-entrypoint.sh "$@"
