"""Settings → 'QuickTime과 같은 색 (Mac)' — 체크 항목 하나, prefs.json 저장, 이 창에 바로(다시 그림), 실패 받기, 열 때 기록 (PlayerColorMixin).

- 메뉴는 macOS에서만(sys.platform == "darwin") — Windows·Linux는 sys.platform을 바꾼 창으로 항목이 없음을 본다.
- 체크·활성·툴팁 차례: ① 스트림 아이템 아님(raster·픽스맵) → 해제·비활성·NOT_GL ② 환경 변수 YESONCHECK_MAC_COLOR가 덮음 → 그 값·비활성·ENV_TIP
  ③ 이 창이 색 변환에 실패함 → 해제·활성·FAILED_TIP(사유) ④ 그 밖 → 캐시 값·활성·TIP + SCOPE_TIP.
- 스트림 아이템이 필요한 시험은 YESONCHECK_VIEWPORT=gl을 창 만들기 전에 setenv(offscreen의 강제 GL은 엔진 없는 그리기라 그림은 안 그려짐).
conftest가 YESONCHECK_MAC_COLOR=off를 고정하므로 메뉴를 보는 시험은 지우고(auto), mac_color 상태·HOME은 conftest가 시험마다 처음으로 돌린다.
"""

import os
import sys

import pytest

from tests.native_fakes import new_player  # noqa: F401 (픽스처)
from tests.prores_clips import make_numbered_clip
from tests.test_decoder_menu import make_player, settings_menu  # noqa: F401 (make_player: 픽스처)
from tests.test_work_paths_ui import make_config
from yesoncheck import app, error_window, mac_color, mac_prefs, ui_text

MENU = "QuickTime과 같은 색 (Mac)"
mac_only = pytest.mark.skipif(sys.platform != "darwin", reason="Mac 전용 메뉴")


@pytest.fixture
def gl_player(make_player, monkeypatch):  # noqa: F811 (make_player: 픽스처)
    """GL 뷰포트(스트림 아이템) 창을 만드는 함수 — 토글 auto(설정을 따름)."""
    monkeypatch.setenv("YESONCHECK_VIEWPORT", "gl")
    monkeypatch.delenv("YESONCHECK_MAC_COLOR", raising=False)
    return make_player


@pytest.fixture(scope="module")
def prores_clip(tmp_path_factory):
    """4444 24장 24fps 번호 클립 (파이프 게이트 양성)."""
    path = str(tmp_path_factory.mktemp("qt_color_prores") / "numbered_4444.mov")
    make_numbered_clip(path, count=24, fps="24", profile="4", pix_fmt="yuv444p10le")
    return path


def item(player):
    return [a for a in settings_menu(player).actions() if a.text() == MENU]


class BasisCap:
    """color_basis가 있는 캡처 대역 (네이티브 캡처의 모양) — 창을 닫을 때의 release·isOpened도."""

    def __init__(self, basis=None, error=None):
        self._basis, self._error = basis, error

    def color_basis(self):
        if self._error is not None:
            raise self._error
        return self._basis

    def isOpened(self):  # noqa: N802 (cv2 이름)
        return True

    def release(self):
        pass


@mac_only
def test_menu_follows_the_decoder_menu(gl_player):
    player = gl_player()
    texts = [a.text() for a in settings_menu(player).actions()]
    assert texts[texts.index("재생 디코더 (Mac)") + 1] == MENU and texts.count(MENU) == 1
    [action] = item(player)
    assert action is player.quicktime_color_action and action.isCheckable() and action.isEnabled() and not action.isChecked()
    assert action.toolTip() == ui_text.text(mac_color.TIP_KEY) + ui_text.text(mac_color.SCOPE_TIP_KEY)


@mac_only
def test_menu_first_check_is_on_by_default(gl_player, dialogs):
    """빈 prefs로 켠 창(시작이 app.load_quicktime_color로 캐시를 정한 뒤 창을 만듦) — 메뉴의 처음 체크는 켬(기본값), 활성. 끄면 prefs에 false가 적혀
    다음 시작에도 끔."""
    app.load_quicktime_color()
    player = gl_player()
    [action] = item(player)
    assert action.isChecked() and action.isEnabled() and mac_color.active()
    action.trigger()
    assert mac_prefs.read_prefs()["quicktime_color"] is False and not action.isChecked()
    app.load_quicktime_color()
    assert mac_color.preferred() == (False, "prefs.json")


@pytest.mark.parametrize("platform", ["win32", "linux"])
def test_no_menu_off_mac(make_player, monkeypatch, platform):  # noqa: F811
    with monkeypatch.context() as m:
        m.setattr(sys, "platform", platform)
        player = make_player()
    assert item(player) == [] and player.quicktime_color_action is None
    player._sync_color_menu()


@mac_only
def test_raster_window_disables_with_reason(make_player, monkeypatch, capsys):  # noqa: F811
    monkeypatch.delenv("YESONCHECK_MAC_COLOR", raising=False)
    mac_color.set_preferred(True, mac_color.SOURCE_PREFS)
    player = make_player()  # offscreen 기본 = raster
    [action] = item(player)
    assert not action.isEnabled() and not action.isChecked() and action.toolTip() == "이 창은 GL 화면이 아니어서 쓸 수 없습니다"
    assert "[색] 이 창은 GL 화면이 아니어서 색 변환을 쓸 수 없음 (표시=raster)" in capsys.readouterr().out


