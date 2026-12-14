"""스크린샷 복사를 창에 잇는 길 — S(ㄴ) 키·주석 패널 단추·Tools 메뉴·창을 닫을 때 틀 닫기.

틀 자체(자리·키·찍기)는 test_screenshot_frame·test_screenshot_capture가 봄 — 여기는 주인 창과의 이음만.
"""

import pytest
from PyQt5 import sip
from PyQt5.QtCore import QEvent, Qt
from PyQt5.QtGui import QKeyEvent
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

from tests.test_main_menus import key_event, open_menu, press
from tests.test_screenshot_capture import active_overlay, fake_grab, press_key, wait_until
from tests.test_work_paths_ui import make_config, new_player  # noqa: F401 (new_player: 픽스처)
from yesoncheck import player_screenshot, screenshot_rules as sr


@pytest.fixture
def player(new_player, dialogs, tmp_path, qapp, monkeypatch):  # noqa: F811
    monkeypatch.setattr(player_screenshot, "CAPTURE_DELAY_MS", 20)
    p = new_player(make_config(str(tmp_path), {}))
    p.resize(1000, 700)
    p.show()
    assert wait_until(p.isVisible)
    qapp.processEvents()
    yield p
    p._screenshot_close(immediate=True)


@pytest.fixture
def shown(player, qapp):
    QApplication.setActiveWindow(player)
    QTest.qWait(250)  # show() 100ms 뒤의 force_focus 타이머를 먼저 보냄
    return player


def test_s_and_hangul_open_the_frame(player):
    press(player, Qt.Key_S, "s")
    assert player._screenshot_frame is not None
    player._screenshot_close()
    press(player, 0, "ㄴ")
    assert player._screenshot_frame is not None


def test_s_from_a_focused_list_goes_through_the_filter(player):
    assert player.eventFilter(player.sidebar, key_event(Qt.Key_S, "s")) is True
    assert player._screenshot_frame is not None


def test_ctrl_s_is_not_the_shortcut(player):
    modifiers = [Qt.ControlModifier, Qt.AltModifier, Qt.MetaModifier]
    for modifier in modifiers:
        player.keyPressEvent(key_event(Qt.Key_S, "s", modifier))
        player.eventFilter(player.sidebar, key_event(Qt.Key_S, "s", modifier))
    assert player._screenshot_frame is None


def test_typing_s_in_an_input_field_is_not_the_shortcut(shown):
    field = shown.transportBar.frameField
    field.setFocus()
    QTest.qWait(30)
    assert QApplication.focusWidget() is field
    QTest.keyClick(field, Qt.Key_S, Qt.NoModifier)
    assert shown._screenshot_frame is None


def overlay_with_focus(player):
    """틀이 열린 뒤 키보드 포커스가 틀의 창 위젯에 올 때까지 기다려 그 위젯을 돌려줌 (진짜 키 누름이 가는 곳)."""
    frame = player._screenshot_frame
    assert wait_until(lambda: QApplication.focusWidget() in frame.overlays), \
        f"포커스 위젯이 틀 창이 아님: {QApplication.focusWidget()!r}"
    return QApplication.focusWidget()


def send_key(widget, key, text="", repeat=False):
    event = QKeyEvent(QEvent.KeyPress, key, Qt.NoModifier, text, repeat)
    event.ignore()
    QApplication.sendEvent(widget, event)
    return event


def test_held_s_opens_frame_once_without_copying(player):
    order = []
    player._screenshot_grab = fake_grab(order, player)
    press(player, Qt.Key_S, "s")
    frame = player._screenshot_frame
    target = overlay_with_focus(player)
    for _ in range(3):
        assert send_key(target, Qt.Key_S, "s", repeat=True).isAccepted()
    assert player._screenshot_pending is None and player._screenshot_frame is frame and frame.is_open
    # 대조: 같은 창이 반복 아닌 Enter는 살아 있는 처리기로 받아 복사를 시작함 — 위 반복 키는 '무시'가 아니라 '삼킴'
    assert send_key(target, Qt.Key_Return).isAccepted()
    assert player._screenshot_pending is not None
    # 주인 창에 온 자동 반복도 삼킴
    player._screenshot_close()
    player.keyPressEvent(key_event(Qt.Key_S, "s", repeat=True))
    assert player._screenshot_frame is None
    assert order == []


