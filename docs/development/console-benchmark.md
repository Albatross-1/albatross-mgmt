# 운영 현황 성능 측정

`web/tests/console-benchmark.cjs`는 운영용 FE 빌드를 Chromium에서 엽니다. EC2와 서비스 상태, VPC 전환, 선택한 AZ의 첫 지표와 Loki 응답까지 걸린 시간을 밀리초로 출력합니다. 예시 서비스와 서버 장애 시연은 요청 접수, 진행 표시, 단계별 관측, 완료까지 기록합니다. FastAPI 요청과 외부 조회, API 프로세스 메모리는 별도 항목입니다.

## 화면별 요청 수 확인

아래 모의 실행에서 브라우저 컨테이너에 `-e BENCHMARK_MODE=reads`를 추가하면 배포 이력 펼치기, Terraform 검토 중 잠금, 백그라운드 탭의 조회 중단과 복귀, VPC가 없는 상태를 검증합니다. 이 모드는 GET 외 요청을 차단합니다. `-e BENCHMARK_MODE=readiness`는 모의 장애 확인창에서 재조회가 끝나기 전이나 DB 리더가 변경된 뒤에 실행할 수 없는지 검사합니다.

VMware `261208-vault-test`에서 `464c017`과 변경 후 운영용 빌드를 격리된 Chromium으로 비교했습니다. 표는 모의 VPC의 브라우저 요청 수입니다. Terraform 실행 한 건을 완료 상태로 두고 기대 구성과 빈 CCE 카탈로그·점검 이력은 성공 응답으로 고정했습니다. 조회 구간은 순서대로 이어지며 탭 복귀 시 로그인 상태를 확인하는 요청도 포함합니다.

| 화면 | 관측 시간 | 변경 전 | 변경 후 |
| --- | --- | --- | --- |
| 운영 현황 진입 | 3.3초 | 18 | 14 |
| 운영 현황 유지 | 15.5초 | 27 | 14 |
| Web 서버 선택 | 약 10.7초 | 34 | 21 |
| 탭 숨김 | 10.9초 | 28 | 0 |
| 복귀 후 보고서로 이동 | 12.2초 | 13 | 3 |
| CCE 점검 | 11.2초 | 11 | 4 |

서버 선택 구간에서 지표와 Loki 로그는 변경 전후 각각 세 번 조회했습니다. 응답 시간에 따라 구간 경계에서 요청 수가 달라질 수 있습니다. 이 측정으로 운영 AWS의 응답 속도나 실제 서비스 기동 시간을 판단할 수는 없습니다.

## 자격 증명 없는 모의 실행

저장소 루트에서 실행합니다. 비교할 Git 기준마다 해당 소스로 FE와 API 이미지를 빌드하세요. 같은 브라우저 이미지와 테스트 입력을 쓰고 매번 새 임시 DB에서 시작합니다. 아래 컨테이너와 네트워크 이름은 성능 측정 전용입니다.

~~~sh
docker build -t console-perf-web web
docker build -t console-perf-api-base api
docker build -t console-perf-api - <<'EOF'
FROM console-perf-api-base
USER root
RUN uv sync --locked --group dev --group ops --no-install-project
USER albatross
EOF
docker build -t console-perf-browser - <<'EOF'
FROM mcr.microsoft.com/playwright:v1.55.0-noble
WORKDIR /perf
RUN npm install --no-audit --no-fund playwright@1.55.0
EOF

docker network create --internal console-perf
docker run -d --rm --name console-perf-db --network console-perf --network-alias db \
  --tmpfs /var/lib/postgresql -e POSTGRES_USER=benchmark -e POSTGRES_DB=benchmark \
  -e POSTGRES_PASSWORD=benchmark-only postgres:18.6
docker exec console-perf-db pg_isready -U benchmark -d benchmark

docker run -d --rm --name console-perf-api --network console-perf --network-alias api \
  -e BENCHMARK_ORIGIN=http://127.0.0.1:18080 -e MGMT_ENV=prod \
  -e AWS_EC2_METADATA_DISABLED=true -e AWS_CONFIG_FILE=/dev/null -e AWS_SHARED_CREDENTIALS_FILE=/dev/null \
  -e ALBATROSS_FAILOVER_TEST_DSN=postgresql://benchmark:benchmark-only@db:5432/benchmark \
  --mount type=bind,src="$PWD/api/tests",dst=/srv/mgmt/tests,readonly \
  --mount type=bind,src="$PWD/deploy/failover-demo",dst=/srv/deploy/failover-demo,readonly \
  --entrypoint python console-perf-api -m tests.console_benchmark
