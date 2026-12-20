# Amazon Linux 2023 이중화 구성

`target-v2-amazon`은 서울 리전의 세 가용 영역에 EC2 8대를 만듭니다. Terraform이 네트워크, 서버, 지표 수집 기반을 만들고 [서비스 가동](../../ansible/deployment/README.md)에서 Ansible이 PostgreSQL과 앱을 설치합니다.

## 요청이 도착하는 경로

| 구간 | 구성과 역할 |
| --- | --- |
| 외부 접속 | [공개 ALB](network.tf)의 HTTPS 443으로 접속합니다. `/api`와 `/api/*`는 FastAPI로, 나머지는 Web으로 전달합니다. |
| AZ A와 C | 각 영역에 Web, FastAPI, PostgreSQL을 한 대씩 둡니다. 기본 VPC는 `10.40.0.0/16`입니다. |
| DB 쓰기 | FastAPI가 [내부 NLB](target-database.tf)를 통해 쓰기 가능한 PostgreSQL에 연결합니다. Patroni가 etcd를 통해 리더를 정합니다. |
| AZ B | etcd 투표 노드 한 대와 [모니터링 서버](target-monitoring.tf) 한 대를 둡니다. [Telegraf](telegraf.tf)가 지표와 로그를 전송합니다. |

## 웹에서 처음 구성하기

1. **운영 현황 → 스택 추가**에서 이름과 리전을 입력합니다. **인프라 구성**에서 `target-v2-amazon`을 고릅니다.
2. 아래 접속 허용 IP와 도메인 설정을 확인합니다. 개인 설정 파일과 키는 관리 VM에만 보관합니다. 원격 작업은 SSM을 거치며 SSH 사용자는 `ec2-user`입니다. 팀 설치 시 준비하는 공개 키 경로는 `/opt/albatross/team-terraform.pub`입니다.
3. **계획 확인**에서 계정, 리전, 생성·교체·삭제 대상을 검토한 뒤 적용합니다. 콘솔에서 AWS 리소스와 Ansible 대상 등록을 확인합니다.
4. **서비스 가동**이 끝나면 Nginx와 FastAPI의 응답, DB 리더와 복제 상태를 확인합니다. 앱 설치 전에는 ALB가 502 또는 503을 반환할 수 있습니다.

### 로컬 입력과 ALB 접속 허용 IP

Terraform이 [팀 공통 입력](team.auto.tfvars)을 자동으로 읽습니다. 기존 `terraform.tfvars`의 `vpc_cidr`, `internal_domain` 같은 개별 입력은 팀 값보다 우선합니다. 서울 외 리전을 쓸 경우 `zones`와 `target_architecture`의 가용 영역에 해당 리전 값을 지정하세요.

ALB에 접속할 PC의 공인 IPv4를 `edge_ipv4_cidrs`에 `/32`로 추가합니다. 빈 목록으로도 계획을 만들 수 있으며 이 경우 ALB의 클라이언트 IPv4 인바운드는 닫힙니다. 실제 `terraform.tfvars`는 관리 VM에 보관합니다.

| 방법 | 설명 |
|---|---|
| 구성 전에 허용 IP 추가 | 서버 준비가 끝나면 해당 IP에서 ALB에 접속할 수 있습니다. |
| 허용 IP 없이 계획 확인 | 접속이 필요할 때 CIDR을 추가하고 새 계획의 변경 내용을 검토합니다. |

이미 적용한 CIDR을 교체하면 삭제가 포함된 계획으로 분류될 수 있습니다. 팀 스택에서는 Project 태그와 리전을 웹에 등록한 값과 맞춰 확인하세요.

### HTTPS와 알림

- 자체 도메인을 쓰려면 [Route 53과 ACM 설정](../DOMAIN-HTTPS.md)에 따라 호스팅 영역과 호스트 이름을 지정하세요. 도메인을 지정하지 않으면 기본 자체 서명 인증서를 사용합니다.
- 알림을 받으려면 인프라 구성 전에 [관리 VM의 텔레그램 설정](../../deploy/README.md#grafana-텔레그램-알림)을 확인하세요.

## DB 백업과 복원

같은 스택을 다시 구성하면 VPC ID가 바뀌어도 삭제 이력에 남은 버킷을 이어 씁니다. 웹에서 새 VPC를 만들 때 DB 백업을 켜면 버킷과 설정은 [별도 Terraform 상태](../README.md#db-백업의-보존-기간)에 저장합니다. **인프라 삭제** 후에도 백업을 다시 쓸 수 있습니다. **스택 삭제**에서 영구 삭제를 승인하면 모든 버전과 버킷이 사라집니다.

같은 스택에 인프라를 다시 만들면 Ansible이 앱 DB가 있는지 확인합니다. DB가 없을 때만 최신 백업을 복원합니다. 이미 앱 DB가 있으면 데이터를 유지합니다. [자동 복원 조건과 확인 순서](../../ansible/docs/db-operations.md)

새 버킷 이름은 팀 공통 접두사인 `albatross-db`로 시작합니다. Terraform이 AWS 계정 번호, 스택의 프로젝트 이름 일부, 고유한 접미사를 붙입니다. 팀원은 `team.auto.tfvars`를 받으면 같은 이름 규칙을 쓰며 VM마다 접두사를 입력할 필요가 없습니다.

## 장애를 확인할 때

- EC2가 실행 중이어도 앱은 응답하지 않을 수 있습니다. **EC2 상태**와 **서비스 상태**를 따로 확인합니다. 지표가 비어 있다면 부팅 직후 [Telegraf 수집 상태](../../ansible/deployment/README.md#telegraf-지표-확인이-실패할-때)를 먼저 확인합니다.
- [서버 복구 시연](../../docs/operations/failover-demo.md)은 선택한 EC2를 실제로 중지합니다. 모니터링 서버가 멈추면 이 서버를 통한 자동 복구와 알림도 멈춥니다. 이때는 AWS 콘솔에서 모니터링 서버 상태를 먼저 확인하세요.
- [이전 구성의 장애조치 시험](../../docs/operations/terraform-failover-2026-12.md)에서 측정한 시간은 모니터링 서버가 두 대였을 때의 결과입니다.
