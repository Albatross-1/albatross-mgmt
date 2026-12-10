# [Ubuntu 전용] SSM 에이전트: Canonical의 Ubuntu 24.04 AMI에는 amazon-ssm-agent가 snap으로 미리 설치되어 있어
# (Amazon Linux 2023처럼) 따로 설치하지 않고 IAM 권한만 붙입니다. 코드는 target-v2-amazon과 같습니다.
resource "aws_iam_role" "ssm_workload" {
  count       = var.enable_ssm_management ? 1 : 0
  name_prefix = "${var.project}-node-"
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Principal = { Service = "ec2.amazonaws.com" }, Action = "sts:AssumeRole" }]
  })
}

resource "aws_iam_role_policy_attachment" "ssm_workload" {
  count      = var.enable_ssm_management ? 1 : 0
  role       = aws_iam_role.ssm_workload[0].name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

resource "aws_iam_role_policy_attachment" "ssm_database" {
  for_each   = var.enable_ssm_management ? aws_iam_role.database : {}
  role       = each.value.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

resource "aws_iam_instance_profile" "ssm_workload" {
  count       = var.enable_ssm_management ? 1 : 0
  name_prefix = "${var.project}-node-"
  role        = aws_iam_role.ssm_workload[0].name
  depends_on  = [aws_iam_role_policy_attachment.ssm_workload]
}
