# Albatross Terraform 스택

Albatross가 AWS 인프라를 구성할 때 사용하는 Terraform 소스입니다. `amazon/`은 Amazon Linux 2023용이고 `ubuntu/`는 Ubuntu 24.04용입니다. 관리 웹에서 스택을 처음 구성하면 설치기가 이 소스를 바탕으로 `deploy/ops/terraform/`에 스택별 작업 디렉터리를 준비합니다.

Terraform 1.17.2에서 구성을 확인하려면 아래처럼 실행합니다. Ubuntu를 확인할 때는 `amazon`을 `ubuntu`로 바꿉니다.

```sh
terraform -chdir=amazon init -backend=false -lockfile=readonly
terraform -chdir=amazon validate
```

실제 AWS 적용에는 대상 계정의 AWS 프로필, `variables.tf`에 맞춘 입력 파일과 해당 스택의 기존 상태가 필요합니다. 입력 파일과 상태, 인증서·키는 운영 VM의 승인된 경로에서 관리합니다.

운영 Amazon Linux와 Ubuntu는 `enable_ssm_management = true`, `client_vpn = null`로 구성합니다. 사설 EC2의 SSM Agent는 Regional NAT 또는 SSM용 VPC 엔드포인트로 AWS에 연결합니다. 관리 VM은 Terraform에 등록된 EC2에만 세션을 열어 배포, 지표, 로그, DB 복구에 사용합니다.

## target-v2-amazon 처음 실행하기

`terraform.tfvars`와 `certs/`는 개인 설정이라 저장소에 없습니다. 각자 관리 서버의 이 폴더에서 한 번 만듭니다.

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


## Albatross 고가용성 시험 결과 (2026-12-01 ~ 12-02, KST)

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
