"""4K H.264 메모리 캐시의 채움기 (yesoncheck/native_cache_filler.py — CacheFiller).

세 플랫폼에서 돈다(PyObjC·Qt 없음): 가짜 세션(FakeSession — 시작 번호부터 번호 붙은 가짜 프레임, stop·closed를 기록, 이번에 줄 결과를
바꿔 끼움)·가짜 시계(FakeClock.idle을 시험이 정함)·진짜 보관(NativeFrameStore — 순수 파이썬; 몫은 장부 없이 set_share로 직접).
기다림은 시간 단언이 아니라 조건(보관에 넣은 차례·상태·호출 수)으로 — 한도는 넉넉히(WAIT_S).
"""
import os
import subprocess
import sys
import threading
import time
import types

import pytest

from yesoncheck import h264_cache_rules, native_cache_filler
from yesoncheck.native_cache_filler import CacheFiller, SessionTags
from yesoncheck.native_frame_store import NativeFrameStore

COUNT = 200
WAIT_S = 10
TAGS = SessionTags(frame="frame", end="end", failed="failed", timeout="timeout", stopped="stopped")
HEADLINE = f"{native_cache_filler.LOG_PREFIX} 채우기를 멈췄습니다 — clip.mp4: 원인 "


class FakeFrame:
    """손잡이(.native.index)만 있는 가짜 프레임."""

    def __init__(self, n):
        self.native = types.SimpleNamespace(index=n)


class FakeSession:
    """start번부터 차례로 번호 붙은 가짜 프레임. override(번호 → 결과)가 있으면 그 번호 차례에 그 결과를 줌(프레임이면 번호를 바꿔 낄 수
    있음). gate가 있으면 take가 gate를 기다림(stop이 깨움). stop은 표지 + closed를 세움(진짜 세션처럼 기다리지 않음)."""

    def __init__(self, start, override=None, gate=None):
        self.start = start
        self.next = start
        self.override = override or {}
        self.gate = gate
        self.stop_calls = 0
        self.stopped = threading.Event()
        self.closed = threading.Event()
        self.timeouts = []

    def take(self, timeout):
        self.timeouts.append(timeout)
        if self.gate is not None:
            while not self.gate.wait(0.01):
                if self.stopped.is_set():
                    return TAGS.stopped, None
        if self.stopped.is_set():
            return TAGS.stopped, None
        n = self.next
        self.next += 1
        if n in self.override:
            return self.override[n]
        return TAGS.frame, FakeFrame(n)

    def stop(self):
        self.stop_calls += 1
        self.stopped.set()
        self.closed.set()


class Opener:
    """open_session 자리 — 부른 시작 번호를 적고 FakeSession을 만듦."""

    def __init__(self, override=None, gate=None, error=None):
        self.starts = []
        self.sessions = []
        self.override = override or {}
        self.gate = gate
        self.error = error
        self.called = threading.Event()

    def __call__(self, start):
        self.starts.append(start)
        self.called.set()
        if self.error is not None:
            raise self.error
        session = FakeSession(start, self.override, self.gate)
        self.sessions.append(session)
        return session


class FakeClock:
    def __init__(self, idle=10.0):
        self.idle = idle
        self.calls = 0

    def idle_for(self):
        self.calls += 1
        return self.idle


class RecordingStore(NativeFrameStore):
    """넣은 차례를 적는 보관 — 넣을 때마다 hook(n)을 부르고(시험이 그 자리에서 시계·위치를 바꿈) 조건 변수로 알림. refuse: 처음 한 번
    거절할 번호들."""

    def __init__(self, count=COUNT, share=COUNT, position=0, refuse=()):
        super().__init__(1, count, "clip.mp4")
        self.note_position(position)
        self.set_share(share)  # frame_bytes 1 → capacity = share장
        self.order = []
        self.hook = None
        self.refuse = set(refuse)
        self.changed = threading.Condition()

    def put(self, n, frame):
        if n in self.refuse:
            self.refuse.discard(n)
            return False
        ok = super().put(n, frame)
        if ok:
            with self.changed:
                self.order.append(n)
                self.changed.notify_all()
            if self.hook is not None:
                self.hook(n)
        return ok


def wait_for(condition, timeout=WAIT_S):
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            return False
        time.sleep(0.002)
    return True


@pytest.fixture(autouse=True)
def _fixed_memory(monkeypatch):
    """(Task 7에서 더함) available을 넘기지 않는 시험의 기본(부를 때마다 memory_snapshot의 남은 메모리)이 이 기계의 메모리에 흔들리지
    않게 넉넉한 값으로 — 남은 메모리 안전장치를 보는 시험은 가짜 available(Memory)을 넘김."""
    from yesoncheck import frame_cache_budget
    monkeypatch.setattr(frame_cache_budget, "memory_snapshot", lambda: (128 << 30, 100 << 30))


@pytest.fixture
def fillers():
    """만든 채움기를 시험 끝에 모두 멈추고 스레드가 끝나기를 기다림."""
    made = []

    def make(store, opener, clock, **kwargs):
        filler = CacheFiller(store, opener, clock, "clip.mp4", tags=TAGS, **kwargs)
        made.append(filler)
        return filler
    yield make
    for filler in made:
        filler.stop()
        if filler.thread is not None:
            filler.thread.join(WAIT_S)


# ---------------------------------------------------------------- 쉬는 때

def test_does_not_open_session_until_idle(fillers):
    """idle_for 0이면 시계를 여러 번 보는 동안 open_session 0번, 쉬게 하면 열림. 깨지는 변경: 쉬는 때를 보지 않고 곧바로 엶."""
    store, opener, clock = RecordingStore(), Opener(), FakeClock(idle=0.0)
    filler = fillers(store, opener, clock)
    filler.start()
    assert wait_for(lambda: clock.calls >= 5)
    assert opener.starts == []
    assert filler.state == "waiting"
    clock.idle = 10.0
    assert opener.called.wait(WAIT_S)
    assert wait_for(lambda: filler.state == "full")


def test_idle_delay_is_read_from_module_each_time(fillers, monkeypatch):
    """IDLE_FILL_DELAY_S는 부를 때의 모듈 값 — 크게 바꾸면 쉬어도 열지 않고, 되돌리면 엶."""
    monkeypatch.setattr(native_cache_filler, "IDLE_FILL_DELAY_S", 1e9)
    store, opener, clock = RecordingStore(), Opener(), FakeClock(idle=10.0)
    filler = fillers(store, opener, clock)
    filler.start()
    assert wait_for(lambda: clock.calls >= 5)
    assert opener.starts == []
    monkeypatch.setattr(native_cache_filler, "IDLE_FILL_DELAY_S", 0.3)
    assert opener.called.wait(WAIT_S)


# ---------------------------------------------------------------- 차례·세션

def test_fills_nearest_behind_first(fillers):
    """pos 100·창 0..200 — 넣은 차례 53..100, 5..52, 0..4, 101..199. 세션은 이어지지 않는 덩어리마다 새로(53·5·0·101)."""
    store, opener, clock = RecordingStore(position=100), Opener(), FakeClock()
    filler = fillers(store, opener, clock)
    filler.start()
    assert wait_for(lambda: filler.state == "full")
    expected = list(range(53, 101)) + list(range(5, 53)) + list(range(0, 5)) + list(range(101, 200))
    assert store.order == expected
    assert opener.starts == [53, 5, 0, 101]
    assert filler.fill_count == COUNT


def test_contiguous_chunks_reuse_session(fillers):
    """pos 0 — 덩어리가 모두 이어져 세션 하나로 0..199. 깨지는 변경: 덩어리마다 세션을 새로 엶."""
    store, opener, clock = RecordingStore(position=0), Opener(), FakeClock()
    filler = fillers(store, opener, clock)
    filler.start()
    assert wait_for(lambda: filler.state == "full")
    assert store.order == list(range(COUNT))
    assert opener.starts == [0]


def test_full_closes_session_and_logs_once_per_window(fillers, capsys):
    """다 채우면 세션을 닫고 '채움 끝' 한 줄(창마다 한 번 — 쥐는 동안 다시 보아도 더 찍지 않음)."""
    store, opener, clock = RecordingStore(position=0), Opener(), FakeClock()
    filler = fillers(store, opener, clock)
    filler.start()
    assert wait_for(lambda: filler.state == "full")
    assert wait_for(lambda: opener.sessions[0].stop_calls >= 1)
    for _ in range(3):  # 쥐는 동안 깨워 다시 보게 함
        calls = clock.calls
        store.wake.set()
        assert wait_for(lambda: clock.calls > calls)
    out = capsys.readouterr().out
    ends = [line for line in out.splitlines() if "채움 끝" in line]
    assert len(ends) == 1, out
    assert ends[0].startswith(f"{native_cache_filler.LOG_PREFIX} 채움 끝: 200장 ")
    assert ends[0].endswith(" — clip.mp4")
    starts = [line for line in out.splitlines() if "채움 시작" in line]
    assert starts == [f"{native_cache_filler.LOG_PREFIX} 채움 시작: 창 0–199번, 0번부터 — clip.mp4"], out


