"""4K H.264 메모리 — 같은 파일을 다시 열면 올려 둔 프레임을 넘겨받음 (2026-12-09 — 사용자 보고: 사이드바에서 같은 파일을 다시 누를 때마다
메모리에 다시 올림).

정한 것(짧은 설계 2026-12-09): open_file은 그대로 다시 엶(첫 프레임·주석·소리). 바뀌는 것은 보관의 수명뿐 — 옛 캡처를 놓을 때 새 캡처와
열쇠(native_store_handover.handover_key — 정규화한 경로·연 때의 FileStamp·장수·크기·한 장 바이트·번호 속도·코덱)가 같으면 보관을 닫지 않고
맡김, 새 캡처의 start_memory_cache(첫 그림 뒤 Qt 차례)가 넘겨받아 새 채움기로 모자란 장만 채움. 넘겨받지 않은 맡김은 그 열기 다음 Qt 차례에
닫음, 창을 닫을 때도. 다른 파일·파이프/cv2로 연 영상·바뀐 파일은 지금처럼 그 자리에서 닫음.

진짜 캡처(번호 H.264 320×180 96장, GOP 48 — 기준 폭 1로 대상)를 플레이어의 열기 길(open_file)로 본다 — PyObjC가 없으면 이 파일은 건너뜀
(순수 규칙·맡김 자리·채움기의 '옛 채움기 기다리기'는 tests/test_native_store_handover.py가 세 플랫폼에서). 정답은 늘 그린 번호, 어느
보관인지는 객체 동일성. 기다림은 조건으로(wait_until — Qt 이벤트를 돌림).
"""
import gc
import os
import shutil
import sys
import threading
import weakref

import pytest

AVFoundation = pytest.importorskip("AVFoundation", reason="PyObjC 없음 — 네이티브 캡처 시험은 Mac lock을 설치한 환경에서")

from tests import prores_clips  # noqa: E402
from tests.conftest import write_test_video  # noqa: E402
from tests.native_fakes import new_player  # noqa: E402,F401 (new_player: 픽스처)
from tests.test_mac_app_events import wait_until  # noqa: E402
from tests.test_native_fast_seek import POS, caps, number_of  # noqa: E402,F401 (caps: 픽스처)
from tests.test_work_paths_ui import make_config  # noqa: E402
from yesoncheck import (error_window, frame_cache_budget, h264_cache_rules, mac_h264_cache, mac_native_gate,  # noqa: E402
                        native_cache_filler)
from yesoncheck.native_frame_store import REGISTRY  # noqa: E402
from yesoncheck.player_color import PlayerColorMixin  # noqa: E402

COUNT = 96
GIB = 2 ** 30
PREFIX = mac_h264_cache.LOG_PREFIX
WAIT_S = 30


@pytest.fixture(scope="module")
def numbered_h264(tmp_path_factory):
    path = str(tmp_path_factory.mktemp("keep_same_file") / "h48.mp4")
    prores_clips.make_numbered_h264(path, count=COUNT, gop=48)
    return path


@pytest.fixture
def clips(numbered_h264, tmp_path):
    """시험마다 새 복사본 둘(x·y — 내용은 같고 경로가 다름; copy2라 고친 때도 원본 그대로) → dict(x=…, y=…)."""
    made = {}
    for name in ("x", "y"):
        path = str(tmp_path / f"{name}.mp4")
        shutil.copy2(numbered_h264, path)
        made[name] = path
    return made


@pytest.fixture(autouse=True)
def _fresh_registry_and_slot(qapp):
    """장부를 시험마다 비우고, 끝에서 Qt 차례를 돌린 뒤 맡김 자리가 비었는지 봄(맡김이 한 Qt 차례보다 오래 살지 않음)."""
    REGISTRY.reset_for_tests()
    yield
    for _ in range(5):
        qapp.processEvents()
    handover = sys.modules.get("yesoncheck.native_store_handover")
    if handover is not None:
        left = handover.SLOT.parked()
        handover.SLOT.close_all("시험 끝")
        assert left == [], f"맡김 자리에 남은 보관: {left}"
    REGISTRY.reset_for_tests()


