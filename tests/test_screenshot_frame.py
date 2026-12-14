"""스크린샷 틀(ScreenshotFrame) — 화면마다 반투명 창, 옮기기·크기·새 영역, 복사·취소 키, 그리기, 닫기.

화면은 offscreen이라 ScreenSpec은 지어낸 것(창 자리만 그 geometry로 놓음). 마우스·키는 QApplication.sendEvent로 창에 직접 보냄.
"""

import time
from types import SimpleNamespace

import pytest
from PyQt5 import sip
from PyQt5.QtCore import QEvent, QPoint, Qt
from PyQt5.QtGui import QCloseEvent, QColor, QKeyEvent, QMouseEvent
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QWidget

from yesoncheck import screenshot_frame
from yesoncheck import screenshot_rules as sr
from yesoncheck import ui_text

A = sr.ScreenSpec("", (0, 0, 800, 600), 1.0)
B = sr.ScreenSpec("", (800, 0, 1000, 700), 2.0)     # offscreen에서도 이 자리에 창이 놓임(탐침)
DEFAULT_RECT = (10, 10, 100, 80)


def wait_until(condition, timeout=3.0):
    end = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > end:
            return False
        QTest.qWait(10)
    return True


@pytest.fixture
def frame_for(qapp):
    """frame_for(specs, start) → 틀. 받은 신호는 frame_for.copied·frame_for.cancelled, 부모 창은 frame_for.parent_of[틀]."""
    made = []

    def make(specs, start):
        parent = QWidget()
        frame = screenshot_frame.ScreenshotFrame(specs, start, lambda: (specs[0], DEFAULT_RECT), parent)
        frame.copyRequested.connect(lambda spec, rect: make.copied.append((spec, rect)))
        frame.cancelled.connect(make.cancelled.append)
        make.parent_of[id(frame)] = parent
        made.append((frame, parent))
        return frame

    make.copied = []
    make.cancelled = []
    make.parent_of = {}
    yield make
    for frame, parent in made:
        if not sip.isdeleted(frame):
            frame.close(immediate=True)
        if not sip.isdeleted(parent):
            sip.delete(parent)


def f_parent(frame_for, f):
    return frame_for.parent_of[id(f)]


def mouse(overlay, kind, local, button=Qt.LeftButton, buttons=None):
    if buttons is None:
        buttons = Qt.NoButton if kind == QEvent.MouseButtonRelease else button
    event = QMouseEvent(kind, QPoint(*local), button, buttons, Qt.NoModifier)
    QApplication.sendEvent(overlay, event)
    return event


def press(overlay, local, button=Qt.LeftButton):
    return mouse(overlay, QEvent.MouseButtonPress, local, button)


def move(overlay, local, buttons=Qt.LeftButton):
    return mouse(overlay, QEvent.MouseMove, local, Qt.NoButton, buttons)


def release(overlay, local, button=Qt.LeftButton):
    return mouse(overlay, QEvent.MouseButtonRelease, local, button)


def drag(overlay, start, end, buttons=Qt.LeftButton):
    press(overlay, start)
    move(overlay, end, buttons)
    release(overlay, end)


def key(overlay, k, text, autorepeat=False):
    event = QKeyEvent(QEvent.KeyPress, k, Qt.NoModifier, text, autorepeat)
    QApplication.sendEvent(overlay, event)
    return event


def alpha(image, x, y):
    return QColor.fromRgba(image.pixel(x, y)).alpha()


def test_one_overlay_per_screen_with_flags(frame_for):
    f = frame_for([A, B], (A, (100, 100, 200, 100)))
    f.show()
    assert [o.geometry().getRect() for o in f.overlays] == [A.geometry, B.geometry]
    for o in f.overlays:
        assert o.isWindow() and o.parent() is f_parent(frame_for, f)
        flags = o.windowFlags()
        assert flags & Qt.Tool and flags & Qt.FramelessWindowHint and flags & Qt.WindowStaysOnTopHint
        assert o.testAttribute(Qt.WA_TranslucentBackground)
        assert o.focusPolicy() == Qt.StrongFocus
    assert wait_until(lambda: f.overlays[0].isActiveWindow())
    assert f.is_open


