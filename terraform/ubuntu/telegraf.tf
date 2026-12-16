# 서비스 및 모니터링 EC2에 첫 부팅 시 Telegraf를 설치합니다.
# Prometheus는 :9273에서 지표를 수집합니다. 서비스 로그는 HA 구성에서 witness AZ의 Loki로 보냅니다.
locals {
  ubuntu_apt_https_commands = [["sed", "-i", "/^URIs:/s|http://|https://|g", "/etc/apt/sources.list.d/ubuntu.sources"]]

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
  telegraf_journal_units = {
    web        = []
    api        = ["fastapi.service"]
    db         = ["patroni.service", "postgresql.service"]
    db_standby = ["patroni.service"]
    db_restore = ["postgresql.service"]
  }

  workload_loki_ips = {
    for zone in keys(local.zones) : zone => local.monitoring_ips[local.target_enabled ? local.monitoring_zone : zone]
    if length(local.monitoring_ips) > 0
  }
  workload_user_data = {
    for name, node in local.instances : name => base64gzip("#cloud-config\n${yamlencode({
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
        ], contains(keys(local.workload_loki_ips), node.zone) ? [{
          path = "/opt/albatross/telegraf-loki.conf"
          content = templatefile("${path.module}/telegraf/loki.conf.tftpl", {
            role          = node.role
            az            = local.zones[node.zone].availability_zone
            project       = var.project
            host          = name
            journal_units = local.telegraf_journal_units[node.role]
            loki_domain   = "http://${local.workload_loki_ips[node.zone]}:3100"
          })
          permissions = "0644"
      }] : [])
      runcmd = local.telegraf_start
    })}") if local.enable_nat
  }
}