@pytest.fixture
def world(h264_cache_auto, new_player, dialogs, tmp_path, monkeypatch, qapp):  # noqa: F811 (new_player: 픽스처)
    """진짜 네이티브 캡처를 open_file로 여는 창 — 대상 문턱 1·색이 걸린 창처럼 H.264를 네이티브로(tests/test_h264_cache_player.py의
    test_closing_b_doubles_a_share_without_player_hook와 같은 바꿔치기), 메모리 10GiB(20% = 2GiB — 96장 전체가 몫에 듦)·여유 0,
    채움기는 붙잡아 둠(쉬는 때 기준을 크게 — fill()로 풂). → SimpleNamespace(player, windows, fill(), hold(), ram(total))."""
    from types import SimpleNamespace

    from yesoncheck import player_playback

    monkeypatch.setattr(h264_cache_rules, "TARGET_MIN_WIDTH", 1)
    monkeypatch.setattr(native_cache_filler, "IDLE_FILL_DELAY_S", 1e9)
    monkeypatch.setattr(frame_cache_budget, "FULL_CACHE_HEADROOM_BYTES", 0)
    ram = {"total": 10 * GIB}
    monkeypatch.setattr(frame_cache_budget, "memory_snapshot", lambda: (ram["total"], 10 * GIB))
    monkeypatch.setattr(player_playback, "native_wanted", lambda: True)
    colour = {"codecs": mac_native_gate.COLOR_CODECS}
    monkeypatch.setattr(PlayerColorMixin, "_color_native_codecs", lambda self: colour["codecs"])
    windows = []
    monkeypatch.setattr(error_window, "show_window", lambda text: windows.append(text))
    player = new_player(make_config(str(tmp_path / "config"), {}))

    def fill():
        monkeypatch.setattr(native_cache_filler, "IDLE_FILL_DELAY_S", 0.05)

    def hold():
        monkeypatch.setattr(native_cache_filler, "IDLE_FILL_DELAY_S", 1e9)

    def set_ram(total):
        ram["total"] = total

    def colour_off():
        colour["codecs"] = ()

    return SimpleNamespace(player=player, windows=windows, fill=fill, hold=hold, ram=set_ram, colour_off=colour_off, dialogs=dialogs)


def open_with_store(player, side, path):
    """open_file → 첫 그림 뒤 Qt 차례에서 붙은 보관을 기다림 → (캡처, 보관)."""
    assert player.open_file(side, path) is True
    cap = player.cap_a if side == "A" else player.cap_b
    assert type(cap).__name__ == "NativeVTCapture"
    wait_until(lambda: cap.memory_cache is not None, WAIT_S)
    return cap, cap.memory_cache


def read_forward(cap, count):
    """이어 읽기 count번 — 리더에서 꺼낸 프레임이 보관에도 들어감(STORE_READER_FRAMES). 번호 확인."""
    for _ in range(count):
        ok, frame = cap.read()
        assert ok
        number_of(frame)


def assert_numbers(store):
    for n in store.indices():
        assert number_of(store.get(n)) == n


def filler_done(cap):
    filler = cap.memory_filler
    return filler is not None and filler.state == "full"


# ---------------------------------------------------------------- 1. 같은 파일을 다시 열면 넘겨받음

