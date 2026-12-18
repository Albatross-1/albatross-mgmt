# ============================================================
# [읽는 순서 11/19] target-database.tf
# 이전 파일: telegraf.tf  →  다음 파일: database-backup.tf
# 이 파일이 AWS에 만드는 것(새 구성이 켜졌을 때, 기본값 기준):
#   - 내부 NLB 1개(albatross-amazon-db)와 대상 그룹 1개(albatross-amazon-dbw), 5432 리스너 1개
#   - DB 서버 2대(db-a, db-c)를 대상 그룹에 등록 2개
#   - 사설 DNS 이름 db-writer.amazon.albatross.test → NLB 연결 레코드 1개
#   - etcd 투표 서버 EC2 1대(albatross-amazon-etcd-witness, 제3 AZ 2b)
# 알아야 할 것:
#   - NLB·Primary/Standby·etcd ← 1 team.auto.tfvars 그림,  대상 그룹·리스너·헬스 체크 ← 7 services.tf
#   - Patroni = PostgreSQL 두 대 중 누가 Primary인지 정하고, 장애 때 Standby를 Primary로 올려 주는 프로그램.
#     etcd(투표함)에 "지금 Primary는 누구"를 기록하며, 8008 포트로 상태를 알려 줍니다(GET /primary → Primary면 200).
#   - local.db_data_nodes({ db-a, db-c }) ← 3 target-variables.tf,  local.node_user_data ← 10 telegraf.tf
#   - aws_route53_zone.private(사설 DNS 영역) ← 12 database-backup.tf
# ============================================================

# [DB] Writer 주소(내부 NLB)와 etcd 3번 서버.
# PostgreSQL Primary/Standby EC2는 var.instances의 db / db_standby로 생성됩니다.
# 복제, Patroni, etcd 설치는 Ansible 담당입니다.

# NLB는 Patroni의 GET :8008/primary 가 200인 노드(현재 Primary)에만 연결합니다.
# 쉽게 말해: DB 두 대를 다 등록해 두고, "내가 Primary"라고 답하는 한 대에게만 연결을 넘깁니다.
#   장애로 Primary가 바뀌면 NLB가 알아서 새 Primary로 보내므로 API 설정은 바꿀 필요가 없습니다.
# AWS에 생기는 것: 내부 NLB 1개(albatross-amazon-db). a-db·c-db 서브넷에 걸쳐 있음
#   놓일 서브넷(subnets): keys(var.zones) → ["a", "c"] → [aws_subnet.tier["a-db"].id, aws_subnet.tier["c-db"].id]
resource "aws_lb" "db_writer" {
  count                            = local.target_count  # 새 구성이 켜졌으면 1개
  name                             = "${var.project}-db" # 이름(32자 제한)
  internal                         = true                # true = VPC 안에서만 접근(인터넷 불가)
  load_balancer_type               = "network"           # network = NLB(TCP 연결을 그대로 전달)
  subnets                          = [for key in keys(var.zones) : aws_subnet.tier["${key}-db"].id]
  security_groups                  = [aws_security_group.target["db-nlb"].id] # 8 target-security.tf 의 db-nlb 보안 그룹
  enable_cross_zone_load_balancing = true                                     # a의 NLB도 c의 DB로 보낼 수 있게(Primary가 어느 AZ에 있든)
}

# AWS에 생기는 것: 대상 그룹 1개(albatross-amazon-dbw) = NLB가 연결을 넘길 DB 서버 묶음
resource "aws_lb_target_group" "db_writer" {
  count                  = local.target_count
  name                   = "${var.project}-dbw" # 이름(32자 제한)
  vpc_id                 = aws_vpc.project.id
  protocol               = "TCP"      # DB 연결은 TCP 그대로 전달
  port                   = 5432       # PostgreSQL 포트
  target_type            = "instance" # 대상은 EC2
  preserve_client_ip     = "true"     # pg_hba가 API 서브넷 주소를 그대로 보게 합니다.
  deregistration_delay   = 15         # 대상에서 뺄 때 기다리는 시간(초)
  connection_termination = true       # 대상에서 빠지면 남은 연결을 바로 끊음

  # 헬스 체크: 5초마다 각 DB 서버의 Patroni(8008)에 GET /primary 를 물어 200이면 "건강" = 지금 Primary
  #   Standby는 200이 아니라 "비정상"으로 보이고, 그래서 연결이 Primary에게만 갑니다.
  health_check {
    protocol            = "HTTP"     # 확인은 HTTP로
    port                = "8008"     # Patroni 상태 포트
    path                = "/primary" # Primary일 때만 200을 주는 주소
    matcher             = "200"
    interval            = 5 # 확인 간격(초)
    timeout             = 4 # 응답 기다리는 시간(초)
    healthy_threshold   = 2 # 연속 2번 200 → 정상
    unhealthy_threshold = 2 # 연속 2번 실패 → 비정상(약 10초 안에 전환)
  }

  # 이전 Primary에 남은 연결을 끊어 새 Primary로 다시 접속하게 합니다.
  target_health_state {
    enable_unhealthy_connection_termination = true # 비정상이 된 대상의 연결을 끊음
  }
}

