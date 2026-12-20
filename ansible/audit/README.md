# Albatross 운영 점검

Linux 기본 점검은 설치된 systemd 유닛을 확인해 Unix·Nginx·PostgreSQL 적용 범위를 선택합니다.

## 점검 실행

관리 화면의 **CCE 점검**에서 저장소별 커밋을 확인한 뒤 등록 노드와 범위를 선택해 **점검 실행**을 누릅니다. 관리 워커는 승인된 Git 리비전의 [audit.yml](audit.yml)을 노드별로 실행합니다. 워커가 `target` 인벤토리, 검증된 SSH 설정, `albatross_cce_archive` 및 `albatross_report_path`를 준비하고 결과를 저장합니다. `recheck.yml`을 단독으로 실행하려면 `target` 그룹이 있는 인벤토리와 CCE 아카이브, 보고서 경로를 준비하세요. 두 경로는 Ansible 컨트롤러 기준으로 `--extra-vars`에 넘깁니다. 경로가 빠지면 호스트에 접속하기 전에 오류가 납니다. 재점검은 근거만 수집합니다. 감사 서비스 조치는 `remediate-kisa.yml`의 `linux.auditd.service`로 실행합니다. [워커 설정](../../docs/operations/api.md#cce-점검-및-보고서)

### 관리 화면에서 항목 하나를 조치할 때

관리 워커가 선택한 커밋의 조치 파일과 공통 파일을 묶어서 한 번만 전송합니다. 사용자가 적용을 누르면 같은 플레이북에서 먼저 `--dry-run`을 실행합니다. 워커가 현재 등록과 승인한 계획, 변경 전 상태, 동의 조건을 대조합니다. 결과가 달라지거나 승인을 받지 못하면 적용하지 않습니다. 이때 변경 계획을 다시 확인하세요.

적용과 롤백이 끝나면 조치 항목과 설정을 공유하는 항목만 다시 점검합니다. 보고서에서 **같은 범위 재점검**을 누르면 선택한 범위 전체를 확인합니다.

## 2026 KISA 점검 기준

한국인터넷진흥원의 2026년 「주요정보통신기반시설 기술적 취약점 분석·평가 방법 상세가이드」에서 현재 프로젝트에 해당하는 Unix 서버 67개, Nginx 20개, PostgreSQL 12개를 선정했습니다. [항목별 기준 목록](files/kisa_controls.json)에 점검 항목, 중요도, 원문 시작 페이지, 점검·조치 방법이 있습니다.

| 범위 | 자동 점검 |
| --- | --- |
| Unix | 팀 점검 스크립트 U-01~U-67 |
| Nginx | WEB-04·16·18·19 설정과 로컬 HTTP의 서버 버전 표시 |
| PostgreSQL | D-08 기본 클러스터의 비밀번호 저장 기본값과 SCRAM 이외 방식의 저장 건수 |
| Unix 프로젝트 기준 | auditd 유닛의 설치·활성·가동 설정 |

`method: automatic`이고 내장 점검 또는 Git 스크립트가 준비된 항목을 실행합니다. WEB-16은 표준 Nginx 설정과 로컬 HTTP 응답을 검사합니다.

서버에 `auditd`를 설치했는지, 부팅할 때 자동으로 시작하는지, 지금 실행 중인지 따로 확인합니다. KISA 보고서에는 Unix(`U-xx`), Web(`WEB-xx`), DBMS(`D-xx`) 항목만 집계합니다.

## UNIX 항목 조치

관리 앱은 점검을 시작할 때 선택한 CCE-UNIX `main` 커밋에서 점검과 조치 스크립트를 함께 동기화합니다. UNIX 보고서는 계약 v2와 `--describe` 메타데이터를 확인한 항목에 조치 실행 또는 수동 안내를 표시합니다. `remediate-kisa.yml`은 실행할 fix와 같은 SHA의 점검 파일을 대상 한 대에 임시로 복사합니다.

기본은 미리보기입니다. `kisa_apply=true`로 적용하고 `kisa_rollback=true`와 `kisa_backup_id`로 백업을 복구합니다. SSH·인증·shadow에 영향을 주는 항목에는 운영자 동의가 필요합니다. [UNIX 명령과 기존 백업 복구](../docs/cce-remediation.md)

안내 전용 항목은 콘솔에서 대상 배포판에 맞는 적용·복구 명령을 확인할 수 있습니다. 운영자가 원본을 보관하고 명령을 직접 실행합니다. `remediate-kisa.yml`은 안내 전용 항목의 작업 요청을 거부합니다.

## PostgreSQL 항목 조치

D 항목은 점검할 때 고정한 CCE-DBMS `main` 커밋의 점검과 조치 스크립트를 사용합니다. 같은 `remediate-kisa.yml`로 미리보기, 적용, 롤백을 실행합니다. D-02·D-03은 primary에서, D-08·D-14·D-26은 서버마다 실행합니다. 나머지 7개는 수동 조치 안내를 표시합니다. [PostgreSQL 조치와 기준값](../docs/cce-remediation.md#postgresql-항목-조치-cce-dbms)

## 팀 점검 스크립트 등록

**팀 저장소에서 `check/`를 바꾸면 같은 항목의 `fix/`도 수정해서 한 커밋에 올려 주세요.** 관리 앱은 두 파일을 같은 커밋에서 읽습니다. 파일이 서로 다른 판정 기준을 쓰면 조치 후에도 취약으로 남을 수 있습니다.

| 저장소 | 점검 파일 예시 | 함께 수정할 조치 파일 |
| --- | --- | --- |
| CCE-UNIX | `check/U-16.sh` | `fix/U-16-fix.sh` |
| CCE-WEB | `check/WEB-16.sh` | `fix/WEB-16-fix.sh` |
| CCE-DBMS | `check/D-08.sh` | `fix/D-08-fix.sh` |

병합 전에 `--contract-version`이 `2`를 반환하는지, `--describe`의 항목 코드와 동의 조건이 맞는지 확인하세요. 격리된 대상에서 미리보기와 적용 결과를 확인한 뒤 재점검합니다. 롤백을 지원하면 원래 설정으로 돌아오는지 확인하세요. 점검과 조치 파일이 짝을 이루지 않거나 조치 설명을 검증할 수 없으면 관리 화면에서 해당 조치를 제공하지 않습니다.

<details>
<summary>기본 점검을 추가하는 개발자용 예시</summary>

### 관리 앱에 기본 점검 추가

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

CCE-DBMS 점검 결과에는 `verdict_reason`과 `observations`가 더 들어 있을 수 있습니다. `verdict_reason`은 판정 이유를 적은 한 문장이고 `observations`는 대상마다 현재값, 기준, 충족 여부(`ok`), 판정을 정한 행인지(`decisive`), 메모를 담은 표입니다. `cce_checks.py`는 두 필드를 보고서에 그대로 넘기되 형식이 틀린 행만 버리고 점검은 계속합니다. 행은 30개, 문자열은 200자(판정 이유는 600자)까지만 남깁니다. 비밀번호 해시와 접속 문자열, `password=`·`PGPASSWORD=`·`sslkey=` 뒤의 값, `-----BEGIN`으로 시작하는 키 블록은 행을 지우지 않고 값만 `(값 숨김)`으로 바꿉니다. 관리 API도 저장과 조회 때 같은 규칙으로 한 번 더 가립니다.

12개 DBMS 항목의 결과에는 고쳐야 할 줄만 모은 `fix_snippet`도 실립니다. `language`(`sql`, `ini`, `json`, `shell`), `title`, `lines`(최대 20줄, 줄당 200자)로 이뤄지며 양호이거나 수집에 실패하면 `null`입니다. 주석(`--`, `#`, `//`)에는 현재값과 `주의!` 문구가 들어 있습니다. `cce_checks.py`는 형식이 맞을 때만 조각을 넘깁니다. 형식이 틀리면 조각만 빼고 점검은 계속합니다. 조각에서 비밀값 패턴이나 SQL 비밀번호 상수(`PASSWORD '…'`)가 보이면 줄 하나만 지우는 대신 조각을 통째로 버립니다. 일부 줄만 빠진 조각은 잘못된 조치가 되기 때문입니다. 관리 API도 저장과 조회 때 같은 검사를 한 번 더 거칩니다.

DBMS 범위를 점검하면 `SELECT pg_is_in_recovery()`를 읽기 전용으로 한 번 실행해 노드 역할(`writer`, `streaming`)을 보고서의 `dbms_role`에 기록합니다. 이 조회가 실패해도 점검은 실패로 처리하지 않으며 `dbms_role`만 `null`로 남습니다.

기본 Unix 스크립트와 공통 파일은 이 커밋에서 가져왔습니다. 관리 앱에 포함한 U-45와 U-49는 RPM 계열의 DNF 캐시와 로그를 쓰지 않도록 패치 확인을 수동으로 남깁니다. [CCE-UNIX의 c277a42](https://github.com/Albatross-1/CCE-UNIX/tree/c277a420ab53f0bc6979b928689c888a645121ec/check)

팀 설정에서 **CCE 점검**을 열면 세 저장소의 `main`을 동기화합니다. 다른 브랜치를 시험할 때는 웹에서 CCE 저장소와 브랜치를 고르고 **스크립트 동기화**를 누르면 해당 브랜치의 `check/` 파일로 점검합니다. 다른 브랜치에서는 조치 스크립트를 실행하지 않습니다. 워커는 관리 앱에 고정된 플레이북과 항목 목록으로 점검을 실행합니다. `MGMT_AUDIT_REPO_DIR`에는 통합 저장소 또는 플레이북이 저장소 루트에 있는 기존 점검 체크아웃을 쓸 수 있습니다.

</details>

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

## CCE 일괄 조치

새 `remediate-cce.yml`은 Unix·Nginx·PostgreSQL의 미준수 항목을 여러 개 받아 한 번에 처리합니다. 항목마다 조치 전에 현재 점검을 다시 실행하고, 변경 뒤 같은 CCE 저장소의 점검 스크립트로 재검증합니다.

기준 목록의 99개 항목을 모두 다룹니다. 이 가운데 14개는 기본 조치기가 처리하고, 69개는 코드별 필수값과 허용 작업을 입력하면 실행합니다. 계정 이전, 네트워크 차단, 권한 이관, 패치처럼 영향 확인이 필요한 16개는 `manual_required`로 표시하고 자동 변경하지 않습니다.

`cce_apply` 기본값은 `false`입니다. 먼저 계획을 확인하고, 실제 조치 때만 `true`로 설정합니다. 저장소별 점검 스크립트 경로와 정책 입력 예시는 [CCE 조치 안내](../../docs/operations/cce-remediation.md)에 있습니다.

후속 정리가 필요합니다. `remediate_cce.py`에는 D-08을 처리하는 별도 코드가 남아 있습니다. CCE-DBMS의 조치 스크립트와 동작이 다르므로 한쪽으로 합쳐야 합니다. 그 전까지 D 항목 하나를 조치할 때는 관리 화면이나 `remediate-kisa.yml`을 사용하세요.

아래는 `ansible/audit/`에서 실행하는 구문 검사입니다.

```bash
ansible-playbook -i 'target,' --syntax-check audit.yml recheck.yml remediate-kisa.yml remediate-cce.yml
```

- [CCE 조치와 재점검](../../docs/operations/cce-remediation.md)
- [Web·API 배포](../docs/deploy.md)
- [PostgreSQL 백업과 복구](../docs/db-operations.md)
- [운영 지표 수집](../docs/metrics.md)
