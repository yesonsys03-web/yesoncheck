"""스크린샷 복사를 창에 잇는 길 — S(ㄴ) 키·재생 줄 단추·Tools 메뉴·창을 닫을 때 틀 닫기.

틀 자체(자리·키·찍기)는 test_screenshot_frame·test_screenshot_capture가 봄 — 여기는 주인 창과의 이음만.
"""

import time

import pytest
from PyQt5 import sip
from PyQt5.QtCore import QEvent, QPoint, QRect, Qt
from PyQt5.QtGui import QKeyEvent
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

from tests.shot_slot_errors import slot_errors  # noqa: F401 (autouse 픽스처 — Qt 슬롯에서 빠져나간 예외를 실패로)
from tests.shot_frame_patch import patch_frame_global
from tests.test_main_menus import key_event, open_menu, press
from tests.test_screenshot_frame import FakeScreen
from tests.test_screenshot_capture import (active_overlay, mouse, copy_and_wait, drag, fake_grab, move_frame_to, open_video, platform_sys,
                                          press_key, resize_to, two_screens, wait_until)  # noqa: F401 (two_screens: 픽스처)
from tests.test_work_paths_ui import make_config, new_player  # noqa: F401 (new_player: 픽스처)
from yesoncheck import player_screenshot, screenshot_frame, screenshot_rules as sr


@pytest.fixture
def player(new_player, dialogs, tmp_path, qapp, monkeypatch):  # noqa: F811
    monkeypatch.setattr(player_screenshot, "CAPTURE_DELAY_MS", 20)
    # 화면 찍기 길(대역 grab)을 보는 시험 — Mac 창 안은 앱 그림 길이라 플랫폼을 Windows로 고정; Mac 길은 test_screenshot_permission·test_screenshot_inwindow
    monkeypatch.setattr(player_screenshot, "sys", platform_sys("win32"))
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


def test_transport_button_and_tools_menu_open_the_frame(player):
    assert not player.annotationModeButton.isChecked() and player.cap_a is None  # 영상·주석 모드 없이도
    assert player.screenshotButton is player.transportBar.screenshotButton
    assert player.screenshotButton.isEnabled()
    player.screenshotButton.click()
    assert player._screenshot_frame is not None
    assert not player.screenshotButton.isChecked()  # 누르는 단추 — 켜진 채 남지 않음
    player._screenshot_close()
    open_menu(player, "tools")
    player.menu_actions["menu.tools.screenshot"].trigger()
    assert player._screenshot_frame is not None


def test_tools_item_is_a_plain_action(player):
    action = player.menu_actions["menu.tools.screenshot"]
    assert not action.isCheckable() and action.text() == "스크린샷 복사 (S)"


def test_button_is_on_the_transport_bar_not_in_the_annotation_page(player):
    assert not hasattr(player, "annotationScreenshotButton")
    assert player.screenshotButton not in player.annotation_ui_widgets
    assert player.screenshotButton.parentWidget() is player.transportBar.toolGroup


def test_button_stays_enabled_with_annotation_mode_playlist_and_no_video(player):
    assert player.cap_a is None and player.screenshotButton.isEnabled()
    player.annotationModeButton.setChecked(True)
    assert player.screenshotButton.isEnabled()
    player.annotationModeButton.setChecked(False)
    assert player.screenshotButton.isEnabled()
    player.is_playlist_playing = True
    try:
        assert player.screenshotButton.isEnabled()
    finally:
        player.is_playlist_playing = False


def test_transport_button_follows_language(player):
    button = player.screenshotButton
    assert button.text() == "스크린샷"
    player.set_ui_language("en")
    assert button.text() == "Screenshot" and button.toolTip().endswith("(S)")
    assert player.menu_actions["menu.tools.screenshot"].text() == "Copy screenshot (S)"
    player.set_ui_language("ko")
    assert button.text() == "스크린샷"


def test_close_with_frame_open_closes_overlays(player):
    player._screenshot_grab = fake_grab([], player)
    player.start_screenshot()
    overlays = list(player._screenshot_frame.overlays)
    copy_and_wait(player)                           # 복사 뒤에도 틀이 남음 — 창을 닫으면 같이 닫힘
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


# 최종 리뷰 고침 (F3·F4·F5·F14) -----------------------------------------------------------------------------

def f5_recorder(player):
    """메인 창의 F5 QShortcut(사이드바 새로고침)이 돌았는지 — 그 단축키의 activated에 기록을 이음
    (처리기는 만들 때 바운드 메서드로 이어져 인스턴스 속성을 바꿔도 닿지 않으므로 신호로 셈)."""
    from PyQt5.QtGui import QKeySequence
    from PyQt5.QtWidgets import QShortcut
    fired = []
    shortcuts = [sc for sc in player.findChildren(QShortcut) if sc.key() == QKeySequence(Qt.Key_F5)]
    assert len(shortcuts) == 1
    shortcuts[0].activated.connect(lambda: fired.append("F5"))
    return fired


