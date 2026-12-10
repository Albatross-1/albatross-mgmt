#!/bin/bash
# 첫 부팅에 Telegraf를 설치합니다. --configure-only는 이미 설치한 Telegraf의 설정만 적용합니다.
# NAT 경로가 늦게 열려도 되도록 재시도하고, 기록은 /var/log/albatross-telegraf.log 에 남깁니다.
set -u
exec >>/var/log/albatross-telegraf.log 2>&1
FPR=24C975CBA61A024EE1B631787C3D57159FC2F927
KEYURL=https://repos.influxdata.com/influxdata-archive.key

os_release=/etc/os-release
[ -r "$os_release" ] || os_release=/usr/lib/os-release
if [ ! -r "$os_release" ]; then
  echo "Telegraf 설치에 필요한 OS 정보를 읽을 수 없습니다."
  exit 1
fi
. "$os_release"
case "${ID:-}" in
  amzn)
    package_manager=dnf
    install_package=install_telegraf_dnf
    ;;
  ubuntu)
    package_manager=apt-get
    install_package=install_telegraf_apt
    ;;
  *)
    echo "Telegraf 설치를 지원하지 않는 OS입니다 (${ID:-unknown})."
    exit 1
    ;;
esac

echo "[$(date -u +%FT%TZ)] Telegraf 설치 및 설정 시작 (${PRETTY_NAME:-$ID}, $package_manager)"

add_influxdata_dnf_repo() {
  if command -v gpg >/dev/null; then
    tmp=$(mktemp) || return 1
    curl --fail --silent --show-error --location --max-time 30 -o "$tmp" "$KEYURL" || { rm -f "$tmp"; return 1; }
    if ! gpg --show-keys --with-fingerprint --with-colons "$tmp" 2>/dev/null | grep -q "^fpr::*${FPR}:\$"; then
      echo "키 지문이 달라 중단합니다"; rm -f "$tmp"; return 2
    fi
    rm -f "$tmp"
  else
    echo "gpg가 없어 키 지문 확인은 건너뜁니다 (HTTPS + 패키지 서명 검사는 켜 둡니다)"
  fi
  cat >/etc/yum.repos.d/influxdata.repo <<'REPO'
[influxdata]
name = InfluxData Repository - Stable
baseurl = https://repos.influxdata.com/stable/$basearch/main
enabled = 1
gpgcheck = 1
gpgkey = https://repos.influxdata.com/influxdata-archive.key
REPO
}

install_telegraf_dnf() {
  add_influxdata_dnf_repo || return $?
  dnf install -y telegraf || return 1
}

install_telegraf_apt() (
  export DEBIAN_FRONTEND=noninteractive
  # Ubuntu EC2의 사설 서브넷에서는 TCP 443으로 패키지 미러에 연결합니다.
  ubuntu_sources=/etc/apt/sources.list.d/ubuntu.sources
  if [ -f "$ubuntu_sources" ] && grep -q '^URIs:.*http://' "$ubuntu_sources"; then
    sed -i '/^URIs:/s|http://|https://|g' "$ubuntu_sources" || exit 1
  fi
  apt-get -o APT::Update::Error-Mode=any update || exit 1
  apt-get install -y ca-certificates curl gnupg || exit 1

  tmp=$(mktemp -d) || exit 1
  trap 'rm -rf "$tmp"' EXIT
  chmod 0700 "$tmp"
  curl --fail --silent --show-error --location --max-time 30 -o "$tmp/influx.key" "$KEYURL" || exit 1
  gpg --homedir "$tmp" --batch --import "$tmp/influx.key" || exit 1
  gpg --homedir "$tmp" --batch --export "$FPR" >"$tmp/influx.gpg" || exit 1
  [ -s "$tmp/influx.gpg" ] || { echo "InfluxData 서명 키 지문을 확인하지 못했습니다."; exit 2; }
  install -D -m 0644 "$tmp/influx.gpg" /etc/apt/keyrings/influxdata.gpg || exit 1
  printf '%s\n' 'deb [signed-by=/etc/apt/keyrings/influxdata.gpg] https://repos.influxdata.com/debian stable main' \
    >/etc/apt/sources.list.d/influxdata.list || exit 1
  apt-get -o APT::Update::Error-Mode=any update || exit 1
  apt-get install -y telegraf
)

