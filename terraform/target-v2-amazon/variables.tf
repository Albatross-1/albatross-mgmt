# ============================================================
# [읽는 순서 2/19] variables.tf
# 이전 파일: team.auto.tfvars  →  다음 파일: target-variables.tf
# 이 파일이 만드는 것: AWS에 만드는 물건은 없습니다.
#   - terraform 블록: 필요한 Terraform 버전과 플러그인(공급자) 목록
#   - provider "aws": 어느 리전의 AWS에 연결할지, 모든 물건에 붙일 공통 태그
#   - variable 블록들: 바깥(tfvars 파일, 웹 콘솔)에서 값을 받는 "입력 빈칸"
# 알아야 할 것:
#   - 블록 종류: variable=입력 빈칸 / resource=AWS에 만들 것 / data=AWS에서 조회만 / locals=계산해 둔 값 /
#     output=결과로 내보낼 값 / provider=AWS 연결 설정
#   - 빈칸은 다른 파일에서 var.이름 으로 꺼내 씁니다. 예) var.aws_region
#   - 용어(VPC·AZ·CIDR·ALB·NAT 등)는 1 team.auto.tfvars 의 그림에서 풀이했습니다.
#   - 함수가 처음 나오면 파이썬에 빗대어 설명합니다. 예) length() = 파이썬 len()
# ============================================================

# AWS 공급자와 스택 입력. 공급자 예제는 terraform_test/test01/main.tf,
# 입력 변수 예제는 terraform_test/test02_basic/variable/main.tf 참고.

# terraform 블록: 이 폴더를 실행하는 데 필요한 조건(파이썬 requirements.txt 비슷한 것)
terraform {
  required_version = ">= 1.11, < 2.0" # Terraform 프로그램은 1.11 이상, 2.0 미만이어야 실행

  # 필요한 공급자(provider) 목록. 공급자 = Terraform이 AWS 같은 서비스와 대화하게 해 주는 플러그인
  required_providers {
    aws = {                     # AWS용 플러그인
      source  = "hashicorp/aws" # 어디서 받을지(공식 저장소의 hashicorp/aws)
      version = "~> 6.47"       # ~> 6.47 = 6.47 이상, 7.0 미만(큰 번호는 고정)
    }
    # 인증서 자동 생성(network.tf)
    # 쉽게 말해: tls = 컴퓨터 안에서 개인 키와 인증서를 만들어 주는 플러그인. 5 network.tf 에서 씁니다.
    tls = {
      source  = "hashicorp/tls" # 공식 저장소의 hashicorp/tls
      version = "~> 4.0"        # 4.0 이상, 5.0 미만
    }
    # 지금은 코드에서 쓰지 않습니다. 예전에 만든 인프라의 상태 기록이 아직 이 플러그인을 가리키고 있어서,
    # 선언을 지우면 웹 콘솔이 "Missing required provider"로 계획을 만들지 못합니다.
    # (새로 만든 인프라에는 해당 기록이 없으므로, 모든 환경이 새로 만들어진 뒤에는 이 블록을 지워도 됩니다.)
    # 쉽게 말해: 이사 간 사람 앞으로 오는 우편 때문에 문패를 아직 떼지 못한 상태입니다.
    http = {
      source  = "hashicorp/http" # 공식 저장소의 hashicorp/http
      version = "~> 3.4"         # 3.4 이상, 4.0 미만
    }
  }
}

# provider 블록 = AWS 연결 설정. "어느 리전에, 어떤 공통 태그를 붙여서" 만들지 정합니다.
# 로그인 정보(AWS 키)는 여기 적지 않고, 실행하는 컴퓨터(관리 VM)의 AWS 설정에서 가져옵니다.
provider "aws" {
  region = var.aws_region # 아래 variable "aws_region" 값. 아무것도 안 넣으면 서울(ap-northeast-2)

  # default_tags: 이 폴더가 만드는 모든 AWS 물건에 자동으로 붙는 태그(이름표)
  default_tags {
    tags = {
      # 스택 이름표. 관리 화면은 같은 리전에서 이 값으로 "어느 스택 물건인지" 구분합니다.
      # 웹 콘솔은 여기에 스택 ID(예: stack-xxxx)를 넣습니다. → 물건 이름도 stack-xxxx-vpc, stack-xxxx-alb 처럼 됩니다.
      Project   = var.project
      ManagedBy = "Terraform" # "Terraform이 관리하니 손으로 고치지 마세요"라는 표시
    }
  }
}