def test_paint_dims_outside_and_clears_inside(frame_for):
    f = frame_for([A, B], (A, (100, 100, 200, 100)))
    f.show()
    img = f.overlays[0].grab().toImage()
    assert alpha(img, 200, 150) == 0 and alpha(img, 10, 300) == 110
    assert QColor.fromRgba(img.pixel(100, 150)).name() == "#ffffff"     # 왼쪽 테두리
    assert alpha(f.overlays[1].grab().toImage(), 500, 300) == 110       # 탐침: 투명 창의 grab이 알파를 지킴


def test_drag_inside_moves(frame_for):
    f = frame_for([A], (A, (100, 100, 200, 100)))
    f.show()
    drag(f.overlays[0], (150, 150), (250, 170))
    assert f.rect == (200, 120, 200, 100) and f.user_adjusted


def test_drag_handle_resizes(frame_for):
    f = frame_for([A], (A, (100, 100, 200, 100)))
    f.show()
    drag(f.overlays[0], (300, 200), (350, 230))
    assert f.rect == (100, 100, 250, 130) and f.user_adjusted


def test_drag_outside_makes_new_region(frame_for):
    f = frame_for([A], (A, (100, 100, 200, 100)))
    f.show()
    drag(f.overlays[0], (500, 400), (600, 480))
    assert f.rect == (500, 400, 100, 80) and f.spec == A and f.user_adjusted


def test_click_outside_without_moving_keeps_frame(frame_for):
    f = frame_for([A], (A, (100, 100, 200, 100)))
    f.show()
    drag(f.overlays[0], (500, 400), (502, 401))
    assert f.rect == (100, 100, 200, 100) and not f.user_adjusted


def test_drag_on_other_screen_starts_new_region_there(frame_for):
    f = frame_for([A, B], (A, (100, 100, 200, 100)))
    f.show()
    drag(f.overlays[1], (100, 50), (300, 200))        # 지역 좌표 → 전역 (900, 50)~(1100, 200)
    assert f.spec == B and f.rect == (900, 50, 200, 150) and f.user_adjusted


def test_click_on_other_screen_without_moving_keeps_frame(frame_for):
    f = frame_for([A, B], (A, (100, 100, 200, 100)))
    f.show()
    drag(f.overlays[1], (100, 50), (101, 51))
    assert f.spec == A and f.rect == (100, 100, 200, 100) and not f.user_adjusted


def test_drag_past_screen_edge_stops(frame_for):
    f = frame_for([A], (A, (100, 100, 200, 100)))
    f.show()
    drag(f.overlays[0], (150, 150), (-500, 150))
    assert f.rect == (0, 100, 200, 100)
    drag(f.overlays[0], (50, 150), (2000, 2000))
    assert f.rect == (600, 500, 200, 100)


def test_move_without_buttons_keeps_dragging(frame_for):
    """움직임 이벤트의 buttons()가 비어 있어도 누름~놓음 사이면 끌기 (펜 입력과 같은 규칙)."""
    f = frame_for([A], (A, (100, 100, 200, 100)))
    f.show()
    drag(f.overlays[0], (150, 150), (250, 170), buttons=Qt.NoButton)
    assert f.rect == (200, 120, 200, 100)


def test_move_after_release_does_nothing(frame_for):
    f = frame_for([A], (A, (100, 100, 200, 100)))
    f.show()
    drag(f.overlays[0], (150, 150), (250, 170))
    move(f.overlays[0], (400, 400))
    assert f.rect == (200, 120, 200, 100)


@pytest.mark.parametrize("k,text", [(Qt.Key_Return, "\r"), (Qt.Key_Enter, "\r"), (Qt.Key_S, "s"), (0, "ㄴ")])
def test_copy_keys(frame_for, k, text):
    f = frame_for([A, B], (A, (100, 100, 200, 100)))
    f.show()
    event = key(f.overlays[0], k, text)
    assert event.isAccepted()
    assert frame_for.copied == [(A, (100, 100, 200, 100))] and frame_for.cancelled == []


