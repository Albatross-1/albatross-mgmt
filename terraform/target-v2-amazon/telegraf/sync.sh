#!/bin/bash
# 1분마다 실행됩니다. /opt/albatross/telegraf-templates/*.conf 중 첫 줄의 ENABLE-WHEN 조건이 맞는 것을
# /etc/telegraf/telegraf.d/ 로 켭니다. 켜기 전에 검사하고, 오류가 나면 되돌리고 표시해 다시 시도하지 않습니다.
set -u
TPL=/opt/albatross/telegraf-templates
DST=/etc/telegraf/telegraf.d
FAILED=/var/lib/albatross-telegraf
LOG=/var/log/albatross-telegraf.log
mkdir -p "$FAILED" "$DST"
changed=0
for f in "$TPL"/*.conf; do
  [ -e "$f" ] || continue
  name=$(basename "$f")
  [ -e "$DST/$name" ] && continue
  [ -e "$FAILED/$name.failed" ] && continue
  cond=$(sed -n 's/^# ENABLE-WHEN: //p' "$f" | head -1)
  [ -n "$cond" ] || continue
  bash -c "$cond" >/dev/null 2>&1 || continue
  install -m 0644 -o root -g root "$f" "$DST/$name"
  if telegraf --config /etc/telegraf/telegraf.conf --config-directory "$DST" --test >/dev/null 2>"$FAILED/test.err"; then
    echo "[$(date -u +%FT%TZ)] 서비스 지표 켬: $name" >>"$LOG"
    changed=1
  else
    rm -f "$DST/$name"
    cp "$FAILED/test.err" "$FAILED/$name.failed"
    echo "[$(date -u +%FT%TZ)] 서비스 지표 검사 실패로 켜지 않음: $name (사유: $FAILED/$name.failed)" >>"$LOG"
  fi
done
[ "$changed" -eq 1 ] && systemctl restart telegraf
exit 0
