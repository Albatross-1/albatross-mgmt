#!/bin/bash
# 관리 웹이 Prometheus에서 읽는 서비스 상태를 Influx line protocol로 내보냅니다.
check_http_200() {
  local status
  status=$(curl --silent --max-time 3 --output /dev/null --write-out '%{http_code}' "$1") && [ "$status" = 200 ]
}

value=0
case "$1" in
  web)
    service=Nginx
    check_http_200 http://127.0.0.1/healthz && value=1
    ;;
  api)
    service=FastAPI
    check_http_200 http://127.0.0.1:8000/api/v1/utils/db-readiness/ && value=1
    ;;
  db|db_standby|db_restore)
    service=PostgreSQL
    pg_isready -q -h 127.0.0.1 -p 5432 -d postgres -U postgres -t 2 2>/dev/null && value=1
    ;;
  *)
    exit 2
    ;;
esac
printf 'service_health,service=%s value=%si\n' "$service" "$value"