def test_input_after_copy_is_ignored(frame_for):
    f = frame_for([A], (A, (100, 100, 200, 100)))
    f.show()
    key(f.overlays[0], Qt.Key_Return, "\r")
    key(f.overlays[0], Qt.Key_S, "s")
    key(f.overlays[0], Qt.Key_Escape, "\x1b")
    drag(f.overlays[0], (150, 150), (250, 170))
    assert len(frame_for.copied) == 1 and frame_for.cancelled == [] and f.rect == (100, 100, 200, 100)


def test_double_click_inside_copies_outside_does_not(frame_for):
    f = frame_for([A], (A, (100, 100, 200, 100)))
    f.show()
    QTest.mouseDClick(f.overlays[0], Qt.LeftButton, Qt.NoModifier, QPoint(500, 400))
    assert frame_for.copied == []
    QTest.mouseDClick(f.overlays[0], Qt.LeftButton, Qt.NoModifier, QPoint(200, 150))
    assert frame_for.copied == [(A, (100, 100, 200, 100))]


def test_double_click_press_outside_starts_a_drag(frame_for):
    """빠른 둘째 누름은 더블클릭 이벤트로만 옴 — 틀 밖이면 누름처럼 끌기를 시작."""
    f = frame_for([A], (A, (100, 100, 200, 100)))
    f.show()
    drag(f.overlays[0], (500, 400), (500, 400))
    mouse(f.overlays[0], QEvent.MouseButtonDblClick, (500, 400))
    move(f.overlays[0], (600, 480))
    release(f.overlays[0], (600, 480))
    assert f.rect == (500, 400, 100, 80) and frame_for.copied == []


def test_escape_and_right_click_cancel(frame_for):
    f = frame_for([A], (A, (100, 100, 200, 100)))
    f.show()
    assert key(f.overlays[0], Qt.Key_Escape, "\x1b").isAccepted()
    assert frame_for.cancelled == ["esc"]
    g = frame_for([A], (A, (100, 100, 200, 100)))
    g.show()
    press(g.overlays[0], (200, 150), Qt.RightButton)
    assert frame_for.cancelled == ["esc", "right_click"]
    press(g.overlays[0], (200, 150), Qt.RightButton)     # 한 번만
    assert frame_for.cancelled == ["esc", "right_click"] and frame_for.copied == []


@pytest.mark.parametrize("k,text", [(Qt.Key_R, "r"), (0, "ㄱ")])
def test_r_returns_to_default_and_forgets_adjustment(frame_for, k, text):
    f = frame_for([A], (A, (100, 100, 200, 100)))
    f.show()
    drag(f.overlays[0], (150, 150), (250, 170))
    assert f.user_adjusted
    key(f.overlays[0], k, text)
    assert f.rect == DEFAULT_RECT and f.spec == A and not f.user_adjusted
    assert frame_for.copied == [] and frame_for.cancelled == []


def test_autorepeat_keys_are_ignored(frame_for):
    f = frame_for([A], (A, (100, 100, 200, 100)))
    f.show()
    drag(f.overlays[0], (150, 150), (250, 170))
    start_rect = f.rect
    for k, t in ((Qt.Key_S, "s"), (Qt.Key_Return, "\r"), (Qt.Key_Escape, "\x1b"), (Qt.Key_R, "r")):
        assert key(f.overlays[0], k, t, autorepeat=True).isAccepted()
    assert frame_for.copied == [] and frame_for.cancelled == [] and f.rect == start_rect


def test_other_keys_are_swallowed(frame_for):
    f = frame_for([A], (A, (100, 100, 200, 100)))
    f.show()
    assert key(f.overlays[0], Qt.Key_Space, " ").isAccepted()
    assert key(f.overlays[0], Qt.Key_D, "d").isAccepted()
    assert frame_for.copied == [] and frame_for.cancelled == [] and f.rect == (100, 100, 200, 100)


