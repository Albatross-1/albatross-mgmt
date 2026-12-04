# Ubuntu 기본 구성

Ubuntu 24.04 LTS 인스턴스로 웹 서버 2대, API 서버 2대, DB 서버 1대를 구성합니다.

저장소 루트에서 [입력 예시](terraform.tfvars.example)를 관리 VM의 로컬 입력 파일로 복사합니다.

```sh
cp -n terraform/ubuntu/terraform.tfvars.example terraform/ubuntu/terraform.tfvars
```

`terraform.tfvars`의 리전, Project 태그, 가용 영역을 웹에 등록한 스택과 맞춥니다. 예시에 적힌 SSM 명령으로 해당 리전의 Ubuntu 24.04 LTS amd64 AMI를 조회하고, 그 ID를 인스턴스 5대에 사용합니다. SSH 입력에는 관리 VM의 워크로드 공개 키를 넣고, `edge_ipv4_cidrs`에는 ALB 접속을 허용할 공인 IPv4 대역을 넣습니다. 실제 입력은 각 VM에 보관합니다.

관리 웹의 **인프라 구성**에서 `ubuntu`를 선택하고 **계획 확인**을 누릅니다. 화면에서 대상 계정과 리전, 예정 리소스를 검토합니다.
