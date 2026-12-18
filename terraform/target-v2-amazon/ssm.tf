# ============================================================
# [읽는 순서 9/19] ssm.tf
# 이전 파일: target-security.tf  →  다음 파일: telegraf.tf
# 이 파일이 AWS에 만드는 것(enable_ssm_management = true, 기본값 기준):
#   - IAM 역할 1개(albatross-amazon-node-...): web·api 서버와 etcd 투표 서버가 쓰는 SSM 권한
#   - 그 역할에 AWS 관리형 SSM 정책 붙이기 1개
#   - DB 역할(12 database-backup.tf 의 db, db_restore)에도 같은 SSM 정책 붙이기 2개
#   - 인스턴스 프로파일 1개(역할을 EC2에 끼우는 사원증 케이스)
# 알아야 할 것:
#   - SSM ← 2 variables.tf,  IAM 역할·인스턴스 프로파일 ← 7 services.tf 에서 설명
#   - 이 파일의 프로파일은 7 services.tf(web·api)와 11 target-database.tf(etcd 투표 서버)가 씁니다.
#   - 모니터링 서버는 자기 역할을 따로 씁니다(13 target-monitoring.tf).
# ============================================================

# AWS에 생기는 것: IAM 역할 1개
# assume_role_policy = "누가 이 역할을 빌려 쓸 수 있나" 규칙. 여기서는 EC2 서비스(ec2.amazonaws.com)만 허용
#   jsonencode(값) = HCL 값을 JSON 글자로 바꿈. 파이썬 json.dumps(값)
#   만들어지는 JSON: {"Statement":[{"Action":"sts:AssumeRole","Effect":"Allow",
#                     "Principal":{"Service":"ec2.amazonaws.com"}}],"Version":"2012-10-17"}
#   "2012-10-17" = AWS 정책 문법 버전(날짜처럼 보이지만 고정 값)
resource "aws_iam_role" "ssm_workload" {
  count       = var.enable_ssm_management ? 1 : 0 # SSM 관리를 켰으면 1개
  name_prefix = "${var.project}-node-"            # 이름 앞부분. 예) albatross-amazon-node-
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Principal = { Service = "ec2.amazonaws.com" }, Action = "sts:AssumeRole" }]
  })
}

# AWS에 생기는 것: 위 역할에 AWS가 만들어 둔 정책 "AmazonSSMManagedInstanceCore" 붙이기
# 이 정책 = 서버 안의 SSM Agent가 AWS Systems Manager에 등록하고 명령을 받는 데 필요한 최소 권한
resource "aws_iam_role_policy_attachment" "ssm_workload" {
  count      = var.enable_ssm_management ? 1 : 0
  role       = aws_iam_role.ssm_workload[0].name                      # 붙일 역할
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore" # 붙일 정책(AWS 관리형)
}

# AWS에 생기는 것: DB 역할들(12 database-backup.tf 의 aws_iam_role.database = db, db_restore)에도 같은 SSM 정책 붙이기
#   DB 서버는 백업 권한이 든 다른 사원증을 쓰기 때문에, 그 사원증에도 SSM 권한을 더해 줍니다.
#   for_each 대상이 aws_iam_role.database(키 db, db_restore) → each.value = 그 역할
resource "aws_iam_role_policy_attachment" "ssm_database" {
  for_each   = var.enable_ssm_management ? aws_iam_role.database : {}
  role       = each.value.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

# AWS에 생기는 것: 인스턴스 프로파일 1개(위 SSM 역할을 EC2에 끼우는 케이스)
resource "aws_iam_instance_profile" "ssm_workload" {
  count       = var.enable_ssm_management ? 1 : 0
  name_prefix = "${var.project}-node-"
  role        = aws_iam_role.ssm_workload[0].name
  depends_on  = [aws_iam_role_policy_attachment.ssm_workload] # 정책을 붙인 다음에 만듦(빈 권한으로 서버가 먼저 뜨지 않게)
}
