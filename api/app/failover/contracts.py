"""모의 장애 관측 기한과 대상별 경로 형식을 정의한다."""

from datetime import timedelta
from ..failover_demo_routes import AppRoute, DatabaseRoute


SSM_END = {"Success", "Cancelled", "Failed", "TimedOut"}
FIS_END = {"completed", "stopped", "failed", "cancelled"}
OBSERVATION_WINDOW = timedelta(minutes=5)
MANUAL_WAIT = timedelta(minutes=15)
WORKLOAD_NAMES = {"web": "Web", "api": "FastAPI", "db": "PostgreSQL"}
Route = AppRoute | DatabaseRoute
