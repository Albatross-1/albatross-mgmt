# 실습 VPC의 장애·복구 시연

운영 현황에서 실습 VPC의 Web, FastAPI 또는 PostgreSQL 서버를 선택합니다. 오른쪽 **모의 장애**에서 중지할 대상의 이름, AZ와 EC2 ID를 확인하세요. DB는 현재 리더(Primary)와 대기 DB(Standby)를 함께 표시합니다. 준비 조회 중에 확인창을 열어도 중지 요청은 전송되지 않습니다. **시연 시작**을 누르면 선택한 한 대에서 실제 장애가 발생합니다.

- **모의 서비스 중지**는 Nginx 또는 FastAPI 프로세스를 비정상 종료합니다. 각 서버의 systemd가 장애를 감지해 서비스를 다시 띄웁니다. DB는 Patroni를 계속 실행한 채 현재 Primary의 PostgreSQL을 즉시 종료합니다. 접속 중인 세션과 처리 중인 트랜잭션이 끊길 수 있습니다. 새 Primary 선택과 복제는 Patroni에 맡깁니다.
- **모의 서버 중지**는 AWS FIS로 EC2 한 대를 중지합니다. 기본 구성에서는 AZ B의 모니터링 서버를 사용합니다. 기존 AZ A·C 구성은 양쪽 모니터링 서버의 최신 지표가 모두 자동 복구 준비 상태여야 합니다. Grafana가 `InstanceStopped` 조건을 평가하고, 알림을 받은 `recovery.py`가 중지 상태와 복구 정책을 재확인한 뒤 같은 EC2를 다시 켭니다. 서버를 새로 만들지 않습니다.

관리 콘솔은 중지 요청을 보낸 뒤 진행 상황만 관측합니다. 관리 VM이나 브라우저가 꺼져도 각 서버의 복구 정책은 작동합니다. 관측이 끊기면 일부 증거가 남지 않을 수 있습니다. **복구에 실패하면 장애가 계속될 수 있으니 실습 환경에서만 사용하세요.**

## 실습 VPC 연결

Team V2의 예시 서비스와 PostgreSQL 복제를 먼저 가동합니다. Web과 FastAPI는 서로 다른 AZ에서 응답해야 합니다. 웹에서 구성한 VPC나 해당 로컬 Terraform state를 연결한 기존 VPC를 선택하세요. 관리 API는 스택의 state와 AWS 인벤토리를 대조해 선택한 EC2를 찾습니다. Web과 FastAPI의 공개 HTTPS 주소를 설정하지 않았다면 API가 해당 스택의 실습용 인증서로 공개 ALB에 연결합니다. 관리 VM에서 ALB의 443 포트에 접속할 수 있어야 합니다.

### 새 인프라와 EC2 교체

Amazon Linux와 Ubuntu의 `target-v2` 구성은 기본으로 Web·FastAPI·DB 각 EC2에 AWS FIS 템플릿을 하나씩 만듭니다. EC2를 교체하면 다음 인프라 구성에 새 ID가 반영됩니다. 템플릿 하나는 EC2 한 대만 중지합니다. 모니터링 서버와 etcd 전용 서버는 대상에서 제외합니다.

계획에서 실습 VPC 전용 IAM 역할과 정책, 각 EC2의 FIS 템플릿을 확인하세요. 적용 계정에 역할 생성·전달과 FIS 템플릿 관리 권한이 필요합니다. 시연용 리소스를 준비하지 않으려면 적용 전에 `enable_failover_demo = false`로 설정하세요. 인프라 구성만으로 장애 시연이 시작되지는 않습니다.

### 기존 스택 또는 SSM 문서가 없는 계정

관리 VM에서 저장소 루트를 열고 `STACK_ID`를 웹의 VPC 카드에 표시된 스택 ID로 바꾸세요. 다음 명령은 이 계정과 리전에서 SSM 문서를 먼저 확인하고 빠진 문서만 등록합니다. 먼저 준비 상태를 읽고, 변경을 승인했을 때만 `--apply`를 실행하세요.

```sh
python3.12 deploy/scripts/prepare-failover-demo.py STACK_ID --documents-only
python3.12 deploy/scripts/prepare-failover-demo.py STACK_ID --documents-only --apply
```

명령은 관리 VM의 Terraform state를 AWS의 소유 계정, VPC, 리전, EC2 역할과 대조합니다. 관리자 프로필을 따로 쓰면 `--profile`을 지정하세요. 기존 문서는 팀의 버전 1과 내용이 일치해야 재사용합니다. `--documents-only`는 FIS 템플릿과 IAM 역할을 변경하지 않습니다. Terraform에서 FIS를 관리하지 않는 기존 실습 스택만 이 옵션을 빼고 전용 IAM 역할과 EC2별 중지 템플릿까지 준비할 수 있습니다.

