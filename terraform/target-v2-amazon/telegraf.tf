# ============================================================
# [읽는 순서 10/19] telegraf.tf
# 이전 파일: ssm.tf  →  다음 파일: target-database.tf
# 이 파일이 AWS에 만드는 것: AWS에 만드는 물건은 없습니다(locals만 있음).
#   서버가 처음 켜질 때 실행할 "첫 부팅 설정(user_data)" 글자를 만듭니다.
#   - local.workload_user_data: web·api·db 서버 6대 각각의 설정 → 7 services.tf 의 aws_instance.node 가 씀
#   - local.node_user_data:     etcd 투표 서버의 설정 → 11 target-database.tf 의 aws_instance.etcd_witness 가 씀
# 알아야 할 것:
#   - user_data, base64gzip ← 7 services.tf 에서 설명
#   - cloud-init = 서버가 첫 부팅 때 user_data를 읽어 "파일 쓰기 → 명령 실행"을 해 주는 프로그램.
#     첫 줄이 #cloud-config 이면 그 아래 YAML을 설정으로 읽습니다.
#       timezone    = 서버 시간대
#       write_files = 서버에 쓸 파일 목록(path 경로, content 내용, permissions 권한)
#       runcmd      = 파일을 다 쓴 뒤 실행할 명령 목록
#   - Telegraf = 서버의 지표(CPU·메모리 등)와 로그를 모아 내보내는 수집 프로그램.
#     지표는 서버의 9273 포트에 열어 두고 모니터링 서버의 Prometheus가 가져가며, 로그는 모니터링 서버의 Loki(3100)로 보냅니다.
#   - 이 파일이 불러오는 파일(telegraf/, boot/ 폴더)은 수정하지 않고, 아래에서 무엇인지 설명만 합니다.
#   - local.monitoring_ips({ b = "10.40.32.10" }) ← 3 target-variables.tf
# ============================================================

