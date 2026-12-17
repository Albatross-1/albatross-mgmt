#!/bin/bash
# 첫 부팅에서 인스턴스 프로파일 자격 증명이 IMDS에 나올 때까지 기다렸다가 SSM Agent를 한 번 재시작합니다.
# Terraform이 IAM 역할과 EC2를 함께 만들면 Agent가 자격 증명 없이 먼저 떠서 첫 등록에 실패하고,
# 재시도 간격이 길어져 한동안 Offline으로 남습니다. 사람이 재부팅하지 않아도 등록되게 하려는 스크립트입니다.
# 자격 증명 값은 변수에만 담고 출력하지 않습니다. 기록은 /var/log/albatross-ssm-ready.log 와 journal에 남깁니다.
set -u
LOG=/var/log/albatross-ssm-ready.log
IMDS=http://169.254.169.254/latest
INTERVAL=10
LIMIT=600

log() {
  printf '%s %s\n' "$(date '+%F %T %z')" "$1" >>"$LOG"
  logger -t albatross-ssm-ready -- "$1" 2>/dev/null || true
}

imds() {
  local token
  token=$(curl -fsS -m 3 -X PUT "$IMDS/api/token" -H 'X-aws-ec2-metadata-token-ttl-seconds: 60' 2>/dev/null) || return 1
  curl -fsS -m 3 -H "X-aws-ec2-metadata-token: $token" "$IMDS/$1" 2>/dev/null
}

start=$(date +%s)
reason="IMDS 응답 없음"
while :; do
  waited=$(($(date +%s) - start))
  role=$(imds meta-data/iam/security-credentials/ | head -n 1)
  if [ -z "$role" ]; then
    reason="인스턴스 프로파일 역할 이름 없음"
  else
    # 응답 본문에 자격 증명이 있으므로 Code 값만 확인하고 버립니다.
    if imds "meta-data/iam/security-credentials/$role" | grep -Eq '"Code"[[:space:]]*:[[:space:]]*"Success"'; then
      break
    fi
    reason="역할 $role 자격 증명 준비 안 됨"
  fi
  if [ "$waited" -ge "$LIMIT" ]; then
    log "실패: ${waited}초 대기 후 중단, SSM Agent 재시작 안 함 (마지막 상태: $reason)"
    exit 0
  fi
  sleep "$INTERVAL"
done

unit=amazon-ssm-agent.service
if systemctl list-unit-files snap.amazon-ssm-agent.amazon-ssm-agent.service 2>/dev/null | grep -q '^snap\.amazon-ssm-agent'; then
  unit=snap.amazon-ssm-agent.amazon-ssm-agent.service
fi
if systemctl restart "$unit"; then
  log "성공: 역할 $role 자격 증명 확인까지 ${waited}초, $unit 재시작"
else
  log "자격 증명은 ${waited}초에 확인했으나 $unit 재시작 실패"
fi
exit 0
