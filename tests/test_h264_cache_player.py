"""4K H.264 메모리를 플레이어에 잇기 (PlayerH264CacheMixin) — Settings → 재생 디코더 (Mac) → 4K H.264 메모리 ▸(끔·10~50%)·고르면 이 창에
바로(장부 refresh·rearm·start·stop)·영상을 열고 첫 그림 뒤에 보관을 붙임.

- 메뉴는 macOS에서만(sys.platform == "darwin") — 그 밖은 sys.platform을 바꾼 창으로 '하위 메뉴 없음'을 본다(건너뛰지 않음).
- 플레이어 쪽 '언제 무엇을 부르나'는 가짜 캡처(CacheCap — start/stop_memory_cache·release를 기록하고, 진짜 NativeFrameStore를 만들어 장부에
  올림; release는 진짜 캡처와 같은 계약으로 보관을 닫음)로, 열기는 진짜 길(_open_movie_capture → _native_or_pipe_capture — 네이티브 열기
  함수만 가짜 캡처를 줌)이라 붙이기 한 줄이 실제로 지나는 자리를 본다.
- B를 닫으면 A의 몫이 두 배가 되는 것은 진짜 NativeVTCapture(번호 H.264 클립 + 대상 문턱 1)를 플레이어의 열기·닫기 길로 본다 — PyObjC가
  없으면 그 시험만 건너뜀.
conftest가 YESONCHECK_MAC_H264_CACHE=off·YESONCHECK_MAC_NATIVE=off를 고정하므로 auto를 보는 시험은 h264_cache_auto·native_auto를 쓴다.
"""

import os
import sys
from fractions import Fraction

import cv2
import numpy as np
import pytest

from tests.conftest import write_test_video
from tests.native_fakes import FakeNativeCapture, new_player  # noqa: F401 (new_player: 픽스처)
from tests.test_decoder_menu import decoder_submenu, make_player, settings_menu  # noqa: F401 (make_player: 픽스처)
from tests.test_mac_app_events import wait_until
from tests.test_work_paths_ui import make_config
from yesoncheck import error_window, frame_cache_budget, h264_cache_rules, mac_h264_cache, mac_native_gate, mac_prefs, ui_text
from yesoncheck.movie_pipe_source import SOURCE_MODE_ENV, MovieProbe
from yesoncheck.native_frame_store import REGISTRY, NativeFrameStore
from yesoncheck.player_color import PlayerColorMixin

mac_only = pytest.mark.skipif(sys.platform != "darwin", reason="Mac 전용 메뉴·설정")
POS = cv2.CAP_PROP_POS_FRAMES
MENU = "4K H.264 메모리"
GIB = 2 ** 30
COUNT = 24
FRAME_BYTES = 32 * 18 * 4  # 가짜 캡처 한 장의 BGRX 바이트


@pytest.fixture
def native_auto(monkeypatch):
    """재생 디코더 토글 auto — conftest의 YESONCHECK_MAC_NATIVE=off 고정을 풂 (유효 디코더가 기본 videotoolbox)."""
    monkeypatch.delenv(mac_native_gate.NATIVE_MODE_ENV, raising=False)


@pytest.fixture
def color_applies(monkeypatch):
    """이 창에 색이 걸리는지(_color_applies)를 시험이 정함 — offscreen 창은 GL 스트림 아이템이 아니라 늘 거짓이므로. → dict(v=bool)."""
    state = {"v": True}
    monkeypatch.setattr(PlayerColorMixin, "_color_applies", lambda self: state["v"])
    return state


def every_action_text(menu):
    texts = []
    for action in menu.actions():
        texts.append(action.text())
        if action.menu() is not None:
            texts.extend(every_action_text(action.menu()))
    return texts


def items_enabled(player):
    """하위 메뉴 안 여섯 항목의 isEnabled — Mac 메뉴 막대는 하위 메뉴 줄(menuAction)만 끄면 다시 켜지므로 안 항목도 따로 끔(F2)."""
    return [player.h264_cache_actions[p].isEnabled() for p in mac_h264_cache.PERCENTS]


def pump(qapp, times=5):
    for _ in range(times):
        qapp.processEvents()


# ---------------------------------------------------------------- 메뉴

