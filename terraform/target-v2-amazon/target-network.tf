# [네트워크] 제3 AZ DB 서브넷(etcd 투표용)과 프라이빗 모니터링 서브넷(a, c, 그리고 제3 AZ의 b).
resource "aws_subnet" "witness" {
  count                   = local.target_count
  vpc_id                  = aws_vpc.project.id
  availability_zone       = var.target_architecture.witness_availability_zone
  cidr_block              = var.target_architecture.witness_db_cidr
  map_public_ip_on_launch = false
  tags                    = { Name = "${var.project}-witness-db" }
}

resource "aws_route_table" "witness" {
  count  = local.target_count
  vpc_id = aws_vpc.project.id
  tags   = { Name = "${var.project}-witness-private" }
}

resource "aws_route" "witness_egress" {
  count                  = local.target_count
  route_table_id         = aws_route_table.witness[0].id
  destination_cidr_block = "0.0.0.0/0"
  nat_gateway_id         = aws_nat_gateway.regional[0].id
}

resource "aws_route_table_association" "witness" {
  count          = local.target_count
  subnet_id      = aws_subnet.witness[0].id
  route_table_id = aws_route_table.witness[0].id
}

resource "aws_subnet" "monitoring" {
  for_each                = local.monitoring
  vpc_id                  = aws_vpc.project.id
  availability_zone       = local.monitoring_az[each.key]
  cidr_block              = each.value
  map_public_ip_on_launch = false
  tags                    = { Name = "${var.project}-monitoring-${each.key}" }
}

resource "aws_route_table_association" "monitoring" {
  for_each       = local.monitoring
  subnet_id      = aws_subnet.monitoring[each.key].id
  # a·c는 각자 AZ의 프라이빗 라우트 테이블, b는 witness AZ의 라우트 테이블(NAT 경유 외부 443)을 씁니다.
  route_table_id = each.key == "b" ? aws_route_table.witness[0].id : aws_route_table.private[each.key].id
}