def test_main_window_shortcut_does_not_fire_from_the_frame(shown):
    """F3 — 틀 창에 포커스가 있을 때 F5는 메인 창의 새로고침을 부르지 않고 틀은 열린 채."""
    fired = f5_recorder(shown)
    QTest.keyClick(shown, Qt.Key_F5)                      # 대조: 틀이 없으면 같은 키가 단축키를 부름
    assert fired == ["F5"]
    shown.start_screenshot()
    frame = shown._screenshot_frame
    target = overlay_with_focus(shown)
    QTest.keyClick(target, Qt.Key_F5)
    QTest.qWait(20)
    assert fired == ["F5"] and shown._screenshot_frame is frame and frame.is_open


def test_focus_to_main_window_keeps_the_frame_shown(shown, capsys):
    """F4 — 틀이 뜬 채 메인 창이 활성이 되어도 틀은 그대로 보임(2026-12-17), 기록에 '틀 비움' 없음."""
    shown.start_screenshot()
    frame = shown._screenshot_frame
    overlay_with_focus(shown)
    capsys.readouterr()
    shown.activateWindow()
    assert wait_until(shown.isActiveWindow)
    assert shown._screenshot_frame is frame and not frame.is_away
    assert all(o.isVisible() for o in frame.overlays)
    out = capsys.readouterr().out
    assert "틀 비움" not in out and "취소" not in out


def test_main_window_esc_closes_the_frame_in_one_press(shown, capsys):
    """설계 §7.8 — 플레이어 창이 활성일 때(제목 막대를 끌거나 눌러 키보드가 플레이어로 간 뒤)의 Esc도 틀을 한 번에 닫음."""
    shown.start_screenshot()
    frame = shown._screenshot_frame
    overlay_with_focus(shown)
    shown.activateWindow()
    assert wait_until(shown.isActiveWindow)
    capsys.readouterr()
    QTest.keyClick(shown, Qt.Key_Escape)
    QTest.qWait(20)
    assert shown._screenshot_frame is None and not frame.is_open
    assert "[스크린샷] 취소 (esc)" in capsys.readouterr().out


def test_esc_from_a_focused_sidebar_list_closes_the_frame(shown, capsys):
    shown.start_screenshot()
    overlay_with_focus(shown)
    shown.activateWindow()
    assert wait_until(shown.isActiveWindow)
    shown.sidebar.setFocus()
    capsys.readouterr()
    QTest.keyClick(shown.sidebar, Qt.Key_Escape)       # 필터 길 — 목록이 받는 키도 플레이어 필터를 지남
    QTest.qWait(20)
    assert shown._screenshot_frame is None
    assert "[스크린샷] 취소 (esc)" in capsys.readouterr().out


def test_player_esc_while_drawing_discards_only_the_stroke(shown, capsys):
    shown.start_screenshot()
    frame = shown._screenshot_frame
    frame.set_tool("pencil")
    x, y = frame.rect[:2]
    overlay = active_overlay(frame)
    gx, gy = frame.spec.geometry[:2]
    mouse(overlay, QEvent.MouseButtonPress, (x + 20 - gx, y + 20 - gy))
    mouse(overlay, QEvent.MouseMove, (x + 60 - gx, y + 50 - gy), Qt.LeftButton)
    assert frame._layer.drawing
    capsys.readouterr()
    assert shown.handle_screenshot_escape_key(key_event(Qt.Key_Escape)) is True
    assert shown._screenshot_frame is frame and frame.is_open and not frame._layer.drawing
    assert "취소" not in capsys.readouterr().out
    mouse(overlay, QEvent.MouseButtonRelease, (x + 60 - gx, y + 50 - gy))
    assert shown.handle_screenshot_escape_key(key_event(Qt.Key_Escape)) is True     # 두 번째 Esc가 틀을 닫음
    assert shown._screenshot_frame is None


def test_key_press_event_path_also_closes_the_frame(player, capsys):
    """eventFilter를 거치지 않고 keyPressEvent로 바로 온 Esc도 (두 번째 호출 자리)."""
    player.start_screenshot()
    capsys.readouterr()
    event = key_event(Qt.Key_Escape)
    player.keyPressEvent(event)
    assert player._screenshot_frame is None and event.isAccepted()
    assert "[스크린샷] 취소 (esc)" in capsys.readouterr().out


def test_player_esc_in_a_text_field_goes_to_the_field(shown):
    shown.start_screenshot()
    frame = shown._screenshot_frame
    overlay_with_focus(shown)
    shown.activateWindow()
    assert wait_until(shown.isActiveWindow)
    field = shown.transportBar.frameField
    field.setFocus()
    assert QApplication.focusWidget() is field
    assert shown.handle_screenshot_escape_key(key_event(Qt.Key_Escape)) is False
    QTest.keyClick(field, Qt.Key_Escape)
    QTest.qWait(20)
    assert shown._screenshot_frame is frame and frame.is_open


