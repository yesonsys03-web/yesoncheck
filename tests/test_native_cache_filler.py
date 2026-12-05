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
    """10번 차례에 11번 — 넣지 않고 보관을 비우고 실패: 기록 한 줄, 상태 failed, 그 뒤 쉬어도 다시 열지 않음(스레드가 끝남).
    깨지는 변경: 번호를 확인하지 않음 / 실패 뒤 다시 채움."""
    store = RecordingStore(position=0)
    opener = Opener(override={10: (TAGS.frame, FakeFrame(11))})
    filler = fillers(store, opener, FakeClock())
    filler.start()
    filler.thread.join(WAIT_S)
    assert not filler.thread.is_alive()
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
    filler.thread.join(WAIT_S)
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
    filler.thread.join(WAIT_S)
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
    filler.thread.join(WAIT_S)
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
    filler.thread.join(WAIT_S)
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
