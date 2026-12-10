# [Ubuntu 전용] cloud-init runcmd 맨 앞에서 Ubuntu APT 저장소 주소를 http에서 https로 바꿉니다.
# 프라이빗 EC2의 외부 연결은 보안 그룹에서 TCP 443만 열려 있는데 Ubuntu 기본 미러는 http(80)라서입니다.
# 리전 미러(<리전>.ec2.archive.ubuntu.com) 주소는 그대로 두고 프로토콜만 바꿉니다.
# Telegraf 설치 스크립트(telegraf/setup.sh)는 dnf 대신 apt와 InfluxData 서명 키링을 씁니다.
#
# 서비스 EC2와 etcd 감시 노드에 Telegraf를 설치합니다.
# Prometheus는 :9273에서 지표를 수집합니다. 서비스 로그는 같은 AZ의 Loki로 보냅니다.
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
  # [Ubuntu 전용] APT 저장소 HTTPS 전환(위 설명 참고). runcmd는 write_files 다음에 순서대로 실행됩니다.
  ubuntu_apt_https_commands = [["sed", "-i", "/^URIs:/s|http://|https://|g", "/etc/apt/sources.list.d/ubuntu.sources"]]
  telegraf_journal_units = {
    web        = []
    api        = ["fastapi.service"]
    db         = ["patroni.service", "postgresql.service"]
    db_standby = ["patroni.service"]
    db_restore = ["postgresql.service"]
  }

  node_user_data = "#cloud-config\n${yamlencode({
    write_files = local.telegraf_boot_files
    runcmd      = concat(local.ubuntu_apt_https_commands, local.telegraf_start)
  })}"

  workload_user_data = {
    for name, node in var.instances : name => "#cloud-config\n${yamlencode({
      write_files = concat(local.telegraf_boot_files, [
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
        ], contains(keys(local.monitoring_ips), node.zone) ? [{
          path = "/opt/albatross/telegraf-loki.conf"
          content = templatefile("${path.module}/telegraf/loki.conf.tftpl", {
            role          = node.role
            az            = var.zones[node.zone].availability_zone
            project       = var.project
            host          = name
            journal_units = local.telegraf_journal_units[node.role]
            loki_domain   = "http://${local.monitoring_ips[node.zone]}:3100"
          })
          permissions = "0644"
      }] : [])
      runcmd = concat(local.ubuntu_apt_https_commands, local.telegraf_start)
    })}"
  }
}
