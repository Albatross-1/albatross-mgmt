# Albatross 관리 서버

Albatross는 VMware에 설치하는 AWS 관리 서버입니다. 팀원은 각자 VMware에 관리 서버를 설치해 본인의 AWS 계정을 연결할 수 있습니다. 한 웹에서 AWS 리소스와 비용을 확인하고 Amazon Linux 2023 또는 Ubuntu 24.04로 실습 인프라를 구성할 수 있습니다.

## 설치

인터넷과 `sudo`를 사용할 수 있는 x86-64 VM을 준비합니다. 지원 운영체제는 Ubuntu 24.04와 Rocky Linux 8/9입니다. VM에 SSH로 접속한 뒤 Git과 Ansible을 설치합니다.

- Ubuntu에서 `sudo apt-get update && sudo apt-get install -y git ansible-core`
- Rocky Linux에서 `sudo dnf install -y git ansible-core`

### 1. VM에서 관리 서버 설치

VM에서 아래 명령을 실행합니다. 설치기가 Docker를 준비하고 공개 GHCR에서 검증된 최신 웹·API 이미지를 받아 관리 서버를 시작합니다.

```sh
git clone https://github.com/Albatross-1/albatross-mgmt.git
cd albatross-mgmt
ansible-playbook -K deploy/ansible/install.yml -e team_personal_recovery=true
```

