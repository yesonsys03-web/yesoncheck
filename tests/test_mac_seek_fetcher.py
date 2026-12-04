"""빠른 탐색 부품 SeekFetcher의 규칙 — 가짜 백엔드·가짜 시계로 (PyObjC 없이 세 플랫폼에서). 진짜 AVPlayer는 test_mac_seek_fetcher_real.

백엔드 계약(덕 타이핑): status() → "unknown"|"ready"|"failed", error_text(), on_ready(), seek(n), take(n) → 프레임 | None | StaleFrame(shown),
close(). 가짜는 부른 차례를 events에 적고, status·take가 돌려줄 값을 차례로 줌(마지막 값은 되풀이).
"""
import os
import pathlib
import subprocess
import sys
import threading

import pytest

from yesoncheck import mac_seek_fetcher
from yesoncheck.mac_seek_fetcher import FETCH_POLL_S, FETCH_TIMEOUT_S, READY_TIMEOUT_S, SeekFetcher, SeekFetchError, StaleFrame

PROJECT_ROOT = pathlib.Path(__file__).resolve().parents[1]
SLEEP_LIMIT = 4 * round(FETCH_TIMEOUT_S / FETCH_POLL_S)  # 가짜 sleep이 이만큼 불리면 '시간 한도가 없음'으로 보고 멈춤 (시험이 끝나지 않는 것 대신)


class FakeClock:
    """가짜 시계 — sleep만큼 시각이 감 (sleep 수는 SLEEP_LIMIT까지)."""

    def __init__(self):
        self.now = 100.0
        self.sleeps = []

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        if len(self.sleeps) > SLEEP_LIMIT:
            raise AssertionError(f"sleep이 {SLEEP_LIMIT}번 넘게 불림 — 기다림에 시간 한도가 없음")
        self.now += seconds


class FakeBackend:
    def __init__(self, statuses=("ready",), takes=(None,), error="", take_error=None):
        self.statuses = list(statuses)
        self.takes = list(takes)
        self.error = error
        self.take_error = take_error
        self.events = []

    @staticmethod
    def _next(values):
        return values.pop(0) if len(values) > 1 else values[0]

    def status(self):
        self.events.append("status")
        return self._next(self.statuses)

    def error_text(self):
        self.events.append("error_text")
        return self.error

    def on_ready(self):
        self.events.append("on_ready")

    def seek(self, n):
        self.events.append(("seek", n))

    def take(self, n):
        self.events.append(("take", n))
        if self.take_error is not None:
            raise self.take_error
        return self._next(self.takes)

    def close(self):
        self.events.append("close")


def frame(name):
    return {"frame": name}  # 부품은 프레임의 모양을 보지 않음 — 객체 동일성으로 셈


def make(backend, clock=None):
    clock = clock or FakeClock()
    return SeekFetcher(backend, clock=clock, sleep=clock.sleep), clock


def ready_fetcher(takes):
    backend = FakeBackend(takes=takes)
    fetcher, clock = make(backend)
    assert fetcher.state() == "ready"
    backend.events.clear()
    return fetcher, backend, clock


# ---------------------------------------------------------------- 준비 (state)

def test_state_pending_then_ready_calls_on_ready_once():
    """백엔드가 unknown 둘 뒤 ready — state()는 기다리지 않고 pending, pending, ready; 처음 ready를 본 때만 on_ready(소리 트랙 끔) 한 번과
    ready_ms(만든 때부터). 그 뒤의 state()는 백엔드를 다시 묻지 않음.

    깨지는 변경: ready를 볼 때마다 on_ready를 부름(소리 트랙을 매번 다시 끔) / ready를 기억하지 않음."""
    backend = FakeBackend(statuses=("unknown", "unknown", "ready"))
    fetcher, clock = make(backend)
    assert fetcher.state() == "pending" and fetcher.ready_ms is None
    clock.now += 0.004
    assert fetcher.state() == "pending"
    clock.now += 0.004
    assert fetcher.state() == "ready"
    assert fetcher.ready_ms == pytest.approx(8.0)
    for _ in range(5):
        assert fetcher.state() == "ready"
    assert backend.events == ["status", "status", "status", "on_ready"]
    assert fetcher.reason is None