def test_keys_while_frame_is_up_do_not_reach_the_main_window(player, monkeypatch):
    seen = []
    monkeypatch.setattr(player, "run_key_shortcut", lambda e: seen.append(("run_key_shortcut", e.key())) or False)
    monkeypatch.setattr(player, "keyPressEvent", lambda e: seen.append(("keyPressEvent", e.key())))
    player.start_screenshot()
    frame = player._screenshot_frame
    target = overlay_with_focus(player)
    rect = frame.rect
    for k, t in ((Qt.Key_Space, " "), (Qt.Key_O, "o"), (Qt.Key_Left, "")):
        assert send_key(target, k, t).isAccepted(), k
    assert seen == []
    assert frame.is_open and frame.rect == rect and player._screenshot_pending is None


def test_panel_button_and_tools_menu_open_the_frame(player):
    assert not player.annotationModeButton.isChecked() and player.cap_a is None  # 영상·주석 모드 없이도
    assert player.annotationScreenshotButton.isEnabled()
    player.annotationScreenshotButton.click()
    assert player._screenshot_frame is not None
    player._screenshot_close()
    open_menu(player, "tools")
    player.menu_actions["menu.tools.screenshot"].trigger()
    assert player._screenshot_frame is not None


def test_tools_item_is_a_plain_action(player):
    action = player.menu_actions["menu.tools.screenshot"]
    assert not action.isCheckable() and action.text() == "스크린샷 복사 (S)"


def test_button_is_in_the_annotation_page_after_the_mode_button(player):
    widgets = player.annotation_ui_widgets
    assert widgets[widgets.index(player.annotationModeButton) + 1] is player.annotationScreenshotButton
    assert player.annotationScreenshotButton.styleSheet() == ""


def test_button_stays_enabled_with_annotation_mode_on_and_off(player):
    player.annotationModeButton.setChecked(True)
    assert player.annotationScreenshotButton.isEnabled()
    player.annotationModeButton.setChecked(False)
    assert player.annotationScreenshotButton.isEnabled()


def test_panel_button_follows_language(player):
    button = player.annotationScreenshotButton
    assert button.text() == "스크린샷"
    player.set_ui_language("en")
    assert button.text() == "Screenshot" and button.toolTip().endswith("(S)")
    assert player.menu_actions["menu.tools.screenshot"].text() == "Copy screenshot (S)"
    player.set_ui_language("ko")
    assert button.text() == "스크린샷"


def test_remembered_rect_on_missing_screen_falls_back_to_video_area(player, monkeypatch):
    screen = player_screenshot.screen_specs()[0]
    ax, ay, aw, ah = screen.geometry
    gone = (ax + aw, 0, 1000, 700)  # 지금은 없는 화면 B에서 맞춘 사각형
    player._screenshot_memory = ("B", gone, (ax + aw + 100, 100, 300, 200))
    monkeypatch.setattr(player_screenshot, "screen_specs", lambda: [screen])
    player.start_screenshot()
    frame = player._screenshot_frame
    assert (frame.spec, frame.rect) == sr.default_rect(player._screenshot_video_area(), [screen])


def test_close_with_frame_open_closes_overlays(player):
    player.start_screenshot()
    overlays = list(player._screenshot_frame.overlays)
    player.close()
    assert player._screenshot_frame is None
    assert all(sip.isdeleted(o) for o in overlays)


def test_close_while_capture_pending_does_not_grab(player):
    order = []
    player._screenshot_grab = fake_grab(order, player)
    player.start_screenshot()
    press_key(active_overlay(player._screenshot_frame), Qt.Key_Return)
    assert player._screenshot_pending is not None
    player.close()
    assert player._screenshot_pending is None and not player._screenshot_timer.isActive()
    QTest.qWait(80)
    assert order == []


def test_close_for_update_closes_frame(player):
    player.start_screenshot()
    overlays = list(player._screenshot_frame.overlays)
    player.close_for_update()
    assert all(sip.isdeleted(o) for o in overlays)
