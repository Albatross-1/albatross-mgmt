# [네트워크] 제3 AZ DB 서브넷(etcd 투표용)과 프라이빗 모니터링 서브넷.
resource "aws_subnet" "witness" {
  count                   = local.target_count
  vpc_id                  = aws_vpc.project.id
  availability_zone       = local.witness_zone
  cidr_block              = cidrsubnet(local.vpc_cidr, local.subnet_newbits, 22)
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
