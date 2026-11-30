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
