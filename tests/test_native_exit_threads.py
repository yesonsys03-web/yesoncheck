"""(Mac) 앱이 끝날 때 PyObjC 일을 하는 뒤 스레드를 기다림 — app.finish_native_threads (2026-12-04, 배포 전 CI가 잡은 종료 충돌).

왜: 인터프리터 정리(Py_FinalizeEx)가 시작된 뒤 데몬 스레드가 PyObjC 호출 안에서 파이썬으로 되돌아오면(프레임워크가 dispatch 큐 안에서
PyObjC가 감싼 파이썬 값을 읽을 때) CPython이 그 스레드를 pthread_exit로 끝내고, libdispatch가 'Premature thread exit while a dispatch queue
is running'으로 프로세스를 죽임(종료 코드 −4 Illegal instruction). 그래서 launch가 돌아가기 전에 LUT 미리 만들기 스레드(→ 디코더 미리
깨우기 → H.264 배율)와 네이티브 캡처의 읽기·미리 띄우기 스레드가 끝나기를 한도(NATIVE_EXIT_WAIT_S) 안에서 기다림.
"""

import sys
import threading
import time
import types

import pytest

from tests.test_exit_teardown import run_child
from yesoncheck import app as app_module
from yesoncheck import mac_color

mac_only = pytest.mark.skipif(sys.platform != "darwin", reason="LUT 미리 만들기·디코더 미리 깨우기 스레드는 macOS에서만 돎")

WARM_START = "CHILD: 깨우기 시작"
WARM_END = "CHILD: 깨우기 끝"

# 디코더 미리 깨우기를 '시작 표지 → 1초 → 끝 표지'로 바꿔치기하고, 표지가 서자마자 창을 닫음 — 그 스레드가 끝나기 전에 launch가 돌아가면
# '깨우기 끝'이 'launch 끝'보다 늦게(또는 아예 안) 찍힘
SLOW_WARMUP_CHILD = r'''
import faulthandler, os, sys, threading, time
faulthandler.enable()
sys.path.insert(0, sys.argv[1])
from PyQt5.QtCore import QTimer
from yesoncheck import app as app_module, mac_decoder_warmup

started = threading.Event()


def slow_warmup():
    print("CHILD: 깨우기 시작", flush=True)
    started.set()
    time.sleep(1.0)
    print("CHILD: 깨우기 끝", flush=True)


mac_decoder_warmup.run_in_background = slow_warmup
real_player = app_module.VideoPlayer
keep = []


def player_factory(**kwargs):
    player = real_player(**kwargs)
    timer = QTimer(player)
    timer.setInterval(2)

    def poll():
        if started.is_set():
            timer.stop()
            player.close()

    timer.timeout.connect(poll)
    timer.start()
    keep.append(timer)
    QTimer.singleShot(15000, player.close)  # 깨우기가 안 돌면(설정 꺼짐 등) 그래도 끝나게 — 그때는 '깨우기 시작'이 없어 시험이 실패
    return player


app_module.VideoPlayer = player_factory
code = app_module.launch([sys.argv[0]])
print(f"CHILD: launch 끝 {code}", flush=True)
sys.exit(code)
'''

# 진짜 디코더 미리 깨우기가 시작된 뒤 sys.argv[2] ms에 창을 닫음 (/tmp/yc_color/exit_repro_child.py의 during을 본뜸)
REAL_WARMUP_CHILD = r'''
import faulthandler, os, sys, threading
faulthandler.enable()
sys.path.insert(0, sys.argv[1])
delay_ms = int(sys.argv[2])
from PyQt5.QtCore import QTimer
from yesoncheck import app as app_module, mac_decoder_warmup

started = threading.Event()
real_run = mac_decoder_warmup.run_in_background


def run():
    started.set()
    real_run()


mac_decoder_warmup.run_in_background = run
real_player = app_module.VideoPlayer
keep = []


def player_factory(**kwargs):
    player = real_player(**kwargs)
    timer = QTimer(player)
    timer.setInterval(2)

    def poll():
        if started.is_set():
            timer.stop()
            print(f"CHILD: 닫기 예약 {delay_ms}ms", flush=True)
            QTimer.singleShot(delay_ms, player.close)

    timer.timeout.connect(poll)
    timer.start()
    keep.append(timer)
    QTimer.singleShot(15000, player.close)
    return player


app_module.VideoPlayer = player_factory
code = app_module.launch([sys.argv[0]])
print(f"CHILD: launch 끝 {code}", flush=True)
sys.exit(code)
'''


