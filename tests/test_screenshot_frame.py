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


class ErrorRecorder:
    """screenshot_frame.error_window 대역 — 처리기 실패가 진짜 모달 창에서 멈추지 않고 기록으로 드러나게."""

    def __init__(self):
        self.reports = []

    def report_from_handler(self, prefix, context):
        self.reports.append((prefix, context))

    def _last_resort(self, prefix, message):
        self.reports.append((prefix, message))


@pytest.fixture
def frame_for(qapp, monkeypatch):
    """frame_for(specs, start) → 틀. 받은 신호는 frame_for.copied·frame_for.cancelled, 부모 창은 frame_for.parent_of[틀].
    틀의 error_window는 기록 대역(frame_for.errors) — 일부러 실패를 만드는 시험이 아니면(frame_for.expect_errors) 기록이 있으면 실패."""
    made = []
    errors = ErrorRecorder()
    monkeypatch.setattr(screenshot_frame, "error_window", errors)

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
    make.errors = errors
    make.expect_errors = False
    yield make
    for frame, parent in made:
        if not sip.isdeleted(frame):
            frame.close(immediate=True)
        if not sip.isdeleted(parent):
            sip.delete(parent)
    if not make.expect_errors:
        assert errors.reports == [], f"틀의 처리기가 실패함: {errors.reports}"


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
    assert alpha(img, 200, 150) == 1 and alpha(img, 10, 300) == 110     # 틀 안은 알파 1(마우스를 받음), 밖은 어둠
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
    assert frame_for.cancelled == ["esc"]                # 누를 때는 삼키기만 (Windows의 우클릭 메뉴는 놓을 때 생김)
    release(g.overlays[0], (200, 150), Qt.RightButton)
    assert frame_for.cancelled == ["esc", "right_click"]
    press(g.overlays[0], (200, 150), Qt.RightButton)     # 한 번만
    release(g.overlays[0], (200, 150), Qt.RightButton)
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


def test_handler_exception_is_reported_once_and_cancels(frame_for, monkeypatch, capsys):
    """screenshot_frame.sr.move_rect를 터지게 바꾸고 끌며 여러 번 움직임 → report_from_handler 한 번, cancelled("error") 한 번,
    이벤트 밖으로 안 샘. 그 틀의 다음 실패는 stderr 한 줄씩만."""
    frame_for.expect_errors = True

    def boom(*args):
        raise RuntimeError("시험용 실패")

    monkeypatch.setattr(screenshot_frame.sr, "move_rect", boom)
    f = frame_for([A], (A, (100, 100, 200, 100)))
    f.show()
    press(f.overlays[0], (150, 150))              # 틀 안 — 옮기기 끌기
    move(f.overlays[0], (200, 160))               # 첫 실패: 알림 + 취소
    for x in (210, 220):                          # 같은 틀의 처리기가 또 실패하는 경우(취소된 뒤의 입력은 원래 무시되므로 되돌려 만듦)
        f._finished = False
        press(f.overlays[0], (150, 150))
        move(f.overlays[0], (x, 160))
    reports = frame_for.errors.reports
    assert len(reports) == 1
    assert reports[0][0] == "[스크린샷]" and "틀의" in reports[0][1]
    assert frame_for.cancelled == ["error"]
    err = capsys.readouterr().err
    assert err.count("(같은 틀에서 다시)") == 2 and "RuntimeError" in err


def test_handler_exception_on_paint_cancels_once(frame_for, monkeypatch):
    """그리기가 계속 실패해도 알림은 한 번, cancelled("error") 한 번."""
    frame_for.expect_errors = True
    f = frame_for([A], (A, (100, 100, 200, 100)))

    def bad_paint(*args):
        raise RuntimeError("그리기 실패")

    f._paint = bad_paint
    f.show()
    for _ in range(3):
        f.overlays[0].grab()                       # grab()이 paintEvent를 부름
    assert len(frame_for.errors.reports) == 1 and frame_for.cancelled == ["error"]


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


# 최종 리뷰 고침 (F2·F3·F4·F5·F9·F10·F12·F13) -------------------------------------------------------------