# variable 블록 = 입력 빈칸. 이름 aws_account_id, 타입 문자열, 아무것도 안 들어오면 null(값 없음)
# 지금 코드에서 이 값을 쓰는 곳은 없습니다. 예전 입력 파일에 이 값이 적혀 있어도 오류 없이 읽히도록 남겨 둔 빈칸입니다.
variable "aws_account_id" {
  type        = string # 타입: 문자열
  description = "기존 입력 파일 호환을 위한 AWS 계정 ID입니다."
  default     = null # 기본값: null(파이썬 None과 같음)
}

# 입력 빈칸 aws_region. 타입 문자열, 아무것도 안 들어오면 "ap-northeast-2"(서울 리전)
# 쓰는 곳: 위 provider "aws" 의 region, 그리고 AZ 이름 검사(아래 zones) 등
variable "aws_region" {
  type        = string
  description = "AWS 리소스를 배포하고 관리 화면에서 조회할 리전입니다."
  default     = "ap-northeast-2" # 서울 리전
}

# 입력 빈칸 project. 타입 문자열, 아무것도 안 들어오면 "albatross-amazon"
# 이 값은 거의 모든 AWS 물건 이름 앞에 붙습니다(예: albatross-amazon-vpc, albatross-amazon-alb).
variable "project" {
  type        = string
  description = "AWS 리소스의 Project 태그 값으로, 관리 화면이 같은 리전의 스택을 구분할 때 사용합니다. 계정을 공유하면 팀원마다 다른 값을 terraform.tfvars에 적습니다."
  default     = "albatross-amazon"

  # validation 블록 = 들어온 값이 규칙에 맞는지 검사. condition이 false면 error_message를 보여 주고 멈춥니다.
  # 왜 검사하나: 이 값이 이름 앞에 붙는데, ALB 이름은 32자 제한, S3 버킷 이름은 대문자 금지 같은 AWS 규칙이 있어서
  #   만들다가 중간에 실패하기 전에 미리 막습니다. (예: "${var.project}-alb" 는 최대 23+4=27자라 32자 안에 듭니다.)
  # 조건 풀어 읽기(안쪽부터):
  #   1) regex(규칙, 검사받을 값) → var.project가 규칙 ^[a-z][a-z0-9-]{1,22}$ 를 만족하는가?
  #        ^[a-z]          첫 글자는 영어 소문자
  #        [a-z0-9-]{1,22} 그 뒤로 소문자·숫자·하이픈(-)이 1~22개
  #        $               거기서 끝  → 전체 2~23자
  #      regex = 파이썬 re.fullmatch() 비슷. 단, 맞지 않으면 None이 아니라 "오류"를 내서 Terraform이 멈춥니다.
  #   2) can(...) → 오류를 true/false로 바꿔 주는 포장지
  #      (파이썬: try: regex(...); return True  except: return False)
  #   3) can이 false를 주면 → error_message 출력
  # 계산 예: "albatross-amazon" → 규칙에 맞음 → can = true → 통과
  #          "Albatross"        → 첫 글자가 대문자 → regex 오류 → can = false → 메시지 출력
  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{1,22}$", var.project))
    error_message = "Use 2 to 23 lowercase letters, digits, or hyphens beginning with a letter."
  }
}

