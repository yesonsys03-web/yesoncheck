"""4K H.264 메모리 캐시의 채움기를 진짜 캡처로 (yesoncheck/mac_native_source.py — start_memory_cache가 띄우는 CacheFiller와
_fill_session_factory의 자기 애셋·리더).

번호 H.264 320×180 200장(GOP 48)을 기준 폭 1로 대상으로 만들고(tests/test_native_memory_cache.py와 같은 픽스처 모양), 정답은 늘 그린 번호.
채움기를 붙잡아 둘 때는 IDLE_FILL_DELAY_S를 크게(부를 때 모듈 값을 읽음), 채우는 도중을 만들 때는 보관의 put을 느리게 — 기다림은 조건으로.
"""
import gc
import os
import shutil
import threading
import time

import pytest

AVFoundation = pytest.importorskip("AVFoundation", reason="PyObjC 없음 — 네이티브 캡처 시험은 Mac lock을 설치한 환경에서")

from tests import prores_clips  # noqa: E402
from tests.test_native_fast_seek import POS, caps, number_of, seek_read, wait_for  # noqa: E402,F401 — 픽스처·도우미
from yesoncheck import frame_cache_budget, h264_cache_rules, mac_h264_cache, mac_native_source, native_cache_filler  # noqa: E402
from yesoncheck.mac_native_source import NativeVTCapture  # noqa: E402
from yesoncheck.movie_pipe_source import probe_movie  # noqa: E402
from yesoncheck.native_frame_store import REGISTRY  # noqa: E402

COUNT = 200
PREFIX = mac_h264_cache.LOG_PREFIX
FILL_WAIT_S = 30


@pytest.fixture(scope="session")
def h264_clip(tmp_path_factory):
    path = str(tmp_path_factory.mktemp("cache_filler") / "h48.mp4")
    prores_clips.make_numbered_h264(path, count=COUNT, gop=48)
    return path


@pytest.fixture(autouse=True)
def _fresh_registry():
    REGISTRY.reset_for_tests()
    yield
    REGISTRY.reset_for_tests()


@pytest.fixture(autouse=True)
def _no_memory_guard(monkeypatch):
    """(Task 7에서 더함) 이 파일의 시험은 몫을 정하려 frame_cache_budget.memory_snapshot을 작게 바꾼다(남은 메모리도 함께 작아짐) —
    채움기의 남은 메모리 안전장치(부를 때 여유를 읽음)가 그 값에 걸리지 않게 여유를 0으로. 안전장치는 tests/test_native_cache_filler.py가
    가짜 available로 본다."""
    monkeypatch.setattr(frame_cache_budget, "FULL_CACHE_HEADROOM_BYTES", 0)


@pytest.fixture
def cache_on(h264_cache_auto, monkeypatch):
    """이 320 클립을 대상으로 하고 비율 50%(이 기계에서 200장 전체가 몫에 듦)."""
    monkeypatch.setattr(h264_cache_rules, "TARGET_MIN_WIDTH", 1)
    mac_h264_cache.set_preferred(50, mac_h264_cache.SOURCE_PREFS)
    yield
    mac_h264_cache.set_preferred(mac_h264_cache.DEFAULT_PERCENT, mac_h264_cache.SOURCE_DEFAULT)


@pytest.fixture
def hold(monkeypatch):
    """채움기를 붙잡음(쉬는 때 기준을 크게) — release()로 풀면 0.3초로."""
    monkeypatch.setattr(native_cache_filler, "IDLE_FILL_DELAY_S", 1e9)

    def release():
        monkeypatch.setattr(native_cache_filler, "IDLE_FILL_DELAY_S", 0.3)
    return release


def slow_puts(store, delay=0.01):
    """보관의 put을 느리게(인스턴스 칸) — 채우는 도중을 만들고, 넣을 때마다 장수의 최댓값을 적음."""
    real = store.put
    seen = {"max": 0}

    def put(n, frame):
        time.sleep(delay)
        ok = real(n, frame)
        seen["max"] = max(seen["max"], len(store))
        return ok
    store.put = put
    return seen


def filled(cap):
    filler = cap.memory_filler
    return filler is not None and filler.state == "full"


def assert_store_numbers(store):
    for n in store.indices():
        frame = store.get(n)
        assert number_of(frame) == n


def fill_reader_threads(before):
    return [t for t in list(mac_native_source._BACKGROUND)
            if t not in before and t.name.startswith(mac_native_source.NATIVE_READER_THREAD)]


def test_real_fill_whole_file_numbers_exact(h264_clip, caps, cache_on):
    """쉬게 둔 뒤 다 채움 → 0..199 모두 그린 번호 = 번호, 재생 캡처의 restart_count·세션 그대로."""
    cap = caps(h264_clip)
    session = cap._session
    cap.start_memory_cache()
    assert wait_for(lambda: filled(cap), FILL_WAIT_S)
    store = cap.memory_cache
    assert store.indices() == list(range(COUNT))
    assert_store_numbers(store)
    assert cap.restart_count == 0
    assert cap._session is session