def test_inside_is_almost_transparent_but_takes_the_mouse(frame_for):
    """F2 — 틀 안은 INSIDE(알파 1): Windows의 층 창은 알파 0인 픽셀의 마우스를 밑의 창으로 보냄."""
    assert screenshot_frame.INSIDE.alpha() == 1
    f = frame_for([A], (A, (100, 100, 200, 100)))
    f.show()
    img = f.overlays[0].grab().toImage()
    assert all(alpha(img, x, y) == 1 for x, y in ((150, 150), (250, 180), (110, 190)))
    assert alpha(img, 50, 50) == 110 and alpha(img, 700, 500) == 110


def test_shortcut_override_is_accepted_by_the_overlay(frame_for):
    """F3 — 틀 창이 ShortcutOverride를 받아들임 (그 키는 부모 창의 단축키가 아니라 보통 키 누름으로 틀에 옴)."""
    f = frame_for([A], (A, (100, 100, 200, 100)))
    f.show()
    for k, text in ((Qt.Key_F5, ""), (Qt.Key_F1, ""), (Qt.Key_S, "s")):
        event = QKeyEvent(QEvent.ShortcutOverride, k, Qt.NoModifier, text)
        event.ignore()
        assert QApplication.sendEvent(f.overlays[0], event) is True and event.isAccepted(), k
    assert frame_for.copied == [] and frame_for.cancelled == []


def test_focus_to_parent_window_cancels(frame_for, qapp):
    """F4 — 틀이 뜬 채 포커스가 앱의 다른 창(부모)으로 가면 cancelled("focus_left") 한 번."""
    f = frame_for([A], (A, (100, 100, 200, 100)))
    parent = f_parent(frame_for, f)
    parent.show()
    f.show()
    assert wait_until(lambda: f.overlays[0].isActiveWindow())
    assert frame_for.cancelled == []                    # 틀을 띄우고 활성화하는 동안은 취소가 아님
    parent.activateWindow()
    assert wait_until(lambda: frame_for.cancelled == ["focus_left"])
    f.overlays[0].activateWindow()
    QTest.qWait(30)
    parent.activateWindow()
    QTest.qWait(30)
    assert frame_for.cancelled == ["focus_left"]


def test_focus_moving_between_overlays_does_not_cancel(frame_for):
    f = frame_for([A, B], (A, (100, 100, 200, 100)))
    f.show()
    assert wait_until(lambda: f.overlays[0].isActiveWindow())
    f.overlays[1].activateWindow()
    assert wait_until(lambda: f.overlays[1].isActiveWindow())
    f.overlays[0].activateWindow()
    assert wait_until(lambda: f.overlays[0].isActiveWindow())
    assert frame_for.cancelled == []


def test_focus_change_after_hide_does_not_cancel(frame_for, qapp):
    f = frame_for([A], (A, (100, 100, 200, 100)))
    parent = f_parent(frame_for, f)
    parent.show()
    f.show()
    assert wait_until(lambda: f.overlays[0].isActiveWindow())
    f.hide_overlays()
    parent.activateWindow()
    assert wait_until(lambda: parent.isActiveWindow())
    qapp.focusWindowChanged.emit(parent.windowHandle())
    assert frame_for.cancelled == []


def test_focus_window_none_is_left_to_app_inactive(frame_for, qapp):
    f = frame_for([A], (A, (100, 100, 200, 100)))
    f.show()
    qapp.focusWindowChanged.emit(None)
    assert frame_for.cancelled == []


def test_activate_raises_and_focuses_the_frame_screen_window(frame_for):
    """F5 — activate()가 틀이 있는 화면의 창을 다시 활성화하고 포커스를 줌."""
    f = frame_for([A, B], (B, (900, 50, 100, 80)))
    f.show()
    assert wait_until(lambda: f.overlays[1].isActiveWindow())
    f.overlays[0].activateWindow()
    assert wait_until(lambda: f.overlays[0].isActiveWindow())
    f.activate()
    assert wait_until(lambda: f.overlays[1].isActiveWindow() and QApplication.focusWidget() is f.overlays[1])
    assert frame_for.cancelled == []