def test_screens_change_cancels(frame_for, qapp):
    f = frame_for([A], (A, (100, 100, 200, 100)))
    f.show()
    qapp.screenRemoved.emit(qapp.primaryScreen())
    assert frame_for.cancelled == ["screens_changed"]
    qapp.screenAdded.emit(qapp.primaryScreen())          # 한 번만
    assert frame_for.cancelled == ["screens_changed"]


def test_screen_added_cancels(frame_for, qapp):
    f = frame_for([A], (A, (100, 100, 200, 100)))
    f.show()
    qapp.screenAdded.emit(qapp.primaryScreen())
    assert frame_for.cancelled == ["screens_changed"]


def test_app_inactive_cancels(frame_for, qapp):
    f = frame_for([A], (A, (100, 100, 200, 100)))
    f.show()
    qapp.applicationStateChanged.emit(Qt.ApplicationActive)
    assert frame_for.cancelled == []
    qapp.applicationStateChanged.emit(Qt.ApplicationInactive)
    assert frame_for.cancelled == ["app_inactive"]


def test_no_cancel_after_overlays_are_hidden(frame_for, qapp):
    """복사를 청한 뒤(창을 숨긴 뒤) 찍기를 기다리는 동안의 화면 바뀜·앱 비활성은 취소가 아님 (Ruling 1)."""
    f = frame_for([A], (A, (100, 100, 200, 100)))
    f.show()
    f.hide_overlays()
    assert not any(o.isVisible() for o in f.overlays) and f.is_open
    qapp.screenRemoved.emit(qapp.primaryScreen())
    qapp.screenAdded.emit(qapp.primaryScreen())
    qapp.applicationStateChanged.emit(Qt.ApplicationInactive)
    assert frame_for.cancelled == []


def test_hint_shows_pixel_size_with_screen_dpr(frame_for):
    """B(배율 2) 위 (900, 50, 101, 81)이면 안내 글이 "202×162 · Enter 복사 · Esc 취소 · R 영상 영역으로"."""
    f = frame_for([A, B], (B, (900, 50, 101, 81)))
    assert f.hint_text() == "202×162 · Enter 복사 · Esc 취소 · R 영상 영역으로"
    ui_text.set_language("en")
    assert f.hint_text() == "202×162 · Enter copy · Esc cancel · R video area"


def test_hint_box_is_drawn_below_frame(frame_for):
    f = frame_for([A], (A, (100, 100, 200, 100)))
    f.show()
    img = f.overlays[0].grab().toImage()
    below = [alpha(img, x, y) for x in range(100, 300) for y in range(206, 230)]
    assert any(a > 110 for a in below)                        # 어두운 상자(+글자)가 틀 아래에


def test_close_is_idempotent_and_disconnects(frame_for, qapp):
    f = frame_for([A, B], (A, (100, 100, 200, 100)))
    f.show()
    overlays_before = list(f.overlays)
    f.close(immediate=True)
    f.close()
    assert not f.is_open and f.overlays == [] and all(sip.isdeleted(o) for o in overlays_before)
    qapp.applicationStateChanged.emit(Qt.ApplicationInactive)   # 끊었으므로 신호 없음, 오류 없음
    qapp.screenRemoved.emit(qapp.primaryScreen())
    assert frame_for.cancelled == []


def test_close_later_deletes_overlays(frame_for):
    f = frame_for([A], (A, (100, 100, 200, 100)))
    f.show()
    overlays_before = list(f.overlays)
    f.close()
    assert not f.is_open and not overlays_before[0].isVisible()
    assert wait_until(lambda: sip.isdeleted(overlays_before[0]))


def test_handler_exception_is_reported_not_raised(frame_for, monkeypatch):
    """screenshot_frame.sr.move_rect를 터지게 바꾸고 끌기 → report_from_handler 한 번, 이벤트 밖으로 안 샘."""
    reports = []
    monkeypatch.setattr(screenshot_frame, "error_window",
                        SimpleNamespace(report_from_handler=lambda prefix, context: reports.append((prefix, context))))

    def boom(*args):
        raise RuntimeError("시험용 실패")

    monkeypatch.setattr(screenshot_frame.sr, "move_rect", boom)
    f = frame_for([A], (A, (100, 100, 200, 100)))
    f.show()
    drag(f.overlays[0], (150, 150), (250, 170))
    assert len(reports) == 1
    assert reports[0][0] == "[스크린샷]" and "틀의" in reports[0][1]