# 서비스 EC2와 etcd 감시 노드에 Telegraf를 설치합니다.
# Prometheus는 :9273에서 지표를 수집합니다. 서비스 로그는 AZ와 상관없이 모니터링 서버(b) 한 대의 Loki로 보냅니다.
locals {
  # telegraf/templates 폴더의 *.conf 파일 8개를 "파일 이름 → 내용" 사전으로 읽어 둡니다.
  #   fileset(폴더, "*.conf") = 폴더에서 이름이 맞는 파일 찾기(파이썬 glob, 결과는 이름 모음)
  #   file(경로)              = 파일 내용 읽기 (← 4 auto-defaults.tf 에서 설명)
  # 결과: { "api-health.conf" = "...", "db-patroni.conf" = "...", "db-postgresql.conf" = "...",
  #         "db-postgresql-extra.conf" = "...", "db-process.conf" = "...", "etcd.conf" = "...",
  #         "web-nginx-health.conf" = "...", "web-nginx-status.conf" = "..." }
  # 각 템플릿 첫 줄에 "# ENABLE-WHEN: 조건"이 있어서, 서버에서 telegraf/sync.sh 가 1분마다 조건을 확인해 맞는 것만 켭니다.
  #   예) web-nginx-health.conf 는 http://127.0.0.1/healthz 가 응답하면(= Nginx가 올라오면) 켜짐
  #   그래서 모든 서버에 8개를 다 넣어 두어도 자기 역할에 맞는 것만 동작합니다.
  telegraf_templates = { for f in fileset("${path.module}/telegraf/templates", "*.conf") : f => file("${path.module}/telegraf/templates/${f}") }
  # 모든 서버(web·api·db·etcd)에 공통으로 쓸 파일 목록 = 고정 파일 3개 + 템플릿 8개 = 11개
  #   concat(목록1, 목록2) ← 5 network.tf 에서 설명
  #   permissions: "0644" = 읽기용 파일, "0755" = 실행할 수 있는 스크립트
  #   고정 파일 3개(서버 안 경로 ← 저장소 파일):
  #     /opt/albatross/telegraf.conf      ← telegraf/telegraf.conf  Telegraf 기본 설정(15초마다 수집, 9273에 지표 공개)
  #     /opt/albatross/telegraf-setup.sh  ← telegraf/setup.sh       첫 부팅에 Telegraf 설치(기록: /var/log/albatross-telegraf.log)
  #     /opt/albatross/telegraf-sync.sh   ← telegraf/sync.sh        1분마다 템플릿 조건 확인(setup.sh가 타이머로 등록)
  #   템플릿 8개는 /opt/albatross/telegraf-templates/<파일 이름> 에 씁니다.
  telegraf_boot_files = concat(
    [
      { path = "/opt/albatross/telegraf.conf", content = file("${path.module}/telegraf/telegraf.conf"), permissions = "0644" },
      { path = "/opt/albatross/telegraf-setup.sh", content = file("${path.module}/telegraf/setup.sh"), permissions = "0755" },
      { path = "/opt/albatross/telegraf-sync.sh", content = file("${path.module}/telegraf/sync.sh"), permissions = "0755" },
    ],
    [for name, body in local.telegraf_templates : { path = "/opt/albatross/telegraf-templates/${name}", content = body, permissions = "0644" }]
  )
  telegraf_start = [["bash", "/opt/albatross/telegraf-setup.sh"]] # runcmd에 넣을 명령: Telegraf 설치 스크립트 실행
  # 인스턴스 프로파일 자격 증명이 IMDS에 나오면 SSM Agent를 한 번 재시작합니다(boot/ssm-ready.sh).
  # 별도 systemd 단위로 띄워 Telegraf 설치를 늦추지 않습니다. 모니터링 서버는 user data를 바꾸면 교체되므로 넣지 않습니다.
  # 쉽게 말해: 서버와 사원증(IAM, 7 services.tf)을 동시에 만들면 SSM Agent가 사원증보다 먼저 깨어나 등록에 실패하고
  #   한동안 Offline으로 남습니다. boot/ssm-ready.sh 는 사원증이 보일 때까지(10초 간격, 최대 600초) 기다렸다가
  #   SSM Agent를 한 번 다시 켜서 사람이 재부팅하지 않아도 등록되게 합니다.
  #   systemd-run --unit=albatross-ssm-ready = 이 스크립트를 따로 떨어진 작업으로 띄움(기다리는 동안 다음 명령이 막히지 않음)
  ssm_ready_file  = { path = "/opt/albatross/ssm-ready.sh", content = file("${path.module}/boot/ssm-ready.sh"), permissions = "0755" }
  ssm_ready_start = [["systemd-run", "--unit=albatross-ssm-ready", "--collect", "/bin/bash", "/opt/albatross/ssm-ready.sh"]]
  # runcmd 전체 순서: ① ssm-ready 따로 띄우기 → ② Telegraf 설치
  #   → [["systemd-run", ..., "/opt/albatross/ssm-ready.sh"], ["bash", "/opt/albatross/telegraf-setup.sh"]]
  boot_start = concat(local.ssm_ready_start, local.telegraf_start)
  # 역할마다 Loki로 보낼 서비스 로그(systemd 서비스 이름 목록). 아래 loki.conf 템플릿에 들어갑니다.
  telegraf_journal_units = {
    web        = []                                        # 웹은 서비스 로그 대신 Nginx 로그 파일(access·error)을 읽음
    api        = ["fastapi.service"]                       # API 프로그램 로그
    db         = ["patroni.service", "postgresql.service"] # 운영 DB: Patroni와 PostgreSQL 로그
    db_standby = ["patroni.service"]                       # 대기 DB: Patroni 로그
    db_restore = ["postgresql.service"]                    # 복구 DB: PostgreSQL 로그
  }

  # etcd 투표 서버의 첫 부팅 설정(1개). 아래 블록은 문자열 안이라 안쪽에 주석을 달지 않고 여기서 설명합니다.
  #   "#cloud-config\n${yamlencode({...})}" = 첫 줄 "#cloud-config" + 줄바꿈 + 아래 사전을 YAML로 바꾼 글자
  #   yamlencode(값) = HCL 값을 YAML 글자로 바꿈. 파이썬 yaml.dump(값)
  #   timezone    = "Asia/Seoul"                          → 서버 시간을 한국 시간으로
  #   write_files = 공통 파일 11개 + ssm-ready.sh 1개 = 12개
  #   runcmd      = local.boot_start                      → ssm-ready 띄우기, Telegraf 설치
  node_user_data = "#cloud-config\n${yamlencode({
    timezone    = "Asia/Seoul"
    write_files = concat(local.telegraf_boot_files, [local.ssm_ready_file])
    runcmd      = local.boot_start
  })}"

  # web·api·db 서버마다(기본 6대) 첫 부팅 설정. 서버 이름 → 설정 글자 사전입니다.
  # 아래 블록 안(문자열·templatefile 인자)에는 주석을 달지 않으므로 여기서 한 줄씩 설명합니다.
  #   for name, node in var.instances : name => "..."   → { "web-a" = "...", "api-a" = "...", ... } (6개)
  #   timezone = "Asia/Seoul"
  #   write_files = concat(
  #     공통 11개, ssm-ready.sh 1개,
  #     /opt/albatross/telegraf-service-health.sh   (0755) ← telegraf/service-health.sh
  #         서비스가 살아 있는지(예: web은 http://127.0.0.1/healthz 가 200인지) 확인해 0/1로 알려 주는 스크립트
  #     /opt/albatross/telegraf-service-health.conf (0644) ← templatefile("telegraf/service-health.conf.tftpl", { role = node.role })
  #         Telegraf가 위 스크립트를 역할 이름과 함께 실행하게 하는 설정
  #     (모니터링 서버가 있을 때만) /opt/albatross/telegraf-loki.conf (0644) ← templatefile("telegraf/loki.conf.tftpl", {...})
  #         로그를 Loki로 보내는 설정. 템플릿에 넣는 값:
  #           role          = 서버 역할                    예) "web"
  #           az            = 서버의 AZ 이름               예) var.zones["a"].availability_zone → "ap-northeast-2a"
  #           project       = var.project                  예) "albatross-amazon"
  #           host          = 서버 이름                    예) "web-a"
  #           journal_units = 위 telegraf_journal_units[역할] 예) web → [], api → ["fastapi.service"]
  #           loki_domain   = "http://<모니터링 IP>:3100"   → "http://10.40.32.10:3100"
  #     )
  #   runcmd = local.boot_start
  # 처음 나오는 함수:
  #   templatefile(템플릿 파일, {변수}) = 템플릿 파일의 ${변수} 자리에 값을 채운 글자. 파이썬 string.Template(...).substitute(...)
  #   one(목록) = 원소가 딱 1개면 그 값, 0개면 null, 2개 이상이면 오류
  #     one(values(local.monitoring_ips)) → one(["10.40.32.10"]) → "10.40.32.10"
  #   length(local.monitoring_ips) > 0 ? [loki 설정] : [] → 모니터링 서버가 있으면 loki 파일을 넣고, 없으면 빈 목록
  # 결과 파일 수(기본값): 11 + 1 + 2 + 1 = 서버마다 15개
  workload_user_data = {
    for name, node in var.instances : name => "#cloud-config\n${yamlencode({
      timezone = "Asia/Seoul"
      write_files = concat(local.telegraf_boot_files, [local.ssm_ready_file], [
        {
          path        = "/opt/albatross/telegraf-service-health.sh"
          content     = file("${path.module}/telegraf/service-health.sh")
          permissions = "0755"
        },
        {
          path        = "/opt/albatross/telegraf-service-health.conf"
          content     = templatefile("${path.module}/telegraf/service-health.conf.tftpl", { role = node.role })
          permissions = "0644"
        },
        ], length(local.monitoring_ips) > 0 ? [{
          path = "/opt/albatross/telegraf-loki.conf"
          content = templatefile("${path.module}/telegraf/loki.conf.tftpl", {
            role          = node.role
            az            = var.zones[node.zone].availability_zone
            project       = var.project
            host          = name
            journal_units = local.telegraf_journal_units[node.role]
            loki_domain   = "http://${one(values(local.monitoring_ips))}:3100"
          })
          permissions = "0644"
      }] : [])
      runcmd = local.boot_start
    })}"
  }
}
# 참고: telegraf/apply.sh 는 Terraform이 읽지 않습니다. .tf 파일에 Telegraf 부팅 설치 줄(user_data 등)을 넣어 주는
#   패치 스크립트로(여러 번 실행해도 이미 적용된 곳은 건너뜀), 사람이 저장소 맨 위 폴더에서 직접 실행할 때만 씁니다.
