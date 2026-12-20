"""스크린샷 틀 그릇(Windows 창 안) — 토글과 고르는 길, 창 안 그릇 위젯 WindowHost(가짜 틀 StubFrame과 함께 — 진짜 틀에 잇는 것은 Task 4).

화면은 offscreen — 마우스·키·휠은 QApplication.sendEvent로 위젯에 직접 보냄.
"""

import os
import re
import subprocess
import sys
import time

import pytest
from PyQt5 import sip
from PyQt5.QtCore import QEvent, QObject, QPoint, QPointF, Qt
from PyQt5.QtGui import QContextMenuEvent, QKeyEvent, QMouseEvent, QRegion, QWheelEvent
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QDialog, QLabel, QMainWindow, QWidget

from tests.shot_slot_errors import slot_errors  # noqa: F401 (autouse 픽스처 — Qt 슬롯에서 빠져나간 예외를 실패로)
from yesoncheck import app as app_module
from yesoncheck import screenshot_holder_input
from yesoncheck import screenshot_rules as sr
from yesoncheck import screenshot_window_host


def test_shot_host_mode_values():
    m = screenshot_window_host.shot_host_mode
    assert m({}) == "auto" and m({"YESONCHECK_SHOT_HOST": ""}) == "auto"
    assert m({"YESONCHECK_SHOT_HOST": "OVERLAY"}) == "overlay" and m({"YESONCHECK_SHOT_HOST": "auto"}) == "auto"
    with pytest.raises(ValueError, match=re.escape("YESONCHECK_SHOT_HOST는 auto 또는 overlay여야 합니다: 'fast'")):
        m({"YESONCHECK_SHOT_HOST": "fast"})


@pytest.mark.parametrize("platform, qpa, want", [
    ("win32", "windows", True), ("win32", "offscreen", False), ("darwin", "cocoa", False),
    ("darwin", "windows", False), ("linux", "xcb", False)])
def test_uses_window_host_only_on_real_windows(platform, qpa, want):
    assert screenshot_window_host.uses_window_host(platform, qpa) is want


def test_uses_window_host_is_off_in_tests(qapp):
    assert screenshot_window_host.uses_window_host() is False      # offscreen — 새 길은 시험이 직접 켬


def test_tests_start_without_the_shot_host_env():
    assert "YESONCHECK_SHOT_HOST" not in os.environ


def test_launch_rejects_bad_shot_host_mode(qapp, monkeypatch):
    """test_gl_video_item::test_launch_rejects_bad_video_item_mode와 같은 모양 — 창을 만들기 전에 ValueError."""
    def no_window(**kwargs):
        raise AssertionError("나쁜 모드인데 창을 만들었습니다")

    monkeypatch.setattr(app_module, "VideoPlayer", no_window)
    monkeypatch.setenv("YESONCHECK_SHOT_HOST", "fast")
    with pytest.raises(ValueError, match=re.escape(repr("fast"))):
        app_module.launch(["yesoncheck"])


# 창 안 그릇 위젯 WindowHost ---------------------------------------------------------------

R = (150, 130, 100, 80)     # 틀(전역) — 창 (100, 80) 400×300 안


class StubFrame:
    """가짜 틀 — WindowHost가 부르는 틀의 함수마다 calls에 (이름, …)를 적음."""

    def __init__(self):
        self.calls = []
        self.fail = False                   # 참이면 _press가 RuntimeError
        self.host = None                    # 준비물 host가 넣음 — 불린 때의 host.pressed를 읽으려고
        self.pressed_at_press = None        # _press·_double_click이 불린 때의 host.pressed
        self.pressed_at_release = None      # _release가 불린 때의 host.pressed

    def _press(self, source, point, button):
        self.pressed_at_press = self.host.pressed
        self.calls.append(("press", source, point, button))
        if self.fail:
            raise RuntimeError("가짜 틀이 일부러 낸 오류")

    def _move(self, point):
        self.calls.append(("move", point))

    def _hover(self, point):
        self.calls.append(("hover", point))

    def _release(self, point, button):
        self.pressed_at_release = self.host.pressed
        self.calls.append(("release", point, button))

    def _double_click(self, source, point, button):
        self.pressed_at_press = self.host.pressed
        self.calls.append(("double", source, point, button))

    def _pointer_left(self):
        self.calls.append(("left",))

    def _key(self, event):
        self.calls.append(("key", event.key()))

    def _paint_frame(self, painter, origin, area):
        self.calls.append(("paint", origin, area))
        return (0, 0, 1, 1)

    def _handler_failed(self, context):
        self.calls.append(("failed", context))