def test_pending_past_ready_timeout_is_failed_with_reason():
    """READY_TIMEOUT_S가 지나도 pending이면 그 자리에서 failed — 사유에 한도와 백엔드 상태. 그 뒤로는 백엔드를 묻지 않고 failed 그대로."""
    backend = FakeBackend(statuses=("unknown",))
    fetcher, clock = make(backend)
    assert fetcher.state() == "pending"
    clock.now += READY_TIMEOUT_S + 0.001
    assert fetcher.state() == "failed"
    assert fetcher.reason == f"AVPlayer 항목이 {READY_TIMEOUT_S:g}초 안에 준비되지 않았습니다 (상태 unknown)"
    calls = len(backend.events)
    assert fetcher.state() == "failed" and len(backend.events) == calls
    assert "on_ready" not in backend.events


def test_backend_failed_status_is_failed_with_error_text():
    """백엔드가 failed면 failed — 사유에 item.error() 전문(줄이지 않음)."""
    error = "Cannot Open (도메인 AVFoundationErrorDomain, 코드 -11829, 원인 NSOSStatusErrorDomain -12848: 긴 설명)"
    fetcher, _ = make(FakeBackend(statuses=("failed",), error=error))
    assert fetcher.state() == "failed"
    assert error in fetcher.reason and fetcher.reason.startswith("AVPlayer 항목이 실패했습니다")


def test_backend_exception_in_status_is_failed_with_traceback():
    """state() 안의 백엔드 예외는 밖으로 내지 않고 failed — 사유에 트레이스백 전문."""
    class Broken(FakeBackend):
        def status(self):
            raise RuntimeError("상태를 읽다 깨짐")

    fetcher, _ = make(Broken())
    assert fetcher.state() == "failed"
    assert "Traceback" in fetcher.reason and "상태를 읽다 깨짐" in fetcher.reason


# ---------------------------------------------------------------- 꺼내기 (fetch)

def test_fetch_returns_frame_for_n():
    """seek(n) 뒤 FETCH_POLL_S 간격으로 take(n) — 프레임이 오면 그것. last_index·fetch_count."""
    wanted = frame(7)
    fetcher, backend, clock = ready_fetcher(takes=[None, None, wanted])
    assert fetcher.fetch(7) is wanted
    assert backend.events == [("seek", 7), ("take", 7), ("take", 7), ("take", 7)]
    assert clock.sleeps == [FETCH_POLL_S, FETCH_POLL_S]
    assert fetcher.last_index == 7 and fetcher.fetch_count == 1


def test_repeat_same_n_returns_held_frame_without_backend_calls():
    """같은 n을 다시 — 쥔 프레임 그대로, 백엔드 호출 0 (같은 시각으로 다시 seek하면 새 버퍼가 오지 않아 한도까지 기다림 — 함정 ②).
    다른 n이면 다시 seek."""
    first, second = frame(3), frame(4)
    fetcher, backend, _ = ready_fetcher(takes=[first, second])
    assert fetcher.fetch(3) is first
    backend.events.clear()
    assert fetcher.fetch(3) is first and fetcher.fetch(3) is first
    assert backend.events == []
    assert fetcher.fetch_count == 1
    assert fetcher.fetch(4) is second and backend.events == [("seek", 4), ("take", 4)]


def test_stale_frame_is_immediate_failure():
    """take가 다른 번호의 그림(StaleFrame)을 주면 기다리지 않고 바로 실패 — 사유에 두 번호. last_index·쥔 프레임은 그대로."""
    held = frame(2)
    fetcher, backend, clock = ready_fetcher(takes=[held, StaleFrame(9), frame(7)])
    fetcher.fetch(2)
    backend.events.clear()
    with pytest.raises(SeekFetchError) as caught:
        fetcher.fetch(7)
    assert caught.value.reason == "표시 시각이 7번이 아니라 9번입니다"
    assert backend.events == [("seek", 7), ("take", 7)] and clock.sleeps == []
    assert fetcher.last_index == 2 and fetcher.fetch(2) is held


