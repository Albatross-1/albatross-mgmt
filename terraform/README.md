# target-v2-amazon

Albatross 프로젝트의 AWS 인프라를 만드는 Terraform 구성입니다. 웹 콘솔에서 **인프라 구성**을 누르면 네트워크와 서버가 만들어지고, 모니터링 서버는 Prometheus와 Alertmanager를 스스로 실행합니다. 팀 `terraform/amazon`을 복사해 확장했습니다.

## 1. 한눈에 보기

| 항목 | 내용 |
|---|---|
| 리전 | ap-northeast-2, 가용 영역 A·C (B는 etcd 투표용) |
| EC2 9대 | Web 2, API 2, DB 2, etcd witness 1, 모니터링 2 |
| 로드밸런서 | 공개 ALB(HTTPS 443), 내부 ALB, DB용 내부 NLB |
| 컨테이너 | Fargate HAProxy 2개 (API 요청 분배) |
| 자동 실행 | **모니터링 서비스만** |
| 직접 배포 필요 | Nginx, API, PostgreSQL, Patroni, etcd (이 폴더에 없음) |

```text
사용자 ─HTTPS 443─> 공개 ALB ─> Web EC2 (A, C)
                                  └─> 내부 ALB ─> HAProxy (Fargate) ─> API EC2 (A, C)
                                                                        └─> DB NLB ─> PostgreSQL (현재 Primary)
etcd 투표: DB A + DB C + witness(B)
모니터링 A <──> 모니터링 C : 서로 감시, 중지된 EC2 재시작
```

서비스를 배포하기 전에는 웹 주소에서 **502/503이 나오는 것이 정상**입니다.

### 용어
| 용어 | 뜻 |
|---|---|
| ALB / NLB | 요청을 여러 서버로 나누는 AWS 로드밸런서 (ALB는 웹 요청, NLB는 DB 연결) |
| 가용 영역(AZ) | 한 리전 안에서 서로 분리된 데이터센터 구역 |
| etcd / Patroni | DB 중 누가 Primary인지 정하고 전환하는 도구 |
| Prometheus | 상태를 수집하고 장애인지 **판단** |
| Alertmanager | 장애 알림을 받아 **전달** |
| SSM | SSH 포트를 열지 않고 서버에 접속하는 AWS 기능 |

## 2. 폴더 구조와 파일 설명

처음 읽는다면 `terraform.tfvars.target.example` → `target-variables.tf` → `network.tf` → `services.tf` → `target-*.tf` 순서를 추천합니다. Terraform은 폴더의 `.tf` 파일을 모두 합쳐 읽으므로 파일 순서가 실행 순서는 아닙니다.

### 기본 구성 (팀 코드 기반)
| 파일 | 하는 일 |
|---|---|
| `variables.tf` | Terraform·AWS 설정과 기본 입력값(계정, 영역, 서버 목록, 접속 IP 등) 정의 |
| `network.tf` | VPC, 서브넷, 라우팅, NAT, 인증서 등록. VPN은 설정했을 때만 생성 |
| `services.tf` | Web·API·DB EC2, SSH 공개키, 보안 그룹, 공개 ALB |
| `database-backup.tf` | DB 사설 DNS, 백업용 S3 버킷과 권한, S3 전용 통로. **백업 실행 작업은 없음** |
| `ssm.tf` | 서버에 SSM으로 접속하기 위한 IAM 역할 |
| `outputs.tf` | 서버 ID·IP·ALB 주소 등 콘솔과 Ansible이 읽는 결과값 |

### 새 구성 (`target-*.tf`)
`terraform.tfvars`의 `target_architecture` 값이 있을 때 만들어집니다.

| 파일 | 하는 일 |
|---|---|
| `target-variables.tf` | 새 구성의 입력값, 잘못된 값을 막는 검사, 모니터링 서버 고정 IP 계산 |
| `target-network.tf` | etcd witness용 서브넷(B)과 모니터링 서브넷(A·C) |
| `target-security.tf` | 서버 사이에 필요한 포트만 허용하는 규칙 |
| `target-internal-api.tf` | 내부 ALB와 Fargate HAProxy. API 상태를 검사하며 요청 분배 |
| `target-database.tf` | DB NLB(현재 Primary에만 연결), `db-writer` DNS, etcd witness EC2 |
| `target-monitoring.tf` | 모니터링 EC2 2대, 별도 EBS, IAM 권한, 부팅 때 실행할 파일 전달 |
| `target-outputs.tf` | 새 구성의 주소·서버 정보, 점검 대상 목록 |

### 현재 설정에서 사용하지 않는 파일
| 파일 | 설명 |
|---|---|
| `dedicated-ingress.tf` | 이전 방식: 공개 ALB 뒤에 별도 HAProxy 배치 (`enable_dedicated_ingress=false`) |
| `legacy-failover.tf` | 이전 방식: 영역 우선순위 전환 (`enable_az_priority=false`) |
| `az_priority.py` | 위 영역 전환에 쓰는 Lambda 코드 |