def test_stops_taking_when_read_arrives(fillers):
    """넣는 도중 idle_for 0 → 그 장까지만 넣고 기다림(세션은 열어 둠 — stop 0번), 다시 쉬면 같은 세션으로 이어 채움."""
    store, opener, clock = RecordingStore(position=0), Opener(), FakeClock()

    def hook(n):
        if n == 20:
            clock.idle = 0.0
    store.hook = hook
    filler = fillers(store, opener, clock)
    filler.start()
    assert wait_for(lambda: filler.state == "waiting" and len(store.order) >= 21)
    assert store.order == list(range(21))
    assert opener.sessions[0].stop_calls == 0
    store.hook = None
    clock.idle = 10.0
    assert wait_for(lambda: filler.state == "full")
    assert store.order == list(range(COUNT))
    assert opener.starts == [0]


# ---------------------------------------------------------------- 실패

def test_wrong_number_clears_store_and_fails_once(fillers, capsys):
    """10번 차례에 11번 — 넣지 않고 보관을 비우고 실패: 기록 한 줄, 상태 failed, 그 뒤 쉬어도 다시 열지 않음(스레드는 채우지 않고 쥔
    프레임의 감시만 이어 감 — 끝 검토 I-1; 그 전에는 '스레드가 끝남'). 깨지는 변경: 번호를 확인하지 않음 / 실패 뒤 다시 채움."""
    store = RecordingStore(position=0)
    opener = Opener(override={10: (TAGS.frame, FakeFrame(11))})
    filler = fillers(store, opener, FakeClock())
    filler.start()
    wait_failed(filler)
    assert filler.thread.is_alive()
    assert filler.state == "failed"
    assert len(store) == 0
    assert "11" in filler.failure and "10" in filler.failure
    err = capsys.readouterr().err
    assert err.count(HEADLINE) == 1, err
    assert opener.starts == [0]
    assert opener.sessions[0].stop_calls >= 1


def test_reader_failure_keeps_filled_frames(fillers, capsys):
    """리더 실패(_FAILED) — 이미 넣은 20장은 그대로, 상태 failed, 기록에 사유."""
    store = RecordingStore(position=0)
    opener = Opener(override={20: (TAGS.failed, "AVAssetReader가 정상 끝이 아닙니다: status=failed")})
    filler = fillers(store, opener, FakeClock())
    filler.start()
    wait_failed(filler)
    assert filler.state == "failed"
    assert store.indices() == list(range(20))
    err = capsys.readouterr().err
    assert err.count(HEADLINE) == 1
    assert "status=failed" in err


def test_end_before_chunk_end_is_failure(fillers, capsys):
    """덩어리 끝 앞에서 리더가 끝남(_END — 파일이 probe보다 짧음) — 실패."""
    store = RecordingStore(position=0)
    filler = fillers(store, Opener(override={30: (TAGS.end, None)}), FakeClock())
    filler.start()
    wait_failed(filler)
    assert filler.state == "failed"
    assert store.indices() == list(range(30))
    assert capsys.readouterr().err.count(HEADLINE) == 1


def test_timeout_is_failure(fillers, monkeypatch, capsys):
    """take의 한도는 부를 때의 FILL_TIMEOUT_S, 한도 동안 아무것도 없으면(_TIMEOUT) 실패."""
    monkeypatch.setattr(native_cache_filler, "FILL_TIMEOUT_S", 0.25)
    store = RecordingStore(position=0)
    opener = Opener(override={5: (TAGS.timeout, None)})
    filler = fillers(store, opener, FakeClock())
    filler.start()
    wait_failed(filler)
    assert filler.state == "failed"
    assert set(opener.sessions[0].timeouts) == {0.25}
    assert store.indices() == list(range(5))
    err = capsys.readouterr().err
    assert err.count(HEADLINE) == 1 and "0.25" in err


def test_exception_in_body_never_escapes(fillers, monkeypatch, capsys):
    """open_session이 RuntimeError — 기록(사유 + 트레이스백) + failed, 스레드 예외 훅은 한 번도 불리지 않음."""
    hooks = []
    monkeypatch.setattr(threading, "excepthook", hooks.append)
    filler = fillers(RecordingStore(), Opener(error=RuntimeError("애셋을 열지 못함")), FakeClock())
    filler.start()
    wait_failed(filler)
    assert filler.state == "failed"
    assert hooks == []
    err = capsys.readouterr().err
    assert err.count(HEADLINE) == 1
    assert "Traceback" in err and "RuntimeError: 애셋을 열지 못함" in err


def test_put_refused_moves_on_without_failing(fillers, capsys):
    """보관이 한 번 거절(창이 바뀜·꽉 참과 같은 False) — 그 덩어리를 그만두고 다시 골라 이어 채움, 실패 아님."""
    store = RecordingStore(position=0, refuse={30})
    opener = Opener()
    filler = fillers(store, opener, FakeClock())
    filler.start()
    assert wait_for(lambda: filler.state == "full")
    assert filler.failure is None
    assert store.indices() == list(range(COUNT))
    assert opener.starts == [0, 30]
    assert HEADLINE not in capsys.readouterr().err


def test_frames_already_held_are_skipped_not_refused(fillers):
    """덩어리 안 구멍 사이에 이미 있는 번호(리더가 넣은 것)는 건너뜀 — 거절로 치지 않아 세션을 다시 열지 않음."""
    store = RecordingStore(position=0)
    for n in (10, 11, 40):
        NativeFrameStore.put(store, n, FakeFrame(n))
    opener = Opener()
    filler = fillers(store, opener, FakeClock())
    filler.start()
    assert wait_for(lambda: filler.state == "full")
    assert store.indices() == list(range(COUNT))
    assert opener.starts == [0]


# ---------------------------------------------------------------- 창이 바뀜·안전장치·멈춤

def test_rewindow_while_filling_drops_outside_and_refills_new_window(fillers):
    """창 60장(0..59)을 채우다 pos를 150(창 밖)으로 — 그 덩어리 뒤 새 창(105..164)을 잡아 창 밖을 놓고 새 창을 가까운 뒤쪽부터 채움."""
    store = RecordingStore(position=0, share=60)
    assert store.window == h264_cache_rules.Window(0, 60)

    def hook(n):
        if n == 10:
            store.note_position(150)
    store.hook = hook
    filler = fillers(store, Opener(), FakeClock())
    filler.start()
    assert wait_for(lambda: filler.state == "full" and store.window == h264_cache_rules.Window(105, 165))
    assert store.indices() == list(range(105, 165))
    first_new = store.order.index(105)
    assert store.order[first_new:] == list(range(105, 165))
    assert all(n < 60 for n in store.order[:first_new])


def test_guard_stopped_waits_and_rearm_resumes(fillers):
    """보관이 안전장치로 멈춤(guard_stopped)이면 채우지 않고 기다림(상태 guarded, 세션 열지 않음) — rearm()으로 풀리면 이어 채움."""
    store, opener = RecordingStore(position=0), Opener()
    store.stop_by_guard()
    filler = fillers(store, opener, FakeClock())
    filler.start()
    assert wait_for(lambda: filler.state == "guarded")
    assert opener.starts == []
    store.rearm()
    assert wait_for(lambda: filler.state == "full")
    assert store.indices() == list(range(COUNT))


def test_idle_loop_does_not_spin(fillers, monkeypatch):
    """다 채운 뒤 0.3초 동안 fill_chunks 호출 ≤ 3 — 깨어난 직후 wake.clear()(안 하면 set된 wake에서 끝없이 돎)."""
    calls = []
    real = h264_cache_rules.fill_chunks

    def counting(*args, **kwargs):
        calls.append(1)
        return real(*args, **kwargs)
    monkeypatch.setattr(h264_cache_rules, "fill_chunks", counting)
    store = RecordingStore(position=0)
    store.wake.set()  # 장부의 set_share가 남긴 set과 같은 모양
    filler = fillers(store, Opener(), FakeClock())
    filler.start()
    assert wait_for(lambda: filler.state == "full")
    calls.clear()
    time.sleep(0.3)
    assert len(calls) <= 3


