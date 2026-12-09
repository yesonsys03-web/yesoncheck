"""4K H.264 보관 넘겨받기의 순수 부분 (yesoncheck/native_store_handover.py — 열쇠·맡김 자리)과 채움기의 '옛 채움기 기다리기'
(native_cache_filler.CacheFiller의 after) — 세 플랫폼에서 돎(Qt·PyObjC 없음). 보관은 진짜 NativeFrameStore(순수 파이썬)와 장부 REGISTRY.
진짜 캡처·플레이어의 길은 tests/test_h264_memory_keep_same_file.py(PyObjC가 있을 때).
"""
import threading
from fractions import Fraction

import pytest

import check_frozen_imports as cfi
from tests.test_native_cache_filler import TAGS, WAIT_S, FakeClock, Opener, RecordingStore, wait_for
from yesoncheck import frame_cache_budget, native_cache_filler, native_store_handover
from yesoncheck.file_change import FileStamp
from yesoncheck.native_cache_filler import CacheFiller
from yesoncheck.native_frame_store import REGISTRY, NativeFrameStore
from yesoncheck.native_store_handover import HandoverSlot, handover_key

PREFIX = native_store_handover.LOG_PREFIX
STAMP = FileStamp(size=1000, mtime_ns=123)
BASE = dict(count=96, width=3840, height=2160, frame_bytes=33_177_600, rate=Fraction(24), codec="h264")


@pytest.fixture(autouse=True)
def _fresh_registry():
    REGISTRY.reset_for_tests()
    yield
    REGISTRY.reset_for_tests()


@pytest.fixture(autouse=True)
def _fixed_memory(h264_cache_auto, monkeypatch):
    """장부의 한도(물리 RAM × 비율 — conftest의 끔 고정을 풀어 기본 20%)가 이 기계에 흔들리지 않게."""
    monkeypatch.setattr(frame_cache_budget, "memory_snapshot", lambda: (128 << 30, 100 << 30))


def key(path="/v/a.mp4", stamp=STAMP, **changes):
    return handover_key(path, stamp, **{**BASE, **changes})


def live_store(name="a.mp4", frames=3, dispose=None):
    """장부에 올린 보관에 프레임 frames장(번호 0..) — 프레임은 아무 객체."""
    store = NativeFrameStore(1, 96, name, dispose=dispose)
    REGISTRY.register(store)
    for n in range(frames):
        assert store.put(n, object())
    return store


# ---------------------------------------------------------------- 열쇠

def test_key_equal_for_same_inputs_and_normalised_path():
    """같은 값이면 같은 열쇠 — 경로는 normpath(겹친 구분자·'.')를 거침. 번호 속도는 Fraction으로(정수 24와 Fraction(24)가 같음)."""
    assert key() == key()
    assert key("/v//./a.mp4") == key("/v/a.mp4")
    assert key(rate=24) == key(rate=Fraction(24))
    assert hash(key()) == hash(key())


@pytest.mark.parametrize("change", [
    {"path": "/v/b.mp4"}, {"stamp": FileStamp(size=1001, mtime_ns=123)}, {"stamp": FileStamp(size=1000, mtime_ns=124)},
    {"count": 95}, {"width": 1920}, {"height": 1080}, {"frame_bytes": 33_177_601}, {"rate": Fraction(24000, 1001)}, {"codec": "prores"},
])
def test_key_differs_when_any_part_differs(change):
    """하나라도 다르면 다른 열쇠 — 크기·고친 때(다시 렌더링), 경로, 프레임 모양, 번호 속도, 코덱."""
    assert key(**change) != key()


def test_key_is_none_without_stamp():
    """연 때 모습을 적어 두지 못한 캡처(stamp None)는 열쇠가 없음 — 넘기지도 받지도 않음."""
    assert key(stamp=None) is None


def test_optional_key_only_from_captures_that_know_it():
    class Knows:
        def memory_handover_key(self):
            return "k"

    assert native_store_handover.optional_key(Knows()) == "k"
    assert native_store_handover.optional_key(object()) is None
    assert native_store_handover.optional_key(None) is None


# ---------------------------------------------------------------- 맡김 자리

