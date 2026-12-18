# ============================================================
# [읽는 순서 15/19] telegram-path.tf
# 이전 파일: public-dns.tf  →  다음 파일: failover-demo.tf
# 이 파일이 AWS에 만드는 것: AWS에 만드는 물건은 없습니다(입력 빈칸 1개).
#   Telegram 알림 설정이 들어 있는 Parameter Store "경로"만 정합니다. 토큰 값 자체는 여기 없습니다.
# 알아야 할 것:
#   - Parameter Store ← 4 auto-defaults.tf,  validation·can·regex ← 2 variables.tf
#   - 이 경로는 13 target-monitoring.tf 에서 두 곳에 쓰입니다:
#       모니터링 서버 setup.sh 템플릿(telegram_prefix)과 ssm:GetParameter 읽기 권한
# ============================================================

# Telegram 봇 토큰·채팅 ID가 들어 있는 AWS Parameter Store 경로입니다.
# 콘솔은 var.project 에 스택 ID(stack-xxxx)를 넣기 때문에, 경로를 project 에 묶으면 값을 못 찾습니다.
# 그래서 경로를 고정합니다. Terraform에는 경로만 전달합니다. 관리 API가 승인 후 두 값을 SSM에 직접 등록합니다.
# 입력 빈칸 telegram_ssm_prefix. 타입 문자열, 기본값 "/albatross-amazon/telegram"
#   → 서버는 /albatross-amazon/telegram/bot-token 과 /albatross-amazon/telegram/chat-id 를 읽습니다.
variable "telegram_ssm_prefix" {
  type        = string
  sensitive   = true # 비밀 표시: plan 화면 등에 값을 (sensitive)로 가려서 보여 줌
  description = "Telegram 설정(bot-token, chat-id)이 있는 Parameter Store 경로(끝에 / 없이)."
  default     = "/albatross-amazon/telegram"

  # 검사: 경로 모양이 맞는가(조건 2개)
  #   1) regex ^/[A-Za-z0-9_./-]{2,100}$ → "/"로 시작하고, 그 뒤 영문·숫자·_ . / - 가 2~100자
  #   2) endswith(경로, "/") = 파이썬 경로.endswith("/") → "/"로 끝나는가? 앞에 ! 이므로 "끝나지 않아야" 함
  # 기본값으로 계산: "/albatross-amazon/telegram" → 1) true, 2) !false = true → 통과
  #   "/albatross-amazon/telegram/" → 2) !true = false → 메시지 출력
  validation {
    condition     = can(regex("^/[A-Za-z0-9_./-]{2,100}$", var.telegram_ssm_prefix)) && !endswith(var.telegram_ssm_prefix, "/")
    error_message = "telegram_ssm_prefix 는 / 로 시작하고 / 로 끝나지 않는 경로여야 합니다."
  }
}
