# CPU·메모리 사용률 Telegram 알림(alert_kind=resource)을 확인합니다. 서버에 실제로 들어가는 설정 사본(주석 뺀 것)을 읽습니다.
#  - albatross-notify 그룹에 규칙 2개(uid)가 있고, 기준 65 초과·지속 10s인지
#  - telegram.yml 의 resource 전용 길이 서버 다운 길보다 앞에 있고, 서버(name)마다 따로 묶는지
#  - 서버 다운 경로(Telegram_Alert)는 그대로 해결됨 메시지를 끄고, Telegram_Resource 만 정상화 알림을 보내는지
#  - 모니터링 user data가 한도(base64 21800자) 안에 드는지
mock_provider "aws" {
  mock_data "aws_caller_identity" {
    defaults = { account_id = "123456789012" }
  }

  mock_data "aws_partition" {
    defaults = { partition = "aws" }
  }

  mock_data "aws_ami" {
    defaults = { id = "ami-0123456789abcdef0" }
  }
}

mock_provider "http" {}
mock_provider "tls" {}

override_resource {
  target          = aws_ebs_volume.monitoring
  override_during = plan
  values          = { id = "vol-0123456789abcdef0" }
}

variables {
  # 테스트용 공개 키입니다.
  ssh_public_key = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIFixtureFixtureFixtureFixtureFixtureFixtu fixture"
}

run "resource_alerts_go_to_telegram_per_server" {
  command = plan

  assert {
    condition = (
      toset([for r in [for g in yamldecode(local.monitoring_files["b"]["/etc/albatross-mon/grafana/provisioning/alerting/alert-rules.yml"]).groups : g.rules if g.name == "albatross-notify"][0] : r.uid if try(r.labels.alert_kind, "") == "resource"]) ==
      toset(["albatross-notify-high-cpu", "albatross-notify-high-memory"]) &&
      length([for g in yamldecode(local.monitoring_files["b"]["/etc/albatross-mon/grafana/provisioning/alerting/alert-rules.yml"]).groups : g.rules if g.name == "albatross-notify"][0]) == 7
    )
    error_message = "albatross-notify 그룹에는 기존 5개 + 자원 규칙 2개(albatross-notify-high-cpu, -high-memory)가 있어야 합니다."
  }

  assert {
    condition = alltrue([
      for r in [for g in yamldecode(local.monitoring_files["b"]["/etc/albatross-mon/grafana/provisioning/alerting/alert-rules.yml"]).groups : g.rules if g.name == "albatross-notify"][0] : (
        r.for == "10s" &&
        r.labels.notify == "telegram" && r.labels.severity == "warning" &&
        r.data[2].model.conditions[0].evaluator.type == "gt" &&
        r.data[2].model.conditions[0].evaluator.params == [65] &&
        strcontains(r.annotations.summary, ".Labels.name") &&
        strcontains(r.annotations.resolved, "정상화")
      ) if try(r.labels.alert_kind, "") == "resource"
    ])
    error_message = "자원 규칙은 기준 65 초과(gt), for 10s, notify=telegram, severity=warning 이고 서버 이름과 정상화 문구가 있어야 합니다."
  }

  assert {
    condition = (
      [for r in [for g in yamldecode(local.monitoring_files["b"]["/etc/albatross-mon/grafana/provisioning/alerting/alert-rules.yml"]).groups : g.rules if g.name == "albatross-notify"][0] : r.data[0].model.expr if r.uid == "albatross-notify-high-cpu"] == ["100 - cpu_usage_idle{cpu=\"cpu-total\"}"] &&
      [for r in [for g in yamldecode(local.monitoring_files["b"]["/etc/albatross-mon/grafana/provisioning/alerting/alert-rules.yml"]).groups : g.rules if g.name == "albatross-notify"][0] : r.data[0].model.expr if r.uid == "albatross-notify-high-memory"] == ["mem_used_percent"]
    )
    error_message = "CPU 규칙은 100 - cpu_usage_idle{cpu=\"cpu-total\"}, 메모리 규칙은 mem_used_percent 를 봐야 합니다."
  }

  assert {
    condition = (
      yamldecode(local.monitoring_files["b"]["/opt/albatross/telegram.yml"]).policies[0].routes[0].receiver == "Telegram_Resource" &&
      contains(yamldecode(local.monitoring_files["b"]["/opt/albatross/telegram.yml"]).policies[0].routes[0].group_by, "name") &&
      contains(yamldecode(local.monitoring_files["b"]["/opt/albatross/telegram.yml"]).policies[0].routes[0].object_matchers, ["alert_kind", "=", "resource"]) &&
      yamldecode(local.monitoring_files["b"]["/opt/albatross/telegram.yml"]).policies[0].routes[0].group_wait == "5s" &&
      yamldecode(local.monitoring_files["b"]["/opt/albatross/telegram.yml"]).policies[0].routes[0].group_interval == "30s" &&
      yamldecode(local.monitoring_files["b"]["/opt/albatross/telegram.yml"]).policies[0].routes[0].repeat_interval == "30m"
    )
    error_message = "resource 전용 길은 서버 다운 길보다 앞에 있고, group_by에 name, 5s/30s/30m 이어야 합니다."
  }

  assert {
    condition = (
      yamldecode(local.monitoring_files["b"]["/opt/albatross/telegram.yml"]).policies[0].routes[1].receiver == "Telegram_Alert" &&
      yamldecode(local.monitoring_files["b"]["/opt/albatross/telegram.yml"]).policies[0].routes[1].group_by == ["alertname"] &&
      yamldecode(local.monitoring_files["b"]["/opt/albatross/telegram.yml"]).policies[0].routes[1].group_wait == "15s" &&
      yamldecode(local.monitoring_files["b"]["/opt/albatross/telegram.yml"]).policies[0].routes[1].repeat_interval == "12h" &&
      [for c in yamldecode(local.monitoring_files["b"]["/opt/albatross/telegram.yml"]).contactPoints : c.receivers[0].disableResolveMessage if c.name == "Telegram_Alert"] == [true] &&
      [for c in yamldecode(local.monitoring_files["b"]["/opt/albatross/telegram.yml"]).contactPoints : c.receivers[0].disableResolveMessage if c.name == "Telegram_Resource"] == [false]
    )
    error_message = "서버 다운 길(Telegram_Alert)은 그대로(alertname, 15s, 12h, 해결됨 끔)이고 Telegram_Resource 만 정상화 알림을 보내야 합니다."
  }

  assert {
    condition     = alltrue([for zone, data in local.monitoring_user_data : length(data) <= 21800])
    error_message = "모니터링 user data가 EC2 한도를 넘습니다. monitoring/ 파일을 줄이세요."
  }
}
