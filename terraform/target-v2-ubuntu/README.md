# target-v2-ubuntu

[장애 시연](../../docs/operations/failover-demo.md)을 위해 Web·FastAPI·DB 서버마다 한 대만 중지하는 FIS 템플릿을 준비합니다. 중지된 EC2는 AZ B 모니터링 서버의 Grafana와 `recovery.py`가 감지해 다시 켭니다. 계획에 전용 IAM 역할과 정책도 포함됩니다. 시연 리소스가 필요 없으면 첫 적용 전에 `enable_failover_demo = false`로 설정하세요.

이 폴더는 [target-v2-amazon](../target-v2-amazon/README.md)과 같은 V2 AWS 인프라를 Ubuntu Server 24.04 LTS(amd64)로 만듭니다. 네트워크, 로드밸런서, Patroni·etcd DB, 모니터링, 자동 복구, Telegram 알림, DB 백업, 도메인 HTTPS 자동화는 Amazon 구성과 같습니다. 다른 점은 운영체제에 딸린 부분뿐이며 3장에 목록을 정리했습니다.

운영 절차(Telegram 알림 켜기, 모니터링 점검, 자동 복구 시험, 문제 해결)는 Amazon 구성과 똑같이 동작하므로 [target-v2-amazon 안내서](../target-v2-amazon/README.md)를 따릅니다. 이름이 다른 값은 3장 표를 보고 바꿔 읽으세요.

## 1. 한눈에 보기

| 항목 | 기본값 |
|---|---|
| 리전과 가용 영역 | 서울(`ap-northeast-2`). 서비스는 A·C, etcd witness와 모니터링은 B |
| EC2 8대 | Web 2, API 2, DB 2(Primary·Standby), etcd witness 1, 모니터링 1 |
| 로드밸런서 | 공개 ALB 1개(HTTPS 443), DB writer용 내부 NLB 1개 |
| 원격 접속 | AWS Systems Manager(SSM). SSH 사용자 `ubuntu` |
| VPC 대역 | `10.92.0.0/16` (`team.auto.tfvars`) |

```text
사용자 → 공개 ALB(443) ┬ 기본 경로      → Web EC2 (A, C)
                      └ /api, /api/*   → API EC2 (A, C) → DB NLB → 현재 Primary
etcd 투표: DB A + DB C + witness B
모니터링 B 1대: Prometheus·Grafana·Loki·recovery.py, A·C의 지표·로그를 받고 꺼진 EC2를 다시 켬
```

공개 ALB 하나가 `/api`와 `/api/*` 요청을 API EC2로 바로 보냅니다. 내부 API 로드밸런서와 ECS(Fargate) HAProxy는 없습니다.

Terraform은 네트워크와 서버만 만듭니다. Nginx, API 앱, PostgreSQL, Patroni, etcd는 Ansible이 설치합니다. 서비스를 배포하기 전에는 ALB가 502나 503을 돌려줄 수 있습니다.

## 2. 실행

### 웹에서 실행

**운영 현황 → 스택 추가**에서 이름과 리전을 정하고 스택을 만듭니다. **인프라 구성**에서 `target-v2-ubuntu`를 고른 뒤 **계획 확인**을 눌러 리소스를 검토하고 승인합니다. 처음 만들 때는 계획에 삭제나 교체가 없어야 합니다.

준비할 것은 Amazon 구성과 같습니다(Amazon 안내서 3장).