@mac_only
def test_submenu_after_fast_seek_with_six_items(make_player, h264_cache_auto, native_auto, color_applies, monkeypatch):
    """'빠른 탐색' 다음(재생 디코더 (Mac)의 마지막)에 하위 메뉴 '4K H.264 메모리' — 항목 여섯(끔·10~50%, 20%에 (기본)), 숫자는 그 Mac의 물리 RAM
    (128GiB로 바꿔 끼움), 20 체크·활성·툴팁 TIP. 한 번에 하나만 체크."""
    monkeypatch.setattr(frame_cache_budget, "memory_snapshot", lambda: (128 * GIB, 64 * GIB))
    player = make_player()
    items = decoder_submenu(player).actions()
    assert [a.text() for a in items] == ["빠른 탐색", MENU] and not any(a.isSeparator() for a in items)
    assert items[1].menu() is player.h264_cache_menu
    actions = player.h264_cache_menu.actions()
    assert actions == [player.h264_cache_actions[p] for p in mac_h264_cache.PERCENTS] and len(actions) == 6
    texts = [a.text() for a in actions]
    assert texts[0] == "끔" and texts[2] == "20% — 27GB · 4K 약 34초 (기본)"
    for p, text in zip(mac_h264_cache.PERCENTS[1:], texts[1:]):
        gb, seconds = h264_cache_rules.menu_numbers(p, 128 * GIB)
        assert text.startswith(f"{p}% — {gb}GB · 4K 약 {seconds}초") and text.endswith(" (기본)") == (p == 20)
    assert [p for p, a in player.h264_cache_actions.items() if a.isChecked()] == [20]
    assert all(a.isCheckable() for a in actions) and actions[0].actionGroup() is actions[5].actionGroup()
    assert actions[0].actionGroup().isExclusive()
    assert items[1].isEnabled() and items[1].toolTip() == ui_text.text(mac_h264_cache.TIP_KEY)
    assert items_enabled(player) == [True] * 6
    assert every_action_text(settings_menu(player)).count(MENU) == 1


@pytest.mark.parametrize("platform", ["win32", "linux"])
def test_non_mac_has_no_submenu_and_menu_unchanged(make_player, monkeypatch, qapp, platform):
    """macOS가 아니면 하위 메뉴가 없음 — Settings 어디에도 '4K H.264 메모리'가 없고 맞춤·붙이기는 할 일이 없음."""
    log = []
    with monkeypatch.context() as m:
        m.setattr(sys, "platform", platform)
        player = make_player()
        assert player.h264_cache_menu is None and player.h264_cache_actions == {}
        assert MENU not in every_action_text(settings_menu(player))
        assert "재생 디코더 (Mac)" not in [a.text() for a in settings_menu(player).actions()]
        player._sync_h264_cache_menu()
        cap = CacheCap(log, "x")
        player.cap_a = cap
        player._h264_cache_attach(cap)  # 붙이지 않음 (macOS 아님)
        pump(qapp)
        player.cap_a = None
    assert log == []


@mac_only
@pytest.mark.parametrize("case, checked, tip", [
    ("cv2", 20, "settings.decoder.cv2_tip"),
    ("ffmpeg", 20, mac_h264_cache.NOT_NATIVE_TIP_KEY),
    ("color_off", 20, mac_h264_cache.COLOR_OFF_TIP_KEY),
    ("env_off", 0, "env"),
    ("env_fraction", None, "env"),
])
def test_menu_disabled_for_cv2_ffmpeg_color_off_env(make_player, h264_cache_auto, native_auto, color_applies, monkeypatch,
                                                     case, checked, tip):
    """쓰이지 않는 설정이면 하위 메뉴 비활성 + 사유 툴팁(첫째 맞는 것): cv2 · 유효 디코더 ffmpeg · 색이 걸리지 않음 · 환경 변수가 덮음
    (체크는 effective — 환경 변수의 소수 비율이면 체크 없음)."""
    if case == "cv2":
        monkeypatch.setenv(SOURCE_MODE_ENV, "cv2")
    elif case == "ffmpeg":  # 이 창만 ffmpeg (네이티브 그리기 실패 자동 전환이 두는 출처 — 고르는 메뉴는 없음)
        mac_native_gate.set_preferred_decoder("ffmpeg", source=mac_native_gate.SOURCE_GL_FALLBACK)
    elif case == "color_off":
        color_applies["v"] = False
    else:
        monkeypatch.setenv(mac_h264_cache.MODE_ENV, "off" if case == "env_off" else "12.5")
    player = make_player()
    menu_action = player.h264_cache_menu.menuAction()
    expected = (ui_text.text(mac_h264_cache.ENV_TIP_KEY, source=mac_h264_cache.effective()[1]) if tip == "env" else ui_text.text(tip))
    assert not menu_action.isEnabled() and menu_action.toolTip() == expected
    assert items_enabled(player) == [False] * 6  # 안 항목도 꺼짐 — Mac 메뉴 막대는 하위 메뉴 줄만 끄면 다시 켜짐
    assert [p for p, a in player.h264_cache_actions.items() if a.isChecked()] == ([] if checked is None else [checked])
    player.set_ui_language("en")  # 언어를 바꿔 다시 맞춰도 꺼진 채
    assert not menu_action.isEnabled() and items_enabled(player) == [False] * 6
    player.set_ui_language("ko")
    if case == "ffmpeg":  # 유효 디코더가 VideoToolbox로 돌아오면 다시 활성 (_sync_decoder_menu 끝에서 맞춤)
        mac_native_gate.set_preferred_decoder("videotoolbox", source=mac_native_gate.SOURCE_DEFAULT)
        player._sync_decoder_menu()
        assert menu_action.isEnabled() and menu_action.toolTip() == ui_text.text(mac_h264_cache.TIP_KEY)
        assert items_enabled(player) == [True] * 6