def test_same_file_reopen_takes_over_partly_filled_store(world, clips, capsys):
    """30장 올린 뒤 사이드바처럼 같은 파일을 다시 open_file → 새 캡처의 보관이 옛 보관 그 객체(새로 만들지 않음)·장수가 줄지 않음·장부 하나,
    기록 '이어받음: 30장'. 채움기를 풀면 새 채움기는 모자란 66장만 채우고(fill_count) 0..95 모두 그린 번호 = 번호. 옛 캡처가 GC돼도
    넘겨받은 보관은 닫히지 않음(옛 GC 길을 뗌). 깨지는 변경(2.4.0): release가 보관을 닫고 새 캡처가 빈 보관을 새로 만듦."""
    player = world.player
    old, store = open_with_store(player, "A", clips["x"])
    read_forward(old, 30)
    assert len(store) == 30
    capsys.readouterr()

    assert player.open_file("A", clips["x"]) is True
    new = player.cap_a
    assert new is not old
    wait_until(lambda: new.memory_cache is not None, WAIT_S)
    assert new.memory_cache is store, "같은 파일인데 새 보관을 만들었습니다"
    assert not store.closed and len(store) == 30 and REGISTRY.live() == 1
    assert f"{PREFIX} 이어받음: 30장" in capsys.readouterr().out
    del old
    gc.collect()
    assert not store.closed  # 옛 캡처의 GC 길이 넘긴 보관을 닫지 않음

    world.fill()
    wait_until(lambda: filler_done(new), WAIT_S)
    assert store.indices() == list(range(COUNT))
    assert new.memory_filler.fill_count == COUNT - 30  # 모자란 장만
    assert_numbers(store)
    assert world.windows == [] and world.dialogs.criticals == []


def test_same_file_reopen_of_full_store_refills_nothing(world, clips, capsys):
    """다 채운 뒤 다시 열기 → 같은 보관(96장 그대로), 새 채움기는 한 장도 넣지 않고(fill_count 0) '채움 시작' 줄도 없음."""
    player = world.player
    world.fill()
    old, store = open_with_store(player, "A", clips["x"])
    wait_until(lambda: filler_done(old), WAIT_S)
    assert len(store) == COUNT
    capsys.readouterr()

    assert player.open_file("A", clips["x"]) is True
    new = player.cap_a
    wait_until(lambda: filler_done(new), WAIT_S)
    assert new.memory_cache is store and len(store) == COUNT and new.memory_filler.fill_count == 0
    out = capsys.readouterr().out
    assert f"{PREFIX} 이어받음: {COUNT}장" in out and "채움 시작" not in out
    assert_numbers(store)


def test_window_mode_reopen_moves_window_to_frame_zero(world, clips):
    """창 모드(한도 < 파일): 뒤쪽에서 창을 잡고 올린 뒤 다시 열면 넘겨받은 보관의 위치가 새 캡처의 자리(0)로 가고, 채움기가 기존 규칙
    (rewindow)대로 창을 0 둘레로 옮겨 채움 — 창 밖은 놓고, 남은 장도 모두 그린 번호."""
    player = world.player
    old, store = open_with_store(player, "A", clips["x"])
    capacity = 40
    world.ram(int(capacity * store.frame_bytes / 0.2) + 1)  # 20% 몫 = 40장
    REGISTRY.refresh()
    assert store.capacity == capacity
    assert old.set(POS, 70)
    read_forward(old, 1)
    assert store.rewindow_if_needed() is True  # 70 둘레로 (쉬는 때 채움기가 하는 일을 지금)
    read_forward(old, 5)  # 71..75 — 리더 프레임이 새 창에 듦
    held = store.indices()
    assert held and min(held) > 40 and 0 not in range(*store.window)

    assert player.open_file("A", clips["x"]) is True
    new = player.cap_a
    wait_until(lambda: new.memory_cache is not None, WAIT_S)
    assert new.memory_cache is store and store.position == 0
    assert h264_cache_rules.needs_new_window(0, store.window, COUNT)
    world.fill()
    wait_until(lambda: store.window.start == 0 and filler_done(new), WAIT_S)
    assert store.indices() == list(range(0, store.window.end)) and store.window.end <= capacity
    assert_numbers(store)


# ---------------------------------------------------------------- 2. 다른 파일·파이프/cv2로 열면 지금처럼 비움

def test_other_file_closes_store_at_once(world, clips):
    """다른 파일(같은 내용·다른 경로)을 A로 열면 open_file이 돌아왔을 때 이미 옛 보관이 닫혀 있음(지금처럼 — 맡기지 않음): 비었고 장부에서
    빠졌고 뺀 30장은 보관의 놓기(dispose)로 넘어감. 새 A는 새 보관."""
    player = world.player
    old, store = open_with_store(player, "A", clips["x"])
    read_forward(old, 30)
    disposed = []
    real_dispose = store._dispose
    store._dispose = lambda frames: (disposed.append(len(frames)), real_dispose(frames))
    assert player.open_file("A", clips["y"]) is True
    assert store.closed and len(store) == 0 and disposed == [30]
    assert REGISTRY.live() == 0
    new = player.cap_a
    wait_until(lambda: new.memory_cache is not None, WAIT_S)
    assert new.memory_cache is not store and REGISTRY.live() == 1


