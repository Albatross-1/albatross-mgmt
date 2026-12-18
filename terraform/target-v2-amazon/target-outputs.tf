# ============================================================
# [읽는 순서 18/19] target-outputs.tf
# 이전 파일: outputs.tf  →  다음 파일: tests/*.tftest.hcl
# 이 파일이 AWS에 만드는 것: AWS에 만드는 물건은 없습니다.
#   - local.target_audit_nodes: etcd·모니터링 서버의 CCE 점검 정보(17 outputs.tf 의 audit_nodes에 합쳐짐)
#   - output "target_architecture": 새 구성의 접속 주소와 서버 정보
# 알아야 할 것:
#   - aws_instance.etcd_witness(count로 만든 목록) ← 11 target-database.tf
#   - aws_instance.monitoring(for_each로 만든 사전) ← 13 target-monitoring.tf
#   - output ← 17 outputs.tf,  concat ← 5 network.tf,  sort ← 17 outputs.tf
# ============================================================

# [출력] Ansible과 관리 콘솔에 넘길 값
locals {
  # etcd·모니터링 서버도 CCE 점검 대상에 포함합니다.
  # 쉽게 말해:
  #   aws_instance.etcd_witness 는 count로 만들어 "목록" [etcd],
  #   aws_instance.monitoring 은 for_each로 만들어 "사전" { b = monitoring } → values()로 목록 [monitoring]
  #   concat → [etcd, monitoring] 2대. 각 서버의 EC2 ID → 접속 정보
  #   기본값 → { "i-...(etcd)" = { name = "albatross-amazon-etcd-witness", address = "10.40.22.x", ssh_user = "ec2-user", ... },
  #             "i-...(mon)"  = { name = "monitoring-b", address = "10.40.32.10", ... } }
  target_audit_nodes = {
    for n in concat(aws_instance.etcd_witness, values(aws_instance.monitoring)) : n.id => {
      name                = n.tags["Name"]                   # 서버의 Name 태그
      address             = n.private_ip                     # 사설 IP
      ssh_user            = var.target_architecture.ssh_user # 기본 ec2-user(3 target-variables.tf)
      ssh_port            = 22
      allow_auditd_repair = false # auditd 자동 수정 안 함
      scap                = null  # SCAP 점검 설정 없음
    }
  }
}

# 결과: 새 구성 정보(새 구성이 꺼지면 null)
output "target_architecture" {
  description = "새 구성의 접속 주소와 서버 정보입니다."
  value = local.target_enabled ? {
    # 연동 도구용 Loki 주소 목록입니다(모니터링 서버 b 한 곳). 모든 EC2의 Telegraf가 이 주소를 사용합니다.
    # 쉽게 말해: 기본값 → ["http://10.40.32.10:3100/loki/api/v1/push"]
    loki_push_urls = [for zone in sort(keys(local.monitoring_ips)) : "http://${local.monitoring_ips[zone]}:3100/loki/api/v1/push"]
    db_writer_host = aws_route53_record.db_writer[0].fqdn # → "db-writer.amazon.albatross.test"
    # etcd 멤버 3대의 사설 IP = DB 두 대 + 투표 서버
    #   기본값 → { db-a = "10.40.20.x", db-c = "10.40.21.x", witness = "10.40.22.x" }
    etcd_members = merge(
      { for name, node in local.db_data_nodes : name => aws_instance.node[name].private_ip },
      { witness = aws_instance.etcd_witness[0].private_ip }
    )
    etcd_witness_id = aws_instance.etcd_witness[0].id                                                       # 투표 서버 EC2 ID
    monitoring      = { for zone, n in aws_instance.monitoring : zone => { id = n.id, ip = n.private_ip } } # → { b = { id = "i-...", ip = "10.40.32.10" } }
  } : null
}