def test_the_frame_takes_the_escape_before_annotation_mode(shown, tmp_path):
    open_video(shown, tmp_path)
    shown.annotationModeButton.setChecked(True)
    assert shown.annotationModeButton.isChecked()
    shown.start_screenshot()
    overlay_with_focus(shown)
    shown.activateWindow()
    assert wait_until(shown.isActiveWindow)
    QTest.keyClick(shown, Qt.Key_Escape)
    QTest.qWait(20)
    assert shown._screenshot_frame is None and shown.annotationModeButton.isChecked()   # 첫 Esc는 틀만
    QTest.keyClick(shown, Qt.Key_Escape)
    QTest.qWait(20)
    assert not shown.annotationModeButton.isChecked()                                    # 둘째 Esc가 주석 모드를 끔


@pytest.mark.parametrize("modifier", [Qt.ControlModifier, Qt.AltModifier, Qt.MetaModifier])
def test_player_esc_with_ctrl_alt_meta_is_not_handled(player, modifier):
    player.start_screenshot()
    frame = player._screenshot_frame
    assert player.handle_screenshot_escape_key(key_event(Qt.Key_Escape, "", modifier)) is False
    assert player._screenshot_frame is frame and frame.is_open


def test_player_esc_auto_repeat_is_swallowed(player, capsys):
    player.start_screenshot()
    frame = player._screenshot_frame
    capsys.readouterr()
    assert player.handle_screenshot_escape_key(key_event(Qt.Key_Escape, "", repeat=True)) is True
    assert player._screenshot_frame is frame and frame.is_open and "취소" not in capsys.readouterr().out


def test_player_esc_with_no_frame_is_the_old_annotation_behaviour(shown, tmp_path):
    open_video(shown, tmp_path)
    assert shown._screenshot_frame is None
    assert shown.handle_screenshot_escape_key(key_event(Qt.Key_Escape)) is False
    shown.annotationModeButton.setChecked(True)
    assert shown.annotationModeButton.isChecked()
    QTest.keyClick(shown, Qt.Key_Escape)
    assert not shown.annotationModeButton.isChecked()


def test_player_esc_is_ignored_by_a_busy_frame_and_other_keys_are_not_taken(player):
    player.start_screenshot()
    frame = player._screenshot_frame
    assert player.handle_screenshot_escape_key(key_event(Qt.Key_A, "a")) is False
    frame._busy = True
    try:
        assert player.handle_screenshot_escape_key(key_event(Qt.Key_Escape)) is True
        assert player._screenshot_frame is frame and frame.is_open
    finally:
        frame._busy = False


def test_player_esc_failure_is_reported_not_swallowed(player, monkeypatch):
    player.start_screenshot()
    reports = []
    monkeypatch.setattr(player_screenshot.error_window, "report_from_handler", lambda *a, **k: reports.append(a))
    monkeypatch.setattr(player._screenshot_frame, "handle_key", lambda event: 1 / 0)
    assert player.handle_screenshot_escape_key(key_event(Qt.Key_Escape)) is True
    assert len(reports) == 1


def test_opening_the_frame_does_not_cancel_itself(shown, capsys):
    """F4 — 틀을 띄우고 활성화하는 동안(메인 → 틀)과 그 뒤 잠시는 취소가 나지 않음."""
    shown.start_screenshot()
    frame = shown._screenshot_frame
    overlay_with_focus(shown)
    QTest.qWait(200)
    assert shown._screenshot_frame is frame and frame.is_open
    assert "취소" not in capsys.readouterr().out


def test_start_while_open_reactivates_the_frame(player):
    """F5 — 틀이 열린 채 S를 또 누르면 같은 틀을 다시 활성화(새 틀 없음), 찍기를 기다리는 동안은 아무것도."""
    order = []
    player._screenshot_grab = fake_grab(order, player)
    player.start_screenshot()
    frame = player._screenshot_frame
    calls = []
    frame.activate = lambda: calls.append("activate")
    player.start_screenshot()
    assert player._screenshot_frame is frame and calls == ["activate"]
    press_key(active_overlay(frame), Qt.Key_Return)
    player.start_screenshot()
    assert calls == ["activate"]
    assert wait_until(lambda: player._screenshot_pending is None and not frame.is_busy)
    assert player._screenshot_frame is frame       # 복사 뒤에도 같은 틀 — S는 그 틀을 다시 활성화
    calls.clear()
    player.start_screenshot()
    assert player._screenshot_frame is frame and calls == ["activate"]


