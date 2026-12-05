#!/bin/bash
# 서버가 처음 부팅할 때 Telegraf를 설치하고 켭니다 (Amazon Linux 2023). cloud-init(user_data)이 한 번 실행합니다.
# NAT 경로가 늦게 열려도 되도록 재시도하고, 기록은 /var/log/albatross-telegraf.log 에 남깁니다.
set -u
exec >>/var/log/albatross-telegraf.log 2>&1
FPR=24C975CBA61A024EE1B631787C3D57159FC2F927
KEYURL=https://repos.influxdata.com/influxdata-archive.key

echo "[$(date -u +%FT%TZ)] telegraf 설치 시작"

add_repo() {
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

install_telegraf() {
  command -v telegraf >/dev/null && return 0
  add_repo || return $?
  dnf install -y telegraf || return 1
}

for i in $(seq 1 30); do
  install_telegraf; rc=$?
  [ "$rc" -eq 0 ] && break
  [ "$rc" -eq 2 ] && { echo "설치를 포기합니다(보안 검사 실패)"; exit 2; }
  echo "시도 $i 실패, 20초 뒤 다시 시도합니다"; sleep 20
done
command -v telegraf >/dev/null || { echo "telegraf 설치 실패"; exit 1; }

install -m 0640 -o root -g telegraf /opt/albatross/telegraf.conf /etc/telegraf/telegraf.conf
mkdir -p /etc/telegraf/telegraf.d
systemctl enable telegraf
systemctl restart telegraf
sleep 3
systemctl is-active telegraf && echo "[$(date -u +%FT%TZ)] telegraf 실행 중 (:9273)"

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
systemctl enable --now albatross-telegraf-sync.timer
echo "[$(date -u +%FT%TZ)] 서비스 지표 자동 켜기 등록 완료"
