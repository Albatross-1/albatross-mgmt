"""모의 장애 관측 기한과 대상별 경로 형식을 정의한다."""  # 공용 자료형 모듈의 책임을 문서화한다

from datetime import timedelta  # datetime에서 timedelta를 가져온다
from ..failover_demo_routes import AppRoute, DatabaseRoute  # failover_demo_routes에서 AppRoute, DatabaseRoute를 가져온다


SSM_END = {"Success", "Cancelled", "Failed", "TimedOut"}  # 공용 자료형의 SSM 종료를 정한다
FIS_END = {"completed", "stopped", "failed", "cancelled"}  # 공용 자료형의 FIS 종료를 정한다
OBSERVATION_WINDOW = timedelta(minutes=5)  # timedelta 호출 결과를 OBSERVATION_WINDOW 값으로 사용한다
MANUAL_WAIT = timedelta(minutes=15)  # timedelta 호출 결과를 수동 대기 값으로 사용한다
WORKLOAD_NAMES = {"web": "Web", "api": "FastAPI", "db": "PostgreSQL"}  # 공용 자료형의 워크로드 이름 목록을 정한다
Route = AppRoute | DatabaseRoute  # 공용 자료형의 경로를 정한다