def test_close_order_screenshot_before_pencil_flush(player):
    """F14 — 창을 닫을 때 틀을 먼저 치우고 펜슬 저장 (펜슬 저장이 모달을 띄워도 틀에 가리지 않게)."""
    order = []
    player._screenshot_close = lambda immediate=False: order.append("screenshot_close")
    player._pencil_flush = lambda: order.append("pencil_flush")
    player.close()
    assert order[:2] == ["screenshot_close", "pencil_flush"]


# --- 기본 틀 = 보이는 영상 그림 ---

def _viewport_rect(player):
    vp = player.videoWidget.viewport()
    return QRect(vp.mapToGlobal(QPoint(0, 0)), vp.size()).getRect()


def _picture_edges(player):
    view = player.videoWidget
    r = view.viewportTransform().mapRect(view.video_item.sceneBoundingRect())
    o = view.viewport().mapToGlobal(QPoint(0, 0))
    return (o.x() + r.left(), o.y() + r.top(), o.x() + r.right(), o.y() + r.bottom())


def _open_with_margin(player, tmp_path, qapp):
    open_video(player, tmp_path)
    player.videoWidget.fit_to_window()
    qapp.processEvents()
    vx, vy, vw, vh = _viewport_rect(player)
    l, t, r, b = _picture_edges(player)
    assert (r - l < vw - 4) or (b - t < vh - 4)     # 여백이 실제로 있음(4:3 영상 대 넓은 뷰포트)
    return (vx, vy, vw, vh), (l, t, r, b)


def test_default_frame_fits_the_shown_picture(player, tmp_path, qapp):
    viewport, (l, t, r, b) = _open_with_margin(player, tmp_path, qapp)
    player.start_screenshot()
    frame = player._screenshot_frame
    x, y, w, h = frame.rect
    assert x >= viewport[0] and y >= viewport[1] and x + w <= viewport[0] + viewport[2] and y + h <= viewport[1] + viewport[3]
    assert w < viewport[2] or h < viewport[3]
    sx, sy, sw, sh = frame.spec.geometry                              # 틀은 화면 안으로도 잘림 — 그림과 화면의 겹침 기준
    l, t, r, b = max(l, sx), max(t, sy), min(r, sx + sw), min(b, sy + sh)
    assert l - 1e-3 <= x <= l + 1 and t - 1e-3 <= y <= t + 1          # 그림 가장자리에서 바깥 없음·1px 안쪽 이내
    assert r - 1 <= x + w <= r + 1e-3 and b - 1 <= y + h <= b + 1e-3
    assert (frame.spec, frame.rect) == sr.default_rect(player._screenshot_video_area(), player_screenshot.screen_specs())


def test_default_frame_is_the_viewport_without_a_video(player):
    player.start_screenshot()
    assert player._screenshot_frame.rect == sr.default_rect(_viewport_rect(player), player_screenshot.screen_specs())[1]


def test_default_frame_is_the_viewport_when_zoomed_past_it(player, tmp_path, qapp):
    _open_with_margin(player, tmp_path, qapp)
    view = player.videoWidget
    view.scale(3.0, 3.0)
    qapp.processEvents()
    l, t, r, b = _picture_edges(player)
    vx, vy, vw, vh = _viewport_rect(player)
    assert l < vx and t < vy and r > vx + vw and b > vy + vh
    player.start_screenshot()
    assert player._screenshot_frame.rect == sr.default_rect((vx, vy, vw, vh), player_screenshot.screen_specs())[1]


def test_r_key_returns_to_the_picture(player, tmp_path, qapp):
    _open_with_margin(player, tmp_path, qapp)
    player.start_screenshot()
    frame = player._screenshot_frame
    fitted = frame.rect
    assert fitted != _viewport_rect(player)     # 처음 자리가 뷰포트 전체가 아니라 그림
    resize_to(frame, 60, 50)
    assert frame.rect != fitted
    frame.request_reset()
    assert frame.rect == fitted


def test_default_frame_after_the_video_is_released(player, tmp_path, qapp):
    open_video(player, tmp_path)
    player._release_side('A')
    qapp.processEvents()
    player.start_screenshot()
    shown_area = player._screenshot_video_area()
    assert not player.videoWidget.video_item.pixmap().isNull()      # A를 놓아도 옛 그림이 영상 아이템에 남음 (이 Mac offscreen)
    vx, vy, vw, vh = _viewport_rect(player)
    l, t, r, b = _picture_edges(player)
    l, t, r, b = max(l, vx), max(t, vy), min(r, vx + vw), min(b, vy + vh)   # 그 그림 ∩ 뷰포트 — 제품 식을 쓰지 않고 따로 구함
    x, y, w, h = shown_area
    assert l - 1e-3 <= x <= l + 1 and t - 1e-3 <= y <= t + 1
    assert r - 1 <= x + w <= r + 1e-3 and b - 1 <= y + h <= b + 1e-3


# 영상 그림이 움직이거나 커지면 틀과 표시가 따라감 (FOLLOW_MS 타이머) --------------------------