@mac_only
def test_color_toggle_resyncs_menu(make_player, h264_cache_auto, native_auto, color_applies):
    """색 메뉴를 맞추면(_sync_color_menu — 색을 켜고 끈 뒤 부름) 하위 메뉴도 따라 맞춤: 색이 꺼지면 비활성 + COLOR_OFF, 다시 켜지면 활성."""
    player = make_player()
    menu_action = player.h264_cache_menu.menuAction()
    assert menu_action.isEnabled()
    assert items_enabled(player) == [True] * 6
    color_applies["v"] = False
    player._sync_color_menu()
    assert not menu_action.isEnabled() and menu_action.toolTip() == ui_text.text(mac_h264_cache.COLOR_OFF_TIP_KEY)
    assert items_enabled(player) == [False] * 6
    color_applies["v"] = True
    player._sync_color_menu()
    assert menu_action.isEnabled() and menu_action.toolTip() == ui_text.text(mac_h264_cache.TIP_KEY)
    assert items_enabled(player) == [True] * 6
    player.set_ui_language("en")  # 언어를 바꿔 다시 맞춰도 켜진 채
    assert menu_action.isEnabled() and items_enabled(player) == [True] * 6
    player.set_ui_language("ko")


# ---------------------------------------------------------------- 플레이어: 고르기·열면 붙이기 (가짜 캡처)

class CacheCap(FakeNativeCapture):
    """보관을 아는 캡처의 대역 (NativeVTCapture와 같은 이름) — start/stop_memory_cache·release를 log에 (일, 이름)으로 적음.
    start는 진짜 NativeFrameStore를 만들어 장부에 올리고(이미 있거나 닫혔으면 아무것도 안 함), stop은 그것을 닫음(장부에서 빠져 남은 보관이
    몫을 다시 받음), release는 진짜 캡처와 같은 계약으로 stop을 거침."""

    def __init__(self, log, name, count=COUNT):
        super().__init__([np.full((18, 32, 3), i, np.uint8) for i in range(count)])
        self.log, self.name = log, name
        self.memory_cache = None

    def start_memory_cache(self):
        self.log.append(("start", self.name))
        if self.memory_cache is None and self._open:
            store = NativeFrameStore(FRAME_BYTES, self.reported_count, self.name)
            REGISTRY.register(store)
            self.memory_cache = store

    def stop_memory_cache(self):
        self.log.append(("stop", self.name))
        store, self.memory_cache = self.memory_cache, None
        if store is not None:
            store.close()

    def release(self):
        self.log.append(("release", self.name))
        store, self.memory_cache = self.memory_cache, None
        if store is not None:
            store.close()
        super().release()


def fake_probe(width=32, height=18, count=COUNT):
    """네이티브 게이트를 통과하는 가짜 probe — 진짜 ffprobe는 시험 영상(cv2가 쓴 mp4v)을 네이티브 대상이라 하지 않음."""
    return MovieProbe(codec="prores", width=width, height=height, r=Fraction(24), avg=Fraction(24), nb_frames=count,
                      duration_ts=count * 512, time_base=Fraction(1, 12288), video_start=0.0, format_start=0.0, rotation=0, sar_ok=True,
                      pix_fmt="yuv422p10le", codec_tag="apcn")


@pytest.fixture
def cache_world(new_player, dialogs, tmp_path, monkeypatch, qapp):  # noqa: F811 (new_player: 픽스처)
    """가짜 캡처를 진짜 열기 길로 여는 창 → SimpleNamespace(player, log, caps, open(side, name)).
    _open_movie_capture → _native_or_pipe_capture(네이티브 원함 → probe → 게이트 → 네이티브 열기 → 붙이기 줄)는 진짜이고, 바꿔치기는 셋뿐:
    native_wanted(참), probe_for_open(fake_probe), mac_native_source.open_native_capture(CacheCap(파일 이름))."""
    from types import SimpleNamespace

    from yesoncheck import mac_native_source, player_playback

    log = []
    player = new_player(make_config(str(tmp_path / "config"), {}))
    world = SimpleNamespace(player=player, log=log, caps={})

    def open_native(path, probe):
        name = os.path.splitext(os.path.basename(path))[0]
        cap = CacheCap(log, name)
        world.caps[name] = cap
        return cap

    monkeypatch.setattr(player_playback, "native_wanted", lambda: True)
    monkeypatch.setattr(player_playback, "probe_for_open", lambda path, mode: fake_probe())
    monkeypatch.setattr(mac_native_source, "open_native_capture", open_native)

    def open_side(side, name):
        path = write_test_video(str(tmp_path / f"{name}.mov"), frames=COUNT, size=(32, 18))
        assert player.open_file(side, path) is True
        return world.caps[name]

    world.open = open_side
    return world