def test_park_then_take_keeps_registration_and_removes_entry():
    """맡긴 동안에도 장부에 하나(몫 셈에 듦), 같은 열쇠로 꺼내면 그 보관(다시 올리지 않음 — 장부 그대로 하나)·자리에서 빠짐, 다시 꺼내면 없음."""
    slot = HandoverSlot()
    store = live_store()
    previous = threading.Thread(target=lambda: None)
    ticket = slot.park(key(), store, previous)
    assert REGISTRY.live() == 1 and not store.closed and len(slot.parked()) == 1
    assert slot.take(key("/v/b.mp4")) is None and len(slot.parked()) == 1
    entry = slot.take(key())
    assert entry.store is store and entry.previous is previous and entry.ticket is ticket
    assert slot.parked() == [] and slot.take(key()) is None
    assert REGISTRY.live() == 1 and len(REGISTRY._stores) == 1 and not store.closed


def test_take_with_none_key_and_park_without_key():
    slot = HandoverSlot()
    assert slot.take(None) is None
    with pytest.raises(ValueError):
        slot.park(None, live_store())


def test_discard_closes_only_its_own_unclaimed_entry(capsys):
    """open_file 둘이 한 Qt 차례에 맡김(A·B): 첫 표의 discard는 첫 맡김만 닫고(기록 한 줄 — 장수·GB·파일), 둘째는 그대로 넘겨받을 수 있음.
    이미 꺼낸 표의 discard는 아무것도 안 함(False)."""
    slot = HandoverSlot()
    a, b = live_store("a.mp4", 3), live_store("b.mp4", 2)
    ticket_a = slot.park(key("/v/a.mp4"), a)
    ticket_b = slot.park(key("/v/b.mp4"), b)
    assert REGISTRY.live() == 2
    assert slot.discard(ticket_a) is True
    assert a.closed and len(a) == 0 and not b.closed and REGISTRY.live() == 1
    assert f"{PREFIX} 맡긴 보관을 닫음 (넘겨받은 캡처 없음): 3장 0.0GB — a.mp4" in capsys.readouterr().out
    assert slot.take(key("/v/b.mp4")).store is b
    assert slot.discard(ticket_b) is False and not b.closed
    assert slot.discard(ticket_a) is False


def test_discarded_frames_go_to_the_store_dispose():
    """닫을 때 쥔 프레임은 보관의 놓기(dispose — 캡처는 놓기 스레드)로 목록째 — 부른 쪽이 장마다 놓지 않음."""
    got = []
    store = live_store(frames=4, dispose=lambda frames: got.append(len(frames)))
    slot = HandoverSlot()
    assert slot.discard(slot.park(key(), store)) is True
    assert got == [4] and store.closed


def test_two_entries_with_same_key_go_to_two_takers():
    """같은 파일을 A·B 둘 다 다시 엶 — 같은 열쇠의 맡김 둘은 먼저 맡긴 것부터 하나씩(한 보관을 둘이 쥐지 않음)."""
    slot = HandoverSlot()
    first, second = live_store("x.mp4"), live_store("x.mp4")
    slot.park(key(), first)
    slot.park(key(), second)
    assert slot.take(key()).store is first and slot.take(key()).store is second and slot.take(key()) is None


def test_close_all_closes_every_entry_and_reports(capsys):
    slot = HandoverSlot()
    a, b = live_store("a.mp4"), live_store("b.mp4")
    slot.park(key("/v/a.mp4"), a)
    slot.park(key("/v/b.mp4"), b)
    assert slot.close_all(native_store_handover.WHY_WINDOW_CLOSED) == 2
    assert a.closed and b.closed and slot.parked() == [] and REGISTRY.live() == 0
    out = capsys.readouterr().out
    assert out.count(f"{PREFIX} 맡긴 보관을 닫음 (창을 닫음)") == 2
    assert slot.close_all("다시") == 0


def test_close_all_closes_the_rest_when_one_fails(capsys):
    """하나를 닫다 예외면 나머지도 닫은 뒤 첫 예외를 올림 — 조용히 삼키지 않고 맡김을 남기지 않음."""
    slot = HandoverSlot()
    bad, good = live_store("bad.mp4"), live_store("good.mp4")
    bad.close = lambda: (_ for _ in ()).throw(RuntimeError("닫기 실패"))
    slot.park(key("/v/bad.mp4"), bad)
    slot.park(key("/v/good.mp4"), good)
    with pytest.raises(RuntimeError, match="닫기 실패"):
        slot.close_all("시험")
    assert good.closed and slot.parked() == []


def test_take_skips_a_store_closed_while_parked():
    slot = HandoverSlot()
    store = live_store()
    slot.park(key(), store)
    store.close()
    assert slot.take(key()) is None and slot.parked() == []