- **SSH 공개 키:** 팀 설치 프로그램이 만든 `/opt/albatross/team-terraform.pub`를 자동으로 찾습니다.
- **ALB 접속 허용 IP:** 관리 VM의 개인 입력 파일에 `edge_ipv4_cidrs`로 적습니다. 비워 두면 ALB 접속이 모두 닫힙니다.
- **Telegram 알림(선택)** · [VM의 두 환경변수](../../docs/operations/team-install.md#telegram-알림-설정)를 설정하면 새 모니터링 서버를 만들 때 관리 API가 SSM에 저장합니다. Amazon과 같은 계정·리전에서 기본 경로 `/albatross-amazon/telegram`을 공유합니다. 이미 SSM에 등록했다면 두 변수를 비워 둡니다. 기존 서버는 첫 부팅 이후 새 값을 자동으로 읽지 않습니다.

새 DB 백업 버킷 이름은 `team.auto.tfvars`의 `albatross-db` 접두사로 시작합니다. 웹에서 VPC를 지워도 버킷은 남습니다. 같은 스택을 다시 구성하면 그 버킷을 이어 씁니다. 서비스를 가동하면 최신 백업도 [자동으로 복원](../../ansible/docs/db-operations.md#재구성한-patroni의-자동-복원)합니다. [DB 백업 운영 가이드](../../ansible/docs/db-operations.md#patroni의-s3-백업)

### Terraform CLI에서 실행

AWS CLI에 로그인한 관리 서버에서 Terraform 1.11 이상 2.0 미만으로 이 디렉터리에서 실행합니다.

```bash
terraform init
terraform validate
terraform plan -var='aws_region=ap-northeast-2' -var='project=albatross-ubuntu'
```

개인 입력 파일(`*.tfvars`), 키, state, 저장한 Plan은 관리 VM에만 둡니다.

### 도메인으로 HTTPS 접속

개인 입력 파일에 아래 두 값을 함께 적으면 ACM 공개 인증서 발급, DNS 검증, ALB 별칭 레코드 생성까지 Terraform이 처리합니다. Route 53 공개 호스팅 영역은 같은 AWS 계정에 미리 만들어 둡니다.

```hcl
public_hostname = "ubuntu.example.com"
dns_zone_id     = "Z0123456789ABCDEFGHIJ"
```

두 값이 비어 있으면(기본값 `null`) Terraform이 자체 서명 인증서를 만들어 ACM에 올립니다. 그래서 브라우저에 경고가 뜨는 것은 정상입니다. `alb_certificate_arn`을 지정하면 그 인증서를 씁니다.

## 3. Amazon 구성과 다른 점

코드에서 OS 전용 부분은 각 파일 맨 위에 `[Ubuntu 전용]` 주석으로 표시해 두었습니다.

| 항목 | target-v2-amazon | target-v2-ubuntu | 파일 |
|---|---|---|---|
| AMI 조회 | SSM 공개 파라미터(Amazon Linux 2023) | `aws_ami`로 Canonical의 최신 Ubuntu 24.04 LTS 조회 | `auto-defaults.tf` |
| 기본 SSH 사용자 | `ec2-user` | `ubuntu` | `variables.tf`, `target-variables.tf` |
| 기본 프로젝트 이름 | `albatross-amazon` | `albatross-ubuntu` | `variables.tf` |
| VPC·서브넷 기본 대역 | `10.40.0.0/16` | `10.92.0.0/16` (기존 Ubuntu V2 값 유지) | `variables.tf`, `target-variables.tf`, `team.auto.tfvars` |
| 사설 DNS 도메인 | `amazon.albatross.test` | `ubuntu-v2.albatross.test` | `team.auto.tfvars` |
| 첫 부팅 APT 설정 | 해당 없음 | Telegraf와 모니터링 설치 전에 Ubuntu 미러를 HTTPS로 전환 | `telegraf/setup.sh`, `target-monitoring.tf` |
| Telegraf 설치 | OS 감지 후 dnf로 설치 | OS 감지 후 apt-get과 InfluxData 서명 키링으로 설치 | `telegraf/setup.sh` |
| 모니터링 서버 패키지 | `dnf install docker` | `apt-get install docker.io xfsprogs` | `monitoring/setup.sh.tftpl` |
| 모니터링 서버 AWS CLI | AMI에 기본 포함 | AWS 공식 설치 파일(x86_64/aarch64)로 `/usr/local/aws-cli`에 설치하고 `/usr/local/bin/aws` 링크 생성 | `monitoring/setup.sh.tftpl` |
| 모니터링 데이터 디스크 | `/dev/sdf` | `/dev/disk/by-id/nvme-Amazon_Elastic_Block_Store_<볼륨ID>` | `monitoring/setup.sh.tftpl`, `target-monitoring.tf` |
| SSM 에이전트 | AMI에 기본 포함 | AMI에 snap으로 기본 포함(설치 코드 없음) | `ssm.tf` |

APT 저장소 주소를 바꾸는 까닭은 보안 그룹입니다. 프라이빗 EC2의 외부 연결은 TCP 443만 열려 있는데 Ubuntu 기본 미러는 `http`(80)를 씁니다. 리전 미러 주소(`<리전>.ec2.archive.ubuntu.com`)는 그대로 두고 프로토콜만 바꿉니다.

## 4. 모니터링 서버를 AZ B 한 대로 줄였습니다

AZ A·C에 한 대씩 두던 모니터링 서버를 **AZ B(etcd witness와 같은 구역) 한 대**로 줄였습니다. 지표·로그·대시보드·알림은 예전과 같습니다. AZ A·C의 Web·API·DB 지표와 로그는 모두 이 서버로 모입니다. 모니터링 서브넷은 기본 `10.92.32.0/24`, 서버 IP는 `10.92.32.10`입니다. 다른 대역은 `target_architecture.monitoring_cidr`에 적습니다. 예전 입력값 `monitoring_cidrs`가 남아 있어도 계획은 만들어집니다. 그 값은 쓰지 않습니다.

- **이미 만든 스택은 인프라 삭제 후 다시 만들어야 합니다.** Web·API·DB의 로그 전송 주소는 첫 부팅 때 정해집니다. 그런데 Terraform은 이미 만든 서버의 부팅 설정 변경을 무시합니다. 적용만 하면 기존 서버가 사라진 A·C 모니터링으로 로그를 계속 보냅니다. 다시 만들어도 앱 DB는 자동 백업과 복원으로 유지됩니다. 예전 모니터링 서버의 지표(15일)와 로그(7일)는 사라집니다. 적용만 했을 때의 계획은 추가 5개, 변경 0개, 삭제 20개입니다.
- **모니터링 서버 자신이 멈추면 자동으로 되살릴 서버가 없습니다.** 예전에는 A·C가 서로를 다시 켰습니다. `monitoring-b`가 멈추면 AWS 콘솔에서 직접 시작하세요.
- **AZ B 장애는 etcd witness와 모니터링 서버에 함께 영향을 줍니다.** DB는 etcd 3대 중 2대(AZ A·C)로 계속 동작합니다. 다만 AZ B가 복구될 때까지 지표·로그·알림과 자동 복구는 멈춥니다.

## 5. 주의사항

- **AWS CLI를 snap으로 설치하지 마세요.** `recovery.py`는 `DynamicUser` systemd 서비스(읽기 전용 파일 시스템, 권한 제한)로 도는데, 이 안에서는 snap-confine이 실행되지 않습니다. 그러면 EC2 조회가 실패하고 Prometheus의 Telegraf 대상이 0개가 되어, 콘솔의 서버 지표와 서비스 상태가 "첫 수집 대기"에 머뭅니다.
- **모니터링 user data 여유가 적습니다.** 모니터링 서버로 보내는 cloud-init은 압축 후 16KB가 한도입니다. Ubuntu는 AWS CLI 설치와 APT 설정이 더해져 Amazon보다 큽니다. 그래서 `recovery.py` 사본에서는 줄 끝 주석과 빈 줄도 뺍니다. 2026-12-17 기준 크기는 21,140자로, 한도 21,800자까지 약 660자가 남았습니다(CPU·메모리 Telegram 알림을 넣기 전 20,516자). `monitoring/` 파일을 늘리면 `terraform test`의 `ubuntu_boot.tftest.hcl`이 먼저 실패하고 계획 단계의 사전 조건도 막습니다. 설명은 단독 주석 줄로 적으세요. 단독 주석 줄은 서버 사본에서 빠집니다.
- **`monitoring/` 파일을 바꾸면 모니터링 서버가 교체됩니다.** 웹 콘솔은 교체가 들어간 적용을 막습니다. 이미 만든 환경은 지우고 다시 만드는 편이 가장 간단합니다.
- **서비스 EC2는 부팅 설정이 바뀌어도 교체되지 않습니다.** `ami`, `user_data`는 변경을 무시합니다.
- **재구성 직후 SSM 미등록은 부팅 때 자동으로 처리합니다.** 인프라를 새로 만든 직후 EC2 8대 중 1대가 SSM에 등록되지 않을 때가 있었습니다. Terraform이 IAM 역할과 인스턴스 프로파일을 만들자마자 EC2가 켜지면 SSM Agent가 자격 증명을 받지 못해 첫 등록에 실패합니다(`unable to acquire credentials`). 그 뒤로는 재시도 간격이 길어져 한참 Offline으로 남습니다. 웹은 "배포 대상 확인 중"에서 멈추고 서비스 가동과 삭제 전 DB 백업도 막혔습니다. 지금은 Web·API·DB와 etcd witness가 첫 부팅 때 `boot/ssm-ready.sh`를 별도 systemd 단위(`albatross-ssm-ready`)로 실행합니다. 이 스크립트는 IMDS에서 인스턴스 프로파일 자격 증명이 나올 때까지 10초마다, 최대 10분 동안 확인합니다. 자격 증명이 확인되면 SSM Agent를 한 번 재시작합니다. 10분이 지나도 자격 증명이 없으면 재시작하지 않고 끝내므로 부팅이나 Telegraf 설치를 막지 않습니다. 결과는 서버의 `/var/log/albatross-ssm-ready.log`와 `journalctl -t albatross-ssm-ready`에 남고 자격 증명 값은 기록하지 않습니다. 등록 상태는 `aws ssm describe-instance-information --region ap-northeast-2 --query "InstanceInformationList[].[InstanceId,PingStatus]" --output table`로 봅니다. 첫 부팅 설정이라 이미 만든 스택에는 인프라 삭제 후 다시 만들어야 적용됩니다. 모니터링 서버는 부팅 설정을 바꾸면 교체되므로 넣지 않았습니다.

## 6. 테스트

```bash
terraform fmt -check -recursive
terraform validate
terraform test
```

`tests/database_backup.tftest.hcl`은 Amazon 구성과 같은 백업 버킷 테스트입니다. 이 테스트는 SSH 공개 키 파일(`/opt/albatross/team-terraform.pub`)이나 개인 입력이 있는 환경에서 통과합니다. 키가 없는 곳에서는 `terraform test -var 'ssh_public_key=ssh-ed25519 AAAA... test'`처럼 테스트용 공개 키를 넘깁니다. `tests/ubuntu_boot.tftest.hcl`은 Ubuntu 전용 부팅 설정(user data 크기, APT HTTPS, `ubuntu` 사용자, Telegram 경로)을 확인합니다. `tests/ssm_ready.tftest.hcl`은 서비스·etcd EC2의 user data에 `ssm-ready.sh`와 runcmd 줄이 들어가는지 확인합니다. `tests/monitoring_az_b.tftest.hcl`은 모니터링이 AZ B에 한 대만 있는지, 그 서브넷이 기존 서브넷과 겹치지 않는지, 모든 서비스 EC2가 이 서버로 로그를 보내는지 확인합니다. `tests/telegram_resource.tftest.hcl`은 CPU·메모리 Telegram 규칙 2개의 기준(65 초과, `for: 10s`)과, 서버(`name`)마다 묶는 resource 알림 길을 확인합니다.

## 7. 파일

| 파일 | 하는 일 |
|---|---|
| `variables.tf`, `auto-defaults.tf` | 공급자, 입력값과 기본값, AMI 조회, SSH 공개 키 찾기 |
| `network.tf` | VPC, 서브넷, 라우팅, NAT, 자체 서명 인증서, 선택적 Client VPN |
| `services.tf`, `ssm.tf` | 서비스 EC2, 보안 그룹, 공개 ALB와 `/api` 경로 규칙, SSM 권한 |
| `public-dns.tf` | 도메인 HTTPS 자동화(ACM 인증서, DNS 검증, ALB 별칭 레코드) |
| `database-backup.tf` | DB 사설 DNS, S3 백업 버킷과 접근 권한. 백업 작업 자체는 Ansible 담당 |
| `telegraf.tf`, `telegraf/`, `boot/` | 서비스 EC2와 etcd witness의 Telegraf 첫 부팅 설치, Loki 로그 전송, SSM Agent 재시작(`boot/ssm-ready.sh`) |
| `telegram-path.tf` | Telegram 설정을 읽을 Parameter Store 경로 |
| `target-variables.tf`, `target-network.tf`, `target-security.tf` | V2 입력 검증, AZ B의 witness·모니터링 서브넷, 서버 간 포트 규칙 |
| `target-database.tf` | DB writer NLB, `db-writer` 사설 DNS, etcd witness EC2 |
| `target-monitoring.tf`, `monitoring/` | AZ B의 모니터링 EC2 1대, 데이터 EBS, Prometheus·Grafana·Loki·recovery.py 설정 |
| `outputs.tf`, `target-outputs.tf` | 웹 콘솔과 Ansible이 읽는 출력(인벤토리, ALB, DB writer 주소, Loki 주소) |
| `team.auto.tfvars` | 팀 공통 입력(VPC 대역, 사설 도메인, 백업 버킷 접두사) |
| `tests/` | `terraform test` 테스트 |
| `.terraform.lock.hcl` | 공급자 버전 고정(aws, tls, http). `http`는 Amazon 구성과 같은 이유로 선언만 남겨 둡니다. |