새 구성은 위 두 옵션을 켜면 검사에서 거절합니다. 파일 안의 다른 설정이 참조하므로 임의로 삭제하지 마세요.

`target-security.tf`의 9273 포트 규칙은 서버 지표 수집기(Telegraf)용이며, 현재 구성은 수집기를 설치하지 않습니다.

### 실행·설정 파일
| 파일 | 하는 일 |
|---|---|
| `terraform.tfvars.target.example` | 설정 파일 예시 (가짜 값) |
| `install.sh` | `terraform.tfvars`와 자체 서명 인증서 생성. AWS 자원은 만들지 않음 |
| `mon.sh` | 모니터링 점검(`check`), 재시작 시험(`test`), 화면 연결(`ui`) |
| `terraform.tfvars` | 개인 설정. 직접 생성하며 **Git 제외** |
| `certs/` | 인증서와 개인키. 자동 생성하며 **Git 제외** |

## 3. 모니터링 (`monitoring/`)

이 폴더의 파일은 Terraform이 모니터링 EC2에 전달합니다. `.tftpl`은 IP 같은 값을 채워 넣는 틀입니다.

| 파일 | 하는 일 |
|---|---|
| `setup.sh.tftpl` | 첫 부팅 때 실행: Docker 설치, EBS를 `/data`에 연결, 서비스 시작 |
| `prometheus.service.tftpl` | Prometheus 컨테이너 실행 설정 (데이터 15일 보관) |
| `prometheus.yml.tftpl` | 15초마다 무엇을 수집하고 알림을 어디로 보낼지 설정 |
| `rules.yml` | 어떤 상태를 장애로 볼지 정한 규칙 |
| `alertmanager.service.tftpl` | Alertmanager 컨테이너 실행, 2대를 하나의 묶음으로 연결 |
| `alertmanager.yml` | 알림을 복구 프로그램으로 전달, 미해결 시 5분 뒤 재전송 |
| `recovery.py` | EC2 상태를 지표로 제공하고, 알림을 받으면 서버를 시작·재부팅 |
| `albatross-recovery.service.tftpl` | `recovery.py`를 항상 실행하는 설정 |
| `status.py` | `mon.sh`가 호출하는 상태 요약 도구 |

### 장애 처리 흐름
1. `recovery.py`가 AWS에서 EC2 상태를 조회합니다.
2. Prometheus가 지표를 수집해 `rules.yml`로 판단합니다.
3. 조건이 유지되면 firing 상태가 되어 Alertmanager에 전달됩니다.
4. Alertmanager가 `recovery.py`를 호출합니다.
5. `recovery.py`가 상태를 다시 확인한 뒤 **같은 EC2**를 시작하거나 재부팅합니다.

### 알림 규칙
| 알림 | 조건 | 자동 조치 |
|---|---|---|
| `InstanceStopped` | 중지 30초 | 시작 |
| `InstanceStatusCheckFailed` | 인스턴스 검사 실패 2분 | 재부팅 |
| `SystemStatusCheckFailed` | AWS 시스템 검사 실패 2분 | 없음 (확인 필요) |
| `InstanceTerminated` | 삭제됐고 같은 이름의 서버 없음 | 없음 (Terraform으로 재구성) |
| `RecoveryNotWorking` | 중지 15분 | 없음 (직접 확인) |
| `MonitoringTargetDown` | 모니터링 대상 무응답 1분 | 없음 |
| `EC2CollectFailed` | EC2 조회 실패 2분 | 없음 |

### 자동 조치의 한계
- **일부러 중지한 서버도 다시 켜집니다.** 막으려면 EC2 태그 `AutoRecover=false`를 추가합니다.
- 같은 서버는 240초 안에 다시 조치하지 않고, 1시간에 3회로 제한합니다. 횟수는 모니터링 서버마다 따로 셉니다.
- 모니터링 2대가 모두 꺼지면 자동 복구되지 않습니다.
- Nginx·DB 같은 **프로세스 장애는 조치하지 않습니다.** EC2 상태만 봅니다.
- 권한은 EC2 조회와, `Project` 태그가 일치하는 EC2의 시작·재부팅입니다. SSM 접속용 기본 권한도 포함합니다.

## 4. 처음 실행하기

`terraform.tfvars`와 `certs/`는 저장소에 없습니다. 각자 관리 서버의 이 폴더에서 한 번 만듭니다.

### 준비
- 팀 콘솔 설치와 본인 AWS 계정 연결, 터미널의 AWS CLI 로그인
- SSH 키 (없으면 `ssh-keygen -t ed25519 -f ~/.ssh/albatross-amazon`)

