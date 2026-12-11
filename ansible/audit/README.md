# Albatross 운영 점검

Linux 기본 점검은 설치된 systemd 유닛을 확인해 Unix·Nginx·PostgreSQL 적용 범위를 선택합니다.

## 2026 KISA 점검 기준

한국인터넷진흥원의 2026년 「주요정보통신기반시설 기술적 취약점 분석·평가 방법 상세가이드」에서 현재 프로젝트에 해당하는 Unix 서버 67개, Nginx 20개, PostgreSQL 12개를 선정했습니다. [항목별 기준 목록](files/kisa_controls.json)에 점검 항목, 중요도, 원문 시작 페이지, 점검·조치 방법이 있습니다.

| 범위 | 자동 점검 |
| --- | --- |
| Unix | 팀 점검 스크립트 U-01~U-67 |
| Nginx | WEB-04·16·18·19 설정과 로컬 HTTP의 서버 버전 표시 |
| PostgreSQL | D-08 기본 클러스터의 비밀번호 저장 기본값과 SCRAM 이외 방식의 저장 건수 |
| Unix 프로젝트 기준 | auditd 유닛의 설치·활성·가동 설정 |
| OpenSCAP | 등록한 OS 프로파일과 데이터스트림에서 감사 패키지·서비스 두 규칙의 판정 |

목록에서 `method: automatic`이고 내장 점검 또는 Git 스크립트가 준비된 항목이 실행 대상에 포함됩니다. KISA 코드, 프로젝트 기준 ID와 OpenSCAP의 CCE ID는 원래 식별자를 사용합니다. WEB-16의 자동 판정은 표준 Nginx 설정과 로컬 HTTP 응답을 검사합니다.

## UNIX 항목 조치

`remediate-kisa.yml`은 자동 판정 UNIX 항목 U-04, U-05, U-10, U-16, U-18, U-19, U-20, U-21, U-22, U-29와 `linux.auditd.service`를 처리합니다. U-16·18·19·20·21·22·29는 점검 코드와 같은 소유자·권한 상한을 적용합니다. U-04는 배포판의 `pwconv`를 실행하고, U-05·10은 운영자가 `계정명:새UID` 매핑을 지정해야 합니다.

파일 권한과 계정 조치에는 Python 3.9 이상이 필요합니다. 대상 호스트의 Python 경로를 고정하려면 인벤토리에 `ansible_python_interpreter`를 지정하세요. 독립 실행용 `U-*.sh`는 POSIX 셸과 `python3`를 쓰며, `KISA_PYTHON`으로 Python 경로를 지정할 수 있습니다.

`kisa_apply=true`로 적용합니다. `kisa_rollback=true`로 해당 항목의 마지막 백업을 복구합니다. 명령에서 적용과 롤백을 모두 생략하면 미리보기입니다. 기본 백업 경로는 `/var/backups/kisa/`입니다. 경로를 바꾸더라도 백업 디렉터리는 root가 소유하고 권한은 0700 이하로 유지하세요.

U-05는 기본적으로 passwd의 UID 필드만 원자적으로 교체합니다. 홈 소유권 변경은 `kisa_u05_chown_home=true`로 선택할 수 있습니다. 시스템 경로, 심볼릭 링크를 거치는 홈, 다른 계정과 공유하는 홈은 변경할 수 없습니다.

U-18은 호스트의 OS 계열에 따라 정책을 정합니다. Rocky와 Amazon Linux가 속한 RedHat 계열은 적용 요청 시 `/etc/shadow`를 0400 이하로 조치하고 Ubuntu·Debian 등은 점검만 합니다. `vmware` 같은 외부 서버 그룹도 같은 기준을 따릅니다. 그룹에서 조치를 끄려면 인벤토리의 `group_vars/<그룹명>.yml`에 `kisa_shadow_policy: inspect`를 지정합니다.

