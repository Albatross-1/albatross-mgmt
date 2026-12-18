#!/bin/sh
set -eu

config=/etc/nginx/conf.d/default.conf
callback_include='include /etc/nginx/team-aws-callback.conf;'
if ! grep -Fq "$callback_include" "$config"; then
    sed -i '/^    location \/api\/ {[[:space:]]*$/i\    include /etc/nginx/team-aws-callback.conf;' "$config"
    grep -Fq "$callback_include" "$config"
fi

# 복구가 꺼져 있으면 전용 라우트 자체를 열지 않는다.
recovery=/etc/nginx/console-recovery.conf
rm -f /etc/nginx/console-recovery.enabled
printf '%s\n' 'location ~ ^/api/auth/password/(recovery|reset)$ { return 404; }' >"$recovery"
case ",$(printf '%s' "${ALBATROSS_CONSOLE_PROFILES:-}" | tr -d ' ')," in
    *,personal-recovery,*)
        test "$(id -g nginx)" = "$ALBATROSS_NGINX_GID"
        # Docker가 루프백 포트로 전달한 연결의 실제 상대 주소만 신뢰한다.
        LOCAL_BRIDGE_HOST=$(ip -4 route show default | awk '$1 == "default" && $2 == "via" {print $3; exit}')
        case "$LOCAL_BRIDGE_HOST" in ''|*[!0-9.]*) exit 1 ;; esac
        export LOCAL_BRIDGE_HOST
        envsubst '$LOCAL_BRIDGE_HOST' </opt/albatross/console-recovery.conf.template >"$recovery"
        touch /etc/nginx/console-recovery.enabled
        ;;
esac
if ! grep -Fq 'include /etc/nginx/console-recovery.conf;' "$config"; then
    sed -i '/include \/etc\/nginx\/team-aws-callback.conf;/a\    include /etc/nginx/console-recovery.conf;' "$config"
    grep -Fq 'include /etc/nginx/console-recovery.conf;' "$config"
fi
exec /docker-entrypoint.sh "$@"