@mac_only
def test_raster_window_with_setting_off_logs_nothing(make_player, monkeypatch, capsys):  # noqa: F811
    """설정이 꺼져 있으면 GL이 아닌 창도 기록 줄 없음 (메뉴는 비활성 + 사유)."""
    monkeypatch.delenv("YESONCHECK_MAC_COLOR", raising=False)
    player = make_player()
    [action] = item(player)
    assert not action.isEnabled() and not action.isChecked()
    assert "[색]" not in capsys.readouterr().out


@mac_only
@pytest.mark.parametrize("value", ["on", "off"])
def test_env_override_disables(gl_player, monkeypatch, value):
    monkeypatch.setenv("YESONCHECK_MAC_COLOR", value)
    player = gl_player()
    [action] = item(player)
    assert not action.isEnabled() and action.isChecked() == (value == "on")
    assert action.toolTip() == ui_text.text(mac_color.ENV_TIP_KEYS[value])


@mac_only
def test_choosing_saves_applies_and_logs(gl_player, capsys):
    player = gl_player()
    updates = []
    player.videoWidget.video_item.update = lambda *a: updates.append(1)
    item(player)[0].trigger()
    assert mac_prefs.read_prefs()["quicktime_color"] is True and mac_color.active() and updates
    assert "[색] 설정: 켬 (Settings 메뉴)" in capsys.readouterr().out and item(player)[0].isChecked()
    item(player)[0].trigger()
    assert mac_prefs.read_prefs()["quicktime_color"] is False and not mac_color.active()
    assert "[색] 설정: 끔 (Settings 메뉴)" in capsys.readouterr().out and not item(player)[0].isChecked()


@mac_only
def test_save_failure_reverts_check_and_keeps_cache(gl_player, dialogs, monkeypatch):
    player = gl_player()
    monkeypatch.setattr(mac_prefs, "update_pref", lambda *a, **k: (_ for _ in ()).throw(TimeoutError("잠금")))
    item(player)[0].trigger()
    assert dialogs.criticals and dialogs.criticals[0].startswith("설정을 저장하지 못해 바꾸지 않았습니다.")
    assert not item(player)[0].isChecked() and mac_color.preferred() == (False, "기본값")


@mac_only
def test_failure_unchecks_with_reason_and_keeps_prefs(gl_player, monkeypatch, capsys):
    player = gl_player()
    item(player)[0].trigger()
    before = open(mac_prefs.prefs_path(), encoding="utf-8").read()
    capsys.readouterr()
    player.videoWidget.colorConversionFailed.emit("ColorShaderError: 셰이더 컴파일 실패: x")
    [action] = item(player)
    assert not action.isChecked() and action.isEnabled()
    assert action.toolTip() == "색 변환 실패 — 이 창은 변환 없이 그립니다: ColorShaderError: 셰이더 컴파일 실패: x"
    assert open(mac_prefs.prefs_path(), encoding="utf-8").read() == before and not mac_color.active()
    assert ("[색] 이 창은 색 변환 없이 그립니다 — ColorShaderError: 셰이더 컴파일 실패: x (설정 파일은 그대로)"
            in capsys.readouterr().out)
    resets = []
    player.videoWidget.video_item.reset_color_failure = lambda: resets.append(1)
    action.trigger()  # 다시 고르면 다시 시도
    assert mac_color.active() and resets == [1] and action.isChecked()


@mac_only
def test_item_failure_reaches_the_menu_through_the_widget(gl_player):
    """아이템의 색 실패 콜백 → 위젯의 colorConversionFailed → 플레이어 (fail_session) — 위젯이 스트림 아이템에 콜백을 등록함."""
    player = gl_player()
    item(player)[0].trigger()
    player.videoWidget.video_item._color_failure_callback("ColorConversionError: LUT 없음")
    assert mac_color.failed_reason() == "ColorConversionError: LUT 없음" and not item(player)[0].isChecked()


@mac_only
def test_turning_on_with_open_file_notes_basis_and_repaints(gl_player, capsys):
    player = gl_player()
    player.cap_a, player.filename_a = BasisCap(mac_color.ColorBasis("K709", "CoreMedia709", space=None)), "/tmp/SAMPLE_A.mov"
    item(player)[0].trigger()
    assert "[색] 기준: CoreMedia709 — SAMPLE_A.mov (A)" in capsys.readouterr().out


@mac_only
def test_unconverted_opens_are_logged(gl_player, capsys):
    player = gl_player()
    mac_color.set_preferred(True, mac_color.SOURCE_PREFS)
    player._color_note_opened("A", "/tmp/clip_h264.mp4", object())
    assert ("[색] 변환 없음 — 네이티브가 아닌 영상(ffmpeg 방식·HDR·조건에 맞지 않는 H.264·그 밖의 코덱 — 변환은 VideoToolbox로 연 "
            "ProRes·H.264만): clip_h264.mp4" in capsys.readouterr().out)


