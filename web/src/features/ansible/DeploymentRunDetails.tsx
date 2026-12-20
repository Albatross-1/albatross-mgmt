import { useEffect, useState } from 'react' /* 배포 상세에 필요한 React 기능을 불러온다 */
import { requestJson } from '../../api/client.ts' /* 배포 상세에 필요한 client.ts 모듈을 불러온다 */
import { usePageVisible } from '../../observations/visibility' /* 배포 상세에 필요한 visibility 모듈을 불러온다 */
import { ChevronDown, CircleSlash, Clock3, ListChecks, Package, ShieldCheck } from 'lucide-react' /* 배포 상세에 쓸 아이콘을 선택한다 */
import { formatDateTime, formatDateTimeWithSeconds } from '../../utils/time' /* 배포 상세에 필요한 time 모듈을 불러온다 */
import { ResourceMark } from '../../components/visuals' /* 배포 상세에 필요한 visuals 모듈을 불러온다 */
import type { ResourceStatus } from '../../components/visuals' /* visuals에서 타입 정보만 가져온다 */
import { stopBackup, stopBackupNextStep, stopBackupReasons } from './stopBackup' /* 배포 상세에 필요한 stopBackup 모듈을 불러온다 */
import '../../consoleDisclosure.css' /* 배포 상세 화면에 consoleDisclosure.css 스타일을 적용한다 */

type Stage = { seq: number; step: string; status: string; code: string; backup_id?: string; backup_at?: string | null } /* 배포 상세에서 사용할 Stage 타입을 정의한다 */
export type Action = 'start' | 'stop' /* 배포 상세에서 사용할 Action 타입을 정의한다 */
export type Deployment = { /* 배포 상세에서 사용할 Deployment 타입을 정의한다 */
  stack_id: string /* 스택 ID 항목에 대응하는 값을 지정한다 */
  run_id: string; source_revision: string; status: 'queued' | 'running' | 'succeeded' | 'failed' /* 실행 ID 항목에 대응하는 값을 지정한다 */
  action: Action /* 작업 항목에 대응하는 값을 지정한다 */
  retry_of: string | null; created_at: string; vpc_id: string | null; vpn_endpoint_id: string | null; events: Stage[] /* retry_of 항목에 대응하는 값을 지정한다 */
} /* Deployment의 처리 범위를 닫는다 */