### 설정 만들기
```bash
bash <<'RUN'
set -euo pipefail
ACC=$(aws sts get-caller-identity --query Account --output text)
AMI=$(aws ssm get-parameter --region ap-northeast-2 --query Parameter.Value --output text \
  --name /aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64)
KEY=$(cat ~/.ssh/albatross-amazon.pub)
IP=$(curl -fsS https://checkip.amazonaws.com)
sed -e "s|\"000000000000\"|\"$ACC\"|" -e "s|ami-00000000000000000|$AMI|g" \
    -e "s|REPLACE_WITH_YOUR_OPENSSH_PUBLIC_KEY|$KEY|" -e "s|203.0.113.10/32|$IP/32|" \
    terraform.tfvars.target.example > my.tfvars
bash install.sh my.tfvars
RUN
```
`IP`는 관리 서버의 공인 IP입니다. 다른 PC에서도 접속하려면 `terraform.tfvars`의 `edge_ipv4_cidrs`에 추가합니다.

### 실행
1. 웹의 **인프라 구성**에서 `target-v2-amazon` 선택
2. 계획의 **삭제 0** 확인 후 승인
3. `bash mon.sh check`

### 주의
- state는 관리 서버마다 따로 저장됩니다. **같은 AWS 계정에서는 한 명만** 생성하고, 만든 서버에서 삭제합니다.
- `terraform.tfvars`, `certs/`는 커밋하지 않습니다.
- 생성 즉시 AWS 비용이 발생합니다.

## 5. 확인과 삭제

```bash
bash mon.sh check        # 서비스·클러스터·알림 상태
bash mon.sh test web-a   # 실제로 web-a를 중지하고 재시작 확인
bash mon.sh ui a         # Prometheus·Alertmanager 화면 연결 안내
```

- `mon.sh`는 프로젝트 이름 `albatross-amazon`과 서울 리전을 기준으로 합니다.
- 삭제는 **생성한 관리 서버의 웹 콘솔**에서 합니다. 모니터링 EBS도 함께 삭제됩니다.
- 장애 시험 결과는 아래 6장에 있습니다.

## 6. 고가용성 시험 결과 (2026-12-01 ~ 12-02, KST)

- 대상: albatross-amazon (ap-northeast-2), Terraform 구성 `terraform/target-v2-amazon`
- 목적: Terraform으로 만든 인프라가 장애 상황에서 동작하는지 확인
- 시험 조건: 서비스(etcd, PostgreSQL, Nginx)는 **시험용 임시 Ansible**로 배포했고 저장소에는 포함하지 않았습니다. API는 팀 FastAPI가 아닌 시험용 대역입니다.

### 결과
| 시험 | 가장 긴 연속 중단 | DB 유실 | 판정 |
|---|---|---|---|
| Web Nginx 중지 / 강제 종료 | Web 2.0초 / 1.7초 (간헐 실패 25 / 21회) | 0 | 전환 |
| Web EC2 중지 | Web 7.0초, API 10.3초 | 0 | 전환, 재시작 90초 |
| API 중지 / API EC2 / HAProxy 작업 1개 | 0초 (GET 요청만 측정) | 0 | 전환 |
| DB 계획 전환 | 14.3초 | 0 | 정상 |
| DB 프로세스 강제 종료 | 25.0초 | 0 | 승격 |
| DB Leader EC2 중지 (정상 종료 방식) | 15.1초 | 0 | 승격 |
| DB 대기 EC2 중지 | 0.3초 | 0 | 영향 거의 없음 |
| DB 네트워크 격리 (재시험) | 40.0초 | 0 | 승격, 기존 Leader 복제 재합류 |
| etcd 1대 중지 | 0.2초 | 0 | 재시험 필요 (대기 DB 비정상 상태에서 측정) |
| etcd 2대 중지 | 45.3초 | 0 | 재시험 필요 (같은 이유), 중단은 예상 동작 |
| monitoring EC2 중지 | 서비스 영향 없음 | 0 | 재시작 103초 |
| Web 2대 Nginx 중지 | 31.8초 | 0 | 예상된 중단 |
| AZ 서버 전체 중지 (재시험, AZ C) | Web 10.3초, API 7.0초, DB 17.0초 | 0 | 전환, 재시작 100초 |

격리 시험 보고서의 "90초 시점에 Leader 없음"은 시험 도구의 조회 실패입니다. 재시험에서 Leader는 db-a에서 db-c로 바뀌었습니다.

### 발견한 문제와 해결 (Ansible 담당자 참고)
- 증상: 첫 AZ A 시험에서 DB 중단 116.2초. db-c가 승격하지 않고 db-a 복귀를 기다렸습니다.
- 원인: 시험용 `patroni.yml.j2`의 pg_hba에 로컬 복제 접속 허용이 없었습니다. 격리 시험 뒤 db-c가 타임라인 4에 머물러 복제가 멈췄습니다 (Leader는 7).
- 해결: 아래 줄을 추가하고 Patroni 설정을 다시 적용했습니다.
  `- host replication replicator 127.0.0.1/32 scram-sha-256`
- 확인: db-c가 Sync Standby / streaming / 타임라인 7 / 지연 0. 대기 DB는 `streaming`이어야 정상으로 판정해야 합니다.
- 비교 주의: 첫 시험은 AZ A, 재시험은 AZ C입니다.

### 한계
- EC2 중지는 운영체제 정상 종료라서 갑작스러운 전원 장애와 다릅니다.
- Web·API의 POST 요청 무중단은 검증하지 않았습니다.