def test_scope_tip_names_prores_and_h264():
    """범위 툴팁(④)은 지금 변환하는 것 — VideoToolbox로 연 ProRes와 H.264 — 를 적고, 이미 한 일을 '다음 판'으로 미루지 않음(한/영)."""
    tip = ui_text.text(mac_color.TIP_KEY)
    assert (ui_text.text(mac_color.TIP_KEY) + ui_text.text(mac_color.SCOPE_TIP_KEY)
            == tip + " 지금은 VideoToolbox로 연 ProRes·H.264만 — ffmpeg 방식으로 연 영상·그 밖의 코덱은 그대로입니다.")
    assert "다음 판" not in ui_text.text(mac_color.SCOPE_TIP_KEY)
    ui_text.set_language("en")  # conftest가 시험마다 ko로 되돌림
    scope = ui_text.text(mac_color.SCOPE_TIP_KEY)
    assert scope == (" For now ProRes and H.264 opened with VideoToolbox only — videos opened with the ffmpeg method and "
                     "other codecs stay as they are.")
    assert "ProRes and H.264" in scope and "next version" not in scope


@mac_only
def test_sequence_opens_are_logged(gl_player, capsys, monkeypatch):
    from yesoncheck import player_color
    player = gl_player()
    mac_color.set_preferred(True, mac_color.SOURCE_PREFS)

    class FakeSeq:
        pass

    monkeypatch.setattr(player_color, "ImageSequenceCapture", FakeSeq)
    player._color_note_opened("B", "/tmp/shot/shot.seq", FakeSeq())
    assert "[색] 변환 없음 — 이미지 시퀀스: shot.seq" in capsys.readouterr().out


@mac_only
def test_basis_failure_at_open_is_loud(gl_player, monkeypatch):
    player = gl_player()
    mac_color.set_preferred(True, mac_color.SOURCE_PREFS)
    shown = []
    monkeypatch.setattr(error_window, "show_window", shown.append)
    player._color_note_opened("B", "/tmp/b.mov", BasisCap(error=mac_color.ColorConversionError("형식 확장 없음")))
    assert shown == [f"{mac_color.FAILURE_LINE}\n\nColorConversionError: 형식 확장 없음"] and not mac_color.active()
    assert mac_color.failed_reason() == "ColorConversionError: 형식 확장 없음"


def test_off_note_does_nothing(gl_player, capsys):
    player = gl_player()
    player._color_note_opened("A", "/tmp/x.mov", BasisCap(error=AssertionError("꺼진 길에서 color_basis를 부름")))
    assert "[색]" not in capsys.readouterr().out


@mac_only
def test_language_switch_retranslates_item(gl_player):
    player = gl_player()
    ui_text.set_language("en")
    player.retranslate_settings_menus()
    assert player.quicktime_color_action.text() == "Match QuickTime colors (Mac)"
    assert player.quicktime_color_action.toolTip().startswith("Draws with the colors QuickTime Player shows")


def test_open_file_and_swap_call_the_note(new_player, dialogs, tmp_path, monkeypatch, prores_clip):  # noqa: F811
    """open_file이 연 쪽마다 한 번 _color_note_opened를 부름 (기록·창은 위 시험들이 봄)."""
    player = new_player(make_config(str(tmp_path), {}))
    seen = []
    monkeypatch.setattr(player, "_color_note_opened", lambda side, path, cap: seen.append((side, os.path.basename(path))))
    assert player.open_file("A", prores_clip)
    assert seen == [("A", os.path.basename(prores_clip))]
    assert player.open_file("B", prores_clip)
    assert seen == [("A", os.path.basename(prores_clip)), ("B", os.path.basename(prores_clip))]


# ---------------------------------------------------------------- 창을 다른 모니터로 옮기면 다시 그림 (F2)


def move_window(player):
    from PyQt5.QtCore import QPoint
    from PyQt5.QtGui import QMoveEvent
    from PyQt5.QtWidgets import QApplication
    QApplication.sendEvent(player, QMoveEvent(QPoint(10, 10), QPoint(0, 0)))


@pytest.fixture
def moving(gl_player, monkeypatch):
    """GL 창 + 가짜 모니터 조회(display_at — 부른 점을 at에) + 아이템의 update 횟수. 아이템은 모니터 77에서 변환해 그린 상태로 둠."""
    from yesoncheck import mac_colorsync
    player = gl_player()
    at, display = [], {"id": 77}
    monkeypatch.setattr(mac_colorsync, "display_at", lambda x, y: at.append((x, y)) or display["id"])
    updates = []
    player.videoWidget.video_item.update = lambda *a: updates.append(1)
    player.videoWidget.video_item._color_display = 77
    return player, at, display, updates


@mac_only
def test_moving_to_another_display_repaints_once(moving):
    player, at, display, updates = moving
    mac_color.set_preferred(True, mac_color.SOURCE_PREFS)
    display["id"] = 88
    move_window(player)
    assert len(at) == 1 and updates == [1]


