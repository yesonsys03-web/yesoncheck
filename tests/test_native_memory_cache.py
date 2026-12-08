"""네이티브 캡처의 4K H.264 보관 (yesoncheck/mac_native_source.py — NativeVTCapture.start_memory_cache·stop_memory_cache·read의 보관
먼저 읽기·_pull의 넣기·release·죽음·GC의 비우기).

진짜 캡처(AVAssetReader — 번호 H.264 320×180 200장, GOP 48)로 본다. 기준 폭은 h264_cache_rules.TARGET_MIN_WIDTH를 1로 내려 이 작은 클립을
대상으로 만들고, conftest의 YESONCHECK_MAC_H264_CACHE=off 고정은 픽스처 h264_cache_auto로 풀어 비율을 mac_h264_cache.set_preferred로
정한다. 채움기(Task 6) 전이라 보관은 시험이 cap.memory_cache.put으로 직접 채우거나 리더에서 꺼낸 프레임(STORE_READER_FRAMES)으로 찬다.
정답은 늘 그린 번호. 어느 길을 탔는지는 restart_count(리더 재시작)와 객체 동일성(보관의 같은 객체)으로 — 시간 단언은 '_seek_mutex를
기다리지 않음' 하나(0.2초 안).
"""
import gc
import os
import random
import shutil
import threading
import time
import types
import weakref

import pytest

AVFoundation = pytest.importorskip("AVFoundation", reason="PyObjC 없음 — 네이티브 캡처 시험은 Mac lock을 설치한 환경에서")

from tests import prores_clips  # noqa: E402
from tests.test_native_fast_seek import (  # noqa: E402,F401 — 픽스처·도우미
    POS, FakeFetcher, caps, number_of, plain_read, prep_threads, seek_read, started, wait_for, windows)
from yesoncheck import frame_cache_budget, h264_cache_rules, mac_fast_seek, mac_h264_cache, mac_native_source  # noqa: E402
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


@pytest.fixture(autouse=True)
def _no_memory_guard(monkeypatch):
    """(Task 7에서 더함) 이 파일의 시험은 몫을 정하려 frame_cache_budget.memory_snapshot을 작게 바꾼다(남은 메모리도 함께 작아짐) —
    채움기의 남은 메모리 안전장치(부를 때 여유를 읽음)가 그 값에 걸리지 않게 여유를 0으로. 안전장치는 tests/test_native_cache_filler.py가
    가짜 available로 본다."""
    monkeypatch.setattr(frame_cache_budget, "FULL_CACHE_HEADROOM_BYTES", 0)