const statusLabels: Record<string, string> = { /* 배포 상세의 상태 라벨 목록을 정한다 */
  queued: '대기 중', running: '진행 중', succeeded: '완료', failed: '실패', skipped: '건너뜀', /* 대기 값에 표시할 문구를 연결한다 */
} /* 배포 상세의 처리 범위를 닫는다 */
const stageLabels: Record<string, string> = { /* 배포 상세의 stageLabels을 정한다 */
  source: '배포 소스 버전', terraform: '인프라 확인', vpn: 'Client VPN', inventory: '인벤토리와 사설 SSH 경로', ssh: 'SSH 호스트 키와 OS', /* 원본 값에 표시할 문구를 연결한다 */
  deployment: '플레이북 실행', preflight: '배포 준비', prepare_hosts: '호스트 준비', telegraf: 'Telegraf 설정', /* 배포 값에 표시할 문구를 연결한다 */
  postgresql: 'PostgreSQL', fastapi: 'FastAPI', nginx: 'Nginx', initial_backup: '초기 백업', logs: 'Loki 로그 수집', /* 설치 단계별 표시 이름을 연결한다 */
  postgresql_verify: 'PostgreSQL 쿼리', fastapi_verify: 'FastAPI DB 조회', nginx_verify: 'Nginx 응답', /* postgresql_verify 항목에 대응하는 값을 지정한다 */
  postgresql_stop: 'PostgreSQL 중지', fastapi_stop: 'FastAPI 중지', nginx_stop: 'Nginx 중지', /* postgresql_stop 항목에 대응하는 값을 지정한다 */
  stop_backup: '중지 전 DB 백업', /* stop_backup 값에 표시할 문구를 연결한다 */
} /* 배포 상세의 처리 범위를 닫는다 */
export const stageDetails: Record<string, string> = { /* 배포 상세의 stageDetails을 정한다 */
  ...stopBackupReasons, /* 배포 상세에서 앞 단계의 결과에 stopBackupReasons, 처리를 이어 간다 */
  backup_running: 'DB를 멈추기 전에 S3에 백업합니다.', /* 백업 실행 중인 항목에 대응하는 값을 지정한다 */
  backup_verified: 'S3에서 백업과 덤프 크기를 확인했습니다.', /* backup_verified 항목에 대응하는 값을 지정한다 */
  earlier_backup_kept: '앞선 중지에서 확인한 백업을 유지합니다.', /* earlier_backup_kept 값에 표시할 문구를 연결한다 */
  backup_disabled: 'S3 백업이 꺼진 스택입니다.', /* 백업 비활성 상태 항목에 대응하는 값을 지정한다 */
  database_not_installed: 'PostgreSQL을 설치하기 전입니다.', /* database_not_installed 항목에 대응하는 값을 지정한다 */
  application_database_absent: '백업할 앱 DB가 없습니다.', /* application_database_absent 값에 표시할 문구를 연결한다 */
  source_changed: '등록한 버전과 실행기의 플레이북이 일치하지 않습니다.', /* 원본 변경된 값에 표시할 문구를 연결한다 */
  source_unavailable: '등록한 플레이북을 읽을 수 없습니다.', /* source_unavailable 값에 표시할 문구를 연결한다 */
  source_verified: '서버에 등록된 플레이북 버전을 확인했습니다.', /* source_verified 값에 표시할 문구를 연결한다 */
  terraform_outputs_missing: '현재 스택의 Terraform 출력이 없습니다. 인프라를 먼저 구성하세요.', /* Terraform 출력값 누락된 값에 표시할 문구를 연결한다 */
  terraform_scope: '선택한 스택의 Terraform 상태와 AWS 리소스를 확인하세요.', /* Terraform 범위 값에 표시할 문구를 연결한다 */
  terraform_busy: '인프라 작업이 끝난 뒤 배포를 다시 시도하세요.', /* Terraform 작업 진행 여부 값에 표시할 문구를 연결한다 */
  terraform_state_changed: '배포 준비 중 Terraform 상태가 변경됐습니다.', /* Terraform 상태 변경된 값에 표시할 문구를 연결한다 */
  vpn_output_missing: '현재 스택에 Client VPN 엔드포인트 출력이 없습니다.', /* vpn_output_missing 값에 표시할 문구를 연결한다 */
  vpn_scope: 'Terraform이 가리키는 VPN과 선택한 VPC, 리전 또는 TCP 443 설정이 일치하지 않습니다.', /* vpn_scope 항목에 대응하는 값을 지정한다 */
  vpn_pending: 'Client VPN 연결, 라우팅 또는 인증 규칙이 아직 준비되지 않았습니다.', /* vpn_pending 항목에 대응하는 값을 지정한다 */
  vpn_profile_invalid: '스택의 기존 OpenVPN 프로필을 확인할 수 없습니다.', /* vpn_profile_invalid 값에 표시할 문구를 연결한다 */
  vpn_start_failed: 'OpenVPN 서비스를 시작하지 못했습니다.', /* vpn_start_failed 항목에 대응하는 값을 지정한다 */
  vpn_public_443_unreachable: '관리 VM에서 현재 Client VPN의 외부 TCP 443에 연결할 수 없습니다.', /* vpn_public_443_unreachable 값에 표시할 문구를 연결한다 */
  vpn_private_ssh_unreachable: '이 스택의 VPN을 통한 사설 TCP 22 연결을 확인할 수 없습니다.', /* vpn_private_ssh_unreachable 값에 표시할 문구를 연결한다 */
  vpn_profile_refreshed: '이전 VPN 프로필을 현재 엔드포인트로 갱신했고 외부 TCP 443에 연결했습니다.', /* vpn_profile_refreshed 값에 표시할 문구를 연결한다 */
  vpn_tcp_443_verified: '현재 VPN 엔드포인트의 외부 TCP 443에 연결했습니다.', /* vpn_tcp_443_verified 값에 표시할 문구를 연결한다 */
  vpn_private_22_verified: '등록된 모든 대상의 사설 TCP 22가 이 스택의 VPN 장치를 사용합니다.', /* vpn_private_22_verified 값에 표시할 문구를 연결한다 */
  inventory_mismatch: '등록된 서버의 EC2 ID, 역할 또는 사설 IP가 현재 AWS와 일치하지 않습니다.', /* inventory_mismatch 값에 표시할 문구를 연결한다 */
  inventory_configuration_invalid: 'Terraform 인벤토리의 역할 그룹과 사설 SSH 설정을 확인하세요.', /* 인벤토리 구성 유효하지 않은 항목에 대응하는 값을 지정한다 */
  ec2_stopped: '중지된 EC2가 있습니다. 서비스를 가동하려면 먼저 EC2를 시작하세요.', /* ec2_stopped 값에 표시할 문구를 연결한다 */
  ec2_state_changing: 'EC2 상태가 바뀌는 중입니다. 전환이 끝난 뒤 다시 시도하세요.', /* ec2_state_changing 항목에 대응하는 값을 지정한다 */
  ssh_keys_unavailable: 'EC2 부팅 로그에서 검증 가능한 SSH 호스트 키를 찾지 못했습니다.', /* ssh_keys_unavailable 항목에 대응하는 값을 지정한다 */
  ssh_or_os_unverified: '등록한 호스트 키·서버 인증 또는 OS 버전을 확인하지 못했습니다.', /* ssh_or_os_unverified 값에 표시할 문구를 연결한다 */
  ssh_and_os_verified: '등록한 호스트 키로 접속해 관리 대상의 OS를 확인했습니다.', /* ssh_and_os_verified 값에 표시할 문구를 연결한다 */
  aws_lookup_failed: '등록된 AWS 계정에서 현재 리소스 지정을 확인하지 못했습니다.', /* aws_lookup_failed 값에 표시할 문구를 연결한다 */
  credentials_missing: '이 스택의 서버 배포 자격 증명 또는 Vault 파일이 준비되지 않았습니다. 이미 배포한 적이 있거나 Vault 파일이 하나만 있으면 자동으로 만들지 않습니다.', /* 자격 증명 누락된 값에 표시할 문구를 연결한다 */
  vault_generated: '처음 가동하는 스택이라 Vault와 암호 파일을 새로 만들었습니다.', /* vault_generated 값에 표시할 문구를 연결한다 */
  vault_generation_failed: 'Vault를 자동으로 만들지 못했습니다. 관리 VM의 recovery 폴더 권한과 Ansible 이미지를 확인하세요.', /* vault_generation_failed 항목에 대응하는 값을 지정한다 */
  artifacts_missing: '배포에 필요한 API 소스, Web 빌드 또는 실행 파일이 준비되지 않았습니다.', /* artifacts_missing 값에 표시할 문구를 연결한다 */
  deployment_busy: '이 스택의 다른 서비스 배포가 실행 중입니다.', /* 배포 작업 진행 여부 값에 표시할 문구를 연결한다 */
  worker_interrupted: '실행기가 중단됐습니다. 실행 결과를 확인한 뒤 재시도하세요.', /* worker_interrupted 값에 표시할 문구를 연결한다 */
  playbook_failed: '플레이북 실행이 실패했습니다. 실패한 단계를 확인하세요.', /* playbook_failed 값에 표시할 문구를 연결한다 */
  ansible_timeout: 'Ansible 실행이 제한 시간을 초과했습니다.', /* Ansible 제한 시간 항목에 대응하는 값을 지정한다 */
  service_verification_failed: '이 단계의 실제 응답을 확인하지 못했습니다.', /* 서비스 검증 실패 값에 표시할 문구를 연결한다 */
  postgresql_verified: '운영 PostgreSQL에 연결해 SELECT 1 결과를 확인했습니다.', /* postgresql_verified 값에 표시할 문구를 연결한다 */
  fastapi_verified: '등록된 모든 FastAPI가 선택 스택의 PostgreSQL을 조회했습니다.', /* fastapi_verified 값에 표시할 문구를 연결한다 */
  nginx_verified: '등록된 모든 Nginx의 HTTP 200과 노드 식별값을 확인했습니다.', /* nginx_verified 값에 표시할 문구를 연결한다 */
  no_workload_targets: '등록 AWS 계정에서 가동할 EC2가 없습니다. 인프라를 먼저 구성하세요.', /* no_workload_targets 값에 표시할 문구를 연결한다 */
  state_busy: '이 스택의 Terraform 또는 서비스 작업이 진행 중입니다.', /* 상태 작업 진행 여부 값에 표시할 문구를 연결한다 */
  observe_verification_failed: '서버의 systemd 상태 또는 포트를 확인하지 못했습니다.', /* observe_verification_failed 값에 표시할 문구를 연결한다 */
  observation_failed: '등록된 서버의 가동 상태를 확인하지 못했습니다.', /* 관측 실패 값에 표시할 문구를 연결한다 */
  database_target_unavailable: '사설 DNS가 가리키는 등록 PostgreSQL 대상을 확인하지 못했습니다.', /* database_target_unavailable 값에 표시할 문구를 연결한다 */
  start_verification_failed: '서비스 가동 상태 또는 리스닝 포트를 확인하지 못했습니다.', /* 시작 검증 실패 값에 표시할 문구를 연결한다 */
  stop_verification_failed: '서비스 유닛의 중지 또는 포트 종료를 확인하지 못했습니다.', /* stop_verification_failed 값에 표시할 문구를 연결한다 */
  stop_verified: '서비스가 중지됐고 해당 포트가 닫혔습니다.', /* stop_verified 값에 표시할 문구를 연결한다 */
  log_collection_check: '스택에 등록된 Loki 주소로 로그 수집기를 설정합니다.', /* log_collection_check 값에 표시할 문구를 연결한다 */
  log_collection_ready: 'Telegraf 설정과 지표 응답을 확인했습니다. 전송된 로그는 EC2 상세에서 확인할 수 있습니다.', /* log_collection_ready 항목에 대응하는 값을 지정한다 */
  log_collection_unconfigured: '같은 가용 영역에 등록된 Loki가 없습니다.', /* log_collection_unconfigured 값에 표시할 문구를 연결한다 */
  log_collection_failed: '로그 수집기의 설치 또는 준비 상태를 확인하지 못했습니다.', /* log_collection_failed 값에 표시할 문구를 연결한다 */
  already_running: '이미 가동 중 · 서비스 변경 없음', /* already_running 값에 표시할 문구를 연결한다 */
  already_stopped: '이미 중지됨 · 변경 없음', /* already_stopped 값에 표시할 문구를 연결한다 */
} /* 배포 상세의 처리 범위를 닫는다 */