# 입력 빈칸 team_defaults. 팀 공통값 3개를 담는 묶음. 값은 1 team.auto.tfvars 에서 들어옵니다.
variable "team_defaults" {
  description = "팀 공통 VPC 대역, 사설 DNS, DB 백업 버킷 접두사입니다."
  # object({...}) = 칸 이름이 정해진 묶음(파이썬 dict인데 키가 고정된 것)
  # optional(타입, 기본값) = 안 적어도 되는 칸(회원가입의 "선택" 칸). 안 적으면 괄호 속 기본값이 들어갑니다.
  type = object({
    vpc_cidr                = optional(string, "10.40.0.0/16")          # VPC 주소 범위. 10.40.0.0~10.40.255.255
    internal_domain         = optional(string, "amazon.albatross.test") # VPC 안에서만 통하는 도메인
    db_backup_bucket_prefix = optional(string, "albatross-db")          # DB 백업 버킷 이름 앞부분
  })
  # default vs optional:
  #   default  = 상자(team_defaults) 전체가 안 왔을 때 쓰는 값 → {} (빈 상자)
  #   optional = 상자는 왔는데 상자 안 칸 하나가 비었을 때 쓰는 값 → 위 괄호 속 기본값
  #   그래서 빈 상자 {}가 와도 세 칸 모두 위 기본값으로 채워집니다.
  default  = {}
  nullable = false # null(값 없음)은 받지 않음. null이 오면 default {} 로 바뀝니다.

  # 검사: 백업 버킷 이름 앞부분이 규칙에 맞는가?
  #   regex(규칙, var.team_defaults.db_backup_bucket_prefix)
  #     ^[a-z]        첫 글자 소문자
  #     [a-z0-9-]{0,10} 가운데 소문자·숫자·하이픈 0~10개
  #     [a-z0-9]$     마지막 글자는 소문자나 숫자(하이픈으로 끝나면 안 됨) → 전체 2~12자
  #   can(...)이 오류를 true/false로 바꾸고, false면 메시지 출력
  # 왜 12자인가: 12 database-backup.tf 에서 버킷 이름 앞부분을
  #   "앞부분(12)-계정번호(12)-프로젝트 앞 10자-" 로 조립하는데, AWS가 정한 bucket_prefix 최대 길이 37자에 맞추려는 것입니다.
  #   (12 + 1 + 12 + 1 + 10 + 1 = 37)
  # 계산 예: "albatross-db" (12자) → 통과
  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{0,10}[a-z0-9]$", var.team_defaults.db_backup_bucket_prefix))
    error_message = "Use a 2 to 12 character S3 prefix with lowercase letters, numbers, or hyphens."
  }
}

# 입력 빈칸 vpc_cidr. 타입 문자열, 기본값 null
# 개인 tfvars에서 VPC 범위를 따로 정하고 싶을 때만 씁니다. null이면 팀 공통값(10.40.0.0/16)을 씁니다.
# 둘 중 무엇을 쓸지 고르는 곳: 4 auto-defaults.tf 의 local.vpc_cidr
variable "vpc_cidr" {
  type        = string
  description = "VPC 전체의 IPv4 주소 범위입니다. 각 서브넷은 이 범위 안에 배치합니다."
  default     = null
}

# 입력 빈칸 zones. AZ(가용 영역) 두 곳과, 각 AZ에 만들 서브넷 3개의 주소 범위
# (AZ·서브넷 ← 1 team.auto.tfvars 그림)
variable "zones" {
  description = "서로 다른 가용 영역 두 곳과 각 영역의 공개 ALB용·프라이빗 앱용·프라이빗 DB용 서브넷 주소 범위입니다."
  # map(object({...})) = "이름 → 묶음" 사전. 파이썬 dict[str, dict]와 같습니다.
  #   예) { "a" = {...}, "c" = {...} } 에서 "a", "c"가 키, {...}가 값
  type = map(object({
    availability_zone = string # AZ 이름. 예) ap-northeast-2a
    public_cidr       = string # 공개(public) 서브넷 범위. ALB가 놓이는 곳
    app_cidr          = string # 앱 서브넷 범위. web·api 서버가 놓이는 곳
    db_cidr           = string # DB 서브넷 범위. DB 서버가 놓이는 곳
  }))
  # 아무것도 안 들어오면 아래 두 AZ(a, c)를 씁니다.
  default = {
    a = { # 키 "a" → 서브넷 이름이 a-public, a-app, a-db 가 됩니다(5 network.tf)
      availability_zone = "ap-northeast-2a"
      public_cidr       = "10.40.0.0/24"  # 10.40.0.0 ~ 10.40.0.255
      app_cidr          = "10.40.10.0/24" # 10.40.10.0 ~ 10.40.10.255
      db_cidr           = "10.40.20.0/24" # 10.40.20.0 ~ 10.40.20.255
    }
    c = { # 키 "c" → c-public, c-app, c-db
      availability_zone = "ap-northeast-2c"
      public_cidr       = "10.40.1.0/24"  # 10.40.1.0 ~ 10.40.1.255
      app_cidr          = "10.40.11.0/24" # 10.40.11.0 ~ 10.40.11.255
      db_cidr           = "10.40.21.0/24" # 10.40.21.0 ~ 10.40.21.255
    }
  }

  # 검사: 조건 3개를 && (그리고)로 묶었습니다. 셋 다 true여야 통과합니다.
  # 처음 나오는 함수:
  #   length(x)   = 파이썬 len(x). 목록·사전의 개수
  #   values(m)   = 파이썬 list(m.values()). 사전의 값만 목록으로
  #   distinct(l) = 중복 제거(파이썬 list(dict.fromkeys(l)), set()과 비슷하지만 순서 유지)
  #   alltrue(l)  = 파이썬 all(l). 목록이 모두 true인가
  #   startswith(s, 앞) = 파이썬 s.startswith(앞)
  #   [for zone in 목록 : 식] = 파이썬 [식 for zone in 목록] (리스트 컴프리헨션)
  # 기본값으로 계산:
  #   1) length(var.zones) == 2
  #        키가 a, c 두 개 → 2 == 2 → true          (AZ를 정확히 두 곳 적었는가)
  #   2) [for zone in values(var.zones) : zone.availability_zone] → ["ap-northeast-2a", "ap-northeast-2c"]
  #      distinct(...) → 그대로 2개 → length == 2 → true   (두 곳이 서로 다른 AZ인가. 둘 다 2a면 1개가 되어 false)
  #   3) [for zone in values(var.zones) : startswith(zone.availability_zone, var.aws_region)]
  #        → [startswith("ap-northeast-2a", "ap-northeast-2"), startswith("ap-northeast-2c", "ap-northeast-2")]
  #        → [true, true] → alltrue → true          (두 AZ가 모두 선택한 리전 안에 있는가)
  #   1·2·3 모두 true → 통과. 하나라도 false면 error_message 출력
  validation {
    condition = (
      length(var.zones) == 2 &&
      length(distinct([for zone in values(var.zones) : zone.availability_zone])) == 2 &&
      alltrue([for zone in values(var.zones) : startswith(zone.availability_zone, var.aws_region)])
    )
    error_message = "Set two distinct availability zones in aws_region."
  }
}