@mac_only
def test_moving_within_the_same_display_does_not_repaint(moving):
    player, at, display, updates = moving
    mac_color.set_preferred(True, mac_color.SOURCE_PREFS)
    move_window(player)
    move_window(player)
    assert len(at) == 2 and updates == []


@mac_only
def test_moving_with_color_off_neither_looks_up_nor_repaints(moving):
    player, at, display, updates = moving
    display["id"] = 88
    move_window(player)
    assert at == [] and updates == []


@pytest.mark.parametrize("platform", ["win32", "linux"])
def test_no_move_filter_off_mac(gl_player, monkeypatch, platform):
    with monkeypatch.context() as m:
        m.setattr(sys, "platform", platform)
        player = gl_player()
    assert player._color_move_filter is None


@mac_only
def test_move_filter_error_does_not_escape(moving, monkeypatch, dialogs, capsys):
    from yesoncheck import mac_colorsync
    from tests.test_mac_app_events import wait_until
    player, at, display, updates = moving
    mac_color.set_preferred(True, mac_color.SOURCE_PREFS)
    monkeypatch.setattr(mac_colorsync, "display_at", lambda x, y: (_ for _ in ()).throw(RuntimeError("모니터 조회 깨짐")))
    move_window(player)  # 필터 밖으로 나가면 PyQt5가 프로세스를 끝냄
    move_window(player)  # 두 번째부터는 창 없이 기록 한 줄
    wait_until(lambda: dialogs.criticals)
    assert len(dialogs.criticals) == 1 and "모니터 조회 깨짐" in dialogs.criticals[0] and updates == []
    err = capsys.readouterr().err
    assert "Traceback" in err and err.count("RuntimeError: 모니터 조회 깨짐") >= 2


# ---------------------------------------------------------------- 한쪽만 변환할 수 있는 와이프 → 툴팁에 한 줄 (F3)

WIPE_LINE = "지금은 와이프의 한쪽이 변환되지 않는 영상이라 양쪽 모두 변환 없이 그립니다"


@mac_only
def test_mixed_wipe_adds_a_tooltip_line_and_removes_it_when_it_ends(gl_player):
    player = gl_player()
    item(player)[0].trigger()  # 켬 — ④ (체크·활성)
    base = ui_text.text(mac_color.TIP_KEY) + ui_text.text(mac_color.SCOPE_TIP_KEY)
    player.videoWidget.colorWipeMixed.emit(True)
    [action] = item(player)
    assert action.toolTip() == f"{base}\n{WIPE_LINE}" and action.isChecked() and action.isEnabled()
    player.videoWidget.colorWipeMixed.emit(False)
    assert action.toolTip() == base


@mac_only
def test_mixed_wipe_line_only_in_the_checked_active_state(gl_player):
    """끈 ④(해제)·실패 ③에서는 붙지 않음 — 변환이 걸려 있지 않으므로."""
    player = gl_player()
    player.videoWidget.colorWipeMixed.emit(True)
    assert WIPE_LINE not in item(player)[0].toolTip()
    item(player)[0].trigger()
    assert WIPE_LINE in item(player)[0].toolTip()
    player.videoWidget.colorConversionFailed.emit("ColorConversionError: x")
    assert WIPE_LINE not in item(player)[0].toolTip()


@mac_only
def test_item_wipe_mixed_reaches_the_menu_through_the_widget(gl_player):
    player = gl_player()
    item(player)[0].trigger()
    player.videoWidget.video_item._wipe_mixed_callback(True)
    assert item(player)[0].toolTip().endswith("\n" + WIPE_LINE)


@mac_only
def test_mixed_wipe_line_follows_the_language(gl_player):
    player = gl_player()
    item(player)[0].trigger()
    player.videoWidget.colorWipeMixed.emit(True)
    ui_text.set_language("en")
    player.retranslate_settings_menus()
    assert player.quicktime_color_action.toolTip().endswith(
        "\nOne side of the wipe is a video that is not converted, so both sides are drawn without conversion for now")


# ---------------------------------------------------------------- 실패 받기 — 다시 그림·순서 (F5·F6)


@mac_only
def test_color_failure_signal_repaints_the_item(gl_player):
    """어느 길로 색 실패가 오든 화면이 변환 없는 그림으로 맞춰지게 _on_color_failed가 아이템을 다시 그림 (아이템의 예약에만 기대지 않음)."""
    player = gl_player()
    item(player)[0].trigger()
    updates = []
    player.videoWidget.video_item.update = lambda *a: updates.append(1)
    player.videoWidget.colorConversionFailed.emit("ColorConversionError: x")
    assert updates == [1]


@mac_only
def test_basis_failure_at_open_fails_the_session_before_the_window(gl_player, monkeypatch):
    """열 때 기준 실패: 창(모달)이 뜨는 순간 이 창은 이미 색 실패 — 모달이 떠 있는 동안 그린 그림이 변환을 다시 걸지 않게."""
    player = gl_player()
    mac_color.set_preferred(True, mac_color.SOURCE_PREFS)
    active_when_shown = []
    monkeypatch.setattr(error_window, "show_window", lambda text: active_when_shown.append(mac_color.active()))
    player._color_note_opened("A", "/tmp/a.mov", BasisCap(error=mac_color.ColorConversionError("형식 확장 없음")))
    assert active_when_shown == [False]


