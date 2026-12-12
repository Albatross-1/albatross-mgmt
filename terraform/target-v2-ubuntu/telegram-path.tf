# Telegram 봇 토큰·채팅 ID가 들어 있는 AWS Parameter Store 경로입니다.
# 콘솔은 var.project 에 스택 ID(stack-xxxx)를 넣기 때문에, 경로를 project 에 묶으면 값을 못 찾습니다.
# 그래서 경로를 고정합니다. Terraform에는 경로만 전달합니다. 관리 API가 승인 후 두 값을 SSM에 직접 등록합니다.
variable "telegram_ssm_prefix" {
  type        = string
  sensitive   = true
  description = "Telegram 설정(bot-token, chat-id)이 있는 Parameter Store 경로(끝에 / 없이)."
  default     = "/albatross-amazon/telegram"

  validation {
    condition     = can(regex("^/[A-Za-z0-9_./-]{2,100}$", var.telegram_ssm_prefix)) && !endswith(var.telegram_ssm_prefix, "/")
    error_message = "telegram_ssm_prefix 는 / 로 시작하고 / 로 끝나지 않는 경로여야 합니다."
  }
}
