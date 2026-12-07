"""native_frame_store 시험 — 보관(번호 → 네이티브 프레임, 손잡이째)과 프로세스 몫 장부. 세 플랫폼에서 돈다(가짜 프레임·바꿔 끼운 설정).

시간에 기대지 않는다: 스레드 안전은 잠금 상태·이벤트로 단언."""

import gc
import weakref

import numpy as np
import pytest

from yesoncheck import frame_cache_budget, mac_h264_cache, native_frame_store
from yesoncheck.frame_handles import NativeHandle, wrap_native
from yesoncheck.h264_cache_rules import window_for
from yesoncheck.native_frame_store import REGISTRY, NativeFrameStore

MB = 1 << 20
GIB = 1 << 30
RAM = 128 * GIB
COUNT = 540


class Tracker:
    """keepalive 대역 — 죽을 때 on_del을 부른다(없으면 아무 일 없음)."""

    def __init__(self, on_del=None):
        self.on_del = on_del

    def __del__(self):
        if self.on_del is not None:
            self.on_del()


def make_frame(n, keepalive=None):
    handle = NativeHandle(iosurface=1, width=4, height=2, index=n, keepalive=keepalive or Tracker())
    return wrap_native(np.zeros((2, 16), np.uint8), handle)


@pytest.fixture(autouse=True)
def fixed_memory(monkeypatch):
    monkeypatch.setattr(frame_cache_budget, "memory_snapshot", lambda: (RAM, 100 * GIB))


def set_cap(monkeypatch, cap, stores=1):
    """장부의 한도를 '보관마다 cap장(1MB 프레임)'이 되게 — 약간의 여유(MB의 절반)로 내림 오차를 피함."""
    limit = (cap * stores * MB) + MB // 2
    monkeypatch.setattr(mac_h264_cache, "effective", lambda env=None: (limit * 100 / RAM, "시험"))