def test_take_closes_a_store_the_guard_stopped_while_parked(capsys):
    """맡긴 뒤 옛 채움기의 마지막 감시가 안전장치를 세울 수 있음 — 꺼낼 때 안전장치로 멈춘 보관은 넘기지 않고 닫음(기록 한 줄, 장부에서
    빠짐) → 넘겨받는 캡처는 새 보관을 만듦(README '남은 메모리로 멈춘 파일은 새로 채움'이 참). (고침 1차 — 넷째)"""
    slot = HandoverSlot()
    store = live_store(frames=2)
    slot.park(key(), store)
    store.stop_by_guard()
    assert slot.take(key()) is None
    assert store.closed and slot.parked() == [] and REGISTRY.live() == 0
    assert f"{PREFIX} 맡긴 보관을 닫음 (안전장치로 멈춘 보관이라 넘겨받지 않음): 2장" in capsys.readouterr().out


def test_close_still_closes_when_the_log_line_fails(monkeypatch):
    """닫기 기록 줄을 쓰다 예외(닫힌 stdout — atexit 등)여도 보관은 닫힘, 예외는 그대로 올라옴(조용히 삼키지 않음). (고침 1차 — 셋째)"""
    slot = HandoverSlot()
    store = live_store(frames=2)
    ticket = slot.park(key(), store)

    def broken_print(*args, **kwargs):
        raise ValueError("I/O operation on closed file.")

    monkeypatch.setattr(native_store_handover, "print", broken_print, raising=False)
    with pytest.raises(ValueError, match="closed file"):
        slot.discard(ticket)
    assert store.closed and REGISTRY.live() == 0 and slot.parked() == []


def test_release_failure_after_park_still_schedules_the_close(qapp):
    """(플레이어 — open_file의 옛 캡처 놓기) 맡긴 뒤 old.release()가 예외여도 맡김을 닫는 일은 다음 Qt 차례에 예약됨 — 예외는 지금처럼
    그대로 올라오고(open_file을 부른 쪽), 다음 차례에 보관이 닫힘(장부에서 빠짐·자리 빔). (고침 1차 — 첫째)"""
    from yesoncheck.player_h264_cache import PlayerH264CacheMixin

    store = live_store(frames=3)

    class Old:
        def park_memory_cache(self, successor):
            return native_store_handover.SLOT.park(key(), store)

        def release(self):
            raise RuntimeError("release 실패")

    class Player(PlayerH264CacheMixin):
        pass

    try:
        with pytest.raises(RuntimeError, match="release 실패"):
            Player()._h264_cache_release_replaced(Old(), object())
        assert not store.closed and len(native_store_handover.SLOT.parked()) == 1
        for _ in range(5):
            qapp.processEvents()
        assert store.closed and native_store_handover.SLOT.parked() == [] and REGISTRY.live() == 0
    finally:
        native_store_handover.SLOT.close_all("시험 끝")


def test_close_memory_cache_closes_the_store_even_when_filler_stop_fails():
    """보관의 끝 길(mac_native_source._close_memory_cache — stop_memory_cache·GC, 그리고 park_memory_cache의 예외 길)은 채움기 stop이 예외여도
    보관을 닫음(장부에서 빠짐 — wired 메모리를 쥔 채 남기지 않음), 예외는 그대로 올라옴. 진짜 캡처의 맡기기 길은
    tests/test_h264_memory_keep_same_file.py의 test_park_closes_the_store_when_filler_stop_fails."""
    from yesoncheck import mac_native_source

    store = live_store(frames=3)

    class BrokenFiller:
        def stop(self):
            raise RuntimeError("채움기를 멈추지 못함")

    with pytest.raises(RuntimeError, match="채움기를 멈추지 못함"):
        mac_native_source._close_memory_cache(BrokenFiller(), store)
    assert store.closed and len(store) == 0 and REGISTRY.live() == 0


LEFT_BEHIND = {}  # 아래 두 시험의 짝 — 앞 시험이 남긴 보관


def test_conftest_closes_parked_store_left_by_a_test_1_leave_one():
    """(conftest 보험의 앞 절반 — 바로 다음 시험과 짝) 맡김을 닫지 않은 채 끝냄. tests/conftest.py의 autouse가 시험 끝에 맡김 자리를
    비워야 다음 시험이 이것을 '이어받음'으로 받지 않음."""
    store = live_store("left.mp4")
    native_store_handover.SLOT.park(key("/v/left.mp4"), store)
    LEFT_BEHIND["store"] = store


def test_conftest_closes_parked_store_left_by_a_test_2_it_is_gone():
    """(뒤 절반) 앞 시험이 남긴 맡김이 자리에 없고 그 보관은 닫혔음. 이 시험만 따로 돌리면 앞 절반이 없어 자리가 비었는지만 봄."""
    assert native_store_handover.SLOT.parked() == []
    store = LEFT_BEHIND.pop("store", None)
    assert store is None or store.closed