def starts(log):
    return [name for kind, name in log if kind == "start"]


@mac_only
def test_attach_after_first_draw(h264_cache_auto, cache_world, monkeypatch, qapp):
    """붙이기는 열기 길 밖 — 첫 그림(updateFrame)이 먼저, 그 뒤 Qt 차례에서 start_memory_cache 한 번. 끔(0)이면 0번."""
    player, log = cache_world.player, cache_world.log
    real_update = player.videoWidget.updateFrame

    def recording_update(*args, **kwargs):
        log.append(("draw", None))
        return real_update(*args, **kwargs)

    monkeypatch.setattr(player.videoWidget, "updateFrame", recording_update)
    cache_world.open("A", "first")
    assert ("draw", None) in log and starts(log) == []  # open_file 안에서는 아직 — 첫 그림을 늦추지 않음
    wait_until(lambda: starts(log) == ["first"])
    assert log.index(("draw", None)) < log.index(("start", "first"))
    pump(qapp)
    assert starts(log) == ["first"]

    mac_h264_cache.set_preferred(0, mac_h264_cache.SOURCE_PREFS)
    log.clear()
    cache_world.open("A", "second")
    pump(qapp)
    assert starts(log) == [] and ("draw", None) in log


@mac_only
def test_each_side_attaches_once(h264_cache_auto, cache_world, qapp):
    """A·B 각각 한 번 — 보관 둘이 장부에 올라 몫을 반씩 나눔."""
    log = cache_world.log
    a = cache_world.open("A", "a1")
    b = cache_world.open("B", "b1")
    wait_until(lambda: sorted(starts(log)) == ["a1", "b1"])
    pump(qapp)
    assert sorted(starts(log)) == ["a1", "b1"]
    assert REGISTRY.live() == 2 and a.memory_cache.share == b.memory_cache.share == REGISTRY.limit() // 2


@mac_only
def test_attach_skips_capture_replaced_before_qt_turn(h264_cache_auto, cache_world, qapp):
    """붙이기 전에 다른 캡처로 바뀐 캡처(놓은 것)에는 붙이지 않음 — 지금 cap_a·cap_b인 것만."""
    log = cache_world.log
    cache_world.open("A", "a2")
    cache_world.open("A", "a3")  # a2는 Qt 차례가 오기 전에 놓임
    wait_until(lambda: starts(log) == ["a3"])
    pump(qapp)
    assert starts(log) == ["a3"] and ("release", "a2") in log
    assert REGISTRY.live() == 1


@mac_only
def test_save_failure_reverts_check_and_warns(h264_cache_auto, native_auto, color_applies, cache_world, dialogs, monkeypatch, qapp, capsys):
    """저장 실패(깨진 파일·쓰기·잠금 시간 초과)면 트레이스백 + 창(제목 SETTINGS_TITLE) + 체크 되돌림 — 캐시·보관 그대로."""
    player, log = cache_world.player, cache_world.log
    a = cache_world.open("A", "a")
    wait_until(lambda: starts(log) == ["a"])
    store, share = a.memory_cache, a.memory_cache.share
    log.clear()
    monkeypatch.setattr(mac_prefs, "update_pref", lambda *args, **kwargs: (_ for _ in ()).throw(TimeoutError("잠금")))
    player.h264_cache_actions[50].trigger()
    [(kind, title, body)] = dialogs.messages
    assert (kind, title) == ("critical", "4K H.264 메모리 설정") and body.startswith("설정을 저장하지 못해 바꾸지 않았습니다.")
    assert [p for p, act in player.h264_cache_actions.items() if act.isChecked()] == [20]
    assert mac_h264_cache.preferred() == (20, "기본값") and log == []
    assert a.memory_cache is store and store.share == share and not store.closed
    assert "Traceback" in capsys.readouterr().err


@mac_only
def test_slot_errors_do_not_escape(h264_cache_auto, cache_world, monkeypatch):
    """슬롯·Qt 차례 콜백 본문의 예상 못 한 예외는 밖으로 내보내지 않음(PyQt5가 프로세스를 끝냄) — 기록 + 오류 창(report_from_handler)."""
    reports = []
    monkeypatch.setattr(error_window, "report_from_handler", lambda prefix, context: reports.append((prefix, context)))
    a = cache_world.open("A", "a")
    monkeypatch.setattr(a, "stop_memory_cache", lambda: (_ for _ in ()).throw(RuntimeError("깨짐")))
    cache_world.player.set_h264_cache(0)
    assert reports and reports[0][0] == "[H.264 메모리]"
    cache_world.player._h264_cache_start(a)  # 꺼진 뒤 늦게 온 붙이기 — 아무것도 안 함
    assert len(reports) == 1
    monkeypatch.setattr(a, "start_memory_cache", lambda: (_ for _ in ()).throw(RuntimeError("깨짐")))
    mac_h264_cache.set_preferred(20, mac_h264_cache.SOURCE_PREFS)
    cache_world.player._h264_cache_start(a)
    assert len(reports) == 2