# 입력 빈칸 instances. 만들 EC2(가상 서버) 목록. "서버 이름 → 설정 묶음" 사전입니다.
# 실제로 EC2를 만드는 곳: 7 services.tf 의 aws_instance.node
variable "instances" {
  description = "EC2 이름별 역할, 가용 영역, AMI, 인스턴스 유형을 지정합니다. SSH 사용자와 보안 점검 설정도 추가할 수 있습니다."
  type = map(object({
    role                = string                # 역할: web, api, db, db_standby, db_restore 중 하나
    zone                = string                # 위 zones의 키("a" 또는 "c"). 어느 AZ에 둘지
    ami_id              = optional(string)      # 비우면 최신 Amazon Linux 2023을 자동으로 고릅니다.
    instance_type       = string                # 서버 크기(CPU·메모리 등급). 예) t3.small
    ssh_user            = optional(string)      # Ansible·점검이 SSH로 접속할 사용자. 비우면 인벤토리에서 빠짐
    allow_auditd_repair = optional(bool, false) # CCE 점검이 auditd(감사 로그) 설정을 고쳐도 되는지. 기본 false
    # scap: OpenSCAP 보안 점검 설정(선택). 비우면(null) SCAP 점검을 하지 않습니다.
    scap = optional(object({
      datastream = string # 점검 규칙 파일 경로. 예) /usr/share/xml/scap/ssg/content/ssg-al2023-ds.xml
      profile    = string # 그 파일 안에서 고를 점검 묶음(프로필) ID
    }))
  }))
  # 기본값: 서버 6대. AZ a와 c에 web·api를 한 대씩, DB는 a에 운영(db), c에 대기(db_standby)
  # AMI = 서버를 만들 때 쓰는 OS 설치 이미지. ami_id를 비웠으므로 최신 Amazon Linux 2023을 씁니다(4 auto-defaults.tf).
  default = {
    web-a = { role = "web", zone = "a", instance_type = "t3.small", ssh_user = "ec2-user" }        # AZ a의 웹 서버
    web-c = { role = "web", zone = "c", instance_type = "t3.small", ssh_user = "ec2-user" }        # AZ c의 웹 서버
    api-a = { role = "api", zone = "a", instance_type = "t3.small", ssh_user = "ec2-user" }        # AZ a의 API 서버
    api-c = { role = "api", zone = "c", instance_type = "t3.small", ssh_user = "ec2-user" }        # AZ c의 API 서버
    db-a  = { role = "db", zone = "a", instance_type = "t3.small", ssh_user = "ec2-user" }         # AZ a의 운영 DB(Primary)
    db-c  = { role = "db_standby", zone = "c", instance_type = "t3.small", ssh_user = "ec2-user" } # AZ c의 대기 DB(Standby)
  }

  # 검사 1: 모든 서버의 역할과 AZ 키가 올바른가?
  # 처음 나오는 함수:
  #   contains(목록, 값) = 파이썬 (값 in 목록)
  #   keys(m)            = 파이썬 sorted(m.keys()). 사전의 키 목록(가나다·abc 순)
  # 풀어 읽기: 서버마다 [역할이 5가지 중 하나인가 && zone이 zones의 키 중 하나인가] → 모두 true인가
  # 기본값으로 계산: keys(var.zones) → ["a", "c"]
  #   web-a: contains([...], "web") = true && contains(["a","c"], "a") = true → true
  #   ... 6대 모두 true → alltrue([true ×6]) → true → 통과
  validation {
    condition = alltrue([
      for node in values(var.instances) :
      contains(["web", "api", "db", "db_standby", "db_restore"], node.role) &&
      contains(keys(var.zones), node.zone)
    ])
    error_message = "Each instance needs a supported role and a zone key from zones."
  }

  # 검사 2: scap을 적은 서버는 설정이 올바른가?
  #   조건식 A ? B : C = 파이썬 (B if A else C)
  #   서버마다: scap이 null이면 → true(검사할 것 없음)
  #             scap이 있으면   → 아래 세 가지가 모두 true여야 함
  #     1) ssh_user가 있는가(점검은 SSH로 접속하므로)
  #     2) datastream 경로가 /usr/share/xml/scap/ssg/content/ssg-(소문자·숫자·_·-)-ds.xml 모양인가
  #        (HCL 문자열의 "\\." 은 정규식의 \. = 진짜 점 한 개)
  #     3) profile이 영문·숫자·_ . - 로만 되어 있는가
  # 기본값으로 계산: 6대 모두 scap이 없음 → [true ×6] → alltrue → true → 통과
  validation {
    condition = alltrue([
      for node in values(var.instances) : node.scap == null ? true : (
        node.ssh_user != null &&
        can(regex("^/usr/share/xml/scap/ssg/content/ssg-[a-z0-9_-]+-ds\\.xml$", node.scap.datastream)) &&
        can(regex("^[A-Za-z0-9_.-]+$", node.scap.profile))
      )
    ])
    error_message = "SCAP configuration requires an SSH user and a valid SCAP content path and profile ID."
  }

  # 검사 3: AZ마다 web과 api가 최소 한 대씩 있는가? (한 AZ가 멈춰도 다른 AZ가 서비스하도록)
  # 처음 나오는 함수:
  #   anytrue(l) = 파이썬 any(l). 하나라도 true인가
  #   flatten(l) = 이중 목록을 한 줄로 펴기. 파이썬 [x for sub in l for x in sub]
  # 안쪽부터 계산(기본값):
  #   zone="a", role="web" → anytrue([web-a는 web이고 a인가 = true, ...]) → true
  #   zone="a", role="api" → true,  zone="c", role="web" → true,  zone="c", role="api" → true
  #   → [[true, true], [true, true]] → flatten → [true, true, true, true] → alltrue → true → 통과
  validation {
    condition = alltrue(flatten([
      for zone in keys(var.zones) : [
        for role in ["web", "api"] :
        anytrue([for node in values(var.instances) : node.role == role && node.zone == zone])
      ]
    ]))
    error_message = "Create at least one web and one api node in each zone."
  }

  # 검사 4: 운영 DB(db)는 정확히 1대이고, 복구용 DB(db_restore)는 운영 DB와 다른 AZ에 있는가?
  #   [for 서버 in 목록 : 서버 if 조건] = 파이썬 [서버 for 서버 in 목록 if 조건] (조건에 맞는 것만 골라내기)
  #   1) role이 "db"인 서버만 골라 개수가 1인가
  #        기본값: [db-a] → length 1 → true
  #   2) 복구 DB마다: 모든 운영 DB와 zone이 다른가
  #        기본값: db_restore 서버가 없음 → 바깥 목록이 [] → alltrue([]) = true
  #        (파이썬 all([])처럼 빈 목록은 true)
  #   1·2 모두 true → 통과
  validation {
    condition = (
      length([for node in values(var.instances) : node if node.role == "db"]) == 1 &&
      alltrue([
        for restore in values(var.instances) : alltrue([
          for db in values(var.instances) : restore.zone != db.zone if db.role == "db"
        ]) if restore.role == "db_restore"
      ])
    )
    error_message = "Create one primary DB node and place any restore nodes in the other zone."
  }
}

