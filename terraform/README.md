# Albatross Terraform 스택

Albatross가 AWS 인프라를 구성할 때 사용하는 Terraform 소스입니다. `amazon/`은 Amazon Linux 2023용이고 `ubuntu/`는 Ubuntu 24.04용입니다. 관리 웹에서 스택을 처음 구성하면 설치기가 이 소스를 바탕으로 `deploy/ops/terraform/`에 스택별 작업 디렉터리를 준비합니다.

Terraform 1.17.2에서 구성을 확인하려면 아래처럼 실행합니다. Ubuntu를 확인할 때는 `amazon`을 `ubuntu`로 바꿉니다.

```sh
terraform -chdir=amazon init -backend=false -lockfile=readonly
terraform -chdir=amazon validate
```

실제 AWS 적용에는 대상 계정의 AWS 프로필, `variables.tf`에 맞춘 입력 파일과 해당 스택의 기존 상태가 필요합니다. 입력 파일과 상태, 인증서·키는 운영 VM의 승인된 경로에서 관리합니다.

운영 Amazon Linux와 Ubuntu는 `enable_ssm_management = true`, `client_vpn = null`로 구성합니다. 사설 EC2의 SSM Agent는 Regional NAT 또는 SSM용 VPC 엔드포인트로 AWS에 연결합니다. 관리 VM은 Terraform에 등록된 EC2에만 세션을 열어 배포, 지표, 로그, DB 복구에 사용합니다.