@pytest.fixture
def small_ram(monkeypatch):
    """물리 RAM을 가짜 한 장의 160배로 — 20%에 보관 둘이면 몫이 16장, 10%면 8장(24장 클립에서 창 밖이 생김)."""
    monkeypatch.setattr(frame_cache_budget, "memory_snapshot", lambda: (160 * FRAME_BYTES, 160 * FRAME_BYTES))


@mac_only
def test_menu_shrink_off_on_while_filling(h264_cache_auto, native_auto, color_applies, small_ram, cache_world, qapp, capsys):
    """보관 둘이 차 있는 동안 메뉴로 20 → 10: 몫이 반·창 밖 프레임을 놓음 / → 끔: 두 쪽 stop_memory_cache / → 20: 두 쪽 start_memory_cache.
    저장·기록 한 줄씩, 위치·frame_cache는 그대로."""
    player, log = cache_world.player, cache_world.log
    a = cache_world.open("A", "a")
    b = cache_world.open("B", "b")
    wait_until(lambda: sorted(starts(log)) == ["a", "b"])
    for cap in (a, b):
        store = cap.memory_cache
        assert store.capacity == 16 and store.window == h264_cache_rules.Window(0, 16)
        for n in range(16):
            assert store.put(n, cap.frames[n])
    player.seek_to_frame(5)
    cache = player.frame_cache
    cache_keys = list(cache.keys())
    before = (a.get(POS), b.get(POS))
    log.clear()
    capsys.readouterr()

    player.h264_cache_actions[10].trigger()
    for cap in (a, b):
        store = cap.memory_cache
        assert store.share == 8 * FRAME_BYTES and store.capacity == 8
        assert store.indices() == list(range(8))  # 창 밖(8..15)은 놓음
    assert log == [] and mac_prefs.read_prefs()["h264_memory_cache"] == 10
    assert mac_h264_cache.preferred() == (10, "prefs.json")
    assert "[H.264 메모리] 설정: 10% (Settings 메뉴)" in capsys.readouterr().out
    assert [p for p, act in player.h264_cache_actions.items() if act.isChecked()] == [10]

    stores = (a.memory_cache, b.memory_cache)
    player.h264_cache_actions[0].trigger()
    assert log == [("stop", "a"), ("stop", "b")] and all(s.closed for s in stores)
    assert a.memory_cache is None and b.memory_cache is None and REGISTRY.live() == 0
    assert "[H.264 메모리] 설정: 끔 (Settings 메뉴)" in capsys.readouterr().out

    log.clear()
    player.h264_cache_actions[20].trigger()
    assert log == [("start", "a"), ("start", "b")] and REGISTRY.live() == 2
    assert a.memory_cache.share == b.memory_cache.share == 16 * FRAME_BYTES
    assert "[H.264 메모리] 설정: 20% (Settings 메뉴)" in capsys.readouterr().out
    assert (a.get(POS), b.get(POS)) == before
    assert player.frame_cache is cache and list(cache.keys()) == cache_keys


@mac_only
def test_menu_change_rearms_after_guard_stop(h264_cache_auto, native_auto, color_applies, cache_world, qapp):
    """안전장치로 멈춘 보관(stop_by_guard)도 메뉴에서 다른 비율을 고르면 다시 채움 — guard_stopped 거짓·wake set (같은 보관 그대로)."""
    log = cache_world.log
    a = cache_world.open("A", "a")
    wait_until(lambda: starts(log) == ["a"])
    store = a.memory_cache
    store.stop_by_guard()
    store.wake.clear()
    assert store.guard_stopped
    cache_world.player.h264_cache_actions[30].trigger()
    assert a.memory_cache is store and not store.guard_stopped and store.wake.is_set()


# ---------------------------------------------------------------- 파일을 넘길 때 옛 파일의 채움기를 쉬게 (끝 검토 I-5)

class CountingClock:
    """NATIVE_READS 자리 — enter·leave를 log에 ("clock", 일)로 적음."""

    def __init__(self, log):
        self.log = log
        self.busy = 0

    def enter(self):
        self.busy += 1
        self.log.append(("clock", "enter"))

    def leave(self):
        self.busy -= 1
        self.log.append(("clock", "leave"))

    def idle_for(self):
        return 0.0


def clock_events(log):
    return [event for event in log if event[0] == "clock"]


