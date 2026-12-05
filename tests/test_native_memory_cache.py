"""네이티브 캡처의 4K H.264 보관 (yesoncheck/mac_native_source.py — NativeVTCapture.start_memory_cache·stop_memory_cache·read의 보관
먼저 읽기·_pull의 넣기·release·죽음·GC의 비우기).

진짜 캡처(AVAssetReader — 번호 H.264 320×180 200장, GOP 48)로 본다. 기준 폭은 h264_cache_rules.TARGET_MIN_WIDTH를 1로 내려 이 작은 클립을
대상으로 만들고, conftest의 YESONCHECK_MAC_H264_CACHE=off 고정은 픽스처 h264_cache_auto로 풀어 비율을 mac_h264_cache.set_preferred로
정한다. 채움기(Task 6) 전이라 보관은 시험이 cap.memory_cache.put으로 직접 채우거나 리더에서 꺼낸 프레임(STORE_READER_FRAMES)으로 찬다.
정답은 늘 그린 번호. 어느 길을 탔는지는 restart_count(리더 재시작)와 객체 동일성(보관의 같은 객체)으로 — 시간 단언은 '_seek_mutex를
기다리지 않음' 하나(0.2초 안).
"""
import gc
import random
import threading
import time
import weakref

import pytest

AVFoundation = pytest.importorskip("AVFoundation", reason="PyObjC 없음 — 네이티브 캡처 시험은 Mac lock을 설치한 환경에서")

from tests import prores_clips  # noqa: E402
from tests.test_native_fast_seek import POS, caps, number_of, plain_read, seek_read, windows  # noqa: E402,F401 — 픽스처·도우미
from yesoncheck import frame_cache_budget, h264_cache_rules, mac_h264_cache, mac_native_source  # noqa: E402
from yesoncheck.frame_handles import native_surface_of  # noqa: E402
from yesoncheck.mac_native_source import NativeVTCapture  # noqa: E402
from yesoncheck.movie_pipe_source import probe_movie  # noqa: E402
from yesoncheck.native_frame_store import REGISTRY  # noqa: E402

COUNT = 200
PREFIX = mac_h264_cache.LOG_PREFIX


@pytest.fixture(scope="session")
def h264_clip(tmp_path_factory):
    path = str(tmp_path_factory.mktemp("memory_cache") / "h48.mp4")
    prores_clips.make_numbered_h264(path, count=COUNT, gop=48)
    return path


@pytest.fixture(autouse=True)
def _fresh_registry():
    """장부를 시험마다 비움 — 남은 보관이 다른 시험의 몫을 나누지 않게."""
    REGISTRY.reset_for_tests()
    yield
    REGISTRY.reset_for_tests()


@pytest.fixture
def cache_on(h264_cache_auto, monkeypatch):
    """이 320 클립을 대상으로 하고 비율 50%(이 기계에서 200장 전체가 몫에 듦)."""
    monkeypatch.setattr(h264_cache_rules, "TARGET_MIN_WIDTH", 1)
    mac_h264_cache.set_preferred(50, mac_h264_cache.SOURCE_PREFS)
    yield
    mac_h264_cache.set_preferred(mac_h264_cache.DEFAULT_PERCENT, mac_h264_cache.SOURCE_DEFAULT)


def store_cap(caps, path):
    cap = caps(path)
    cap.start_memory_cache()
    store = cap.memory_cache
    assert store is not None and store.window == h264_cache_rules.Window(0, COUNT)
    return cap, store


def read_all(cap, count):
    """이어 읽기 count번 — 프레임 목록."""
    frames = []
    for _ in range(count):
        ok, frame = cap.read()
        assert ok
        frames.append(frame)
    return frames


# ---------------------------------------------------------------- 끄면 그대로