def _relative(player, frame):
    """틀의 사각형이 보이는 영상 그림 안에서 차지하는 상대 자리 (왼쪽, 위, 폭, 높이 — 그림 크기에 대한 비율)."""
    left, top, right, bottom = player._screenshot_picture_edges()
    x, y, w, h = frame.rect
    pw, ph = right - left, bottom - top
    return ((x - left) / pw, (y - top) / ph, w / pw, h / ph)


def _settle(frame, before_rect, qapp):
    """타이머가 틀을 옮길 때까지 기다린 뒤 한 틱 더 (그림이 다 자리 잡은 뒤)."""
    assert wait_until(lambda: frame.rect != before_rect), "틀이 영상 그림을 따라가지 않음"
    QTest.qWait(player_screenshot.FOLLOW_MS * 4)
    qapp.processEvents()


def _near(a, b, tol):
    return all(abs(p - q) <= tol for p, q in zip(a, b))


def _open_framed_with_a_mark(player, tmp_path, qapp):
    _open_with_margin(player, tmp_path, qapp)
    player.start_screenshot()
    frame = player._screenshot_frame
    left, top, right, bottom = player._screenshot_picture_edges()     # 화면 가장자리에 눌리지 않게 그림 가운데에 작게 (눌리면 사상한 자리와 달라짐)
    move_frame_to(frame, int((left + right) / 2) - 50, int((top + bottom) / 2) - 40)
    frame.set_tool("rect")
    x, y = frame.rect[:2]
    drag(active_overlay(frame), frame.spec, (x + 20, y + 20), (x + 70, y + 60))
    assert len(frame.marks) == 1
    return frame


def test_moving_the_window_moves_the_frame_and_marks_with_the_picture(player, tmp_path, qapp):
    frame = _open_framed_with_a_mark(player, tmp_path, qapp)
    rect, marks, relative = frame.rect, frame.marks, _relative(player, frame)
    pos = player.pos()
    player.move(pos.x() + 40, pos.y() + 30)
    QTest.qWait(5)
    dx, dy = player.pos().x() - pos.x(), player.pos().y() - pos.y()
    _settle(frame, rect, qapp)
    assert player.pos() != pos, "offscreen이 창 옮기기를 반영하지 않음"
    assert frame.rect == (rect[0] + dx, rect[1] + dy, rect[2], rect[3])
    assert frame.marks[0].points == tuple((px + dx, py + dy) for px, py in marks[0].points)
    assert _near(_relative(player, frame), relative, 0.01)


def test_resizing_the_window_scales_the_frame_with_the_picture(player, tmp_path, qapp):
    frame = _open_framed_with_a_mark(player, tmp_path, qapp)
    rect, relative = frame.rect, _relative(player, frame)
    player.resize(1200, 800)
    _settle(frame, rect, qapp)
    assert frame.rect[2] > rect[2]
    assert _near(_relative(player, frame), relative, 0.02)


def test_zooming_the_video_scales_the_frame_and_marks_with_the_picture(player, tmp_path, qapp):
    frame = _open_framed_with_a_mark(player, tmp_path, qapp)
    rect, marks, relative = frame.rect, frame.marks, _relative(player, frame)
    view = player.videoWidget
    for _ in range(3):
        view.zoom_in(view.viewport().rect().center())
    _settle(frame, rect, qapp)
    assert frame.rect[2] > rect[2]
    assert frame.marks[0].width == marks[0].width
    assert _near(_relative(player, frame), relative, 0.03)


def test_a_frame_dragged_off_the_video_stays_when_the_window_moves(player, tmp_path, qapp, two_screens):
    _open_with_margin(player, tmp_path, qapp)
    player.start_screenshot()
    frame = player._screenshot_frame
    move_frame_to(frame, two_screens.b.geometry[0] + 700, 50)      # 플레이어 창(1000 폭)이 닿지 않는 곳
    assert frame.spec == two_screens.b
    before, pos = (frame.spec, frame.rect), player.pos()
    player.move(pos.x() + 40, pos.y() + 30)
    QTest.qWait(player_screenshot.FOLLOW_MS * 5)
    assert player.pos() != pos
    assert (frame.spec, frame.rect) == before
    assert not frame.following


def test_the_follow_timer_runs_only_while_the_frame_is_open(player):
    assert not player._screenshot_follow_timer.isActive()
    player.start_screenshot()
    assert player._screenshot_follow_timer.isActive()
    player._screenshot_close()
    assert not player._screenshot_follow_timer.isActive()


def test_a_follow_tick_failure_is_reported_once_and_stops_the_timer(player, monkeypatch):
    player.start_screenshot()
    reports = []
    monkeypatch.setattr(player_screenshot.error_window, "report_from_handler", lambda prefix, context: reports.append(context))

    def boom():
        raise RuntimeError("시험용 실패")

    monkeypatch.setattr(player, "_screenshot_follow_now", boom)
    assert wait_until(lambda: reports)
    QTest.qWait(player_screenshot.FOLLOW_MS * 4)
    assert len(reports) == 1 and not player._screenshot_follow_timer.isActive()
    assert player.isVisible()