@mac_only
def test_open_file_touches_read_clock_only_when_a_live_store_exists(h264_cache_auto, cache_world, monkeypatch, qapp):
    """open_file 맨 앞(새 캡처를 열기 전): 열린 A·B 중 살아 있는 보관이 있으면 프로세스 시계 NATIVE_READS를 한 번 건드림(enter + leave —
    그때부터 0.3초 동안 옛 파일의 채움기가 쉼: ffprobe·새 캡처 열기와 채움 디코드가 겹치지 않게). 보관이 없으면(첫 열기·끈 뒤·닫힌
    보관) 건드리지 않음. 둘 다 있어도 한 번. 깨지는 변경: 넘길 때 채움기를 쉬게 하지 않음 / 보관이 없는 창에서도 시계를 건드림."""
    from yesoncheck import mac_native_source

    log, caps = cache_world.log, cache_world.caps
    monkeypatch.setattr(mac_native_source, "NATIVE_READS", CountingClock(log))
    real_open = mac_native_source.open_native_capture

    def logged_open(path, probe):
        log.append(("open", os.path.splitext(os.path.basename(path))[0]))
        return real_open(path, probe)

    monkeypatch.setattr(mac_native_source, "open_native_capture", logged_open)

    cache_world.open("A", "a1")
    assert clock_events(log) == []  # 첫 열기 — 보관이 아직 없음
    wait_until(lambda: starts(log) == ["a1"])

    log.clear()
    cache_world.open("A", "a2")  # a1에 살아 있는 보관
    assert clock_events(log) == [("clock", "enter"), ("clock", "leave")]
    assert log.index(("clock", "leave")) < log.index(("open", "a2")) < log.index(("release", "a1"))
    wait_until(lambda: starts(log) == ["a2"])

    caps["a2"].stop_memory_cache()  # 끔 — 보관 없음
    log.clear()
    cache_world.open("A", "a3")
    assert clock_events(log) == []
    wait_until(lambda: starts(log) == ["a3"])

    caps["a3"].memory_cache.close()  # 닫힌 보관(참조만 남음)은 살아 있는 보관이 아님
    log.clear()
    cache_world.open("A", "a4")
    assert clock_events(log) == []
    wait_until(lambda: starts(log) == ["a4"])

    log.clear()
    cache_world.open("B", "b1")  # A에 보관 — B를 열 때도
    assert clock_events(log) == [("clock", "enter"), ("clock", "leave")]
    wait_until(lambda: starts(log) == ["b1"])

    log.clear()
    cache_world.open("A", "a5")  # A·B 둘 다 보관 — 한 번만
    assert clock_events(log) == [("clock", "enter"), ("clock", "leave")]
    wait_until(lambda: starts(log) == ["a5"])

    caps["a5"].stop_memory_cache()
    log.clear()
    cache_world.open("A", "a6")  # B에만 보관
    assert clock_events(log) == [("clock", "enter"), ("clock", "leave")]


def test_cache_pause_without_any_store_does_not_touch_or_import(make_player, monkeypatch):
    """보관을 모르는 캡처(cv2·파이프 — Windows와 네이티브를 쓰지 않는 창)·빈 창에서는 아무것도 안 함: 시계를 건드리지 않고
    mac_native_source를 새로 불러오지도 않음(sys.modules에서만 찾음). 세 플랫폼에서 돎."""
    import types

    player = make_player()
    touched = []
    fake_module = types.SimpleNamespace(NATIVE_READS=types.SimpleNamespace(enter=lambda: touched.append("enter"),
                                                                             leave=lambda: touched.append("leave")))
    monkeypatch.setitem(sys.modules, "yesoncheck.mac_native_source", fake_module)
    player.cap_a = player.cap_b = None
    player._h264_cache_pause()
    player.cap_a = types.SimpleNamespace()  # 보관을 모르는 캡처 (memory_cache 없음)
    player.cap_b = types.SimpleNamespace(memory_cache=None)
    player._h264_cache_pause()
    assert touched == []
    import yesoncheck

    monkeypatch.delitem(sys.modules, "yesoncheck.mac_native_source")
    monkeypatch.delattr(yesoncheck, "mac_native_source", raising=False)  # 다른 시험이 이미 불러왔어도 '불러오지 않은 프로세스'처럼
    player.cap_b = types.SimpleNamespace(memory_cache=types.SimpleNamespace(closed=False))  # (있을 수 없는 조합 — 모듈 없이 보관)
    player._h264_cache_pause()
    assert "yesoncheck.mac_native_source" not in sys.modules
    player.cap_a = player.cap_b = None


# ---------------------------------------------------------------- B를 닫으면 A의 몫이 두 배 (진짜 NativeVTCapture, 플레이어의 길)

@pytest.fixture(scope="module")
def h264_clip(tmp_path_factory):
    from tests import prores_clips

    path = str(tmp_path_factory.mktemp("h264_cache_player") / "h48.mp4")
    prores_clips.make_numbered_h264(path, count=96, gop=48)
    return path


