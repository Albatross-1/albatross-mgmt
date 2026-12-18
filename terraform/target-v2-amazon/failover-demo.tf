# ============================================================
# [읽는 순서 16/19] failover-demo.tf
# 이전 파일: telegram-path.tf  →  다음 파일: outputs.tf
# 이 파일이 AWS에 만드는 것(새 구성 켜짐 && enable_failover_demo = true, 기본값 기준):
#   - FIS용 IAM 역할 1개와 권한 정책 1개(선택한 서버 "중지"만 가능)
#   - FIS 실험 템플릿 6개(web-a, web-c, api-a, api-c, db-a, db-c 각각 "이 서버 한 대 멈추기")
# 알아야 할 것:
#   - FIS(AWS Fault Injection Service) = 일부러 장애를 일으켜 시스템이 잘 버티는지 시험하는 AWS 서비스.
#     실험 템플릿 = "무엇을, 어떻게 망가뜨릴지" 적어 둔 실행 계획서. 템플릿만 있으면 아무 일도 일어나지 않고,
#     웹에서 시연을 시작할 때 비로소 실행됩니다.
#   - IAM 역할·assume_role_policy·jsonencode ← 7 services.tf, 9 ssm.tf,  split ← 2 variables.tf,  merge ← 5 network.tf
#   - aws_instance.node(서비스 EC2 6대) ← 7 services.tf
# ============================================================

# 장애 시연은 웹에서 선택한 서비스 EC2 한 대만 대상으로 합니다.
# Terraform은 중지 권한과 템플릿만 준비합니다. 여기서 시연을 시작하지 않습니다.
# 입력 빈칸 enable_failover_demo. 기본값 true(시연 준비물을 만듦)
variable "enable_failover_demo" {
  type        = bool
  default     = true
  description = "Team V2에서 단일 EC2 장애 시연에 쓸 FIS 역할과 중지 전용 템플릿을 준비합니다."
}

locals {
  # 시연 대상 서버: 새 구성이 켜졌고 && 시연을 켰고 && 역할이 web·api·db·db_standby인 서버
  #   값은 설정이 아니라 7 services.tf 에서 만든 EC2 자체(aws_instance.node[key]) → .id, .arn 을 꺼내 씀
  #   기본값 → { api-a, api-c, db-a, db-c, web-a, web-c } 6대
  demo_nodes = {
    for key, node in var.instances : key => aws_instance.node[key]
    if local.target_enabled && var.enable_failover_demo && contains(["web", "api", "db", "db_standby"], node.role)
  }
  # 시연용 물건에 붙일 공통 태그. 관리 API가 이 태그(VPC ID, 아래 템플릿의 서버 ID)로 "이 VPC의 어느 서버 템플릿인지" 찾습니다.
  demo_tags = {
    AlbatrossFailoverManaged = "true"             # 시연용으로 관리하는 물건 표시
    AlbatrossFailoverVpc     = aws_vpc.project.id # 어느 VPC의 것인지
  }
}

# AWS에 생기는 것: (시연 대상이 있을 때) IAM 역할 1개(albatross-demo-..., 경로 /albatross/failover/)
#   count = length(local.demo_nodes) > 0 ? 1 : 0 → 기본값 6 > 0 → 1
# 아래 jsonencode 안(빌려 쓸 수 있는 조건) 풀이:
#   Principal = fis.amazonaws.com             → FIS 서비스만 이 역할을 빌려 씀
#   aws:SourceAccount = aws_vpc.project.owner_id → 우리 계정(VPC 주인 계정 번호)에서 시작한 실험일 때만
#   aws:SourceArn  like "arn:<파티션>:fis:<리전>:<계정>:experiment/*" → 우리 계정·리전의 FIS 실험일 때만
#     split(":", aws_vpc.project.arn)[1] → "arn:aws:ec2:ap-northeast-2:123456789012:vpc/..." 를 ":"로 나눈 두 번째 = "aws"
#     → 예) "arn:aws:fis:ap-northeast-2:123456789012:experiment/*"
#   (다른 계정이 우리 역할을 이용하지 못하게 막는 안전장치)
resource "aws_iam_role" "demo" {
  count       = length(local.demo_nodes) > 0 ? 1 : 0
  name_prefix = "albatross-demo-"      # 이름 앞부분(project가 붙지 않음)
  path        = "/albatross/failover/" # IAM 안에서 폴더처럼 묶어 두는 경로
  tags        = local.demo_tags
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "fis.amazonaws.com" }
      Action    = "sts:AssumeRole"
      Condition = {
        StringEquals = { "aws:SourceAccount" = aws_vpc.project.owner_id }
        ArnLike      = { "aws:SourceArn" = "arn:${split(":", aws_vpc.project.arn)[1]}:fis:${var.aws_region}:${aws_vpc.project.owner_id}:experiment/*" }
      }
    }]
  })
}