def wait_until(condition, timeout=3.0):
    end = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > end:
            return False
        QTest.qWait(10)
    return True


def mouse(widget, kind, local, button=Qt.LeftButton):
    """tests/test_screenshot_capture.py의 mouse와 같은 모양."""
    buttons = Qt.NoButton if kind == QEvent.MouseButtonRelease else button
    QApplication.sendEvent(widget, QMouseEvent(kind, QPoint(*local), button, buttons, Qt.NoModifier))


def send_key(widget, key, text="", repeat=False):
    """tests/test_screenshot_player.py의 send_key와 같은 모양."""
    event = QKeyEvent(QEvent.KeyPress, key, Qt.NoModifier, text, repeat)
    event.ignore()
    QApplication.sendEvent(widget, event)
    return event


@pytest.fixture
def window(qapp):
    """보이는 활성 창 — 자리 (100, 80), 크기 400×300."""
    w = QMainWindow()
    w.setGeometry(100, 80, 400, 300)
    w.show()
    w.activateWindow()
    assert wait_until(w.isActiveWindow)
    yield w
    sip.delete(w)


@pytest.fixture
def stub():
    return StubFrame()


@pytest.fixture
def host(stub, window):
    h = screenshot_window_host.WindowHost(stub, window)
    stub.host = h
    return h


def test_host_is_a_plain_child_of_the_window(host, window):
    host.fit(R)
    host.show()
    assert host.parentWidget() is window and not host.isWindow()
    assert host.windowHandle() is None and not host.testAttribute(Qt.WA_NativeWindow)      # 네이티브 창이 아님 (PyQt5에는 internalWinId가 없음)
    assert host.focusPolicy() == Qt.ClickFocus and not host.acceptDrops() and host.objectName() == "screenshotWindowHost"
    assert not host.testAttribute(Qt.WA_StyledBackground) and not host.autoFillBackground()


def test_host_constants():
    assert screenshot_window_host.FAR_MASK == (-10, -10, 1, 1)
    assert screenshot_window_host.OBJECT_NAME == "screenshotWindowHost"


def test_host_is_created_hidden_even_when_the_window_is_shown_later(qapp):
    """아직 안 보이는 창의 자식은 창이 보일 때 함께 보임(Qt) — 그릇은 스스로 숨겨 두어 fit·show를 부를 때까지 안 보임."""
    w = QMainWindow()
    try:
        h = screenshot_window_host.WindowHost(StubFrame(), w)
        assert h.isHidden()
        w.show()
        assert w.isVisible() and not h.isVisible()
    finally:
        sip.delete(w)


def test_fit_sets_geometry_and_mask(host, window):
    o = window.mapToGlobal(QPoint(0, 0))
    bx, by, bw, bh = sr.catch_bounds(R)
    assert host.fit(R) is True
    assert host.geometry().getRect() == (bx - o.x(), by - o.y(), bw, bh)
    want = QRegion()
    for x, y, w, h in sr.catch_rects(R):
        want = want.united(QRegion(x - bx, y - by, w, h))
    assert host.mask() == want
    assert host.fit(R) is False


def test_fit_clips_geometry_and_mask_to_the_window(host, window):
    o = window.mapToGlobal(QPoint(0, 0))
    edge = (o.x() + 300, o.y() + 100, 100, 80)                      # 틀 오른쪽 = 창 안쪽 오른쪽 끝 (창 폭 400)
    assert host.fit(edge) is True
    bx, by, bw, bh = sr.host_bounds(edge, (o.x(), o.y(), window.width(), window.height()))
    assert host.geometry().getRect() == (bx - o.x(), by - o.y(), bw, bh) == (294, 94, 106, 93)
    assert host.geometry().right() == window.width() - 1            # 위젯은 창 안쪽 끝에서 끝남
    want = QRegion()
    for x, y, w, h in sr.catch_rects(edge):
        want = want.united(QRegion(x - bx, y - by, w, h))
    assert host.mask() == want.intersected(QRegion(0, 0, bw, bh))
    assert host.mask().boundingRect().right() == bw - 1             # 창 밖 몫은 없음
    host.show()
    assert window.childAt(396, 183) is host                         # 오른쪽 아래 손잡이의 안쪽 몫 (틀 아래 3px — 틀 사각형 밖)


