# Amazon Linux 2023 기본 구성

두 가용 영역에 웹 서버 2대, API 서버 2대, DB 서버 1대를 구성합니다.

관리 웹에서 스택의 리전과 Project를 선택한 뒤 **인프라 구성 → amazon → 계획 확인**을 누릅니다. 공통값은 [team.auto.tfvars](team.auto.tfvars)에서 자동으로 읽고, 선택한 리전에서 Amazon Linux 2023 공개 SSM 파라미터에서 AMI와 사용 가능한 가용 영역을 확인합니다. SSH 공개 키는 팀 설치에서 준비한 VM별 키를 사용합니다.

기존 로컬 `terraform.tfvars` 값은 계속 사용합니다. 외부에서 ALB에 접속해야 하면 해당 VM의 로컬 입력에 `edge_ipv4_cidrs`를 지정합니다. 비어 있으면 외부 접속이 닫힙니다.

## 웹에서 DB 백업 보존하기

웹에서 새 VPC를 만들 때 DB 백업을 켜면 버킷과 설정은 [별도 Terraform 상태](../README.md#db-백업의-보존-기간)에 저장합니다. **인프라 삭제** 후에도 백업을 다시 쓸 수 있습니다. **스택 삭제**에서 영구 삭제를 승인하면 모든 버전과 버킷이 사라집니다. 이 구성에서는 `enable_db_backups`의 기본값이 `false`입니다.