const actionLabel = { start: '가동', stop: '중지' } /* 배포 상세의 작업 라벨을 정한다 */

const runMarks: Record<Deployment['status'], ResourceStatus> = { /* 배포 상세의 runMarks을 정한다 */
  queued: { tone: 'muted', icon: Clock3, label: '대기 중' }, /* 대기 값에 표시할 문구를 연결한다 */
  running: { tone: 'blue', label: '진행 중' }, /* 실행 중인 값에 표시할 문구를 연결한다 */
  succeeded: { tone: 'good', label: '완료' }, /* succeeded 값에 표시할 문구를 연결한다 */
  failed: { tone: 'bad', label: '실패' }, /* 실패 값에 표시할 문구를 연결한다 */
} /* 배포 상세의 처리 범위를 닫는다 */

const stageMarks: Record<string, ResourceStatus> = { /* 배포 상세의 stageMarks을 정한다 */
  queued: { tone: 'muted', icon: Clock3, label: statusLabels.queued }, /* 대기 항목에 대응하는 값을 지정한다 */
  running: { tone: 'blue', label: statusLabels.running }, /* 실행 중인 항목에 대응하는 값을 지정한다 */
  succeeded: { tone: 'good', label: statusLabels.succeeded }, /* succeeded 항목에 대응하는 값을 지정한다 */
  failed: { tone: 'bad', label: statusLabels.failed }, /* 실패 항목에 대응하는 값을 지정한다 */
  skipped: { tone: 'muted', icon: CircleSlash, label: statusLabels.skipped }, /* skipped 항목에 대응하는 값을 지정한다 */
} /* 배포 상세의 처리 범위를 닫는다 */