def test_cv2_capture_after_colour_off_closes_store(world, clips, tmp_path):
    """색을 끈 창(H.264가 예전 방식 cv2로 열림)에서 같은 파일을 다시 열면 넘겨받을 네이티브 캡처가 없으므로 닫음 — cv2로 연 다른 영상도 같음.
    색 설정은 보관한 픽셀에 닿지 않지만(변환은 GL — 보고서) 이 길로 저절로 '넘기지 않음'."""
    player = world.player
    old, store = open_with_store(player, "A", clips["x"])
    read_forward(old, 10)
    world.colour_off()
    assert player.open_file("A", clips["x"]) is True
    assert type(player.cap_a).__name__ != "NativeVTCapture"
    assert store.closed and REGISTRY.live() == 0

    cv2_clip = write_test_video(str(tmp_path / "plain.mp4"), frames=12, size=(32, 18))
    world.player.open_file("A", cv2_clip)
    assert REGISTRY.live() == 0


# ---------------------------------------------------------------- 3. 바뀐 파일·안전장치로 멈춘 보관은 넘기지 않음

def test_rewritten_file_is_not_taken_over(world, clips):
    """연 뒤 파일의 고친 때가 바뀌면(같은 이름으로 다시 렌더링) 다시 열어도 넘겨받지 않음 — 옛 보관은 그 자리에서 닫히고 새 보관을 만듦."""
    player = world.player
    old, store = open_with_store(player, "A", clips["x"])
    read_forward(old, 20)
    stat = os.stat(clips["x"])
    os.utime(clips["x"], ns=(stat.st_atime_ns, stat.st_mtime_ns + 2_000_000_000))
    assert player.open_file("A", clips["x"]) is True
    assert store.closed
    new = player.cap_a
    wait_until(lambda: new.memory_cache is not None, WAIT_S)
    assert new.memory_cache is not store and len(new.memory_cache) == 0 and REGISTRY.live() == 1


def test_guard_stopped_store_is_not_taken_over(world, clips):
    """안전장치로 멈춘 보관(남은 메모리 모자람)은 넘기지 않음 — 다시 열면 지금처럼 새 보관(새로 열기가 다시 채우는 길로 남음)."""
    player = world.player
    old, store = open_with_store(player, "A", clips["x"])
    read_forward(old, 10)
    store.stop_by_guard()
    assert player.open_file("A", clips["x"]) is True
    assert store.closed
    new = player.cap_a
    wait_until(lambda: new.memory_cache is not None, WAIT_S)
    assert new.memory_cache is not store and not new.memory_cache.guard_stopped


# ---------------------------------------------------------------- 4. A·B

def test_a_and_b_each_take_back_their_own_store(world, clips):
    """A·B 둘 다 x(보관 둘 — 몫 반씩). B를 x로 다시 열면 B는 B의 옛 보관을, A를 다시 열면 A의 옛 보관을 — 한 보관을 두 캡처가 함께 쥐지
    않고 장부는 둘 그대로."""
    player = world.player
    a_old, a_store = open_with_store(player, "A", clips["x"])
    b_old, b_store = open_with_store(player, "B", clips["x"])
    read_forward(a_old, 12)
    read_forward(b_old, 7)
    assert REGISTRY.live() == 2 and a_store is not b_store

    assert player.open_file("B", clips["x"]) is True
    b_new = player.cap_b
    wait_until(lambda: b_new.memory_cache is not None, WAIT_S)
    assert b_new.memory_cache is b_store and len(b_store) == 7
    assert player.cap_a is a_old and a_old.memory_cache is a_store and len(a_store) == 12

    assert player.open_file("A", clips["x"]) is True
    a_new = player.cap_a
    wait_until(lambda: a_new.memory_cache is not None, WAIT_S)
    assert a_new.memory_cache is a_store and b_new.memory_cache is b_store
    assert REGISTRY.live() == 2 and not a_store.closed and not b_store.closed