# ---------------------------------------------------------------- 창이 속한 화면·표면 새로 만들기 (F10·F11)

SURFACE_LOG = "[색] 모니터가 바뀌어 창 표면을 새로 만듦"


def pump(rounds=3):
    from PyQt5.QtWidgets import QApplication
    for _ in range(rounds):
        QApplication.processEvents()


@pytest.fixture
def shown(moving):
    """moving + 창을 보임(offscreen) — 창 핸들이 생김. 색은 켬."""
    player, at, display, updates = moving
    mac_color.set_preferred(True, mac_color.SOURCE_PREFS)
    player.show()
    pump()
    move_window(player)  # 처음 판정 — 지금 모니터(77)를 '표면이 맞는 모니터'로 기억(새 창의 표면은 맞음 — 새로 만들지 않음)
    assert not player._color_surface_timer.isActive()
    at.clear()
    updates.clear()
    return player, at, display, updates


def spy_resize(player, monkeypatch):
    """창의 resize 요청을 (폭, 높이)로 기록하고 진짜 resize도 부름 — offscreen 플랫폼은 보이는 최상위 창의 크기를 이벤트 뒤에 반영하므로
    '이 차례에 1픽셀 바꾸고 다음 차례에 되돌림'은 요청의 차례로 봄."""
    from PyQt5.QtCore import QSize
    from PyQt5.QtWidgets import QMainWindow
    calls = []

    def resize(*args):
        size = args[0] if len(args) == 1 else QSize(*args)
        calls.append((size.width(), size.height()))
        QMainWindow.resize(player, size)
    monkeypatch.setattr(player, "resize", resize)
    return calls


def fire_surface_timer(player):
    timer = player._color_surface_timer
    assert timer.isActive() and timer.interval() == 250 and timer.isSingleShot()
    timer.stop()
    timer.timeout.emit()


@mac_only
def test_display_check_uses_the_screen_the_window_belongs_to(shown):
    player, at, display, updates = shown
    move_window(player)
    center = player.windowHandle().screen().geometry().center()
    assert at == [(center.x(), center.y())]


@mac_only
def test_monitor_change_repaints_now_then_recreates_the_surface_after_moving_stops(shown, capsys, monkeypatch):
    player, at, display, updates = shown
    display["id"] = 88
    move_window(player)
    assert updates == [1]  # 바로 한 번
    size = player.size()
    w, h = size.width(), size.height()
    resizes = spy_resize(player, monkeypatch)
    changed = w - 1 if w > player.minimumWidth() else w + 1  # 최소 폭보다 넓으면 줄이고 아니면 늘림
    capsys.readouterr()
    fire_surface_timer(player)
    assert resizes == [(changed, h)] and player.width() == changed and updates == [1]  # 이 차례에는 1픽셀 바뀐 채
    pump()
    assert resizes == [(changed, h), (w, h)] and updates == [1, 1]  # 다음 차례에 정확히 원래 크기 + 다시 그림
    assert player.size() == size
    assert capsys.readouterr().out.count(SURFACE_LOG) == 1


@mac_only
def test_moves_while_the_timer_runs_postpone_it(shown):
    player, at, display, updates = shown
    display["id"] = 88
    move_window(player)
    starts = []
    timer = player._color_surface_timer
    timer.start = lambda *a: starts.append(a)
    player.videoWidget.video_item._color_display = 88  # 그사이 새 모니터에서 그림 — 다음 Move는 같은 모니터
    move_window(player)
    assert starts == [(250,)]


@mac_only
def test_move_within_the_same_display_starts_no_timer(shown):
    player, at, display, updates = shown
    move_window(player)
    assert updates == [] and (getattr(player, "_color_surface_timer", None) is None or not player._color_surface_timer.isActive())


@mac_only
def test_color_off_means_no_lookup_timer_or_resize(shown, monkeypatch):
    player, at, display, updates = shown
    mac_color.set_preferred(False, mac_color.SOURCE_PREFS)
    display["id"] = 88
    resizes = spy_resize(player, monkeypatch)
    move_window(player)
    player.windowHandle().screenChanged.emit(player.windowHandle().screen())
    pump()
    assert at == [] and updates == [] and resizes == []
    assert getattr(player, "_color_surface_timer", None) is None or not player._color_surface_timer.isActive()


@mac_only
def test_window_at_minimum_width_grows_then_restores(shown, monkeypatch):
    player, at, display, updates = shown
    player.setMinimumWidth(player.width())
    pump()
    w, h = player.width(), player.height()
    resizes = spy_resize(player, monkeypatch)
    display["id"] = 88
    move_window(player)
    fire_surface_timer(player)
    assert resizes == [(w + 1, h)]
    pump()
    assert resizes == [(w + 1, h), (w, h)]