def test_stop_ends_thread_and_session(fillers):
    """take가 막힌 채(게이트)에서 stop() — 0.5초 안에 스레드가 끝나고 세션 stop, 상태 stopped. 여러 번 불러도 됨."""
    gate = threading.Event()
    opener = Opener(gate=gate)
    filler = fillers(RecordingStore(), opener, FakeClock())
    filler.start()
    assert opener.called.wait(WAIT_S)
    assert wait_for(lambda: filler.state == "filling")
    filler.stop()
    filler.stop()
    filler.thread.join(0.5)
    assert not filler.thread.is_alive()
    assert opener.sessions[0].stopped.is_set()
    assert filler.state == "stopped"
    assert filler.failure is None


def test_stop_before_start_never_opens(fillers):
    filler = fillers(RecordingStore(), Opener(), FakeClock())
    filler.stop()
    filler.start()
    filler.thread.join(WAIT_S)
    assert filler.state == "stopped"


def test_store_close_ends_loop(fillers):
    """보관이 닫히면(release·GC의 store.close) 고리가 끝남 — 쥐고 있는 중(full)이어도."""
    store, opener = RecordingStore(position=0), Opener()
    filler = fillers(store, opener, FakeClock())
    filler.start()
    assert wait_for(lambda: filler.state == "full")
    store.close()
    filler.thread.join(WAIT_S)
    assert not filler.thread.is_alive()
    assert filler.state == "stopped"


def test_thread_name_and_track(fillers):
    """스레드 이름 'native-vt-fill-<이름>', 시작 전에 track을 거침(캡처가 _track을 넘김)."""
    tracked = []

    def track(thread):
        assert not thread.is_alive()
        tracked.append(thread)
        return thread
    filler = fillers(RecordingStore(), Opener(), FakeClock(), track=track)
    filler.start()
    assert tracked == [filler.thread]
    assert filler.thread.name == f"{native_cache_filler.FILL_THREAD_NAME}-clip.mp4"
    assert filler.thread.daemon