@pytest.fixture(autouse=True)
def _hold_filler(monkeypatch):
    """(Task 6에서 더함) 이 파일의 시험은 보관을 시험이 직접 채우거나 리더 프레임으로 채운다 — start_memory_cache가 띄우는 채움기가 쉬는
    사이 끼어들어 보관의 내용·옮겨 두기 자리를 바꾸지 않게 붙잡아 둠(쉬는 때 기준을 크게 — 채움기는 부를 때 모듈 값을 읽음).
    채움기와 함께 도는 동작은 tests/test_native_cache_filler_real.py."""
    from yesoncheck import native_cache_filler

    monkeypatch.setattr(native_cache_filler, "IDLE_FILL_DELAY_S", 1e9)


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
    깨지는 변경: release가 보관을 닫지 않음.
    (측정 뒤 F1: 보관의 프레임은 release가 돌아온 그 자리가 아니라 놓기 스레드에서 곧 죽음 — 그 한 단언만 기다리게 바꿈.)"""
    cap, store = store_cap(caps, h264_clip)
    frames = read_all(cap, 30)
    alive = [weakref.ref(native_surface_of(f).keepalive) for f in frames]
    assert len(store) == 30 and REGISTRY.live() == 1
    del frames
    gc.disable()
    try:
        cap.release()
        assert store.closed and len(store) == 0 and cap.memory_cache is None
        assert wait_for(lambda: [ref for ref in alive if ref() is not None] == [])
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


def test_read_clock_is_busy_while_native_capture_opens(h264_clip, monkeypatch):
    """(끝 검토 I-5) 네이티브 캡처를 여는 동안(애셋 열기 ~ 첫 프레임 기다림) 프로세스 시계 NATIVE_READS는 '읽는 중'(busy·idle_for 0) —
    채우는 도중 ↑↓로 넘길 때 옛 파일의 채움기가 새 파일의 열기·첫 디코드와 다투지 않게. 연 뒤에는 내려가고, 열다 실패해도 내려감.
    깨지는 변경: 생성자의 첫 프레임 기다림을 시계가 모름(read만 셈) / 실패 길에서 올린 채 남음(채움기가 영영 쉬지 못함)."""
    clock = mac_native_source.NATIVE_READS
    seen = {}
    real_movie = mac_native_source._Movie
    real_take = mac_native_source._ReaderSession.take

    def movie(*args, **kwargs):
        seen["asset"] = (clock.busy, clock.idle_for())
        return real_movie(*args, **kwargs)

    def take(self, timeout, remove=True):
        seen.setdefault("first_frame", (clock.busy, clock.idle_for()))
        return real_take(self, timeout, remove)

    monkeypatch.setattr(mac_native_source, "_Movie", movie)
    monkeypatch.setattr(mac_native_source._ReaderSession, "take", take)
    base = clock.busy
    cap = NativeVTCapture(h264_clip, probe_movie(h264_clip))
    try:
        assert seen == {"asset": (base + 1, 0.0), "first_frame": (base + 1, 0.0)}
        assert clock.busy == base
    finally:
        cap.release()

    def broken(*_args, **_kwargs):
        raise RuntimeError("시험: 애셋을 열지 못함")

    monkeypatch.setattr(mac_native_source, "_Movie", broken)
    with pytest.raises(mac_native_source.NativeCaptureError):
        NativeVTCapture(h264_clip, probe_movie(h264_clip))
    assert clock.busy == base
    monkeypatch.setattr(mac_native_source, "_Movie", real_movie)
    monkeypatch.setattr(mac_native_source._ReaderSession, "take",
                        lambda self, timeout, remove=True: (mac_native_source._TIMEOUT, None))
    with pytest.raises(mac_native_source.NativeCaptureError):  # 첫 프레임이 오지 않음
        NativeVTCapture(h264_clip, probe_movie(h264_clip))
    assert clock.busy == base


# ---------------------------------------------------------------- 옮겨 두기 (Task 5 — 보관에서 내주는 동안 리더를 보관 끝으로)

PARK_THREAD = mac_native_source.NATIVE_PARK_THREAD


def park_threads():
    return [t for t in threading.enumerate() if t.name.startswith(PARK_THREAD)]


def source_frames(caps, path, count=COUNT):
    """다른 캡처로 0..count-1을 읽어 둠 — 보관에 넣을 진짜 프레임."""
    return read_all(caps(path), count)


def put_range(store, frames, numbers):
    for n in numbers:
        assert store.put(n, frames[n])


def test_playing_from_store_parks_reader_at_frontier(h264_clip, caps, cache_on):
    """0..99를 넣고 set(5) + read 1번(리더는 0에 서 있음 — 그 자리가 아니라 보관에서) → 뒤에서 리더가 보관 끝(100)으로 옮겨지고 재시작
    한 번, pos는 그대로(6). 깨지는 변경: 보관에서 내줄 때 옮겨 두지 않음(_stream_pos가 0에 남음).
    (끝 검토 I-3 전에는 set(0) — 리더가 서 있는 그 자리도 보관에서 내줬음; 이제 그 자리는 리더가 내주므로 서 있지 않은 5로.)"""
    frames = source_frames(caps, h264_clip, 100)
    cap, store = store_cap(caps, h264_clip)
    put_range(store, frames, range(100))
    before = cap.restart_count
    assert seek_read(cap, 5) == 5
    assert wait_for(lambda: cap._stream_pos == 100)
    assert wait_for(lambda: not park_threads())
    assert cap.restart_count == before + 1
    assert cap.get(POS) == 6


def test_play_through_frontier_without_extra_restart(h264_clip, caps, cache_on):
    """그 뒤 이어 읽기 150번 → 번호 5..155 빈틈 없음, 재시작은 옮겨 두기 한 번뿐(보관 끝 100에서 스트림으로 이어짐).
    깨지는 변경: 옮겨 두지 않음(100에서 재시작) — 재시작 수는 같지만 첫 단언(옮겨짐)에서 / 옮긴 자리가 틀림(번호가 어긋남).
    (끝 검토 I-3: 리더가 서 있는 0이 아니라 5에서 시작 — 0에서 시작하면 리더가 그대로 내줘 옮겨 두기가 없음.)"""
    frames = source_frames(caps, h264_clip, 100)
    cap, store = store_cap(caps, h264_clip)
    put_range(store, frames, range(100))
    before = cap.restart_count
    got = [seek_read(cap, 5)]
    assert wait_for(lambda: cap._stream_pos == 100)
    got += [plain_read(cap) for _ in range(150)]
    assert got == list(range(5, 156))
    assert cap.restart_count == before + 1


def test_no_park_when_whole_file_stored(h264_clip, caps, cache_on):
    """0..199 전부 보관 → 이어 읽기 200번 동안 옮겨 두기 없음(재시작 0), 끝에서 (False, None). 깨지는 변경: 파일 끝까지 다 있어도 옮김."""
    frames = source_frames(caps, h264_clip)
    cap, store = store_cap(caps, h264_clip)
    put_range(store, frames, range(COUNT))
    before = cap.restart_count
    got = [seek_read(cap, 0)] + [plain_read(cap) for _ in range(COUNT - 1)]
    assert got == list(range(COUNT))
    assert cap.read() == (False, None)
    assert not park_threads()
    assert cap.restart_count == before


def test_no_repark_when_stream_already_inside(h264_clip, caps, cache_on):
    """0..99 보관 → 옮겨 둠(100). 그 뒤 보관이 120까지 늘어도(채움기 흉내) →를 천천히 30번 하는 동안 스트림(100)이 보관 구간 안이라
    다시 옮기지 않음 — 재시작 합 1. 깨지는 변경: 스트림이 구간 안이어도 보관 끝으로 옮김(→마다 리더를 다시 세움).
    (끝 검토 I-3: 리더가 서 있는 0이 아니라 5에서 시작해 옮겨 두기를 만들고, →는 6..35.)"""
    frames = source_frames(caps, h264_clip, 120)
    cap, store = store_cap(caps, h264_clip)
    put_range(store, frames, range(100))
    before = cap.restart_count
    assert seek_read(cap, 5) == 5
    assert wait_for(lambda: cap._stream_pos == 100)
    put_range(store, frames, range(100, 120))
    for n in range(6, 36):
        assert seek_read(cap, n) == n
        time.sleep(0.01)
        assert wait_for(lambda: not park_threads())
    assert cap._stream_pos == 100
    assert cap.restart_count - before <= 1


def test_park_waits_for_seek_mutex(h264_clip, caps, cache_on):
    """옮겨 두기는 _seek_mutex 아래에서만 리더를 세움 — 다른 스레드가 쥔 동안(read의 재시작·꺼내기와 같음)은 기다렸다가 놓은 뒤 옮김.
    깨지는 변경: _seek_mutex 없이 옮김(같은 캡처의 리더 둘이 겹칠 수 있음)."""
    frames = source_frames(caps, h264_clip, 100)
    cap, store = store_cap(caps, h264_clip)
    put_range(store, frames, range(100))
    before = cap.restart_count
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
        assert seek_read(cap, 5) == 5  # 보관에서 — 잠금을 기다리지 않음 (I-3: 리더가 서 있는 0은 리더 길이라 잠금을 기다림 → 5로)
        assert plain_read(cap) == 6  # 이어 읽기의 적중 — 조용한 시간 없이 곧바로 옮겨 두기(잠금을 기다리는 중)
        assert wait_for(lambda: bool(park_threads()))
        time.sleep(0.3)
        assert cap.restart_count == before and cap._stream_pos == 0
    finally:
        done.set()
        holder.join(5)
    assert wait_for(lambda: cap._stream_pos == 100)
    assert cap.restart_count == before + 1


def test_release_cancels_park_thread(h264_clip, caps, cache_on):
    """옮겨 두기가 _seek_mutex를 기다리는 동안 release → 잠금이 풀리면 옮기지 않고 0.5초 안에 끝남."""
    frames = source_frames(caps, h264_clip, 100)
    cap, store = store_cap(caps, h264_clip)
    put_range(store, frames, range(100))
    before = cap.restart_count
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
        assert seek_read(cap, 5) == 5  # I-3: 리더가 서 있는 0이 아니라 5 (보관에서 — 잠금을 기다리지 않음)
        assert plain_read(cap) == 6  # 이어 읽기의 적중 — 조용한 시간 없이 곧바로 옮겨 두기(잠금을 기다리는 중)
        assert wait_for(lambda: bool(park_threads()))
        cap.release()
    finally:
        done.set()
        holder.join(5)
    assert wait_for(lambda: not park_threads(), timeout=0.5)
    assert cap.restart_count == before


def test_explicit_fetch_cancels_pending_park(h264_clip, caps, cache_on, monkeypatch):
    """예약된(아직 리더를 세우지 않은) 옮겨 두기는 보관이 아닌 길의 명시 이동(부품 꺼내기)이 취소 — 그 뒤 옮기지 않음(재시작 0, 스트림 그대로).
    깨지는 변경: _park가 취소를 보지 않음(꺼낸 뒤 옛 보관 끝 100으로 리더를 세움)."""
    monkeypatch.setitem(mac_fast_seek.FETCH_POLICY, "h264", "fetch")
    monkeypatch.setattr(mac_fast_seek, "PREP_QUIET_S", 60.0)  # 부품 뒤 미리 띄우기가 이 시험 안에 리더를 세우지 않게
    gate = threading.Event()
    original = mac_native_source._park_main

    def gated(capture_ref, t, cancel):
        assert gate.wait(10)
        original(capture_ref, t, cancel)

    monkeypatch.setattr(mac_native_source, "_park_main", gated)
    frames = source_frames(caps, h264_clip, 100)
    cap, store = store_cap(caps, h264_clip)
    put_range(store, frames, range(100))
    fake = started(cap, FakeFetcher())
    assert wait_for(cap.fast_seek_ready)
    before = cap.restart_count
    assert seek_read(cap, 5) == 5  # 보관 (I-3: 리더가 서 있는 0이 아니라 5) — 명시 이동이라 조용한 시간을 기다리는 예약
    assert plain_read(cap) == 6  # 이어 읽기의 적중 — 곧바로 옮겨 두기 예약(100), 문 앞에서 기다림
    assert wait_for(lambda: bool(park_threads()))
    assert seek_read(cap, 150) == 150  # 보관에 없음 — 부품
    assert fake.calls == [150]
    gate.set()
    assert wait_for(lambda: not park_threads())
    assert cap.restart_count == before and cap._stream_pos == 0


def test_park_after_fetch_does_not_restart_twice(h264_clip, caps, cache_on, monkeypatch):
    """부품 이동(120 — 미리 띄우기 예약 121) 뒤 보관 적중(10)으로 옮겨 두기(100)가 리더를 세우면, 미리 띄우기(pos가 121이 아님)도
    보관 밖의 다음 이어 읽기(reader_k0 — '부품 뒤' 표지는 옮겨 두기가 내림)도 리더를 다시 세우지 않음: 재시작 합 1, 번호 10..140 빈틈 없음."""
    monkeypatch.setitem(mac_fast_seek.FETCH_POLICY, "h264", "fetch")
    frames = source_frames(caps, h264_clip, 100)
    cap, store = store_cap(caps, h264_clip)
    put_range(store, frames, range(100))
    started(cap, FakeFetcher())
    assert wait_for(cap.fast_seek_ready)
    before = cap.restart_count
    assert seek_read(cap, 120) == 120  # 부품
    assert cap._after_fetch
    got = [seek_read(cap, 10)]  # 보관 — 옮겨 두기 100
    assert wait_for(lambda: cap._stream_pos == 100)
    assert wait_for(lambda: not park_threads() and not prep_threads())
    assert not cap._after_fetch
    got += [plain_read(cap) for _ in range(130)]
    assert got == list(range(10, 141))
    assert cap.restart_count == before + 1


def test_park_thread_is_registered(monkeypatch):
    """옮겨 두기 스레드(_schedule_park)가 등록부에 들어감 — 본문(_park_main)을 Event 기다리기로 바꿔치기 (test_prep_thread_is_registered 본뜸)."""
    release = threading.Event()
    monkeypatch.setattr(mac_native_source, "_park_main", lambda _ref, _t, _cancel: release.wait(5))

    class _Capture(types.SimpleNamespace):  # weakref.ref(self)를 받는 자리
        pass

    capture = _Capture(_lock=threading.Lock(), _session=object(), _store=object(), _park_cancel=None, _park_target=None,
                       _path="x.mp4")
    NativeVTCapture._schedule_park(capture, 7)
    try:
        assert f"{PARK_THREAD}-7" in mac_native_source.join_background_threads(0.05)
    finally:
        release.set()
    assert f"{PARK_THREAD}-7" not in mac_native_source.join_background_threads(5)


def test_real_store_numbers_across_drag_play_and_rewindow(h264_clip, caps, cache_on, monkeypatch):
    """몫을 작게(창 60장) — 고정 시드 이동 40번(먼 이동·← 연타) 사이사이 이어 읽기 10장씩, 매번 시험이 새 창을 잡아(rewindow_if_needed)
    창 안을 채움: 보관 적중·옮겨 두기·리더 길이 섞여도 모든 번호 = 그린 번호 = 기대."""
    frames = source_frames(caps, h264_clip)
    cap = caps(h264_clip)
    fb = cap.frame_bytes
    mac_h264_cache.set_preferred(10, mac_h264_cache.SOURCE_PREFS)
    small = 60 * fb * 10  # 10% = 60장
    monkeypatch.setattr(frame_cache_budget, "memory_snapshot", lambda: (small, small))
    cap.start_memory_cache()
    store = cap.memory_cache
    assert store.window == h264_cache_rules.Window(0, 60)

    def refill():
        store.rewindow_if_needed()
        window = store.window
        assert window.end - window.start == 60
        for n in range(window.start, window.end):
            store.put(n, frames[n])

    refill()
    rng = random.Random(5)
    for step in range(40):
        if rng.random() < 0.5:
            n = rng.randrange(COUNT - 12)
            assert seek_read(cap, n) == n, step
        else:
            for _ in range(rng.randint(2, 6)):  # ← 연타
                shown = int(cap.get(POS)) - 1
                want = max(shown - 1, 0)
                assert seek_read(cap, want) == want, step
        refill()
        for _ in range(10):
            want = int(cap.get(POS))
            if want >= COUNT:
                break
            ok, frame = cap.read()
            assert ok, step
            assert prores_clips.frame_number(frame[..., :3]) == want == native_surface_of(frame).index, step
        refill()
    assert wait_for(lambda: not park_threads())


# ---------------------------------------------------------------- 안전장치로 멈춘 보관 (Task 7)

def test_guarded_store_refuses_reader_frames_but_serves_held(h264_clip, caps, cache_on):
    """보관이 안전장치로 멈추면(stop_by_guard) 재생 리더가 꺼낸 프레임은 들어가지 않음 — 읽기 자체는 정상(번호 그대로). 이미 쥔 장은 그대로
    보관에서 내줌(같은 객체). 깨지는 변경: put이 guard_stopped를 보지 않음(재생 중 리더가 넣고 감시가 놓기를 되풀이)."""
    cap, store = store_cap(caps, h264_clip)
    read_all(cap, 10)
    assert store.indices() == list(range(10))
    store.stop_by_guard()
    got = [plain_read(cap) for _ in range(10)]
    assert got == list(range(10, 20))
    assert store.indices() == list(range(10))
    before = cap.restart_count
    assert cap.set(POS, 5)
    ok, frame = cap.read()
    assert ok and number_of(frame) == 5 and frame is store.get(5)
    assert cap.restart_count == before


# ---------------------------------------------------------------- 연 뒤 파일이 바뀌면 (끝 검토 I-6)

def test_file_changed_while_holding_empties_store_and_reads_go_to_reader(h264_clip, caps, cache_on, monkeypatch, tmp_path, capsys):
    """보관을 쥔 동안 연 뒤 파일이 바뀌면(고친 때 — 다시 렌더링 흉내, 내용은 그대로) 쥐는 동안의 감시가 보관을 비우고 안전장치로 멈춤 —
    그 뒤 읽기는 리더 길(번호 그대로)이고 더 넣지 않음, 기록 한 줄. 바뀌기 전에는 그대로 쥠.
    깨지는 변경: 캡처가 채움기에 '바뀌었는지' 함수를 넘기지 않음(다 찬 보관이 다시 쓰인 파일의 옛 그림을 계속 내줌)."""
    from yesoncheck import native_cache_filler

    monkeypatch.setattr(native_cache_filler, "HOLD_CHECK_S", 0.01)
    path = str(tmp_path / "rewritten.mp4")
    shutil.copyfile(h264_clip, path)
    cap, store = store_cap(caps, path)
    read_all(cap, 10)
    filler = cap.memory_filler
    assert wait_for(lambda: filler._file_checked is not None)  # 그대로인 파일을 한 번은 봄
    assert store.indices() == list(range(10)) and not store.guard_stopped
    status = os.stat(path)
    os.utime(path, ns=(status.st_atime_ns, status.st_mtime_ns + 5_000_000_000))
    assert wait_for(lambda: len(store) == 0 and store.guard_stopped)
    before = cap.restart_count
    assert [plain_read(cap) for _ in range(5)] == list(range(10, 15))
    assert len(store) == 0 and cap.restart_count == before
    assert wait_for(lambda: filler.state == "guarded")
    store.wake.set()  # 감시 고리를 한 바퀴 더 — 기록 줄은 그 앞에 찍힘
    assert wait_for(lambda: not store.wake.is_set())
    lines = [line for line in capsys.readouterr().out.splitlines() if "파일이 바뀌어 보관을 비움" in line]
    assert len(lines) == 1 and lines[0].startswith(f"{PREFIX} 파일이 바뀌어 보관을 비움(고친 때 ") and lines[0].endswith(" — rewritten.mp4")


# ---------------------------------------------------------------- 스트림이 그 자리에 서 있으면 스트림이 먼저 (끝 검토 I-3)

def test_play_right_after_open_uses_standing_reader_without_restart(h264_clip, caps, cache_on):
    """연 직후 재생: 채움기가 앞쪽 0..99를 채워 둔 채(파일 끝까지는 아님) 이어 읽기 150번 — 리더가 이미 그 자리(0)에 서 있으므로 리더가
    내줌: 번호 0..149, 리더 재시작 0번·옮겨 두기 없음(2.3.0과 같은 디코드). 내준 프레임은 보관의 것이 아니라 리더가 푼 것.
    깨지는 변경: 리더가 n에 서 있어도 보관에서 내주고 리더를 보관 끝으로 다시 세움(흔한 흐름에 키프레임부터의 재시작 한 번)."""
    frames = source_frames(caps, h264_clip, 100)
    cap, store = store_cap(caps, h264_clip)
    put_range(store, frames, range(100))
    before = cap.restart_count
    got = []
    for _ in range(150):
        ok, frame = cap.read()
        assert ok
        n = number_of(frame)
        if n < 100:
            assert frame is not store.get(n)  # 보관의 객체가 아님 — 리더가 푼 프레임
        got.append(n)
        assert not park_threads()
    assert got == list(range(150))
    assert cap.restart_count == before
    assert cap._stream_pos == 150


def test_resume_after_pause_does_not_restart_reader(h264_clip, caps, cache_on):
    """멈췄다 다시 재생: 0..39를 재생한 뒤 멈춘 사이 채움기가 40..119를 채움 — 다시 재생하면 리더가 40에 서 있으므로 리더가 이어 줌:
    재시작 0번, 번호 40..159 빈틈 없음. 깨지는 변경: 40을 보관에서 내주고 리더를 120으로 다시 세움(2.3.0에 없던 재시작)."""
    frames = source_frames(caps, h264_clip, 120)
    cap, store = store_cap(caps, h264_clip)
    assert [plain_read(cap) for _ in range(40)] == list(range(40))
    put_range(store, frames, range(40, 120))
    before = cap.restart_count
    assert [plain_read(cap) for _ in range(120)] == list(range(40, 160))
    assert cap.restart_count == before and not park_threads()


def test_standing_read_comes_from_store_when_stored_to_file_end(h264_clip, caps, cache_on):
    """리더가 그 자리에 서 있어도 보관이 그 번호부터 파일 끝까지 다 있으면 보관에서(같은 객체 — 디코드 0, 리더는 그대로):
    파일 전체가 보관인 연 직후의 0번, 그리고 리더를 150에 세운 뒤 150..199가 찬 경우의 150번."""
    frames = source_frames(caps, h264_clip)
    cap, store = store_cap(caps, h264_clip)
    put_range(store, frames, range(COUNT))
    ok, frame = cap.read()
    assert ok and frame is store.get(0) and cap._stream_pos == 0
    tail, tail_store = store_cap(caps, h264_clip)
    assert seek_read(tail, 149) == 149  # 보관이 비어 있음 — 리더가 149를 내주고 150에 섬
    assert tail._stream_pos == 150
    put_range(tail_store, frames, range(150, COUNT))
    before = tail.restart_count
    ok, frame = tail.read()
    assert ok and frame is tail_store.get(150)
    assert tail._stream_pos == 150 and tail.restart_count == before and not park_threads()


def test_explicit_hits_do_not_park_while_reads_keep_coming(h264_clip, caps, cache_on, monkeypatch):
    """끄는 중(명시 이동의 보관 적중이 이어짐): 옮겨 두기는 PREP_QUIET_S 동안 다음 읽기가 없을 때만 — 그 전에 다음 읽기가 오면 버림.
    조용한 시간은 시험이 쥠(조용한 시간을 기다리는 스레드 본문을 '취소될 때까지 기다림'으로 바꿔 끼움): 보관 적중 넷(옮길 자리는 모두
    100)마다 새 예약이 서고 앞 예약은 그 read가 취소, 리더가 서 있는 자리의 read(리더 길 — 스스로는 예약을 건드리지 않는 길)도 취소 —
    그동안 리더 재시작 0번·스트림은 리더가 내준 만큼만. 깨지는 변경: 명시 이동의 적중마다 곧바로 리더를 다시 세움(조각에 닿을 때마다
    _seek_mutex를 쥔 재시작) / 다음 읽기가 와도 앞 예약의 시계가 그대로 감(끄는 도중 0.25초 뒤에 재시작)."""
    reserved = []

    def held_quiet(_capture_ref, t, cancel):
        reserved.append((t, cancel))
        cancel.wait(30)

    monkeypatch.setattr(mac_native_source, "_park_quiet_main", held_quiet)
    frames = source_frames(caps, h264_clip, 100)
    cap, store = store_cap(caps, h264_clip)
    put_range(store, frames, range(100))
    before = cap.restart_count
    for k, n in enumerate((50, 40, 60, 30), start=1):
        assert cap.set(POS, n)
        ok, frame = cap.read()
        assert ok and frame is store.get(n)
        assert wait_for(lambda: len(reserved) == k)  # 읽을 때마다 새 예약(조용한 시간을 새로 셈)
        assert [cancel.is_set() for _t, cancel in reserved] == [True] * (k - 1) + [False]  # 앞 예약은 이 read가 취소
    assert [t for t, _cancel in reserved] == [100] * 4
    assert cap.restart_count == before and cap._stream_pos == 0
    assert seek_read(cap, 0) == 0  # 리더가 서 있는 자리 — 리더가 내줌; 이것도 '다음 읽기'라 마지막 예약을 버림
    assert reserved[-1][1].is_set() and len(reserved) == 4
    assert cap.restart_count == before and cap._stream_pos == 1
    assert wait_for(lambda: not park_threads())


def test_explicit_hit_parks_after_quiet_time(h264_clip, caps, cache_on, monkeypatch):
    """끌다 멈춤: 명시 이동의 보관 적중 뒤 PREP_QUIET_S 동안 읽기가 없으면 리더를 보관 끝(100)으로 옮겨 둠 — 재시작 한 번, pos 그대로."""
    monkeypatch.setattr(mac_fast_seek, "PREP_QUIET_S", 0.05)
    frames = source_frames(caps, h264_clip, 100)
    cap, store = store_cap(caps, h264_clip)
    put_range(store, frames, range(100))
    before = cap.restart_count
    assert seek_read(cap, 30) == 30
    assert wait_for(lambda: cap._stream_pos == 100)
    assert wait_for(lambda: not park_threads())
    assert cap.restart_count == before + 1 and cap.get(POS) == 31


def test_continuing_hit_parks_at_once_even_with_long_quiet(h264_clip, caps, cache_on, monkeypatch):
    """보관에서 재생(이어 읽기의 적중)은 조용한 시간을 기다리지 않고 곧바로 옮겨 둠 — 재생이 보관 끝에 닿기 전에 리더가 준비되게.
    조용한 시간 60초: 명시 적중(5 — 예약만) 뒤 이어 읽기(6)가 곧바로 100으로 옮김, 그 뒤 150장 빈틈 없이·재시작은 그 한 번.
    깨지는 변경: 이어 읽기의 적중도 조용한 시간을 기다림(재생 중에는 읽기가 이어져 끝내 옮기지 못하고 보관 끝에서 멎음)."""
    monkeypatch.setattr(mac_fast_seek, "PREP_QUIET_S", 60.0)
    frames = source_frames(caps, h264_clip, 100)
    cap, store = store_cap(caps, h264_clip)
    put_range(store, frames, range(100))
    before = cap.restart_count
    got = [seek_read(cap, 5), plain_read(cap)]
    assert wait_for(lambda: cap._stream_pos == 100)
    got += [plain_read(cap) for _ in range(150)]
    assert got == list(range(5, 157))
    assert cap.restart_count == before + 1


# ---------------------------------------------------------------- 창이 재생을 따라감 (끝 검토 I-4)

def small_window_cap(caps, path, monkeypatch, frames=60):
    """몫을 작게 — 창 frames장(10% = frames장이 되게 물리 RAM을 바꿔 끼움)."""
    cap = caps(path)
    mac_h264_cache.set_preferred(10, mac_h264_cache.SOURCE_PREFS)
    small = frames * cap.frame_bytes * 10
    monkeypatch.setattr(frame_cache_budget, "memory_snapshot", lambda: (small, small))
    cap.start_memory_cache()
    store = cap.memory_cache
    assert store.window == h264_cache_rules.Window(0, frames)
    return cap, store


def test_window_follows_playback_past_first_window(h264_clip, caps, cache_on, monkeypatch):
    """창 모드(창 60장)에서 첫 창을 지나 0..119를 재생 — 창이 재생을 따라가(60 → (15,75) → … → (60,120)) 방금 본 60..119가 모두 보관에
    있고(그린 번호 = 번호) 먼 뒤 0..59는 놓임, 장수는 몫(60)을 넘지 않음, 리더 재시작 0번.
    깨지는 변경: 이어 읽기가 창을 다시 잡지 않음(창이 (0, 60)에 머물러 60번부터는 하나도 안 들어감 — 멈추면 방금 본 구간을 다시 풂)."""
    cap, store = small_window_cap(caps, h264_clip, monkeypatch)
    for want in range(120):
        assert plain_read(cap) == want
        assert len(store) <= 60
    assert store.window == h264_cache_rules.Window(60, 120)
    assert store.indices() == list(range(60, 120))
    assert all(number_of(store.get(n)) == n for n in store.indices())
    assert cap.restart_count == 0


def test_explicit_moves_keep_window_and_playback_from_store_follows(h264_clip, caps, cache_on, monkeypatch):
    """명시 이동은 창을 다시 잡지 않음(멀리 끌었다 돌아와도 창이 남게 — 쉬는 때 채움기의 몫), 그 자리에서 재생하면(보관 적중의 이어 읽기)
    창이 따라감: 창 (60,120)이 찬 뒤 62로 이동(창 그대로) → 이어 읽기 한 번(63 — 뒤쪽 여유 3 < 15)에 새 창 (18,78), 창 밖 78..119를 놓음.
    깨지는 변경: 보관 적중 길의 이어 읽기는 창을 따라가지 않음 / 명시 이동이 창을 옮김."""
    cap, store = small_window_cap(caps, h264_clip, monkeypatch)
    for want in range(120):
        assert plain_read(cap) == want
    assert store.window == h264_cache_rules.Window(60, 120)
    assert cap.set(POS, 62)
    ok, frame = cap.read()
    assert ok and frame is store.get(62)
    assert store.window == h264_cache_rules.Window(60, 120) and len(store) == 60  # 명시 이동 — 창 그대로
    ok, frame = cap.read()
    assert ok and number_of(frame) == 63 and frame is store.get(63)
    assert store.window == h264_cache_rules.Window(18, 78)
    assert store.indices() == list(range(60, 78))


def test_window_follows_playback_while_guard_stopped_without_new_frames(h264_clip, caps, cache_on, monkeypatch):
    """안전장치로 멈춘 보관: 재생하면 창은 따라가되(창 밖을 놓음) 새 프레임은 들어가지 않음."""
    cap, store = small_window_cap(caps, h264_clip, monkeypatch)
    for want in range(50):
        assert plain_read(cap) == want
    store.stop_by_guard()
    for want in range(50, 100):
        assert plain_read(cap) == want
    assert store.window == h264_cache_rules.Window(45, 105)
    assert store.indices() == list(range(45, 50))


# ---------------------------------------------------------------- 보관이 놓는 프레임은 부른 스레드에서 놓지 않음 (측정 뒤 F1)

DISPOSE_THREAD = mac_native_source.NATIVE_DISPOSE_THREAD


def death_threads(frames):
    """프레임마다 그 keepalive(CVPixelBuffer의 읽기 잠금 주인)가 죽은 스레드의 이름을 적는 목록 — 약한 참조의 콜백은 객체가 죽는 그
    스레드에서 불림. (목록, 쥔 약한 참조들 — 콜백이 살아 있게 부른 쪽이 쥠)"""
    where = []
    refs = [weakref.ref(native_surface_of(frame).keepalive, lambda _ref: where.append(threading.current_thread().name))
            for frame in frames]
    return where, refs


def test_release_disposes_store_frames_off_the_calling_thread(h264_clip, caps, cache_on):
    """보관에 40장(리더가 넣은 것 — 끝 24장은 링에도 있음)을 쥔 채 release: 그 프레임들의 잠금 풀기·버퍼 놓기는 부른 스레드가 아니라
    놓기 스레드(native-vt-dispose-40)에서 일어남 — 넘기기·종료가 장수만큼 늘지 않음(4K 540장이면 부른 스레드에서 1.1초였음).
    release는 놓기를 기다리지 않고, 보관은 곧바로 닫힌 채 0장. 깨지는 변경: 보관이 닫히며 그 자리에서 놓음 / 링을 보관보다 뒤에 비워
    링에도 있던 프레임이 부른 스레드에서 놓임."""
    cap, store = store_cap(caps, h264_clip)
    frames = read_all(cap, 40)
    assert len(store) == 40 and len(cap._ring) > 0
    where, refs = death_threads(frames)
    del frames
    gc.disable()
    try:
        cap.release()
        assert store.closed and len(store) == 0
        assert wait_for(lambda: len(where) == 40)
    finally:
        gc.enable()
    assert set(where) == {f"{DISPOSE_THREAD}-40"}, set(where)
    assert wait_for(lambda: not [t for t in threading.enumerate() if t.name.startswith(DISPOSE_THREAD)])
    del refs


def test_playback_rewindow_disposes_dropped_frames_off_the_reading_thread(h264_clip, caps, cache_on, monkeypatch):
    """창 모드(60장) 재생: 60번에서 창이 (15,75)로 옮겨지며 0..14가 보관에서 빠짐 — 그 15장은 읽는(GUI) 스레드가 아니라 놓기 스레드에서
    놓임(창을 다시 잡는 틱이 놓는 장수만큼 길어지지 않게 — 4K 측정에서 100ms를 넘었음). 보관의 장수는 그 read가 돌아올 때 이미 줄어 있음."""
    cap, store = small_window_cap(caps, h264_clip, monkeypatch)
    where, refs = [], []
    for want in range(61):
        ok, frame = cap.read()
        assert ok and number_of(frame) == want
        if want < 15:
            more_where, more_refs = death_threads([frame])
            where.append(more_where)
            refs += more_refs
        del frame
    assert store.window == h264_cache_rules.Window(15, 75) and store.indices() == list(range(15, 61))
    assert wait_for(lambda: all(len(one) == 1 for one in where))
    assert {one[0] for one in where} == {f"{DISPOSE_THREAD}-15"}, where
    del refs
