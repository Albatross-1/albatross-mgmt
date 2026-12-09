# Ubuntu 24.04 LTS 기본 구성

두 가용 영역에 웹 서버 2대, API 서버 2대, DB 서버 1대를 구성합니다.

관리 웹에서 스택의 리전과 Project를 선택한 뒤 **인프라 구성 → ubuntu → 계획 확인**을 누릅니다. 공통값은 [team.auto.tfvars](team.auto.tfvars)에서 자동으로 읽고, 선택한 리전에서 Canonical이 게시한 Ubuntu 24.04 AMI와 사용 가능한 가용 영역을 확인합니다. SSH 공개 키는 팀 설치에서 준비한 VM별 키를 사용합니다.

기존 로컬 `terraform.tfvars` 값은 계속 사용합니다. 외부에서 ALB에 접속해야 하면 해당 VM의 로컬 입력에 `edge_ipv4_cidrs`를 지정합니다. 비어 있으면 외부 접속이 닫힙니다.

## 도메인으로 HTTPS 접속

서비스를 배포한 스택의 개인 Terraform 입력에 아래 두 값을 넣습니다. Route 53 공개 호스팅 영역은 같은 AWS 계정에 미리 만들어 두고, 도메인의 DNS를 그 영역으로 위임해야 합니다.

```hcl
public_hostname = "app.example.com"
dns_zone_id     = "Z0123456789ABCDEFGHIJ"
```

Terraform 계획을 확인하고 적용하면 ACM 인증서 발급과 DNS 검증을 거쳐 기존 공개 ALB의 HTTPS 리스너 및 Route 53 별칭을 설정합니다. 발급과 DNS 반영이 끝나면 `public_url`에 표시된 주소로 접속합니다. ALB 접속 허용 IP도 확인하세요. `alb_certificate_arn`을 지정하면 해당 인증서를 사용합니다.
