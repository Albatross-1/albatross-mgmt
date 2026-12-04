# target-v2-ubuntu

Albatross의 V2 AWS 인프라를 Ubuntu Server 24.04 LTS amd64로 구성합니다. Terraform은 Albatross 관리 VM에서 실행되고, Ubuntu EC2는 AWS에 생성됩니다. 기존 관리 VM이 Rocky Linux여도 이 구성을 실행할 수 있습니다.

## 1. 한눈에 보기

| 항목 | 기본 예제 |
|---|---|
| 리전과 가용 영역 | 서울(`ap-northeast-2`), A·C에 서비스 배치, B에 etcd witness 배치 |
| EC2 9대 | Web 2대, API 2대, DB 2대, etcd witness 1대, 모니터링 2대 |
| 로드밸런서 | 공개 ALB, API용 내부 ALB, DB용 내부 NLB |
| API 프록시 | ECS Fargate의 HAProxy 작업 2개 |
| 원격 접속 | AWS Systems Manager(SSM), Ubuntu SSH 사용자 `ubuntu` |
| 공개 ALB | 기본 HTTP 80, 인증서를 설정하면 HTTPS 443 |

```text
사용자 → 공개 ALB → Web EC2 (A, C)
                        └─→ 내부 ALB → Fargate HAProxy → API EC2 (A, C)
                                                              └─→ DB NLB → 현재 Primary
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
| `target-internal-api.tf` | 내부 ALB와 HAProxy로 정상 API 노드에 요청 분배 |
| `target-database.tf` | DB writer NLB와 사설 DNS, etcd witness EC2 |
| `target-monitoring.tf`, `monitoring/` | 모니터링 EC2 2대, 데이터 EBS, 첫 부팅 스크립트와 알림 규칙 |
| `outputs.tf`, `target-outputs.tf` | ALB 주소, 서버 ID·IP, DB writer 주소와 Ansible용 출력 |
| `dedicated-ingress.tf`, `legacy-failover.tf`, `az_priority.py` | 기존 인그레스와 AZ 전환 기능. V2에서는 두 기능을 끔 |
| `terraform.tfvars.example`, `install.sh`, `mon.sh` | 팀 입력 예시, 실습용 인증서 준비, 모니터링 점검 |

`target_architecture`를 설정하면 V2 자원이 켜집니다. 같은 VPC 안에 서로 겹치지 않는 서브넷을 지정하고, 기존 DB의 반대 AZ에 `db_standby` 노드 1대를 추가하세요. Witness는 서비스가 쓰는 두 AZ와 다른 AZ에 둡니다. V2에서는 Regional NAT와 SSM을 켜고 `enable_az_priority`와 `enable_dedicated_ingress`를 끕니다.

## 3. 처음 실행하기

### 공통 입력 준비

관리 VM에서 `terraform/target-v2-ubuntu`로 이동해 [공통 입력 예시](terraform.tfvars.example)를 복사합니다. 기존 `terraform.tfvars`나 자동으로 로드되는 `*.auto.tfvars.json`이 있으면 해당 파일을 사용하세요.

```bash
cp -n terraform.tfvars.example terraform.tfvars
```

로컬 입력에 사용할 리전과 세 AZ, 관리 VM의 워크로드 SSH 공개 키, ALB에 접속할 공인 IPv4 CIDR을 채웁니다. 팀 설치의 기본 공개 키는 저장소 루트 기준 `deploy/ops/ssh/team-terraform.pub`입니다. 한 PC만 허용하려면 공인 IPv4에 `/32`를 붙입니다. 서울 리전에서 Canonical Ubuntu 24.04 AMI를 조회하는 예입니다. 다른 리전은 `--region`을 변경하세요.

```bash
aws ssm get-parameter --region ap-northeast-2 \
  --name /aws/service/canonical/ubuntu/server/noble/stable/current/amd64/hvm/ebs-gp3/ami-id \
  --query 'Parameter.Value' --output text
```

조회한 AMI를 예제의 `instances` 6곳과 `target_architecture.ami_id`에 입력합니다. 모니터링 인스턴스 유형을 바꿀 때는 EBS를 NVMe 장치로 제공하는 Nitro 인스턴스를 사용하세요.

### Albatross 웹에서 실행

웹에서 새 스택에 이 템플릿을 연결하려면 공통 입력을 준비한 뒤 **운영 현황 → VPC 추가**에서 구성으로 `target-v2-ubuntu`를 선택합니다. 웹에 등록한 리전과 로컬 입력의 리전·AZ·AMI를 맞추고 VPC 대역을 확인하세요. **인프라 구성 → 계획 확인**에서 변경 내역을 검토한 뒤 승인합니다.

기존 팀 설치에서 **AWS 로그인 → Terraform 실행 대상 준비**로 등록한 **Ubuntu 24.04 v2** 스택은 이미 생성된 실행 입력과 state를 사용합니다. 이 스택에서는 **기본 구성** 또는 **Git 작업 트리**를 선택할 수 있습니다.

### Terraform CLI에서 실행

AWS CLI에 로그인한 관리 서버에서 Terraform 1.11 이상 2.0 미만을 준비합니다. 앞에서 채운 `terraform.tfvars`의 예제 프로젝트명은 `albatross-ubuntu-v2`입니다.

```bash
terraform init
terraform validate
terraform plan
```

HTTPS를 사용할 때는 `alb_certificate_arn`에 같은 리전의 ACM 인증서를 지정하거나 `lab_certificate_directory`에 준비한 실습용 인증서 디렉터리를 지정합니다. 실제 `.tfvars`, 인증서·키, state와 저장된 Plan은 관리 VM에 보관합니다.

## 4. 모니터링과 장애 처리

첫 부팅에 cloud-init이 Ubuntu 패키지 저장소를 HTTPS로 맞추고, 모니터링 노드에 Docker, AWS CLI, Python과 XFS 도구를 설치합니다. 볼륨 ID로 데이터 EBS를 찾아 `/data`에 마운트하고 Prometheus, Alertmanager 및 복구 서비스를 실행합니다. Prometheus 데이터 보관 기간은 15일입니다.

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

Ubuntu V2에서 `terraform validate`를 통과했습니다. 등록된 Ubuntu 스택의 빈 상태를 복사해 실제 AWS 계정으로 Plan을 실행한 결과, 리소스 생성 145개, 변경 0개, 삭제 0개였습니다. 실제 EC2 부팅, 서비스 배포 및 장애 전환 시험은 별도 검증이 필요합니다.