const phases = [ /* 배포 상세의 phases을 정한다 */
  { label: '배포 준비', Icon: ListChecks, steps: ['source', 'terraform', 'vpn', 'inventory', 'ssh', 'preflight', 'prepare_hosts'] }, /* ‘배포 준비’ 문구를 배포 상세에 포함한다 */
  { label: '서비스 설치', Icon: Package, steps: ['telegraf', 'postgresql', 'fastapi', 'nginx', 'initial_backup', 'logs'] }, /* ‘서비스 설치’ 문구를 배포 상세에 포함한다 */
  { label: '응답 확인', Icon: ShieldCheck, steps: ['postgresql_verify', 'fastapi_verify', 'nginx_verify'] }, /* ‘응답 확인’ 문구를 배포 상세에 포함한다 */
] /* 배포 상세의 값 구성을 마친다 */
const waitingMark: ResourceStatus = { tone: 'muted', label: '확인 대기' } /* 배포 상세의 waitingMark을 정한다 */

function latestStages(events: Stage[]) { /* 이벤트 목록을 받아 배포 상세의 latestStages 작업을 처리한다 */
  const byStep = new Map<string, Stage>() /* byStep 항목을 키별로 관리한다 */
  for (const stage of [...events].sort((a, b) => b.seq - a.seq)) { /* 배포 상세에서 stage를 하나씩 처리한다 */
    if (stage.step === 'scap') continue // 이전 배포 기록의 폐기된 단계를 숨긴다.
    if (!byStep.has(stage.step)) byStep.set(stage.step, stage) /* byStep.has 조건이 성립하지 않는 경우를 처리한다 */
  } /* latestStages의 처리 범위를 닫는다 */
  return Array.from(byStep.values()).reverse() /* from 호출 결과를 반환한다 */
} /* latestStages의 처리 범위를 닫는다 */