def test_fetch_timeout_is_failure():
    """FETCH_TIMEOUT_S 동안 프레임이 없으면 실패 — 사유에 n과 한도."""
    fetcher, _, clock = ready_fetcher(takes=[None])
    with pytest.raises(SeekFetchError) as caught:
        fetcher.fetch(11)
    assert caught.value.reason == f"11번 프레임이 {FETCH_TIMEOUT_S:g}초 안에 오지 않았습니다"
    assert sum(clock.sleeps) == pytest.approx(FETCH_TIMEOUT_S, abs=2 * FETCH_POLL_S)
    assert fetcher.last_index is None and fetcher.fetch_count == 0


def test_backend_exception_becomes_seek_fetch_error_with_traceback():
    """백엔드 예외는 SeekFetchError — 사유에 트레이스백 전문, 원인 사슬(__cause__)은 그 예외."""
    error = ValueError("버퍼 크기 1×1가 트랙 320×180와 다릅니다")
    fetcher, _, _ = ready_fetcher(takes=[None])
    fetcher._backend.take_error = error
    with pytest.raises(SeekFetchError) as caught:
        fetcher.fetch(5)
    assert caught.value.__cause__ is error
    assert "Traceback" in caught.value.reason and "버퍼 크기 1×1가 트랙 320×180와 다릅니다" in caught.value.reason
    assert str(caught.value) == caught.value.reason


def test_fetch_before_ready_raises():
    """ready가 아니면(pending·failed) 꺼내지 않고 SeekFetchError — 백엔드 seek 없음."""
    backend = FakeBackend(statuses=("unknown",))
    fetcher, _ = make(backend)
    assert fetcher.state() == "pending"
    with pytest.raises(SeekFetchError):
        fetcher.fetch(1)
    assert ("seek", 1) not in backend.events


# ---------------------------------------------------------------- 닫기

def test_close_waits_for_running_fetch():
    """다른 스레드의 close는 도는 fetch가 끝난 뒤에야 backend.close — 차례 기록으로.

    깨지는 변경: close가 fetch를 기다리지 않음 — 꺼내는 중에 플레이어·출력을 놓음."""
    order = []
    entered, release = threading.Event(), threading.Event()
    got = frame(8)

    class Blocking(FakeBackend):
        def take(self, n):
            order.append("take 시작")
            entered.set()
            assert release.wait(10)
            order.append("take 끝")
            return got

        def close(self):
            order.append("close")

    fetcher, _ = make(Blocking())
    assert fetcher.state() == "ready"
    results = []
    fetching = threading.Thread(target=lambda: results.append(fetcher.fetch(8)))
    fetching.start()
    assert entered.wait(10)
    closing = threading.Thread(target=fetcher.close)
    closing.start()
    closing.join(0.2)
    assert closing.is_alive() and order == ["take 시작"]
    release.set()
    fetching.join(10)
    closing.join(10)
    assert order == ["take 시작", "take 끝", "close"]
    assert results == [got]
    assert fetcher.state() == "closed"


def test_close_is_idempotent_and_fetch_after_close_raises():
    """close는 여러 번 불러도 backend.close 한 번, 쥔 프레임을 놓음. 닫힌 뒤 fetch는 SeekFetchError('닫힌 부품'), state()는 "closed"."""
    fetcher, backend, _ = ready_fetcher(takes=[frame(1)])
    fetcher.fetch(1)
    fetcher.close()
    fetcher.close()
    assert backend.events.count("close") == 1
    assert fetcher._held is None
    assert fetcher.state() == "closed"
    with pytest.raises(SeekFetchError) as caught:
        fetcher.fetch(1)
    assert caught.value.reason == "닫힌 부품"


def test_close_before_ready_closes_backend():
    """준비 전에 닫아도 backend.close 한 번, 그 뒤 state()는 백엔드를 묻지 않고 "closed"."""
    backend = FakeBackend(statuses=("unknown",))
    fetcher, _ = make(backend)
    fetcher.close()
    assert backend.events == ["close"] and fetcher.state() == "closed" and backend.events == ["close"]


# ---------------------------------------------------------------- import