@mac_only
def test_launch_waits_for_decoder_warmup_thread_before_returning(tmp_path):
    """결정적: 깨우기 스레드가 도는 중에 창을 닫아도 launch는 그 스레드가 끝난 뒤에 돌아감('깨우기 끝'이 'launch 끝 0'보다 먼저), 종료 코드 0.
    자식은 색 설정 기본(켬)으로 돎 — run_child가 YESONCHECK_*를 지움."""
    code, out, report = run_child(tmp_path, "unused", child=SLOW_WARMUP_CHILD)
    lines = out.splitlines()
    assert WARM_START in lines, report
    assert WARM_END in lines, report
    assert "CHILD: launch 끝 0" in lines, report
    assert lines.index(WARM_END) < lines.index("CHILD: launch 끝 0"), report
    assert code == 0, report


@mac_only
@pytest.mark.parametrize("delay_ms", [60, 100])
@pytest.mark.parametrize("attempt", range(3))
def test_closing_during_real_decoder_warmup_exits_cleanly(tmp_path, delay_ms, attempt):
    """진짜 충돌의 회귀(고치기 전 이 Mac: 60·100ms에서 10/10이 −4): 진짜 디코더 미리 깨우기가 시작된 뒤 delay_ms에 닫아도 종료 코드 0.
    기계에 따라 시간이 겹치지 않아 통과할 수 있음 — 결정적 보증은 위 시험."""
    pytest.importorskip("AVFoundation")
    code, out, report = run_child(tmp_path, str(delay_ms), child=REAL_WARMUP_CHILD)
    assert f"CHILD: 닫기 예약 {delay_ms}ms" in out, report
    assert "CHILD: launch 끝 0" in out, report
    assert code == 0, report


# --- LutCache.join_prebuild ---------------------------------------------------------------------------------------------------------


def test_join_prebuild_waits_for_job_and_after_and_names_what_is_left():
    cache = mac_color.LutCache()
    release_job, release_after = threading.Event(), threading.Event()
    thread = cache.start_prebuild(lambda _cache: release_job.wait(5), after=lambda: release_after.wait(5))
    assert cache.join_prebuild(0.05) == [thread.name]
    release_job.set()
    # job이 끝나도 after(디코더 미리 깨우기 자리)가 도는 동안은 남음 — '끝남'(get이 기다리는 것)과 다름
    assert cache.join_prebuild(0.05) == [thread.name]
    release_after.set()
    assert cache.join_prebuild(5) == []
    assert not thread.is_alive()


def test_join_prebuild_includes_threads_detached_by_clear():
    cache = mac_color.LutCache()
    release = threading.Event()
    old = cache.start_prebuild(lambda _cache: release.wait(5))
    cache.clear()  # 떼어 냄 — 기다리지 않음
    new = cache.start_prebuild(lambda _cache: release.wait(5))
    started = time.monotonic()
    left = cache.join_prebuild(0.2)
    assert sorted(left) == sorted([old.name, new.name])
    assert time.monotonic() - started < 2
    release.set()
    assert cache.join_prebuild(5) == []


def test_join_prebuild_includes_detached_thread_running_after():
    """clear()가 떼어 낸 스레드는 job이 끝나면 _detached에서 빠지지만 after는 그 뒤에 돎 — 그것도 기다림."""
    cache = mac_color.LutCache()
    release = threading.Event()
    old = cache.start_prebuild(lambda _cache: None, after=lambda: release.wait(5))
    cache.clear()
    cache.start_prebuild(lambda _cache: None)
    assert cache.join_prebuild(0.2) == [old.name]
    release.set()
    assert cache.join_prebuild(5) == []