**기존 VM을 업데이트할 때** 관리 이미지와 배포 소스만 갱신해도 AWS에 등록된 SSM 문서, FIS 템플릿과 모니터링 서버는 그대로 남습니다. 예약이 담긴 이전 템플릿은 사용할 수 없습니다. Terraform이 관리하는 템플릿은 해당 스택의 인프라 계획에서 고치세요. 모니터링 부팅 스크립트 변경은 EC2 교체를 유발할 수 있으므로 적용 전에 교체 대상과 데이터 볼륨을 확인하세요. 이미 실행 중인 Web과 FastAPI의 systemd 정책은 서비스 배포 시 반영됩니다.

모니터링 서버에서 대상의 최신 `albatross_recovery_ready` 값이 1일 때만 서버를 중지할 수 있습니다. `AutoRecover=false`, `InstanceStopped` 규칙 오류, 최근 기동 요청의 대기 시간 또는 시간당 한도를 확인하세요. 기본 제한은 같은 EC2에 대해 240초 간격, 시간당 3회입니다. 준비를 마치면 오른쪽 **다시 확인**으로 상태만 조회할 수 있습니다.

### 필요한 AWS 리소스

| 시연 | 관측 경로 | SSM Command 문서 이름 |
| --- | --- | --- |
| Web | 공개 ALB의 기본 경로와 `/healthz` 응답 | [`Albatross-WebFault`](../../deploy/failover-demo/ssm-document.json) |
| FastAPI | 공개 ALB의 `/api/*` 또는 Ubuntu V2의 내부 ALB와 HAProxy에서 실제 FastAPI의 응답 | [`Albatross-ApiFault`](../../deploy/failover-demo/api-ssm-document.json). 내부 ALB는 지정한 Web에서 [`Albatross-ApiProxyObservation`](../../deploy/failover-demo/api-proxy-ssm-document.json)도 실행 |
| PostgreSQL | 내부 Writer NLB, Patroni, etcd 3개 투표 노드, 예시 FastAPI가 쓰는 Writer 연결 | [`Albatross-PostgresFault`](../../deploy/failover-demo/db-ssm-document.json). 예시 API에서 Writer를 확인하므로 FastAPI 문서도 등록 |

