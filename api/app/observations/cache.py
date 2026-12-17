"""Short-lived, shared read results for concurrent console requests."""  # 관측 캐시의 용도와 사용 조건을 설명한다

from collections import OrderedDict  # collections에서 OrderedDict을 가져온다
from collections.abc import Callable, Hashable  # collections.abc에서 Callable, Hashable를 가져온다
from concurrent.futures import Future  # concurrent.futures에서 Future를 가져온다
from threading import Lock  # threading에서 Lock을 가져온다
from time import monotonic  # time에서 monotonic를 가져온다


class ObservationCache[K: Hashable, V]:  # 관측 캐시 관련 데이터와 동작을 ObservationCache 클래스에 모은다
    def __init__(self, *, capacity: int, ttl: float):  # 관측 캐시 객체의 초기 상태와 사용할 자원을 설정한다
        self.capacity = capacity  # 관측 캐시의 용량을 정한다
        self.ttl = ttl  # 관측 캐시의 ttl을 정한다
        self._values: OrderedDict[K, tuple[float, V]] = OrderedDict()  # OrderedDict 호출 결과를 값 목록 값으로 사용한다
        self._pending: dict[K, Future[V]] = {}  # 대기 중인 항목을 모을 빈 공간을 준비한다
        self._lock = Lock()  # Lock 호출 결과를 잠금 값으로 사용한다

    def read(self, key: K, load: Callable[[], V]) -> V:  # 관측 캐시의 read 결과를 V 형식으로 반환한다
        with self._lock:  # 같은 관측 캐시 작업이 겹치지 않도록 잠금을 유지한다
            started = monotonic()  # 현재 시점을 시작 값으로 기록한다
            if cached := self._values.get(key):  # 캐시된 조건에 따라 관측 캐시 처리를 나눈다
                expires_at, value = cached  # 만료 시각, 값을 결과에서 나누어 받는다
                if started < expires_at:  # 시작 조건에 따라 관측 캐시 처리를 나눈다
                    self._values.move_to_end(key)  # 관측 캐시에서 move_to_end를 호출한다
                    return value  # 값을 호출부에 반환한다
                del self._values[key]  # del을 read 처리에 사용한다
            pending = self._pending.get(key)  # get 호출 결과를 대기 중인 값으로 사용한다
            if pending is None:  # 대기 중인 값이 있는지 확인한다
                leader = True  # leader을 참으로 설정한다
                pending = self._pending[key] = Future()  # 관측 캐시의 대기 중인을 정한다
            else:  # 관측 캐시에서 앞 조건에 해당하지 않는 경우를 처리한다
                leader = False  # leader을 거짓으로 설정한다
        if not leader:  # leader 조건이 성립하지 않는 경우를 처리한다
            return pending.result()  # result 호출 결과를 반환한다

        try:  # 관측 캐시 작업 중 발생할 예외를 이 범위에서 처리한다
            value = load()  # load 호출 결과를 값 값으로 사용한다
        except BaseException as exc:  # 관측 캐시에서 BaseException을 받아 처리한다
            pending.set_exception(exc)  # 관측 캐시에서 set_exception을 호출한다
            with self._lock:  # 같은 관측 캐시 작업이 겹치지 않도록 잠금을 유지한다
                del self._pending[key]  # del을 read 처리에 사용한다
            raise  # 현재 예외의 원인을 그대로 상위 호출부에 전달한다
        with self._lock:  # 같은 관측 캐시 작업이 겹치지 않도록 잠금을 유지한다
            expires_at = started + self.ttl  # 관측 캐시의 만료 시각을 정한다
            if expires_at > monotonic():  # 만료 시각 조건에 따라 관측 캐시 처리를 나눈다
                self._values[key] = (expires_at, value)  # self._values에 키별 값을 기록한다
                if len(self._values) > self.capacity:  # 관측 캐시에서 항목 수가 허용 범위에 있는지 확인한다
                    self._values.popitem(last=False)  # 관측 캐시에서 popitem을 호출한다
            pending.set_result(value)  # 관측 캐시에서 set_result을 호출한다
            del self._pending[key]  # del을 read 처리에 사용한다
        return value  # 값을 호출부에 반환한다