def test_join_prebuild_without_any_prebuild_is_immediate():
    assert mac_color.LutCache().join_prebuild(0) == []


# --- mac_native_source의 뒤 스레드 등록부 ------------------------------------------------------------------------------------------


def test_registry_joins_tracked_threads_and_names_what_is_left():
    from yesoncheck import mac_native_source

    release = threading.Event()
    thread = threading.Thread(target=release.wait, args=(5,), name="native-vt-reader-test", daemon=True)
    mac_native_source._track(thread)
    assert "native-vt-reader-test" not in mac_native_source.join_background_threads(0)  # 시작 전에는 없음
    thread.start()
    assert "native-vt-reader-test" in mac_native_source.join_background_threads(0.05)
    release.set()
    assert "native-vt-reader-test" not in mac_native_source.join_background_threads(5)


def test_registry_does_not_keep_finished_threads_alive():
    import gc
    import weakref

    from yesoncheck import mac_native_source

    thread = threading.Thread(target=lambda: None, daemon=True)
    mac_native_source._track(thread)
    thread.start()
    thread.join()
    ref = weakref.ref(thread)
    del thread
    gc.collect()
    assert ref() is None


def test_prep_thread_is_registered(monkeypatch):
    """미리 띄우기 스레드(_schedule_prep)가 등록부에 들어감 — PyObjC 없이: 본문(_prep_main)을 Event 기다리기로 바꿔치기."""
    from yesoncheck import mac_native_source

    release = threading.Event()
    monkeypatch.setattr(mac_native_source, "_prep_main", lambda _ref, _n, _cancel: release.wait(5))
    class _Capture(types.SimpleNamespace):  # weakref.ref(self)를 받는 자리 — SimpleNamespace 그대로는 약한 참조가 안 됨
        pass

    capture = _Capture(_lock=threading.Lock(), _session=object(), _fetcher=object(), _prep_cancel=None, _path="x.mov")
    mac_native_source.NativeVTCapture._schedule_prep(capture, 7)
    try:
        assert f"{mac_native_source.NATIVE_PREP_THREAD}-7" in mac_native_source.join_background_threads(0.05)
    finally:
        release.set()
    assert f"{mac_native_source.NATIVE_PREP_THREAD}-7" not in mac_native_source.join_background_threads(5)


def test_reader_thread_is_registered_and_leaves_after_release(tmp_path):
    """진짜 NativeVTCapture(PyObjC 환경만): 읽기 스레드가 등록되고 release 뒤(기다리지 않음) 등록부 기다림으로 끝남."""
    pytest.importorskip("AVFoundation")
    from tests import prores_clips
    from yesoncheck import mac_native_source
    from yesoncheck.movie_pipe_source import probe_movie

    path = str(tmp_path / "n.mov")
    prores_clips.make_numbered_clip(path, count=30, color="bt709")
    before = set(mac_native_source._BACKGROUND)  # 앞 시험이 남긴 스레드는 보지 않음 — 이 캡처의 스레드만 단언
    capture = mac_native_source.NativeVTCapture(path, probe_movie(path))
    try:
        mine = [thread for thread in mac_native_source._BACKGROUND
                if thread not in before and thread.name.startswith(mac_native_source.NATIVE_READER_THREAD)]
        assert mine and all(thread.is_alive() for thread in mine)
    finally:
        capture.release()
    for thread in mine:
        thread.join(10)  # release()는 기다리지 않음 — 읽기 스레드가 스스로 끝남
        assert not thread.is_alive()
    left = mac_native_source.join_background_threads(0)
    assert not any(thread.name in left for thread in mine)


# --- app.finish_native_threads -----------------------------------------------------------------------------------------------------


class _Exited(Exception):
    pass


def _fake_exit(calls):
    def fake(code):
        calls.append(code)
        raise _Exited(code)
    return fake


