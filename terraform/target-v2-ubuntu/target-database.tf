# [DB] Writer 주소(내부 NLB)와 etcd 3번 서버.
# PostgreSQL Primary/Standby EC2는 var.instances의 db / db_standby로 생성됩니다.
# 복제, Patroni, etcd 설치는 Ansible 담당입니다.

# NLB는 Patroni의 GET :8008/primary 가 200인 노드(현재 Primary)에만 연결합니다.
resource "aws_lb" "db_writer" {
  count                            = local.target_count
  name                             = "${var.project}-db"
  internal                         = true
  load_balancer_type               = "network"
  subnets                          = [for key in keys(var.zones) : aws_subnet.tier["${key}-db"].id]
  security_groups                  = [aws_security_group.target["db-nlb"].id]
  enable_cross_zone_load_balancing = true
}

resource "aws_lb_target_group" "db_writer" {
  count                  = local.target_count
  name                   = "${var.project}-dbw"
  vpc_id                 = aws_vpc.project.id
  protocol               = "TCP"
  port                   = 5432
  target_type            = "instance"
  preserve_client_ip     = "true" # pg_hba가 API 서브넷 주소를 그대로 보게 합니다.
  deregistration_delay   = 15
  connection_termination = true

  health_check {
    protocol            = "HTTP"
    port                = "8008"
    path                = "/primary"
    matcher             = "200"
    interval            = 5
    timeout             = 4
    healthy_threshold   = 2
    unhealthy_threshold = 2
  }

  # 이전 Primary에 남은 연결을 끊어 새 Primary로 다시 접속하게 합니다.
  target_health_state {
    enable_unhealthy_connection_termination = true
  }
}

resource "aws_lb_target_group_attachment" "db_writer" {
  for_each         = local.db_data_nodes
  target_group_arn = aws_lb_target_group.db_writer[0].arn
  target_id        = aws_instance.node[each.key].id
  port             = 5432
}

resource "aws_lb_listener" "db_writer" {
  count             = local.target_count
  load_balancer_arn = aws_lb.db_writer[0].arn
  protocol          = "TCP"
  port              = 5432

  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.db_writer[0].arn
  }
}

resource "aws_route53_record" "db_writer" {
  count   = local.target_count
  zone_id = aws_route53_zone.private.zone_id
  name    = "db-writer.${trimsuffix(local.internal_domain, ".")}"
  type    = "A"

  alias {
    name                   = aws_lb.db_writer[0].dns_name
    zone_id                = aws_lb.db_writer[0].zone_id
    evaluate_target_health = false
  }
}

# 제3 AZ: 선출 투표만 하는 서버. 애플리케이션 데이터는 저장하지 않습니다.
resource "aws_instance" "etcd_witness" {
  count                       = local.target_count
  ami                         = coalesce(var.target_architecture.ami_id, local.default_ami_id)
  user_data_base64            = base64gzip(local.node_user_data)
  instance_type               = var.target_architecture.witness_instance_type
  subnet_id                   = aws_subnet.witness[0].id
  vpc_security_group_ids      = [aws_security_group.target["etcd"].id]
  key_name                    = aws_key_pair.management.key_name
  iam_instance_profile        = aws_iam_instance_profile.ssm_workload[0].name
  associate_public_ip_address = false

  metadata_options {
    http_tokens = "required"
  }

  root_block_device {
    encrypted   = true
    volume_type = "gp3"
  }

  depends_on = [aws_route.witness_egress, aws_route_table_association.witness]

  # AMI와 최초 부팅 설정을 바꿔도 기존 etcd 감시 노드를 재시작하지 않습니다.
  lifecycle {
    ignore_changes = [ami, user_data, user_data_base64]
  }

  tags = { Name = "${var.project}-etcd-witness", Role = "etcd" }
}