# 틀은 맨 위 표지 없이(높이는 Qt) — Mac은 영상 위의 틀을 플레이어 창에 붙이고, 창 이벤트에서 바로 따라감 (설계 §7.7) ---

@pytest.fixture
def mac_layer(monkeypatch):
    """틀이 Mac(cocoa) 층을 쓰는 것으로 — 층 함수는 기록 대역(offscreen에는 NSWindow가 없음)."""
    from tests.test_screenshot_frame import LayerRecorder
    rec = LayerRecorder()
    patch_frame_global(monkeypatch, "uses_mac_window_layer", lambda: True)
    patch_frame_global(monkeypatch, "mac_window_layer", rec)
    return rec


def _attaches(rec):
    return [c for c in rec.calls if c[0] in ("attach", "detach")]


def _open_over_video(player, tmp_path, qapp):
    _open_with_margin(player, tmp_path, qapp)
    player.start_screenshot()
    return player._screenshot_frame


def test_a_frame_opened_over_the_video_is_attached_to_the_player(player, tmp_path, qapp, mac_layer):
    """틀이 든 화면의 창 하나만 붙임(설계 §7.7 바로잡음 ①) — 화면은 진짜 window_screen(offscreen은 화면 하나라 같은 화면)."""
    frame = _open_over_video(player, tmp_path, qapp)
    assert frame.attached and frame.attached_overlay is active_overlay(frame)
    assert mac_layer.calls == [("attach", player, active_overlay(frame))]      # 높이는 건드리지 않음 — Qt가 정함


def test_a_frame_dragged_off_the_video_detaches_in_one_tick_and_reattaches_when_back(player, tmp_path, qapp, two_screens,
                                                                                    mac_layer):
    frame = _open_over_video(player, tmp_path, qapp)
    home = frame.rect
    a_overlay = active_overlay(frame)
    move_frame_to(frame, two_screens.b.geometry[0] + 700, 50)      # 다른 모니터 — 플레이어 창이 닿지 않는 곳
    assert wait_until(lambda: not frame.attached)                  # 그림이 그대로여도 틱마다 다시 정함
    assert not frame.following
    assert _attaches(mac_layer)[-1:] == [("detach", player, a_overlay)]     # 붙어 있던 A 창만 — B 창은 붙인 적 없음
    move_frame_to(frame, home[0], home[1])
    assert wait_until(lambda: frame.attached)
    assert _attaches(mac_layer)[-1:] == [("attach", player, a_overlay)]
    assert all(c[2] is a_overlay for c in _attaches(mac_layer))


def test_the_follow_tick_detaches_when_the_player_goes_to_another_screen(player, tmp_path, qapp, mac_layer, monkeypatch):
    """붙이려는 값이 그대로(True)여도 틱마다 붙일 창을 다시 정함 — 플레이어 창이 다른 디스플레이로 가면 뗌, 돌아오면 다시 붙임 (설계 §7.7 바로잡음 ①)."""
    frame = _open_over_video(player, tmp_path, qapp)
    a_overlay = active_overlay(frame)
    where = {"player": "A"}
    real = screenshot_frame.window_screen
    other = FakeScreen(sr.ScreenSpec("B", (100000, 0, 1000, 700), 2.0))          # 틀의 어느 화면도 아닌 디스플레이
    patch_frame_global(monkeypatch, "window_screen", lambda w: other if w is player and where["player"] == "B" else real(w))
    where["player"] = "B"
    assert wait_until(lambda: frame.attached_overlay is None)
    assert frame.attached and _attaches(mac_layer)[-1:] == [("detach", player, a_overlay)]
    where["player"] = "A"
    assert wait_until(lambda: frame.attached_overlay is a_overlay)
    assert _attaches(mac_layer)[-1:] == [("attach", player, a_overlay)]


def test_the_same_attachment_is_not_sent_again_on_every_tick(player, tmp_path, qapp, mac_layer):
    _open_over_video(player, tmp_path, qapp)
    calls = len(mac_layer.calls)
    QTest.qWait(player_screenshot.FOLLOW_MS * 5)
    assert len(mac_layer.calls) == calls


def test_moving_the_player_follows_at_once_without_waiting_for_the_timer(player, tmp_path, qapp):
    frame = _open_framed_with_a_mark(player, tmp_path, qapp)
    player._screenshot_follow_timer.stop()                         # 그물(30ms 틱) 없이 — 창 이벤트만으로
    rect, pos = frame.rect, player.pos()
    player.move(pos.x() + 40, pos.y() + 30)
    qapp.processEvents()
    dx, dy = player.pos().x() - pos.x(), player.pos().y() - pos.y()
    assert (dx, dy) != (0, 0), "offscreen이 창 옮기기를 반영하지 않음"
    assert frame.rect == (rect[0] + dx, rect[1] + dy, rect[2], rect[3])
    assert not player._screenshot_follow_timer.isActive()


