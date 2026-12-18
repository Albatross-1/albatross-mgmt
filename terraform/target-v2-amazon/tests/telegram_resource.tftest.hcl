# ============================================================
# [읽는 순서 19/19] tests/telegram_resource.tftest.hcl  (19번 안에서 7/7, 마지막 파일)
# 이전 파일: tests/ssm_ready.tftest.hcl  →  다음 파일: 없음(끝)
# 이 파일이 AWS에 만드는 것: 없습니다(자동 검사 파일).
#   확인하는 것: CPU·메모리 사용률 65% 초과 Telegram 알림 규칙과 알림 길(라우팅) 설정이 맞는지,
#               모니터링 user_data가 한도 안인지
# 알아야 할 것:
#   - run·assert·mock_provider ← tests/database_backup.tftest.hcl,  override_resource ← tests/database_restore.tftest.hcl
#   - yamldecode ← tests/ec2_timezone.tftest.hcl
#   - local.monitoring_files["b"]["경로"] = 모니터링 서버에 실제로 들어가는 파일 사본(주석 줄 뺀 것, 13 target-monitoring.tf)
#   - 검사하는 파일(읽기만): monitoring/grafana/alert-rules.yml, monitoring/grafana/telegram.yml
#   - 자주 나오는 덩어리 풀이:
#       [for g in yamldecode(<alert-rules.yml>).groups : g.rules if g.name == "albatross-notify"][0]
#       → 알림 규칙 파일의 그룹들 중 이름이 "albatross-notify"인 그룹의 규칙 목록(첫 번째 것)
#       yamldecode(<telegram.yml>).policies[0].routes[0] → Telegram 정책의 첫 번째 알림 길
# ============================================================

# CPU·메모리 사용률 Telegram 알림(alert_kind=resource)을 확인합니다. 서버에 실제로 들어가는 설정 사본(주석 뺀 것)을 읽습니다.
#  - albatross-notify 그룹에 규칙 2개(uid)가 있고, 기준 65 초과·지속 10s인지
#  - telegram.yml 의 resource 전용 길이 서버 다운 길보다 앞에 있고, 서버(name)마다 따로 묶는지
#  - 서버 다운 경로(Telegram_Alert)는 그대로 해결됨 메시지를 끄고, Telegram_Resource 만 정상화 알림을 보내는지
#  - 모니터링 user data가 한도(base64 21800자) 안에 드는지
# 가짜 공급자 설정(← tests/database_backup.tftest.hcl). aws_ami 항목은 코드가 쓰지 않음(← tests/ec2_timezone.tftest.hcl)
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

  # 검사 1: albatross-notify 그룹에서
  #   ① labels.alert_kind == "resource" 인 규칙들의 uid 모음 == {"albatross-notify-high-cpu", "albatross-notify-high-memory"}
  #      try(r.labels.alert_kind, "") → alert_kind 칸이 없는 규칙은 "" 로 보고 건너뜀
  #   ② 그 그룹의 규칙 수 == 7 (기존 5개 + 자원 규칙 2개)
  assert {
    condition = (
      toset([for r in [for g in yamldecode(local.monitoring_files["b"]["/etc/albatross-mon/grafana/provisioning/alerting/alert-rules.yml"]).groups : g.rules if g.name == "albatross-notify"][0] : r.uid if try(r.labels.alert_kind, "") == "resource"]) ==
      toset(["albatross-notify-high-cpu", "albatross-notify-high-memory"]) &&
      length([for g in yamldecode(local.monitoring_files["b"]["/etc/albatross-mon/grafana/provisioning/alerting/alert-rules.yml"]).groups : g.rules if g.name == "albatross-notify"][0]) == 7
    )
    error_message = "albatross-notify 그룹에는 기존 5개 + 자원 규칙 2개(albatross-notify-high-cpu, -high-memory)가 있어야 합니다."
  }

  # 검사 2: 자원 규칙(alert_kind = resource) 각각이
  #   for == "10s"(10초 넘게 계속되면 알림), notify == "telegram", severity == "warning",
  #   data[2](판정 단계)의 기준: type "gt"(초과), params [65](65),
  #   알림 요약(summary)에 서버 이름 자리(.Labels.name), 해결 문구(resolved)에 "정상화" 가 들어 있는가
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

  # 검사 3: 규칙이 보는 지표 식(data[0]의 expr)
  #   CPU 규칙(uid ...-high-cpu)    → "100 - cpu_usage_idle{cpu=\"cpu-total\"}" (100 - 쉬는 비율 = 사용률)
  #   메모리 규칙(uid ...-high-memory) → "mem_used_percent" (메모리 사용률)
  assert {
    condition = (
      [for r in [for g in yamldecode(local.monitoring_files["b"]["/etc/albatross-mon/grafana/provisioning/alerting/alert-rules.yml"]).groups : g.rules if g.name == "albatross-notify"][0] : r.data[0].model.expr if r.uid == "albatross-notify-high-cpu"] == ["100 - cpu_usage_idle{cpu=\"cpu-total\"}"] &&
      [for r in [for g in yamldecode(local.monitoring_files["b"]["/etc/albatross-mon/grafana/provisioning/alerting/alert-rules.yml"]).groups : g.rules if g.name == "albatross-notify"][0] : r.data[0].model.expr if r.uid == "albatross-notify-high-memory"] == ["mem_used_percent"]
    )
    error_message = "CPU 규칙은 100 - cpu_usage_idle{cpu=\"cpu-total\"}, 메모리 규칙은 mem_used_percent 를 봐야 합니다."
  }

  # 검사 4: telegram.yml 의 첫 번째 알림 길(routes[0])이 자원 알림 전용인가
  #   받는 곳 "Telegram_Resource", 묶는 기준(group_by)에 "name"(서버마다 따로 알림),
  #   조건(object_matchers)에 ["alert_kind", "=", "resource"],
  #   group_wait "5s"(처음 알림 전 5초 모음), group_interval "30s", repeat_interval "30m"(계속되면 30분마다 다시)
  #   첫 번째에 있어야 서버 다운 길보다 먼저 검사됩니다.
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

  # 검사 5: 두 번째 길(routes[1], 서버 다운 알림)은 원래 설정 그대로인가
  #   받는 곳 "Telegram_Alert", group_by ["alertname"], group_wait "15s", repeat_interval "12h"
  #   알림 받을 곳(contactPoints) 설정: Telegram_Alert 은 해결 메시지 끔(disableResolveMessage = true),
  #                                     Telegram_Resource 는 해결(정상화) 메시지 보냄(false)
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

  # 검사 6: 모니터링 user_data 글자 수가 21800 이하(← 13 target-monitoring.tf 의 precondition)
  assert {
    condition     = alltrue([for zone, data in local.monitoring_user_data : length(data) <= 21800])
    error_message = "모니터링 user data가 EC2 한도를 넘습니다. monitoring/ 파일을 줄이세요."
  }
}
