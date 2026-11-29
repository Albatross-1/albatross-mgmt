# Albatross Terraform 작업본

운영 VMware에서 사용한 Terraform 소스입니다. `amazon/`은 Amazon Linux 2023, `ubuntu/`는 Ubuntu 24.04용입니다. 각 폴더는 별도의 Terraform 작업 경로입니다.

Terraform 1.17.2에서 구성을 확인하려면 아래처럼 실행합니다. Ubuntu를 확인할 때는 `amazon`을 `ubuntu`로 바꿉니다.

```sh
terraform -chdir=amazon init
terraform -chdir=amazon validate
```

실제 AWS 적용에는 대상 계정의 AWS 프로필, `variables.tf`에 맞춘 입력 파일과 해당 스택의 기존 상태가 필요합니다. 입력 파일과 상태, 인증서·키는 운영 VM의 승인된 경로에서 관리합니다.