@mac_only
def test_closing_b_doubles_a_share_without_player_hook(h264_cache_auto, h264_clip, new_player, dialogs, tmp_path, monkeypatch, qapp):  # noqa: F811
    """A·B를 open_file로 진짜 네이티브 캡처에 열고(대상 문턱 1·색이 걸린 창처럼 H.264를 네이티브로) 첫 그림 뒤 붙은 보관 둘이 몫을 반씩 —
    B를 플레이어의 닫는 길(_release_side('B'))로 닫으면 캡처의 release가 B 보관을 닫고 장부가 다시 나눠 A의 몫이 두 배(플레이어 쪽 줄 없음)."""
    pytest.importorskip("AVFoundation", reason="PyObjC 없음 — 진짜 네이티브 캡처는 Mac lock을 설치한 환경에서")
    from yesoncheck import native_cache_filler, player_playback

    monkeypatch.setattr(h264_cache_rules, "TARGET_MIN_WIDTH", 1)
    monkeypatch.setattr(native_cache_filler, "IDLE_FILL_DELAY_S", 1e9)  # 채움기는 붙잡아 둠 — 몫만 봄
    monkeypatch.setattr(frame_cache_budget, "FULL_CACHE_HEADROOM_BYTES", 0)  # 작은 RAM 값에 안전장치가 걸리지 않게
    monkeypatch.setattr(frame_cache_budget, "memory_snapshot", lambda: (10 * GIB, 10 * GIB))  # 20% = 2GiB (반으로 나눠도 정확)
    monkeypatch.setattr(player_playback, "native_wanted", lambda: True)
    monkeypatch.setattr(PlayerColorMixin, "_color_native_codecs", lambda self: mac_native_gate.COLOR_CODECS)
    windows = []
    monkeypatch.setattr(error_window, "show_window", lambda text: windows.append(text))
    player = new_player(make_config(str(tmp_path / "config"), {}))
    assert player.open_file("A", h264_clip) is True
    assert player.open_file("B", h264_clip) is True
    a, b = player.cap_a, player.cap_b
    assert type(a).__name__ == type(b).__name__ == "NativeVTCapture"
    wait_until(lambda: a.memory_cache is not None and b.memory_cache is not None)
    a_store, b_store = a.memory_cache, b.memory_cache
    limit = 2 * GIB
    assert REGISTRY.limit() == limit and a_store.share == b_store.share == limit // 2

    player._release_side("B")
    assert player.cap_b is None and b.memory_cache is None and b_store.closed
    assert REGISTRY.live() == 1 and a.memory_cache is a_store and a_store.share == limit == 2 * (limit // 2)
    assert windows == [] and dialogs.criticals == []


# ---------------------------------------------------------------- 메모리에 올라간 구간을 보이는 얇은 줄 (Task 11 — 사용자 요청 2026-12-08)

def cache_bar_children(player):
    from yesoncheck.cache_bar import CacheBar

    return player.positionScroll.findChildren(CacheBar)


@pytest.mark.parametrize("platform", ["win32", "linux"])
def test_cache_bar_exists_only_on_mac(make_player, monkeypatch, platform):
    """macOS가 아니면 줄도 타이머도 없음 — h264_cache_bar·그 타이머는 None, 슬라이더 자식에 CacheBar가 없음. 틱·깨우기·테마는 할 일 없음."""
    with monkeypatch.context() as m:
        m.setattr(sys, "platform", platform)
        player = make_player()
        assert player.h264_cache_bar is None and player._h264_cache_bar_timer is None
        assert cache_bar_children(player) == []
        player._h264_cache_bar_wake()
        player._h264_cache_bar_tick()
        player.set_light_theme()
        player.set_dark_theme()
        assert player.h264_cache_bar is None and cache_bar_children(player) == []


@mac_only
def test_cache_bar_exists_on_mac_as_hidden_slider_child(make_player):
    """macOS면 메인 슬라이더(positionScroll)의 자식으로 하나 — 보관이 없으니 숨김, 타이머는 멈춤, 테마를 따름. 레이아웃은 그대로(자식 위젯)."""
    player = make_player()
    bar = player.h264_cache_bar
    assert cache_bar_children(player) == [bar] and bar.parent() is player.positionScroll
    assert bar.isHidden() and not player._h264_cache_bar_timer.isActive()
    assert player._h264_cache_bar_timer.interval() == player_h264_cache_module().CACHE_BAR_TICK_MS == 250
    assert player.positionScroll.layout() is None
    player.set_light_theme()
    assert bar.dark is False
    player.set_dark_theme()
    assert bar.dark is True


def player_h264_cache_module():
    from yesoncheck import player_h264_cache

    return player_h264_cache


@mac_only
def test_cache_bar_shows_store_ranges_of_a(h264_cache_auto, cache_world, qapp):
    """A의 진짜 보관에 프레임을 넣고 틱 → 줄의 구간 = 보관의 구간(ranges), 장수 = 보관의 count, 보임. 바뀌면 다음 틱이 따라감."""
    player, log = cache_world.player, cache_world.log
    a = cache_world.open("A", "a")
    wait_until(lambda: starts(log) == ["a"])
    store = a.memory_cache
    for n in (0, 1, 2, 3, 10, 11):
        assert store.put(n, a.frames[n])
    player._h264_cache_bar_tick()
    bar = player.h264_cache_bar
    assert bar.ranges == store.ranges() == [(0, 4), (10, 12)] and bar.count == store.count == COUNT
    assert not bar.isHidden()
    assert store.put(4, a.frames[4])
    player._h264_cache_bar_tick()
    assert bar.ranges == [(0, 5), (10, 12)]


@mac_only
def test_cache_bar_hides_when_cache_off_or_capture_replaced(h264_cache_auto, cache_world, qapp):
    """메뉴로 끄면(보관 닫힘) 줄이 숨고 타이머가 멈춤. 다시 켜면 다시 따라감. A를 다른 파일로 바꾸면(옛 보관 닫힘) 숨고, 새 보관이
    붙으면 새 보관의 구간."""
    player, log = cache_world.player, cache_world.log
    a = cache_world.open("A", "a")
    wait_until(lambda: starts(log) == ["a"])
    assert a.memory_cache.put(0, a.frames[0])
    player._h264_cache_bar_tick()
    bar, timer = player.h264_cache_bar, player._h264_cache_bar_timer
    assert not bar.isHidden() and timer.isActive()

    player.set_h264_cache(0)
    assert a.memory_cache is None and bar.isHidden() and not timer.isActive()

    player.set_h264_cache(20)
    assert a.memory_cache is not None and timer.isActive()
    assert a.memory_cache.put(5, a.frames[5])
    player._h264_cache_bar_tick()
    assert bar.ranges == [(5, 6)] and not bar.isHidden()

    log.clear()
    old_store = a.memory_cache
    b = cache_world.open("A", "a2")  # 옛 A 놓음 — 보관 닫힘
    assert old_store.closed
    player._h264_cache_bar_tick()
    assert bar.isHidden() and not timer.isActive()
    wait_until(lambda: starts(log) == ["a2"])
    assert timer.isActive()
    assert b.memory_cache.put(7, b.frames[7])
    player._h264_cache_bar_tick()
    assert bar.ranges == [(7, 8)] and not bar.isHidden()


@mac_only
def test_cache_bar_timer_runs_only_with_live_store(h264_cache_auto, cache_world, qapp):
    """타이머는 A에 살아 있는 보관이 있을 때만 — 끔(0)으로 열면 멈춘 채, 붙인 뒤 돎, 보관을 닫으면 다음 틱에서 스스로 멈춤.
    창을 닫으면 멈춤."""
    player, log = cache_world.player, cache_world.log
    timer = player._h264_cache_bar_timer
    mac_h264_cache.set_preferred(0, mac_h264_cache.SOURCE_PREFS)
    cache_world.open("A", "off")
    pump(qapp)
    assert starts(log) == [] and not timer.isActive()
    mac_h264_cache.set_preferred(20, mac_h264_cache.SOURCE_PREFS)
    a = cache_world.open("A", "on")
    assert not timer.isActive()  # 붙이기는 Qt 차례 — 아직 보관 없음
    wait_until(lambda: starts(log) == ["on"])
    assert timer.isActive()
    a.memory_cache.close()  # 보관만 닫힘(플레이어를 거치지 않음)
    wait_until(lambda: not timer.isActive())  # 진짜 타이머의 틱이 스스로 멈춤
    assert player.h264_cache_bar.isHidden()
    player._h264_cache_bar_wake()  # 살아 있는 보관이 없으면 깨워도 돌지 않음
    assert not timer.isActive()

    a.memory_cache = None
    a.start_memory_cache()
    player._h264_cache_bar_wake()
    assert timer.isActive()
    player.close()
    assert not timer.isActive()


@mac_only
def test_cache_bar_ignores_b_store(h264_cache_auto, cache_world, qapp):
    """줄은 메인 슬라이더 = A의 시간줄이라 A의 보관만 — A에 보관이 없고 B에만 있으면 숨김·타이머 멈춤, B의 구간은 그리지 않음."""
    player, log = cache_world.player, cache_world.log
    a = cache_world.open("A", "a")
    b = cache_world.open("B", "b")
    wait_until(lambda: sorted(starts(log)) == ["a", "b"])
    for n in range(6):
        assert b.memory_cache.put(n, b.frames[n])
    player._h264_cache_bar_tick()
    assert player.h264_cache_bar.ranges == [] and player.h264_cache_bar.isHidden()  # A의 보관은 비어 있음
    a.stop_memory_cache()
    player._h264_cache_bar_tick()
    assert player.h264_cache_bar.isHidden() and not player._h264_cache_bar_timer.isActive()
    player._h264_cache_bar_wake()  # B의 보관만 살아 있음 — 돌지 않음
    assert not player._h264_cache_bar_timer.isActive()