def test_window_close_request_is_accepted_and_cancels_once(frame_for):
    """창 관리자의 닫기(Alt+F4·앱 끝내기·로그아웃)는 받아들이고 cancelled("window_closed") 한 번 — 끝내기를 막지 않음."""
    f = frame_for([A, B], (A, (100, 100, 200, 100)))
    f.show()
    assert f.overlays[1].close() is True
    assert not f.overlays[1].isVisible() and frame_for.cancelled == ["window_closed"]
    event = QCloseEvent()
    QApplication.sendEvent(f.overlays[0], event)
    assert event.isAccepted()
    key(f.overlays[0], Qt.Key_Escape, "\x1b")
    key(f.overlays[0], Qt.Key_Return, "\r")
    press(f.overlays[0], (200, 150), Qt.RightButton)
    assert frame_for.cancelled == ["window_closed"] and frame_for.copied == []


def test_owner_closing_on_window_close_tears_everything_down(frame_for):
    """부른 쪽(Task 4)처럼 cancelled에서 close()를 부르면 — closeEvent 안에서 — 창이 모두 숨고 지워짐."""
    f = frame_for([A, B], (A, (100, 100, 200, 100)))
    f.cancelled.connect(lambda reason: f.close())
    f.show()
    overlays = list(f.overlays)
    assert overlays[0].close() is True
    assert frame_for.cancelled == ["window_closed"] and not f.is_open
    assert not any(o.isVisible() for o in overlays)
    QApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    QApplication.processEvents()
    assert all(sip.isdeleted(o) for o in overlays) and sip.isdeleted(f)


def test_own_close_and_hide_emit_nothing(frame_for):
    f = frame_for([A], (A, (100, 100, 200, 100)))
    f.show()
    f.hide_overlays()
    f.close()
    QApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert frame_for.cancelled == [] and frame_for.copied == []


@pytest.mark.parametrize("k,text,mods", [
    (Qt.Key_S, "s", Qt.ControlModifier), (Qt.Key_S, "s", Qt.MetaModifier), (Qt.Key_Return, "\r", Qt.AltModifier),
    (Qt.Key_R, "r", Qt.ControlModifier), (Qt.Key_Escape, "\x1b", Qt.ControlModifier)])
def test_keys_with_ctrl_alt_meta_do_nothing(frame_for, k, text, mods):
    f = frame_for([A], (A, (100, 100, 200, 100)))
    f.show()
    drag(f.overlays[0], (150, 150), (250, 170))
    event = QKeyEvent(QEvent.KeyPress, k, mods, text)
    QApplication.sendEvent(f.overlays[0], event)
    assert event.isAccepted()
    assert frame_for.copied == [] and frame_for.cancelled == [] and f.rect == (200, 120, 200, 100)


@pytest.mark.parametrize("k,text,mods", [(Qt.Key_S, "S", Qt.ShiftModifier), (Qt.Key_Enter, "\r", Qt.KeypadModifier)])
def test_shift_and_keypad_keys_still_copy(frame_for, k, text, mods):
    f = frame_for([A], (A, (100, 100, 200, 100)))
    f.show()
    QApplication.sendEvent(f.overlays[0], QKeyEvent(QEvent.KeyPress, k, mods, text))
    assert frame_for.copied == [(A, (100, 100, 200, 100))]


@pytest.mark.parametrize("immediate", [False, True])
def test_close_deletes_the_frame_itself_and_stays_idempotent(frame_for, immediate):
    f = frame_for([A], (A, (100, 100, 200, 100)))
    f.show()
    f.close(immediate=immediate)
    QApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    QApplication.processEvents()
    assert sip.isdeleted(f)
    f.close()
    f.close(immediate=True)
    assert not f.is_open
