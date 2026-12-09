#!/usr/bin/env bash
# 사용법: bash mon.sh check            모니터링 자동 실행 확인
#         bash mon.sh test web-a       서버 1대를 중지하고 자동 재시작 확인
#         bash mon.sh ui [a|c]         Prometheus·Alertmanager 화면 연결
set -uo pipefail
export AWS_PROFILE="${AWS_PROFILE:-default}"
R="${AWS_REGION:-ap-northeast-2}"; P="${ALBATROSS_PROJECT:-albatross-ubuntu-v2}"
die() { echo "[중단] $*"; exit 1; }
find_id() { aws ec2 describe-instances --region $R --filters Name=tag:Project,Values=$P "Name=tag:Name,Values=$1" \
  Name=instance-state-name,Values=pending,running,stopping,stopped --query 'Reservations[].Instances[].InstanceId' --output text; }
state() { aws ec2 describe-instances --region $R --instance-ids "$1" --query 'Reservations[0].Instances[0].State.Name' --output text; }
remote() {  # $1=인스턴스 $2=서버에서 실행할 명령 (SSM)
  local cid
  cid=$(aws ssm send-command --region $R --instance-ids "$1" --document-name AWS-RunShellScript \
    --parameters "{\"commands\":[\"$2\"]}" --query Command.CommandId --output text) || return 1
  aws ssm wait command-executed --region $R --command-id "$cid" --instance-id "$1" 2>/dev/null
  aws ssm get-command-invocation --region $R --command-id "$cid" --instance-id "$1" --query StandardOutputContent --output text
}
STATUS="python3 /opt/albatross/status.py"

case "${1:-}" in
check)
  for z in a c; do
    id=$(find_id $P-monitoring-$z); [ -n "$id" ] || die "monitoring-$z 서버가 없어요"
    echo "===== monitoring-$z ($id, $(state $id)) ====="
    remote $id "tail -n 3 /var/log/albatross-monitoring-setup.log; $STATUS check" || echo "[실패] SSM 접속 (생성 직후면 몇 분 뒤 재시도)"
  done
  dns=$(aws elbv2 describe-load-balancers --region $R --names $P-alb --query 'LoadBalancers[0].DNSName' --output text)
  echo "HTTPS https://$dns -> $(curl -ks -m 10 -o /dev/null -w '%{http_code}' "https://$dns/")  (Nginx 미실행이므로 502/503 예상)"
  ;;
test)
  name="${2:-}"; [ -n "$name" ] || die "서버 이름을 지정하세요 (예: web-a, db-c, $P-monitoring-a)"
  id=$(find_id "$name"); [[ "$id" =~ ^i-[0-9a-f]+$ ]] || die "'$name' 서버를 1대로 특정하지 못했어요"
  [ "$(state $id)" = running ] || die "대상이 running 상태가 아니에요"
  z=a; [ "$name" = "$P-monitoring-a" ] && z=c
  obs=$(find_id $P-monitoring-$z); [ -n "$obs" ] || die "관찰용 모니터링 서버가 없어요"
  remote $obs "$STATUS alerts" || die "monitoring-$z 에 접속하지 못했어요"
  read -r -p "$name($id)을 중지합니다. yes 입력: " ok; [ "$ok" = yes ] || die "취소했어요"
  T=$(date +%s); seen=0; back=""
  aws ec2 stop-instances --region $R --instance-ids $id --output text >/dev/null || die "중지 실패"
  while [ $(( $(date +%s) - T )) -lt 600 ]; do
    s=$(state $id); e=$(( $(date +%s) - T )); out=$(remote $obs "$STATUS alerts")
    printf '\n[%3d초] EC2=%s\n%s\n' "$e" "$s" "$out"
    [ "$s" = running ] || seen=1
    if [ $seen = 1 ] && [ "$s" = running ]; then
      [ -n "$back" ] || back=$e
      echo "$out" | grep -F "InstanceStopped $name " >/dev/null || break
    fi
    sleep 10
  done
  [ -n "$back" ] || die "10분 안에 다시 켜지지 않았어요. 직접 시작: aws ec2 start-instances --region $R --instance-ids $id"
  echo; echo ">>> 중지 명령 후 약 ${back}초에 running 확인"
  for z in a c; do m=$(find_id $P-monitoring-$z); echo "== monitoring-$z 기록"; remote $m "$STATUS alerts"; done
  ;;
ui)
  z="${2:-a}"; id=$(find_id $P-monitoring-$z); [ -n "$id" ] || die "모니터링 서버가 없어요"
  PIDS=()
  trap 'kill ${PIDS[@]} 2>/dev/null' EXIT
  for pair in 9090:19090 9093:19093 3000:13000; do
    aws ssm start-session --region $R --target $id --document-name AWS-StartPortForwardingSession \
      --parameters "portNumber=${pair%:*},localPortNumber=${pair#*:}" & PIDS+=($!)
  done
  sleep 5
  cat <<MSG

관리자 PC의 새 터미널에서:
  ssh -L 19090:127.0.0.1:19090 -L 19093:127.0.0.1:19093 -L 13000:127.0.0.1:13000 user1@<관리 서버 IP>
브라우저:
  Prometheus 알림   http://localhost:19090/alerts
  Alertmanager      http://localhost:19093
  Grafana           http://localhost:13000
종료하려면 이 창에서 Ctrl+C
MSG
  wait
  ;;
*) die "사용법: bash $0 check | test <서버이름> | ui [a|c]" ;;
esac
