# target-v2-ubuntu

Albatross의 V2 AWS 인프라를 Ubuntu Server 24.04 LTS amd64로 구성합니다. Terraform은 Albatross 관리 VM에서 실행되고, Ubuntu EC2는 AWS에 생성됩니다. 기존 관리 VM이 Rocky Linux여도 이 구성을 실행할 수 있습니다.

## 1. 한눈에 보기

| 항목 | 기본 예제 |
|---|---|
| 리전과 가용 영역 | 서울(`ap-northeast-2`), A·C에 서비스 배치, B에 etcd witness 배치 |
| EC2 9대 | Web 2대, API 2대, DB 2대, etcd witness 1대, 모니터링 2대 |
| 로드밸런서 | Web·API용 공개 ALB, DB writer용 내부 NLB |
| 원격 접속 | AWS Systems Manager(SSM), Ubuntu SSH 사용자 `ubuntu` |
| 공개 ALB | 기본 HTTP 80, 인증서를 설정하면 HTTPS 443 |

```text
사용자 → 공개 ALB ┬ 기본 경로 → Web EC2 (A, C)
                 └ /api, /api/* → API EC2 (A, C) → DB NLB → 현재 Primary
etcd 투표 구성: DB A + DB C + witness B
모니터링 A ↔ 모니터링 C: 서로 상태를 수집하고 EC2 장애에 대응
```

Terraform이 네트워크와 서버를 만들면 모니터링 서비스는 첫 부팅 때 시작합니다. Web의 Nginx, API 앱, PostgreSQL, Patroni, etcd는 별도 배포가 필요합니다. Web 서비스 배포 전에는 공개 ALB가 502 또는 503을 반환할 수 있습니다.

## 2. 폴더 구조와 입력값

| 파일 | 하는 일 |
|---|---|
| `variables.tf`, `network.tf` | AWS 공급자와 입력값, VPC, 서브넷, 라우팅, NAT 및 선택적 인증서 구성 |
| `services.tf`, `ssm.tf` | 서비스 EC2, 공개 ALB, 보안 그룹, SSM 권한 |
| `database-backup.tf` | DB 사설 DNS와 선택적 S3 백업 저장소 및 권한. 백업 작업은 별도 배포 |
| `target-variables.tf`, `target-network.tf`, `target-security.tf` | V2 입력 검증, witness·모니터링 서브넷, 서비스 간 포트 규칙 |
| `target-database.tf` | DB writer NLB와 사설 DNS, etcd witness EC2 |
| `target-monitoring.tf`, `monitoring/` | 모니터링 EC2 2대, 데이터 EBS, 첫 부팅 스크립트와 알림 규칙 |
| `telegraf.tf`, `telegraf/` | 서비스 및 모니터링 EC2의 Telegraf 첫 부팅 설치와 로그 수집 |
| `outputs.tf`, `target-outputs.tf` | ALB 주소, 서버 ID·IP, DB writer 주소와 Ansible용 출력 |
| `dedicated-ingress.tf`, `legacy-failover.tf`, `az_priority.py` | 기존 인그레스와 AZ 전환 기능. V2에서는 두 기능을 끔 |
| `team.auto.tfvars`, `auto-defaults.tf` | 새 스택의 공통 입력과 리전별 기본값 |
| `install.sh`, `mon.sh` | 실습용 인증서 준비와 모니터링 점검 |

`target_architecture`를 설정하면 V2 자원이 켜집니다. 같은 VPC 안에 서로 겹치지 않는 서브넷을 지정하고, 기존 DB의 반대 AZ에 `db_standby` 노드 1대를 추가하세요. Witness는 서비스가 쓰는 두 AZ와 다른 AZ에 둡니다. V2에서는 Regional NAT와 SSM을 켜고 `enable_az_priority`와 `enable_dedicated_ingress`를 끕니다.

## 3. 처음 실행하기

### 공통 입력과 VM별 입력

