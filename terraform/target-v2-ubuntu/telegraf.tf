# 서비스 EC2와 etcd 감시 노드에 Telegraf를 설치합니다.
# Prometheus는 :9273에서 지표를 수집합니다. 서비스 로그는 AZ와 상관없이 모니터링 서버(b) 한 대의 Loki로 보냅니다.
locals {
  telegraf_templates = { for f in fileset("${path.module}/telegraf/templates", "*.conf") : f => file("${path.module}/telegraf/templates/${f}") }
  telegraf_boot_files = concat(
    [
      { path = "/opt/albatross/telegraf.conf", content = file("${path.module}/telegraf/telegraf.conf"), permissions = "0644" },
      { path = "/opt/albatross/telegraf-setup.sh", content = file("${path.module}/telegraf/setup.sh"), permissions = "0755" },
      { path = "/opt/albatross/telegraf-sync.sh", content = file("${path.module}/telegraf/sync.sh"), permissions = "0755" },
    ],
    [for name, body in local.telegraf_templates : { path = "/opt/albatross/telegraf-templates/${name}", content = body, permissions = "0644" }]
  )
  telegraf_start = [["bash", "/opt/albatross/telegraf-setup.sh"]]
  # 인스턴스 프로파일 자격 증명이 IMDS에 나오면 SSM Agent를 한 번 재시작합니다(boot/ssm-ready.sh).
  # 별도 systemd 단위로 띄워 Telegraf 설치를 늦추지 않습니다. 모니터링 서버는 user data를 바꾸면 교체되므로 넣지 않습니다.
  ssm_ready_file  = { path = "/opt/albatross/ssm-ready.sh", content = file("${path.module}/boot/ssm-ready.sh"), permissions = "0755" }
  ssm_ready_start = [["systemd-run", "--unit=albatross-ssm-ready", "--collect", "/bin/bash", "/opt/albatross/ssm-ready.sh"]]
  boot_start      = concat(local.ssm_ready_start, local.telegraf_start)
  # 모니터링 서버에서 모니터링 패키지를 설치하기 전에 APT 미러를 HTTPS로 전환합니다.
  ubuntu_apt_https_commands = [["sed", "-i", "/^URIs:/s|http://|https://|g", "/etc/apt/sources.list.d/ubuntu.sources"]]
  telegraf_journal_units = {
    web        = []
    api        = ["fastapi.service"]
    db         = ["patroni.service", "postgresql.service"]
    db_standby = ["patroni.service"]
    db_restore = ["postgresql.service"]
  }

  node_user_data = "#cloud-config\n${yamlencode({
    timezone    = "Asia/Seoul"
    write_files = concat(local.telegraf_boot_files, [local.ssm_ready_file])
    runcmd      = local.boot_start
  })}"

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