def test_overlays_have_no_shadow_and_hide_at_opacity_zero(frame_for):
    """F9 — 그림자 없음, 숨길 때 불투명도 0 뒤 숨김 (사라지는 애니메이션이 찍기에 섞이지 않게)."""
    f = frame_for([A, B], (A, (100, 100, 200, 100)))
    f.show()
    for o in f.overlays:
        assert o.windowFlags() & Qt.NoDropShadowWindowHint
    f.hide_overlays()
    assert all(o.windowOpacity() == 0.0 and not o.isVisible() for o in f.overlays)


def test_close_hides_at_opacity_zero(frame_for):
    f = frame_for([A], (A, (100, 100, 200, 100)))
    f.show()
    overlay = f.overlays[0]
    f.close()
    assert overlay.windowOpacity() == 0.0 and not overlay.isVisible()


def test_right_click_during_left_drag_cancels_and_drops_the_drag(frame_for):
    """F10 — 왼쪽 끌기 도중의 오른쪽 누름은 끌기를 깨지 않음, 오른쪽 놓음에서 취소 (끌던 것은 버림)."""
    f = frame_for([A], (A, (100, 100, 200, 100)))
    f.show()
    press(f.overlays[0], (150, 150))
    move(f.overlays[0], (170, 160))
    assert f.rect == (120, 110, 200, 100)
    mouse(f.overlays[0], QEvent.MouseButtonPress, (170, 160), Qt.RightButton, Qt.LeftButton | Qt.RightButton)
    move(f.overlays[0], (180, 170))
    assert f.rect == (130, 120, 200, 100) and frame_for.cancelled == []     # 끌기는 그대로
    release(f.overlays[0], (180, 170), Qt.RightButton)
    assert frame_for.cancelled == ["right_click"]
    move(f.overlays[0], (300, 300))
    release(f.overlays[0], (300, 300))
    assert f.rect == (130, 120, 200, 100) and frame_for.copied == []


def test_r_with_unknown_screen_cancels(frame_for):
    """F12 — R이 틀이 모르는 화면(창이 없음)을 주면 cancelled("screens_changed"), 사각형은 그대로."""
    f = frame_for([A], (A, (100, 100, 200, 100)))
    f._default = lambda: (B, (900, 50, 100, 80))
    f.show()
    key(f.overlays[0], Qt.Key_R, "r")
    assert frame_for.cancelled == ["screens_changed"]
    assert f.spec == A and f.rect == (100, 100, 200, 100)


def test_r_with_known_screen_by_name_and_geometry(frame_for):
    f = frame_for([A, B], (A, (100, 100, 200, 100)))
    f._default = lambda: (sr.ScreenSpec(B.name, B.geometry, 1.5), (900, 50, 100, 80))
    f.show()
    key(f.overlays[0], Qt.Key_R, "r")
    assert frame_for.cancelled == [] and f.spec == B and f.rect == (900, 50, 100, 80)


def test_overlay_out_of_place_logs_once_on_copy(frame_for, capsys):
    """F13 — 복사를 청할 때 틀 창의 자리가 화면 geometry와 다르면 stderr 한 줄, 복사는 그대로."""
    f = frame_for([A], (A, (100, 100, 200, 100)))
    f.show()
    overlay = f.overlays[0]
    overlay.setGeometry(10, 10, 800, 600)
    QApplication.processEvents()
    key(overlay, Qt.Key_Return, "\r")
    err = capsys.readouterr().err
    assert err.count("[스크린샷] 틀 창의 자리가 화면과 다름") == 1
    assert "(10, 10, 800, 600)" in err and "(0, 0, 800, 600)" in err
    assert frame_for.copied == [(A, (100, 100, 200, 100))]


def test_overlay_in_place_logs_nothing_on_copy(frame_for, capsys):
    f = frame_for([A], (A, (100, 100, 200, 100)))
    f.show()
    key(f.overlays[0], Qt.Key_Return, "\r")
    assert "틀 창의 자리" not in capsys.readouterr().err
    assert len(frame_for.copied) == 1