docker run -d --rm --name console-perf-web --network console-perf console-perf-web \
  sh -c 'sed -i "s/listen 80;/listen 18080;/g" /etc/nginx/conf.d/default.conf; exec nginx -g "daemon off;"'
docker run --rm --network container:console-perf-web -e BENCHMARK_ORIGIN=http://127.0.0.1:18080 \
  --mount type=bind,src="$PWD/web/tests/console-benchmark.cjs",dst=/perf/console-benchmark.cjs,readonly \
  console-perf-browser node console-benchmark.cjs

docker stop console-perf-web console-perf-api console-perf-db
docker network rm console-perf
~~~

DB가 준비되면 API를 시작하세요. 내부 네트워크에는 AWS 자격 증명, 운영 DB, Terraform state를 연결하지 않습니다. 가동과 중지의 대기 시간은 같은 모의 실행기와 전환 시나리오로 비교합니다.

## 실제 AWS 읽기

`api/tests/console_read_benchmark.py`는 EC2·ELB의 `Describe*` 호출과 지표·로그 GET 경로만 허용합니다. 수명 주기 작업을 끈 FastAPI에 선택한 VM의 등록 파일과 Prometheus·Loki 소켓을 읽기 전용으로 연결해서 사용합니다. 비교할 두 빌드는 같은 계정의 같은 유효 자격 증명, 스택, VPC와 AZ를 사용합니다. 이 측정에서 FastAPI 앞의 로그인 응답은 테스트용입니다. 기존 운영 화면 로그인과 실제 자격 증명 갱신은 운영 브라우저에서 따로 관측합니다.

## 2026-12-10 비교 기록

VMware `261208-vault-test`에서 확인했습니다. 운영 컨테이너는 FE `b6a3e14`, API `d571ab0`을 실행하고 있었습니다. 재로그인 뒤 배포된 화면에서 운영 현황 진입, 웹 서버 지표, Loki 로그를 각각 세 번 열었습니다. 중앙값은 0.838초, 0.617초, 0.254초였습니다.

전후 비교의 기준 소스는 `4f31e07`입니다. 작업 브랜치에는 이후 Ubuntu 대상의 모니터링 설치 변경 `4c90fdb`도 반영했습니다. 읽기 전용 FE·API를 같은 VM에서 실행하고 같은 서울 리전 VPC의 A/C 웹 서버, 실제 AWS 조회와 기존 Prometheus·Loki 소켓을 사용했습니다. Chromium에서 첫 조회 한 번과 같은 브라우저의 반복 조회 두 번을 기록했습니다. 반복은 두 값의 중앙값입니다. 운영 브라우저에는 선택 가능한 VPC가 하나여서 전환은 VPC 두 개를 둔 모의 환경에서 측정했습니다.

| 브라우저에 결과가 나타날 때까지 | 첫 조회 전 → 후 | 반복 조회 전 → 후 |
| --- | ---: | ---: |
| 운영 현황 EC2 및 서비스 상태 | 1.868초 → 1.632초 | 1.320초 → 0.908초 |
| VPC 전환 후 EC2 및 서비스 상태, 모의 | 1.394초 → 0.543초 | 1.402초 → 0.455초 |
| AZ A 첫 지표 | 0.854초 → 0.590초 | 0.694초 → 0.700초 |
| AZ C 첫 지표 | 0.462초 → 0.158초 | 0.605초 → 0.203초 |
| AZ A Loki 로그 | 0.278초 → 0.277초 | 0.261초 → 0.349초 |
| AZ C Loki 로그 | 0.195초 → 0.177초 | 0.304초 → 0.248초 |

첫 운영 현황 진입과 A/C 확인 구간에서 AWS Describe 호출은 30회에서 18회, 브라우저의 ALB API 요청은 2회에서 1회로 줄었습니다. A의 첫 지표에서 FastAPI 처리 시간은 347ms에서 42ms, Prometheus 조회는 2회에서 1회로 줄었습니다. A의 첫 Loki 요청은 FastAPI 95ms에서 88ms, Loki 소켓 89ms에서 78ms였습니다. FastAPI 최대 RSS는 121.5MiB에서 119.8MiB, FE 게이트웨이 컨테이너 메모리는 5.84MiB에서 5.78MiB였습니다. 외부 호출은 겹쳐 실행되므로 개별 시간의 합은 브라우저가 기다린 시간과 다릅니다.