def test_a_switching_to_b_file_does_not_take_b_store(world, clips):
    """A = x, B = y일 때 A를 y로 열면: 옛 A(x)는 새 A(y)와 열쇠가 달라 그 자리에서 닫히고, 새 A는 B의 보관을 가져가지 않고 새로 만듦."""
    player = world.player
    _a_old, a_store = open_with_store(player, "A", clips["x"])
    b_cap, b_store = open_with_store(player, "B", clips["y"])
    assert player.open_file("A", clips["y"]) is True
    assert a_store.closed
    a_new = player.cap_a
    wait_until(lambda: a_new.memory_cache is not None, WAIT_S)
    assert a_new.memory_cache is not b_store and b_cap.memory_cache is b_store and not b_store.closed
    assert REGISTRY.live() == 2


# ---------------------------------------------------------------- 5. 경합·창 닫기·GC

def test_old_filler_still_filling_never_overlaps_new_filler(world, clips):
    """옛 채움기가 한 장을 넣는 도중(그 put을 붙잡아 둠)에 같은 파일을 다시 열기 — 새 채움기는 떠서 쉬는 때가 와도 옛 채움 스레드가 끝날
    때까지 아무것도 넣지 않고(채움기 둘이 한 보관에 함께 넣지 않음), 옛 put을 풀면 옛 채움기가 그 한 장을 마저 넣고 끝난 뒤 나머지를 채움 —
    프레임은 모두 그린 번호, 장부 하나. 깨지는 변경: 새 채움기가 옛 채움기를 기다리지 않고 곧바로 채움(옛 스레드가 살아 있는 동안의 넣기)."""
    player = world.player
    old, store = open_with_store(player, "A", clips["x"])
    old_filler = old.memory_filler
    real_put = store.put
    puts = []
    in_put, let_go = threading.Event(), threading.Event()

    def held_put(n, frame):
        thread = threading.current_thread()
        if thread is old_filler.thread and not in_put.is_set():
            in_put.set()
            let_go.wait(WAIT_S)  # 옛 채움기가 꺼낸 한 장을 넣기 직전에 붙잡힘
        puts.append((thread, n, old_filler.thread.is_alive()))
        return real_put(n, frame)

    store.put = held_put
    world.fill()
    assert in_put.wait(WAIT_S)  # 옛 채움기가 넣는 중
    assert player.open_file("A", clips["x"]) is True
    new = player.cap_a
    wait_until(lambda: new.memory_cache is not None, WAIT_S)
    assert new.memory_cache is store
    new_thread = new.memory_filler.thread
    deadline = threading.Event()
    threading.Timer(0.5, deadline.set).start()
    wait_until(deadline.is_set, WAIT_S)  # 새 채움기에게 쉬는 때(0.05초)를 넉넉히 — 기다리지 않는 채움기면 여기서 넣음
    assert new_thread.is_alive() and old_filler.thread.is_alive()
    assert [n for thread, n, _alive in puts if thread is new_thread] == []
    let_go.set()
    wait_until(lambda: filler_done(new), WAIT_S)
    new_puts = [(n, old_alive) for thread, n, old_alive in puts if thread is new_thread]
    assert new_puts and not any(old_alive for _n, old_alive in new_puts)
    assert store.indices() == list(range(COUNT))
    assert_numbers(store)
    assert REGISTRY.live() == 1


def test_window_close_before_qt_turn_closes_parked_store(world, clips):
    """같은 파일을 다시 연 직후(붙이기 Qt 차례 전) 창을 닫으면 맡긴 보관도 닫힘 — 장부에서 빠지고 맡김 자리가 빔."""
    from yesoncheck import native_store_handover

    player = world.player
    old, store = open_with_store(player, "A", clips["x"])
    read_forward(old, 10)
    assert player.open_file("A", clips["x"]) is True
    assert not store.closed and [entry.store for entry in native_store_handover.SLOT.parked()] == [store]
    player.close()
    assert store.closed and native_store_handover.SLOT.parked() == [] and REGISTRY.live() == 0