function RunTime({ at }: { at: string }) { /* 배포 상세에서 시각을 실행한다 */
  return <time className="mono" dateTime={at}>{formatDateTime(Date.parse(at))} KST</time> /* 배포 상세 시각을 배치한다 */
} /* RunTime의 처리 범위를 닫는다 */

function RunDetails({ run, registeredRevision, stages }: { run: Deployment; registeredRevision?: string; stages: Stage[] }) { /* 배포 상세에서 상세 내역을 실행한다 */
  return <div className="deployment-details">{/* 배포 상세 영역을 배치한다 */}
    <dl>{/* 배포 상세 설명 목록을 배치한다 */}
      <div><dt>실행 ID</dt><dd><code>{run.run_id}</code></dd></div>{/* ‘실행 ID’ 영역을 표시한다 */}
      <div><dt>사용한 버전</dt><dd><code>{run.source_revision}</code></dd></div>{/* ‘사용한 버전’ 영역을 표시한다 */}
      {registeredRevision && <div><dt>등록된 버전</dt><dd><code>{registeredRevision}</code></dd></div>}{/* 표시 조건에 맞는 배포 상세 내용만 렌더링한다 */}
      {run.vpc_id && <div><dt>VPC</dt><dd><code>{run.vpc_id}</code></dd></div>}{/* 표시 조건에 맞는 배포 상세 내용만 렌더링한다 */}
      {run.vpn_endpoint_id && <div><dt>Client VPN</dt><dd><code>{run.vpn_endpoint_id}</code></dd></div>}{/* 표시 조건에 맞는 배포 상세 내용만 렌더링한다 */}
      {run.retry_of && <div><dt>이전 실행</dt><dd><code>{run.retry_of}</code></dd></div>}{/* 표시 조건에 맞는 배포 상세 내용만 렌더링한다 */}
    </dl>{/* 배포 상세 설명 목록을 닫는다 */}
    {stages.length > 0 && <ol className="deployment-stages" aria-label="실행 단계별 결과">{/* 표시 조건에 맞는 배포 상세 내용만 렌더링한다 */}
      {stages.map((stage) => <li key={stage.step}>{/* stages을 순서대로 화면에 표시한다 */}
        <ResourceMark status={stageMarks[stage.status] ?? waitingMark} />{/* 배포 상세에서 ResourceMark을 렌더링한다 */}
        <div><strong>{stageLabels[stage.step] ?? stage.step}</strong>{/* 배포 상세 영역을 배치한다 */}
          {stageDetails[stage.code] && <p>{stageDetails[stage.code]}</p>}{/* 표시 조건에 맞는 배포 상세 내용만 렌더링한다 */}
          {stage.backup_id && <p><code>{stage.backup_id}</code>{stage.backup_at && <> · <RunTime at={stage.backup_at} /></>}</p>}{/* 표시 조건에 맞는 배포 상세 내용만 렌더링한다 */}
        </div>{/* 배포 상세 영역을 닫는다 */}
      </li>)}{/* 배포 상세 목록 항목을 닫는다 */}
    </ol>}{/* 배포 상세 순서 목록을 닫는다 */}
  </div> /* 배포 상세 영역을 닫는다 */
} /* RunDetails의 처리 범위를 닫는다 */