@mac_only
@pytest.mark.parametrize("state", ["fullscreen", "minimized", "hidden", "turned_off"])
def test_no_resize_when_fullscreen_minimized_hidden_or_turned_off(shown, monkeypatch, capsys, state):
    player, at, display, updates = shown
    display["id"] = 88
    move_window(player)
    size = player.size()
    resizes = spy_resize(player, monkeypatch)
    from PyQt5.QtCore import Qt
    if state == "fullscreen":
        monkeypatch.setattr(player, "windowState", lambda: Qt.WindowFullScreen)
    elif state == "minimized":
        monkeypatch.setattr(player, "windowState", lambda: Qt.WindowMinimized)
    elif state == "hidden":
        monkeypatch.setattr(player, "isVisible", lambda: False)
    else:
        mac_color.set_preferred(False, mac_color.SOURCE_PREFS)
    capsys.readouterr()
    fire_surface_timer(player)
    pump()
    assert resizes == [] and player.size() == size and SURFACE_LOG not in capsys.readouterr().out


@mac_only
def test_screen_changed_signal_runs_the_same_check(shown):
    player, at, display, updates = shown
    display["id"] = 88
    handle = player.windowHandle()
    handle.screenChanged.emit(handle.screen())
    assert len(at) == 1 and updates == [1] and player._color_surface_timer.isActive()


@mac_only
def test_surface_refresh_error_does_not_escape(shown, monkeypatch, dialogs):
    from tests.test_mac_app_events import wait_until
    player, at, display, updates = shown
    display["id"] = 88
    move_window(player)
    monkeypatch.setattr(player, "resize", lambda *a: (_ for _ in ()).throw(RuntimeError("크기 바꾸기 깨짐")))
    fire_surface_timer(player)  # 타이머 슬롯 밖으로 나가면 PyQt5가 프로세스를 끝냄
    wait_until(lambda: len(dialogs.criticals) >= 2)  # 바꾸기·(먼저 예약한) 되돌리기 둘 다 — 이 시험 안에서 비움
    assert all("크기 바꾸기 깨짐" in text for text in dialogs.criticals)


@mac_only
def test_screen_changed_slot_error_does_not_escape(shown, monkeypatch, dialogs):
    from yesoncheck import mac_colorsync
    from tests.test_mac_app_events import wait_until
    player, at, display, updates = shown
    monkeypatch.setattr(mac_colorsync, "display_at", lambda x, y: (_ for _ in ()).throw(RuntimeError("화면 조회 깨짐")))
    handle = player.windowHandle()
    handle.screenChanged.emit(handle.screen())
    wait_until(lambda: dialogs.criticals)
    assert "화면 조회 깨짐" in dialogs.criticals[0]


# ---------------------------------------------------------------- 표면 새로 만들기의 기억은 그린 것과 따로 (F13)


def wait_ms(ms):
    """진짜 타이머가 울리게 ms 동안 이벤트를 돌림."""
    import time
    from PyQt5.QtWidgets import QApplication
    deadline = time.monotonic() + ms / 1000
    while time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(0.005)
    QApplication.processEvents()


@mac_only
def test_refresh_happens_even_when_the_item_already_painted_on_the_new_display(shown, capsys):
    """버그: 창이 넘을 때 Qt가 배율 변화로 먼저 그려 아이템이 이미 새 모니터(88)로 그렸어도 — 표면 새로 만들기는 한 번 일어남."""
    player, at, display, updates = shown
    display["id"] = 88
    player.videoWidget.video_item._color_display = 88  # Qt의 그리기가 판정보다 먼저 새 모니터로 그림
    size = player.size()
    capsys.readouterr()
    move_window(player)
    assert updates == []  # 그린 모니터는 이미 맞음 — 바로 다시 그릴 것 없음
    wait_ms(400)  # 진짜 250ms 타이머 + 되돌리기 차례
    assert capsys.readouterr().out.count(SURFACE_LOG) == 1 and player.size() == size and updates == [1]


@mac_only
def test_cross_and_come_back_within_the_debounce_refreshes_once(shown, capsys):
    """끌다가 다른 모니터로 넘었다 타이머 전에 되돌아와도 한 번 새로 만듦 — 되돌아오는 것도 넘기(배율 변화·표면 다시 만듦)라 표면이 그 모니터의 표지로 남을
    수 있음(끝 검토 Important — 컨트롤러 결정: 마지막 새로 만들기 뒤 모니터가 한 번이라도 바뀌었으면, 어디서 멎든 한 번)."""
    player, at, display, updates = shown
    capsys.readouterr()
    display["id"] = 88
    move_window(player)
    display["id"] = 77
    move_window(player)
    wait_ms(400)
    assert capsys.readouterr().out.count(SURFACE_LOG) == 1
    move_window(player)
    wait_ms(400)
    assert SURFACE_LOG not in capsys.readouterr().out  # 그 뒤 같은 모니터 안의 Move는 없음