U-20은 (x)inetd 설정과 `/etc/xinetd.d/`, `/etc/systemd/` 아래 일반 파일에 0600 상한을 적용합니다. U-21은 rsyslog 드롭인도 검사합니다. syslog 설정이 없고 journald만 가동 중이면 관리 화면과 보고서에 해당 없음으로 표시합니다. 이 UNIX 조치 항목들은 CCE 점검과 같은 판정 함수를 사용합니다. [KISA 2026 상세가이드](https://www.krcert.or.kr/kr/bbs/view.do?bbsId=B0000127&menuNo=205021&nttId=71928)

auditd는 systemd로 시작합니다. 패키지가 없으면 `ID`와 `ID_LIKE`를 확인해 Debian 계열에서는 `apt-get`, RPM 계열에서는 `dnf` 또는 `yum`으로 설치합니다. 중지는 `service auditd stop`을 먼저 시도하고 필요하면 `auditctl --signal stop`을 사용합니다. 롤백 뒤 실제 상태가 백업과 다르면 JSON의 `detail`에 차이를 기록합니다. [CCE 조치 안내](../docs/cce-remediation.md)

## 팀 점검 스크립트 등록

항목별 Bash 스크립트는 코드명으로 저장합니다. 예를 들어 `U-16.sh`, `WEB-16.sh`, `D-08.sh`를 아래 위치에 둡니다.

```text
files/checks/unix/U-16.sh
files/checks/web/WEB-16.sh
files/checks/db/D-08.sh
```

같은 커밋의 `files/kisa_controls.json`에서 항목을 `automatic`으로 등록합니다. 기존 자동 항목과 코드명이 같은 스크립트를 추가하면 그 파일이 해당 항목의 점검에 사용됩니다. 스크립트는 `ALBATROSS_OS_ID`, `ALBATROSS_OS_VERSION`으로 배포판과 버전을 확인할 수 있습니다.

읽기 전용 점검 결과는 UTF-8 JSON 한 건을 표준 출력에 쓰고 종료 코드 `0`을 반환합니다. `status`는 `pass`, `fail`, `not_applicable` 중 하나이며, `evidence`에는 판정에 사용한 관측값을 기록합니다. `pass`와 `fail` 모두 점검이 정상 수행된 결과입니다.

```json
{"status":"pass","evidence":"확인한 설정과 기준 기록"}
```

CCE-UNIX 팀 스크립트는 `schema_version`과 항목 코드가 포함된 JSON을 반환합니다. 종료 코드 `0`과 `1`은 JSON의 양호·취약 판정을 사용하고, `2`는 수동 확인으로 표시합니다. 보고서 근거는 요약과 상세 관측값을 합해 최대 1024자로 저장합니다. 형식 오류, 항목 코드 불일치, 시간 초과는 실행 오류로 기록합니다.

기본 Unix 스크립트와 공통 파일은 이 커밋에서 가져왔습니다. 관리 앱에 포함한 U-45와 U-49는 RPM 계열의 DNF 캐시와 로그를 쓰지 않도록 패치 확인을 수동으로 남깁니다. [CCE-UNIX의 c277a42](https://github.com/Albatross-1/CCE-UNIX/tree/c277a420ab53f0bc6979b928689c888a645121ec/check)

웹에서 CCE 저장소와 브랜치를 고르고 **스크립트 동기화**를 누르면 해당 브랜치의 `check/` 파일을 사용합니다. 워커는 관리 앱에 고정된 플레이북과 항목 목록으로 점검을 실행합니다. `MGMT_AUDIT_REPO_DIR`에는 통합 저장소 또는 플레이북이 저장소 루트에 있는 기존 점검 체크아웃을 쓸 수 있습니다.

## 점검 기준값(인자)

KISA 가이드가 "승인 목록", "지정된 IP", "기관 정책"으로 남긴 값은 항목별 기준값으로 넘깁니다. 기준값이 있으면 스크립트가 양호·취약으로 판정하고, 필요한 기준값이 없으면 지금처럼 수동 확인(종료 코드 2)으로 남습니다.

1. `deploy/cce-baseline.policy.example.json`을 `cce-baseline.policy.json`으로 복사해 팀 기준(허용 역할, 비밀번호 사용 기간, 버전 기준 등)을 채웁니다.
2. Terraform 출력과 합쳐 기준값 파일을 만듭니다. DB 접속 허용 CIDR, 내부 API 주소, ALB TLS 여부가 자동으로 들어갑니다.

   ```bash
   terraform -chdir=terraform/target-v2-ubuntu output -json > /tmp/tf.json
   python3 deploy/scripts/cce-baseline.py --terraform /tmp/tf.json \
       --policy deploy/cce-baseline.policy.json --output ops/inventory/cce-baseline.json
   ```

3. 만든 파일을 `ops/inventory/cce-baseline.json`에 둡니다. 워커 컨테이너에서는 `/etc/albatross/cce-baseline.json`(`MGMT_CCE_BASELINE_FILE` 기본값)으로 보이며, 파일이 없으면 기준값 없이 점검합니다. 워커가 `albatross_cce_baseline` 변수로 넘기고, [audit.yml](audit.yml)이 대상 서버의 `ALBATROSS_CCE_BASELINE` 환경 변수로 전달합니다.

인수를 받는 UNIX 항목: U-07·U-09 `--allow 목록`, U-28 `--strict`, U-36·U-39 `--unused`, U-38 `--allow-services 목록`, U-64·U-66 `--policy 파일`, U-65 `--approved-source 주소`.

기준값은 항목 코드별 JSON입니다. DB·WEB 스크립트는 `ALBATROSS_CCE_BASELINE`에서 자기 코드의 값을 읽고, `args`가 있는 항목은 그 값을 스크립트 인수로 받습니다. `"@이름"` 인수는 `files`의 내용을 쓴 임시 파일 경로로 바뀝니다.

```json
{
  "D-10": {"allowed_cidrs": ["10.20.1.0/24"]},
  "U-65": {"args": ["--approved-source", "169.254.169.123"]},
  "U-66": {"args": ["--policy", "@policy"], "files": {"policy": "auth,authpriv.* /var/log/auth.log\n"}}
}
```

## 점검 실행

관리 화면의 **CCE 점검**에서 승인한 스크립트를 동기화한 뒤 등록 노드와 범위를 선택해 **점검 실행**을 누릅니다. 관리 워커는 승인된 Git 리비전의 [audit.yml](audit.yml)을 노드별로 실행합니다. 워커가 `target` 인벤토리, 검증된 SSH 설정, `albatross_cce_archive` 및 `albatross_report_path`를 준비하고 결과를 저장합니다. `recheck.yml`을 단독으로 실행하려면 `target` 그룹이 있는 인벤토리와 CCE 아카이브, 보고서 경로를 준비하세요. 두 경로는 Ansible 컨트롤러 기준으로 `--extra-vars`에 넘깁니다. 수집을 요청한 상태에서 값이 빠지면 호스트에 접속하기 전에 오류가 납니다. auditd 활성화만 하려면 `kisa_recheck_collect=false`를, 보고서만 수집하려면 `kisa_recheck_enable_auditd=false`를 지정하세요. [워커 설정](../../docs/operations/api.md#cce-점검-및-보고서)

## CCE 일괄 조치

새 `remediate-cce.yml`은 Unix·Nginx·PostgreSQL의 미준수 항목을 여러 개 받아 한 번에 처리합니다. 항목마다 조치 전에 현재 점검을 다시 실행하고, 변경 뒤 같은 CCE 저장소의 점검 스크립트로 재검증합니다.

기준 목록의 99개 항목을 모두 다룹니다. 이 가운데 14개는 기본 조치기가 처리하고, 69개는 코드별 필수값과 허용 작업을 입력하면 실행합니다. 계정 이전, 네트워크 차단, 권한 이관, 패치처럼 영향 확인이 필요한 16개는 `manual_required`로 표시하고 자동 변경하지 않습니다.

`cce_apply` 기본값은 `false`입니다. 먼저 계획을 확인하고, 실제 조치 때만 `true`로 설정합니다. 저장소별 점검 스크립트 경로와 정책 입력 예시는 [CCE 조치 안내](../../docs/operations/cce-remediation.md)에 있습니다.

아래는 `ansible/audit/`에서 실행하는 구문 검사입니다.

```bash
ansible-playbook -i 'target,' --syntax-check audit.yml recheck.yml remediate-kisa.yml remediate-cce.yml
```

- [CCE 조치와 재점검](../../docs/operations/cce-remediation.md)
- [Web·API 배포](../docs/deploy.md)
- [PostgreSQL 백업과 복구](../docs/db-operations.md)
- [운영 지표 수집](../docs/metrics.md)
