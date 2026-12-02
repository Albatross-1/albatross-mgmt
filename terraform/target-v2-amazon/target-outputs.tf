# [출력] Ansible과 관리 콘솔에 넘길 값
locals {
  # etcd·모니터링 서버도 CCE 점검 대상에 포함합니다.
  target_audit_nodes = {
    for n in concat(aws_instance.etcd_witness, values(aws_instance.monitoring)) : n.id => {
      name                = n.tags["Name"]
      address             = n.private_ip
      ssh_user            = var.target_architecture.ssh_user
      ssh_port            = 22
      allow_auditd_repair = false
      scap                = null
    }
  }
}

output "target_architecture" {
  description = "새 구성의 접속 주소와 서버 정보입니다."
  value = local.target_enabled ? {
    # 로그 수집기(Ansible)가 로그를 보낼 Loki 주소입니다. 모니터링 서버마다 따로 저장하므로 전부에 보내면 이중화됩니다.
    loki_push_urls = [for zone in sort(keys(local.monitoring_ips)) : "http://${local.monitoring_ips[zone]}:3100/loki/api/v1/push"]
    db_writer_host = aws_route53_record.db_writer[0].fqdn
    etcd_members = merge(
      { for name, node in local.db_data_nodes : name => aws_instance.node[name].private_ip },
      { witness = aws_instance.etcd_witness[0].private_ip }
    )
    etcd_witness_id = aws_instance.etcd_witness[0].id
    monitoring      = { for zone, n in aws_instance.monitoring : zone => { id = n.id, ip = n.private_ip } }
  } : null
}