@mac_only
def test_refresh_skipped_while_minimized_runs_when_the_window_state_returns(shown, monkeypatch, capsys):
    """멎은 때 최소화(·숨김·전체화면)라 건너뛴 새로 만들기는 남아 있다가, Move 없이 창 상태만 돌아와도(WindowStateChange) 한 번."""
    from PyQt5.QtCore import Qt
    from PyQt5.QtCore import QEvent
    from PyQt5.QtWidgets import QApplication
    player, at, display, updates = shown
    capsys.readouterr()
    display["id"] = 88
    move_window(player)
    minimized = {"on": True}
    monkeypatch.setattr(player, "windowState", lambda: Qt.WindowMinimized if minimized["on"] else Qt.WindowNoState)
    wait_ms(400)
    assert SURFACE_LOG not in capsys.readouterr().out
    minimized["on"] = False  # 최소화를 풂 — Move는 오지 않음
    QApplication.sendEvent(player, QEvent(QEvent.WindowStateChange))
    wait_ms(400)
    assert capsys.readouterr().out.count(SURFACE_LOG) == 1
    QApplication.sendEvent(player, QEvent(QEvent.WindowStateChange))
    wait_ms(400)
    assert SURFACE_LOG not in capsys.readouterr().out  # 한 번뿐


@mac_only
def test_window_state_change_with_color_off_does_nothing(shown_off, capsys):
    from PyQt5.QtCore import Qt
    from PyQt5.QtCore import QEvent
    from PyQt5.QtWidgets import QApplication
    player, at, display, updates = shown_off
    QApplication.sendEvent(player, QEvent(QEvent.WindowStateChange))
    wait_ms(300)
    assert at == [] and not player._color_surface_timer.isActive() and SURFACE_LOG not in capsys.readouterr().out


def forget_surface(player, at):
    """아직 아무 판정도 없던 상태로 (표면 기억·앞 판정 없음)."""
    player._color_surface_display = None
    player._color_last_display = None
    at.clear()


@mac_only
def test_first_check_from_screen_changed_is_a_crossing(moving, capsys):
    """screenChanged는 정의상 넘기 — 아직 기억이 없을 때 처음 판정이 이것이면 '기억만'이 아니라 한 번 새로 만듦."""
    player, at, display, updates = moving
    mac_color.set_preferred(True, mac_color.SOURCE_PREFS)
    player.show()
    pump()
    forget_surface(player, at)  # 보일 때의 Move가 먼저 판정했을 수 있음 — 처음 판정이 screenChanged인 때를 만듦
    capsys.readouterr()
    display["id"] = 88
    handle = player.windowHandle()
    handle.screenChanged.emit(handle.screen())
    wait_ms(400)
    assert capsys.readouterr().out.count(SURFACE_LOG) == 1


@mac_only
def test_first_check_from_a_move_only_remembers(moving, capsys):
    player, at, display, updates = moving
    mac_color.set_preferred(True, mac_color.SOURCE_PREFS)
    player.show()
    pump()
    forget_surface(player, at)
    capsys.readouterr()
    display["id"] = 88  # 처음 판정의 모니터 — Move에서 오면 기억만
    move_window(player)
    wait_ms(400)
    assert len(at) == 1 and player._color_surface_display == 88 and SURFACE_LOG not in capsys.readouterr().out and not player._color_surface_timer.isActive()


@mac_only
def test_after_a_refresh_moves_within_the_same_monitor_do_not_refresh_again(shown, capsys):
    player, at, display, updates = shown
    capsys.readouterr()
    display["id"] = 88
    move_window(player)
    wait_ms(400)
    player.videoWidget.video_item._color_display = 88
    move_window(player)
    move_window(player)
    wait_ms(400)
    assert capsys.readouterr().out.count(SURFACE_LOG) == 1 and not player._color_surface_timer.isActive()


@mac_only
def test_unconverted_content_refreshes_once_per_crossing_and_not_on_later_moves(shown, capsys):
    """변환하지 않는 그림(set_frame·섞인 와이프 — 아이템의 그린 모니터가 옛 77에 머묾)이어도 넘을 때마다 한 번, 그 뒤 Move마다 되풀이하지 않음
    (끝 검토 minor 1 — 예전에는 Move가 멎을 때마다 1픽셀 크기 변화·기록이 되풀이됐음)."""
    player, at, display, updates = shown
    capsys.readouterr()
    display["id"] = 88
    move_window(player)
    wait_ms(400)
    for _ in range(3):
        move_window(player)
        wait_ms(300)
    display["id"] = 77
    move_window(player)
    wait_ms(400)
    out = capsys.readouterr().out
    assert out.count(SURFACE_LOG) == 2  # 77 → 88, 88 → 77 — 넘을 때마다 한 번
    assert updates.count(1) <= 4  # 바로 다시 그리기도 넘을 때만(되돌리기 뒤 다시 그림 포함) — Move마다가 아님


@pytest.fixture
def shown_off(moving):
    """moving + 창을 보임, 색은 끔."""
    player, at, display, updates = moving
    player.show()
    pump()
    return player, at, display, updates


@mac_only
def test_turning_on_from_the_menu_refreshes_the_surface_once(shown_off, capsys):
    """끈 동안 넘은 창의 표면은 이미 옛 표지일 수 있음 — 메뉴로 켜면 한 번 새로 만듦(같은 타이머)."""
    player, at, display, updates = shown_off
    capsys.readouterr()
    item(player)[0].trigger()
    assert player._color_surface_timer.isActive()
    wait_ms(400)
    assert capsys.readouterr().out.count(SURFACE_LOG) == 1
    move_window(player)
    wait_ms(400)
    assert SURFACE_LOG not in capsys.readouterr().out