def test_unclaimed_parked_store_closes_on_next_qt_turn(world, clips, capsys):
    """같은 파일을 다시 열었지만 넘겨받는 캡처가 없음(붙이기 전에 끔) → 다음 Qt 차례에 맡김을 닫고 기록 한 줄. 메모리가 남지 않음."""
    from yesoncheck import native_store_handover

    player = world.player
    old, store = open_with_store(player, "A", clips["x"])
    read_forward(old, 10)
    capsys.readouterr()
    assert player.open_file("A", clips["x"]) is True
    mac_h264_cache.set_preferred(0, mac_h264_cache.SOURCE_PREFS)  # 붙이기 Qt 차례 전에 끔 → 붙이지 않음
    try:
        wait_until(lambda: store.closed, WAIT_S)
        assert native_store_handover.SLOT.parked() == [] and REGISTRY.live() == 0
        assert player.cap_a.memory_cache is None
        assert f"{PREFIX} 맡긴 보관을 닫음 (넘겨받은 캡처 없음): 10장" in capsys.readouterr().out
    finally:
        mac_h264_cache.set_preferred(mac_h264_cache.DEFAULT_PERCENT, mac_h264_cache.SOURCE_DEFAULT)


def test_capture_level_park_detaches_gc_path_and_take_over(numbered_h264, caps, h264_cache_auto, monkeypatch):
    """캡처 둘(같은 파일)만으로: park_memory_cache(새 캡처) → 옛 캡처는 보관·채움기를 놓고(memory_cache None) release·GC해도 보관은 열린 채
    장부에 하나 — 새 캡처의 start_memory_cache가 넘겨받음. 열쇠를 모르는 후계자(None·cv2 같은 객체)에는 맡기지 않음(None)."""
    from yesoncheck import native_store_handover

    monkeypatch.setattr(h264_cache_rules, "TARGET_MIN_WIDTH", 1)
    monkeypatch.setattr(native_cache_filler, "IDLE_FILL_DELAY_S", 1e9)
    monkeypatch.setattr(frame_cache_budget, "FULL_CACHE_HEADROOM_BYTES", 0)
    monkeypatch.setattr(frame_cache_budget, "memory_snapshot", lambda: (10 * GIB, 10 * GIB))
    from yesoncheck.mac_native_source import NativeVTCapture
    from yesoncheck.movie_pipe_source import probe_movie

    old = NativeVTCapture(numbered_h264, probe_movie(numbered_h264))  # caps 픽스처를 거치지 않음 — 아래에서 GC되게
    old.start_memory_cache()
    store = old.memory_cache
    read_forward(old, 8)
    assert old.park_memory_cache(None) is None and old.park_memory_cache(object()) is None
    assert old.memory_cache is store  # 맡기지 않았으면 그대로

    new = caps(numbered_h264)
    assert old.memory_handover_key() == new.memory_handover_key() is not None
    ticket = old.park_memory_cache(new)
    assert ticket is not None and old.memory_cache is None and old.memory_filler is None
    old.release()
    gone = weakref.ref(old)
    del old
    gc.collect()
    assert gone() is None  # 옛 캡처가 GC됨 — 그 GC 길이 넘긴 보관을 닫지 않음
    assert not store.closed and REGISTRY.live() == 1
    new.start_memory_cache()
    assert new.memory_cache is store and len(store) == 8
    assert native_store_handover.SLOT.discard(ticket) is False  # 이미 넘겨받음 — 닫지 않음
    assert not store.closed


@pytest.fixture
def capture_cache(h264_cache_auto, monkeypatch):
    """캡처 수준 시험의 공통 바꿔치기 — 기준 폭 1·채움기 붙잡기·여유 0·메모리 10GiB."""
    monkeypatch.setattr(h264_cache_rules, "TARGET_MIN_WIDTH", 1)
    monkeypatch.setattr(native_cache_filler, "IDLE_FILL_DELAY_S", 1e9)
    monkeypatch.setattr(frame_cache_budget, "FULL_CACHE_HEADROOM_BYTES", 0)
    monkeypatch.setattr(frame_cache_budget, "memory_snapshot", lambda: (10 * GIB, 10 * GIB))


