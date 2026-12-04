# Amazon Linux 2023 기본 구성

두 가용 영역에 웹 서버 2대, API 서버 2대, DB 서버 1대를 구성합니다.

관리 웹에서 스택의 리전과 Project를 선택한 뒤 **인프라 구성 → amazon → 계획 확인**을 누릅니다. 공통값은 [team.auto.tfvars](team.auto.tfvars)에서 자동으로 읽고, 선택한 리전에서 Amazon Linux 2023 공개 SSM 파라미터에서 AMI와 사용 가능한 가용 영역을 확인합니다. SSH 공개 키는 팀 설치에서 준비한 VM별 키를 사용합니다.

기존 로컬 `terraform.tfvars` 값은 계속 사용합니다. 외부에서 ALB에 접속해야 하면 해당 VM의 로컬 입력에 `edge_ipv4_cidrs`를 지정합니다. 비어 있으면 외부 접속이 닫힙니다.