# 입력 빈칸 ssh_public_key. 타입 문자열, 기본값 null
# SSH 공개 키 = 서버 문에 달아 두는 "자물쇠". 짝이 되는 개인 키(열쇠)를 가진 관리 VM만 접속할 수 있습니다.
# null이면 4 auto-defaults.tf 가 정해진 순서대로 파일을 찾아 채웁니다.
variable "ssh_public_key" {
  type        = string
  description = "프라이빗 EC2에 접속할 관리 VM의 OpenSSH 공개 키입니다. 비우면 ssh_public_key_file의 파일을 읽습니다."
  default     = null
}

# 입력 빈칸 ssh_public_key_file. 공개 키 "파일 경로"를 직접 정할 때 씁니다. 기본값 null
# 찾는 순서 전체는 4 auto-defaults.tf 의 local.ssh_key_candidates 에 있습니다.
variable "ssh_public_key_file" {
  type        = string
  description = "읽을 공개 키 파일을 직접 정할 때 씁니다. 비워 두면 ~/.ssh/albatross-amazon.pub, id_ed25519.pub, id_rsa.pub 순서로 찾습니다. Ansible이 쓰는 개인 키와 한 쌍이어야 합니다."
  default     = null
}

# 입력 빈칸 edge_ipv4_cidrs. 공개 ALB(443)에 들어올 수 있는 IP 범위 목록. 기본값 [] (아무도 못 들어옴)
# 사람마다 집·사무실 IP가 달라서 팀 공통 파일이 아니라 각자의 terraform.tfvars 에 적습니다.
variable "edge_ipv4_cidrs" {
  type        = set(string) # set = 중복 없는 모음(파이썬 set). 같은 IP를 두 번 적어도 한 번만 들어감
  description = "공개 ALB에 접속할 수 있는 클라이언트의 IPv4 주소 범위 목록입니다. terraform.tfvars에 적습니다(예: 203.0.113.10/32 형식의 목록). 비우면 ALB 접속이 모두 닫힙니다."
  default     = []

  # 검사: 목록의 모든 값이 올바른 IPv4 CIDR인가?
  #   cidrnetmask(cidr) = CIDR을 넷마스크로 바꾸는 함수. 예) cidrnetmask("203.0.113.10/32") → "255.255.255.255"
  #                       잘못된 값이면 오류 → can이 false로 바꿈
  #   [for cidr in 목록 : can(...)] → 값마다 true/false → alltrue
  # 계산 예: 기본값 [] → alltrue([]) = true → 통과
  #          ["203.0.113.10/32"] → [true] → 통과,  ["abc"] → [false] → 메시지 출력
  validation {
    condition     = alltrue([for cidr in var.edge_ipv4_cidrs : can(cidrnetmask(cidr))])
    error_message = "Supply valid IPv4 CIDRs or leave the list empty."
  }
}