def test_module_imports_without_pyobjc():
    """새 프로세스에서 import만 — PyObjC(objc·AVFoundation)를 불러오지 않음 (Windows에서도 import되고, PyObjC는 백엔드를 만들 때 늦게)."""
    code = ("import sys\n"
            "import yesoncheck.mac_seek_fetcher\n"
            "print('LOADED', 'AVFoundation' in sys.modules, 'objc' in sys.modules, 'yesoncheck.mac_native_source' in sys.modules)\n")
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")
    result = subprocess.run([sys.executable, "-c", code], cwd=PROJECT_ROOT, env=env, capture_output=True, text=True, encoding="utf-8",
                            timeout=120, check=False)
    assert result.returncode == 0, result.stderr
    assert "LOADED False False False" in result.stdout, result.stdout
    assert mac_seek_fetcher.SeekFetchError.__mro__[1] is RuntimeError


# ---------------------------------------------------------------- AVPlayerBackend의 정리 (Task 1 검토 — 가짜 PyObjC 묶음)

from types import SimpleNamespace  # noqa: E402


class _Pool:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _Recorder:
    """부른 메서드를 calls에 적는 가짜 PyObjC 객체 — fail에 든 이름을 부르면 RuntimeError."""

    def __init__(self, name, calls, fail=()):
        self._name, self._calls, self._fail = name, calls, fail

    def __getattr__(self, method):
        def call(*args):
            self._calls.append(f"{self._name}.{method}")
            if method in self._fail:
                raise RuntimeError(f"가짜 {self._name}.{method} 실패")
            return self
        return call


def _fake_backend_modules(calls, fail=()):
    from types import SimpleNamespace

    item = _Recorder("item", calls, fail)
    output = _Recorder("output", calls, fail)
    player = _Recorder("player", calls, fail)
    av = SimpleNamespace(
        AVPlayerItem=SimpleNamespace(playerItemWithAsset_=lambda asset: item),
        AVPlayerItemVideoOutput=SimpleNamespace(alloc=lambda: SimpleNamespace(initWithPixelBufferAttributes_=lambda attrs: output)),
        AVPlayer=SimpleNamespace(playerWithPlayerItem_=lambda it: player),
        AVPlayerActionAtItemEndPause=1)
    quartz = SimpleNamespace(kCVPixelBufferPixelFormatTypeKey="fmt", kCVPixelFormatType_32BGRA=0x42475241,
                             kCVPixelBufferIOSurfacePropertiesKey="ios")
    # cf_values(출력 속성)용 — 가짜는 사전을 그대로 돌려줌
    foundation = SimpleNamespace(CFPropertyListCreateDeepCopy=lambda _allocator, value, _option: dict(value), kCFPropertyListImmutable=0)
    return {"AVFoundation": av, "CoreMedia": SimpleNamespace(), "Foundation": foundation, "Quartz": quartz}


def _fake_fw():
    from types import SimpleNamespace

    return SimpleNamespace(objc=SimpleNamespace(autorelease_pool=_Pool))


def test_backend_init_failure_cleans_up_what_it_made(monkeypatch):
    """__init__ 도중 실패(플레이어 설정) → 만든 것을 정리(멈춤·출력 떼기·항목 비우기)하고 원래 예외 그대로."""
    from yesoncheck import mac_pyobjc

    calls = []
    monkeypatch.setattr(mac_pyobjc, "prefetch", lambda user: _fake_backend_modules(calls, fail=("setMuted_",)))
    with pytest.raises(RuntimeError, match="setMuted_"):
        mac_seek_fetcher.AVPlayerBackend(_fake_fw(), SimpleNamespace(asset="asset"), lambda buffer, n: None)
    assert calls[-3:] == ["player.pause", "item.removeOutput_", "player.replaceCurrentItemWithPlayerItem_"]


def test_backend_close_drops_references_even_when_it_fails(monkeypatch):
    """close 도중 예외(출력 떼기)여도 _player·_item·_output 참조는 놓고 예외는 그대로 올림."""
    from yesoncheck import mac_pyobjc

    calls = []
    monkeypatch.setattr(mac_pyobjc, "prefetch", lambda user: _fake_backend_modules(calls, fail=("removeOutput_",)))
    backend = mac_seek_fetcher.AVPlayerBackend(_fake_fw(), SimpleNamespace(asset="asset"), lambda buffer, n: None)
    with pytest.raises(RuntimeError, match="removeOutput_"):
        backend.close()
    assert backend._player is None and backend._item is None and backend._output is None