# AWS에 생기는 것: 위 역할의 권한 정책 1개(이름 AlbatrossFailoverRecovery)
#   count = length(aws_iam_role.demo) → 역할이 있으면 1, 없으면 0
# 아래 jsonencode 안 Statement 2개:
#   1) ec2:StopInstances on [시연 대상 6대의 ARN] → 이 6대만 "중지" 가능(지우기·다른 서버 건드리기 불가)
#   2) ec2:DescribeInstances on "*", 조건 aws:RequestedRegion = "ap-northeast-2" → 이 리전의 서버 상태 보기
resource "aws_iam_role_policy" "demo" {
  count = length(aws_iam_role.demo)
  name  = "AlbatrossFailoverRecovery"
  role  = aws_iam_role.demo[0].name
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["ec2:StopInstances"]
        Resource = [for node in local.demo_nodes : node.arn]
      },
      {
        Effect    = "Allow"
        Action    = "ec2:DescribeInstances"
        Resource  = "*"
        Condition = { StringEquals = { "aws:RequestedRegion" = var.aws_region } }
      }
    ]
  })
}

# AWS에 생기는 것: FIS 실험 템플릿 6개. 템플릿 하나 = "이 서버 한 대를 멈춘다"
resource "aws_fis_experiment_template" "demo" {
  for_each    = local.demo_nodes                              # each.value = 그 EC2
  description = "Albatross single node stop ${each.value.id}" # 예) Albatross single node stop i-0abc...
  role_arn    = aws_iam_role.demo[0].arn                      # 실행할 때 쓸 역할(위)
  depends_on  = [aws_iam_role_policy.demo]                    # 권한을 붙인 뒤 만듦
  # 태그 = 공통 태그 + { AlbatrossFailoverDemo = "true", AlbatrossFailoverNode = <EC2 ID> }
  tags = merge(local.demo_tags, {
    AlbatrossFailoverDemo = "true"
    AlbatrossFailoverNode = each.value.id
  })

  # 대상: 이 EC2 한 대
  target {
    name           = "SelectedInstance" # 대상 이름(아래 action에서 부름)
    resource_type  = "aws:ec2:instance" # 대상 종류: EC2
    resource_arns  = [each.value.arn]   # 이 서버의 ARN 하나
    selection_mode = "ALL"              # 목록에 있는 대상 전부(= 이 한 대)
  }
  # 동작: EC2 멈추기
  action {
    name      = "StopOne"
    action_id = "aws:ec2:stop-instances" # FIS가 제공하는 "EC2 중지" 동작
    target {
      key   = "Instances"
      value = "SelectedInstance" # 위 target 이름
    }
    parameter {
      key   = "skipOsShutdown"
      value = "false" # OS를 정상 종료한 뒤 멈춤(전원 뽑기처럼 바로 끄지 않음)
    }
  }
  experiment_options {
    account_targeting            = "single-account" # 이 계정 안의 대상만
    empty_target_resolution_mode = "fail"           # 대상 서버를 못 찾으면 실험을 실패 처리(엉뚱한 것을 건드리지 않게)
  }
  stop_condition {
    source = "none" # 자동 중단 조건 없음(멈추기 한 번이면 끝나는 실험)
  }
}