1. SSM 문서는 표의 이름으로 등록한 Command 버전 `1`을 사용합니다. 대상 Linux EC2에는 SSM Agent 3.3.2746.0 이상이 필요합니다. Web과 FastAPI는 실행 중인 서비스의 장애 재시작 정책을 확인합니다. DB는 Patroni가 관리하는 Primary인지 다시 검사하고, 유지보수로 일시 중지된 경우에는 시연하지 않습니다. [SSM 문서 스키마](https://docs.aws.amazon.com/systems-manager/latest/userguide/documents-schemas-features.html)
2. 서버마다 [FIS 예시](../../deploy/failover-demo/fis-template.example.json)처럼 대상 ARN 한 개와 중지 동작 하나를 지정하세요. 자동 선택에는 `AlbatrossFailoverDemo=true` 승인이 필요합니다. `startInstancesAfterDuration`이 있는 템플릿은 허용하지 않습니다. [FIS의 EC2 중지 동작](https://docs.aws.amazon.com/fis/latest/userguide/fis-actions-reference.html#ec2-stop-instances)

## 기존 수동 등록

이미 수동으로 운영하는 실습 스택은 관리 VM의 `deploy/ops/inventory/failover-demo.json`에 스택을 등록합니다. 별도 `MGMT_OPS_DIR`을 쓰는 VM은 그 경로의 `inventory`에 둡니다. 실습 VPC ID와 역할에 맞는 EC2 ID를 입력합니다. FIS 템플릿이 생략됐거나 `null`인 EC2는 서비스 시연만 할 수 있습니다. Web과 FastAPI EC2를 여러 대 등록하려면 `web`이나 `api`에 대상 배열을 씁니다. 기존 단일 대상과 이전 Web 등록의 `node_id`·`fis_template_id`도 처리합니다.

```json
{
  "lab-stack": {
    "vpc_id": "vpc-0123456789abcdef0",
    "web": [
      { "node_id": "i-0123456789abcdef0", "fis_template_id": "EXTWebA" },
      { "node_id": "i-0123456789abcdef6", "fis_template_id": "EXTWebC" }
    ],
    "api": { "node_id": "i-0123456789abcdef1", "fis_template_id": "EXTApi" },
    "db": {
      "members": { "i-0123456789abcdef2": "EXTDbA", "i-0123456789abcdef3": "EXTDbC" },
      "writer_probe_node_id": "i-0123456789abcdef4"
    }
  }
}
```

Ubuntu V2처럼 공개 ALB가 Web만 연결하는 스택에서는 서버가 공개 대상 그룹에서 같은 VPC의 정상 Web EC2를 골라 내부 ALB를 확인합니다. DB Writer 확인에는 같은 스택에서 실행 중인 예시 FastAPI를 사용합니다. 기존 수동 등록에서는 `api.proxy_probe_node_id`에 공개 ALB의 정상 Web EC2 한 대를 등록합니다. API는 같은 VPC에서 발견한 내부 ALB의 고정 헬스 경로를 확인합니다. DB의 `writer_probe_node_id`에는 예시 FastAPI가 실행 중인 EC2를 등록합니다. 해당 호스트의 앱 전용 DB 계정이 임시 테이블을 만들고 쓸 수 있어야 합니다. DB 호스트에서 Patroni의 상태를 조회합니다. etcd의 사설 `2379` 포트에는 배포 때 만든 `/etc/albatross/db-ha`의 CA와 멤버 인증서로 연결합니다.

관리 API에 기존 EC2·ELB 조회 권한과 SSM의 `GetDocument`, `DescribeInstanceInformation`, `SendCommand`, `GetCommandInvocation`, `ListCommands`를 부여합니다. `SendCommand`는 역할별 문서와 실습 EC2로 한정합니다. 내부 ALB 확인을 위한 FastAPI 헬스 조회는 실습 API EC2와 등록된 확인용 Web에만 보냅니다. EC2 시연에는 리전의 `fis:ListExperimentTemplates`와 승인된 템플릿에 대한 `fis:GetExperimentTemplate`, `fis:StartExperiment`, `fis:TagResource`와 실행 기록을 읽는 `fis:GetExperiment`, `fis:ListExperiments`가 필요합니다. 중지된 서버의 `ec2:StartInstances` 권한은 복구를 담당하는 모니터링 서버의 역할에 필요합니다. [SSM 권한](https://docs.aws.amazon.com/systems-manager/latest/userguide/run-command.html) · [AWS FIS 권한](https://docs.aws.amazon.com/service-authorization/latest/reference/list_fis.html)

EC2의 이름은 화면에 표시합니다. 대상은 VPC와 인스턴스 ID, AWS `Role` 태그, 가용 영역으로 확인합니다. DB 시연을 승인하면 Patroni에서 현재 Primary와 Standby를 다시 확인합니다.

## 조회와 저장

- `GET /api/stacks/{stack_id}/failover-demo`에 선택한 `vpc_id`, `node_id`, `workload`를 보내면 응답의 `scope`에서 같은 선택을 확인할 수 있습니다. `workloads`에는 실제 대상, 작업별 가능 여부와 최근 기록이 담깁니다. `active_run`으로 이 VPC에서 진행 중인 시연을 확인합니다. 시작 요청은 같은 경로의 `POST`에 `Idempotency-Key`와 `workload`, `kind`, `vpc_id`, `node_id`를 보냅니다. DB 시연은 확인창의 `standby_id`도 보냅니다. 실행 상태는 `GET /api/stacks/{stack_id}/failover-demo/runs/{run_id}`에서 같은 대상 범위로 조회합니다.
- 관리 PostgreSQL의 `albatross_failover_demo_run`과 `albatross_failover_demo_event`에 시연과 관측 시각을 저장합니다. 같은 스택이나 VPC에서 한 시연만 실행하며, 같은 스택의 Terraform 변경과 서비스 시작·중지도 잠급니다.
- Web과 FastAPI는 기존 프로세스가 종료된 시각, systemd 재시작 횟수 증가, 장애 중 다른 AZ의 응답, 원래 노드의 응답 복귀를 구분합니다. 다른 AZ 응답을 관측하기 전에 원래 서비스가 돌아오면 전환 성공으로 기록하지 않습니다.
- 서버는 모니터링 서버가 AWS에서 받은 `stopped → pending` 응답의 시각과 AZ, 같은 EC2의 실행 상태, 서비스 응답을 차례로 확인합니다. 수동으로 기동했거나 이전 요청의 지표만 남았다면 자동 복구를 확정하지 않습니다.
- DB는 새 Primary 승격, 예시 앱 계정으로 Writer 경로에서 실행한 임시 쓰기와 롤백, 기존 노드의 복제 재합류를 기록합니다. 기존 Primary가 그대로 돌아온 경우 쓰기와 복제 확인 결과를 별도로 남깁니다. [Patroni 상태 조회](https://patroni.readthedocs.io/en/latest/rest_api.html#health-check-endpoints)
- **장애 타임라인**에서 스택의 최근 시연 50개 이벤트를 최신순으로 읽습니다. 시연에서 확인한 중지와 복구는 **모의 사고**로 표시합니다. 전체 인프라 삭제는 운영 현황의 정상 Terraform 실행 기록에 남습니다. `GET /api/stacks/{stack_id}/failover-demo/timeline`은 이전 VPC 기록도 읽습니다. `vpc_id`를 주면 지정한 VPC의 기록만 조회합니다.