# AWS에 생기는 것: DB 서버 2대를 위 대상 그룹에 등록(db-a, db-c)
resource "aws_lb_target_group_attachment" "db_writer" {
  for_each         = local.db_data_nodes # { db-a = ..., db-c = ... }
  target_group_arn = aws_lb_target_group.db_writer[0].arn
  target_id        = aws_instance.node[each.key].id # 7 services.tf 의 DB EC2
  port             = 5432
}

# AWS에 생기는 것: NLB 리스너 1개 = "5432로 들어온 TCP 연결을 받아 대상 그룹으로"
resource "aws_lb_listener" "db_writer" {
  count             = local.target_count
  load_balancer_arn = aws_lb.db_writer[0].arn
  protocol          = "TCP"
  port              = 5432

  default_action {
    type             = "forward" # 넘겨주기
    target_group_arn = aws_lb_target_group.db_writer[0].arn
  }
}

# AWS에 생기는 것: 사설 DNS 레코드 1개 db-writer.amazon.albatross.test → 위 NLB
#   trimsuffix(문자열, 끝) = 끝에 붙은 글자를 떼기. 파이썬 str.removesuffix(끝)
#     trimsuffix("amazon.albatross.test", ".") → 끝에 점이 없으므로 그대로
#     → name = "db-writer.amazon.albatross.test"
#   API는 새 구성에서 이 이름으로 DB에 접속합니다(17 outputs.tf 의 deployment_inventory 안 db_hostname).
resource "aws_route53_record" "db_writer" {
  count   = local.target_count
  zone_id = aws_route53_zone.private.zone_id # 12 database-backup.tf 의 사설 DNS 영역에 적음
  name    = "db-writer.${trimsuffix(local.internal_domain, ".")}"
  type    = "A" # A 레코드 = 이름 → IPv4 주소

  # alias = IP 대신 "AWS 물건(NLB)의 주소"를 가리키는 특별한 A 레코드. NLB의 IP가 바뀌어도 따라감
  alias {
    name                   = aws_lb.db_writer[0].dns_name # NLB의 AWS 기본 DNS 이름
    zone_id                = aws_lb.db_writer[0].zone_id  # NLB가 속한 AWS 영역 ID
    evaluate_target_health = false                        # NLB 건강 상태로 응답을 바꾸지 않음
  }
}

# 제3 AZ: 선출 투표만 하는 서버. 애플리케이션 데이터는 저장하지 않습니다.
# 쉽게 말해: DB 두 대만 있으면 1:1로 의견이 갈릴 때 결정을 못 하므로, 세 번째 투표자를 다른 AZ(2b)에 둡니다.
# AWS에 생기는 것: EC2 1대(albatross-amazon-etcd-witness, witness-db 서브넷, t3.micro)
resource "aws_instance" "etcd_witness" {
  count                       = local.target_count
  ami                         = coalesce(var.target_architecture.ami_id, local.default_ami_id) # 비우면 최신 Amazon Linux 2023
  user_data_base64            = base64gzip(local.node_user_data)                               # 첫 부팅 설정(10 telegraf.tf)
  instance_type               = var.target_architecture.witness_instance_type                  # 기본 t3.micro
  subnet_id                   = aws_subnet.witness[0].id                                       # 6 target-network.tf
  vpc_security_group_ids      = [aws_security_group.target["etcd"].id]                         # 8 target-security.tf
  key_name                    = aws_key_pair.management.key_name                               # 7 services.tf 의 SSH 키
  iam_instance_profile        = aws_iam_instance_profile.ssm_workload[0].name                  # 9 ssm.tf 의 SSM 사원증
  associate_public_ip_address = false                                                          # 공개 IP 없음

  metadata_options {
    http_tokens = "required" # IMDSv2만 허용(← 7 services.tf)
  }

  root_block_device {
    encrypted   = true # 디스크 암호화
    volume_type = "gp3"
  }

  depends_on = [aws_route.witness_egress, aws_route_table_association.witness] # 밖으로 나가는 길(NAT)이 생긴 뒤 만듦. 첫 부팅에 설치 파일을 받기 때문

  # AMI와 최초 부팅 설정을 바꿔도 기존 etcd 감시 노드를 재시작하지 않습니다.
  lifecycle {
    ignore_changes = [ami, user_data, user_data_base64]
  }

  tags = { Name = "${var.project}-etcd-witness", Role = "etcd" }
}