새 스택은 `team.auto.tfvars`를 자동으로 읽습니다. 선택 리전에서 Canonical이 게시한 최신 Ubuntu Server 24.04 amd64 AMI를 EC2 이미지 목록으로 조회합니다. 사용 가능한 일반 AZ 중 `a`와 `c`를 우선 선택하고, 두 AZ를 함께 쓸 수 없으면 이름순으로 두 곳을 골라 앱과 DB를 배치합니다. 남은 AZ 한 곳에는 etcd witness를 둡니다. 새 기본 구성에는 Regional NAT, SSM, DB 백업이 포함됩니다.

`edge_ipv4_cidrs`를 지정하기 전에는 ALB의 외부 IPv4 접속이 막혀 있습니다. 접속을 열 때는 VM의 비공개 `terraform.tfvars`에 허용할 CIDR을 넣으세요. 한 PC만 허용할 경우 공인 IPv4에 `/32`를 붙입니다. 관리 VM에서 설치한 공개 키는 웹 실행기에 전달됩니다. CLI로 실행할 때는 `deploy/ops/ssh/team-terraform.pub`를 사용하거나 VM의 입력 파일에 `ssh_public_key`를 지정합니다. AWS 계정 인증과 state는 각 VM에서 관리합니다.

### Albatross 웹에서 실행

**운영 현황 → VPC 추가**에서 리전과 `target-v2-ubuntu`를 선택합니다. **인프라 구성 → 계획 확인**에서 웹에 등록한 프로젝트와 리전으로 생성되는 VPC 대역과 리소스를 검토한 뒤 승인합니다.

기존 팀 설치에서 **AWS 로그인 → Terraform 실행 대상 준비**로 등록한 **Ubuntu 24.04 v2** 스택은 이미 생성된 실행 입력과 state를 사용합니다. 이 스택에서는 **기본 구성** 또는 **Git 작업 트리**를 선택할 수 있습니다.