# 입력 빈칸 alb_certificate_arn. 이미 가진 HTTPS 인증서를 쓰고 싶을 때 그 ARN을 적습니다. 기본값 null
#   ACM = AWS의 인증서 보관함,  ARN = AWS 물건마다 붙는 고유 주소(arn:aws:acm:... 모양)
# null이면 인증서를 자동으로 준비합니다. 고르는 순서: 7 services.tf 의 local.edge_certificate_arn
variable "alb_certificate_arn" {
  type        = string
  description = "공개 ALB가 HTTPS에 사용할 같은 리전의 ACM 인증서 ARN입니다. 비우면 Terraform이 자체 서명 인증서를 만들어 ACM에 등록합니다."
  default     = null
}

# 입력 빈칸 dns_zone_id. 공개 도메인을 쓸 때만 적습니다. 기본값 null
#   Route 53 = AWS의 DNS(도메인 이름 → IP 안내) 서비스,  호스팅 영역 = 도메인 하나의 주소록
# 실제 사용: 14 public-dns.tf
variable "dns_zone_id" {
  type        = string
  description = "공개 도메인을 관리하는 Route 53 공개 호스팅 영역 ID입니다(같은 AWS 계정). public_hostname과 함께 적으면 인증서 검증 레코드와 ALB 연결 레코드를 Terraform이 만듭니다. 개인 값이라 Git에 올라가지 않는 *.auto.tfvars에 적습니다."
  default     = null

  # 검사: 비어 있거나(null), Z로 시작하고 뒤가 대문자·숫자인가
  #   A || B = 파이썬 (A or B). 앞이 true면 뒤는 보지 않습니다.
  # 계산 예: null → 앞이 true → 통과,  "Z0123456789ABCDEFGHIJ" → 통과,  "z123" → 소문자 z → 메시지 출력
  validation {
    condition     = var.dns_zone_id == null || can(regex("^Z[A-Z0-9]+$", var.dns_zone_id))
    error_message = "dns_zone_id는 Z로 시작하는 Route 53 호스팅 영역 ID여야 합니다(예: Z0123456789ABCDEFGHIJ)."
  }
}