def _isolate_globals(monkeypatch):
    """전역 mac_color.LUTS와 mac_native_source의 등록부를 새것으로 — 같은 프로세스의 앞 시험이 남긴 스레드가 기다림·기록·개수에 섞이지 않게."""
    import weakref

    from yesoncheck import mac_native_source

    cache = mac_color.LutCache()
    monkeypatch.setattr(mac_color, "LUTS", cache)
    monkeypatch.setattr(mac_native_source, "_BACKGROUND", weakref.WeakSet())
    return cache


def test_finish_native_threads_does_nothing_off_macos(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.delitem(sys.modules, "yesoncheck.mac_native_source", raising=False)
    monkeypatch.setattr(mac_color.LUTS, "join_prebuild", lambda _t: pytest.fail("macOS 밖에서 불림"))
    app_module.finish_native_threads(app_module.NATIVE_EXIT_WAIT_S)
    assert "yesoncheck.mac_native_source" not in sys.modules


@mac_only
def test_finish_native_threads_does_not_import_native_source(monkeypatch, capsys):
    monkeypatch.setattr(mac_color, "LUTS", mac_color.LutCache())  # 앞 시험이 남긴 미리 만들기 스레드를 기다리거나 기록하지 않게
    monkeypatch.delitem(sys.modules, "yesoncheck.mac_native_source", raising=False)
    calls = []
    monkeypatch.setattr(app_module.os, "_exit", _fake_exit(calls))
    app_module.finish_native_threads(app_module.NATIVE_EXIT_WAIT_S)
    assert "yesoncheck.mac_native_source" not in sys.modules
    assert calls == []
    assert "[닫기]" not in capsys.readouterr().out  # 기다릴 것이 없으면 기록 없음


@mac_only
def test_finish_native_threads_forces_exit_when_a_thread_does_not_end(monkeypatch, capsys):
    from yesoncheck import mac_native_source

    _isolate_globals(monkeypatch)  # '1개가 …' 개수·이름을 정확히 봄
    release = threading.Event()
    thread = threading.Thread(target=release.wait, args=(10,), name="native-vt-reader-stuck", daemon=True)
    mac_native_source._track(thread)
    thread.start()
    calls = []
    monkeypatch.setattr(app_module.os, "_exit", _fake_exit(calls))
    try:
        with pytest.raises(_Exited):
            app_module.finish_native_threads(0.2)
    finally:
        release.set()
    assert calls == [0]
    out = capsys.readouterr().out
    assert "[닫기] 네이티브 작업 스레드 1개가 0.2초 안에 끝나지 않아 강제로 종료합니다: native-vt-reader-stuck" in out


@mac_only
def test_finish_native_threads_logs_a_long_wait(monkeypatch, capsys):
    from yesoncheck import mac_native_source

    _isolate_globals(monkeypatch)
    thread = threading.Thread(target=time.sleep, args=(0.4,), name="native-vt-prep-slow", daemon=True)
    mac_native_source._track(thread)
    thread.start()
    calls = []
    monkeypatch.setattr(app_module.os, "_exit", _fake_exit(calls))
    app_module.finish_native_threads(app_module.NATIVE_EXIT_WAIT_S)
    assert calls == []
    assert "[닫기] 네이티브 작업 스레드를 기다림: " in capsys.readouterr().out


@mac_only
def test_finish_native_threads_waits_for_the_prebuild_thread(monkeypatch):
    cache = _isolate_globals(monkeypatch)  # 등록부도 새것 — 앞 시험의 네이티브 스레드가 기다림·강제 종료에 섞이지 않게
    thread = cache.start_prebuild(lambda _cache: time.sleep(0.3))
    calls = []
    monkeypatch.setattr(app_module.os, "_exit", _fake_exit(calls))
    app_module.finish_native_threads(app_module.NATIVE_EXIT_WAIT_S)
    assert not thread.is_alive()
    assert calls == []


# --- 4K H.264 메모리 캐시의 채움 스레드 (Task 6) ---------------------------------------------------------------------------------


def test_fill_thread_is_registered():
    """채움 스레드(CacheFiller — 캡처가 track=_track을 넘김)가 등록부에 들어감 — PyObjC 없이: 세션 공장이 Event를 기다림."""
    from yesoncheck import mac_native_source, native_cache_filler
    from yesoncheck.native_frame_store import NativeFrameStore

    release = threading.Event()
    opened = threading.Event()

    def open_session(_start):
        opened.set()
        release.wait(5)
        raise RuntimeError("시험: 세션을 열지 않음")

    store = NativeFrameStore(1, 10, "x.mp4")
    store.set_share(10)
    tags = native_cache_filler.SessionTags("frame", "end", "failed", "timeout", "stopped")
    filler = native_cache_filler.CacheFiller(store, open_session, types.SimpleNamespace(idle_for=lambda: 10.0), "x.mp4",
                                             tags=tags, track=mac_native_source._track)
    filler.start()
    name = f"{native_cache_filler.FILL_THREAD_NAME}-x.mp4"
    try:
        assert opened.wait(5)
        assert name in mac_native_source.join_background_threads(0.05)
    finally:
        filler.stop()
        release.set()
    assert name not in mac_native_source.join_background_threads(5)


# 앱을 GL 창으로 띄워 sys.argv[2]의 (4K 아닌) H.264를 네이티브로 열고, 기준 폭 1·YESONCHECK_MAC_H264_CACHE=50으로 A의 보관을 켬 — 채움 스레드의 put을 느리게 해
# '채우는 중'을 만든 뒤 창을 닫음. 채움 스레드와 그 리더 스레드가 끝나기 전에 인터프리터 정리에 들어가면 종료 충돌(2026-12-04)
FILLING_CHILD = r'''
import faulthandler, os, sys, threading, time
faulthandler.enable()
sys.path.insert(0, sys.argv[1])
os.environ["YESONCHECK_MAC_H264_CACHE"] = "50"
os.environ["YESONCHECK_VIEWPORT"] = "gl"  # H.264는 색이 걸린 GL 스트림 아이템 창에서만 네이티브 (mac_native_gate ⑦′) — 화면 없는 Qt라 강제
clip = sys.argv[2]
from PyQt5.QtCore import QTimer
from yesoncheck import app as app_module, h264_cache_rules, native_frame_store

h264_cache_rules.TARGET_MIN_WIDTH = 1
real_put = native_frame_store.NativeFrameStore.put


def slow_put(self, n, frame):
    if threading.current_thread().name.startswith("native-vt-fill"):
        time.sleep(0.02)
    return real_put(self, n, frame)


native_frame_store.NativeFrameStore.put = slow_put
real_player = app_module.VideoPlayer
keep = []


def player_factory(**kwargs):
    player = real_player(**kwargs)
    timer = QTimer(player)
    timer.setInterval(5)
    state = {"started": False}

    def poll():
        cap = player.cap_a
        if cap is None:
            return
        if not state["started"]:
            if not hasattr(cap, "start_memory_cache"):
                print(f"CHILD: 네이티브가 아님 {type(cap).__name__}", flush=True)
                timer.stop()
                player.close()
                return
            cap.start_memory_cache()
            state["started"] = True
            return
        filler = cap.memory_filler
        if filler is not None and filler.state == "filling" and filler.fill_count >= 3:
            timer.stop()
            print(f"CHILD: 채우는 중 닫기 {filler.fill_count}", flush=True)
            player.close()

    timer.timeout.connect(poll)
    timer.start()
    keep.append(timer)
    QTimer.singleShot(30000, player.close)
    return player


app_module.VideoPlayer = player_factory
code = app_module.launch([sys.argv[0], clip])
print(f"CHILD: launch 끝 {code}", flush=True)
sys.exit(code)
'''


@mac_only
def test_exit_while_filling_is_clean(tmp_path):
    """채우는 도중 창을 닫아도 종료 코드 0, 채움 시작 줄이 있고 '[닫기] … 강제로 종료' 줄 없음(채움 스레드가 등록부로 기다려짐)."""
    pytest.importorskip("AVFoundation")
    from tests import prores_clips

    clip = str(tmp_path / "fill.mp4")
    prores_clips.make_numbered_h264(clip, count=200, gop=48)
    code, out, report = run_child(tmp_path, clip, child=FILLING_CHILD)
    assert "[H.264 메모리] 채움 시작: " in out, report
    assert "CHILD: 채우는 중 닫기" in out, report
    assert "CHILD: launch 끝 0" in out, report
    assert "강제로 종료" not in out, report
    assert code == 0, report


# --- 보관이 뺀 프레임을 놓는 스레드 (측정 뒤 F1 — mac_native_source._dispose_frames) --------------------------------------------------


class _Handle:
    """놓일 때 그 스레드의 이름을 적는 가짜 프레임."""

    def __init__(self, died):
        self.died = died

    def __del__(self):
        self.died.append(threading.current_thread().name)


def _dispose_threads():
    from yesoncheck import mac_native_source

    return [thread.name for thread in threading.enumerate() if thread.name.startswith(mac_native_source.NATIVE_DISPOSE_THREAD)]


def test_dispose_hands_a_big_batch_to_a_tracked_thread(monkeypatch):
    """보관이 뺀 프레임이 문턱보다 많으면 부른 스레드가 아니라 짧은 데몬 스레드 native-vt-dispose-<장수>에서 놓임 — 스레드는 등록부
    (_track)에 올라 앱이 끝날 때 기다려지고(join_background_threads), 다 놓으면 끝남. PyObjC 없이: 본문 앞에 문을 둬 '부른 스레드에서는
    하나도 놓지 않음'을 봄. 깨지는 변경: 그 자리에서 놓음(4K 540장이면 GUI 스레드에서 1.1초) / 등록부에 올리지 않음(종료 충돌)."""
    from yesoncheck import mac_native_source

    died = []
    gate = threading.Event()
    real_main = mac_native_source._dispose_main

    def gated(frames):
        gate.wait(5)
        real_main(frames)

    monkeypatch.setattr(mac_native_source, "_dispose_main", gated)
    frames = [_Handle(died) for _ in range(10)]
    mac_native_source._dispose_frames(frames)
    del frames
    name = f"{mac_native_source.NATIVE_DISPOSE_THREAD}-10"
    try:
        assert died == []
        assert name in mac_native_source.join_background_threads(0.05)
    finally:
        gate.set()
    assert name not in mac_native_source.join_background_threads(5)
    assert died == [name] * 10


def test_dispose_releases_a_small_batch_in_place():
    """문턱(DISPOSE_INLINE_MAX) 이하의 목록은 스레드를 띄우지 않고 그 자리에서 놓음(스레드를 띄우는 것보다 쌈)."""
    from yesoncheck import mac_native_source

    died = []
    frames = [_Handle(died) for _ in range(mac_native_source.DISPOSE_INLINE_MAX)]
    mac_native_source._dispose_frames(frames)
    assert frames == [] and died == [threading.current_thread().name] * mac_native_source.DISPOSE_INLINE_MAX
    assert _dispose_threads() == []


def test_dispose_falls_back_in_place_when_the_thread_cannot_start(monkeypatch, capsys):
    """놓기 스레드를 띄우지 못하면(자원 고갈 — RuntimeError: can't start new thread) 예외를 내지 않고 그 자리에서 놓고 기록(stderr)
    한 줄 + 트레이스백. 깨지는 변경: 예외가 read·release 밖으로 나감 / 프레임을 쥔 채 남음 / 조용히 넘어감."""
    from yesoncheck import mac_native_source

    class Unstartable:
        name = "native-vt-dispose-5"

        def start(self):
            raise RuntimeError("시험: can't start new thread")

        def is_alive(self):
            return False

    monkeypatch.setattr(mac_native_source, "_track", lambda _thread, **_kwargs: Unstartable())
    died = []
    frames = [_Handle(died) for _ in range(5)]
    mac_native_source._dispose_frames(frames)
    assert frames == [] and died == [threading.current_thread().name] * 5
    err = capsys.readouterr().err
    assert err.count("[H.264 메모리] 보관에서 뺀 프레임 5장을 놓을 스레드를 시작하지 못해 그 자리에서 놓음") == 1, err
    assert "Traceback" in err and "RuntimeError: 시험: can't start new thread" in err


def test_dispose_does_not_wait_forever_for_the_registry_lock(capsys):
    """등록부 잠금이 잡힌 채여도 놓기는 끝없이 기다리지 않음 — 잠깐(DISPOSE_TRACK_WAIT_S) 기다린 뒤 그 자리에서 놓고 기록 한 줄.
    왜: 놓기는 버려진 캡처의 GC finalizer에서도 불리는데, 순환 GC는 아무 할당에서나 돌므로 이 스레드가 등록부 잠금을 쥔 채(다른 뒤
    스레드를 등록하는 도중) 그 finalizer가 불릴 수 있음 — 다시 들어갈 수 없는 잠금이라 그대로 기다리면 영영 멈춤. 다른 스레드가 쥔
    것으로 흉내 냄(기다리는 쪽에서 보면 같음). 깨지는 변경: 놓기 스레드를 등록할 때 잠금을 한도 없이 기다림."""
    from yesoncheck import mac_native_source

    died = []
    frames = [_Handle(died) for _ in range(6)]
    worker = threading.Thread(target=mac_native_source._dispose_frames, args=(frames,), name="dispose-caller", daemon=True)
    with mac_native_source._BACKGROUND_LOCK:
        worker.start()
        worker.join(5)
        stuck = worker.is_alive()
    worker.join(5)
    assert not stuck, "놓기가 등록부 잠금을 한도 없이 기다림"
    assert frames == [] and died == ["dispose-caller"] * 6
    err = capsys.readouterr().err
    assert err.count("[H.264 메모리] 보관에서 뺀 프레임 6장을 놓을 스레드를 시작하지 못해 그 자리에서 놓음") == 1, err
    assert "등록부의 잠금" in err


def test_dispose_in_place_and_quiet_when_interpreter_is_ending(monkeypatch, capsys):
    """인터프리터가 끝나는 중(_interpreter_ending — atexit의 GC 길)이면 스레드를 띄우지 않고 그 자리에서, 기록 없이 — 그때 띄운 스레드는
    아무도 기다리지 않음(종료 충돌)."""
    from yesoncheck import mac_native_source

    monkeypatch.setattr(mac_native_source, "_interpreter_ending", lambda: True)
    died = []
    frames = [_Handle(died) for _ in range(8)]
    mac_native_source._dispose_frames(frames)
    assert frames == [] and died == [threading.current_thread().name] * 8
    assert _dispose_threads() == []
    captured = capsys.readouterr()
    assert captured.err == "" and captured.out == ""


# 인터프리터가 끝날 때(weakref.finalize의 atexit 길 — release 없이 남은 캡처의 보관이 닫히는 길)에 불린 _dispose_frames가 스레드를
# 띄우지 않고 그 자리에서 놓는지: 놓인 스레드 이름·놓기 스레드 수를 찍음
ATEXIT_DISPOSE_CHILD = r'''
import sys, threading, weakref
sys.path.insert(0, sys.argv[1])
from yesoncheck import mac_native_source

died = []


class Handle:
    def __del__(self):
        died.append(threading.current_thread().name)


class Owner:
    pass


def close(batch):
    ending = mac_native_source._interpreter_ending()
    mac_native_source._dispose_frames(batch)
    threads = [t.name for t in threading.enumerate() if t.name.startswith(mac_native_source.NATIVE_DISPOSE_THREAD)]
    print(f"CHILD: ending={ending} died={sorted(set(died))}x{len(died)} threads={threads}", flush=True)


assert mac_native_source._interpreter_ending() is False
owner = Owner()
frames = [Handle() for _ in range(10)]
weakref.finalize(owner, close, frames)
del frames
'''


def test_dispose_at_interpreter_exit_runs_in_place(tmp_path):
    """새 프로세스: 끝날 때의 finalizer 길에서 _interpreter_ending()이 참이고 10장이 스레드 없이 그 자리(MainThread)에서 놓임. 돌아가는
    동안에는 거짓(위 시험들이 스레드 길을 탐). 세 플랫폼."""
    code, out, report = run_child(tmp_path, "-", child=ATEXIT_DISPOSE_CHILD)
    assert "CHILD: ending=True died=['MainThread']x10 threads=[]" in out, report
    assert code == 0, report


# 앱을 GL 창으로 띄워 sys.argv[2]의 H.264를 네이티브로 열고 보관을 끝까지 채운 뒤(상태 full — 200장) 창을 닫음. 보관의 프레임은 놓기
# 스레드가 놓고(본문을 감싸 시작·끝을 찍음), launch가 그 스레드를 기다린 뒤 돌아가야 함('놓기 끝'이 'launch 끝'보다 앞)
FULL_STORE_CHILD = r'''
import faulthandler, os, sys, threading, time
faulthandler.enable()
sys.path.insert(0, sys.argv[1])
os.environ["YESONCHECK_MAC_H264_CACHE"] = "50"
os.environ["YESONCHECK_VIEWPORT"] = "gl"  # H.264는 색이 걸린 GL 스트림 아이템 창에서만 네이티브 (mac_native_gate ⑦′) — 화면 없는 Qt라 강제
clip = sys.argv[2]
from PyQt5.QtCore import QTimer
from yesoncheck import app as app_module, h264_cache_rules, mac_native_source

h264_cache_rules.TARGET_MIN_WIDTH = 1
real_dispose_main = mac_native_source._dispose_main


def logged_dispose_main(frames):
    count = len(frames)
    print(f"CHILD: 놓기 시작 {count}장 {threading.current_thread().name}", flush=True)
    real_dispose_main(frames)
    print(f"CHILD: 놓기 끝 {count}장", flush=True)


mac_native_source._dispose_main = logged_dispose_main
real_player = app_module.VideoPlayer
keep = []


def player_factory(**kwargs):
    player = real_player(**kwargs)
    timer = QTimer(player)
    timer.setInterval(5)
    state = {"started": False}

    def poll():
        cap = player.cap_a
        if cap is None:
            return
        if not state["started"]:
            if not hasattr(cap, "start_memory_cache"):
                print(f"CHILD: 네이티브가 아님 {type(cap).__name__}", flush=True)
                timer.stop()
                player.close()
                return
            cap.start_memory_cache()
            state["started"] = True
            return
        filler, store = cap.memory_filler, cap.memory_cache
        if filler is not None and filler.state == "full":
            timer.stop()
            print(f"CHILD: 꽉 찬 보관을 쥔 채 닫기 {len(store)}장", flush=True)
            player.close()

    timer.timeout.connect(poll)
    timer.start()
    keep.append(timer)
    QTimer.singleShot(30000, player.close)
    return player


app_module.VideoPlayer = player_factory
code = app_module.launch([sys.argv[0], clip])
print(f"CHILD: launch 끝 {code}", flush=True)
sys.exit(code)
'''


@mac_only
def test_exit_with_full_store_is_clean(tmp_path):
    """꽉 찬 보관(200장)을 쥔 채 창을 닫아도 종료 코드 0·'강제로 종료' 없음 — 보관의 프레임은 놓기 스레드(native-vt-dispose-…)가 놓고,
    launch는 그 스레드가 끝난 뒤에 돌아감(등록부로 기다림 — 인터프리터 정리 전에 PyObjC의 잠금 풀기가 끝나 있어야 함)."""
    pytest.importorskip("AVFoundation")
    from tests import prores_clips

    clip = str(tmp_path / "full.mp4")
    prores_clips.make_numbered_h264(clip, count=200, gop=48)
    code, out, report = run_child(tmp_path, clip, child=FULL_STORE_CHILD)
    assert "CHILD: 꽉 찬 보관을 쥔 채 닫기 200장" in out, report
    assert "CHILD: 놓기 시작 200장 native-vt-dispose-200" in out, report
    assert "CHILD: launch 끝 0" in out, report
    assert out.index("CHILD: 놓기 끝 200장") < out.index("CHILD: launch 끝 0"), report
    assert "강제로 종료" not in out, report
    assert code == 0, report