def parked_pair(numbered_h264, caps, frames=6):
    """옛 캡처(보관에 frames장)를 같은 파일의 새 캡처에 맡기고 놓음 → (새 캡처, 맡긴 보관)."""
    old = caps(numbered_h264)
    old.start_memory_cache()
    store = old.memory_cache
    read_forward(old, frames)
    new = caps(numbered_h264)
    assert old.park_memory_cache(new) is not None
    old.release()
    return new, store


def test_start_failure_after_take_closes_the_taken_store(numbered_h264, caps, capture_cache, monkeypatch):
    """맡김을 꺼낸 뒤 채움기를 만들다 예외면 꺼낸 보관은 자리에도 캡처에도 없으므로 닫고(장부에서 빠짐) 예외는 그대로 올림 — wired 메모리를
    쥔 채 남기지 않음. 새로 만든 보관도 같은 길. (고침 1차 — 둘째)"""
    from yesoncheck import mac_native_source, native_store_handover

    new, store = parked_pair(numbered_h264, caps)

    def broken_filler(*args, **kwargs):
        raise RuntimeError("채움기를 만들지 못함")

    monkeypatch.setattr(mac_native_source.native_cache_filler, "CacheFiller", broken_filler)
    with pytest.raises(RuntimeError, match="채움기를 만들지 못함"):
        new.start_memory_cache()
    assert store.closed and new.memory_cache is None
    assert native_store_handover.SLOT.parked() == [] and REGISTRY.live() == 0

    fresh = caps(numbered_h264)
    with pytest.raises(RuntimeError, match="채움기를 만들지 못함"):
        fresh.start_memory_cache()
    assert fresh.memory_cache is None and REGISTRY.live() == 0


def test_park_closes_the_store_when_filler_stop_fails(numbered_h264, caps, capture_cache):
    """맡기다 채움기 stop이 예외면 맡기지 못함 — 그 예외 길이 같은 stop을 다시 불러 또 예외여도 보관은 닫히고(장부에서 빠짐·자리 빔) 예외는
    그대로 올라옴. 옛 코드는 다시 부른 stop의 예외에 store.close()를 건너뛰어 보관이 열린 채 어디에도 없었음(끝 검토 F2)."""
    from yesoncheck import native_store_handover

    old = caps(numbered_h264)
    old.start_memory_cache()
    store, filler = old.memory_cache, old.memory_filler
    read_forward(old, 6)
    new = caps(numbered_h264)
    calls = []

    def broken_stop():
        calls.append(1)
        raise RuntimeError("채움기를 멈추지 못함")
    filler.stop = broken_stop  # 이 채움기만 (인스턴스 속성 — 아래에서 지워 진짜 stop으로 되돌림)
    try:
        with pytest.raises(RuntimeError, match="채움기를 멈추지 못함"):
            old.park_memory_cache(new)
        assert len(calls) == 2  # 맡기는 길에서 한 번 + 예외 길에서 다시 한 번 — 둘 다 예외
        assert store.closed and old.memory_cache is None
        assert native_store_handover.SLOT.parked() == [] and REGISTRY.live() == 0
    finally:
        del filler.stop
        filler.stop()  # 진짜 stop으로 채움 스레드를 끝냄


def test_store_guard_stopped_after_parking_is_not_taken_over(numbered_h264, caps, capture_cache):
    """맡긴 뒤 안전장치가 선 보관(옛 채움기의 마지막 감시 등)은 넘겨받지 않음 — 닫고 새 보관을 만듦(안전장치에 걸리지 않은 새 보관 — 지금처럼
    새로 채움). (고침 1차 — 넷째)"""
    new, store = parked_pair(numbered_h264, caps)
    store.stop_by_guard()
    new.start_memory_cache()
    assert store.closed
    assert new.memory_cache is not None and new.memory_cache is not store and not new.memory_cache.guard_stopped
    assert REGISTRY.live() == 1