if [ "${1:-}" != "--configure-only" ] && ! command -v telegraf >/dev/null; then
  if ! command -v "$package_manager" >/dev/null; then
    echo "Telegraf 설치에 필요한 $package_manager 명령을 찾을 수 없습니다."
    exit 1
  fi
  for attempt in {1..30}; do
    if "$install_package"; then
      break
    else
      rc=$?
    fi
    if [ "$rc" -eq 2 ]; then
      echo "InfluxData 키 검증에 실패해 Telegraf 설치를 중단합니다."
      exit 2
    fi
    if [ "$attempt" -lt 30 ]; then
      echo "설치 시도 $attempt 실패, 20초 뒤 다시 시도합니다."
      sleep 20
    fi
  done
fi
command -v telegraf >/dev/null || { echo "Telegraf 설치 실패"; exit 1; }
set -e

config=/etc/telegraf/telegraf.d
dropins=/etc/systemd/system/telegraf.service.d
loki_env=/etc/albatross/telegraf-loki.env
install -d -m 0750 -o telegraf -g telegraf /var/lib/telegraf/albatross
mkdir -p "$config" "$dropins" /etc/albatross
install -m 0640 -o root -g telegraf /opt/albatross/telegraf.conf /etc/telegraf/telegraf.conf

if [ -f /opt/albatross/telegraf-service-health.conf ]; then
  install -m 0644 /opt/albatross/telegraf-service-health.conf "$config/albatross-service-health.conf"
fi

if [ -f /opt/albatross/telegraf-loki.conf ]; then
  # API가 로그인한 VPC의 EC2 ID로 로그를 찾으므로 IMDSv2에서 서버 자신의 ID를 읽습니다.
  # 메타데이터가 잠시 응답하지 않아도 기본 지표와 서비스 상태는 수집합니다.
  instance_id=
  for attempt in 1 2 3; do
    token=$(curl -fsS --max-time 3 -X PUT -H 'X-aws-ec2-metadata-token-ttl-seconds: 60' \
      http://169.254.169.254/latest/api/token) &&
      instance_id=$(curl -fsS --max-time 3 -H "X-aws-ec2-metadata-token: $token" \
        http://169.254.169.254/latest/meta-data/instance-id)
    [[ "$instance_id" =~ ^i-[a-f0-9]{8,17}$ ]] && break
    sleep 2
  done
  if [[ "$instance_id" =~ ^i-[a-f0-9]{8,17}$ ]]; then
    install -m 0600 /dev/null "$loki_env"
    printf 'ALBATROSS_EC2_INSTANCE_ID=%s\n' "$instance_id" >"$loki_env"
    {
      printf '[Service]\nEnvironmentFile=%s\n' "$loki_env"
      if grep -Fqx '[[inputs.execd]]' /opt/albatross/telegraf-loki.conf; then
        printf 'SupplementaryGroups=systemd-journal\n'
      elif [ "$ID" = ubuntu ]; then
        printf 'SupplementaryGroups=adm\n'
      fi
    } >"$dropins/albatross-loki.conf"
    install -m 0644 /opt/albatross/telegraf-loki.conf "$config/albatross-loki.conf"
  elif [ ! -s "$loki_env" ]; then
    echo "EC2 ID를 읽지 못해 이번에는 Loki 로그 전송을 설정하지 못했습니다."
  fi
fi

# 서비스 지표 자동 켜기: 템플릿은 /opt/albatross/telegraf-templates 에 두고, 1분마다 조건이 맞는 것만 켭니다.
install -m 0755 /opt/albatross/telegraf-sync.sh /usr/local/sbin/albatross-telegraf-sync
mkdir -p /etc/albatross /etc/systemd/system/telegraf.service.d
cat >/etc/systemd/system/telegraf.service.d/albatross-env.conf <<'DROPIN'
[Service]
EnvironmentFile=-/etc/albatross/telegraf-pg.env
DROPIN
cat >/etc/systemd/system/albatross-telegraf-sync.service <<'UNIT'
[Unit]
Description=Albatross Telegraf service-metric auto enable
[Service]
Type=oneshot
ExecStart=/usr/local/sbin/albatross-telegraf-sync
UNIT
cat >/etc/systemd/system/albatross-telegraf-sync.timer <<'UNIT'
[Unit]
Description=Albatross Telegraf service-metric auto enable (every minute)
[Timer]
OnBootSec=2min
OnUnitActiveSec=1min
[Install]
WantedBy=timers.target
UNIT
systemctl daemon-reload
systemctl enable telegraf
systemctl restart telegraf
systemctl is-active --quiet telegraf
echo "[$(date -u +%FT%TZ)] telegraf 실행 중 (:9273)"
systemctl enable --now albatross-telegraf-sync.timer
echo "[$(date -u +%FT%TZ)] 서비스 지표 자동 켜기 등록 완료"