def test_fit_follows_a_moved_frame_and_stays_put_when_only_the_window_moves(host, window):
    """틀이 창 안에서 옮겨지면 다시 맞추고, 창과 틀이 함께 옮겨지면(창 안 자리가 그대로) 아무것도 안 함."""
    assert host.fit(R) is True
    moved = (R[0] + 30, R[1] + 20, R[2], R[3])
    assert host.fit(moved) is True
    assert (host.geometry().x(), host.geometry().y()) == (44 + 30, 44 + 20)
    window.move(window.x() + 50, window.y() + 10)
    o = window.mapToGlobal(QPoint(0, 0))
    assert (o.x(), o.y()) == (150, 90)
    assert host.fit((moved[0] + 50, moved[1] + 10, moved[2], moved[3])) is False


def test_fit_raises_when_the_frame_does_not_meet_the_window(host, window):
    """틀이 창 안쪽과 안 만나면 host_bounds의 ValueError가 그대로 — 자리·마스크는 건드리지 않음(조용한 폴백 없음)."""
    host.fit(R)
    place, mask = host.geometry(), host.mask()
    with pytest.raises(ValueError, match="잡는 자리가 창 안쪽과 겹치지 않습니다"):
        host.fit((2000, 2000, 100, 80))
    assert host.geometry() == place and host.mask() == mask and not host.is_empty
    assert host.fit(R) is False


def test_child_at_follows_the_mask(host, window):
    host.fit(R)
    host.show()
    gx, gy = host.geometry().x(), host.geometry().y()
    assert window.childAt(gx + 56, gy + 46) is host          # 틀 안쪽
    assert window.childAt(gx + 0, gy + 30) is not host        # 바깥 사각형 안이지만 잡는 칸 밖
    host.empty()
    assert host.is_empty and host.mask() == QRegion(-10, -10, 1, 1)
    assert window.childAt(gx + 56, gy + 46) is not host
    assert host.fit(R) is True and window.childAt(gx + 56, gy + 46) is host


class Below(QWidget):
    """그릇 밑의 위젯(영상 자리) — 받은 마우스 이벤트를 적음."""

    def __init__(self, parent):
        super().__init__(parent)
        self.seen = []

    def mousePressEvent(self, event):
        self.seen.append(("press", event.x(), event.y()))

    def mouseMoveEvent(self, event):
        self.seen.append(("move", event.x(), event.y()))

    def mouseReleaseEvent(self, event):
        self.seen.append(("release", event.x(), event.y()))


def test_real_clicks_follow_the_mask_and_an_emptied_host_keeps_its_press_until_release(host, stub, window):
    """Qt가 받을 위젯을 고르는 길(창에 보낸 마우스 — QTest)로: 잡는 칸 밖의 클릭은 밑의 위젯으로, 누른 채 비우면 움직임·놓음은 놓을 때까지
    그릇이 받고 그 뒤 클릭은 밑으로."""
    below = Below(window)
    below.setGeometry(0, 0, window.width(), window.height())
    below.show()
    host.fit(R)
    host.show()
    host.raise_stack([])
    handle = window.windowHandle()
    gx, gy = host.geometry().x(), host.geometry().y()
    inside, gap = QPoint(gx + 56, gy + 46), QPoint(gx + 0, gy + 30)

    def mouse_calls():
        return [call for call in stub.calls if call[0] in ("press", "move", "hover", "release", "double")]

    QTest.mouseClick(handle, Qt.LeftButton, Qt.NoModifier, gap)                 # 바깥 사각형 안이지만 잡는 칸 밖
    assert mouse_calls() == [] and below.seen == [("press", gap.x(), gap.y()), ("release", gap.x(), gap.y())]
    below.seen.clear()
    ox, oy = host.origin()
    QTest.mousePress(handle, Qt.LeftButton, Qt.NoModifier, inside)
    assert mouse_calls() == [("press", host, (ox + 56, oy + 46), Qt.LeftButton)] and host.pressed
    host.empty()
    QTest.mouseMove(handle, inside + QPoint(5, 0))
    assert mouse_calls()[-1] == ("move", (ox + 61, oy + 46))
    QTest.mouseRelease(handle, Qt.LeftButton, Qt.NoModifier, inside + QPoint(5, 0))
    assert mouse_calls()[-1] == ("release", (ox + 61, oy + 46), Qt.LeftButton) and not host.pressed and below.seen == []
    count = len(mouse_calls())
    QTest.mouseClick(handle, Qt.LeftButton, Qt.NoModifier, inside)              # 놓은 뒤 — 비운 그릇은 받지 않음
    assert len(mouse_calls()) == count
    assert below.seen == [("press", inside.x(), inside.y()), ("release", inside.x(), inside.y())]