def test_real_fill_uses_its_own_asset_and_reader(h264_clip, caps, cache_on, hold):
    """채움 중 공장의 애셋은 재생 캡처의 애셋과 다른 객체, 재생 리더 세션 그대로."""
    cap = caps(h264_clip)
    session = cap._session
    cap.start_memory_cache()
    filler = cap.memory_filler
    seen = slow_puts(cap.memory_cache)
    hold()
    assert wait_for(lambda: filler.fill_count >= 3 and filler.state == "filling", FILL_WAIT_S)
    movie = filler.open_session.movie
    assert movie is not None and movie is not cap._movie
    assert movie.asset is not cap._movie.asset
    assert cap._session is session and cap.restart_count == 0
    assert seen["max"] >= 3


def test_real_frames_share_capture_color_slot(h264_clip, caps, cache_on):
    """채움기가 넣은 프레임의 색 칸은 재생 캡처의 색 칸(같은 객체) — 와이프·색 기준이 재생 프레임과 같음."""
    cap = caps(h264_clip)
    cap.start_memory_cache()
    assert wait_for(lambda: filled(cap), FILL_WAIT_S)
    store = cap.memory_cache
    for n in (0, 77, COUNT - 1):
        assert store.get(n).native.color is cap._movie.color


def test_real_playback_reads_while_filler_running_are_exact(h264_clip, caps, cache_on, hold):
    """채움기가 반쯤 채운 뒤 같은 시험 스레드에서 24fps 박자로 이어 읽기 100장 — 번호 빈틈 없음(보관·리더 길이 섞여도)."""
    cap = caps(h264_clip)
    cap.start_memory_cache()
    filler = cap.memory_filler
    slow_puts(cap.memory_cache, delay=0.005)
    hold()
    assert wait_for(lambda: filler.fill_count >= 40, FILL_WAIT_S)
    assert seek_read(cap, 20) == 20
    for want in range(21, 121):
        time.sleep(1 / 24)
        ok, frame = cap.read()
        assert ok
        assert number_of(frame) == want
    assert filler.failure is None


def test_real_release_during_fill(h264_clip, caps, cache_on, hold):
    """채우는 도중 release() → 채움 스레드·그 리더 스레드가 0.5초 안에 끝나고 보관 닫힘."""
    cap = caps(h264_clip)
    before = set(mac_native_source._BACKGROUND)
    cap.start_memory_cache()
    filler, store = cap.memory_filler, cap.memory_cache
    slow_puts(store)
    hold()
    assert wait_for(lambda: filler.fill_count >= 5 and filler.state == "filling", FILL_WAIT_S)
    readers = fill_reader_threads(before)
    assert readers
    cap.release()
    filler.thread.join(0.5)
    assert not filler.thread.is_alive()
    for thread in readers:
        thread.join(0.5)
        assert not thread.is_alive()
    assert store.closed and len(store) == 0
    assert filler.state == "stopped" and filler.failure is None


def test_real_fill_log_lines(h264_clip, caps, cache_on, capsys):
    """보관을 열 때 줄·채움 시작 줄·채움 끝 줄."""
    cap = caps(h264_clip)
    cap.start_memory_cache()
    assert wait_for(lambda: filled(cap), FILL_WAIT_S)
    lines = [line for line in capsys.readouterr().out.splitlines() if line.startswith(PREFIX)]
    assert any(line.startswith(f"{PREFIX} 전체 200장 ") and line.endswith(" — h48.mp4") for line in lines), lines
    assert f"{PREFIX} 채움 시작: 창 0–199번, 0번부터 — h48.mp4" in lines, lines
    ends = [line for line in lines if line.startswith(f"{PREFIX} 채움 끝: 200장 ")]
    assert len(ends) == 1 and ends[0].endswith(" — h48.mp4"), lines


def test_real_gc_of_capture_stops_filler(h264_clip, cache_on, hold):
    """release 없이 캡처를 버림 → gc 뒤 채움 스레드가 끝나고 보관이 닫힘(GC 길 = 채움기 stop + 보관 close, 캡처를 쥐지 않음)."""
    cap = NativeVTCapture(h264_clip, probe_movie(h264_clip))
    cap.start_memory_cache()
    filler, store = cap.memory_filler, cap.memory_cache
    slow_puts(store)
    hold()
    assert wait_for(lambda: filler.fill_count >= 3, FILL_WAIT_S)
    del cap
    gc.collect()
    filler.thread.join(5)
    assert not filler.thread.is_alive()
    assert store.closed and len(store) == 0
    assert REGISTRY.live() == 0


