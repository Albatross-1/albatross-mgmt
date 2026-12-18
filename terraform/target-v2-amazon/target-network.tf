# ============================================================
# [읽는 순서 6/19] target-network.tf
# 이전 파일: network.tf  →  다음 파일: services.tf
# 이 파일이 AWS에 만드는 것(새 구성이 켜졌을 때, 기본값 기준):
#   - 제3 AZ(2b)의 witness-db 서브넷 1개(10.40.22.0/24): etcd 투표 서버 자리
#   - 제3 AZ(2b)의 monitoring-b 서브넷 1개(10.40.32.0/24): 모니터링 서버 자리
#   - witness 라우트 테이블 1개와 규칙("밖으로는 NAT로"), 서브넷 연결 2개
# 알아야 할 것:
#   - local.target_count(1 또는 0), local.monitoring({ b = "10.40.32.0/24" }), local.monitoring_az ← 3 target-variables.tf
#   - resource, count, for_each, each.key, 라우트 테이블, NAT ← 5 network.tf 에서 설명
# ============================================================

# [네트워크] 제3 AZ(B)의 DB 서브넷(etcd 투표용)과 프라이빗 모니터링 서브넷(b). 둘 다 witness 라우트 테이블을 씁니다.
# AWS에 생기는 것: 서브넷 1개(albatross-amazon-witness-db, ap-northeast-2b, 10.40.22.0/24)
resource "aws_subnet" "witness" {
  count                   = local.target_count                                # 새 구성이 켜졌으면 1개
  vpc_id                  = aws_vpc.project.id                                # 5 network.tf 의 VPC 안에
  availability_zone       = var.target_architecture.witness_availability_zone # 제3 AZ. 기본 ap-northeast-2b
  cidr_block              = var.target_architecture.witness_db_cidr           # 기본 10.40.22.0/24
  map_public_ip_on_launch = false                                             # 공개 IP 자동 부여 안 함
  tags                    = { Name = "${var.project}-witness-db" }
}

# AWS에 생기는 것: 라우트 테이블 1개(albatross-amazon-witness-private). 제3 AZ 서브넷 두 개가 함께 씀
resource "aws_route_table" "witness" {
  count  = local.target_count
  vpc_id = aws_vpc.project.id
  tags   = { Name = "${var.project}-witness-private" }
}

# AWS에 생기는 것: witness 안내표의 규칙 1줄 = "밖으로 가는 모든 통신은 regional NAT로"
# 그래서 3 target-variables.tf 검사 1이 regional NAT를 꼭 요구합니다(zonal이면 regional[0]이 없음).
resource "aws_route" "witness_egress" {
  count                  = local.target_count
  route_table_id         = aws_route_table.witness[0].id  # 위 안내표([0] = count로 만든 첫 번째)
  destination_cidr_block = "0.0.0.0/0"                    # 모든 바깥 주소
  nat_gateway_id         = aws_nat_gateway.regional[0].id # 5 network.tf 의 공용 NAT
}

# AWS에 생기는 것: witness-db 서브넷을 witness 안내표에 연결
resource "aws_route_table_association" "witness" {
  count          = local.target_count
  subnet_id      = aws_subnet.witness[0].id
  route_table_id = aws_route_table.witness[0].id
}

# AWS에 생기는 것: 서브넷 1개(albatross-amazon-monitoring-b, ap-northeast-2b, 10.40.32.0/24)
resource "aws_subnet" "monitoring" {
  for_each                = local.monitoring # { b = "10.40.32.0/24" } → 키 "b" 하나
  vpc_id                  = aws_vpc.project.id
  availability_zone       = local.monitoring_az[each.key] # monitoring_az["b"] → ap-northeast-2b
  cidr_block              = each.value                    # "10.40.32.0/24"
  map_public_ip_on_launch = false
  tags                    = { Name = "${var.project}-monitoring-${each.key}" } # albatross-amazon-monitoring-b
}

# AWS에 생기는 것: monitoring-b 서브넷을 witness 안내표에 연결
resource "aws_route_table_association" "monitoring" {
  for_each  = local.monitoring
  subnet_id = aws_subnet.monitoring[each.key].id # 위 monitoring["b"] 서브넷
  # 모니터링(b)은 witness AZ의 라우트 테이블(NAT 경유 외부 443)을 씁니다.
  route_table_id = aws_route_table.witness[0].id
}