# 입력 빈칸 public_hostname. 사용자가 브라우저에 칠 도메인 이름. 기본값 null
# dns_zone_id와 짝으로 씁니다. 둘 중 하나만 적으면 14 public-dns.tf 가 막습니다.
variable "public_hostname" {
  type        = string
  description = "사용자가 접속할 도메인 이름입니다(예: amazon.example.com). dns_zone_id의 영역에 속해야 하며, 둘을 함께 적으면 ACM 공개 인증서 발급과 ALB 연결 레코드까지 자동으로 처리합니다."
  default     = null

  # 검사: 비어 있거나, 소문자 도메인 모양인가
  #   [a-z0-9]([a-z0-9-]*[a-z0-9])?  점 사이 한 칸: 소문자·숫자로 시작하고 끝남(가운데 하이픈 가능)
  #   (\\.한 칸)+                     점(.)과 한 칸이 1번 이상 더 → 최소 "이름.이름" 형태
  # 계산 예: "amazon.example.com" → 통과,  "*.example.com" → * 불가 → 메시지,  "example.com." → 끝 점 불가
  validation {
    condition     = var.public_hostname == null || can(regex("^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$", var.public_hostname))
    error_message = "public_hostname은 소문자 도메인 이름이어야 합니다(예: amazon.example.com). 와일드카드(*)와 마지막 점은 쓰지 않습니다."
  }
}

# 입력 빈칸 enable_nat. 타입 true/false, 기본값 true
# NAT(← 1 team.auto.tfvars 그림)를 만들지 여부. 사설 서버가 패키지를 받으려면 켜 둬야 합니다.
variable "enable_nat" {
  type        = bool # bool = true 또는 false
  description = "켜면 프라이빗 인스턴스가 패키지 설치 등에 필요한 외부 연결을 NAT로 보냅니다."
  default     = true
}

# 입력 빈칸 nat_availability_mode. NAT를 어떤 방식으로 만들지. 기본값 "regional"
#   regional = VPC 전체에 NAT 1개(여러 AZ가 같이 씀)
#   zonal    = AZ마다 NAT 1개씩(공개 서브넷마다 하나)
# 새 구성(3 target-variables.tf)은 regional만 허용합니다.
variable "nat_availability_mode" {
  type        = string
  description = "regional은 VPC의 여러 가용 영역에서 쓰는 리전 NAT, zonal은 가용 영역마다 별도 NAT를 만듭니다."
  default     = "regional"

  # 검사: contains(["regional", "zonal"], 값) → 값이 두 단어 중 하나인가
  # 계산 예: "regional" → true → 통과,  "global" → false → 메시지 출력
  validation {
    condition     = contains(["regional", "zonal"], var.nat_availability_mode)
    error_message = "Use regional or zonal NAT."
  }
}

# 입력 빈칸 enable_ssm_management. 기본값 true
# SSM(AWS Systems Manager) = SSH 포트를 열지 않고도 AWS를 통해 서버에 접속·명령하는 관리 도구.
# 켜면 서버에 SSM 권한(IAM 역할)을 붙입니다. 실제로 붙이는 곳: 9 ssm.tf
variable "enable_ssm_management" {
  description = "Attach the AWS Systems Manager managed-instance policy to the private workload instances."
  type        = bool
  default     = true
}

