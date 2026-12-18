# ============================================================
# [읽는 순서 1/19] team.auto.tfvars
# 이전 파일: 없음(여기서 시작)  →  다음 파일: variables.tf
# 이 파일이 만드는 것: AWS에 만드는 물건은 없습니다.
#   팀원 모두가 똑같이 쓰는 기본값 3개를 적어 둔 "값 파일"입니다.
#   - VPC 주소 범위, VPC 안에서만 통하는 도메인, DB 백업 S3 버킷 이름 앞부분
# 알아야 할 것:
#   - Terraform은 이 폴더의 *.tf 파일을 "한 덩어리"로 읽습니다. 파일을 나눈 것은 사람이 읽기 쉽게 하려는 것뿐입니다.
#   - 파일 이름이 .auto.tfvars 로 끝나면 Terraform이 알아서 읽어 같은 이름의 변수(variable)에 값을 넣습니다.
#     여기 값은 Git에 올라가 팀 모두가 같이 쓰고, 사람마다 다른 값은 각자 VM의 terraform.tfvars 에 둡니다.
# ============================================================

# ------------------------------------------------------------
# 이 폴더 전체를 읽는 순서
# ------------------------------------------------------------
#   1 team.auto.tfvars       팀 공통값(이 파일)
#   2 variables.tf           AWS 연결 설정과 기본 입력 빈칸
#   3 target-variables.tf    새 구성(DB 이중화·모니터링) 입력 빈칸
#   4 auto-defaults.tf       비어 있는 입력을 자동으로 채우기
#   5 network.tf             VPC·서브넷·NAT·인증서
#   6 target-network.tf      제3 AZ(b) 서브넷
#   7 services.tf            Web·API·DB EC2와 공개 ALB
#   8 target-security.tf     서버끼리 통신 허용 규칙
#   9 ssm.tf                 SSM 원격 관리 권한(IAM)
#  10 telegraf.tf            서버 첫 부팅 설정(지표·로그 수집)
#  11 target-database.tf     DB 내부 NLB와 etcd 감시 서버
#  12 database-backup.tf     사설 DNS와 DB 백업 S3
#  13 target-monitoring.tf   모니터링 서버(Prometheus·Grafana·Loki)
#  14 public-dns.tf          공개 도메인과 인증서(선택)
#  15 telegram-path.tf       Telegram 알림 설정 위치
#  16 failover-demo.tf       장애 시연(FIS) 준비
#  17 outputs.tf             관리 화면·Ansible에 넘길 결과
#  18 target-outputs.tf      새 구성의 결과
#  19 tests/*.tftest.hcl     자동 검사(terraform test) 7개

# ------------------------------------------------------------
# 전체 구성 그림 (Git에 있는 기본값 기준)
# ------------------------------------------------------------
#
#            Internet (allowed IPs only, HTTPS 443)
#                             |
#  +--------------------------v-----------------------------+
#  | VPC 10.40.0.0/16                    [IGW]  [NAT]       |
#  |                                                        |
#  |    AZ-a (2a)          AZ-b (2b)         AZ-c (2c)      |
#  |  +------------+                       +------------+   |
#  |  | public     |<------ ALB 443 ------>| public     |   |
#  |  +------------+                       +------------+   |
#  |  | app        |   /api/* -> api       | app        |   |
#  |  |  web-a     |   other  -> web       |  web-c     |   |
#  |  |  api-a     |                       |  api-c     |   |
#  |  +------------+                       +------------+   |
#  |  | db         |<-- NLB db-writer ---->| db         |   |
#  |  |  db-a      |      (5432)           |  db-c      |   |
#  |  |  Primary   |                       |  Standby   |   |
#  |  +------------+  +-----------------+  +------------+   |
#  |                  | witness-db      |                   |
#  |                  |  etcd-witness   |                   |
#  |                  +-----------------+                   |
#  |                  | monitoring-b    |                   |
#  |                  |  Prometheus     |                   |
#  |                  |  Grafana, Loki  |                   |
#  |                  +-----------------+                   |
#  +--------------------------------------------------------+
#
# 그림 읽는 법(용어 풀이). 다른 파일에서는 "(← 1 team.auto.tfvars 그림)"으로만 가리킵니다.
#   - VPC: AWS 안에 만드는 우리 팀 전용 사설 네트워크. 울타리 친 마당이라고 생각하면 됩니다.
#   - 리전: AWS 데이터센터가 모인 지역. 여기서는 서울(ap-northeast-2).
#   - AZ(가용 영역): 한 리전 안의 서로 떨어진 건물. 2a·2b·2c처럼 끝 글자로 구분합니다.
#     한 건물이 정전돼도 다른 건물 서버가 버티도록 a·c 두 곳에 똑같이 나눠 둡니다.
#   - 서브넷: VPC 마당을 용도별로 나눈 구역(public·app·db). 구역마다 AZ 하나에 속합니다.
#   - IGW(인터넷 게이트웨이): VPC와 인터넷을 잇는 대문.
#   - NAT: 사설 서버가 "밖으로 나가기만" 할 수 있게 해 주는 출구(패키지 설치용). 밖에서는 못 들어옵니다.
#   - ALB: 웹 요청을 받아 주소(/api/*)를 보고 web 또는 api 서버로 나눠 보내는 접수창구.
#   - NLB db-writer: API가 항상 "지금 쓰기 담당(Primary) DB"로 가게 하는 DB 전용 안내원.
#   - Primary/Standby: 실제로 쓰는 DB와 그 복사본(대기) DB. 장애가 나면 역할이 바뀔 수 있습니다.
#   - etcd-witness: 어느 DB가 Primary인지 정할 때 투표만 하는 서버(데이터는 저장하지 않음).
#   - monitoring-b: 모든 서버의 지표·로그를 모으고(Prometheus·Loki) 화면과 알림(Grafana)을 담당.
#   - 공개 IP가 있는 것은 ALB뿐이고, EC2(가상 서버)는 모두 사설 IP만 씁니다.