def test_a_picture_move_during_a_capture_is_followed_once_the_capture_ends(player, tmp_path, qapp):
    """찍는 동안(틀이 바쁨 — 바쁜 틀의 follow_picture는 아무것도 안 함) 그림이 움직이면 따라가기는 지난 값을 바꾸지 않고 기다림 — 찍기가
    끝나 틀이 다시 보이면 그 움직임을 따라감(지난 값을 먼저 바꾸면 그 움직임을 잃음)."""
    frame = _open_framed_with_a_mark(player, tmp_path, qapp)
    player._screenshot_grab = fake_grab([], player)
    player._screenshot_follow_timer.stop()                         # 그물 없이 — 창 이벤트와 직접 부름만
    rect, marks, last, pos = frame.rect, frame.marks, player._screenshot_follow_last, player.pos()
    frame.request_copy()
    player._screenshot_timer.stop()                                # 찍기를 붙잡아 둠 — 틀은 바쁜 채
    assert frame.is_busy
    player.move(pos.x() + 40, pos.y() + 30)
    qapp.processEvents()
    player._screenshot_follow_check()
    dx, dy = player.pos().x() - pos.x(), player.pos().y() - pos.y()
    assert (dx, dy) != (0, 0), "offscreen이 창 옮기기를 반영하지 않음"
    assert player._screenshot_follow_last == last and frame.rect == rect
    player._screenshot_timer.start(0)
    assert wait_until(lambda: player._screenshot_pending is None and not frame.is_busy)
    player._screenshot_follow_check()
    assert frame.rect == (rect[0] + dx, rect[1] + dy, rect[2], rect[3])
    assert frame.marks[0].points == tuple((px + dx, py + dy) for px, py in marks[0].points)


def test_a_visible_area_change_alone_does_not_call_follow_picture(player, tmp_path, qapp, monkeypatch):
    """그림 가장자리는 그대로이고 보이는 영역만 바뀌면 follow_picture를 부르지 않음(같은 사상이어도 부르면 떠 있는 문구 메뉴를 닫고
    그리던 획을 끝냄) — 지난 값은 갱신. 가장자리가 바뀌면 따라감."""
    frame = _open_framed_with_a_mark(player, tmp_path, qapp)
    player._screenshot_follow_timer.stop()
    edges, area = player._screenshot_follow_now()
    player._screenshot_follow_last = (edges, area)
    calls = []
    monkeypatch.setattr(frame, "follow_picture", lambda old, new: calls.append((old, new)))
    x, y, w, h = area
    smaller = (x + 1, y + 1, w - 2, h - 2)
    monkeypatch.setattr(player, "_screenshot_follow_now", lambda: (edges, smaller))
    player._screenshot_follow_check()
    assert calls == [] and player._screenshot_follow_last == (edges, smaller)
    moved = tuple(e + 10 for e in edges)
    monkeypatch.setattr(player, "_screenshot_follow_now", lambda: (moved, smaller))
    player._screenshot_follow_check()
    assert calls == [(edges, moved)] and player._screenshot_follow_last == (moved, smaller)


def test_window_and_viewport_events_call_the_follow_check_and_window_events_restart_settle(player, monkeypatch, qapp):
    from PyQt5.QtCore import QSize
    from PyQt5.QtGui import QResizeEvent
    player.start_screenshot()
    checks = []
    monkeypatch.setattr(player, "_screenshot_follow_check", lambda: checks.append("check"))
    settle = player._screenshot_settle_timer
    assert settle.isSingleShot() and settle.interval() == player_screenshot.SETTLE_MS == 200
    viewport = player.videoWidget.viewport()
    QApplication.sendEvent(viewport, QResizeEvent(viewport.size(), QSize(10, 10)))
    assert checks == ["check"] and not settle.isActive()           # 뷰포트 크기 — 바로 따라감만
    watch = player._screenshot_watch
    for kind in (QEvent.Move, QEvent.Resize, QEvent.WindowStateChange):
        settle.stop()
        assert watch.eventFilter(player, QEvent(kind)) is False     # 이벤트는 늘 그대로 보냄
        assert settle.isActive(), kind
    assert checks == ["check"] * 4


