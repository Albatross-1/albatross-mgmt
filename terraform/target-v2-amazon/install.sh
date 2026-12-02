#!/usr/bin/env bash
# 사용법: bash install.sh   (설정 파일과 자체 서명 인증서만 만듭니다. AWS 자원은 만들지 않음)
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
die() { echo "[중단] $*"; exit 1; }
SRC="${1:-../target-amazon/terraform.tfvars}"
command -v openssl >/dev/null || die "openssl이 없어요"

if [ -f terraform.tfvars ]; then
  echo "[유지] terraform.tfvars가 이미 있어요"
else
  [ -f "$SRC" ] || die "$SRC 가 없어요. 기존 tfvars 경로를 지정하세요: bash install.sh 경로"
  grep -q '^target_architecture[[:space:]]*=[[:space:]]*{' "$SRC" || die "$SRC 에 target_architecture 설정이 없어요"
  umask 077
  { sed -e '/^[[:space:]]*monitoring_zone[[:space:]]*=/d' \
        -e '/^[[:space:]]*monitoring_cidrs\{0,1\}[[:space:]]*=/d' \
        -e '/^[[:space:]]*monitoring_witness_cidr[[:space:]]*=/d' \
        -e '/^[[:space:]]*lab_certificate_directory[[:space:]]*=/d' \
        -e '/^[[:space:]]*alb_certificate_arn[[:space:]]*=/d' \
        -e '/^target_architecture[[:space:]]*=[[:space:]]*{/a\  monitoring_cidrs          = { a = "10.40.30.0/24", c = "10.40.31.0/24" }' "$SRC"
    printf '\n# 도메인이 없어 자체 서명 인증서로 HTTPS 443을 사용합니다.\nlab_certificate_directory = "certs"\n'
  } > terraform.tfvars
  echo "[완료] terraform.tfvars"
fi

if [ -f certs/alb.crt ]; then
  echo "[유지] 인증서가 이미 있어요"
else
  umask 077
  mkdir -p certs
  CA="$HOME/.albatross-lab-ca"; mkdir -p "$CA"   # CA 개인키는 구성 폴더 밖에 보관
  openssl req -x509 -newkey rsa:2048 -nodes -days 825 -subj "/CN=Albatross Lab CA" \
    -keyout "$CA/ca.key" -out certs/alb-ca.crt 2>/dev/null || die "CA 생성 실패"
  openssl req -newkey rsa:2048 -nodes -subj "/CN=albatross.lab" \
    -keyout certs/alb.key -out "$CA/alb.csr" 2>/dev/null || die "인증서 요청 생성 실패"
  printf '%s\n' 'subjectAltName=DNS:*.ap-northeast-2.elb.amazonaws.com,DNS:albatross.lab' \
    'basicConstraints=CA:FALSE' 'keyUsage=critical,digitalSignature,keyEncipherment' \
    'extendedKeyUsage=serverAuth' > "$CA/alb.ext"
  openssl x509 -req -sha256 -days 825 -in "$CA/alb.csr" -CA certs/alb-ca.crt -CAkey "$CA/ca.key" \
    -set_serial "0x$(openssl rand -hex 16)" -extfile "$CA/alb.ext" -out certs/alb.crt 2>/dev/null || die "인증서 서명 실패"
  echo "[완료] certs/ 인증서"
fi
openssl verify -CAfile certs/alb-ca.crt certs/alb.crt
grep -nE '^(project|edge_ipv4_cidrs|lab_certificate_directory)|monitoring_cidrs|db_standby' terraform.tfvars