운영 AWS 로그인 만료 상태에서는 직접 인벤토리 조회가 8.449초 뒤 `AWS_CREDENTIALS`로 응답했습니다. 별도 Botocore 모의 측정의 정상 자격 증명은 갱신 대기 없이 반환됐습니다. 모의 credential_process가 8초의 유효 시간을 계속 반환하면 동시 요청 세 개에 각각 0.88초, 1.77초, 2.67초가 걸렸습니다. 한 번 갱신해 정상 유효 시간을 받는 모의 조건에서는 세 요청이 함께 약 0.89초에 풀렸습니다.

### 가동·중지와 서버 복구

아래 시간은 각 버튼을 누른 시점부터의 누적값입니다. 첫 진행은 화면에 진행 문구가 나타난 때입니다. 서버 자동 복구의 모의 부팅 시점은 중지 요청 뒤 11.5초로 두었습니다. 수동 복구는 버튼을 누른 뒤 2.5초에 모의 부팅을 완료하고, 예시 서비스의 작업 단계에도 두 빌드에서 같은 관측 간격을 사용했습니다.

| 조작 | API 접수 전 → 후 | 첫 진행 전 → 후 | 중간 단계 전 → 후 | 완료 표시 전 → 후 |
| --- | ---: | ---: | --- | ---: |
| 예시 서비스 가동 | 27ms → 24ms | 0.124초 → 0.147초 | PostgreSQL 2.31초 → 0.95초, FastAPI 2.31초 → 2.56초, Nginx 6.32초 → 3.38초 | 6.358초 → 4.197초 |
| 예시 서비스 중지 | 7ms → 8ms | 0.079초 → 0.080초 | Nginx 3.96초 → 0.91초, FastAPI 3.96초 → 2.53초, PostgreSQL 3.96초 → 3.35초 | 7.964초 → 4.962초 |
| EC2 중지와 자동 재기동 | 253ms → 171ms | 0.403초 → 0.274초 | 중지 4.20초 → 2.87초, 다른 AZ 응답 9.47초 → 3.02초, 재기동 14.62초 → 13.81초 | 14.641초 → 13.811초 |
| EC2 지금 복구 (이전 버전) | 191ms → 142ms | 0.273초 → 0.226초 | EC2 재기동 5.19초 → 4.46초 | 5.192초 → 4.461초 |

위 표는 예약 복구를 쓰던 버전에서 측정한 값입니다. 현재 시연에는 수동 복구 버튼이 없습니다. 격리 브라우저에 `BENCHMARK_MODE=recovery`를 지정하면 다른 AZ 응답과 모니터링 서버의 기동 요청, EC2와 서비스 복귀를 모의 데이터로 검증합니다. 이 시간은 실제 AWS 복구 시간과 별개입니다.

예시 서비스 가동·중지의 목록 조회는 총 5회에서 3회로 줄었습니다. 변경 후 실행 상세 조회 13회가 추가됐습니다. EC2 시연은 실행 결과를 보여주는 동안 범위가 일치하는 저장 기록을 읽습니다. 선택한 노드가 중지됐다는 새 기록이 도착하면 전체 조회로 수동 복구 가능 여부를 확인합니다. 이 모의 실행에서 다른 AZ 응답이 나타난 뒤 복구를 실행할 수 있었던 시각은 최초 중지 요청으로부터 9.64초에서 2.27초로 줄었습니다. VPC를 바꾼 직후 이전 노드가 사라졌고, 성공한 빈 Loki 응답과 Loki 조회 실패, AWS 로그인 만료도 브라우저에서 각각 확인했습니다.

정상 세션의 조회에서 2~3초 단축 목표에 미치지 못했습니다. AZ A의 반복 Loki 조회는 88ms 늘었습니다. 모의 예시 서비스는 가동 완료가 2.16초, 중지 완료가 3.00초 줄었습니다. 실제 EC2와 서비스의 기동 시간, 운영 브라우저의 두 VPC 전환, 팀 VM의 실제 재설치와 업데이트는 이번 비교에서 실측하지 않았습니다.