def test_settle_puts_a_moved_overlay_back_200ms_after_the_last_window_event(player, tmp_path, qapp):
    frame = _open_over_video(player, tmp_path, qapp)
    overlay = active_overlay(frame)
    rect, target = frame.rect, frame.spec.geometry
    overlay.setGeometry(QRect(*target).translated(30, 20))         # 붙인 창을 창 서버가 옮긴 것처럼
    qapp.processEvents()
    watch, settle = player._screenshot_watch, player._screenshot_settle_timer
    watch.eventFilter(player, QEvent(QEvent.Move))
    assert settle.isActive() and settle.interval() == player_screenshot.SETTLE_MS
    time.sleep(0.06)        # 이벤트를 돌리지 않고 시간만 — 타이머는 이벤트 루프에서만 터지므로 느린 기계에서도 그사이 settle이 돌지 않음
    before = settle.remainingTime()
    watch.eventFilter(player, QEvent(QEvent.Move))                  # 다시 — 마지막 이벤트에서 새로 셈
    assert settle.isActive() and settle.remainingTime() > before
    assert overlay.geometry().getRect() != tuple(target)
    assert wait_until(lambda: overlay.geometry().getRect() == tuple(target), timeout=1.0)
    assert frame.rect == rect


def test_activating_the_player_leaves_the_frame_alone(player, tmp_path, qapp, two_screens, mac_layer, monkeypatch):
    """플레이어 창이 활성이 돼도 이 믹스인은 틀에 아무것도 안 함(따라가기·settle·층 함수·올리기 없음) — 떨어진 틀의 높이는 Qt에 맡기고
    (Task 7 리뷰 Important 1 판정: 예전의 '활성 때 떨어진 틀 올리기'는 뺌; Windows는 소유한 창이 늘 주인 위), 붙인 틀의 높이는 틀이
    앱 활성 신호에서 맞춤(screenshot_frame_watch._on_app_state — 설계 §7.7 바로잡음 ③)."""
    frame = _open_over_video(player, tmp_path, qapp)
    move_frame_to(frame, two_screens.b.geometry[0] + 700, 50)
    assert wait_until(lambda: not frame.attached)
    player._screenshot_follow_timer.stop()
    settle = player._screenshot_settle_timer
    settle.stop()
    raised = []
    for o in frame.overlays:
        monkeypatch.setattr(o, "raise_", (lambda w: lambda: raised.append(w))(o))
    checks = []
    monkeypatch.setattr(player, "_screenshot_follow_check", lambda: checks.append("check"))
    calls = list(mac_layer.calls)
    for platform in ("darwin", "win32"):
        monkeypatch.setattr(player_screenshot, "sys", platform_sys(platform))
        assert player._screenshot_watch.eventFilter(player, QEvent(QEvent.WindowActivate)) is False
        QApplication.sendEvent(player, QEvent(QEvent.WindowActivate))
        qapp.processEvents()
    assert raised == [] and checks == [] and mac_layer.calls == calls and not settle.isActive()
    assert not hasattr(frame, "raise_overlays")


def test_a_layer_failure_shows_one_window_and_the_frame_keeps_following(player, tmp_path, qapp, mac_layer, monkeypatch):
    from yesoncheck import error_window
    reports = []
    monkeypatch.setattr(error_window, "report_from_handler", lambda prefix, context: reports.append(context))
    mac_layer.fail.add("attach")
    frame = _open_framed_with_a_mark(player, tmp_path, qapp)      # 화면 가장자리에 눌리지 않게 작게 — 따라가기가 보이도록
    calls = len(mac_layer.calls)
    QTest.qWait(player_screenshot.FOLLOW_MS * 4)
    assert len(reports) == 1 and len(mac_layer.calls) == calls and not frame.attached
    rect, pos = frame.rect, player.pos()
    player.move(pos.x() + 40, pos.y() + 30)
    assert wait_until(lambda: frame.rect != rect)                   # 따라가기는 그대로
    assert len(reports) == 1 and frame.is_open and player._screenshot_frame is frame


def test_an_event_follow_failure_is_reported_once(player, monkeypatch, qapp):
    player.start_screenshot()
    reports = []
    monkeypatch.setattr(player_screenshot.error_window, "report_from_handler", lambda prefix, context: reports.append(context))
    player._screenshot_follow_timer.stop()

    def boom():
        raise RuntimeError("시험용 실패")

    monkeypatch.setattr(player, "_screenshot_follow_now", boom)
    for step in range(3):
        pos = player.pos()
        player.move(pos.x() + 10, pos.y() + 10)
        qapp.processEvents()
    QTest.qWait(player_screenshot.FOLLOW_MS * 3)
    assert len(reports) == 1 and not player._screenshot_follow_timer.isActive()
    assert player._screenshot_frame is not None and player.isVisible()


def test_the_window_watch_lives_only_while_the_frame_is_open(player, monkeypatch, qapp):
    assert player._screenshot_watch is None
    player.start_screenshot()
    assert player._screenshot_watch is not None
    player._screenshot_close()
    assert player._screenshot_watch is None and not player._screenshot_settle_timer.isActive()
    checks = []
    monkeypatch.setattr(player, "_screenshot_follow_check", lambda: checks.append("check"))
    pos = player.pos()
    player.move(pos.x() + 10, pos.y() + 10)
    qapp.processEvents()
    assert checks == []