새 DB 백업 버킷에는 `team.auto.tfvars`의 `albatross-db` 접두사가 붙습니다. AWS 계정과 스택마다 실제 버킷 이름은 달라집니다. 웹에서 VPC를 삭제해도 백업 버킷은 남으며, 같은 스택을 다시 구성할 때 이어 씁니다. 서비스 가동을 마치면 현재 Primary가 초기 백업과 매일 오전 3시(KST) 백업을 같은 버킷에 저장합니다. [DB 백업 운영 가이드](../../ansible/docs/db-operations.md#patroni의-s3-백업)

내부 API ALB를 쓰던 Ubuntu V2 스택은 기존 state로 변경 계획을 확인하세요. 공개 ALB에 API 대상 그룹과 경로 규칙이 추가되고 내부 API ALB와 Fargate HAProxy가 제거됩니다. 적용 전에 두 AZ의 API가 `/api/v1/utils/db-readiness/`에 HTTP 200을 반환하는지 확인하세요. 전환 중에는 새 대상 그룹의 상태 검사가 끝날 때까지 API 요청이 일시적으로 실패할 수 있습니다.

### Terraform CLI에서 실행

AWS CLI에 로그인한 관리 서버에서 Terraform 1.11 이상 2.0 미만을 준비한 뒤 이 디렉터리에서 실행합니다. 기존 `terraform.tfvars`에 프로젝트와 리전이 있으면 해당 값으로 `terraform plan`을 실행하세요.

```bash
terraform init
terraform validate
terraform plan -var='aws_region=ap-northeast-2' -var='project=albatross-ubuntu-v2'
```

개인 입력 파일, 인증서·키, state와 저장된 Plan은 관리 VM에 보관합니다.

## 도메인으로 HTTPS 접속

서비스를 배포한 스택의 개인 Terraform 입력에 아래 두 값을 넣습니다. Route 53 공개 호스팅 영역은 같은 AWS 계정에 미리 만들어 두고, 도메인의 DNS를 그 영역으로 위임해야 합니다.

```hcl
public_hostname = "app.example.com"
dns_zone_id     = "Z0123456789ABCDEFGHIJ"
```

Terraform 계획을 확인하고 적용하면 ACM 인증서 발급과 DNS 검증을 거쳐 기존 공개 ALB의 HTTPS 리스너 및 Route 53 별칭을 설정합니다. 발급과 DNS 반영이 끝나면 `public_url`에 표시된 주소로 접속합니다. ALB 접속 허용 IP도 확인하세요. `alb_certificate_arn`을 지정하면 해당 인증서를 사용합니다.

도메인 설정 없이 HTTPS를 사용할 때는 같은 리전의 ACM 인증서 ARN이나 `lab_certificate_directory`에 준비한 실습용 인증서 디렉터리를 지정합니다.

## 4. 모니터링과 장애 처리

모니터링 EC2는 첫 부팅에 Docker를 설치하고 Prometheus, Grafana, Loki를 시작합니다. Alertmanager와 EC2 복구 서비스도 함께 실행합니다. 데이터는 별도 EBS의 `/data`에 저장하며 Prometheus는 15일, Loki는 7일 동안 보관합니다.

Web·API·DB와 모니터링 EC2는 첫 부팅에 Telegraf를 설치합니다. etcd witness에는 설치하지 않습니다. Prometheus는 각 서버의 9273 포트에서 지표를 수집하고, 서비스 노드의 Telegraf는 같은 AZ의 Loki로 로그를 보냅니다. 설치 로그는 해당 EC2의 `/var/log/albatross-telegraf.log`에 남습니다.

기존 스택에서는 적용 전에 Terraform 계획을 확인하세요. 모니터링 EC2를 교체해 새 구성을 적용하며 데이터 EBS는 따로 유지합니다. 기존 서비스 EC2에는 서비스 가동 단계의 Telegraf 설치 절차를 계속 사용합니다.

Grafana는 `bash mon.sh ui a`로 연 SSM 터널에서 접속합니다. 초기 사용자 이름은 `admin`입니다. 초기 비밀번호는 해당 모니터링 EC2의 `/etc/albatross-mon/grafana.env`에 있습니다. Grafana에는 같은 EC2의 Prometheus와 Loki가 데이터 소스로 등록됩니다.

| 상태 | 알림 조건 | 자동 조치 |
|---|---|---|
| EC2 중지 | 30초 지속 | 시작 |
| EC2 인스턴스 상태 검사 실패 | 2분 지속 | 재부팅 |
| AWS 시스템 상태 검사 실패 | 2분 지속 | 운영자가 확인 |
| EC2 삭제 | 같은 이름의 활성 인스턴스가 없음 | Terraform으로 재구성 |
| EC2 중지 지속 | 15분 경과 | 운영자가 확인 |
| 모니터링 대상 무응답 | 1분 지속 | 지표 수집 경로 확인 |
| EC2 상태 조회 실패 | 2분 지속 | IAM 권한과 네트워크 확인 |

복구 서비스는 동일 프로젝트 태그의 EC2만 시작하거나 재부팅합니다. 의도적으로 중지할 서버에는 `AutoRecover=false` 태그를 붙이세요. Nginx·API·DB 프로세스 장애는 해당 서비스와 로드밸런서 상태를 별도로 확인합니다.

## 5. 점검과 삭제

```bash
bash mon.sh check
bash mon.sh ui a
# 테스트 환경에서만 실행하며, 확인을 입력하면 실제 web-a를 중지
bash mon.sh test web-a
```

`mon.sh`의 기본값은 `albatross-ubuntu-v2`, `ap-northeast-2`, AWS 프로필 `default`입니다. 웹에서 프로젝트 태그를 바꿨다면 실제 태그를 지정하세요. 예를 들어 `albatross-ubuntu`라면 `ALBATROSS_PROJECT=albatross-ubuntu bash mon.sh check`를 실행합니다. 필요하면 `AWS_REGION`과 `AWS_PROFILE`도 지정합니다. 설치 로그는 모니터링 EC2의 `/var/log/albatross-monitoring-setup.log`에 있습니다.

AWS 리소스에는 요금이 발생합니다. 웹으로 생성했다면 같은 관리 VM의 **인프라 삭제**에서 계획을 확인하고, CLI로 생성했다면 같은 디렉터리와 state로 `terraform plan -destroy`를 확인합니다. 삭제 대상에 데이터 EBS나 백업 저장소가 있는지 확인하세요.

## 6. 검증 현황

기존 스택의 변경 범위는 해당 스택의 state로 실행한 Plan에서 확인합니다. 적용 후 공개 ALB의 Web·API 대상 그룹에서 A·C의 대상 상태를 확인합니다.