function RunPhases({ run, stages }: { run: Deployment; stages: Stage[] }) { /* 배포 상세의 RunPhases을 화면에 구성한다 */
  const runPhases = run.action === 'stop' ? [ /* runPhases 값을 결정할 조건을 비교한다 */
    phases[0], /* phases을 RunPhases 처리에 사용한다 */
    { label: '서비스 중지', Icon: ShieldCheck, steps: ['nginx_stop', 'fastapi_stop', 'postgresql_stop'] }, /* ‘서비스 중지’ 문구를 배포 상세에 포함한다 */
  ] : stages.some(({ step }) => phases[1].steps.includes(step)) ? phases : [phases[0], phases[2]] /* 배포 상세에서 사용할 콜백의 입력과 동작을 지정한다 */
  const grouped = runPhases.map(({ steps }) => stages.filter(({ step }) => steps.includes(step))) /* grouped 조건에 맞는 항목만 남긴다 */
  const lastObserved = grouped.reduce((last, items, index) => items.length ? index : last, -1) /* 마지막 관측 값을 결정할 조건을 비교한다 */

  return <ol className="deployment-phases" aria-label="서비스 작업 단계">{/* 배포 상세 순서 목록을 배치한다 */}
    {runPhases.map(({ label, Icon }, index) => { /* runPhases을 순서대로 화면에 표시한다 */
      const items = grouped[index] /* 지정한 위치에서 항목 목록을 읽는다 */
      const hasFailure = items.some(({ status }) => status === 'failed') /* hasFailure 조건을 만족하는 항목을 찾는다 */
      const finished = items.length > 0 && items.every(({ status }) => status === 'succeeded' || status === 'skipped') /* 종료 값을 결정할 조건을 비교한다 */
      const verified = finished && (run.status === 'succeeded' || index < lastObserved) /* verified 값을 결정할 조건을 비교한다 */
      const inProgress = run.status === 'running' && (lastObserved === index /* inProgress 값을 결정할 조건을 비교한다 */
        || items.some(({ status }) => status === 'running')) /* 앞 조건이 거짓이면 이 조건도 검사한다 */
      const mark = hasFailure ? stageMarks.failed /* 조건에 맞춰 mark을 선택한다 */
        : verified ? items.every(({ status }) => status === 'skipped') ? stageMarks.skipped : stageMarks.succeeded /* 배포 상세 조건이 거짓일 때 사용할 값을 정한다 */
          : inProgress ? stageMarks.running : waitingMark /* 배포 상세 조건이 거짓일 때 사용할 값을 정한다 */
      return <li key={label} data-tone={mark.tone}>{/* 배포 상세 목록 항목을 배치한다 */}
        <Icon size={15} aria-hidden="true" />{/* 배포 상세의 장식 요소를 화면 읽기 순서에서 뺀다 */}
        <span>{label}</span>{/* 라벨을 문구에 표시한다 */}
        <ResourceMark status={mark} />{/* 배포 상세에서 ResourceMark을 렌더링한다 */}
      </li> /* 배포 상세 목록 항목을 닫는다 */
    })}{/* RunPhases의 처리 범위를 닫는다 */}
  </ol> /* 배포 상세 순서 목록을 닫는다 */
} /* RunPhases의 처리 범위를 닫는다 */

function StopBackupResult({ run, current }: { run: Deployment; current: boolean }) { /* 배포 상세에서 백업 결과를 중지한다 */
  const backup = stopBackup(run) /* stopBackup 호출 결과를 백업 값으로 사용한다 */
  if (!backup) return null /* 백업 조건에 해당하면 여기서 결과를 반환한다 */
  if (backup.status === 'failed') return <div className="deployment-failure" role="status">{/* backup.status 조건에 해당하면 여기서 결과를 반환한다 */}
    <strong>중지 전 백업 실패: {backup.reason}</strong>{/* 배포 상세 강조 문구를 배치한다 */}
    {current && <p>{stopBackupNextStep}</p>}{/* 표시 조건에 맞는 배포 상세 내용만 렌더링한다 */}
  </div> /* 배포 상세 영역을 닫는다 */
  return <p className="subtle">중지 전 DB 백업 · {backup.status === 'running' ? '진행 중' /* 배포 상세 문단을 배치한다 */
    : backup.status === 'skipped' ? '건너뜀 · ' + backup.reason /* 배포 상세 조건이 거짓일 때 사용할 값을 정한다 */
    : <>{backup.earlier ? '앞선 중지의 백업 유지' : '완료'} · <code>{backup.backupId}</code>{/* 배포 상세 조건이 거짓일 때 사용할 값을 정한다 */}
      {backup.at && <> · <time dateTime={backup.at}>{formatDateTimeWithSeconds(new Date(backup.at))}</time></>}</>}</p> /* 표시 조건에 맞는 배포 상세 내용만 렌더링한다 */
} /* StopBackupResult의 처리 범위를 닫는다 */