def test_off_capture_reads_exactly_like_before(h264_clip, caps):
    """보관이 없는 캡처(설정 끔에서 start_memory_cache를 부름)와 start_memory_cache를 부르지 않은 캡처에 같은 조작열 60개(먼 이동·← 연타·
    이어 읽기·끝 자리) — 매 단계 번호·restart_count가 같음. 깨지는 변경: 보관이 없어도 read가 다른 길을 탐."""
    plain = caps(h264_clip)
    off = caps(h264_clip)
    off.start_memory_cache()
    assert off.memory_cache is None
    rng = random.Random(4)
    ops = []
    for _ in range(60):
        kind = rng.choice(["far", "back", "next", "end"])
        ops.append((kind, rng.randrange(COUNT)))
    for kind, n in ops:
        results = []
        for cap in (plain, off):
            if kind == "far":
                got = seek_read(cap, n)
            elif kind == "back":
                pos = int(cap.get(POS))
                got = seek_read(cap, max(pos - 2, 0))
            elif kind == "next":
                ok, frame = cap.read()
                got = number_of(frame) if ok else None
            else:
                assert cap.set(POS, COUNT)
                got = cap.read()
                assert got == (False, None)
                got = "end"
            results.append((got, cap.restart_count, cap.get(POS)))
        assert results[0] == results[1], (kind, n, results)


def test_start_is_noop_when_setting_off(h264_clip, caps, h264_cache_auto, monkeypatch, capsys):
    """비율 0(effective 0)이면 보관을 만들지 않고 기록도 없음."""
    monkeypatch.setattr(h264_cache_rules, "TARGET_MIN_WIDTH", 1)
    mac_h264_cache.set_preferred(0, mac_h264_cache.SOURCE_PREFS)
    try:
        cap = caps(h264_clip)
        cap.start_memory_cache()
        assert cap.memory_cache is None
        assert PREFIX not in capsys.readouterr().out
        assert REGISTRY.live() == 0
    finally:
        mac_h264_cache.set_preferred(mac_h264_cache.DEFAULT_PERCENT, mac_h264_cache.SOURCE_DEFAULT)


def test_non_target_logs_reason_once(h264_clip, caps, h264_cache_auto, capsys):
    """기준 폭(3840)보다 좁은 320 — 보관 없음, 사유 줄은 캡처마다 한 번(두 번 불러도)."""
    mac_h264_cache.set_preferred(20, mac_h264_cache.SOURCE_PREFS)
    try:
        cap = caps(h264_clip)
        cap.start_memory_cache()
        cap.start_memory_cache()
        assert cap.memory_cache is None
        lines = [line for line in capsys.readouterr().out.splitlines() if line.startswith(PREFIX)]
        assert lines == [f"{PREFIX} 쓰지 않음 — 가로 320 < 3840: h48.mp4"]
    finally:
        mac_h264_cache.set_preferred(mac_h264_cache.DEFAULT_PERCENT, mac_h264_cache.SOURCE_DEFAULT)


def test_open_log_line_whole_vs_window(h264_clip, caps, cache_on, monkeypatch, capsys):
    """열 때 기록 한 줄 — 몫이 크면 '전체 200장', 작으면 '창 n장' (n = 몫에 드는 장수). 물리 RAM을 바꿔 끼워 몫을 정함."""
    first = caps(h264_clip)
    fb = first.frame_bytes
    assert fb >= 320 * 180 * 4
    mac_h264_cache.set_preferred(10, mac_h264_cache.SOURCE_PREFS)
    big = 1000 * fb * 10  # 10% = 1000장
    monkeypatch.setattr(frame_cache_budget, "memory_snapshot", lambda: (big, big))
    first.start_memory_cache()
    out = capsys.readouterr().out
    line = [x for x in out.splitlines() if x.startswith(PREFIX)]
    assert line == [f"{PREFIX} 전체 200장 {frame_cache_budget.gb(200 * fb)} (한도 10% = {frame_cache_budget.gb(1000 * fb)}, "
                    f"몫 {frame_cache_budget.gb(1000 * fb)}) — h48.mp4"]
    first.stop_memory_cache()
    small = 50 * fb * 10  # 10% = 50장
    monkeypatch.setattr(frame_cache_budget, "memory_snapshot", lambda: (small, small))
    first.start_memory_cache()
    assert first.memory_cache.window == h264_cache_rules.Window(0, 50)
    line = [x for x in capsys.readouterr().out.splitlines() if x.startswith(PREFIX)]
    assert line == [f"{PREFIX} 창 50장 {frame_cache_budget.gb(50 * fb)} (한도 10% = {frame_cache_budget.gb(50 * fb)}, "
                    f"몫 {frame_cache_budget.gb(50 * fb)}) — h48.mp4"]