@mac_only
def test_turning_off_from_the_menu_does_nothing(shown_off, capsys):
    player, at, display, updates = shown_off
    item(player)[0].trigger()
    wait_ms(400)
    capsys.readouterr()
    at.clear()
    item(player)[0].trigger()  # 끔
    display["id"] = 88
    move_window(player)
    wait_ms(400)
    assert at == [] and SURFACE_LOG not in capsys.readouterr().out and not player._color_surface_timer.isActive()


@mac_only
def test_startup_with_color_on_does_not_refresh(gl_player, monkeypatch, capsys):
    from yesoncheck import mac_colorsync
    monkeypatch.setattr(mac_colorsync, "display_at", lambda x, y: 77)
    mac_color.set_preferred(True, mac_color.SOURCE_PREFS)
    player = gl_player()
    player.show()
    wait_ms(400)
    assert SURFACE_LOG not in capsys.readouterr().out and not player._color_surface_timer.isActive()


def v_mode(player):
    player.toggle_controls()
    wait_ms(250)
    assert not player.controls_visible and player.overlayFrame.isVisible()
    player.overlayFrame.move(33, 44)


@mac_only
def test_surface_refresh_keeps_the_v_mode_controller_where_the_user_put_it(shown):
    player, at, display, updates = shown
    v_mode(player)
    display["id"] = 88
    move_window(player)
    wait_ms(600)  # 타이머 250 + 되돌리기 + resizeEvent의 100ms 재배치가 있었다면 그것까지
    assert (player.overlayFrame.x(), player.overlayFrame.y()) == (33, 44)
    assert not player._color_surface_resizing


@mac_only
def test_ordinary_resize_still_repositions_the_v_mode_controller(shown):
    player, at, display, updates = shown
    v_mode(player)
    player.resize(player.width() + 20, player.height())
    wait_ms(300)
    assert (player.overlayFrame.x(), player.overlayFrame.y()) != (33, 44)


@mac_only
def test_window_at_its_layout_minimum_grows_then_restores(shown, monkeypatch):
    """레이아웃의 최소 크기에 닿은 창(setMinimumWidth(0)이어도 최상위 창의 레이아웃이 minimumWidth를 그 크기로 둠) — 늘렸다 되돌림."""
    player, at, display, updates = shown
    player.setMinimumWidth(0)
    player.resize(player.minimumSizeHint().width(), player.height())
    pump()
    w, h = player.width(), player.height()
    assert w <= player.minimumSizeHint().width()
    resizes = spy_resize(player, monkeypatch)
    display["id"] = 88
    move_window(player)
    fire_surface_timer(player)
    assert resizes == [(w + 1, h)] and player.width() == w + 1
    pump()
    assert resizes == [(w + 1, h), (w, h)] and player.width() == w


@mac_only
def test_failure_right_after_the_one_pixel_change_still_restores_the_exact_size(shown, monkeypatch, dialogs):
    """1픽셀 바꾼 직후 무엇이 실패해도 창이 1픽셀 어긋난 채 남지 않음 — 되돌리기를 바꾸기보다 먼저 예약."""
    from PyQt5.QtCore import QSize
    from PyQt5.QtWidgets import QMainWindow
    from tests.test_mac_app_events import wait_until
    player, at, display, updates = shown
    size = player.size()
    calls = []

    def resize(*args):
        target = args[0] if len(args) == 1 else QSize(*args)
        QMainWindow.resize(player, target)
        calls.append(target)
        if len(calls) == 1:
            raise RuntimeError("바꾼 뒤 실패")
    monkeypatch.setattr(player, "resize", resize)
    display["id"] = 88
    move_window(player)
    fire_surface_timer(player)
    wait_until(lambda: dialogs.criticals)
    pump()
    assert player.size() == size and len(calls) == 2 and "바꾼 뒤 실패" in dialogs.criticals[0]


@mac_only
def test_skipped_refresh_after_cross_and_return_stays_pending(shown, monkeypatch, capsys):
    """넘었다 되돌아와(지금 모니터 = 기억한 모니터) 멎은 때 최소화라 건너뛰어도 '새로 만들 것 있음'은 남음 — 창 상태가 돌아오면 한 번."""
    from PyQt5.QtCore import QEvent, Qt
    from PyQt5.QtWidgets import QApplication
    player, at, display, updates = shown
    capsys.readouterr()
    display["id"] = 88
    move_window(player)
    display["id"] = 77
    move_window(player)
    minimized = {"on": True}
    monkeypatch.setattr(player, "windowState", lambda: Qt.WindowMinimized if minimized["on"] else Qt.WindowNoState)
    wait_ms(400)
    assert SURFACE_LOG not in capsys.readouterr().out
    minimized["on"] = False
    QApplication.sendEvent(player, QEvent(QEvent.WindowStateChange))
    wait_ms(400)
    assert capsys.readouterr().out.count(SURFACE_LOG) == 1