def test_real_rewindow_refill_numbers_exact(h264_clip, caps, cache_on, monkeypatch):
    """몫을 작게(창 60장) — 다 채운 뒤 창 밖(150)으로 옮기고 쉬게 두면 새 창(105..164)이 채워지고 모든 번호가 그림과 맞음."""
    cap = caps(h264_clip)
    fb = cap.frame_bytes
    mac_h264_cache.set_preferred(10, mac_h264_cache.SOURCE_PREFS)
    small = 60 * fb * 10  # 10% = 60장
    monkeypatch.setattr(frame_cache_budget, "memory_snapshot", lambda: (small, small))
    cap.start_memory_cache()
    store = cap.memory_cache
    assert store.window == h264_cache_rules.Window(0, 60)
    assert wait_for(lambda: filled(cap), FILL_WAIT_S)
    assert store.indices() == list(range(60))
    assert_store_numbers(store)
    assert seek_read(cap, 150) == 150
    new = h264_cache_rules.Window(105, 165)
    assert wait_for(lambda: store.window == new and filled(cap) and store.indices() == list(range(105, 165)), FILL_WAIT_S)
    assert_store_numbers(store)
    assert cap.memory_filler.failure is None


def test_real_shrink_off_on_while_filling(h264_clip, caps, cache_on, monkeypatch, hold):
    """채우는 도중 몫을 줄임 → 먼 것부터 놓이고(가까운 0..39만 남음) 몫을 넘지 않음, stop_memory_cache → 비고 스레드 끝,
    다시 start_memory_cache → 새로 채움."""
    cap = caps(h264_clip)
    fb = cap.frame_bytes
    ram = 400 * fb  # 50% = 200장(전체), 10% = 40장
    monkeypatch.setattr(frame_cache_budget, "memory_snapshot", lambda: (ram, ram))
    cap.start_memory_cache()
    store, filler = cap.memory_cache, cap.memory_filler
    assert store.window == h264_cache_rules.Window(0, COUNT)
    slow_puts(store)
    hold()
    assert wait_for(lambda: filler.fill_count >= 80, FILL_WAIT_S)
    mac_h264_cache.set_preferred(10, mac_h264_cache.SOURCE_PREFS)
    REGISTRY.refresh()
    assert store.capacity == 40 and store.window == h264_cache_rules.Window(0, 40)
    assert all(n < 40 for n in store.indices())
    seen = slow_puts(store, delay=0)
    assert wait_for(lambda: filled(cap) and store.indices() == list(range(40)), FILL_WAIT_S)
    assert seen["max"] <= 40
    assert_store_numbers(store)
    cap.stop_memory_cache()
    filler.thread.join(5)
    assert not filler.thread.is_alive()
    assert store.closed and len(store) == 0 and cap.memory_cache is None and cap.memory_filler is None
    cap.start_memory_cache()
    again = cap.memory_cache
    assert again is not store and cap.memory_filler is not filler
    assert wait_for(lambda: filled(cap) and again.indices() == list(range(40)), FILL_WAIT_S)
    assert_store_numbers(again)


# ---------------------------------------------------------------- 연 뒤 파일이 바뀌면 (끝 검토 I-6)

def touch_later(path, seconds=5):
    """파일의 고친 때를 seconds초 뒤로 — 내용은 그대로(재생 캡처는 계속 읽힘), 연 때의 모습과는 달라짐(다시 렌더링 흉내)."""
    status = os.stat(path)
    os.utime(path, ns=(status.st_atime_ns, status.st_mtime_ns + seconds * 1_000_000_000))


def test_real_filler_refuses_file_changed_before_its_first_open(h264_clip, caps, cache_on, hold, tmp_path, capsys):
    """캡처가 연 뒤, 채움기가 자기 애셋을 처음 열기 전에 파일이 바뀜 → 채움기는 열지 않고 실패(사유 기록 한 번·트레이스백 없음), 한 장도
    넣지 않음. 재생 캡처는 그대로 읽힘. 깨지는 변경: 공장이 캡처가 연 때의 모습과 견주지 않고 같은 경로를 새로 엶."""
    path = str(tmp_path / "rewritten.mp4")
    shutil.copyfile(h264_clip, path)
    cap = caps(path)
    cap.start_memory_cache()
    filler, store = cap.memory_filler, cap.memory_cache
    assert filler.changed is not None and filler.changed() is None
    touch_later(path)
    hold()  # 쉬게 둠 — 채움기가 첫 세션을 열려고 함
    assert wait_for(lambda: filler.state == "failed", FILL_WAIT_S)
    assert filler.open_session.movie is None
    assert filler.fill_count == 0 and len(store) == 0
    assert filler.failure.startswith("연 뒤 파일이 바뀌어 채움 리더를 열지 않습니다 (고친 때 ")
    assert seek_read(cap, 30) == 30
    store.wake.set()  # 실패 뒤의 감시 고리가 한 바퀴 — 실패 기록은 그 앞에 찍힘
    assert wait_for(lambda: not store.wake.is_set())
    err = capsys.readouterr().err
    assert err.count(f"{PREFIX} 채우기를 멈췄습니다 — rewritten.mp4: 원인 연 뒤 파일이 바뀌어 채움 리더를 열지 않습니다") == 1, err
    assert "Traceback" not in err