# 입력 빈칸 client_vpn. 관리 VM이 VPN으로 사설 서버에 들어갈 때만 적습니다. 기본값 null(VPN 안 만듦)
# Client VPN = 내 컴퓨터와 VPC 사이에 암호화된 전용 통로를 놓는 AWS 서비스. 실제로 만드는 곳: 5 network.tf
variable "client_vpn" {
  description = "관리 VM의 AWS Client VPN 설정입니다. TCP 443과 ACM 인증서를 사용하며, 클라이언트 주소 범위를 지정합니다."
  type = object({
    client_cidr_block          = string           # VPN에 붙은 내 컴퓨터가 받을 주소 범위(필수)
    server_certificate_arn     = optional(string) # VPN 서버 인증서 ARN. 비우면 자체 서명 인증서를 만들어 씀
    root_certificate_chain_arn = optional(string) # 접속자 확인용 인증서 ARN. 비우면 위와 같은 자체 서명 인증서
  })
  default = null
}

# 입력 빈칸 internal_domain. 사설 도메인을 개인적으로 바꾸고 싶을 때만 적습니다. 기본값 null
# null이면 팀 공통값(amazon.albatross.test)을 씁니다. 고르는 곳: 4 auto-defaults.tf 의 local.internal_domain
variable "internal_domain" {
  type        = string
  description = "FastAPI가 PostgreSQL에 접속할 주소인 db.<도메인>을 등록하는 Route 53 사설 도메인입니다."
  default     = null
}

# 입력 빈칸 db_primary_private_ip. 운영 DB 서버의 사설 IP를 고정하고 싶을 때 적습니다. 기본값 null(AWS가 자동 배정)
# 쓰는 곳: 7 services.tf 의 aws_instance.node (role이 "db"인 서버의 private_ip)
variable "db_primary_private_ip" {
  type        = string
  description = "운영 DB EC2에 고정할 사설 IPv4 주소입니다. 운영 DB 서브넷에서 할당 가능한 주소를 지정합니다."
  default     = null

  # 검사: 적은 IP가 "운영 DB가 들어갈 서브넷 안에서 실제로 쓸 수 있는 주소"인가?
  # 처음 나오는 함수:
  #   try(식1, 식2) = 식1을 해 보고 오류가 나면 식2. (파이썬: try: return 식1  except: return 식2)
  #   cidrhost(범위, n) = 범위 안 n번째 주소. 예) cidrhost("10.40.20.0/24", 0) → "10.40.20.0", -1이면 마지막 주소
  #   split(구분자, 문자열) = 파이썬 문자열.split(구분자). 예) split("/", "10.40.20.0/24") → ["10.40.20.0", "24"]
  # 흐름:
  #   IP가 null이면 → true(검사 안 함)
  #   아니면 role이 "db"인 서버마다(기본값: db-a, 서브넷 10.40.20.0/24) 아래 세 가지를 try로 감싸 확인
  #   (중간에 오류가 나면 try가 false로 바꿈)
  #     1) cidrnetmask("<IP>/32") != ""     → 올바른 IPv4 주소인가
  #     2) cidrhost("<IP>/24", 0) == cidrhost("10.40.20.0/24", 0)
  #          → IP의 네트워크 시작 주소가 DB 서브넷 시작 주소와 같은가 = DB 서브넷 안에 있는가
  #          ("24"는 split("/", db_cidr)[1] 로 꺼낸 서브넷 크기)
  #     3) IP가 [cidrhost(db_cidr, 0), 1, 2, 3, -1] 목록에 없는가
  #          → ["10.40.20.0", "10.40.20.1", "10.40.20.2", "10.40.20.3", "10.40.20.255"]
  #          AWS는 서브넷마다 앞 4개와 마지막 1개 주소를 자기 용도로 예약해서 서버에 줄 수 없습니다.
  # 계산 예: "10.40.20.50" → 1) true 2) "10.40.20.0" == "10.40.20.0" true 3) 예약 목록에 없음 true → 통과
  #          "10.40.20.1"  → 3)에서 예약 주소 → false → 메시지 출력
  #          "10.40.10.50" → 2)에서 "10.40.10.0" != "10.40.20.0" → false → 메시지 출력
  validation {
    condition = var.db_primary_private_ip == null ? true : alltrue([
      for node in values(var.instances) : try(
        cidrnetmask("${var.db_primary_private_ip}/32") != "" &&
        cidrhost("${var.db_primary_private_ip}/${split("/", var.zones[node.zone].db_cidr)[1]}", 0) == cidrhost(var.zones[node.zone].db_cidr, 0) &&
        !contains([for host in [0, 1, 2, 3, -1] : cidrhost(var.zones[node.zone].db_cidr, host)], var.db_primary_private_ip),
        false,
      ) if node.role == "db"
    ])
    error_message = "Set db_primary_private_ip to a usable IPv4 address in the primary database subnet."
  }
}
