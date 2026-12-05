# [Telegraf] Web·API·DB·etcd witness 서버가 부팅할 때 Telegraf를 설치하고 :9273에 지표를 엽니다.
# 설치는 서비스 배포(Ansible) 전에 끝나므로 Nginx·API·DB를 올리기 전부터 서버 상태를 볼 수 있습니다.
# 서비스별 수집 템플릿(telegraf/templates/*.conf)도 서버에 미리 넣어 두고, 서비스가 올라와 조건이 맞으면
# 1분 안에 자동으로 켭니다(검사 후 적용). Ansible 은 지표를 정하지 않고 서비스만 설치합니다.
# 모니터링 서버의 Prometheus는 복구 프로그램(/targets)이 알려 주는 목록(Role 태그 기준)으로 가져갑니다.
locals {
  telegraf_templates = { for f in fileset("${path.module}/telegraf/templates", "*.conf") : f => file("${path.module}/telegraf/templates/${f}") }

  node_user_data = join("\n", ["#cloud-config", yamlencode({
    write_files = concat(
      [
        { path = "/opt/albatross/telegraf.conf", content = file("${path.module}/telegraf/telegraf.conf"), permissions = "0644" },
        { path = "/opt/albatross/telegraf-setup.sh", content = file("${path.module}/telegraf/setup.sh"), permissions = "0755" },
        { path = "/opt/albatross/telegraf-sync.sh", content = file("${path.module}/telegraf/sync.sh"), permissions = "0755" },
      ],
      [for name, body in local.telegraf_templates : { path = "/opt/albatross/telegraf-templates/${name}", content = body, permissions = "0644" }]
    )
    runcmd = [["bash", "/opt/albatross/telegraf-setup.sh"]]
  })])
}