def test_is_empty_only_between_empty_and_the_next_fit(host):
    assert not host.is_empty
    host.fit(R)
    assert not host.is_empty
    host.empty()
    assert host.is_empty
    assert host.fit(R) is True and not host.is_empty        # 비운 뒤에는 같은 틀이어도 다시 적용
    assert host.fit(R) is False


def test_mouse_events_reach_the_frame_with_global_points(host, stub):
    host.fit(R)
    host.show()
    ox, oy = host.origin()
    mouse(host, QEvent.MouseButtonPress, (10, 12))
    assert stub.calls[-1] == ("press", host, (ox + 10, oy + 12), Qt.LeftButton) and host.pressed
    mouse(host, QEvent.MouseMove, (20, 12), Qt.LeftButton)
    assert stub.calls[-1] == ("move", (ox + 20, oy + 12))
    mouse(host, QEvent.MouseButtonRelease, (20, 12))
    assert stub.calls[-1][:2] == ("release", (ox + 20, oy + 12)) and stub.pressed_at_release is False and not host.pressed
    mouse(host, QEvent.MouseButtonDblClick, (20, 12))
    assert stub.calls[-1] == ("double", host, (ox + 20, oy + 12), Qt.LeftButton)


def test_origin_is_the_global_place_of_the_widget_corner(host, window):
    host.fit(R)
    assert host.origin() == (R[0] - sr.HANDLE_HIT, R[1] - sr.HANDLE_HIT) == (144, 124)


def test_pressed_tracks_only_the_left_button_and_forget_press_clears_it(host, stub):
    host.fit(R)
    host.show()
    assert not host.pressed
    mouse(host, QEvent.MouseButtonPress, (10, 12), Qt.RightButton)
    assert stub.calls[-1][0] == "press" and not host.pressed
    mouse(host, QEvent.MouseButtonPress, (10, 12))
    assert host.pressed and stub.pressed_at_press is False        # 틀의 _press가 돌아온 뒤에 켬 (계획의 결정 9)
    mouse(host, QEvent.MouseButtonRelease, (10, 12), Qt.RightButton)
    assert stub.calls[-1][0] == "release" and host.pressed        # 오른쪽 놓음은 왼쪽 누름을 끄지 않음
    host.forget_press()
    assert not host.pressed
    mouse(host, QEvent.MouseButtonDblClick, (10, 12))
    assert host.pressed and stub.pressed_at_press is False        # 두 번 누름의 둘째 누름도 누름


def test_hover_only_with_tracking_and_no_left_button(host, stub):
    host.fit(R)
    host.show()
    host.setMouseTracking(True)
    mouse(host, QEvent.MouseMove, (30, 30), Qt.NoButton)
    assert stub.calls[-1][0] == "hover"
    mouse(host, QEvent.MouseMove, (31, 30), Qt.LeftButton)
    assert stub.calls[-1][0] == "move"


def test_keys_are_accepted_and_forwarded(host, stub, window, qapp):
    host.fit(R)
    host.show()
    host.setFocus()
    qapp.processEvents()
    for key, text in ((Qt.Key_Space, " "), (Qt.Key_Left, ""), (Qt.Key_E, "e")):
        assert send_key(host, key, text).isAccepted()
    QTest.keyClick(host, Qt.Key_Tab)
    assert QApplication.focusWidget() is host and ("key", Qt.Key_Tab) in stub.calls
    override = QKeyEvent(QEvent.ShortcutOverride, Qt.Key_F5, Qt.NoModifier)
    QApplication.sendEvent(host, override)
    assert override.isAccepted()