def test_module_is_in_source_imports():
    """새 모듈이 소스 import 모음에 있어(mac_native_source·player_h264_cache가 부름) 빌드 앱에 빠지면 대조에서 잡힘."""
    assert "yesoncheck.native_store_handover" in cfi.source_imports()


# ---------------------------------------------------------------- 채움기: 옛 채움기 기다리기 (after)

@pytest.fixture
def fillers():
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


def blocker():
    """끝나지 않고 기다리는 '옛 채움기 스레드' — 돌려준 Event를 세우면 끝남."""
    done = threading.Event()
    thread = threading.Thread(target=done.wait, args=(WAIT_S,), name="native-vt-fill-old", daemon=True)
    thread.start()
    return thread, done


def test_filler_waits_for_previous_thread_before_touching_store(fillers):
    """after의 스레드가 살아 있는 동안은 쉬는 때여도 세션을 열지도 넣지도 않음 — 끝나면 채움. 깨지는 변경: 기다리지 않음(채움기 둘)."""
    store, opener, clock = RecordingStore(), Opener(), FakeClock()
    previous, done = blocker()
    filler = fillers(store, opener, clock, after=previous)
    filler.start()
    assert not wait_for(lambda: opener.starts or store.order, 0.3)
    assert filler.state == "waiting" and clock.calls == 0  # 쉬는 때도 아직 보지 않음
    done.set()
    assert wait_for(lambda: filler.state == "full")
    assert store.order == list(range(200))


def test_filler_fills_only_missing_frames_of_a_taken_over_store(fillers):
    """넘겨받은 보관(이미 쥔 번호가 있음) — 채움기는 빈 곳만 채움(fill_count = 모자란 장수), 쥔 번호의 프레임은 같은 객체 그대로."""
    store, opener, clock = RecordingStore(), Opener(), FakeClock()
    kept = {n: object() for n in list(range(0, 50)) + list(range(120, 140))}
    for n, frame in kept.items():
        assert NativeFrameStore.put(store, n, frame)  # 기록하지 않는 넣기 (옛 캡처가 넣은 것)
    filler = fillers(store, opener, clock, after=None)
    filler.start()
    assert wait_for(lambda: filler.state == "full")
    assert filler.fill_count == 200 - len(kept)
    assert sorted(store.order) == sorted(set(range(200)) - set(kept))
    assert all(store.get(n) is frame for n, frame in kept.items())


def test_filler_fails_when_previous_never_ends(fillers, monkeypatch, capsys):
    """옛 채움기가 한도 안에 끝나지 않으면 실패(기록 한 번 — 사유) — 채우지 않고 보관은 그대로."""
    monkeypatch.setattr(native_cache_filler, "FILL_TIMEOUT_S", 0.2)
    store, opener, clock = RecordingStore(), Opener(), FakeClock()
    previous, done = blocker()
    try:
        filler = fillers(store, opener, clock, after=previous)
        filler.start()
        assert wait_for(lambda: filler.state == "failed")
        assert "옛 채움기(native-vt-fill-old)가 0.2초 안에 끝나지 않아 채우지 않습니다" in filler.failure
        assert opener.starts == [] and store.order == [] and not store.closed
        assert f"{native_cache_filler.LOG_PREFIX} 채우기를 멈췄습니다 — clip.mp4: 원인 넘겨받은 보관의 옛 채움기" in capsys.readouterr().err
    finally:
        done.set()


def test_filler_stopped_while_waiting_ends_quietly(fillers, capsys):
    """기다리는 동안 stop이면 실패가 아니라 조용히 끝(stopped) — 기록 없음."""
    store, opener, clock = RecordingStore(), Opener(), FakeClock()
    previous, done = blocker()
    try:
        filler = fillers(store, opener, clock, after=previous)
        filler.start()
        assert wait_for(lambda: filler.thread.is_alive())
        filler.stop()
        filler.thread.join(WAIT_S)
        assert not filler.thread.is_alive() and filler.state == "stopped" and filler.failure is None
        assert "채우기를 멈췄습니다" not in capsys.readouterr().err
    finally:
        done.set()


def test_filler_after_a_thread_that_never_started_does_not_wait(fillers):
    """옛 채움기가 스레드를 띄우지 못했으면(ident None) 기다릴 것이 없음."""
    store, opener, clock = RecordingStore(), Opener(), FakeClock()
    filler = fillers(store, opener, clock, after=threading.Thread(target=lambda: None))
    filler.start()
    assert wait_for(lambda: filler.state == "full")
