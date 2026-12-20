# Ubuntu 24.04 LTS 기본 구성

기본 HA 구성은 EC2 총 8대입니다. 서울 A·C에 각각 Web, API, PostgreSQL을 한 대씩 두고, B에 etcd witness와 모니터링 서버를 한 대씩 둡니다.

## 웹에서 구성하기

**운영 현황 → 스택 추가**에서 이름과 리전을 입력합니다. 스택을 선택하고 **인프라 구성 → ubuntu → 계획 확인**을 누릅니다. 공통값은 [team.auto.tfvars](team.auto.tfvars)에서 자동으로 읽고, 선택한 리전에서 Canonical이 게시한 Ubuntu 24.04 AMI와 사용 가능한 가용 영역을 확인합니다. SSH 공개 키는 팀 설치에서 준비한 VM별 키를 사용합니다.

기존 로컬 `terraform.tfvars` 값은 계속 사용합니다. 외부에서 ALB에 접속해야 하면 해당 VM의 로컬 입력에 `edge_ipv4_cidrs`를 지정합니다. 비어 있으면 외부 접속이 닫힙니다.

## 도메인으로 HTTPS 접속

서비스를 배포한 스택의 개인 Terraform 입력에 아래 두 값을 넣습니다. Route 53 공개 호스팅 영역은 같은 AWS 계정에 미리 만들어 두고, 도메인의 DNS를 그 영역으로 위임해야 합니다.

```hcl
public_hostname = "app.example.com"
dns_zone_id     = "Z0123456789ABCDEFGHIJ"
```

Terraform 계획을 확인하고 적용하면 ACM 인증서 발급과 DNS 검증을 거쳐 기존 공개 ALB의 HTTPS 리스너 및 Route 53 별칭을 설정합니다. 발급과 DNS 반영이 끝나면 `public_url`에 표시된 주소로 접속합니다. ALB 접속 허용 IP도 확인하세요. `alb_certificate_arn`을 지정하면 해당 인증서를 사용합니다.


## PostgreSQL 이중화

기본 배치에서는 A의 `db-a`가 Primary로 시작하고, C의 `db-c`가 Standby로 복제합니다. etcd witness는 장애조치 투표에 참여합니다. 서비스 가동 단계에서 Ansible이 Patroni와 PostgreSQL을 구성하고, API는 내부 NLB에 연결된 `db-writer` 주소로 현재 Primary에 접속합니다.

기존 단일 DB에 데이터가 있다면 전환 계획과 백업·복구 절차를 확인한 뒤 적용하세요. 기존 구성을 유지하려면 개인 입력에 `enable_database_ha = false`를 지정합니다.

## 모니터링

기본 구성에서 모니터링 EC2는 첫 부팅에 Docker 이미지를 내려받아 Prometheus, Grafana, Loki를 실행합니다. Alertmanager와 EC2 복구 서비스도 함께 시작합니다. Grafana에는 Prometheus와 Loki 데이터 소스가 등록됩니다. Web·API·DB와 모니터링 EC2는 부팅 시 OS를 확인해 Ubuntu에서 `apt-get`으로 Telegraf를 설치합니다. 서비스 로그는 B의 Loki로 보냅니다. etcd witness의 부팅 설정에는 Telegraf 설치가 없습니다.

모니터링은 witness 전용 라우팅 테이블과 Regional NAT를 사용합니다. 기본 서브넷은 `10.91.32.0/24`입니다. 기존 A·C 모니터링 입력은 HA에서 무시합니다. 대역이 겹치면 `monitoring_cidrs = { b = "10.91.40.0/24" }`처럼 지정하세요. 빈 맵은 모니터링을 끕니다. HA를 끄면 기존 AZ별 배치를 유지합니다. B 장애 시 지표·로그 수집과 자동 복구가 중단될 수 있습니다.

Telegram 알림은 부팅 전에 같은 리전의 SSM Parameter Store에 `/albatross-amazon/telegram/bot-token`과 `/albatross-amazon/telegram/chat-id`를 SecureString으로 등록하세요. 채팅 ID는 쉼표로 구분합니다. 경로는 `telegram_ssm_prefix`로 변경하고 빈 문자열로 비활성화합니다. 일반 Ubuntu는 관리 API의 자동 등록 대상에서 제외됩니다.

기존 스택에서는 적용 전에 모니터링 EC2와 서브넷이 계획에 추가되는지 확인하세요. 기존 서비스 EC2는 서비스 가동 단계에서 Telegraf를 준비해야 할 수 있습니다. 관리 웹의 서비스 아이콘은 Nginx·FastAPI·PostgreSQL이 배포되고 응답이 확인된 뒤 표시됩니다.

## 웹에서 DB 백업 보존하기

웹에서 새 VPC를 만들 때 DB 백업을 켜면 버킷과 설정은 [별도 Terraform 상태](../README.md#db-백업의-보존-기간)에 저장합니다. **인프라 삭제** 후에도 백업을 다시 쓸 수 있습니다. **스택 삭제**에서 영구 삭제를 승인하면 모든 버전과 버킷이 사라집니다. 이 구성에서는 `enable_db_backups`의 기본값이 `false`입니다.

[팀 구성 비교와 공통 입력](../README.md#구성별-팀-공통-입력) · [서비스 가동과 응답 확인](../../ansible/deployment/README.md)