def test_tab_stays_on_the_host_when_the_window_has_another_focusable_widget(host, stub, window, qapp):
    """Tab·Shift+Tab이 포커스를 플레이어의 다른 칸으로 넘기지 않고 보통 키 누름으로 틀에 옴 — 넘겨받을 위젯이 창에 있을 때도
    (위 시험의 창에는 포커스를 받을 다른 위젯이 없어 Qt 기본 동작으로도 포커스가 남음)."""
    other = QWidget(window)
    other.setFocusPolicy(Qt.StrongFocus)
    other.show()
    host.fit(R)
    host.show()
    host.setFocus()
    qapp.processEvents()
    assert QApplication.focusWidget() is host
    QTest.keyClick(host, Qt.Key_Tab)
    assert QApplication.focusWidget() is host and stub.calls[-1] == ("key", Qt.Key_Tab)
    QTest.keyClick(host, Qt.Key_Backtab, Qt.ShiftModifier)
    assert QApplication.focusWidget() is host and stub.calls[-1] == ("key", Qt.Key_Backtab)


def test_wheel_and_context_menu_are_swallowed(host, window, monkeypatch):
    seen = []
    monkeypatch.setattr(window, "wheelEvent", lambda e: seen.append("wheel"))
    monkeypatch.setattr(window, "contextMenuEvent", lambda e: seen.append("menu"))
    host.fit(R)
    host.show()
    wheel = QWheelEvent(QPointF(20, 20), QPointF(host.mapToGlobal(QPoint(20, 20))), QPoint(), QPoint(0, 120),
                        Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
    QApplication.sendEvent(host, wheel)
    menu = QContextMenuEvent(QContextMenuEvent.Mouse, QPoint(20, 20))
    QApplication.sendEvent(host, menu)
    assert wheel.isAccepted() and menu.isAccepted() and seen == []


def test_paint_hands_the_global_origin(host, stub):
    host.fit(R)
    host.show()
    host.repaint()
    name, origin, area = next(c for c in reversed(stub.calls) if c[0] == "paint")
    assert origin == host.origin() and area == (*host.origin(), host.width(), host.height())


def test_paint_failure_goes_to_the_frame(host, stub, monkeypatch):
    def bad_paint(painter, origin, area):
        raise RuntimeError("가짜 틀이 일부러 낸 오류")

    monkeypatch.setattr(stub, "_paint_frame", bad_paint)
    host.fit(R)
    host.show()
    host.repaint()
    assert ("failed", "틀의 그리기를 처리하다가 오류가 났습니다") in stub.calls        # 틀 창과 같은 글


def test_handler_failure_goes_to_the_frame(host, stub):
    stub.fail = True
    host.fit(R)
    host.show()
    mouse(host, QEvent.MouseButtonPress, (10, 12))
    assert stub.calls[-1][0] == "failed"


def test_stack_raise_and_check(host, window):
    bar, note = QWidget(window), QLabel(window)
    host.fit(R)
    host.show()
    host.raise_stack([bar, note])
    assert host.stack_ok([bar, note])
    QWidget(window).show()                           # 다른 코드가 나중에 만든·올린 자식
    assert not host.stack_ok([bar, note])
    host.raise_stack([bar, note])
    assert host.stack_ok([bar, note])


def test_stack_check_wants_the_exact_order_and_skips_child_windows(host, window):
    bar, note = QWidget(window), QLabel(window)
    host.raise_stack([bar, note])
    assert not host.stack_ok([note, bar]) and not host.stack_ok([bar]) and not host.stack_ok([])
    QWidget(window, Qt.Tool)                         # 창인 자식(따로 된 틀 창·대화 상자)은 쌓임에 들지 않음
    assert host.stack_ok([bar, note])
    host.raise_stack([])
    assert host.stack_ok([]) and not host.stack_ok([bar, note])


def test_host_takes_its_input_handlers_from_the_shared_mixin():
    handlers = {"event", "mousePressEvent", "mouseMoveEvent", "mouseReleaseEvent", "leaveEvent", "mouseDoubleClickEvent", "keyPressEvent"}
    assert issubclass(screenshot_window_host.WindowHost, screenshot_holder_input.HolderInput)
    assert not handlers & set(vars(screenshot_window_host.WindowHost))   # 되풀이 없음 (사전 검사 6)


def test_host_module_does_not_import_the_frame_module():
    code = "import sys, yesoncheck.screenshot_window_host; assert 'yesoncheck.screenshot_frame' not in sys.modules"
    subprocess.run([sys.executable, "-c", code], check=True)


def test_hide_with_moves_focus_to_window_and_repaints(host, window, monkeypatch, qapp):
    bar = QWidget(window)
    bar.setGeometry(10, 10, 50, 20)
    bar.show()
    host.fit(R)
    host.show()
    host.setFocus()
    qapp.processEvents()
    painted = []
    monkeypatch.setattr(window, "repaint", lambda region: painted.append(QRegion(region)))
    old_host, old_bar = host.geometry(), bar.geometry()
    host.hide_with([bar], repaint=True)
    assert not host.isVisible() and not bar.isVisible() and QApplication.focusWidget() is window
    assert painted and painted[0].contains(old_host) and painted[0].contains(old_bar)


def test_hide_with_repaints_only_the_places_that_were_visible(host, window, monkeypatch):
    bar, note = QWidget(window), QLabel(window)
    bar.setGeometry(10, 10, 50, 20)
    note.setGeometry(300, 250, 40, 20)               # 숨은 채 — 옛 자리에 지울 것이 없음
    bar.show()
    host.fit(R)
    host.show()
    painted = []
    monkeypatch.setattr(window, "repaint", lambda region: painted.append(QRegion(region)))
    host.hide_with([bar, note], repaint=True)
    assert len(painted) == 1 and painted[0].boundingRect() == host.geometry().united(bar.geometry())
    assert not painted[0].intersects(note.geometry())


def test_hide_with_leaves_focus_elsewhere_alone_and_skips_the_repaint(host, window, monkeypatch, qapp):
    other, bar = QWidget(window), QWidget(window)
    other.setFocusPolicy(Qt.StrongFocus)
    other.show()
    bar.show()
    host.fit(R)
    host.show()
    other.setFocus()
    qapp.processEvents()
    painted = []
    monkeypatch.setattr(window, "repaint", lambda region: painted.append(QRegion(region)))
    host.hide_with([bar], repaint=False)
    assert not host.isVisible() and not bar.isVisible()
    assert QApplication.focusWidget() is other and painted == []


def test_hide_with_moves_focus_out_of_a_child_of_the_widgets(host, window, qapp):
    bar = QWidget(window)
    inner = QWidget(bar)
    inner.setFocusPolicy(Qt.StrongFocus)
    bar.show()
    host.fit(R)
    host.show()
    inner.setFocus()
    qapp.processEvents()
    assert QApplication.focusWidget() is inner
    host.hide_with([bar], repaint=False)
    assert QApplication.focusWidget() is window


# 리뷰 뒤 고침 1 ---------------------------------------------------------------------------

@pytest.mark.parametrize("kind", ["modal", "top-level"])
def test_hide_with_moves_focus_to_window_while_another_top_level_is_active(kind, host, window, qapp):
    """다른 창(이 앱의 물음 창 — modal, 또는 따로 뜬 창)이 앞에 있으면 앱의 포커스 위젯은 이 창의 것이 아니지만 재생 창이 기억하는 포커스 칸은
    여전히 이 위젯 — 그대로 숨기면 재생 창이 다시 앞에 올 때 키가 형제(창의 다음 칸)로 감. 숨길 때 재생 창으로 옮겨 두고, 앞의 창은 그대로 둠."""
    other = QWidget(window)
    other.setFocusPolicy(Qt.StrongFocus)
    other.show()
    host.fit(R)
    host.show()
    host.setFocus()
    qapp.processEvents()
    assert QApplication.focusWidget() is host
    top = QDialog(window) if kind == "modal" else QWidget()
    try:
        top.setWindowModality(Qt.ApplicationModal if kind == "modal" else Qt.NonModal)
        field = QWidget(top)
        field.setFocusPolicy(Qt.StrongFocus)
        top.show()
        top.activateWindow()
        assert wait_until(top.isActiveWindow)
        field.setFocus()
        assert QApplication.focusWidget() is field and window.focusWidget() is host
        host.hide_with([], repaint=False)
        qapp.processEvents()                                           # 창을 앞으로 부르는 일은 이벤트 루프를 돌아야 드러남
        assert not host.isVisible() and top.isActiveWindow() and not window.isActiveWindow()
        assert QApplication.focusWidget() is field                     # 앞의 창과 그 포커스를 빼앗지 않음
        top.close()
        window.activateWindow()
        assert wait_until(window.isActiveWindow)
        focus = QApplication.focusWidget()
        assert focus is not other, "재생 창이 다시 앞에 왔을 때 키가 형제로 갔습니다"
        assert focus is window
    finally:
        sip.delete(top)


@pytest.mark.parametrize("emptied", [False, True])
def test_fit_raises_when_no_catch_place_is_left_inside_the_window(emptied, host, window):
    """틀의 바깥 사각형은 창 안쪽과 만나지만(손잡이 사이의 빈 곳) 잡는 자리는 창 안에 하나도 없음 — 빈 마스크를 걸면 Qt가 마스크를 없애 위젯 전체가
    클릭을 잡으므로 ValueError, 자리·마스크·비움은 건드리지 않음(조용한 폴백 없음)."""
    o = window.mapToGlobal(QPoint(0, 0))
    rect = (o.x() + 405, o.y() - 100, 100, 900)
    client = (o.x(), o.y(), window.width(), window.height())
    assert sr.host_bounds(rect, client) == (o.x() + 399, o.y(), 1, 300)      # 바깥 사각형은 만남 — host_bounds는 지나감
    host.fit(R)
    host.show()
    if emptied:
        host.empty()
    place, mask = host.geometry(), host.mask()
    with pytest.raises(ValueError, match=re.escape(f"잡는 자리가 창 안쪽에 하나도 없습니다: 틀 {rect}, 창 안쪽 {client}")):
        host.fit(rect)
    assert host.geometry() == place and host.mask() == mask and not host.mask().isEmpty() and host.is_empty is emptied
    assert window.childAt(399, 150) is not host
    assert host.fit(R) is emptied                                            # 비운 뒤면 다시 맞춤, 아니면 그대로


class PaintLog(QObject):
    """창이 받은 그리기(QEvent.Paint)의 자리를 적는 이벤트 필터."""

    def __init__(self):
        super().__init__()
        self.regions = []

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Paint:
            self.regions.append(QRegion(event.region()))
        return False


def test_hide_with_really_repaints_the_window_before_it_returns(host, stub, window, qapp):
    """repaint를 가짜로 바꾸지 않고 — hide_with(repaint=True)가 돌아오기 전에(이벤트 루프를 돌리지 않고) 창이 옛 자리를 진짜로 다시 그림, 틀은 안 그림."""
    bar = QWidget(window)
    bar.setGeometry(10, 10, 50, 20)
    bar.show()
    host.fit(R)
    host.show()
    qapp.processEvents()                             # 보이기로 밀린 그리기를 먼저 비움
    old = QRegion(host.geometry()).united(QRegion(bar.geometry()))
    log = PaintLog()
    window.installEventFilter(log)
    stub.calls.clear()
    host.hide_with([bar], repaint=True)
    window.removeEventFilter(log)
    assert log.regions == [old]
    assert not host.isVisible() and not bar.isVisible() and stub.calls == []


def test_hide_with_without_repaint_leaves_the_painting_to_the_event_loop(host, window, qapp):
    """repaint=False면 돌아올 때까지 창은 그리지 않음(Qt가 나중에 그림) — 위 시험의 '바로'가 hide_with의 repaint에서 온다는 대조."""
    host.fit(R)
    host.show()
    qapp.processEvents()
    log = PaintLog()
    window.installEventFilter(log)
    host.hide_with([], repaint=False)
    seen = list(log.regions)
    qapp.processEvents()
    window.removeEventFilter(log)
    assert seen == [] and log.regions != []