def test_filler_module_does_not_import_native_source():
    """채움기 모듈은 mac_native_source를 불러오지 않음(새 프로세스) — 캡처를 쥐지 않고, 네이티브를 안 쓰는 프로세스에 그 모듈을 끌어오지 않게."""
    code = ("import sys\n"
            "import yesoncheck.native_cache_filler\n"
            "print('yesoncheck.mac_native_source' in sys.modules)\n")
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    done = subprocess.run([sys.executable, "-c", code], cwd=root, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "False"


# ---------------------------------------------------------------- 멈춘 뒤의 예상 못 한 예외 (고침 1회차)

AFTER_STOP = f"{native_cache_filler.LOG_PREFIX} 멈춘 채움기에서 예상 못 한 오류가 났습니다 (stop 뒤라 상태는 그대로) — clip.mp4"


def test_unexpected_error_after_stop_is_logged_with_traceback(fillers, capsys):
    """stop이 온 뒤 open_session(자기 애셋 열기 중)이 RuntimeError — 상태는 stopped 그대로, 기록에 stop 뒤 머리 + 트레이스백
    (조용히 사라지지 않음), 실패 머리는 없음. 깨지는 변경: _fail이 멈춤이면 무엇이든 돌려보냄."""
    entered, gate = threading.Event(), threading.Event()

    def open_session(_start):
        entered.set()
        assert gate.wait(WAIT_S)
        raise RuntimeError("시험: 멈춘 뒤 애셋 열기 실패")
    filler = fillers(RecordingStore(), open_session, FakeClock())
    filler.start()
    assert entered.wait(WAIT_S)
    filler.stop()
    gate.set()
    filler.thread.join(WAIT_S)
    assert not filler.thread.is_alive()
    assert filler.state == "stopped" and filler.failure is None
    err = capsys.readouterr().err
    assert err.count(AFTER_STOP) == 1, err
    assert "Traceback" in err and "RuntimeError: 시험: 멈춘 뒤 애셋 열기 실패" in err
    assert HEADLINE not in err


def test_thread_start_failure_after_stop_is_logged(fillers, capsys):
    """stop 뒤 start()에서 스레드를 띄우지 못함 — 같은 _fail 길: 상태 stopped 그대로, stop 뒤 머리 + 트레이스백."""
    class Unstartable:
        name = "native-vt-fill-clip.mp4"

        def start(self):
            raise RuntimeError("시험: can't start new thread")

        def is_alive(self):
            return False

        def join(self, _timeout=None):
            return None
    filler = fillers(RecordingStore(), Opener(), FakeClock(), track=lambda _thread: Unstartable())
    filler.stop()
    filler.start()
    assert filler.state == "stopped" and filler.failure is None
    err = capsys.readouterr().err
    assert err.count(AFTER_STOP) == 1, err
    assert "RuntimeError: 시험: can't start new thread" in err


def test_plain_cut_after_stop_stays_silent(fillers, capsys):
    """트레이스백 없는 끊김(멈춘 세션이 준 stopped 결과 등)은 stop 뒤 조용히 — 어떤 기록 줄도 없음."""
    gate = threading.Event()
    opener = Opener(gate=gate)
    filler = fillers(RecordingStore(), opener, FakeClock())
    filler.start()
    assert wait_for(lambda: filler.state == "filling")
    filler.stop()
    filler.thread.join(WAIT_S)
    err = capsys.readouterr().err
    assert AFTER_STOP not in err and HEADLINE not in err


# ---------------------------------------------------------------- 남은 메모리 안전장치 (Task 7)

GIB = 1 << 30
MEMORY_FILL_STOP = "채우기를 멈춤"
MEMORY_RELEASE = "을 놓음: clip.mp4"
MEMORY_READ_FAILED = f"{native_cache_filler.LOG_PREFIX} 남은 메모리를 읽지 못해 채우기를 멈추고 쥔 프레임을 놓음 — clip.mp4"


class Memory:
    """available 자리 — value(바이트)를 돌려주고 부른 수를 셈. queue가 있으면 그것부터 한 번씩(뒤엔 value). error면 그 예외."""

    def __init__(self, value=100 * GIB):
        self.value = value
        self.queue = []
        self.error = None
        self.calls = 0

    def __call__(self):
        self.calls += 1
        if self.error is not None:
            raise self.error
        if self.queue:
            return self.queue.pop(0)
        return self.value


def headroom():
    from yesoncheck import frame_cache_budget
    return frame_cache_budget.FULL_CACHE_HEADROOM_BYTES


def gb(n):
    from yesoncheck import frame_cache_budget
    return frame_cache_budget.gb(n)


def lines_with(text, out):
    return [line for line in out.splitlines() if text in line]


def wait_more_calls(memory, extra=5):
    """감시가 extra번 더 남은 메모리를 볼 때까지(고리가 여러 바퀴 돌았다는 증거 — 시간 단언 없음)."""
    target = memory.calls + extra
    assert wait_for(lambda: memory.calls >= target)


def test_low_memory_while_filling_stops_and_never_refills(fillers, monkeypatch, capsys):
    """30장째(29번)를 넣은 뒤 남은 메모리 1GiB(한 번) — 다음 확인(넣은 장 48 = MEMORY_CHECK_EVERY의 배수)에서 멈춤: 넣은 장 0..47, 기록 한 줄,
    guard_stopped·상태 guarded. 그 뒤 메모리가 돌아오고 몫이 늘어도(창이 커짐) 세션을 다시 열지 않음(rearm 없이는).
    깨지는 변경: 채우는 동안 보지 않음 / 멈춘 뒤 저절로 다시 채움."""
    monkeypatch.setattr(native_cache_filler, "HOLD_CHECK_S", 0.01)
    assert native_cache_filler.MEMORY_CHECK_EVERY == 24
    memory = Memory()
    store, opener = RecordingStore(position=0, share=100), Opener()

    def hook(n):
        if n == 29:
            memory.queue.append(GIB)  # 다음 확인(48장째) 한 번만 모자람 — 그 뒤 쥐는 동안의 감시는 놓지 않게
    store.hook = hook
    filler = fillers(store, opener, FakeClock(), available=memory)
    filler.start()
    assert wait_for(lambda: filler.state == "guarded")
    assert store.order == list(range(48))
    assert store.guard_stopped
    assert wait_for(lambda: opener.sessions[0].stop_calls >= 1)
    store.set_share(COUNT)
    wait_more_calls(memory)
    assert opener.starts == [0]
    assert store.indices() == list(range(48))
    assert filler.state == "guarded"
    stops = lines_with(MEMORY_FILL_STOP, capsys.readouterr().out)
    assert stops == [f"{native_cache_filler.LOG_PREFIX} 남은 메모리 {gb(GIB)} < 여유 {gb(headroom())} — 채우기를 멈춤(쥔 48장 "
                     f"{gb(48)}): clip.mp4"], stops


def test_guard_checks_before_opening_session(fillers, capsys):
    """남은 메모리가 처음부터 모자람 — 세션을 열지 않음(공장 호출 0)·넣은 장 0·기록 한 줄·guard_stopped·상태 guarded.
    깨지는 변경: 세션을 열기 전에는 보지 않음(첫 확인이 24장 뒤)."""
    memory = Memory(GIB)
    store, opener = RecordingStore(position=0), Opener()
    filler = fillers(store, opener, FakeClock(), available=memory)
    filler.start()
    assert wait_for(lambda: filler.state == "guarded")
    assert opener.starts == []
    assert store.order == []
    assert store.guard_stopped
    stops = lines_with(MEMORY_FILL_STOP, capsys.readouterr().out)
    assert stops == [f"{native_cache_filler.LOG_PREFIX} 남은 메모리 {gb(GIB)} < 여유 {gb(headroom())} — 채우기를 멈춤(쥔 0장 "
                     f"{gb(0)}): clip.mp4"], stops


def test_headroom_is_read_from_module_each_time(fillers, monkeypatch, capsys):
    """여유는 부를 때의 frame_cache_budget.FULL_CACHE_HEADROOM_BYTES — 남은 메모리 1GiB여도 여유를 0.5GiB로 바꾸면 끝까지 채움."""
    from yesoncheck import frame_cache_budget
    monkeypatch.setattr(frame_cache_budget, "FULL_CACHE_HEADROOM_BYTES", GIB // 2)
    store, opener = RecordingStore(position=0), Opener()
    filler = fillers(store, opener, FakeClock(), available=Memory(GIB))
    filler.start()
    assert wait_for(lambda: filler.state == "full")
    assert store.indices() == list(range(COUNT))
    assert lines_with(MEMORY_FILL_STOP, capsys.readouterr().out) == []


def test_rearm_after_memory_guard_refills_when_memory_is_back(fillers, capsys):
    """모자라서 멈춤(기록 1) → 여전히 모자란 채 rearm → 세션 열기 전에 다시 보고 다시 멈춤(기록 2) → 메모리가 돌아온 뒤 rearm → 끝까지 채움."""
    memory = Memory(GIB)
    store, opener = RecordingStore(position=0), Opener()
    filler = fillers(store, opener, FakeClock(), available=memory)
    filler.start()
    assert wait_for(lambda: filler.state == "guarded" and memory.calls == 1)
    store.rearm()
    assert wait_for(lambda: memory.calls >= 2 and store.guard_stopped and filler.state == "guarded")
    assert opener.starts == []
    memory.value = 100 * GIB
    store.rearm()
    assert wait_for(lambda: filler.state == "full")
    assert store.indices() == list(range(COUNT))
    assert opener.starts == [0]
    assert not store.guard_stopped
    assert len(lines_with(MEMORY_FILL_STOP, capsys.readouterr().out)) == 2


def test_low_memory_while_holding_releases_farthest(fillers, monkeypatch, capsys):
    """다 채운 뒤(pos 100) 남은 메모리가 여유보다 30바이트 모자람(장당 1바이트 → 30장) — farthest_first의 앞 30장을 놓고 기록 한 줄,
    guard_stopped·상태 guarded, 놓인 자리를 다시 채우지 않음(메모리가 돌아와도). 깨지는 변경: 쥐는 동안 보지 않음 / 가까운 것부터 놓음 /
    놓은 뒤 guard를 세우지 않음(채움기가 빈 자리를 다시 채움)."""
    monkeypatch.setattr(native_cache_filler, "HOLD_CHECK_S", 0.01)
    memory = Memory()
    store, opener = RecordingStore(position=100), Opener()
    filler = fillers(store, opener, FakeClock(), available=memory)
    filler.start()
    assert wait_for(lambda: filler.state == "full")
    low = headroom() - 30
    memory.queue.append(low)
    assert wait_for(lambda: len(store) == COUNT - 30)
    released = set(h264_cache_rules.farthest_first(range(COUNT), 100)[:30])
    assert store.indices() == sorted(set(range(COUNT)) - released)
    assert store.guard_stopped
    assert wait_for(lambda: filler.state == "guarded")
    starts = list(opener.starts)
    wait_more_calls(memory)
    assert len(store) == COUNT - 30
    assert opener.starts == starts
    out = capsys.readouterr().out
    assert lines_with(MEMORY_RELEASE, out) == [
        f"{native_cache_filler.LOG_PREFIX} 남은 메모리 {gb(low)} < 여유 — 먼 프레임 30장({gb(30)})을 놓음: clip.mp4"], out


def test_enough_memory_never_releases(fillers, monkeypatch, capsys):
    """남은 메모리 = 여유(모자라지 않음) — 쥐는 동안 여러 번 보아도 놓지 않고 guard도 세우지 않음, 기록 없음."""
    monkeypatch.setattr(native_cache_filler, "HOLD_CHECK_S", 0.01)
    memory = Memory(headroom())
    store = RecordingStore(position=100)
    filler = fillers(store, Opener(), FakeClock(), available=memory)
    filler.start()
    assert wait_for(lambda: filler.state == "full")
    wait_more_calls(memory, 10)
    assert len(store) == COUNT
    assert not store.guard_stopped
    assert filler.state == "full"
    out = capsys.readouterr().out
    assert lines_with(MEMORY_RELEASE, out) == [] and lines_with(MEMORY_FILL_STOP, out) == []


def test_monitor_ends_when_store_closes(fillers, monkeypatch):
    """쥐는 동안 감시가 돌다가 보관이 닫히면 스레드가 끝나고(stopped) 그 뒤로는 남은 메모리를 보지 않음."""
    monkeypatch.setattr(native_cache_filler, "HOLD_CHECK_S", 0.01)
    memory = Memory()
    store = RecordingStore(position=0)
    filler = fillers(store, Opener(), FakeClock(), available=memory)
    filler.start()
    assert wait_for(lambda: filler.state == "full")
    wait_more_calls(memory)
    store.close()
    filler.thread.join(WAIT_S)
    assert not filler.thread.is_alive()
    assert filler.state == "stopped"
    calls = memory.calls
    time.sleep(0.05)
    assert memory.calls == calls


def test_hold_check_runs_while_waiting_for_idle(fillers, monkeypatch):
    """시계가 바쁨(재생 중 — 쉬지 않음)인 채 보관에 50장(재생 리더가 넣은 것)이 있고 남은 메모리가 10장만큼 모자람 — 재생 중에도 감시가
    먼 10장을 놓고 guard를 세움(채움 세션은 열지 않음). 깨지는 변경: 다 채운 뒤(full)에만 봄."""
    monkeypatch.setattr(native_cache_filler, "HOLD_CHECK_S", 0.01)
    memory = Memory()
    store, opener = RecordingStore(position=49), Opener()
    for n in range(50):
        NativeFrameStore.put(store, n, FakeFrame(n))
    clock = FakeClock(idle=0.0)
    filler = fillers(store, opener, clock, available=memory)
    filler.start()
    memory.queue.append(headroom() - 10)
    assert wait_for(lambda: len(store) == 40)
    assert store.indices() == list(range(10, 50))
    assert store.guard_stopped
    assert opener.starts == []


def test_hold_check_is_time_gated_while_waiting(fillers):
    """쉬는 때를 기다리는 동안(FILL_POLL_S 바퀴마다 시계를 봄) 남은 메모리는 HOLD_CHECK_S(3초) 간격으로만 — 바퀴마다 psutil을 부르지 않음."""
    memory = Memory()
    store = RecordingStore(position=0)
    NativeFrameStore.put(store, 0, FakeFrame(0))
    clock = FakeClock(idle=0.0)
    filler = fillers(store, Opener(), clock, available=memory)
    filler.start()
    assert wait_for(lambda: clock.calls >= 10)
    assert memory.calls <= 1


def test_available_failure_releases_everything_and_guards(fillers, monkeypatch, capsys):
    """다 채운 뒤 available이 RuntimeError — '모자람'으로: stderr에 머리 한 번 + 트레이스백, 보관 0장, guard_stopped, 상태 guarded,
    스레드는 살아 있고 스레드 예외 훅은 안 불림. rearm 뒤 다시 실패하면(세션 열기 전 확인) 한 번 더 기록. 깨지는 변경: 예외를 삼키고 쥔 채 둠."""
    monkeypatch.setattr(native_cache_filler, "HOLD_CHECK_S", 0.01)
    hooks = []
    monkeypatch.setattr(threading, "excepthook", hooks.append)
    memory = Memory()
    store, opener = RecordingStore(position=0), Opener()
    filler = fillers(store, opener, FakeClock(), available=memory)
    filler.start()
    assert wait_for(lambda: filler.state == "full")
    memory.error = RuntimeError("시험: psutil 실패")
    assert wait_for(lambda: len(store) == 0 and filler.state == "guarded")
    assert store.guard_stopped
    assert filler.thread.is_alive()
    calls = memory.calls
    store.rearm()
    assert wait_for(lambda: memory.calls > calls and store.guard_stopped and filler.state == "guarded")
    assert filler.thread.is_alive()
    assert len(store) == 0
    assert hooks == []
    assert filler.failure is None
    err = capsys.readouterr().err
    assert err.count(MEMORY_READ_FAILED) == 2, err
    assert err.count("Traceback") == 2 and "RuntimeError: 시험: psutil 실패" in err
    assert HEADLINE not in err


def test_default_available_reads_memory_snapshot_each_time(fillers, monkeypatch):
    """available을 넘기지 않으면 부를 때마다 frame_cache_budget.memory_snapshot()의 남은 메모리 — 모자라면 멈추고, 바꿔 낀 뒤 rearm하면 채움."""
    from yesoncheck import frame_cache_budget
    monkeypatch.setattr(frame_cache_budget, "memory_snapshot", lambda: (128 * GIB, GIB))
    store, opener = RecordingStore(position=0), Opener()
    filler = fillers(store, opener, FakeClock())
    filler.start()
    assert wait_for(lambda: filler.state == "guarded")
    assert opener.starts == []
    monkeypatch.setattr(frame_cache_budget, "memory_snapshot", lambda: (128 * GIB, 100 * GIB))
    store.rearm()
    assert wait_for(lambda: filler.state == "full")
    assert store.indices() == list(range(COUNT))


# ---------------------------------------------------------------- 실패 뒤에도 쥔 프레임의 감시는 남음 (끝 검토 I-1)

WATCH_BROKE = f"{native_cache_filler.LOG_PREFIX} 실패한 채움기의 감시에서 예상 못 한 오류가 나 쥔 프레임을 놓음 — clip.mp4"


def wait_failed(filler):
    """실패 처리(기록까지)가 끝나고 실패 뒤의 감시 고리가 한 바퀴 돌 때까지 기다림 — 실패한 채움 스레드는 끝나지 않고 보관이 닫힐 때까지
    감시만 이어 감(I-1). 깨운 wake를 감시 고리가 지우면(wake 계약) 실패 기록 뒤의 한 바퀴가 지난 것 — 시간 단언 없음."""
    assert wait_for(lambda: filler.state == "failed")
    filler.store.wake.set()
    assert wait_for(lambda: not filler.store.wake.is_set())


def test_failed_filler_keeps_watching_held_frames(fillers, monkeypatch, capsys):
    """리더 실패(30번 차례)로 채움이 끝난 뒤에도 감시는 남음 — 30장을 쥔 채 남은 메모리가 10장만큼 모자라지면 먼 10장을 놓고 guard를 세워
    새 put을 거절(상태는 failed 그대로, 다시 채우지 않음, 실패 기록은 한 번). 깨지는 변경: 실패하면 채움 스레드가 끝남(감시도 함께 죽어 쥔
    프레임과 재생 리더의 put을 아무도 보지 않음)."""
    monkeypatch.setattr(native_cache_filler, "HOLD_CHECK_S", 0.01)
    memory = Memory()
    store = RecordingStore(position=0)
    opener = Opener(override={30: (TAGS.failed, "시험: 리더 실패")})
    filler = fillers(store, opener, FakeClock(), available=memory)
    filler.start()
    wait_failed(filler)
    assert store.indices() == list(range(30))
    assert filler.thread.is_alive()
    low = headroom() - 10
    memory.queue.append(low)
    assert wait_for(lambda: len(store) == 20)
    assert store.indices() == list(range(20))  # pos 0에서 먼 것(앞쪽 20..29)부터
    assert store.guard_stopped
    assert store.put(25, FakeFrame(25)) is False  # 재생 리더의 새 put도 거절
    assert filler.state == "failed" and opener.starts == [0]
    captured = capsys.readouterr()
    assert captured.err.count(HEADLINE) == 1, captured.err
    assert lines_with(MEMORY_RELEASE, captured.out) == [
        f"{native_cache_filler.LOG_PREFIX} 남은 메모리 {gb(low)} < 여유 — 먼 프레임 10장({gb(10)})을 놓음: clip.mp4"], captured.out


def test_failed_filler_thread_ends_when_store_closes_or_stopped(fillers):
    """실패 뒤의 감시 고리는 보관이 닫히거나(release·GC) stop()이면 끝남 — 상태는 failed 그대로."""
    for end in ("close", "stop"):
        store = RecordingStore(position=0)
        filler = fillers(store, Opener(override={5: (TAGS.failed, "시험: 리더 실패")}), FakeClock())
        filler.start()
        wait_failed(filler)
        assert filler.thread.is_alive()
        store.close() if end == "close" else filler.stop()
        filler.thread.join(WAIT_S)
        assert not filler.thread.is_alive(), end
        assert filler.state == "failed"


def test_watch_error_after_failure_is_logged_and_releases_everything(fillers, monkeypatch, capsys):
    """실패 뒤의 감시가 예상 못 한 예외를 만나면(먼 프레임을 놓다가 RuntimeError) 삼키지 않고 기록(머리 + 트레이스백), 확인하지 못한 채
    쥐지 않음 — guard를 세우고 보관을 비움. 스레드는 살아 있고 스레드 예외 훅은 안 불림. 깨지는 변경: 감시의 예외가 스레드를 조용히 끝냄."""
    monkeypatch.setattr(native_cache_filler, "HOLD_CHECK_S", 0.01)
    hooks = []
    monkeypatch.setattr(threading, "excepthook", hooks.append)
    memory = Memory()
    store = RecordingStore(position=0)
    filler = fillers(store, Opener(override={30: (TAGS.failed, "시험: 리더 실패")}), FakeClock(), available=memory)
    filler.start()
    wait_failed(filler)

    def broken(_k):
        raise RuntimeError("시험: 놓다가 실패")
    store.release_farthest = broken
    memory.queue.append(headroom() - 10)
    assert wait_for(lambda: len(store) == 0)
    assert store.guard_stopped and filler.state == "failed"
    wait_failed(filler)  # 그 뒤에도 감시 고리는 돎
    assert filler.thread.is_alive() and hooks == []
    err = capsys.readouterr().err
    assert err.count(WATCH_BROKE) == 1, err
    assert "Traceback" in err and "RuntimeError: 시험: 놓다가 실패" in err


def test_guard_log_failure_fails_fill_but_watch_remains(fillers, monkeypatch, capsys):
    """(Task 7의 미룬 것) 다 채운 뒤 먼 프레임을 놓고 그 기록 줄(stdout)을 쓰다 실패 — 채움은 실패로 끝나지만(기록 한 번 + 트레이스백) 감시는
    남아, 다음에 모자랄 때도 놓음. 깨지는 변경: 기록 실패가 채움 스레드(감시)를 끝냄."""
    monkeypatch.setattr(native_cache_filler, "HOLD_CHECK_S", 0.01)
    memory = Memory()
    store = RecordingStore(position=100)
    filler = fillers(store, Opener(), FakeClock(), available=memory)
    filler.start()
    assert wait_for(lambda: filler.state == "full")
    real_print = print

    def closed_stdout(*args, file=None, **kwargs):
        if file is None:
            raise OSError("시험: stdout 닫힘")
        real_print(*args, file=file, **kwargs)
    monkeypatch.setattr(native_cache_filler, "print", closed_stdout, raising=False)
    memory.queue.append(headroom() - 30)
    wait_failed(filler)
    assert len(store) == COUNT - 30 and store.guard_stopped
    assert filler.thread.is_alive()
    monkeypatch.setattr(native_cache_filler, "print", real_print, raising=False)
    memory.queue.append(headroom() - 5)
    assert wait_for(lambda: len(store) == COUNT - 35)
    err = capsys.readouterr().err
    assert err.count(HEADLINE) == 1, err
    assert "Traceback" in err and "OSError: 시험: stdout 닫힘" in err


def test_thread_start_failure_blocks_puts(fillers, capsys):
    """채움 스레드를 띄우지 못하면(감시할 스레드가 없음) 실패 기록 + 보관을 안전장치로 멈춤 — 재생 리더의 put도 받지 않음(아무도 남은
    메모리를 보지 않는 채 쥐지 않음). 깨지는 변경: 스레드 없이 보관이 열린 채 put을 계속 받음."""
    class Unstartable:
        name = "native-vt-fill-clip.mp4"

        def start(self):
            raise RuntimeError("시험: can't start new thread")

        def is_alive(self):
            return False

        def join(self, _timeout=None):
            return None
    store = RecordingStore(position=0)
    filler = fillers(store, Opener(), FakeClock(), track=lambda _thread: Unstartable())
    filler.start()
    assert filler.state == "failed"
    assert store.guard_stopped
    assert store.put(3, FakeFrame(3)) is False and len(store) == 0
    err = capsys.readouterr().err
    assert err.count(HEADLINE) == 1 and "RuntimeError: 시험: can't start new thread" in err


# ---------------------------------------------------------------- 재생 리더가 넣는 프레임도 제때 확인 (끝 검토 I-2)

def loop_turns(clock, turns=5):
    """감시 고리가 turns바퀴 더 돌 때까지(바퀴마다 시계를 한 번 봄 — 시간 단언 없음)."""
    target = clock.calls + turns
    assert wait_for(lambda: clock.calls >= target)


def test_reader_puts_trigger_memory_check_before_hold_interval(fillers, monkeypatch):
    """재생 중(시계가 바쁨) 재생 리더가 넣어 보관이 마지막 확인 때보다 MEMORY_CHECK_EVERY장 늘면 HOLD_CHECK_S를 기다리지 않고 곧바로 남은
    메모리를 봄(모자라면 놓고 guard) — 그보다 적게 늘었으면 보지 않음(바퀴마다 psutil을 부르지 않음). 깨지는 변경: 재생 리더의 put은
    HOLD_CHECK_S(3초)에 한 번만 봄(4K 24fps면 72장 2.4GB가 확인 없이 들어감)."""
    # 시각으로는 다시 보지 않음 — 늘어난 장수로만. 1e6초: Windows의 threading.TIMEOUT_MAX(약 4.29e6초)보다 작게 (Event.wait가 OverflowError)
    monkeypatch.setattr(native_cache_filler, "HOLD_CHECK_S", 1e6)
    every = native_cache_filler.MEMORY_CHECK_EVERY
    memory = Memory()
    store = RecordingStore(position=0)
    NativeFrameStore.put(store, 0, FakeFrame(0))
    clock = FakeClock(idle=0.0)
    filler = fillers(store, Opener(), clock, available=memory)
    filler.start()
    assert wait_for(lambda: memory.calls == 1)  # 비어 있지 않은 보관의 첫 확인
    for n in range(1, every):  # 23장 더 — 늘어난 장수 23
        NativeFrameStore.put(store, n, FakeFrame(n))
    loop_turns(clock)
    assert memory.calls == 1
    memory.value = headroom() - 4  # 네 장만큼 모자람
    NativeFrameStore.put(store, every, FakeFrame(every))  # 늘어난 장수 24
    assert wait_for(lambda: len(store) == every + 1 - 4)
    assert store.guard_stopped and memory.calls == 2
    for _ in range(2):  # 안전장치로 멈춘 채 깨워 감시를 두 바퀴 더 — 늘지 않았으므로 다시 보지 않음
        store.wake.set()
        assert wait_for(lambda: not store.wake.is_set())
    assert memory.calls == 2


def test_first_frame_is_checked_at_once_after_empty_turns(fillers, monkeypatch):
    """보관이 빈 채 감시 고리가 여러 바퀴 돈 뒤(연 직후) 첫 프레임이 들어오면 곧바로 남은 메모리를 봄 — 빈 보관을 본 때를 '확인한 때'로
    적지 않음. 깨지는 변경: 빈 보관의 첫 바퀴가 확인한 때를 적어 연 직후 HOLD_CHECK_S 동안 확인이 없음."""
    monkeypatch.setattr(native_cache_filler, "HOLD_CHECK_S", 1e6)
    memory = Memory(headroom() - 1)  # 한 장만큼 모자람
    store = RecordingStore(position=0)
    clock = FakeClock(idle=0.0)
    filler = fillers(store, Opener(), clock, available=memory)
    filler.start()
    loop_turns(clock)
    assert memory.calls == 0  # 빈 보관은 볼 것이 없음
    NativeFrameStore.put(store, 0, FakeFrame(0))
    assert wait_for(lambda: store.guard_stopped and len(store) == 0)
    assert memory.calls == 1


def test_growth_is_counted_from_lowest_since_last_check(fillers, monkeypatch):
    """확인 뒤 보관이 줄었다가(창을 다시 잡아 놓음) 다시 늘면, 줄어든 자리에서 MEMORY_CHECK_EVERY장 늘었을 때 확인 — 마지막 확인 때의
    장수(더 많았음)부터 세지 않음. 깨지는 변경: 줄어든 뒤 들어온 24장을 '늘지 않음'으로 봄."""
    monkeypatch.setattr(native_cache_filler, "HOLD_CHECK_S", 1e6)
    every = native_cache_filler.MEMORY_CHECK_EVERY
    memory = Memory()
    store = RecordingStore(position=0)
    for n in range(40):
        NativeFrameStore.put(store, n, FakeFrame(n))
    clock = FakeClock(idle=0.0)
    filler = fillers(store, Opener(), clock, available=memory)
    filler.start()
    assert wait_for(lambda: memory.calls == 1)  # 40장에서 확인
    assert store.release_farthest(30) == 30  # 10장으로 줆 (0..9)
    loop_turns(clock)
    assert memory.calls == 1
    for n in range(10, 10 + every):  # 10 → 34장 (40 + 24에는 못 미침)
        NativeFrameStore.put(store, n, FakeFrame(n))
    assert wait_for(lambda: memory.calls == 2)


def test_failed_filler_checks_reader_puts_without_waiting_hold_interval(fillers, monkeypatch):
    """(I-1 + I-2) 실패 뒤의 감시도 재생 리더가 넣는 프레임을 HOLD_CHECK_S(3초)씩 미루지 않음 — 보관이 put을 받는 동안은 짧은 간격으로
    장수를 보아(재생 중 FILL_POLL_S, 쉬는 때 IDLE_FILL_DELAY_S) 24장 늘면 곧바로 남은 메모리를 봄. 시각으로는 다시 보지 않게
    HOLD_CHECK_S를 크게 둠. 깨지는 변경: 실패 뒤의 감시 고리가 HOLD_CHECK_S마다만 돎(실패한 파일의 재생이 3초 72장을 확인 없이 넣음)."""
    monkeypatch.setattr(native_cache_filler, "HOLD_CHECK_S", 1e6)
    every = native_cache_filler.MEMORY_CHECK_EVERY
    memory = Memory()
    store = RecordingStore(position=0)
    clock = FakeClock()
    filler = fillers(store, Opener(override={5: (TAGS.failed, "시험: 리더 실패")}), clock, available=memory)
    filler.start()
    assert wait_for(lambda: filler.state == "failed" and memory.calls == 2)  # 세션 열기 전 한 번 + 실패 뒤 쥔 5장의 첫 확인
    assert store.indices() == list(range(5))
    for busy in (True, False):  # 재생 중(시계가 바쁨)·쉬는 때 모두
        clock.idle = 0.0 if busy else 10.0
        calls, held = memory.calls, len(store)
        for n in range(held, held + every):
            NativeFrameStore.put(store, n, FakeFrame(n))
        assert wait_for(lambda: memory.calls == calls + 1), busy
    memory.value = headroom() - 3
    held = len(store)
    for n in range(held, held + every):
        NativeFrameStore.put(store, n, FakeFrame(n))
    assert wait_for(lambda: store.guard_stopped and len(store) == held + every - 3)
    assert filler.state == "failed" and filler.thread.is_alive()


# ---------------------------------------------------------------- 다 채운 뒤 몫이 늘면 이어 채움 (끝 검토 I-7)

def test_share_growth_after_full_fills_the_new_window(fillers, capsys):
    """몫 60장(창 0..59)을 다 채워 full → 몫이 늘어 창이 파일 전체로(B를 닫음·메뉴에서 비율을 올림 — set_share가 wake) → 나머지 60..199를
    이어 채우고 다시 full, '채움 끝'은 창마다 한 줄씩. 깨지는 변경: full 뒤에는 창이 커져도 다시 고르지 않음(쥐기만 함)."""
    store = RecordingStore(position=0, share=60)
    assert store.window == h264_cache_rules.Window(0, 60)
    opener = Opener()
    filler = fillers(store, opener, FakeClock())
    filler.start()
    assert wait_for(lambda: filler.state == "full")
    assert store.indices() == list(range(60)) and opener.starts == [0]
    store.set_share(COUNT)
    assert store.window == h264_cache_rules.Window(0, COUNT)
    assert wait_for(lambda: len(store) == COUNT and filler.state == "full")
    assert store.order == list(range(COUNT))
    assert opener.starts == [0, 60]
    assert filler.fill_count == COUNT and filler.failure is None
    ends = lines_with("채움 끝", capsys.readouterr().out)  # 상태 full은 그 줄을 찍은 뒤에 섬
    assert [line.split(" (")[0] for line in ends] == [f"{native_cache_filler.LOG_PREFIX} 채움 끝: 60장 {gb(60)}",
                                                      f"{native_cache_filler.LOG_PREFIX} 채움 끝: 200장 {gb(200)}"], ends


# ---------------------------------------------------------------- 같은 창을 다시 채울 때의 기록 줄 (측정 뒤 F2)

def test_refill_of_same_window_logs_start_and_end_again(fillers, monkeypatch, capsys):
    """다 채운 뒤(채움 시작·채움 끝 한 줄씩) 안전장치가 먼 30장(170..199)을 놓음 → 메뉴에서 다시 고름(rearm) → 같은 창의 빈 곳을 다시
    채워 full: '채움 시작'·'채움 끝'이 한 줄씩 더(한 번의 채움에 한 줄씩 — 창이 같아도). 그 뒤 빈 곳 없이 rearm만 하면(아무것도 안 채움)
    줄 없음. 깨지는 변경: 줄을 창마다 한 번만 찍음(같은 창을 다시 채울 때 기록에 아무것도 없음) / 채운 것이 없어도 '채움 끝'을 찍음."""
    monkeypatch.setattr(native_cache_filler, "HOLD_CHECK_S", 0.01)
    prefix = native_cache_filler.LOG_PREFIX
    memory = Memory()
    store, opener = RecordingStore(position=100), Opener()
    filler = fillers(store, opener, FakeClock(), available=memory)
    filler.start()
    assert wait_for(lambda: filler.state == "full")
    memory.queue.append(headroom() - 30)
    assert wait_for(lambda: len(store) == COUNT - 30 and filler.state == "guarded")
    assert store.indices() == list(range(170))
    store.rearm()
    assert wait_for(lambda: len(store) == COUNT and filler.state == "full")
    store.stop_by_guard()  # 빈 곳이 없는 채 멈췄다 다시 고름 — 채울 것이 없음
    assert wait_for(lambda: filler.state == "guarded")
    store.rearm()
    assert wait_for(lambda: filler.state == "full")
    wake_turns(store)
    out = capsys.readouterr().out
    assert lines_with("채움 시작", out) == [f"{prefix} 채움 시작: 창 0–199번, 53번부터 — clip.mp4",
                                         f"{prefix} 채움 시작: 창 0–199번, 170번부터 — clip.mp4"], out
    ends = lines_with("채움 끝", out)
    assert [line.split(" (")[0] for line in ends] == [f"{prefix} 채움 끝: 200장 {gb(200)}"] * 2, out


def test_fill_resumed_after_guard_stop_logs_a_new_start(fillers, capsys):
    """채우는 도중 안전장치가 멈춤(48장 — 끝 줄 없이 그 채움은 끝) → rearm 뒤 이어 채우면 새 채움: '채움 시작'이 다시(48번부터),
    '채움 끝'은 다 찼을 때 한 번. 깨지는 변경: 멈췄다 다시 채울 때 시작 줄이 없음(기록에 '멈춤' 다음이 곧바로 '끝')."""
    prefix = native_cache_filler.LOG_PREFIX
    memory = Memory()
    store, opener = RecordingStore(position=0), Opener()

    def hook(n):
        if n == 29:
            memory.queue.append(GIB)  # 다음 확인(48장째) 한 번만 모자람
    store.hook = hook
    filler = fillers(store, opener, FakeClock(), available=memory)
    filler.start()
    assert wait_for(lambda: filler.state == "guarded" and store.order == list(range(48)))
    store.hook = None
    store.rearm()
    assert wait_for(lambda: len(store) == COUNT and filler.state == "full")
    out = capsys.readouterr().out
    assert lines_with("채움 시작", out) == [f"{prefix} 채움 시작: 창 0–199번, 0번부터 — clip.mp4",
                                         f"{prefix} 채움 시작: 창 0–199번, 48번부터 — clip.mp4"], out
    assert [line.split(" (")[0] for line in lines_with("채움 끝", out)] == [f"{prefix} 채움 끝: 200장 {gb(200)}"], out


def test_fill_end_is_not_logged_when_filler_filled_nothing(fillers, capsys):
    """창이 이미 다 차 있어(재생 리더가 다 넣음) 채움기가 세션을 열지 않았으면 '채움 시작'도 '채움 끝'도 없음 — 헛도는 줄 없음."""
    store = RecordingStore(position=0)
    for n in range(COUNT):
        NativeFrameStore.put(store, n, FakeFrame(n))
    opener = Opener()
    filler = fillers(store, opener, FakeClock())
    filler.start()
    assert wait_for(lambda: filler.state == "full")
    wake_turns(store)
    out = capsys.readouterr().out
    assert opener.starts == [] and lines_with("채움 시작", out) == [] and lines_with("채움 끝", out) == [], out


# ---------------------------------------------------------------- 연 뒤 파일이 바뀌면 (끝 검토 I-6)

FILE_CHANGED = "파일이 바뀌어 보관을 비움"
FILE_UNCHECKED = f"{native_cache_filler.LOG_PREFIX} 파일이 바뀌었는지 확인하지 못했습니다(보관은 그대로) — clip.mp4"


class Changed:
    """changed 자리 — result(None = 그대로, 글 = 바뀐 것)를 돌려주고 부른 수를 셈. error면 그 예외(확인하지 못함)."""

    def __init__(self):
        self.result = None
        self.error = None
        self.calls = 0

    def __call__(self):
        self.calls += 1
        if self.error is not None:
            raise self.error
        return self.result


def wake_turns(store, turns=2):
    """보관의 wake를 기다리는 감시 고리를 turns바퀴 깨움(깨운 wake를 고리가 지울 때까지 — 시간 단언 없음)."""
    for _ in range(turns):
        store.wake.set()
        assert wait_for(lambda: not store.wake.is_set())


def test_open_refused_with_reason_fails_without_traceback_and_puts_nothing(fillers, capsys):
    """세션 공장이 FillFailure(연 뒤 파일이 바뀌어 열지 않음 — mac_native_source._FillSessions)를 올리면 한 장도 넣지 않고 실패 —
    기록은 사유 한 줄(예상된 실패라 트레이스백 없음). 깨지는 변경: 사유 있는 거절을 '예상 못 한 오류'로 찍음 / 거절을 삼킴."""
    store = RecordingStore(position=0)
    opener = Opener(error=native_cache_filler.FillFailure("연 뒤 파일이 바뀌어 채움 리더를 열지 않습니다 (크기 1.0MB → 2.0MB)"))
    filler = fillers(store, opener, FakeClock())
    filler.start()
    wait_failed(filler)
    assert store.order == [] and len(store) == 0
    assert filler.failure == "연 뒤 파일이 바뀌어 채움 리더를 열지 않습니다 (크기 1.0MB → 2.0MB)"
    err = capsys.readouterr().err
    assert err.count(HEADLINE + "연 뒤 파일이 바뀌어 채움 리더를 열지 않습니다 (크기 1.0MB → 2.0MB)") == 1, err
    assert "Traceback" not in err


def test_file_changed_while_holding_clears_and_guards_once(fillers, monkeypatch, capsys):
    """다 채워 쥐는 동안의 감시(HOLD_CHECK_S마다)가 연 뒤 파일이 바뀐 것을 보면 보관을 비우고 안전장치로 멈춤(재생 리더의 put도 거절 —
    그 뒤 읽기는 리더 길), 기록 한 줄(비운 뒤에는 다시 보지 않아 되풀이 없음), 다시 채우지 않음. 그대로인 동안은 아무 일 없음.
    깨지는 변경: 쥐는 동안 파일을 보지 않음(다 찬 보관이 다시 렌더링된 파일의 옛 그림을 알림 없이 계속 내줌)."""
    monkeypatch.setattr(native_cache_filler, "HOLD_CHECK_S", 0.01)
    changed = Changed()
    store, opener = RecordingStore(position=0), Opener()
    filler = fillers(store, opener, FakeClock(), changed=changed)
    filler.start()
    assert wait_for(lambda: filler.state == "full")
    assert wait_for(lambda: changed.calls >= 3)
    assert len(store) == COUNT and not store.guard_stopped
    changed.result = "크기 1.0MB → 2.0MB"
    assert wait_for(lambda: len(store) == 0 and store.guard_stopped and filler.state == "guarded")
    assert store.put(5, FakeFrame(5)) is False
    wake_turns(store)
    calls = changed.calls
    wake_turns(store, 3)
    assert changed.calls == calls  # 빈 보관은 볼 것이 없음
    assert opener.starts == [0]
    lines = lines_with(FILE_CHANGED, capsys.readouterr().out)
    assert lines == [f"{native_cache_filler.LOG_PREFIX} 파일이 바뀌어 보관을 비움(크기 1.0MB → 2.0MB) — clip.mp4"], lines


def test_file_check_failure_keeps_store_and_logs_once(fillers, monkeypatch, capsys):
    """확인하지 못함(stat 실패 — 저장소 끊김)은 '바뀜'이 아님: 보관은 그대로·guard 없음·상태 full, stderr에 한 번만(여러 바퀴 실패해도).
    그 뒤 확인이 되고 바뀌었으면 비움. 깨지는 변경: 확인 실패를 바뀐 것으로 봄 / 삼킴 / 바퀴마다 기록."""
    monkeypatch.setattr(native_cache_filler, "HOLD_CHECK_S", 0.01)
    changed = Changed()
    changed.error = OSError("시험: 저장소가 응답하지 않음")
    store = RecordingStore(position=0)
    filler = fillers(store, Opener(), FakeClock(), changed=changed)
    filler.start()
    assert wait_for(lambda: filler.state == "full")
    assert wait_for(lambda: changed.calls >= 5)
    assert len(store) == COUNT and not store.guard_stopped and filler.state == "full"
    err = capsys.readouterr().err
    assert err.count(FILE_UNCHECKED) == 1, err
    assert "OSError: 시험: 저장소가 응답하지 않음" in err and HEADLINE not in err
    changed.error, changed.result = None, "고친 때 12-05 10:00:00 → 12-05 10:05:00"
    assert wait_for(lambda: len(store) == 0 and store.guard_stopped)
    assert FILE_UNCHECKED not in capsys.readouterr().err


class SteppedMonotonic:
    """native_cache_filler의 time 자리 — monotonic()은 시험이 now를 옮길 때만 감(진짜 시계를 읽지 않음). 채움 스레드가 읽는 시각을
    시험이 정해, '확인 간격이 지났는가'가 기계의 시계 단위·속도에 기대지 않게."""

    def __init__(self, now=1000.0):
        self.now = now

    def monotonic(self):
        return self.now


def test_file_change_seen_while_filling_stops_the_fill(fillers, monkeypatch):
    """채우는 도중에도 같은 간격으로 봄 — 31장째(30번)를 넣은 뒤 파일이 바뀌면 다 채울 때까지 미루지 않고 비우고 멈춤.
    깨지는 변경: 파일은 쉬는 바퀴에서만 봄(채우는 몇 초 동안 다시 쓰인 파일을 옛 애셋으로 계속 풀어 넣음).
    시계는 가짜(SteppedMonotonic — 30번을 넣는 순간에만 HOLD_CHECK_S의 1.5배만큼 감 — 간격이 지났는지의 비교가 <든 <=든 넘게): 예전에는
    HOLD_CHECK_S 0.001초 + time.sleep(0.01)로 진짜 time.monotonic이 간격을 넘기기를 바랐는데, Windows의 monotonic은 약 16ms 단위라 두
    확인이 같은 시각으로 읽혀 200장을 다 넣었음 (CI 48215807500 Windows)."""
    clock = SteppedMonotonic()
    monkeypatch.setattr(native_cache_filler, "time", clock)
    changed = Changed()
    store, opener = RecordingStore(position=0), Opener()

    def hook(n):  # 채움 스레드 안 — 넣은 바로 뒤, 다음 장을 꺼내기 전
        if n == 30:
            changed.result = "크기 1.0MB → 2.0MB"
            # 마지막 확인(0번을 넣은 뒤 — 시계가 멈춰 있어 그 뒤로는 안 봄)에서 한 간격 반: 꼭 한 간격이면 제품의 '<' 비교에 묶여 '<='로
            # 바꾸는 무해한 수정에도 깨짐(검토 M2)
            clock.now += native_cache_filler.HOLD_CHECK_S * 1.5
    store.hook = hook
    filler = fillers(store, opener, FakeClock(), changed=changed)
    filler.start()
    assert wait_for(lambda: len(store) == 0 and store.guard_stopped and filler.state == "guarded")
    assert store.order == list(range(31))
    assert opener.starts == [0]


def test_changed_is_optional(fillers):
    """changed를 넘기지 않으면 파일은 보지 않음(가짜 세션 시험·옛 부르는 쪽 그대로) — 끝까지 채움."""
    store = RecordingStore(position=0)
    filler = fillers(store, Opener(), FakeClock())
    filler.start()
    assert wait_for(lambda: filler.state == "full")
    assert filler.changed is None and len(store) == COUNT


# 캡처가 넘기는 세션 공장·'바뀌었는지' 함수 (mac_native_source — PyObjC 없이: 같은 파일인지는 애셋을 열기 전에 봄)

def stamped_file(tmp_path):
    """작은 파일과 그 '연 때의 모습' — 다시 쓰는 것은 시험이."""
    from yesoncheck import file_change

    path = tmp_path / "clip.mp4"
    path.write_bytes(b"x" * 10)
    return path, file_change.stamp(str(path))


def test_fill_session_factory_refuses_file_changed_since_open(tmp_path):
    """캡처가 연 뒤 파일이 바뀌었으면(다시 쓰임 — 크기) 채움 공장은 자기 애셋을 열지 않고 FillFailure(사유에 바뀐 것). 없어져도 같음.
    깨지는 변경: 공장이 같은 경로를 견주지 않고 새로 엶(보관에 옛 판·새 판이 섞임)."""
    from yesoncheck import mac_native_source

    path, opened = stamped_file(tmp_path)
    factory = mac_native_source._fill_session_factory(None, str(path), None, None, opened, None)
    path.write_bytes(b"y" * 20)
    with pytest.raises(native_cache_filler.FillFailure) as refused:
        factory(0)
    assert str(refused.value).startswith("연 뒤 파일이 바뀌어 채움 리더를 열지 않습니다 (크기 10바이트 → 20바이트")
    assert factory.movie is None
    path.unlink()
    with pytest.raises(native_cache_filler.FillFailure) as gone:
        factory(0)
    assert "지금은 파일이 없습니다" in str(gone.value) and factory.movie is None


def test_fill_session_factory_refuses_first_open_when_it_cannot_compare(tmp_path, monkeypatch):
    """같은 파일인지 확인하지 못하면(열 때 모습을 적어 두지 못함 / 지금 stat 실패) 첫 열기를 거절 — 확인하지 못한 채 다른 판을 섞지 않음.
    사유에 까닭이 실림."""
    from yesoncheck import file_change, mac_native_source

    path, opened = stamped_file(tmp_path)
    unstamped = mac_native_source._fill_session_factory(None, str(path), None, None, None, "열 때 파일 모습을 적어 두지 못함 — 시험")
    with pytest.raises(native_cache_filler.FillFailure) as no_stamp:
        unstamped(0)
    assert "열 때 파일 모습을 적어 두지 못함 — 시험" in str(no_stamp.value) and unstamped.movie is None

    def offline(_opened, _path):
        raise PermissionError("시험: 저장소가 응답하지 않음")
    monkeypatch.setattr(file_change, "change_since", offline)
    factory = mac_native_source._fill_session_factory(None, str(path), None, None, opened, None)
    with pytest.raises(native_cache_filler.FillFailure) as unchecked:
        factory(0)
    assert "PermissionError: 시험: 저장소가 응답하지 않음" in str(unchecked.value) and factory.movie is None


def test_change_probe_reports_change_none_or_raises(tmp_path):
    """캡처가 채움기에 넘기는 '바뀌었는지' 함수: 그대로면 None, 바뀌면 바뀐 것의 글, 열 때 모습을 적어 두지 못했으면 예외(확인하지 못함 —
    채움기가 한 번 기록하고 보관은 그대로)."""
    from yesoncheck import mac_native_source

    path, opened = stamped_file(tmp_path)
    changed = mac_native_source._change_probe(opened, None, str(path))
    assert changed() is None
    path.write_bytes(b"y" * 20)
    assert changed().startswith("크기 10바이트 → 20바이트")
    with pytest.raises(RuntimeError, match="적어 두지 못함 — 시험"):
        mac_native_source._change_probe(None, "열 때 파일 모습을 적어 두지 못함 — 시험", str(path))()