export function DeploymentRuns({ runs, registeredRevision, currentVpcId, endpoint, previousCount }: { /* 배포 상세의 DeploymentRuns을 화면에 구성한다 */
  endpoint: string; previousCount: number /* 엔드포인트 항목에 대응하는 값을 지정한다 */
  runs: Deployment[]; registeredRevision: string; currentVpcId?: string | null /* 실행 목록 항목에 대응하는 값을 지정한다 */
}) { /* DeploymentRuns의 처리 단계를 마친다 */
  const [latest, ...previous] = runs /* 배포 상세의 최근을 정한다 */
  if (!latest) return <section className="deployment-latest deployment-execution-card">{/* 최근 조건에 해당하면 여기서 결과를 반환한다 */}
    <div className="deployment-run-line"><strong>최근 가동·중지</strong></div>{/* ‘최근 가동·중지’ 영역을 표시한다 */}
    <p className="subtle">서비스 실행 이력이 없습니다.</p>{/* ‘서비스 실행 이력이 없습니다.’ 문단을 표시한다 */}
    <details className="deployment-disclosure">{/* 배포 상세 상세 영역을 배치한다 */}
      <summary>등록된 배포 버전 <ChevronDown className="console-disclosure-chevron" size={15} aria-hidden="true" /></summary>{/* ‘등록된 배포 버전’ 펼침 제목을 표시한다 */}
      <p className="deployment-revision"><code>{registeredRevision}</code></p>{/* 등록된 리비전을 문단에 표시한다 */}
    </details>{/* 배포 상세 상세 영역을 닫는다 */}
  </section> /* 배포 상세 구역을 닫는다 */

  const stages = latestStages(latest.events) /* latestStages 호출 결과를 stages 값으로 사용한다 */
  const noChangeCode = latest.action === 'start' ? 'already_running' : 'already_stopped' /* noChangeCode 값을 결정할 조건을 비교한다 */
  const noChange = latest.status === 'succeeded' && latest.events.some(({ code, status }) => code === noChangeCode && status !== 'failed') /* noChange 조건을 만족하는 항목을 찾는다 */
  const failures = stages.filter(({ step, status }) => status === 'failed' && step !== 'stop_backup') /* failures 조건에 맞는 항목만 남긴다 */
  const failedStage = failures.find(({ code }) => code === 'ansible_failed') /* failedStage 조건을 만족하는 항목을 찾는다 */
    ?? failures.filter(({ step }) => step !== 'deployment').at(-1) ?? failures.at(-1) /* 배포 상세 조건이 참일 때 사용할 값을 정한다 */
  const previousVpc = currentVpcId && latest.vpc_id && latest.vpc_id !== currentVpcId ? latest.vpc_id : undefined /* 이전 VPC 값을 결정할 조건을 비교한다 */

  return <>{/* 배포 상세에 표시할 요소를 반환한다 */}
    <section className="deployment-latest deployment-execution-card" data-run-id={latest.run_id}>{/* 배포 상세 구역을 배치한다 */}
      <div className="deployment-run-line">{/* 배포 상세 영역을 배치한다 */}
        <span><ResourceMark status={runMarks[latest.status]} /><strong>{previousVpc ? '이전 VPC의 ' : '최근 '}{actionLabel[latest.action] ?? '가동'}</strong></span>{/* 이전 VPC를 문구에 표시한다 */}
        <RunTime at={latest.created_at} />{/* 배포 상세에서 RunTime를 렌더링한다 */}
      </div>{/* 배포 상세 영역을 닫는다 */}
      {previousVpc && <p className="subtle">실행 대상 VPC <code>{previousVpc}</code></p>}{/* 표시 조건에 맞는 배포 상세 내용만 렌더링한다 */}
      {noChange ? <p role="status">{stageDetails[noChangeCode]}</p> : <RunPhases run={latest} stages={stages} />}{/* 표시 조건에 맞는 배포 상세 내용만 렌더링한다 */}
      <StopBackupResult run={latest} current={!previousVpc} />{/* 배포 상세에서 StopBackupResult을 렌더링한다 */}
      {latest.status === 'failed' && <div className="deployment-failure">{/* 표시 조건에 맞는 배포 상세 내용만 렌더링한다 */}
        <strong>{failedStage ? `${stageLabels[failedStage.step] ?? '배포'} 단계에서 멈췄습니다.` : '서비스 작업을 완료하지 못했습니다.'}</strong>{/* failedStage를 강조 문구에 표시한다 */}
        <p>{stageDetails[failedStage?.code ?? ''] ?? '인프라 콘솔 로그에서 로그를 확인하세요.'}</p>{/* 배포 상세 문단을 배치한다 */}
      </div>}{/* 배포 상세 영역을 닫는다 */}
      <details className="deployment-disclosure">{/* 배포 상세 상세 영역을 배치한다 */}
        <summary>실행 상세 <ChevronDown className="console-disclosure-chevron" size={15} aria-hidden="true" /></summary>{/* ‘실행 상세’ 펼침 제목을 표시한다 */}
        <RunDetails run={latest} registeredRevision={registeredRevision} stages={stages} />{/* 배포 상세에서 RunDetails을 렌더링한다 */}
      </details>{/* 배포 상세 상세 영역을 닫는다 */}
    </section>{/* 배포 상세 구역을 닫는다 */}
    {previousCount > 0 && <DeploymentHistory latest={latest} provided={previous} count={previousCount} endpoint={endpoint} />}{/* 표시 조건에 맞는 배포 상세 내용만 렌더링한다 */}
  </> /* 배포 상세에서 여러 요소를 추가 태그 없이 묶는다 */
} /* DeploymentRuns의 처리 범위를 닫는다 */