VM마다 수정할 값은 `deploy/.env`에 둡니다. `deploy/compose.yaml`을 사용해 실행하고 `MGMT_IMAGE_TAG`로 팀 이미지 버전을 고릅니다. [VM별 설정과 갱신](docs/operations/team-install.md#vm별로-수정할-설정)

### 2. 관리 웹 열기

Windows PowerShell에서 VM 접속 정보를 넣고 SSH 포워딩을 실행합니다.

```powershell
ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:8080:127.0.0.1:8080 -i "개인키_경로" "사용자@VM_IP"
```

[관리 웹](http://127.0.0.1:8080)을 열고 `albatross`로 로그인합니다. 첫 비밀번호는 VM의 `deploy/ops/secrets/console-auth/initial-password`에 있습니다. 포트 변경과 기존 VM 전환 방법은 팀 설치 가이드에 정리했습니다. [팀 설치 가이드](docs/operations/team-install.md)

### 3. AWS 계정 연결

홈, 운영 현황 또는 AWS 비용 화면에서 **AWS 로그인**을 누릅니다. 팝업에서 공식 AWS 로그인과 필요한 MFA를 마치면 관리 웹에서 AWS 정보를 볼 수 있습니다. **운영 현황**에서 스택을 고르고 **인프라 구성**을 누르면 Terraform 계획이 열립니다. [AWS 연결과 인프라 구성](docs/operations/team-install.md#3-내-aws-계정-연결)

## 기존 VM 업데이트

진행 중인 Terraform·Ansible·CCE 작업을 마치고 VM에서 실행합니다.

```sh
cd ~/albatross-mgmt && MGMT_DOCKER_SUDO=1 sh deploy/scripts/team-compose.sh update
```

Git 소스와 `deploy/.env`가 가리키는 GHCR 이미지를 갱신한 뒤 기존 Compose 프로젝트에 변경을 적용합니다. 기존 DB 볼륨과 운영 `ops`를 재사용합니다. 완료하면 기존 웹 주소와 `/api/health`를 확인하세요.

### 여러 Compose 파일로 설치한 VM의 첫 전환

기존 `deploy/.env`와 `MGMT_OPS_DIR`을 사용합니다. 설정 플레이북이 기존 설정을 옮기고 새 Compose에 필요한 디렉터리를 준비합니다. 별도 Terraform·Ansible 환경 파일을 사용했거나 예전 로컬 모니터링을 정리할 때는 먼저 [기존 설치 전환](docs/operations/team-deploy.md#기존-설치-전환)을 확인하세요.

```sh
cd ~/albatross-mgmt &&
git pull --ff-only &&
ansible-playbook -K deploy/ansible/install.yml --tags settings &&
MGMT_DOCKER_SUDO=1 sh deploy/scripts/team-compose.sh update
```

다음부터는 위의 한 줄 업데이트를 사용하세요.

## 저장소 구조

| 경로 | 관리하는 파일 |
| --- | --- |
| [`web/`](web/) | React 관리 화면과 Nginx |
| [`api/`](api/) | FastAPI와 워커 |
| [`db/`](db/) | PostgreSQL 스키마와 데모 데이터 |
| [`deploy/`](deploy/) | 관리 서버 설치, Compose, 모니터링 |
| [`terraform/`](terraform/) | Amazon Linux 2023·Ubuntu 24.04 스택 소스 |
| [`ansible/`](ansible/) | 서비스 배포, 점검, SSM 플레이북 |
| [`docs/`](docs/) | 개발 문서와 운영 절차 |

관리 화면과 API의 Docker 이미지는 각각 빌드합니다. VM별 설정, 키와 Terraform 상태는 `.gitignore`로 Git에서 제외합니다.


# 여기서부터 target-v2-ubuntu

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
| `terraform.tfvars.target.example`, `install.sh`, `mon.sh` | 입력 예제, 로컬 설정·인증서 생성, 모니터링 점검 |

`target_architecture`를 설정하면 V2 자원이 켜집니다. 같은 VPC 안에 서로 겹치지 않는 서브넷을 지정하고, 기존 DB의 반대 AZ에 `db_standby` 노드 1대를 추가하세요. Witness는 서비스가 쓰는 두 AZ와 다른 AZ에 둡니다. V2에서는 Regional NAT와 SSM을 켜고 `enable_az_priority`와 `enable_dedicated_ingress`를 끕니다.

## 3. 처음 실행하기

### 공통 입력 준비

예제에 AWS 계정 ID, 사용할 리전과 AZ, 관리용 SSH 공개키, ALB에 접속할 공인 IPv4 CIDR을 채웁니다. 한 PC만 허용하려면 해당 공인 IPv4에 `/32`를 붙입니다. 서울 리전의 Canonical Ubuntu 24.04 AMI는 다음 명령으로 확인합니다.

```bash
aws ssm get-parameter --region ap-northeast-2 \
  --name /aws/service/canonical/ubuntu/server/noble/stable/current/amd64/hvm/ebs-gp3/ami-id \
  --query 'Parameter.Value' --output text
```

조회한 AMI를 예제의 `instances` 6곳과 `target_architecture.ami_id`에 입력합니다. 모니터링 인스턴스 유형을 바꿀 때는 EBS를 NVMe 장치로 제공하는 Nitro 인스턴스를 사용하세요.

### Albatross 웹에서 실행

1. 팀 설치에서 등록한 **Ubuntu 24.04 v2** 스택을 선택합니다. 기본 AWS 프로젝트 태그는 `albatross-ubuntu-v2`, VPC 대역은 `10.92.0.0/16`이며 Terraform 상태는 스택 ID `target-v2-ubuntu`에 저장합니다.
2. **AWS 로그인 → Terraform 실행 대상 준비**를 실행합니다. 연결한 계정과 리전에서 Ubuntu 24.04 AMI와 세 가용 영역을 확인하고, 관리 VM의 워크로드 SSH 공개키를 사용합니다.
3. **운영 현황 → Ubuntu 24.04 v2 → 인프라 구성**에서 **기본 구성** 또는 **Git 작업 트리**를 선택합니다. **계획 확인**에서 생성·변경·삭제·교체 내역을 검토한 뒤 승인합니다.

### Terraform CLI에서 실행

AWS CLI에 로그인한 관리 서버에서 Terraform 1.11 이상 2.0 미만과 OpenSSL을 준비합니다. 독립 CLI 실습의 예제 프로젝트명은 `albatross-ubuntu-v2`입니다.

```bash
cp terraform.tfvars.target.example my.tfvars
# my.tfvars에 위 공통 입력의 실제 값을 채운 다음 실행
bash install.sh my.tfvars
terraform init
terraform validate
terraform plan
```

`install.sh`는 `terraform.tfvars`와 테스트용 자체 서명 인증서를 생성합니다. HTTPS는 `lab_certificate_directory` 또는 `alb_certificate_arn`을 설정하면 활성화됩니다. 개인 `.tfvars`, 인증서·키, state와 저장된 Plan은 Git에 올리지 않습니다.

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

`mon.sh`의 기본값은 `albatross-ubuntu-v2`, `ap-northeast-2`, AWS 프로필 `default`입니다. 웹에서 프로젝트 태그를 별도로 설정했다면 `ALBATROSS_PROJECT`를 해당 태그로 지정하세요. 필요하면 `AWS_REGION`과 `AWS_PROFILE`도 지정합니다. 설치 로그는 모니터링 EC2의 `/var/log/albatross-monitoring-setup.log`에 있습니다.

AWS 리소스에는 요금이 발생합니다. 웹으로 생성했다면 같은 관리 VM의 **인프라 삭제**에서 계획을 확인하고, CLI로 생성했다면 같은 디렉터리와 state로 `terraform plan -destroy`를 확인합니다. 삭제 대상에 데이터 EBS나 백업 저장소가 있는지 확인하세요.

## 6. 검증 현황

Ubuntu V2에서 `terraform validate`를 통과했습니다. 등록된 Ubuntu 스택의 빈 상태를 복사해 실제 AWS 계정으로 Plan을 실행한 결과, 리소스 생성 145개, 변경 0개, 삭제 0개였습니다. 실제 EC2 부팅, 서비스 배포 및 장애 전환 시험은 별도 검증이 필요합니다.
