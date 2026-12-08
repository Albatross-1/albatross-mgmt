#!/bin/bash
# 1분마다 실행됩니다. /opt/albatross/telegraf-templates/*.conf 중 첫 줄의 ENABLE-WHEN 조건이 맞는 것을
# /etc/telegraf/telegraf.d/ 로 켭니다. 켜기 전에 검사하고, 오류가 나면 파일을 되돌리고 같은 템플릿은 반복하지 않습니다.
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
  if [ -e "$FAILED/$name.failed" ] && cmp -s "$f" "$FAILED/$name.failed-template"; then
    continue
  fi
  cond=$(sed -n 's/^# ENABLE-WHEN: //p' "$f" | head -1)
  [ -n "$cond" ] || continue
  bash -c "$cond" >/dev/null 2>&1 || continue
  # 새 입력만 검사합니다. 실행 중인 Loki journal 커서와 파일 tail은 건드리지 않습니다.
  if timeout 20s telegraf --config "$f" --test >/dev/null 2>"$FAILED/test.err"; then
    install -m 0644 -o root -g root "$f" "$DST/$name"
    rm -f "$FAILED/$name.failed" "$FAILED/$name.failed-template"
    echo "[$(date -u +%FT%TZ)] 서비스 지표 켬: $name" >>"$LOG"
    changed=1
  else
    cp "$FAILED/test.err" "$FAILED/$name.failed"
    cp "$f" "$FAILED/$name.failed-template"
    echo "[$(date -u +%FT%TZ)] 서비스 지표 검사 실패로 켜지 않음: $name (사유: $FAILED/$name.failed)" >>"$LOG"
  fi
done
[ "$changed" -eq 1 ] && systemctl restart telegraf
exit 0