function DeploymentHistory({ latest, provided, count, endpoint }: { /* 배포 상세의 DeploymentHistory를 화면에 구성한다 */
  latest: Deployment; provided: Deployment[]; count: number; endpoint: string /* 최근 항목에 대응하는 값을 지정한다 */
}) { /* DeploymentHistory의 처리 단계를 마친다 */
  const [open, setOpen] = useState(false) /* 열림 여부를 화면 상태로 두고 갱신 함수를 받는다 */
  const [history, setHistory] = useState<Deployment[]>() /* 이력을 화면 상태로 두고 갱신 함수를 받는다 */
  const [failed, setFailed] = useState(false) /* 실패를 화면 상태로 두고 갱신 함수를 받는다 */
  const visible = usePageVisible() /* 배포 상세에서 표시 여부를 관리할 훅을 호출한다 */
  // Older API versions already return the full history on the first read.
  const needsHistory = !provided.length && !history /* needsHistory 값을 결정할 조건을 비교한다 */
  useEffect(() => { /* 배포 상세 상태와 외부 동작을 동기화한다 */
    if (!open || !visible || !needsHistory) return /* 열림 여부 조건이 성립하지 않는 경우를 처리한다 */
    const controller = new AbortController() /* 배포 상세 요청을 취소할 제어 객체를 만든다 */
    setFailed(false) /* 실패를 새 상태로 갱신한다 */
    void requestJson<{ stack_id: string; runs: Deployment[] }>(endpoint, '이전 실행 조회 실패', { /* 배포 상세 작업의 결과를 기다리지 않고 다음 처리를 계속한다 */
      signal: AbortSignal.any([controller.signal, AbortSignal.timeout(15_000)]), /* 신호 항목에 대응하는 값을 지정한다 */
    }).then((result) => { /* 배포 상세에서 사용할 콜백의 입력과 동작을 지정한다 */
      if (controller.signal.aborted) return /* 취소된 요청의 응답이 현재 화면을 바꾸지 않도록 확인한다 */
      if (result.stack_id !== latest.stack_id || result.runs[0]?.run_id !== latest.run_id /* 배포 상세의 스택 식별자 조건을 검사한다 */
        || result.runs.some((run) => run.stack_id !== latest.stack_id)) throw new Error('Deployment scope changed') /* 앞 조건이 거짓이면 이 조건도 검사한다 */
      setHistory(result.runs.slice(1)) /* 이력을 새 상태로 갱신한다 */
    }).catch(() => { if (!controller.signal.aborted) setFailed(true) }) /* 배포 상세 비동기 요청이 실패한 경우를 처리한다 */
    return () => controller.abort() /* 이전 배포 상세 요청을 중단한다 */
  }, [endpoint, latest.stack_id, latest.run_id, open, visible, needsHistory]) /* 배포 상세에서 이 값들이 바뀔 때 동작을 다시 계산한다 */
  const previous = history ?? provided /* 배포 상세의 이전을 정한다 */
  return <details className="deployment-disclosure deployment-history" onToggle={(event) => setOpen(event.currentTarget.open)}>{/* 배포 상세 상세 영역을 배치한다 */}
    <summary>이전 실행 {count}건 <ChevronDown className="console-disclosure-chevron" size={15} aria-hidden="true" /></summary>{/* 배포 상세의 장식 요소를 화면 읽기 순서에서 뺀다 */}
    {open && <div>{/* 표시 조건에 맞는 배포 상세 내용만 렌더링한다 */}
      {needsHistory && <p className="subtle">{failed ? '이전 실행을 불러오지 못했습니다. 새로고침 후 다시 열어 주세요.' : '이전 실행 조회 중'}</p>}{/* 표시 조건에 맞는 배포 상세 내용만 렌더링한다 */}
      {previous.map((run) => <details className="deployment-disclosure" key={run.run_id} data-run-id={run.run_id}>{/* 이전을 순서대로 화면에 표시한다 */}
        <summary><span className="deployment-history-run"><ResourceMark status={runMarks[run.status]} /><span>{actionLabel[run.action] ?? '가동'}</span><RunTime at={run.created_at} /></span>{/* 배포 상세 펼침 제목을 배치한다 */}
          <ChevronDown className="console-disclosure-chevron" size={15} aria-hidden="true" /></summary>{/* 배포 상세의 장식 요소를 화면 읽기 순서에서 뺀다 */}
        <RunDetails run={run} stages={latestStages(run.events)} />{/* 배포 상세에서 RunDetails을 렌더링한다 */}
      </details>)}{/* 배포 상세 상세 영역을 닫는다 */}
    </div>}{/* 배포 상세 영역을 닫는다 */}
  </details> /* 배포 상세 상세 영역을 닫는다 */
} /* DeploymentHistory의 처리 범위를 닫는다 */