# ---------------------------------------------------------------- 보관 먼저 읽기

def test_store_hit_returns_same_object_without_decode(h264_clip, caps, cache_on):
    """0..199를 넣은 뒤 set(150) + read → 보관의 같은 객체, 리더 재시작 없음. 깨지는 변경: read가 보관을 보지 않음(링 밖이라 재시작)."""
    source = caps(h264_clip)
    frames = read_all(source, COUNT)
    cap, store = store_cap(caps, h264_clip)
    for frame in frames:
        store.put(native_surface_of(frame).index, frame)
    assert len(store) == COUNT
    before = cap.restart_count
    assert cap.set(POS, 150)
    ok, frame = cap.read()
    assert ok and frame is store.get(150) and number_of(frame) == 150
    assert cap.restart_count == before
    assert cap.get(POS) == 151


def test_store_hit_at_frame_zero_after_set_zero(h264_clip, caps, cache_on):
    """pos를 50으로 옮긴 뒤 set(0) + read → 0번 프레임·보관의 같은 객체 (번호 = 목표가 있으면 목표 — 0이어도). 깨지는 변경: 번호를
    `target or pos`로 읽음(0번 목표가 pos로 바뀜)."""
    cap, store = store_cap(caps, h264_clip)
    read_all(cap, 50)  # 리더에서 꺼낸 0..49가 보관에 (STORE_READER_FRAMES)
    assert cap.get(POS) == 50 and store.has(0) and store.has(49)
    before = cap.restart_count
    assert cap.set(POS, 0)
    ok, frame = cap.read()
    assert ok and number_of(frame) == 0 and frame is store.get(0)
    assert cap.restart_count == before


def test_store_hit_does_not_wait_for_seek_mutex(h264_clip, caps, cache_on):
    """다른 스레드가 _seek_mutex를 쥔 동안(미리 띄우기가 리더를 세우는 동안과 같음) 보관에 있는 번호의 read는 기다리지 않음.
    깨지는 변경: 보관 조회를 _seek_mutex 안에서."""
    source = caps(h264_clip)
    frames = read_all(source, 120)
    cap, store = store_cap(caps, h264_clip)
    store.put(100, frames[100])
    held = threading.Event()
    done = threading.Event()

    def hold():
        with cap._seek_mutex:
            held.set()
            done.wait(10)

    holder = threading.Thread(target=hold, daemon=True)
    holder.start()
    try:
        assert held.wait(5)
        assert cap.set(POS, 100)
        result = {}

        def reading():
            result["value"] = cap.read()

        reader = threading.Thread(target=reading, daemon=True)
        began = time.monotonic()
        reader.start()
        reader.join(0.2)
        assert not reader.is_alive(), "보관에 있는 번호의 read가 _seek_mutex를 기다림"
        assert time.monotonic() - began < 0.2
        ok, frame = result["value"]
        assert ok and frame is frames[100]
    finally:
        done.set()
        holder.join(5)


def test_plain_reads_served_from_store_then_continue_from_reader_exactly(h264_clip, caps, cache_on):
    """100..149를 넣고 set(100) 뒤 이어 읽기 80번 → 번호 100..179 빈틈 없음 (보관이 끝난 150부터는 지금 규칙 — 먼 앞이라 리더 재시작 한 번).
    깨지는 변경: 보관에서 내준 뒤 위치를 옮기지 않음 / 보관 밖의 다음 read가 번호를 놓침."""
    source = caps(h264_clip)
    frames = read_all(source, 150)
    cap, store = store_cap(caps, h264_clip)
    for n in range(100, 150):
        assert store.put(n, frames[n])
    before = cap.restart_count
    assert cap.set(POS, 100)
    got = [plain_read(cap) for _ in range(80)]
    assert got == list(range(100, 180))
    assert cap.restart_count == before + 1


def test_reader_frames_enter_store_when_switch_on(h264_clip, caps, cache_on):
    """STORE_READER_FRAMES가 참이면 리더에서 꺼낸 프레임이 보관에 (같은 객체)."""
    cap, store = store_cap(caps, h264_clip)
    frames = read_all(cap, 20)
    assert len(store) == 20 and all(store.get(n) is frames[n] for n in range(20))