# ------------------------------------------------------------
# IP 대역 표 (Git에 있는 기본값으로 계산)
# ------------------------------------------------------------
#  용도            | AZ | CIDR            | 고정 IP
#  ----------------+----+-----------------+--------------
#  VPC 전체        | -  | 10.40.0.0/16    | -
#  a-public (ALB)  | 2a | 10.40.0.0/24    | -
#  c-public (ALB)  | 2c | 10.40.1.0/24    | -
#  a-app (web,api) | 2a | 10.40.10.0/24   | -
#  c-app (web,api) | 2c | 10.40.11.0/24   | -
#  a-db (db-a)     | 2a | 10.40.20.0/24   | 지정할 때만
#  c-db (db-c)     | 2c | 10.40.21.0/24   | -
#  witness-db      | 2b | 10.40.22.0/24   | -
#  monitoring-b    | 2b | 10.40.32.0/24   | 10.40.32.10
#
#  - CIDR: "시작 주소/고정 비트 수"로 주소 범위를 적는 방법입니다.
#      /16 = 앞 두 칸 고정 → 10.40.0.0 ~ 10.40.255.255 (65,536개)
#      /24 = 앞 세 칸 고정 → 예) 10.40.0.0 ~ 10.40.0.255 (256개)
#  - "지정할 때만": db_primary_private_ip(2 variables.tf)를 적으면 그 주소로 고정합니다.
#  - "-": AWS가 서브넷 안에서 남는 주소를 자동으로 줍니다.
#  - 각 줄의 값이 어디서 오는지: 2 variables.tf 의 zones, 3 target-variables.tf 의 target_architecture.
#    개인 terraform.tfvars 로 바뀔 수 있습니다.
# ============================================================

# Terraform이 자동으로 읽는 Amazon Linux 2023 V2 팀 공통값입니다.
# team_defaults: 값 3개를 한 묶음(객체 = 파이썬 dict 같은 것)으로 넘깁니다.
# 받는 쪽 빈칸은 2 variables.tf 의 variable "team_defaults" 입니다.
team_defaults = {
  # VPC 주소 범위. 10.40.0.0 ~ 10.40.255.255 (위 IP 표 참고)
  # 실제로 쓰는 곳: 4 auto-defaults.tf 의 local.vpc_cidr → 5 network.tf 의 VPC
  vpc_cidr = "10.40.0.0/16"
  # VPC 안에서만 통하는 사설 도메인. 인터넷에서는 이 이름을 찾을 수 없습니다.
  # 예) API 서버는 DB를 IP 대신 "db.amazon.albatross.test"라는 이름으로 찾습니다.
  #     DB 서버가 바뀌어도 이름이 가리키는 IP만 바꾸면 API 설정은 그대로 둘 수 있어서 이름을 씁니다.
  # 이름표(DNS 영역과 레코드)를 실제로 만드는 곳: 12 database-backup.tf 의 aws_route53_zone.private
  internal_domain = "amazon.albatross.test"
  # DB 백업용 S3 버킷 이름의 앞부분. S3 버킷 = AWS의 파일 보관 창고.
  # 버킷 이름은 전 세계에서 겹치면 안 되므로 앞부분만 정하고, 뒤는 계정 번호·프로젝트·무작위 글자로 채웁니다.
  # 예) albatross-db-123456789012-stack-new-(무작위)  ← 조립: 12 database-backup.tf 의 aws_s3_bucket.database
  db_backup_bucket_prefix = "albatross-db"
}