def new_store(cap=None, pos=0, count=COUNT, frame_bytes=MB):
    store = NativeFrameStore(frame_bytes, count, "시험")
    store.note_position(pos)
    if cap is not None:
        store.set_share(cap * frame_bytes + frame_bytes // 2)
    return store


def fill(store, indices):
    for n in indices:
        assert store.put(n, make_frame(n)), n


def test_put_get_same_object_and_window_gate():
    store = new_store(cap=100, pos=300)  # 창 225..325
    assert store.window == window_for(300, COUNT, 100)
    frame = make_frame(300)
    assert store.put(300, frame) is True
    assert store.get(300) is frame and store.has(300) and len(store) == 1
    assert store.put(224, make_frame(224)) is False and store.put(325, make_frame(325)) is False
    assert store.get(224) is None and not store.has(325)
    assert store.put(300, make_frame(300)) is False and store.get(300) is frame  # 이미 있음
    assert store.held_bytes() == MB and store.indices() == [300]


def test_capacity_never_exceeded():
    store = new_store(cap=5, pos=10, count=20)
    accepted = [n for n in range(20) if store.put(n, make_frame(n))]
    assert len(store) == store.capacity == 5 and accepted == store.indices()
    assert all(store.window.start <= n < store.window.end for n in accepted)


def test_put_after_close_is_refused():
    store = new_store(cap=10, pos=5, count=20)
    store.close()
    assert store.closed and store.put(5, make_frame(5)) is False and len(store) == 0
    store.close()  # 여러 번 불러도 됨


def test_close_drops_all_handles():
    refs = []
    store = new_store(cap=10, pos=5, count=20)
    for n in range(5):
        keep = Tracker()
        refs.append(weakref.ref(keep))
        store.put(n, make_frame(n, keep))
        del keep
    assert all(r() is not None for r in refs)
    store.close()
    assert all(r() is None for r in refs)


def test_handles_released_outside_store_lock():
    store = new_store(cap=100, pos=300)
    seen = []
    store_ref = []
    for n in range(280, 320):
        store.put(n, make_frame(n, Tracker(lambda: seen.append(store_ref[0]._lock.locked()))))
    store_ref.append(store)
    store.set_share(10 * MB + MB // 2)  # 줄여서 창 밖을 놓음
    assert len(seen) > 0
    store.release_farthest(2)
    store.rewindow_if_needed()
    store.clear()
    store.close()
    assert len(seen) == 40 and not any(seen)


def test_set_share_shrink_evicts_outside_new_window_far_first():
    store = new_store(cap=100, pos=300)
    assert store.window == (225, 325)
    fill(store, range(225, 325))
    dropped = store.set_share(50 * MB + MB // 2)
    assert dropped == 50 and store.capacity == 50
    new_window = window_for(300, COUNT, 50)
    assert store.window == new_window
    assert store.indices() == list(range(new_window.start, new_window.end))


def test_set_share_on_closed_store_is_noop():
    store = new_store(cap=10, pos=5, count=20)
    store.close()
    store.wake.clear()
    assert store.set_share(50 * MB) == 0
    assert store.share == 10 * MB + MB // 2 and store.capacity == 10 and not store.wake.is_set()


def test_set_share_grow_sets_wake():
    store = new_store(cap=50, pos=300)
    store.wake.clear()
    assert store.set_share(100 * MB + MB // 2) == 0
    assert store.capacity == 100 and store.wake.is_set()


def test_rewindow_drops_outside():
    store = new_store(cap=100, pos=300)
    fill(store, range(225, 325))
    assert store.rewindow_if_needed() is False  # 뒤쪽 여유가 충분
    store.note_position(240)  # 뒤쪽 여유 15 < 25
    store.wake.clear()
    assert store.rewindow_if_needed() is True
    assert store.window == window_for(240, COUNT, 100)
    assert store.indices() == list(range(225, 265)) and store.wake.is_set()


def test_release_farthest_order():
    store = new_store(cap=200, pos=100, count=200)
    fill(store, [10, 90, 110, 130])
    assert store.release_farthest(2) == 2
    assert store.indices() == [90, 110]  # 130(앞쪽 3배 → 90)과 10(뒤쪽 90)이 빠짐
    assert store.release_farthest(10) == 2 and len(store) == 0


def test_guard_flag_and_rearm_set_wake():
    store = new_store(cap=10, pos=5, count=20)
    assert store.guard_stopped is False
    store.wake.clear()
    store.stop_by_guard()
    assert store.guard_stopped is True and store.wake.is_set()
    store.wake.clear()
    store.rearm()
    assert store.guard_stopped is False and store.wake.is_set()


def test_store_threads_safe_basic():
    """여러 스레드가 put·get·release_farthest·set_share를 섞어 불러도 장수가 몫을 넘지 않고 예외가 없다."""
    import threading

    store = new_store(cap=50, pos=100, count=200)
    errors = []

    def worker(offset):
        try:
            for i in range(300):
                n = (offset + i) % 200
                store.put(n, make_frame(n))
                store.get(n)
                store.note_position(n)
                store.rewindow_if_needed()
                if i % 7 == 0:
                    store.release_farthest(2)
                if i % 11 == 0:
                    store.set_share((20 + i % 40) * MB + MB // 2)
                with store._lock:  # 장수와 몫을 한 잠금 안에서 함께 읽음(따로 읽으면 사이에 몫이 줄 수 있음)
                    assert len(store._frames) <= store._capacity
        except BaseException as exc:  # noqa: BLE001 - 시험: 어떤 예외든 모아 보임
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(k * 37,)) for k in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []


def test_registry_divides_limit_by_live_stores(monkeypatch):
    set_cap(monkeypatch, 100)
    a = new_store(pos=300)
    REGISTRY.register(a)
    assert REGISTRY.live() == 1 and a.capacity == 100  # 하나면 한도 전체
    b = new_store(pos=300)
    REGISTRY.register(b)
    assert REGISTRY.live() == 2 and a.capacity == 50 and b.capacity == 50  # 둘이면 반


def test_registry_reshares_when_a_store_closes(monkeypatch):
    set_cap(monkeypatch, 100)
    a, b = new_store(pos=300), new_store(pos=300)
    REGISTRY.register(a)
    REGISTRY.register(b)
    assert a.capacity == b.capacity == 50
    a.wake.clear()
    b.close()
    assert REGISTRY.live() == 1 and a.capacity == 100 and a.wake.is_set()


def test_registry_forgets_garbage_collected_store(monkeypatch):
    set_cap(monkeypatch, 100)
    a = new_store(pos=300)
    REGISTRY.register(a)
    ghost = new_store(pos=300)
    REGISTRY.register(ghost)
    assert REGISTRY.live() == 2 and a.capacity == 50
    del ghost
    gc.collect()
    REGISTRY.refresh()
    assert REGISTRY.live() == 1 and a.capacity == 100


def test_refresh_follows_menu_percent(h264_cache_auto):
    gib = GIB
    mac_h264_cache.set_preferred(20, mac_h264_cache.SOURCE_PREFS)  # 한도 25.6GiB → 1GiB 프레임 25장
    store = new_store(pos=50, count=100, frame_bytes=gib)
    REGISTRY.register(store)
    assert store.capacity == 25
    fill(store, range(store.window.start, store.window.end))
    mac_h264_cache.set_preferred(10, mac_h264_cache.SOURCE_PREFS)
    REGISTRY.refresh()
    assert store.capacity == 12
    new_window = window_for(50, 100, 12)
    assert store.indices() == list(range(new_window.start, new_window.end))


def test_off_means_zero_share(monkeypatch):
    monkeypatch.setattr(mac_h264_cache, "effective", lambda env=None: (0, "시험"))
    store = new_store(pos=5, count=20)
    REGISTRY.register(store)
    assert store.share == 0 and store.capacity == 0 and store.put(5, make_frame(5)) is False


def test_module_has_no_qt_or_native_imports():
    source = open(native_frame_store.__file__, encoding="utf-8").read()
    for name in ("PyQt5", "objc", "mac_native_source", "AVFoundation"):
        assert f"import {name}" not in source and f"from {name}" not in source and f"yesoncheck.{name}" not in source


def test_put_refused_while_guard_stopped_and_accepted_after_rearm():
    """(Task 7) 안전장치로 멈춘 보관은 put을 거절(False·넣지 않음) — 채움기와 재생 리더 모두. 이미 쥔 프레임은 그대로 get. rearm 뒤엔 다시 받음."""
    store = new_store(cap=10, pos=0, count=20)
    held = make_frame(1)
    assert store.put(1, held)
    store.stop_by_guard()
    assert store.put(2, make_frame(2)) is False
    assert not store.has(2) and len(store) == 1
    assert store.get(1) is held
    store.rearm()
    assert store.put(2, make_frame(2)) is True
    assert store.indices() == [1, 2]


# --- 끝 검토 I-3: 보관 끝을 한 잠금으로 훑음 ---

class CountingLock:
    """보관의 잠금을 감싸 잡은 횟수를 셈."""

    def __init__(self, lock):
        self.lock = lock
        self.entered = 0

    def __enter__(self):
        self.entered += 1
        return self.lock.__enter__()

    def __exit__(self, *exc):
        return self.lock.__exit__(*exc)


def test_frontier_is_first_missing_after_n_in_one_lock():
    """frontier(n) = n 다음으로 보관에 없는 첫 번호(파일 끝에서 멈춤) — 이어진 구간이 길어도 잠금은 한 번(read마다 has를 장수만큼 부르던
    것을 대신함). 깨지는 변경: 한 장씩 has로 훑음(보관 2,000장이면 read마다 잠금 2,000번)."""
    store = new_store(cap=200, pos=100, count=200)
    fill(store, list(range(10, 50)) + [60])
    assert store.frontier(20) == 50 and store.frontier(49) == 50
    assert store.frontier(5) == 6 and store.frontier(59) == 61 and store.frontier(60) == 61
    fill(store, [n for n in range(200) if not store.has(n)])
    counting = CountingLock(store._lock)
    store._lock = counting
    assert store.frontier(0) == 200 and store.frontier(199) == 200
    assert counting.entered == 2


# --- 끝 검토 I-4: 창이 재생을 따라감 ---

def test_note_position_wakes_only_when_a_new_window_is_needed():
    """위치가 새 창이 필요한 자리(창 밖·뒤쪽 여유가 창의 1/4 아래)로 가면 note_position이 wake를 세움 — 다 채우고 쥐고 있는 채움기가
    HOLD_CHECK_S(3초)를 다 기다리지 않게. 창 안의 평범한 이동·닫힌 보관은 깨우지 않음. 깨지는 변경: note_position이 위치만 적음."""
    store = new_store(cap=100, pos=300)  # 창 225..325
    store.wake.clear()
    store.note_position(301)
    assert not store.wake.is_set()
    store.note_position(240)  # 뒤쪽 여유 15 < 25
    assert store.wake.is_set() and store.position == 240
    store.wake.clear()
    store.note_position(400)  # 창 밖
    assert store.wake.is_set()
    store.close()
    store.wake.clear()
    store.note_position(10)
    assert not store.wake.is_set()


def test_rewindow_follows_position_while_guard_stopped_but_put_stays_refused():
    """안전장치로 멈춘 보관도 창은 위치를 따라감(창 밖을 놓음) — put은 여전히 거절(rearm까지)."""
    store = new_store(cap=100, pos=300)
    fill(store, range(225, 325))
    store.stop_by_guard()
    store.note_position(330)
    assert store.rewindow_if_needed() is True
    assert store.window == window_for(330, COUNT, 100)
    assert store.indices() == list(range(255, 325))
    assert store.put(330, make_frame(330)) is False


def test_window_follows_playback_when_reads_rewindow():
    """몫 96장인 보관에 0..299를 재생처럼 — 캡처의 이어 읽기와 같은 차례(put → note_position → rewindow_if_needed → 창이 바뀌었으면 그
    프레임을 다시 put): 창이 재생을 따라가 방금 지난 프레임이 보관에 있고(뒤쪽 3/4) 먼 뒤는 놓임, 장수는 몫을 넘지 않음.
    (read가 창을 다시 잡지 않던 때는 창이 (0, 96)에 머물러 96번부터 모두 거절됐음.)"""
    store = new_store(cap=96, pos=0)
    assert store.window == (0, 96)
    for n in range(300):
        frame = make_frame(n)
        store.put(n, frame)
        store.note_position(n)
        if store.rewindow_if_needed():
            store.put(n, frame)
        assert len(store) <= 96
    assert store.window == (216, 312)
    assert store.indices() == list(range(216, 300))


# --- 측정 뒤 F1: 보관에서 뺀 프레임을 부른 스레드에서 놓지 않고 dispose에 넘김 ---

class Bin:
    """dispose 자리 — 받은 목록을 쥐고 있음(그동안 프레임이 살아 있음). 받을 때 보관의 잠금이 잡혀 있었는지도 적음."""

    def __init__(self):
        self.batches = []
        self.locked = []
        self.store = None

    def __call__(self, frames):
        self.locked.append(self.store._lock.locked())
        self.batches.append(frames)

    def numbers(self):
        return sorted(frame.native.index for batch in self.batches for frame in batch)

    def empty(self):
        """쥔 것을 모두 놓음 (놓기 스레드가 하는 일)."""
        self.batches.clear()


def disposing_store(cap, pos, count=COUNT):
    """dispose가 Bin인 보관 + 번호 → keepalive의 약한 참조(프레임이 살아 있는지)."""
    held = Bin()
    store = NativeFrameStore(MB, count, "시험", dispose=held)
    held.store = store
    store.note_position(pos)
    store.set_share(cap * MB + MB // 2)
    alive = {}

    def add(numbers):
        for n in numbers:
            keep = Tracker()
            alive[n] = weakref.ref(keep)
            assert store.put(n, make_frame(n, keep)), n
    return store, held, alive, add


def living(alive):
    return sorted(n for n, ref in alive.items() if ref() is not None)


@pytest.mark.parametrize("drop", ["close", "clear", "rewindow", "shrink", "farthest"])
def test_dropped_frames_are_handed_to_dispose_not_released_in_place(drop):
    """close·clear·rewindow_if_needed·set_share(줄임)·release_farthest가 보관에서 뺀 프레임을 dispose에 목록으로 넘기고 그 자리(부른
    스레드)에서는 놓지 않음 — dispose가 쥐고 있는 동안 손잡이가 살아 있고 dispose가 놓아야 죽음. 넘길 때 보관의 잠금은 풀려 있고,
    보관의 장수·held_bytes에서는 이미 빠져 있음. 깨지는 변경: 뺀 프레임을 그 자리에서 놓음(GUI 스레드의 넘기기·종료·창 다시 잡기가
    장수만큼 걸림 — 4K 540장에서 1.1초)."""
    store, held, alive, add = disposing_store(cap=100, pos=300)  # 창 225..325
    add(range(225, 325))
    assert held.batches == [] and living(alive) == list(range(225, 325))
    if drop == "close":
        store.close()
        expected, left = list(range(225, 325)), []
    elif drop == "clear":
        store.clear()
        expected, left = list(range(225, 325)), []
    elif drop == "rewindow":
        store.note_position(240)  # 뒤쪽 여유 15 < 25 → 새 창 165..265
        assert store.rewindow_if_needed() is True
        expected, left = list(range(265, 325)), list(range(225, 265))
    elif drop == "shrink":
        assert store.set_share(50 * MB + MB // 2) == 50  # 새 창 263..313
        expected, left = list(range(225, 263)) + list(range(313, 325)), list(range(263, 313))
    else:
        assert store.release_farthest(10) == 10
        expected = sorted(native_frame_store.h264_cache_rules.farthest_first(range(225, 325), 300)[:10])
        left = sorted(set(range(225, 325)) - set(expected))
    assert store.indices() == left and store.held_bytes() == len(left) * MB
    assert held.numbers() == expected and held.locked == [False]
    assert living(alive) == list(range(225, 325))  # 넘긴 프레임도 아직 살아 있음 — 그 자리에서 놓지 않음
    held.empty()
    assert living(alive) == left


def test_dispose_is_not_called_when_nothing_was_dropped():
    """뺀 것이 없으면 dispose를 부르지 않음(몫이 늘어남·창이 그대로·빈 보관을 닫음·0장 놓기)."""
    store, held, alive, add = disposing_store(cap=50, pos=300)
    add(range(270, 280))
    assert store.set_share(100 * MB + MB // 2) == 0
    assert store.rewindow_if_needed() is False
    assert store.release_farthest(0) == 0
    empty, nothing, _alive, _add = disposing_store(cap=10, pos=5, count=20)
    empty.clear()
    empty.close()
    assert held.batches == [] and nothing.batches == []


def test_without_dispose_frames_are_released_in_place_as_before():
    """dispose를 넘기지 않으면(기본) 지금처럼 그 자리에서 놓음 — 보관 단위 시험·다른 쓰는 쪽 그대로."""
    store = new_store(cap=100, pos=300)
    refs = {}
    for n in range(225, 325):
        keep = Tracker()
        refs[n] = weakref.ref(keep)
        assert store.put(n, make_frame(n, keep))
        del keep
    assert store.release_farthest(10) == 10
    assert len(living(refs)) == 90
    store.close()
    assert living(refs) == []


def test_ranges_reports_held_runs_and_empty_when_closed():
    """ranges() — 지금 쥔 번호의 이어진 구간(h264_cache_rules.held_ranges와 같은 모양), 비었으면 [], 닫힌 보관은 []."""
    store = new_store(cap=100, pos=300)
    assert store.ranges() == []
    fill(store, [240, 241, 242, 250, 251, 299, 300])
    assert store.ranges() == [(240, 243), (250, 252), (299, 301)]
    store.release_farthest(3)  # 먼 것부터 — 240·241·242
    assert store.ranges() == [(250, 252), (299, 301)]
    store.close()
    assert store.ranges() == []