def test_reader_frames_skip_store_when_switch_off(h264_clip, caps, cache_on, monkeypatch):
    """STORE_READER_FRAMES가 거짓이면 리더에서 꺼낸 프레임은 보관에 넣지 않음 (부를 때의 모듈 값). 깨지는 변경: _pull이 스위치를 보지 않음."""
    monkeypatch.setattr(mac_native_source, "STORE_READER_FRAMES", False)
    cap, store = store_cap(caps, h264_clip)
    read_all(cap, 20)
    assert len(store) == 0


def test_note_position_follows_both_paths(h264_clip, caps, cache_on):
    """보관의 위치 = 마지막으로 내준 프레임의 번호 — 리더 길과 보관 길 둘 다."""
    source = caps(h264_clip)
    frames = read_all(source, 151)
    cap, store = store_cap(caps, h264_clip)
    read_all(cap, 5)
    assert store.position == 4
    store.put(150, frames[150])
    assert seek_read(cap, 150) == 150
    assert store.position == 150


# ---------------------------------------------------------------- 놓기·비우기

def test_release_drops_every_store_handle(h264_clip, caps, cache_on):
    """release 뒤 보관이 쥔 프레임의 keepalive(CVPixelBuffer 주인)가 gc 없이 모두 죽고 장부에 산 보관이 없음.
    깨지는 변경: release가 보관을 닫지 않음."""
    cap, store = store_cap(caps, h264_clip)
    frames = read_all(cap, 30)
    alive = [weakref.ref(native_surface_of(f).keepalive) for f in frames]
    assert len(store) == 30 and REGISTRY.live() == 1
    del frames
    gc.disable()
    try:
        cap.release()
        assert store.closed and len(store) == 0 and cap.memory_cache is None
        assert [ref for ref in alive if ref() is not None] == []
        assert REGISTRY.live() == 0
    finally:
        gc.enable()


def test_death_clears_store(h264_clip, caps, cache_on, monkeypatch, windows):
    """도중 실패(재시작한 리더의 읽기 스레드 예외)로 죽으면 보관이 닫히고 비고 장부에서 빠짐."""
    cap, store = store_cap(caps, h264_clip)
    read_all(cap, 5)
    assert len(store) == 5

    def broken(output):
        raise RuntimeError("시험: 리더가 깨짐")

    monkeypatch.setattr(mac_native_source, "_copy_next_sample", broken)
    assert cap.set(POS, 150)  # 보관에 없음 — 먼 앞이라 재시작 → 새 리더가 깨짐
    assert cap.read() == (False, None)
    assert cap.is_dead
    assert store.closed and len(store) == 0 and cap.memory_cache is None
    assert REGISTRY.live() == 0
    assert len(windows()) == 1


def test_gc_closes_store(h264_clip, cache_on):
    """release 없이 버린 캡처 — gc 뒤 보관이 닫히고 장부의 산 보관 0 (weakref.finalize가 store.close를 부름 — 몫이 다시 나뉨)."""
    cap = NativeVTCapture(h264_clip, probe_movie(h264_clip))
    cap.start_memory_cache()
    store = cap.memory_cache
    read_all(cap, 3)
    assert REGISTRY.live() == 1
    del cap
    gc.collect()
    assert store.closed and len(store) == 0
    assert REGISTRY.live() == 0


def test_read_clock_counts_reads(h264_clip, caps):
    """NATIVE_READS: read 중이면 idle_for 0(_seek_mutex를 기다리는 동안도), 끝난 뒤에는 늘어남 — 보관이 없는 캡처에서도."""
    cap = caps(h264_clip)
    clock = mac_native_source.NATIVE_READS
    held = threading.Event()
    done = threading.Event()

    def hold():
        with cap._seek_mutex:
            held.set()
            done.wait(10)

    holder = threading.Thread(target=hold, daemon=True)
    holder.start()
    assert held.wait(5)
    result = {}
    reader = threading.Thread(target=lambda: result.setdefault("value", cap.read()), daemon=True)
    reader.start()
    try:
        time.sleep(0.05)
        assert reader.is_alive()
        assert clock.idle_for() == 0
    finally:
        done.set()
        holder.join(5)
        reader.join(5)
    assert result["value"][0] and number_of(result["value"][1]) == 0
    time.sleep(0.02)
    assert clock.idle_for() > 0
