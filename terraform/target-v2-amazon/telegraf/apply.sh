#!/bin/bash
# Telegraf 부팅 설치 패치를 적용합니다. 여러 번 실행해도 안전하고, 이미 적용된 곳은 건너뜁니다.
# 사용법: 저장소 맨 위 폴더에서  bash terraform/target-v2-amazon/telegraf/apply.sh
set -u
D="$(cd "$(dirname "$0")/.." && pwd)"
fail=0

# 1) 서버 EC2(Web·API·DB)와 etcd witness가 부팅할 때 Telegraf 설치 설정을 쓰도록 user_data 줄을 넣습니다.
add_user_data() {
  file="$D/$1"; pattern="$2"; assignment="$3"
  if grep -Eq '^  user_data(_base64)?[[:space:]]*=.*local\.(node_user_data|workload_user_data)' "$file"; then echo "[건너뜀] $1 이미 적용됨"; return; fi
  if [ "$(grep -c "$pattern" "$file")" -ne 1 ]; then echo "[실패] $1 에서 넣을 위치를 하나로 찾지 못했어요"; fail=1; return; fi
  sed -i "/$pattern/a\\  $assignment" "$file" && echo "[완료] $1"
}
add_user_data services.tf '^  ami  *= coalesce(each\.value\.ami_id' 'user_data_base64 = base64gzip(local.workload_user_data[each.key])'
add_user_data target-database.tf '^  ami  *= coalesce(var\.target_architecture\.ami_id' 'user_data_base64 = base64gzip(local.node_user_data)'

# 2) Prometheus가 가져갈 서버 역할에 web과 etcd를 더합니다 (기본값은 api, db, db_standby).
R="$D/monitoring/recovery.py"
if grep -q '"web,api,db,db_standby,etcd"' "$R"; then echo "[건너뜀] recovery.py 이미 적용됨"
elif [ "$(grep -c '"api,db,db_standby"' "$R")" -eq 1 ]; then
  sed -i 's/"api,db,db_standby"/"web,api,db,db_standby,etcd"/' "$R" && echo "[완료] monitoring/recovery.py"
else echo "[실패] recovery.py 에서 TELEGRAF_ROLES 기본값을 찾지 못했어요"; fail=1; fi

# 3) 대시보드 패널 제목을 맞춥니다.
J="$D/monitoring/grafana/albatross-dashboard.json"
if grep -q 'Telegraf 수집 상태 (API·DB)' "$J"; then
  sed -i 's/Telegraf 수집 상태 (API·DB)/Telegraf 수집 상태 (Web·API·DB·etcd)/' "$J" && echo "[완료] 대시보드 제목"
else echo "[건너뜀] 대시보드 제목 이미 바뀌었거나 없음"; fi

[ "$fail" -eq 0 ] && echo "모두 끝났어요. git status --short 로 바뀐 파일을 확인하세요." || { echo "일부 실패했어요. 위 [실패] 줄을 알려 주세요."; exit 1; }
