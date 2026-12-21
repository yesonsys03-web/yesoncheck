"""스크린샷 틀(ScreenshotFrame) — 화면마다 반투명 창, 옮기기·크기·새 영역, 복사·취소 키, 그리기, 닫기.

화면은 offscreen이라 ScreenSpec은 지어낸 것(창 자리만 그 geometry로 놓음). 마우스·키는 QApplication.sendEvent로 창에 직접 보냄.
"""

import subprocess
import sys
import time
from types import SimpleNamespace

import pytest
from PyQt5 import sip
from PyQt5.QtCore import QEvent, QPoint, QRect, Qt
from PyQt5.QtGui import QCloseEvent, QColor, QImage, QKeyEvent, QMouseEvent, QPainter, QRegion
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QWidget

from tests.shot_slot_errors import slot_errors  # noqa: F401 (autouse 픽스처 — Qt 슬롯에서 빠져나간 예외를 실패로)
from tests.shot_frame_patch import patch_frame_global
from yesoncheck import screenshot_frame
from yesoncheck import screenshot_holder_input
from yesoncheck import screenshot_marks as sm
from yesoncheck import screenshot_rules as sr
from yesoncheck import ui_text

A = sr.ScreenSpec("", (0, 0, 800, 600), 1.0)
B = sr.ScreenSpec("", (800, 0, 1000, 700), 2.0)     # offscreen에서도 이 자리에 창이 놓임(탐침)
DEFAULT_RECT = (10, 10, 100, 80)


class platform_sys:
    """틀 모듈의 `sys` 대역(`patch_frame_global`로 바꿔 끼움) — platform만 바꾸고 나머지(stderr 등)는 그때의 진짜 sys로."""

    def __init__(self, platform):
        self.platform = platform

    def __getattr__(self, name):
        return getattr(sys, name)


def wait_until(condition, timeout=3.0):
    end = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > end:
            return False
        QTest.qWait(10)
    return True


class ErrorRecorder:
    """틀 모듈의 error_window 대역(`patch_frame_global`로 바꿔 끼움) — 처리기 실패가 진짜 모달 창에서 멈추지 않고 기록으로 드러나게."""

    def __init__(self):
        self.reports = []

    def report_from_handler(self, prefix, context):
        self.reports.append((prefix, context))

    def _last_resort(self, prefix, message):
        self.reports.append((prefix, message))


@pytest.fixture
def frame_for(qapp, monkeypatch):
    """frame_for(specs, start) → 틀. 받은 신호는 frame_for.copied·saved·dragged·cancelled, 부모 창은 frame_for.parent_of[틀].
    틀의 error_window는 기록 대역(frame_for.errors) — 일부러 실패를 만드는 시험이 아니면(frame_for.expect_errors) 기록이 있으면 실패."""
    made = []
    errors = ErrorRecorder()
    patch_frame_global(monkeypatch, "error_window", errors)

    def make(specs, start, **kwargs):
        parent = QWidget()
        frame = screenshot_frame.ScreenshotFrame(specs, start, lambda: (specs[0], DEFAULT_RECT), parent, **kwargs)
        frame.show_phrase_menu = lambda menu, point: make.menus.append((menu, point))     # 진짜 popup을 띄우지 않음
        frame.ask_phrase_text = lambda point: (make.asks.append(point), make.answers.pop(0) if make.answers else None)[1]
        frame.copyRequested.connect(lambda spec, rect: make.copied.append((spec, rect)))
        frame.saveRequested.connect(lambda spec, rect: make.saved.append((spec, rect)))
        frame.dragRequested.connect(lambda spec, rect: make.dragged.append((spec, rect)))
        frame.cancelled.connect(make.cancelled.append)
        make.parent_of[id(frame)] = parent
        made.append((frame, parent))
        return frame

    make.copied = []
    make.saved = []
    make.dragged = []
    make.cancelled = []
    make.menus = []         # 문구 메뉴 (menu, 전역 자리) — 띄우지 않고 적어 둠
    make.asks = []          # 직접 입력을 물은 자리
    make.answers = []       # 직접 입력의 답 (차례로, 없으면 None)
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


def go_modal(f, qapp):
    """이 앱의 모달 창이 뜬 것으로 — 포커스 신호 하나로 비움(modal)."""
    f.modal_open = lambda: True
    qapp.focusWindowChanged.emit(None)


@pytest.mark.parametrize("platform", ["darwin", "win32"])
def test_one_overlay_per_screen_with_flags(frame_for, monkeypatch, platform):
    """틀 창은 맨 위 표지 없는 Tool 창(설계 §7.7)이고 플레이어 창(부모)이 가짐 — Windows는 소유한 창(늘 주인 위), Mac은 Qt가
    앱이 앞에 있는 동안 뜨는 높이, 다른 앱으로 가면 보통 높이로 둠(그 앱이 덮음). 플랫폼으로 갈리는 길은 없음 — 두 값은 그 확인."""
    patch_frame_global(monkeypatch, "sys", platform_sys(platform))
    f = frame_for([A, B], (A, (100, 100, 200, 100)))
    f.show()
    assert [o.geometry().getRect() for o in f.overlays] == [A.geometry, B.geometry]
    for o in f.overlays:
        assert o.isWindow() and o.parent() is f_parent(frame_for, f)
        flags = o.windowFlags()
        assert flags & Qt.Tool and flags & Qt.FramelessWindowHint and flags & Qt.NoDropShadowWindowHint
        assert not flags & Qt.WindowStaysOnTopHint
        assert o.testAttribute(Qt.WA_TranslucentBackground)
        assert o.testAttribute(Qt.WA_MacAlwaysShowToolWindow)
        assert o.focusPolicy() == Qt.StrongFocus
    assert wait_until(lambda: f.overlays[0].isActiveWindow())
    assert f.is_open


def test_paint_leaves_outside_clear_and_catches_only_the_frame(frame_for):
    f = frame_for([A, B], (A, (100, 100, 200, 100)))
    f.show()
    img = f.overlays[0].grab().toImage()
    assert alpha(img, 10, 300) == 0 and alpha(img, 200, 150) == 1       # 밖은 투명(클릭이 밑으로), 안은 알파 1(클릭을 받음)
    assert alpha(img, 150, 96) == 0                                     # 손잡이 사이의 바깥 띠도 투명
    assert alpha(img, 96, 98) >= 1                                      # 손잡이 잡는 자리(nw 중심 (100,100)에서 4 안)
    edge = QColor.fromRgba(img.pixel(101, 120))                         # 왼쪽 흰 줄 바로 안쪽 — 어두운 줄 (손잡이 자리가 아닌 y)
    assert edge.alpha() >= 180 and (edge.red(), edge.green(), edge.blue()) == (0, 0, 0)
    assert alpha(img, 99, 120) == 0                                     # 틀 바깥 한 줄은 칠하지 않음 — 클릭이 밑으로
    assert QColor.fromRgba(img.pixel(100, 120)).name() == "#ffffff"     # 왼쪽 테두리 — 흰 줄
    assert alpha(f.overlays[1].grab().toImage(), 500, 300) == 0         # 틀이 없는 화면은 전부 투명


def test_dragging_the_frame_moves_it_to_another_screen_and_back(frame_for):
    f = frame_for([A, B], (A, (100, 100, 200, 100)))
    f.show()
    press(f.overlays[0], (150, 150)); move(f.overlays[0], (950, 150))   # 누른 창(A)이 계속 받음 — 전역 (950, 150)
    assert f.spec == B and f.rect == (900, 100, 200, 100)
    release(f.overlays[0], (950, 150))
    assert f.drag_source().window() is f.overlays[1]                    # 도구 줄도 B의 창으로
    assert alpha(f.overlays[0].grab().toImage(), 150, 150) == 0         # 앞 화면에는 틀이 남지 않음
    assert alpha(f.overlays[1].grab().toImage(), 150, 150) == 1
    drag(f.overlays[1], (150, 150), (-650, 150))                        # B에서 끌어 A로 — 전역 (150, 150)
    assert f.spec == A and f.rect == (100, 100, 200, 100)


def test_copy_after_moving_to_another_screen_uses_that_screen(frame_for):
    f = frame_for([A, B], (A, (100, 100, 200, 100)))
    f.show()
    drag(f.overlays[0], (150, 150), (950, 150))
    assert f.hint_text() == sr.size_text(sr.pixel_size((900, 100, 200, 100), B.dpr))
    press_key(active_overlay(f), Qt.Key_Return)
    assert frame_for.copied == [(B, (900, 100, 200, 100))]


def test_resizing_stays_on_its_screen(frame_for):
    f = frame_for([A, B], (A, (100, 100, 200, 100)))
    f.show()
    drag(f.overlays[0], (300, 200), (1500, 200))                        # 오른쪽 아래 손잡이를 B 쪽으로
    assert f.spec == A and f.rect == (100, 100, 700, 100)


def test_drag_inside_moves(frame_for):
    f = frame_for([A], (A, (100, 100, 200, 100)))
    f.show()
    drag(f.overlays[0], (150, 150), (250, 170))
    assert f.rect == (200, 120, 200, 100)


def test_drag_handle_resizes(frame_for):
    f = frame_for([A], (A, (100, 100, 200, 100)))
    f.show()
    drag(f.overlays[0], (300, 200), (350, 230))
    assert f.rect == (100, 100, 250, 130)


def test_click_outside_without_moving_keeps_frame(frame_for):
    f = frame_for([A], (A, (100, 100, 200, 100)))
    f.show()
    drag(f.overlays[0], (500, 400), (502, 401))
    assert f.rect == (100, 100, 200, 100)


def test_click_on_other_screen_without_moving_keeps_frame(frame_for):
    f = frame_for([A, B], (A, (100, 100, 200, 100)))
    f.show()
    drag(f.overlays[1], (100, 50), (101, 51))
    assert f.spec == A and f.rect == (100, 100, 200, 100)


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


def test_escape_cancels_but_right_click_does_not(frame_for):
    """오른쪽 클릭은 틀을 닫지 않음(Ruling 19) — 틀 안이면 문구 메뉴(Task 14). Esc는 닫음."""
    f = frame_for([A], (A, (100, 100, 200, 100)))
    f.show()
    assert key(f.overlays[0], Qt.Key_Escape, "\x1b").isAccepted()
    assert frame_for.cancelled == ["esc"]
    g = frame_for([A], (A, (100, 100, 200, 100)))
    g.show()
    tool = g.style.tool
    press(g.overlays[0], (200, 150), Qt.RightButton)     # 누를 때는 삼키기만 (Windows의 우클릭 메뉴는 놓을 때 생김)
    release(g.overlays[0], (200, 150), Qt.RightButton)
    assert frame_for.cancelled == ["esc"] and frame_for.copied == []
    assert g.rect == (100, 100, 200, 100) and g.style.tool == tool and g.marks == ()
    assert [p for _m, p in frame_for.menus] == [(200, 150)]
    assert all(o.isVisible() for o in g.overlays)
    key(g.overlays[0], Qt.Key_Escape, "\x1b")
    assert frame_for.cancelled == ["esc", "esc"]


@pytest.mark.parametrize("k,text", [(Qt.Key_R, "r"), (0, "ㄱ")])
def test_r_returns_to_default(frame_for, k, text):
    f = frame_for([A], (A, (100, 100, 200, 100)))
    f.show()
    drag(f.overlays[0], (150, 150), (250, 170))
    assert f.rect != DEFAULT_RECT
    key(f.overlays[0], k, text)
    assert f.rect == DEFAULT_RECT and f.spec == A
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


def test_app_inactive_keeps_the_frame_shown(frame_for, qapp, capsys):
    """앱이 비활성이어도 틀은 그대로 보임(2026-12-17) — 취소도 비움도 아님."""
    f = frame_for([A], (A, (100, 100, 200, 100)))
    f.show()
    qapp.applicationStateChanged.emit(Qt.ApplicationInactive)      # 비활성·숨김에는 틀이 아무것도 안 함 — 보이는 그대로
    qapp.applicationStateChanged.emit(Qt.ApplicationHidden)
    assert frame_for.cancelled == [] and not f.is_away and f.is_open
    assert all(o.isVisible() for o in f.overlays)
    assert "틀 비움" not in capsys.readouterr().out


def test_no_cancel_after_overlays_are_hidden(frame_for, qapp):
    """복사를 청한 뒤(바쁨 — 창을 숨긴 채) 찍기를 기다리는 동안의 화면 바뀜·모달 포커스는 취소도 비움도 아님 (Ruling 1)."""
    f = frame_for([A], (A, (100, 100, 200, 100)))
    f.show()
    f.request_copy()
    f.hide_overlays()
    assert not any(o.isVisible() for o in f.overlays) and f.is_open and f.is_busy
    qapp.screenRemoved.emit(qapp.primaryScreen())
    qapp.screenAdded.emit(qapp.primaryScreen())
    go_modal(f, qapp)
    assert frame_for.cancelled == [] and not f.is_away and f.is_busy


def test_hint_shows_pixel_size_with_screen_dpr(frame_for):
    """B(배율 2) 위 (900, 50, 101, 81)이면 안내 글이 그림 크기 "202×162"뿐 — 키 안내는 도구 줄의 단추·툴팁이 대신 (두 언어 같음)."""
    f = frame_for([A, B], (B, (900, 50, 101, 81)))
    assert f.hint_text() == "202×162"
    ui_text.set_language("en")
    assert f.hint_text() == "202×162"


def test_hint_box_is_drawn_below_frame(frame_for):
    """안내 글은 틀 아래의 도구 줄 안 (2026-12-15 — 틀 창이 그리던 안내 상자를 도구 줄의 라벨로 옮김)."""
    from PyQt5.QtWidgets import QLabel
    from yesoncheck import screenshot_toolbar
    f = frame_for([A], (A, (100, 100, 200, 100)))
    f.show()
    (bar,) = f.overlays[0].findChildren(screenshot_toolbar.MarkToolbar)
    assert bar.isVisible() and bar.y() >= 100 + 100 + screenshot_frame.HINT_GAP
    assert bar.findChild(QLabel, "shotHint").text() == f.hint_text()
    img = f.overlays[0].grab().toImage()
    # 단추·라벨이 없는 빈 곳 한 점 — 어두운 덮개(110)보다 뚜렷이 진함: 도구 줄의 바탕이 칠해짐 (아이콘만으로는 참이 되지 않게)
    gx, gy = next((x, bar.height() // 2) for x in range(bar.width()) if bar.childAt(x, bar.height() // 2) is None)
    assert alpha(img, bar.x() + gx, bar.y() + gy) >= 200


def test_close_is_idempotent_and_disconnects(frame_for, qapp, capsys):
    """앱 신호는 close에서만 끊음(숨기기는 끊지 않음 — 바쁨이 막음)."""
    f = frame_for([A, B], (A, (100, 100, 200, 100)))
    f.show()
    overlays_before = list(f.overlays)
    f.close(immediate=True)
    f.close()
    assert not f.is_open and f.overlays == [] and all(sip.isdeleted(o) for o in overlays_before)
    f.modal_open = lambda: True
    qapp.focusWindowChanged.emit(QWindow())                     # 끊었으므로 비움도 신호도 없음, 오류 없음
    qapp.screenRemoved.emit(qapp.primaryScreen())
    assert frame_for.cancelled == [] and not f.is_away
    assert "틀 비움" not in capsys.readouterr().out


def test_close_later_deletes_overlays(frame_for):
    f = frame_for([A], (A, (100, 100, 200, 100)))
    f.show()
    overlays_before = list(f.overlays)
    f.close()
    assert not f.is_open and not overlays_before[0].isVisible()
    assert wait_until(lambda: sip.isdeleted(overlays_before[0]))


def test_handler_exception_is_reported_once_and_cancels(frame_for, monkeypatch, capsys):
    """screenshot_frame.sr.move_across를 터지게 바꾸고 끌며 여러 번 움직임 → report_from_handler 한 번, cancelled("error") 한 번,
    이벤트 밖으로 안 샘. 그 틀의 다음 실패는 stderr 한 줄씩만."""
    frame_for.expect_errors = True

    def boom(*args):
        raise RuntimeError("시험용 실패")

    monkeypatch.setattr(screenshot_frame.sr, "move_across", boom)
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
    assert alpha(img, 50, 50) == 0 and alpha(img, 700, 500) == 0        # 틀 밖은 투명 — 클릭이 밑의 창으로


def test_shortcut_override_is_accepted_by_the_overlay(frame_for):
    """F3 — 틀 창이 ShortcutOverride를 받아들임 (그 키는 부모 창의 단축키가 아니라 보통 키 누름으로 틀에 옴)."""
    f = frame_for([A], (A, (100, 100, 200, 100)))
    f.show()
    for k, text in ((Qt.Key_F5, ""), (Qt.Key_F1, ""), (Qt.Key_S, "s")):
        event = QKeyEvent(QEvent.ShortcutOverride, k, Qt.NoModifier, text)
        event.ignore()
        assert QApplication.sendEvent(f.overlays[0], event) is True and event.isAccepted(), k
    assert frame_for.copied == [] and frame_for.cancelled == []


def test_focus_to_another_window_keeps_the_frame_shown(frame_for, qapp):
    """F4 — 틀이 뜬 채 포커스가 앱의 다른 창(부모)으로 가도 틀은 그대로 보임(2026-12-17), 취소도 없음."""
    f = frame_for([A], (A, (100, 100, 200, 100)))
    parent = f_parent(frame_for, f)
    parent.show()
    f.show()
    assert wait_until(lambda: f.overlays[0].isActiveWindow())
    assert not f.is_away
    parent.activateWindow()
    assert wait_until(parent.isActiveWindow)
    assert not f.is_away and f.overlays[0].isVisible() and frame_for.cancelled == []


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
    f.request_copy()                                    # 바쁨 — 찍는 동안의 포커스 바뀜은 취소도 비움도 아님
    f.hide_overlays()
    parent.activateWindow()
    assert wait_until(lambda: parent.isActiveWindow())
    qapp.focusWindowChanged.emit(parent.windowHandle())
    assert frame_for.cancelled == [] and not f.is_away and f.is_busy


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


def test_right_click_during_left_drag_drops_the_drag_without_cancelling(frame_for):
    """F10 — 왼쪽 끌기 도중의 오른쪽 누름은 끌기를 깨지 않음, 오른쪽 놓음에서 끌기를 놓음 (되돌릴 것이 없으면 거기서 끝 — 취소하지 않음)."""
    f = frame_for([A], (A, (100, 100, 200, 100)))
    f.show()
    press(f.overlays[0], (150, 150))
    move(f.overlays[0], (170, 160))
    assert f.rect == (120, 110, 200, 100)
    mouse(f.overlays[0], QEvent.MouseButtonPress, (170, 160), Qt.RightButton, Qt.LeftButton | Qt.RightButton)
    move(f.overlays[0], (180, 170))
    assert f.rect == (130, 120, 200, 100) and frame_for.cancelled == []     # 끌기는 그대로
    release(f.overlays[0], (180, 170), Qt.RightButton)
    assert frame_for.cancelled == [] and f.rect == (130, 120, 200, 100) and frame_for.menus == []    # 끌기만 놓음 — 메뉴 없음
    assert all(o.isVisible() for o in f.overlays)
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


def test_overlay_out_of_place_copies_the_frame_without_a_warning(frame_for, capsys):
    """F13은 '틀 창이 화면 geometry에 놓였다'는 가정의 경보였음 — §7.7부터 좌표는 틀 창의 지금 자리라(붙인 창은 창 서버가 옮김)
    자리가 달라도 보이는 틀 = 찍을 사각형: 경보 없이 복사는 그대로."""
    f = frame_for([A], (A, (100, 100, 200, 100)))
    f.show()
    overlay = f.overlays[0]
    overlay.setGeometry(10, 10, 800, 600)
    QApplication.processEvents()
    key(overlay, Qt.Key_Return, "\r")
    assert "틀 창의 자리" not in capsys.readouterr().err
    assert frame_for.copied == [(A, (100, 100, 200, 100))]


def test_overlay_in_place_logs_nothing_on_copy(frame_for, capsys):
    f = frame_for([A], (A, (100, 100, 200, 100)))
    f.show()
    key(f.overlays[0], Qt.Key_Return, "\r")
    assert "틀 창의 자리" not in capsys.readouterr().err
    assert len(frame_for.copied) == 1


# 틀 안 표시 (도구 줄 없이 — 키·마우스) ----------------------------------------------------------

PENCIL = sm.Style("pencil", "#ff3333", 4)
FRAME = (100, 100, 200, 100)


def mod_key(overlay, k, text, mods):
    event = QKeyEvent(QEvent.KeyPress, k, mods, text)
    QApplication.sendEvent(overlay, event)
    return event


def rgb(image, x, y):
    c = QColor.fromRgba(image.pixel(x, y))
    return (c.red(), c.green(), c.blue())


def is_mark_red(image, x, y):
    r, g, b = rgb(image, x, y)
    return alpha(image, x, y) > 200 and r > 200 and g < 100 and b < 100


def test_move_tool_is_the_default_and_drag_inside_still_moves(frame_for):
    f = frame_for([A], (A, FRAME))
    f.show()
    assert f.style == sm.DEFAULT_STYLE and f.style.tool == "move"
    drag(f.overlays[0], (150, 150), (250, 170))
    assert f.rect == (200, 120, 200, 100) and f.marks == ()


def test_pencil_drag_inside_makes_a_mark_and_does_not_move_the_frame(frame_for):
    f = frame_for([A], (A, FRAME), style=PENCIL)
    f.show()
    drag(f.overlays[0], (150, 150), (220, 180))
    assert f.rect == FRAME and len(f.marks) == 1
    assert f.marks[0].points[0] == (150, 150)            # 전역 좌표(화면 A는 지역 = 전역)
    assert f.marks[0].points[-1] == (220, 180) and f.marks[0].color == "#ff3333" and f.marks[0].width == 4


def test_draw_tool_on_a_handle_still_resizes(frame_for):
    f = frame_for([A], (A, FRAME), style=PENCIL)
    f.show()
    drag(f.overlays[0], (300, 200), (350, 230))
    assert f.rect == (100, 100, 250, 130) and f.marks == ()


def test_press_outside_the_frame_does_nothing(frame_for):
    f = frame_for([A, B], (A, (100, 100, 200, 100)), style=PENCIL)
    f.show()
    drag(f.overlays[0], (500, 400), (600, 480))                         # 같은 화면의 틀 밖
    drag(f.overlays[1], (100, 50), (300, 200))                          # 다른 화면
    mouse(f.overlays[0], QEvent.MouseButtonDblClick, (500, 400))
    move(f.overlays[0], (600, 480)); release(f.overlays[0], (600, 480))
    assert f.spec == A and f.rect == (100, 100, 200, 100)
    assert f.marks == () and f.is_open and frame_for.cancelled == []


def test_mark_started_is_emitted_once_per_stroke_and_not_for_move(frame_for):
    f = frame_for([A], (A, FRAME), style=PENCIL)
    started = []
    f.markStarted.connect(lambda: started.append(1))
    f.show()
    press(f.overlays[0], (150, 150))
    for x in range(155, 200, 5):
        move(f.overlays[0], (x, 160))
    release(f.overlays[0], (200, 160))
    assert len(started) == 1
    drag(f.overlays[0], (150, 170), (200, 180))
    assert len(started) == 2
    f.set_tool("move")
    drag(f.overlays[0], (150, 150), (160, 160))
    drag(f.overlays[0], (500, 400), (600, 480))
    assert len(started) == 2


def test_marks_use_global_coordinates_on_the_second_screen(frame_for):
    f = frame_for([A, B], (B, (900, 50, 200, 150)), style=PENCIL)
    f.show()
    drag(f.overlays[1], (150, 100), (200, 120))           # 지역 → 전역 (950, 100)~(1000, 120)
    assert len(f.marks) == 1
    assert f.marks[0].points[0][0] >= 800 and f.marks[0].points[0] == (950, 100)
    assert f.rect == (900, 50, 200, 150)


def test_marks_stay_when_the_frame_moves_and_are_clipped_when_painted(frame_for):
    f = frame_for([A], (A, FRAME), style=PENCIL)
    f.show()
    drag(f.overlays[0], (150, 150), (220, 180))
    marks = f.marks
    assert is_mark_red(f.overlays[0].grab().toImage(), 185, 165)
    f.set_tool("move")
    drag(f.overlays[0], (250, 190), (550, 490))           # 틀을 (400, 400)으로
    assert f.rect == (400, 400, 200, 100) and f.marks == marks
    img = f.overlays[0].grab().toImage()
    assert alpha(img, 185, 165) == 0                                          # 옛 자리(이제 틀 밖)는 투명뿐


def test_marks_are_painted_inside_the_frame_in_their_colour(frame_for):
    f = frame_for([A], (A, FRAME), style=sm.Style("line", "#33aaff", 8))
    f.show()
    drag(f.overlays[0], (130, 150), (270, 150))
    assert len(f.marks) == 1
    img = f.overlays[0].grab().toImage()
    r, g, b = rgb(img, 200, 150)
    assert alpha(img, 200, 150) > 200 and abs(r - 0x33) < 20 and abs(g - 0xaa) < 20 and b > 230
    assert alpha(img, 200, 130) == 1                       # 선 밖의 틀 안은 그대로


def test_marks_of_another_screen_are_not_painted(frame_for):
    f = frame_for([A, B], (A, FRAME), style=PENCIL)
    f.show()
    drag(f.overlays[0], (150, 150), (220, 180))
    assert is_mark_red(f.overlays[0].grab().toImage(), 185, 165)
    f.set_tool("move")
    drag(f.overlays[0], (150, 120), (950, 120))           # 틀을 화면 B로 — 끌어서 (가운데가 B에 듦)
    assert f.spec == B and len(f.marks) == 1
    img = f.overlays[0].grab().toImage()
    assert alpha(img, 185, 165) == 0


def test_right_release_while_drawing_discards_only_that_stroke(frame_for):
    f = frame_for([A], (A, FRAME), style=PENCIL)
    f.show()
    drag(f.overlays[0], (150, 150), (220, 180))
    first = f.marks
    press(f.overlays[0], (150, 120))
    move(f.overlays[0], (200, 130))
    mouse(f.overlays[0], QEvent.MouseButtonPress, (200, 130), Qt.RightButton, Qt.LeftButton | Qt.RightButton)
    mouse(f.overlays[0], QEvent.MouseButtonRelease, (200, 130), Qt.RightButton, Qt.LeftButton)
    assert f.marks == first and frame_for.cancelled == [] and frame_for.menus == []
    move(f.overlays[0], (240, 140))
    release(f.overlays[0], (240, 140))
    assert f.marks == first and f.rect == FRAME and frame_for.cancelled == []


def test_right_click_with_marks_opens_the_menu_and_does_not_undo(frame_for):
    """Task 14 — 오른쪽 클릭은 더는 되돌리기가 아님: 표시가 그대로, 누를 때마다 문구 메뉴."""
    f = frame_for([A], (A, FRAME), style=PENCIL)
    f.show()
    drag(f.overlays[0], (150, 150), (220, 180))
    drag(f.overlays[0], (150, 120), (220, 130))
    assert len(f.marks) == 2
    marks = f.marks
    for _ in range(3):
        press(f.overlays[0], (200, 150), Qt.RightButton)
        release(f.overlays[0], (200, 150), Qt.RightButton)
    assert f.marks == marks and frame_for.cancelled == [] and frame_for.copied == []
    assert len(frame_for.menus) == 3
    assert all(o.isVisible() for o in f.overlays)
    key(f.overlays[0], Qt.Key_Escape, "\x1b")
    assert frame_for.cancelled == ["esc"]


def test_right_release_during_a_frame_drag_with_marks_drops_the_drag_and_keeps_the_marks(frame_for):
    f = frame_for([A], (A, FRAME), style=PENCIL)
    f.show()
    drag(f.overlays[0], (150, 150), (220, 180))
    f.set_tool("move")
    press(f.overlays[0], (250, 150))
    move(f.overlays[0], (270, 160))
    assert f.rect == (120, 110, 200, 100)
    mouse(f.overlays[0], QEvent.MouseButtonPress, (270, 160), Qt.RightButton, Qt.LeftButton | Qt.RightButton)
    mouse(f.overlays[0], QEvent.MouseButtonRelease, (270, 160), Qt.RightButton, Qt.LeftButton)
    assert len(f.marks) == 1 and frame_for.cancelled == [] and frame_for.menus == []   # 끌기만 놓음 — 되돌리지도 메뉴도 없음
    move(f.overlays[0], (400, 300))                       # 끌기는 버렸음
    release(f.overlays[0], (400, 300))
    assert f.rect == (120, 110, 200, 100) and frame_for.cancelled == [] and frame_for.copied == []


def test_double_click_inside_with_a_draw_tool_does_not_copy(frame_for):
    f = frame_for([A], (A, FRAME), style=PENCIL)
    f.show()
    mouse(f.overlays[0], QEvent.MouseButtonDblClick, (200, 150))
    release(f.overlays[0], (200, 150))
    assert frame_for.copied == []
    assert len(f.marks) == 1 and f.marks[0].points == ((200, 150),)
    f.set_tool("move")
    mouse(f.overlays[0], QEvent.MouseButtonDblClick, (200, 150))
    assert frame_for.copied == [(A, FRAME)]


def test_ctrl_z_undoes_and_other_modifier_keys_are_still_swallowed(frame_for):
    f = frame_for([A], (A, FRAME), style=PENCIL)
    f.show()
    drag(f.overlays[0], (150, 150), (220, 180))
    drag(f.overlays[0], (150, 120), (220, 130))
    first = f.marks[0]
    assert mod_key(f.overlays[0], Qt.Key_Z, "z", Qt.ControlModifier).isAccepted()
    assert f.marks == (first,)
    for k, text, mods in ((Qt.Key_S, "S", Qt.ControlModifier | Qt.ShiftModifier), (Qt.Key_Z, "z", Qt.AltModifier),
                          (Qt.Key_Z, "Z", Qt.ControlModifier | Qt.ShiftModifier), (Qt.Key_Z, "z", Qt.MetaModifier),
                          (Qt.Key_2, "2", Qt.ControlModifier)):      # Ctrl+S 하나만은 저장 (2026-12-16 — 아래 저장 시험)
        assert mod_key(f.overlays[0], k, text, mods).isAccepted()
    assert f.marks == (first,) and f.style == PENCIL
    assert frame_for.copied == [] and frame_for.saved == [] and frame_for.cancelled == []
    mod_key(f.overlays[0], Qt.Key_Z, "z", Qt.ControlModifier)
    assert f.marks == ()
    mod_key(f.overlays[0], Qt.Key_Z, "z", Qt.ControlModifier)     # 표시가 없으면 아무것도 (취소 아님)
    assert frame_for.cancelled == []


def test_number_keys_and_d_choose_tools_and_emit_style_changed(frame_for):
    f = frame_for([A], (A, FRAME))
    changed = []
    f.styleChanged.connect(changed.append)
    f.show()
    for k, text, tool in ((Qt.Key_2, "2", "pencil"), (Qt.Key_3, "3", "rect"), (Qt.Key_4, "4", "ellipse"),
                          (Qt.Key_5, "5", "line"), (Qt.Key_6, "6", "arrow"), (Qt.Key_1, "1", "move"),
                          (Qt.Key_D, "d", "pencil"), (Qt.Key_1, "1", "move"), (0, "ㅇ", "pencil")):
        assert key(f.overlays[0], k, text).isAccepted()
        assert f.style.tool == tool
    assert [s.tool for s in changed] == ["pencil", "rect", "ellipse", "line", "arrow", "move", "pencil", "move", "pencil"]
    assert all(isinstance(s, sm.Style) for s in changed)
    assert frame_for.copied == [] and frame_for.cancelled == [] and f.rect == FRAME


def test_escape_while_drawing_discards_the_stroke_and_then_cancels(frame_for):
    f = frame_for([A], (A, FRAME), style=PENCIL)
    f.show()
    drag(f.overlays[0], (150, 150), (220, 180))
    first = f.marks
    press(f.overlays[0], (150, 120))
    move(f.overlays[0], (200, 130))
    key(f.overlays[0], Qt.Key_Escape, "\x1b")
    assert f.rect == FRAME and f.marks == first and frame_for.cancelled == []
    release(f.overlays[0], (200, 130))
    assert f.marks == first
    key(f.overlays[0], Qt.Key_Escape, "\x1b")
    assert frame_for.cancelled == ["esc"]


def test_r_and_resize_keep_the_marks(frame_for):
    f = frame_for([A], (A, FRAME), style=PENCIL)
    f.show()
    drag(f.overlays[0], (150, 150), (220, 180))
    marks = f.marks
    drag(f.overlays[0], (300, 200), (350, 230))           # 손잡이 — 그리기 도구여도 크기 조절
    assert f.rect == (100, 100, 250, 130) and f.marks == marks
    key(f.overlays[0], Qt.Key_R, "r")
    assert f.rect == DEFAULT_RECT and f.marks == marks and f.style == PENCIL


def test_copy_finishes_an_unfinished_stroke_and_the_receiver_reads_it(frame_for):
    """복사(Enter)는 긋던 획을 마지막으로 받은 자리에서 끝낸 뒤 — 화면에 보이던 것이 그림에 (Ruling 16)."""
    f = frame_for([A], (A, FRAME), style=PENCIL)
    seen = []
    f.copyRequested.connect(lambda spec, rect: seen.append(f.marks))
    f.show()
    drag(f.overlays[0], (150, 150), (220, 180))
    first = f.marks
    press(f.overlays[0], (150, 120))
    move(f.overlays[0], (200, 130))
    key(f.overlays[0], Qt.Key_Return, "\r")
    assert frame_for.copied == [(A, FRAME)] and len(f.marks) == 2 and f.marks[0] == first[0]
    assert f.marks[1].points[0] == (150, 120) and f.marks[1].points[-1] == (200, 130)
    assert seen == [f.marks]                               # 받는 쪽이 신호 안에서 읽는 것도 끝낸 획까지
    release(f.overlays[0], (200, 130))
    assert len(f.marks) == 2


def test_request_copy_and_request_cancel(frame_for):
    f = frame_for([A], (A, FRAME))
    f.show()
    f.request_copy()
    assert frame_for.copied == [(A, FRAME)] and frame_for.cancelled == []
    g = frame_for([A], (A, FRAME))
    g.show()
    g.request_cancel()
    assert frame_for.cancelled == ["button"]
    g.request_cancel()
    f.request_copy()
    assert frame_for.cancelled == ["button"] and len(frame_for.copied) == 1


def test_set_tool_color_width_validate_and_emit(frame_for):
    f = frame_for([A], (A, FRAME))
    changed = []
    f.styleChanged.connect(changed.append)
    f.show()
    with pytest.raises(ValueError):
        f.set_tool("brush")
    with pytest.raises(ValueError):
        f.set_color("#000000")
    with pytest.raises(ValueError):
        f.set_width(5)
    assert f.style == sm.DEFAULT_STYLE and changed == []
    f.set_color("#33cc66")
    f.set_width(8)
    f.set_tool("arrow")
    assert f.style == sm.Style("arrow", "#33cc66", 8)
    assert changed == [sm.Style("move", "#33cc66", 4), sm.Style("move", "#33cc66", 8), sm.Style("arrow", "#33cc66", 8)]
    f.set_width(8)                                         # 같은 값은 바뀐 것이 아님
    assert len(changed) == 3
    drag(f.overlays[0], (150, 150), (220, 180))
    assert f.marks[0] == sm.Mark("arrow", "#33cc66", 8, ((150, 150), (220, 180)))


def test_marks_changed_reports_the_count(frame_for):
    f = frame_for([A], (A, FRAME), style=sm.Style("rect", "#ff3333", 4))
    counts = []
    f.marksChanged.connect(counts.append)
    f.show()
    drag(f.overlays[0], (150, 150), (220, 180))
    drag(f.overlays[0], (130, 120), (160, 140))
    assert counts == [1, 2]
    drag(f.overlays[0], (250, 190), (251, 191))           # 너무 작은 도형 — 버려져 수가 그대로 (표시의 선이 아닌 곳)
    assert counts == [1, 2] and len(f.marks) == 2
    assert f.undo() is True
    assert counts == [1, 2, 1]
    press(f.overlays[0], (200, 150), Qt.RightButton)           # 오른쪽 클릭은 되돌리지 않음 (Task 14 — 문구 메뉴)
    release(f.overlays[0], (200, 150), Qt.RightButton)
    assert counts == [1, 2, 1]
    assert f.undo() is True and counts == [1, 2, 1, 0]
    assert f.undo() is False and counts == [1, 2, 1, 0]


def test_pencil_move_updates_only_a_small_region(frame_for):
    f = frame_for([A], (A, FRAME), style=PENCIL)
    f.show()
    overlay = f.overlays[0]
    calls = []
    real_update = overlay.update
    overlay.update = lambda *args: (calls.append(args), real_update(*args))
    try:
        press(overlay, (150, 150))
        calls.clear()
        move(overlay, (160, 155))
        assert calls, "펜슬 움직임이 다시 그리기를 청하지 않음"
        area = overlay.width() * overlay.height()
        for args in calls:
            assert len(args) == 1, f"전체 다시 그리기: {args}"
            r = args[0]
            assert r.width() * r.height() < area / 10
            assert r.contains(QPoint(150, 150)) and r.contains(QPoint(160, 155))
        release(overlay, (160, 155))
    finally:
        del overlay.update


def test_pencil_move_on_the_second_screen_updates_local_coordinates(frame_for):
    """B(원점 800, 0)에서 그어도 다시 그릴 사각형은 그 창의 지역 좌표 — 전역 그대로면 엉뚱한 자리를 다시 그림."""
    f = frame_for([A, B], (B, (900, 50, 200, 150)), style=PENCIL)
    f.show()
    overlay = f.overlays[1]
    calls = []
    real_update = overlay.update
    overlay.update = lambda *args: (calls.append(args), real_update(*args))
    try:
        press(overlay, (150, 100))                          # 전역 (950, 100)
        calls.clear()
        move(overlay, (170, 110))
        assert calls, "펜슬 움직임이 다시 그리기를 청하지 않음"
        for args in calls:
            assert len(args) == 1, f"전체 다시 그리기: {args}"
            r = args[0]
            assert r.contains(QPoint(150, 100)) and r.contains(QPoint(170, 110)), r
        release(overlay, (170, 110))
    finally:
        del overlay.update


def test_r_while_drawing_drops_the_stroke_and_keeps_finished_marks(frame_for):
    f = frame_for([A], (A, FRAME), style=PENCIL)
    f.show()
    overlay = f.overlays[0]
    drag(overlay, (150, 150), (200, 170))
    finished = f.marks
    assert len(finished) == 1
    press(overlay, (120, 120))
    move(overlay, (180, 160))
    key(overlay, Qt.Key_R, "r")                               # 틀이 다른 자리로 — 그리던 획은 버림
    move(overlay, (190, 165))
    release(overlay, (190, 165))
    assert f.marks == finished and f.rect == DEFAULT_RECT


def test_input_after_copy_ignores_tools_and_undo(frame_for):
    f = frame_for([A], (A, FRAME), style=PENCIL)
    changed, counts = [], []
    f.styleChanged.connect(changed.append)
    f.marksChanged.connect(counts.append)
    f.show()
    drag(f.overlays[0], (150, 150), (220, 180))
    marks = f.marks
    f.request_copy()
    f.set_tool("rect")
    f.set_color("#ffffff")
    f.set_width(2)
    assert f.undo() is False
    key(f.overlays[0], Qt.Key_3, "3")
    mod_key(f.overlays[0], Qt.Key_Z, "z", Qt.ControlModifier)
    press(f.overlays[0], (200, 150), Qt.RightButton)
    release(f.overlays[0], (200, 150), Qt.RightButton)
    drag(f.overlays[0], (150, 120), (220, 130))
    assert f.style == PENCIL and f.marks == marks and changed == [] and counts == [1]
    assert len(frame_for.copied) == 1 and frame_for.cancelled == [] and frame_for.menus == []


# 그린 표시 고르기·옮기기·크기 바꾸기 -------------------------------------------------------------

RECT_TOOL = sm.Style("rect", "#ff3333", 4)
DRAWN = sm.Mark("rect", "#ff3333", 4, ((130, 120), (230, 180)))     # 아래 시험들이 그리는 사각형


def frame_with_rect(frame_for, style=RECT_TOOL):
    f = frame_for([A], (A, FRAME), style=RECT_TOOL)
    f.show()
    drag(f.overlays[0], (130, 120), (230, 180))
    assert f.marks == (DRAWN,)
    if style != RECT_TOOL:
        f.set_tool(style.tool)
    return f


def test_same_draw_tool_on_a_line_moves_the_mark(frame_for):
    f = frame_with_rect(frame_for)
    assert f.selected_mark is None
    drag(f.overlays[0], (180, 120), (200, 130))                     # 위 변을 눌러 (20, 10)
    assert f.marks == (sm.move_mark(DRAWN, 20, 10),) and f.rect == FRAME and f.selected_mark == 0


def test_move_tool_moves_a_mark_on_its_line_and_the_frame_elsewhere(frame_for):
    f = frame_with_rect(frame_for, sm.DEFAULT_STYLE)
    drag(f.overlays[0], (130, 150), (110, 160))                     # 왼쪽 변
    moved = sm.move_mark(DRAWN, -20, 10)
    assert f.marks == (moved,) and f.rect == FRAME and f.selected_mark == 0
    drag(f.overlays[0], (280, 110), (290, 120))                     # 선이 아닌 틀 안 → 틀이 옮겨짐
    assert f.rect == (110, 110, 200, 100) and f.marks == (moved,) and f.selected_mark is None


def test_pencil_tool_on_a_line_draws_a_new_stroke(frame_for):
    f = frame_with_rect(frame_for, PENCIL)
    drag(f.overlays[0], (180, 120), (200, 150))
    assert len(f.marks) == 2 and f.marks[0] == DRAWN and f.marks[1].tool == "pencil"
    assert f.selected_mark is None


def test_press_and_release_only_selects(frame_for):
    f = frame_with_rect(frame_for)
    press(f.overlays[0], (180, 120))
    release(f.overlays[0], (180, 120))
    assert f.selected_mark == 0 and f.marks == (DRAWN,)
    assert f.undo() is True
    assert f.marks == () and f.selected_mark is None


def test_handles_resize_a_rect_and_move_a_line_end(frame_for):
    f = frame_with_rect(frame_for)
    press(f.overlays[0], (180, 120)); release(f.overlays[0], (180, 120))    # 고름
    drag(f.overlays[0], (230, 180), (260, 190))                     # br 손잡이
    assert f.marks == (sm.Mark("rect", "#ff3333", 4, ((130, 120), (260, 190))),) and f.rect == FRAME
    f.set_tool("line")
    drag(f.overlays[0], (150, 150), (200, 160))
    line = f.marks[1]
    assert line.points == ((150, 150), (200, 160))
    drag(f.overlays[0], (175, 155), (175, 155))                     # 선을 눌러 고름
    assert f.selected_mark == 1
    drag(f.overlays[0], (200, 160), (220, 190))                     # end 손잡이
    assert f.marks[1].points == ((150, 150), (220, 190))


def test_inside_of_a_rect_draws_a_new_rect(frame_for):
    f = frame_with_rect(frame_for)
    drag(f.overlays[0], (160, 140), (200, 165))
    assert len(f.marks) == 2 and f.marks[0] == DRAWN
    assert f.marks[1] == sm.Mark("rect", "#ff3333", 4, ((160, 140), (200, 165)))


def test_escape_and_right_release_mid_edit_drop_only_the_drag(frame_for):
    f = frame_with_rect(frame_for)
    press(f.overlays[0], (180, 120))
    move(f.overlays[0], (220, 160))
    key(f.overlays[0], Qt.Key_Escape, "\x1b")
    assert f.marks == (DRAWN,) and frame_for.cancelled == [] and f.is_open and f.rect == FRAME
    move(f.overlays[0], (240, 170))                                 # 끌기는 버렸음
    release(f.overlays[0], (240, 170))
    assert f.marks == (DRAWN,)
    press(f.overlays[0], (180, 120))
    move(f.overlays[0], (220, 160))
    mouse(f.overlays[0], QEvent.MouseButtonPress, (220, 160), Qt.RightButton, Qt.LeftButton | Qt.RightButton)
    mouse(f.overlays[0], QEvent.MouseButtonRelease, (220, 160), Qt.RightButton, Qt.LeftButton)
    assert f.marks == (DRAWN,) and frame_for.cancelled == [] and f.is_open
    release(f.overlays[0], (220, 160))
    assert f.marks == (DRAWN,)


def test_undo_after_moving_goes_back_one_step_at_a_time(frame_for):
    f = frame_with_rect(frame_for)
    drag(f.overlays[0], (180, 120), (200, 130))
    mod_key(f.overlays[0], Qt.Key_Z, "z", Qt.ControlModifier)
    assert f.marks == (DRAWN,)
    mod_key(f.overlays[0], Qt.Key_Z, "z", Qt.ControlModifier)
    assert f.marks == ()
    mod_key(f.overlays[0], Qt.Key_Z, "z", Qt.ControlModifier)
    assert f.marks == () and frame_for.cancelled == []


def right_click(overlay, local):
    press(overlay, local, Qt.RightButton)
    release(overlay, local, Qt.RightButton)


def test_right_click_after_moving_keeps_the_moved_mark(frame_for):
    """Task 14 — 옮긴 뒤의 오른쪽 클릭은 되돌리지 않음 (되돌리기는 Ctrl+Z·단추)."""
    f = frame_with_rect(frame_for)
    drag(f.overlays[0], (180, 120), (200, 130))
    moved = f.marks
    right_click(f.overlays[0], (290, 190))
    right_click(f.overlays[0], (290, 190))
    assert f.marks == moved and frame_for.cancelled == [] and len(frame_for.menus) == 2
    assert f.undo() is True and f.marks == (DRAWN,)


def test_undo_mid_edit_drops_the_drag_and_says_true(frame_for):
    f = frame_with_rect(frame_for)
    press(f.overlays[0], (180, 120))
    move(f.overlays[0], (220, 160))
    assert f.undo() is True
    assert f.marks == (DRAWN,)
    release(f.overlays[0], (220, 160))
    assert f.marks == (DRAWN,)


def test_edits_do_not_emit_mark_started_or_marks_changed(frame_for):
    f = frame_for([A], (A, FRAME), style=RECT_TOOL)
    started, counts = [], []
    f.markStarted.connect(lambda: started.append(1))
    f.marksChanged.connect(counts.append)
    f.show()
    drag(f.overlays[0], (130, 120), (230, 180))
    assert started == [1] and counts == [1]
    drag(f.overlays[0], (180, 120), (200, 130))                     # 옮기기
    drag(f.overlays[0], (250, 190), (270, 200))                     # br 손잡이 (옮긴 뒤 (250, 190))
    assert started == [1] and counts == [1]
    assert f.undo() is True and counts == [1]                       # 모양 되돌리기 — 수는 그대로
    assert f.undo() is True and counts == [1]
    assert f.undo() is True and counts == [1, 0]


def test_edit_move_repaints_old_and_new_place(frame_for):
    f = frame_with_rect(frame_for)
    overlay = f.overlays[0]
    calls = []
    real_update = overlay.update
    overlay.update = lambda *args: (calls.append(args), real_update(*args))
    try:
        press(overlay, (180, 120))
        calls.clear()
        move(overlay, (190, 180))                                   # (10, 60)
        assert calls, "편집 움직임이 다시 그리기를 청하지 않음"
        for args in calls:
            assert len(args) == 1, f"전체 다시 그리기: {args}"
        r = calls[-1][0]
        for x, y in ((128, 118), (232, 182), (138, 178), (242, 242)):   # 옛 모양의 모서리·새 모양의 모서리
            assert r.contains(QPoint(x, y)), (r, x, y)
        release(overlay, (190, 180))
    finally:
        del overlay.update


def test_move_tool_double_click_on_a_mark_still_copies(frame_for):
    f = frame_with_rect(frame_for, sm.DEFAULT_STYLE)
    mouse(f.overlays[0], QEvent.MouseButtonDblClick, (180, 120))
    assert frame_for.copied == [(A, FRAME)] and f.marks == (DRAWN,)


def test_reset_drops_and_copy_finishes_a_drag_mid_edit(frame_for):
    f = frame_with_rect(frame_for)
    press(f.overlays[0], (180, 120))
    move(f.overlays[0], (220, 160))
    key(f.overlays[0], Qt.Key_R, "r")
    assert f.marks == (DRAWN,) and f.rect == DEFAULT_RECT
    release(f.overlays[0], (220, 160))
    assert f.marks == (DRAWN,)
    f.request_reset()
    g = frame_with_rect(frame_for)
    press(g.overlays[0], (180, 120))
    move(g.overlays[0], (220, 160))
    g.set_color("#ffcc00")
    yellow = DRAWN._replace(color="#ffcc00")               # 색 바뀜은 끌기를 버리고 고른 표시(끌던 것)에 색 (Task 16)
    assert g.marks == (yellow,)
    press(g.overlays[0], (180, 120))
    move(g.overlays[0], (220, 160))
    g.request_copy()                                       # 복사는 끌기를 끝낸 뒤 (Ruling 16) — R·색 바뀜은 버림
    assert g.marks == (sm.move_mark(yellow, 40, 40),) and len(frame_for.copied) == 1


# 놓음을 놓친 뒤의 누름 (Task 10 A1) — 마지막 자리에서 놓은 것으로 친 뒤 새 누름

def test_press_while_drawing_finishes_the_stroke_at_the_last_point(frame_for):
    f = frame_for([A], (A, FRAME), style=PENCIL)
    f.show()
    o = f.overlays[0]
    press(o, (150, 150)); move(o, (180, 160))
    press(o, (200, 120)); move(o, (240, 130)); release(o, (240, 130))
    assert len(f.marks) == 2
    assert f.marks[0].points[0] == (150, 150) and f.marks[0].points[-1] == (180, 160)
    assert f.marks[1].points[0] == (200, 120) and f.marks[1].points[-1] == (240, 130)
    assert frame_for.cancelled == [] and f.is_open


def test_press_while_editing_ends_the_edit_and_draws_anew(frame_for):
    f = frame_with_rect(frame_for)
    o = f.overlays[0]
    press(o, (180, 120)); move(o, (200, 130))            # 옮기는 중 (20, 10)
    press(o, (270, 140)); move(o, (290, 170)); release(o, (290, 170))   # 옮긴 표시의 선·손잡이가 아닌 곳
    assert f.marks[0] == sm.move_mark(DRAWN, 20, 10)
    assert f.marks[1] == sm.Mark("rect", "#ff3333", 4, ((270, 140), (290, 170)))
    assert frame_for.cancelled == []
    assert f.undo() is True and f.marks == (sm.move_mark(DRAWN, 20, 10),)
    assert f.undo() is True and f.marks == (DRAWN,)


def test_press_while_editing_with_move_tool_does_not_overlap_frame_drag(frame_for):
    f = frame_with_rect(frame_for, sm.DEFAULT_STYLE)
    o = f.overlays[0]
    press(o, (180, 120)); move(o, (200, 130))
    press(o, (280, 110)); move(o, (290, 120)); release(o, (290, 120))
    assert f.marks == (sm.move_mark(DRAWN, 20, 10),)
    assert f.rect == (110, 110, 200, 100)
    move(o, (350, 180))
    assert f.rect == (110, 110, 200, 100) and f.marks == (sm.move_mark(DRAWN, 20, 10),)
    assert frame_for.cancelled == []


def test_press_while_dragging_the_frame_ends_that_drag(frame_for):
    f = frame_for([A], (A, FRAME))
    f.show()
    o = f.overlays[0]
    press(o, (150, 150)); move(o, (170, 160))
    assert f.rect == (120, 110, 200, 100)
    press(o, (500, 400))                                  # 틀 밖 — 첫 끌기를 끝낼 뿐 새 영역은 없음
    move(o, (520, 160))                                   # 첫 끌기가 남아 있으면 틀이 또 옮겨짐
    release(o, (520, 160))
    assert f.rect == (120, 110, 200, 100)
    assert frame_for.cancelled == []


# 고른 표시 지우기 (Task 10 B) — Delete·Backspace·delete_selected

def select_drawn(f):
    press(f.overlays[0], (180, 120)); release(f.overlays[0], (180, 120))
    assert f.selected_mark == 0


@pytest.mark.parametrize("k", [Qt.Key_Delete, Qt.Key_Backspace])
def test_delete_keys_remove_the_selected_mark(frame_for, k):
    f = frame_with_rect(frame_for)
    key(f.overlays[0], k, "")                            # 고른 것 없음 — 아무 일 없음
    assert f.marks == (DRAWN,) and frame_for.cancelled == []
    select_drawn(f)
    key(f.overlays[0], k, "")
    assert f.marks == () and f.selected_mark is None and frame_for.cancelled == []


def test_delete_key_ignored_with_modifiers_autorepeat_and_mid_drag(frame_for):
    f = frame_with_rect(frame_for)
    select_drawn(f)
    mod_key(f.overlays[0], Qt.Key_Delete, "", Qt.ControlModifier)
    key(f.overlays[0], Qt.Key_Delete, "", autorepeat=True)
    assert f.marks == (DRAWN,)
    press(f.overlays[0], (180, 120)); move(f.overlays[0], (220, 160))
    assert f.delete_selected() is False
    key(f.overlays[0], Qt.Key_Delete, "")
    release(f.overlays[0], (220, 160))
    assert len(f.marks) == 1


def test_right_click_after_deleting_the_only_mark_does_not_bring_it_back(frame_for):
    f = frame_with_rect(frame_for)
    select_drawn(f)
    assert f.delete_selected() is True and f.marks == ()
    right_click(f.overlays[0], (290, 190))
    assert f.marks == () and frame_for.cancelled == [] and len(frame_for.menus) == 1
    assert f.undo() is True and f.marks == (DRAWN,)


def test_undo_and_selection_signals_only_on_change(frame_for):
    f = frame_for([A], (A, FRAME), style=RECT_TOOL)
    undos, sels, counts = [], [], []
    f.undoChanged.connect(undos.append)
    f.selectionChanged.connect(sels.append)
    f.marksChanged.connect(counts.append)
    f.show()
    drag(f.overlays[0], (130, 120), (230, 180))
    drag(f.overlays[0], (250, 140), (290, 180))
    assert undos == [True] and sels == [] and counts == [1, 2]
    select_drawn(f)
    select_drawn(f)                                      # 같은 표시 — 다시 내지 않음
    assert sels == [0]
    f.delete_selected()
    assert sels == [0, None] and counts == [1, 2, 1] and undos == [True]
    f.undo(); f.undo(); f.undo()
    assert undos == [True, False] and counts == [1, 2, 1, 2, 1, 0]


def test_delete_repaints_the_mark_and_its_handles(frame_for):
    f = frame_with_rect(frame_for)
    select_drawn(f)
    overlay = f.overlays[0]
    calls = []
    real_update = overlay.update
    overlay.update = lambda *args: (calls.append(args), real_update(*args))
    try:
        f.delete_selected()
        assert calls and all(len(a) == 1 for a in calls)
        r = calls[-1][0]
        for x, y in ((124, 114), (236, 186)):            # 손잡이 바깥 모서리까지
            assert r.contains(QPoint(x, y)), (r, x, y)
    finally:
        del overlay.update


# 지우개 도구 (Task 10 C)

ERASER = sm.Style("eraser", "#ff3333", 4)


@pytest.mark.parametrize("k,text", [(Qt.Key_7, "7"), (Qt.Key_E, "e"), (0, "ㄷ")])
def test_eraser_keys_choose_the_eraser(frame_for, k, text):
    f = frame_for([A], (A, FRAME))
    f.show()
    key(f.overlays[0], k, text)
    assert f.style.tool == "eraser"


def frame_with_two_marks(frame_for):
    f = frame_with_rect(frame_for)
    drag(f.overlays[0], (250, 130), (290, 190))
    assert len(f.marks) == 2
    second = f.marks[1]
    f.set_tool("eraser")
    return f, second


LINE_TOOL = sm.Style("line", "#ff3333", 2)
LONG = sm.Mark("line", "#ff3333", 2, ((110, 150), (290, 150)))


def frame_with_line(frame_for):
    f = frame_for([A], (A, FRAME), style=LINE_TOOL)
    f.show()
    drag(f.overlays[0], (110, 150), (290, 150))
    assert f.marks == (LONG,)
    f.set_tool("eraser")
    return f


def test_eraser_drag_cuts_a_line_and_undo_brings_the_line_back(frame_for):
    f = frame_with_line(frame_for)
    started, counts, undos = [], [], []
    f.markStarted.connect(lambda: started.append(1))
    f.marksChanged.connect(counts.append)
    f.undoChanged.connect(undos.append)
    o = f.overlays[0]
    press(o, (200, 130)); move(o, (200, 170)); release(o, (200, 170))
    assert len(f.marks) == 2 and all(m.tool == "pencil" for m in f.marks)
    assert started == [] and counts == [2] and undos == [] and f.rect == FRAME
    assert f.undo() is True and f.marks == (LONG,) and f.marks[0].tool == "line" and counts == [2, 1]


def test_eraser_does_not_select_or_move(frame_for):
    f = frame_with_rect(frame_for)
    f.set_tool("eraser")
    o = f.overlays[0]
    press(o, (160, 150)); move(o, (200, 160)); release(o, (200, 160))   # 안쪽 빈 곳 — 안 닿음
    assert f.marks == (DRAWN,) and f.selected_mark is None and f.rect == FRAME


@pytest.mark.parametrize("how", ["esc", "right", "undo"])
def test_eraser_drag_dropped_mid_way_restores(frame_for, how):
    f = frame_with_line(frame_for)
    counts = []
    f.marksChanged.connect(counts.append)
    o = f.overlays[0]
    press(o, (200, 130)); move(o, (200, 170))
    assert len(f.marks) == 2
    if how == "esc":
        key(o, Qt.Key_Escape, "\x1b")
    elif how == "right":
        mouse(o, QEvent.MouseButtonPress, (200, 170), Qt.RightButton, Qt.LeftButton | Qt.RightButton)
        mouse(o, QEvent.MouseButtonRelease, (200, 170), Qt.RightButton, Qt.LeftButton)
    else:
        assert f.undo() is True
    assert f.marks == (LONG,) and frame_for.cancelled == [] and counts == [2, 1]
    move(o, (150, 170)); release(o, (150, 170))
    assert f.marks == (LONG,)
    assert f.undo() is True and f.marks == ()                # 버린 끌기는 기록을 남기지 않음


def test_press_while_erasing_ends_the_erase_drag(frame_for):
    f = frame_with_line(frame_for)
    o = f.overlays[0]
    press(o, (200, 130)); move(o, (200, 170))
    press(o, (150, 130)); move(o, (150, 170)); release(o, (150, 170))   # 놓음을 놓친 누름
    assert len(f.marks) == 3 and frame_for.cancelled == []
    assert f.undo() is True and len(f.marks) == 2
    assert f.undo() is True and f.marks == (LONG,)


def test_eraser_double_click_is_a_press_not_a_copy(frame_for):
    f = frame_with_rect(frame_for)
    f.set_tool("eraser")
    mouse(f.overlays[0], QEvent.MouseButtonDblClick, (180, 120))
    release(f.overlays[0], (180, 120))
    assert frame_for.copied == [] and f.marks != (DRAWN,) and f.marks[0].tool == "pencil"


def test_cut_rectangle_piece_is_a_pencil_mark_that_can_be_moved(frame_for):
    f = frame_with_rect(frame_for)
    f.set_tool("eraser")
    o = f.overlays[0]
    press(o, (180, 105)); move(o, (180, 135)); release(o, (180, 135))   # 위 변의 가운데
    assert len(f.marks) == 1 and f.marks[0].tool == "pencil"
    piece = f.marks[0]
    f.set_tool("move")
    drag(o, (130, 150), (140, 160))                                    # 왼쪽 변을 끌어 옮김
    assert f.marks == (sm.move_mark(piece, 10, 10),) and f.rect == FRAME


# 지우개 동그라미 (Task 11 B)

def update_spy(overlay):
    calls = []
    real = overlay.update
    overlay.update = lambda *args: (calls.append(args), real(*args))
    return calls


def test_eraser_ring_follows_the_pointer_without_pressing(frame_for):
    f = frame_with_line(frame_for)
    o = f.overlays[0]
    assert f.eraser_ring is None
    calls = update_spy(o)
    try:
        move(o, (180, 120), Qt.NoButton)
        assert f.eraser_ring == (180, 120) and f.marks == (LONG,)
        calls.clear()
        move(o, (230, 170), Qt.NoButton)
        assert f.eraser_ring == (230, 170)
        r = sm.ERASE_RADIUS[f.style.width]
        assert calls and all(len(a) == 1 for a in calls)
        union = calls[0][0]
        for a in calls[1:]:
            union = union.united(a[0])
        for x, y in ((180 - r - 1, 120), (180 + r + 1, 120), (230 - r - 1, 170), (230 + r + 1, 170)):
            assert union.contains(QPoint(x, y)), (union, x, y)
    finally:
        del o.update
    image = o.grab().toImage()
    ring = [QColor.fromRgba(image.pixel(230 + dx, 170)) for dx in (r - 1, r, r + 1)]
    assert any(c.red() > 150 and c.green() > 150 and c.blue() > 150 and c.alpha() > 150 for c in ring)


def test_no_eraser_ring_for_other_tools_or_outside_or_after_hiding(frame_for):
    f = frame_with_line(frame_for)
    o = f.overlays[0]
    move(o, (500, 400), Qt.NoButton)                       # 틀 밖
    assert f.eraser_ring is None
    move(o, (180, 120), Qt.NoButton)
    QApplication.sendEvent(o, QEvent(QEvent.Leave))         # 포인터가 틀 창을 떠남
    assert f.eraser_ring is None
    move(o, (180, 120), Qt.NoButton)
    f.set_tool("rect")
    assert f.eraser_ring is None
    f.set_tool("eraser")
    move(o, (180, 120), Qt.NoButton)
    f.hide_overlays()
    assert f.eraser_ring is None


def test_eraser_ring_goes_away_when_the_pointer_enters_the_toolbar(frame_for):
    f = frame_with_line(frame_for)
    o = f.overlays[0]
    move(o, (180, 120), Qt.NoButton)
    bar = [b for b in o.children() if b.objectName() == "shotToolbar"][0]
    QApplication.sendEvent(bar, QEvent(QEvent.Enter))
    assert f.eraser_ring is None


def test_hover_with_other_tools_changes_nothing_and_repaints_nothing(frame_for):
    """추적이 꺼진 창에는 Qt가 단추 없는 움직임을 건네지 않으므로 처리기를 직접 불러 제품 코드에 닿게 함(펜·타블렛의 단추 없는 움직임)."""
    for style in (sm.DEFAULT_STYLE, PENCIL, RECT_TOOL):
        f = frame_for([A], (A, FRAME), style=style)
        f.show()
        o = f.overlays[0]
        assert not o.hasMouseTracking()
        calls = update_spy(o)
        try:
            for p in ((150, 150), (200, 160), (500, 400)):
                o.mouseMoveEvent(QMouseEvent(QEvent.MouseMove, QPoint(*p), Qt.NoButton, Qt.NoButton, Qt.NoModifier))
            assert calls == [] and f.rect == FRAME and f.marks == () and f.eraser_ring is None
        finally:
            del o.update
        f.close(immediate=True)


def test_last_point_for_a_missed_release_is_not_moved_by_hover(frame_for):
    """마우스 추적(지우개 도구)이 켜져도 '놓음을 놓친 누름'의 마지막 자리는 끌기 중의 마지막 자리 — 떠도는 움직임(_hover)은 바꾸지 않음."""
    f = frame_with_two_lines(frame_for)
    o = f.overlays[0]
    press(o, (150, 120)); move(o, (150, 140))             # 위 선을 지우는 끌기 — 마지막 자리 (150, 140)
    cut = f.marks
    move(o, (200, 180), Qt.NoButton)                       # 아래 선 위로 떠돎 — 마지막 자리가 바뀌면 다음 누름이 아래 선까지 지움
    assert f._last == (150, 140)
    press(o, (200, 155)); release(o, (200, 155))
    assert f.marks == cut


# Task 11 A — 더블클릭으로 온 놓친 놓음, undoChanged의 가드

def test_double_click_while_editing_finishes_the_edit_before_copying(frame_for):
    f = frame_with_rect(frame_for, sm.DEFAULT_STYLE)
    o = f.overlays[0]
    press(o, (180, 120)); move(o, (200, 130))             # 표시를 옮기는 중 — 놓음을 잃음
    mouse(o, QEvent.MouseButtonDblClick, (200, 130))       # 둘째 누름이 더블클릭으로만 옴
    assert frame_for.copied == [(A, FRAME)]
    assert f.marks == (sm.move_mark(DRAWN, 20, 10),)       # 복사된 표시는 끌기가 끝난 자리


def test_undo_changed_slot_failure_is_reported_and_cancels(frame_for):
    frame_for.expect_errors = True
    f = frame_for([A], (A, FRAME), style=RECT_TOOL)
    f.show()
    bar = [b for b in f.overlays[0].children() if b.objectName() == "shotToolbar"][0]

    def boom(_value):
        raise RuntimeError("일부러")
    bar.set_can_undo = boom
    drag(f.overlays[0], (130, 120), (230, 180))
    assert frame_for.errors.reports and frame_for.cancelled == ["error"]


# Task 11 고침 — 지우개 도구의 떠도는 움직임(Ruling 15), 낡은 동그라미, 마우스 추적

TWO_LINES = (sm.Mark("line", "#ff3333", 2, ((110, 130), (290, 130))), sm.Mark("line", "#ff3333", 2, ((110, 180), (290, 180))))


def frame_with_two_lines(frame_for):
    f = frame_for([A], (A, FRAME), style=LINE_TOOL)
    f.show()
    for m in TWO_LINES:
        drag(f.overlays[0], m.points[0], m.points[1])
    assert f.marks == TWO_LINES
    f.set_tool("eraser")
    return f


def test_hover_without_left_button_does_not_continue_an_erase_drag(frame_for):
    f = frame_with_two_lines(frame_for)
    o = f.overlays[0]
    press(o, (150, 120)); move(o, (150, 140))             # 위 선을 지우는 끌기 — 놓음을 잃음
    cut = f.marks
    assert len(cut) == 3 and cut[-1] == TWO_LINES[1]
    move(o, (250, 180), Qt.NoButton)                       # 누르지 않고 아래 선 위로 떠돎
    assert f.marks == cut and f.eraser_ring == (250, 180)
    press(o, (200, 155)); release(o, (200, 155))           # 다음 누름(두 선에서 멂) — 앞 끌기는 (150, 140)에서 끝남
    assert f.marks == cut                                  # 떠돈 자리(250, 180)에서 끝났다면 아래 선이 잘렸을 것
    assert f.undo() is True and f.marks == TWO_LINES       # 앞 끌기가 한 단계


def test_hover_without_left_button_does_not_continue_a_frame_drag_with_the_eraser(frame_for):
    f = frame_for([A], (A, FRAME), style=sm.Style("eraser", "#ff3333", 4))
    f.show()
    o = f.overlays[0]
    press(o, (300, 200)); move(o, (320, 210))              # 틀의 br 손잡이를 끄는 중 — 놓음을 잃음
    assert f.rect == (100, 100, 220, 110)
    move(o, (400, 300), Qt.NoButton)
    assert f.rect == (100, 100, 220, 110)
    press(o, (500, 450)); release(o, (500, 450))           # 다음 누름 — 앞 끌기는 (320, 210)에서 끝남
    assert f.rect == (100, 100, 220, 110)


def test_without_tracking_moves_continue_a_drag_whatever_the_buttons(frame_for):
    """다른 도구(추적 꺼짐) — 끌기 중의 움직임은 buttons()를 보지 않음('끌기 상태는 누름~놓음으로만').
    추적이 꺼진 창에는 Qt(notify)가 단추 없는 움직임을 아예 건네지 않으므로 처리기를 직접 부름(펜·타블렛이 단추 상태 없이 보내는 경우)."""
    f = frame_for([A], (A, FRAME))
    f.show()
    o = f.overlays[0]
    assert not o.hasMouseTracking()
    press(o, (150, 150))
    o.mouseMoveEvent(QMouseEvent(QEvent.MouseMove, QPoint(170, 160), Qt.NoButton, Qt.NoButton, Qt.NoModifier))
    assert f.rect == (120, 110, 200, 100)
    release(o, (170, 160))


def test_ring_outside_the_changed_frame_is_dropped(frame_for):
    f = frame_with_line(frame_for)
    o = f.overlays[0]
    move(o, (280, 190), Qt.NoButton)
    assert f.eraser_ring == (280, 190)
    key(o, Qt.Key_R, "r")                                  # 틀이 DEFAULT_RECT로 — 그 자리는 틀 밖
    assert f.eraser_ring is None
    f2 = frame_for([A], (A, (0, 0, 300, 200)), style=sm.Style("eraser", "#ff3333", 4))
    f2.show()
    o2 = f2.overlays[0]
    move(o2, (50, 50), Qt.NoButton)
    key(o2, Qt.Key_R, "r")                                 # DEFAULT_RECT (10, 10, 100, 80)도 그 자리를 품음 — 그대로
    assert f2.rect == DEFAULT_RECT and f2.eraser_ring == (50, 50)


def test_mouse_tracking_is_on_only_with_the_eraser(frame_for):
    f = frame_for([A, B], (A, FRAME))
    f.show()

    def tracking():
        return [o.hasMouseTracking() for o in f.overlays]
    assert tracking() == [False, False]
    key(f.overlays[0], Qt.Key_7, "7")
    assert tracking() == [True, True]
    key(f.overlays[0], Qt.Key_D, "d")
    assert tracking() == [False, False]
    key(f.overlays[0], 0, "ㄷ")
    assert tracking() == [True, True]
    bar = [b for b in f.overlays[0].children() if b.objectName() == "shotToolbar"][0]
    from PyQt5.QtWidgets import QToolButton
    QTest.mouseClick(bar.findChild(QToolButton, "shotTool_rect"), Qt.LeftButton)
    assert tracking() == [False, False]
    f.set_tool("eraser")
    assert tracking() == [True, True]
    f.set_tool("move")
    assert tracking() == [False, False]
    g = frame_for([A], (A, FRAME), style=PENCIL)
    g.show()
    assert [o.hasMouseTracking() for o in g.overlays] == [False]


# 최종 리뷰 고침 — 복사는 진행 중인 것을 끝낸 뒤(F1, Ruling 16), 모양이 바뀌면 marksChanged(F3)

def test_copy_button_while_moving_a_mark_copies_the_moved_mark(frame_for):
    f = frame_with_rect(frame_for)
    o = f.overlays[0]
    press(o, (180, 120)); move(o, (200, 130))
    bar = [b for b in o.children() if b.objectName() == "shotToolbar"][0]
    from PyQt5.QtWidgets import QToolButton
    QTest.mouseClick(bar.findChild(QToolButton, "shotCopy"), Qt.LeftButton)
    assert frame_for.copied == [(A, FRAME)] and f.marks == (sm.move_mark(DRAWN, 20, 10),)


def test_enter_while_erasing_copies_the_erased_state(frame_for):
    f = frame_with_line(frame_for)
    o = f.overlays[0]
    press(o, (200, 130)); move(o, (200, 170))
    pieces = f.marks
    assert len(pieces) == 2
    key(o, Qt.Key_Return, "\r")
    assert frame_for.copied == [(A, FRAME)] and f.marks == pieces


def test_enter_while_drawing_a_tiny_shape_copies_no_mark(frame_for):
    f = frame_for([A], (A, FRAME), style=RECT_TOOL)
    f.show()
    o = f.overlays[0]
    press(o, (150, 150)); move(o, (151, 151))
    key(o, Qt.Key_Return, "\r")
    assert frame_for.copied == [(A, FRAME)] and f.marks == ()


def test_tool_key_mid_erase_restores_and_reports_the_count(frame_for):
    f = frame_with_line(frame_for)
    counts = []
    f.marksChanged.connect(counts.append)
    o = f.overlays[0]
    press(o, (200, 130)); move(o, (200, 170))
    assert counts == [2]
    key(o, Qt.Key_1, "1")                                  # 도구가 바뀜 — 끌기를 버리고 되살림
    assert f.marks == (LONG,) and counts == [2, 1]


def test_partial_repaint_keeps_marks_outside_the_area(frame_for):
    """부분 다시 그리기는 닿는 표시만 그림(최종 리뷰 F2) — 다시 그린 자리 밖의 표시는 지워지지 않고 남음."""
    f = frame_for([A], (A, (0, 0, 800, 600)), style=sm.Style("line", "#33cc66", 4))
    f.show()
    o = f.overlays[0]
    for y in (100, 300, 500):
        drag(o, (100, y), (300, y))
    image = o.grab().toImage()                             # 한 번 전부 그린 그림 위에
    painter = QPainter(image)                              # Qt의 부분 다시 그리기처럼 — 그 사각형으로 자르고 그 사각형만 넘김
    try:
        painter.setClipRect(QRect(150, 280, 40, 40))
        f._paint(0, painter, o.width(), o.height(), (150, 280, 40, 40))
    finally:
        painter.end()
    for x, y in ((200, 100), (170, 300), (200, 300), (200, 500)):   # (170, 300)은 다시 그린 자리 안
        c = QColor.fromRgba(image.pixel(x, y))
        assert (c.red(), c.green(), c.blue()) == (0x33, 0xcc, 0x66), (x, y, c.name())


# 오른쪽 클릭 = 수정 문구 넣기 (Task 14) --------------------------------------------------------------

from PyQt5.QtWidgets import QInputDialog, QMenu  # noqa: E402
from PyQt5.QtGui import QWindow  # noqa: E402

from yesoncheck import screenshot_markup as markup  # noqa: E402


def menu_texts(menu):
    return [None if a.isSeparator() else a.text() for a in menu.actions()]


def phrase_action(menu, text):
    found = [a for a in menu.actions() if not a.isSeparator() and a.text() == text]
    assert len(found) == 1, text
    return found[0]


def expected_text_mark(phrase, at, rect, color="#ff3333", width=4):
    return sm.Mark("text", color, width, sm.place_text(at, markup.text_box_size(phrase, width), rect), text=phrase)


def test_right_click_inside_opens_the_phrase_menu_at_that_place(frame_for):
    f = frame_for([A, B], (B, (900, 100, 300, 200)), style=PENCIL)
    f.show()
    right_click(f.overlays[1], (200, 150))                     # 전역 (1000, 150)
    assert len(frame_for.menus) == 1
    menu, point = frame_for.menus[0]
    assert point == (1000, 150) and f.phrase_menu is menu
    assert isinstance(menu, QMenu) and menu.parent() is f.overlays[1]
    assert menu_texts(menu) == list(sm.PHRASES) + [None, ui_text.text("shot.phrase.custom")]
    assert f.marks == () and frame_for.cancelled == []


def test_right_click_outside_the_frame_opens_nothing(frame_for):
    f = frame_for([A, B], (A, FRAME), style=PENCIL)
    f.show()
    right_click(f.overlays[0], (50, 50))
    right_click(f.overlays[1], (100, 100))
    assert frame_for.menus == [] and f.phrase_menu is None and frame_for.cancelled == []


def test_choosing_a_phrase_places_a_text_mark_next_to_the_click(frame_for):
    f = frame_for([A], (A, FRAME), style=sm.Style("rect", "#33cc66", 8))
    counts, undos = [], []
    f.marksChanged.connect(counts.append)
    f.undoChanged.connect(undos.append)
    f.show()
    right_click(f.overlays[0], (150, 140))
    menu, _ = frame_for.menus[0]
    phrase_action(menu, "하이라이트 빠짐").trigger()
    assert f.marks == (expected_text_mark("하이라이트 빠짐", (150, 140), FRAME, "#33cc66", 8),)
    assert counts == [1] and undos == [True] and f.phrase_menu is None
    assert f.undo() is True and f.marks == () and counts == [1, 0]


def test_text_near_the_frame_edge_is_pushed_inside(frame_for):
    f = frame_for([A], (A, FRAME), style=PENCIL)
    f.show()
    right_click(f.overlays[0], (295, 198))
    phrase_action(frame_for.menus[0][0], "이지인아웃추가").trigger()
    (x0, y0), (x1, y1) = f.marks[0].points
    assert x1 <= 300 and y1 <= 200 and x0 >= 100 and y0 >= 100
    assert f.marks[0] == expected_text_mark("이지인아웃추가", (295, 198), FRAME)


def test_style_is_the_one_when_the_menu_opened_and_placed_text_keeps_it(frame_for):
    f = frame_for([A], (A, FRAME), style=PENCIL)
    f.show()
    right_click(f.overlays[0], (150, 140))
    f.set_color("#ffcc00")                                    # 메뉴를 띄운 뒤 바꿈 — 띄운 때의 색
    f.set_width(2)
    phrase_action(frame_for.menus[0][0], "멀티팬").trigger()
    placed = f.marks[0]
    assert placed == expected_text_mark("멀티팬", (150, 140), FRAME, "#ff3333", 4)
    f.set_color("#33aaff")
    f.set_width(8)
    assert f.marks == (placed,)


def test_custom_phrase_asks_after_the_menu_closes_and_places_stripped_text(frame_for):
    f = frame_for([A], (A, FRAME), style=PENCIL)
    f.show()
    frame_for.answers = ["  수정 바람  "]
    right_click(f.overlays[0], (150, 140))
    phrase_action(frame_for.menus[0][0], ui_text.text("shot.phrase.custom")).trigger()
    assert frame_for.asks == [] and f.marks == ()             # 다음 이벤트 차례에
    assert wait_until(lambda: frame_for.asks == [(150, 140)])
    assert wait_until(lambda: len(f.marks) == 1)
    assert f.marks[0] == expected_text_mark("수정 바람", (150, 140), FRAME)


def test_focus_signals_during_the_frames_own_custom_text_ask_never_hide_the_frame(frame_for, qapp):
    """틀 자신의 직접 입력 창(모달)이 떠 있는 동안 다른 앱으로 가도(포커스 None 포함) 틀은 비지 않고 입력한 글은 살아남음 —
    그 창이 끝나면 예외도 끝."""
    f = frame_for([A], (A, FRAME), style=PENCIL)
    f.show()
    seen = []

    def ask(point):
        f.modal_open = lambda: True
        qapp.focusWindowChanged.emit(None)
        qapp.focusWindowChanged.emit(QWindow())
        seen.append(f.is_away)
        return "수정 바람"

    f.ask_phrase_text = ask
    right_click(f.overlays[0], (150, 140))
    phrase_action(frame_for.menus[0][0], ui_text.text("shot.phrase.custom")).trigger()
    assert wait_until(lambda: len(f.marks) == 1)
    assert seen == [False] and not f.is_away
    assert f.marks[0] == expected_text_mark("수정 바람", (150, 140), FRAME)
    qapp.focusWindowChanged.emit(None)                        # 입력이 끝났으니 모달이 있으면 다시 비움
    assert f.is_away and f.away_reason == "modal"


@pytest.mark.parametrize("answer", [None, "", "   "])
def test_custom_phrase_cancelled_or_empty_places_nothing(frame_for, answer):
    f = frame_for([A], (A, FRAME), style=PENCIL)
    counts = []
    f.marksChanged.connect(counts.append)
    f.show()
    frame_for.answers = [answer]
    right_click(f.overlays[0], (150, 140))
    phrase_action(frame_for.menus[0][0], ui_text.text("shot.phrase.custom")).trigger()
    assert wait_until(lambda: frame_for.asks == [(150, 140)])
    QTest.qWait(30)
    assert f.marks == () and counts == [] and frame_for.cancelled == [] and f.is_open


@pytest.mark.parametrize("how", ["cancel", "away"])
def test_custom_phrase_answered_after_the_frame_was_cancelled_places_nothing(frame_for, qapp, how):
    """입력 창이 떠 있는 동안 틀이 취소되거나(취소 단추) 비면(오류·권한 등) 늦게 온 글은 넣지 않음."""
    f = frame_for([A], (A, FRAME), style=PENCIL)
    f.show()

    def ask(point):
        if how == "cancel":
            f.request_cancel()
        else:
            f.go_away("error")     # 입력 창이 떠 있는 동안 틀이 비움(권한·오류 등)
        return "늦은 글"

    f.ask_phrase_text = ask
    right_click(f.overlays[0], (150, 140))
    phrase_action(frame_for.menus[0][0], ui_text.text("shot.phrase.custom")).trigger()
    if how == "cancel":
        assert wait_until(lambda: frame_for.cancelled == ["button"])
    else:
        assert wait_until(lambda: f.is_away) and frame_for.cancelled == []
    QTest.qWait(30)
    assert f.marks == ()


def test_focus_going_to_the_menu_or_the_dialog_does_not_cancel(frame_for, qapp):
    """메뉴·입력 창은 틀 창의 자식 창 — 그 창(과 그 창의 자식 창)의 transientParent를 따라가면 틀 창. 진짜 창을 만들면(winId) 형제
    위젯까지 네이티브 창이 되어 다른 포커스 신호가 섞이므로 transientParent만 정한 QWindow로 봄 (진짜 popup은 아래 시험)."""
    f = frame_for([A], (A, FRAME), style=PENCIL)
    f.show()
    menu_window = QWindow()
    menu_window.setTransientParent(f.overlays[0].windowHandle())
    nested = QWindow()
    nested.setTransientParent(menu_window)
    qapp.focusWindowChanged.emit(menu_window)
    qapp.focusWindowChanged.emit(nested)
    assert frame_for.cancelled == [] and not f.is_away
    f.modal_open = lambda: True                               # 모달이 떠 있어도 틀의 자식 창으로 간 포커스는 비움이 아님
    qapp.focusWindowChanged.emit(menu_window)
    qapp.focusWindowChanged.emit(nested)
    assert not f.is_away
    f.modal_open = lambda: False
    stranger = QWindow()
    qapp.focusWindowChanged.emit(stranger)                    # 모달이 없으면 낯선 창으로 가도 그대로
    assert not f.is_away and frame_for.cancelled == []
    f.modal_open = lambda: True
    qapp.focusWindowChanged.emit(stranger)                    # 모달이 있으면 비움
    assert f.is_away and f.away_reason == "modal" and frame_for.cancelled == []


@pytest.mark.parametrize("how", ["esc", "away", "hide", "close"])
def test_the_menu_is_closed_whenever_the_frame_goes(frame_for, qapp, how):
    f = frame_for([A], (A, FRAME), style=PENCIL)
    f.show()
    right_click(f.overlays[0], (150, 140))
    menu = frame_for.menus[0][0]
    if how == "esc":
        key(f.overlays[0], Qt.Key_Escape, "\x1b")
        assert frame_for.cancelled == ["esc"]
    elif how == "away":
        go_modal(f, qapp)
        assert f.is_away
    elif how == "hide":
        f.hide_overlays()
    else:
        f.close()
    assert f.phrase_menu is None
    assert sip.isdeleted(menu) or not menu.isVisible()
    QTest.qWait(20)
    assert sip.isdeleted(menu)


def test_text_mark_moves_with_a_drag_inside_its_box_and_erases_whole(frame_for):
    f = frame_for([A], (A, FRAME), style=sm.DEFAULT_STYLE)
    f.show()
    right_click(f.overlays[0], (150, 140))
    phrase_action(frame_for.menus[0][0], "바이팩").trigger()
    placed = f.marks[0]
    (x0, y0), (x1, y1) = placed.points
    middle = (int((x0 + x1) / 2), int((y0 + y1) / 2))
    drag(f.overlays[0], middle, (middle[0] + 20, middle[1] + 10))
    assert f.marks == (sm.move_mark(placed, 20, 10),) and f.rect == FRAME and f.selected_mark == 0
    f.set_tool("eraser")
    drag(f.overlays[0], (middle[0] + 20, 112), (middle[0] + 20, 188))    # 상자를 세로로 가로지름 (틀 손잡이는 피함)
    assert f.marks == ()


def test_phrase_slot_error_is_reported_and_cancels(frame_for, monkeypatch):
    frame_for.expect_errors = True
    f = frame_for([A], (A, FRAME), style=PENCIL)
    f.show()
    right_click(f.overlays[0], (150, 140))

    def broken(_text, _width):
        raise RuntimeError("글자 재기 실패")

    monkeypatch.setattr(screenshot_frame.markup, "text_box_size", broken)
    phrase_action(frame_for.menus[0][0], "컬러팝업").trigger()
    assert len(frame_for.errors.reports) == 1 and frame_for.cancelled == ["error"]
    assert f.marks == ()


class _FakeDialog(QInputDialog):
    """기본 입력 창 시험용 — exec_를 띄우지 않고 정해 둔 일을 함."""
    plan = None
    seen = []

    def exec_(self):
        _FakeDialog.seen.append((self.windowTitle(), self.labelText(), self.parent()))
        return _FakeDialog.plan(self)

    def reject(self):
        _FakeDialog.seen.append("reject")
        super().reject()


def test_default_dialog_returns_the_text_or_none(frame_for, monkeypatch):
    patch_frame_global(monkeypatch, "QInputDialog", _FakeDialog)
    f = frame_for([A], (A, FRAME), style=PENCIL)
    f.show()
    _FakeDialog.seen = []

    def accept(dialog):
        dialog.setTextValue("직접 쓴 글")
        return QInputDialog.Accepted

    _FakeDialog.plan = accept
    assert f._dialog_phrase_text((150, 140)) == "직접 쓴 글"
    assert _FakeDialog.seen[0] == (ui_text.text("shot.phrase.ask.title"), ui_text.text("shot.phrase.ask.label"),
                                   f.overlays[0])
    _FakeDialog.plan = lambda dialog: QInputDialog.Rejected
    assert f._dialog_phrase_text((150, 140)) is None


def test_default_dialog_is_rejected_when_the_frame_is_cancelled(frame_for, qapp, monkeypatch):
    patch_frame_global(monkeypatch, "QInputDialog", _FakeDialog)
    f = frame_for([A], (A, FRAME), style=PENCIL)
    f.show()
    _FakeDialog.seen = []

    def cancel_frame(dialog):
        dialog.setTextValue("글")
        f.request_cancel()
        return dialog.result()

    _FakeDialog.plan = cancel_frame
    assert f._dialog_phrase_text((150, 140)) is None
    assert "reject" in _FakeDialog.seen and frame_for.cancelled == ["button"]
    g = frame_for([A], (A, FRAME), style=PENCIL)               # 비움(이 앱의 모달이 떠서 — _dialog_phrase_text를 직접 불러 그 동안의 go_away를 만듦)도 입력 창을 닫음
    g.show()
    _FakeDialog.seen = []

    def switch_app(dialog):
        dialog.setTextValue("글")
        go_modal(g, qapp)
        return dialog.result()

    _FakeDialog.plan = switch_app
    assert g._dialog_phrase_text((150, 140)) is None
    assert "reject" in _FakeDialog.seen and g.is_away and frame_for.cancelled == ["button"]


@pytest.mark.skipif(sys.platform == "win32",
                    reason="Windows의 화면 없는(offscreen) CI에서 진짜 팝업 창을 띄우면 그 자리에서 죽은 적이 있음(QMessageBox) — 띄우지 않음")
def test_real_popup_shows_the_menu_and_closes_with_the_frame(frame_for, qapp):
    f = frame_for([A], (A, FRAME), style=PENCIL)
    f.show_phrase_menu = f._popup_phrase_menu
    f.show()
    right_click(f.overlays[0], (150, 140))
    menu = f.phrase_menu
    assert menu is not None and wait_until(menu.isVisible)
    QTest.qWait(30)
    assert frame_for.cancelled == [] and not f.is_away        # 메뉴가 떠서 포커스가 옮겨도 취소·비움이 아님
    go_modal(f, qapp)  # 비움도 메뉴를 닫음
    assert f.is_away and f.phrase_menu is None and not menu.isVisible()
    f.activate()
    right_click(f.overlays[0], (150, 140))
    menu = f.phrase_menu
    assert menu is not None and wait_until(menu.isVisible)
    f.request_cancel()
    assert frame_for.cancelled == ["button"] and f.phrase_menu is None and not menu.isVisible()


def test_real_menu_signal_order_hide_first_then_trigger_still_places_text(frame_for):
    """진짜 QMenu는 aboutToHide가 먼저, triggered가 나중 — 메뉴가 숨어도 띄운 때의 자리·색·굵기를 잃지 않음 (문구와 직접 입력 둘 다)."""
    f = frame_for([A], (A, FRAME), style=PENCIL)
    f.show()
    right_click(f.overlays[0], (150, 140))
    menu = frame_for.menus[0][0]
    menu.aboutToHide.emit()
    phrase_action(menu, "그림자 빠짐").trigger()
    assert f.marks == (expected_text_mark("그림자 빠짐", (150, 140), FRAME),)
    frame_for.answers = ["직접 쓴 수정"]
    right_click(f.overlays[0], (160, 170))
    menu = frame_for.menus[1][0]
    menu.aboutToHide.emit()
    phrase_action(menu, ui_text.text("shot.phrase.custom")).trigger()
    assert wait_until(lambda: len(f.marks) == 2)
    assert frame_for.asks == [(160, 170)]
    assert f.marks[1] == expected_text_mark("직접 쓴 수정", (160, 170), FRAME)
    assert frame_for.cancelled == []


# 넣은 글자의 크기 바꾸기 — 모서리 손잡이 (Task 15) ----------------------------------------------------------

def placed_text(frame_for, style, phrase="바이팩", at=(150, 140)):
    """그 도구로 틀을 띄워 at에 문구를 넣고 상자 한가운데를 눌렀다 떼어 고름 — (틀, 넣은 표시, 오른쪽 아래 손잡이의 정수 자리)."""
    f = frame_for([A], (A, FRAME), style=style)
    f.show()
    right_click(f.overlays[0], at)
    phrase_action(frame_for.menus[-1][0], phrase).trigger()
    placed = f.marks[0]
    (x0, y0), (x1, y1) = placed.points
    middle = (int((x0 + x1) / 2), int((y0 + y1) / 2))
    press(f.overlays[0], middle)
    release(f.overlays[0], middle)
    assert f.selected_mark == 0 and f.marks == (placed,)
    return f, placed, (int(round(x1)), int(round(y1)))


@pytest.mark.parametrize("style", [sm.DEFAULT_STYLE, RECT_TOOL], ids=["move", "rect"])
def test_dragging_a_selected_text_corner_resizes_it_and_ctrl_z_brings_the_size_back(frame_for, style):
    f, placed, corner = placed_text(frame_for, style)
    target = (corner[0] + 40, corner[1] + 30)
    drag(f.overlays[0], corner, target)
    grown = sm.resize_mark(placed, "br", target)
    assert f.marks == (grown,) and f.selected_mark == 0 and f.rect == FRAME
    (gx0, gy0), (gx1, gy1) = grown.points
    (x0, y0), (x1, y1) = placed.points
    assert (gx0, gy0) == (x0, y0) and gy1 - gy0 > (y1 - y0) * 1.5 and gx1 - gx0 > (x1 - x0) * 1.5     # 왼쪽 위 고정·커짐
    assert frame_for.cancelled == []
    mod_key(f.overlays[0], Qt.Key_Z, "z", Qt.ControlModifier)
    assert f.marks == (placed,)                                       # 되돌리기 한 단계 = 원래 크기
    mod_key(f.overlays[0], Qt.Key_Z, "z", Qt.ControlModifier)
    assert f.marks == ()                                              # 그 앞 단계 = 글자를 넣기 전


def test_escape_while_resizing_a_text_keeps_its_size(frame_for):
    f, placed, corner = placed_text(frame_for, sm.DEFAULT_STYLE)
    press(f.overlays[0], corner)
    move(f.overlays[0], (corner[0] + 40, corner[1] + 30))
    assert f._layer.editing and f._layer._shown(0) == sm.resize_mark(placed, "br", (corner[0] + 40, corner[1] + 30))   # 화면에는 끄는 중의 큰 상자
    key(f.overlays[0], Qt.Key_Escape, "\x1b")
    assert f.marks == (placed,) and f.is_open and frame_for.cancelled == [] and f.selected_mark == 0
    move(f.overlays[0], (corner[0] + 60, corner[1] + 40))             # 끌기는 버렸음
    release(f.overlays[0], (corner[0] + 60, corner[1] + 40))
    assert f.marks == (placed,)


def test_a_wobble_within_click_slop_on_a_text_corner_changes_nothing(frame_for):
    f, placed, corner = placed_text(frame_for, sm.DEFAULT_STYLE)
    press(f.overlays[0], corner)
    move(f.overlays[0], (corner[0] + sr.CLICK_SLOP, corner[1] - sr.CLICK_SLOP))
    release(f.overlays[0], (corner[0] + sr.CLICK_SLOP, corner[1] - sr.CLICK_SLOP))
    assert f.marks == (placed,) and f.selected_mark == 0
    assert f.undo() is True and f.marks == ()                         # 되돌릴 것은 글자 넣기 한 단계뿐


def test_pencil_on_a_text_corner_draws_a_new_stroke(frame_for):
    f, placed, corner = placed_text(frame_for, sm.DEFAULT_STYLE)
    f.set_tool("pencil")
    drag(f.overlays[0], corner, (corner[0] + 40, corner[1] + 30))
    assert len(f.marks) == 2 and f.marks[0] == placed and f.marks[1].tool == "pencil"
    assert f.selected_mark is None


# 고른 표시의 색 바꾸기 — 도구 줄의 색 단추 (Task 16, Ruling 24) ----------------------------------------------

def color_button(f, color):
    """틀이 있는 화면 창의 도구 줄에서 그 색의 단추(진짜 QToolButton)."""
    from PyQt5.QtWidgets import QToolButton
    from yesoncheck import screenshot_toolbar
    (bar,) = f.overlays[0].findChildren(screenshot_toolbar.MarkToolbar)
    return bar.findChild(QToolButton, f"shotColor_{sm.COLORS.index(color)}")


def test_color_button_recolors_the_selected_text_and_ctrl_z_brings_the_old_color_back(frame_for):
    f, placed, _ = placed_text(frame_for, sm.DEFAULT_STYLE)                 # 빨간 글자를 넣고 고름
    styles = []
    f.styleChanged.connect(styles.append)
    color_button(f, "#33aaff").click()                                      # buttonClicked → colorChosen 길까지
    blue = placed._replace(color="#33aaff")
    assert f.marks == (blue,) and f.selected_mark == 0
    assert f.style == sm.Style("move", "#33aaff", 4) and styles == [f.style]  # 다음 표시의 색도 — 도구 줄도 따라감
    assert color_button(f, "#33aaff").isChecked() and frame_for.cancelled == []
    mod_key(f.overlays[0], Qt.Key_Z, "z", Qt.ControlModifier)
    assert f.marks == (placed,)                                            # 되돌리기 한 단계 = 옛 색
    mod_key(f.overlays[0], Qt.Key_Z, "z", Qt.ControlModifier)
    assert f.marks == ()                                                   # 그 앞 단계 = 글자를 넣기 전


def test_pressing_the_already_checked_color_button_recolors_the_selected_mark(frame_for):
    f = frame_for([A], (A, FRAME), style=sm.Style("move", "#33aaff", 4))
    f.show()
    right_click(f.overlays[0], (150, 140))
    phrase_action(frame_for.menus[-1][0], "바이팩").trigger()
    blue = f.marks[0]
    assert blue.color == "#33aaff"
    f.set_color("#ff3333")                                                 # 고른 것이 없을 때 — 다음 표시의 색만
    assert f.marks == (blue,) and color_button(f, "#ff3333").isChecked()
    (x0, y0), (x1, y1) = blue.points
    middle = (int((x0 + x1) / 2), int((y0 + y1) / 2))
    press(f.overlays[0], middle)
    release(f.overlays[0], middle)
    assert f.selected_mark == 0
    styles = []
    f.styleChanged.connect(styles.append)
    color_button(f, "#ff3333").click()                                     # 이미 눌려 있는 단추를 다시 누름
    assert f.marks == (blue._replace(color="#ff3333"),) and f.selected_mark == 0
    assert styles == [] and color_button(f, "#ff3333").isChecked()         # 모양은 그대로 — styleChanged 없음
    mod_key(f.overlays[0], Qt.Key_Z, "z", Qt.ControlModifier)
    assert f.marks == (blue,)


def test_color_button_recolors_a_selected_shape_and_repaints_only_around_it(frame_for):
    f = frame_with_rect(frame_for, sm.DEFAULT_STYLE)
    press(f.overlays[0], (180, 120))                                       # 윗변을 눌러 고름
    release(f.overlays[0], (180, 120))
    assert f.selected_mark == 0
    overlay = f.overlays[0]
    calls = []
    real_update = overlay.update
    overlay.update = lambda *args: (calls.append(args), real_update(*args))
    try:
        color_button(f, "#ffcc00").click()
    finally:
        del overlay.update
    assert f.marks == (DRAWN._replace(color="#ffcc00"),) and f.style.color == "#ffcc00"
    assert calls and all(len(args) == 1 for args in calls), calls          # 부분 다시 그리기
    assert any(all(args[0].contains(QPoint(x, y)) for x, y in ((128, 118), (232, 182))) for args in calls)
    mod_key(f.overlays[0], Qt.Key_Z, "z", Qt.ControlModifier)
    assert f.marks == (DRAWN,)


def test_recoloring_emits_undo_changed_before_style_changed(frame_for):
    f = frame_for([A], (A, FRAME))
    f.show()
    f._layer.marks.append(DRAWN)                       # 되돌리기 기록이 없는 표시 하나 — 색 바꾸기가 첫 단계가 되게
    f._repaint()
    press(f.overlays[0], (180, 120))
    release(f.overlays[0], (180, 120))
    assert f.selected_mark == 0 and not f._layer.can_undo
    order = []
    f.undoChanged.connect(lambda can: order.append(("undo", can)))
    f.styleChanged.connect(lambda style: order.append(("style", style)))
    f.marksChanged.connect(lambda count: order.append(("count", count)))
    color_button(f, "#33cc66").click()
    assert order == [("undo", True), ("style", sm.Style("move", "#33cc66", 4))]   # 표시 수는 그대로 — marksChanged 없음
    assert f.marks == (DRAWN._replace(color="#33cc66"),)


def test_width_button_does_not_recolor_or_resize_the_selected_mark(frame_for):
    f, placed, _ = placed_text(frame_for, sm.DEFAULT_STYLE)
    f.set_width(8)
    f.set_tool("rect")
    assert f.marks == (placed,) and f.selected_mark == 0
    assert f.undo() is True and f.marks == ()                              # 되돌릴 것은 글자 넣기 한 단계뿐


# 고른 도형·펜슬의 굵기 바꾸기 — 도구 줄의 굵기 단추 (Task 17) ---------------------------------------------

def width_button(f, width):
    """틀이 있는 화면 창의 도구 줄에서 그 굵기의 단추(진짜 QToolButton)."""
    from PyQt5.QtWidgets import QToolButton
    from yesoncheck import screenshot_toolbar
    (bar,) = f.overlays[0].findChildren(screenshot_toolbar.MarkToolbar)
    return bar.findChild(QToolButton, f"shotWidth_{width}")


def update_calls(overlay):
    """overlay.update 호출을 적는 목록과 되돌리는 함수."""
    calls = []
    real_update = overlay.update
    overlay.update = lambda *args: (calls.append(args), real_update(*args))
    return calls, lambda: delattr(overlay, "update")


def test_width_button_rewidths_the_selected_shape_and_ctrl_z_brings_the_old_width_back(frame_for):
    f = frame_with_rect(frame_for, sm.DEFAULT_STYLE)                      # 굵기 4 사각형, 옮기기 도구
    press(f.overlays[0], (180, 120))
    release(f.overlays[0], (180, 120))
    assert f.selected_mark == 0
    styles = []
    f.styleChanged.connect(styles.append)
    calls, restore = update_calls(f.overlays[0])
    try:
        width_button(f, 8).click()                                         # buttonClicked → widthChosen 길까지
    finally:
        restore()
    thick = DRAWN._replace(width=8)
    assert f.marks == (thick,) and f.selected_mark == 0
    assert f.style == sm.Style("move", "#ff3333", 8) and styles == [f.style] and width_button(f, 8).isChecked()
    assert calls and all(len(args) == 1 for args in calls), calls          # 부분 다시 그리기 — 굵어진 둘레까지
    x, y, w, h = sm.mark_rect(thick)
    assert any(args[0].contains(QRect(x, y, w, h)) for args in calls), (calls, (x, y, w, h))
    mod_key(f.overlays[0], Qt.Key_Z, "z", Qt.ControlModifier)
    assert f.marks == (DRAWN,)                                             # 되돌리기 한 단계 = 옛 굵기


def test_pressing_the_already_checked_width_button_rewidths_the_selected_shape(frame_for):
    f = frame_for([A], (A, FRAME), style=sm.Style("rect", "#ff3333", 8))
    f.show()
    drag(f.overlays[0], (130, 120), (230, 180))
    thick = DRAWN._replace(width=8)
    assert f.marks == (thick,)
    f.set_width(4)                                                         # 고른 것이 없을 때 — 다음 표시의 굵기만
    f.set_tool("move")
    assert f.marks == (thick,) and width_button(f, 4).isChecked()
    press(f.overlays[0], (180, 120))
    release(f.overlays[0], (180, 120))
    assert f.selected_mark == 0
    styles = []
    f.styleChanged.connect(styles.append)
    calls, restore = update_calls(f.overlays[0])
    try:
        width_button(f, 4).click()                                         # 이미 눌려 있는 단추를 다시 누름
    finally:
        restore()
    assert f.marks == (DRAWN,) and f.selected_mark == 0
    assert styles == [] and width_button(f, 4).isChecked()                 # 모양은 그대로 — styleChanged 없음
    x, y, w, h = sm.mark_rect(thick)
    assert any(args[0].contains(QRect(x, y, w, h)) for args in calls)     # 가늘어져도 옛 둘레까지 지움
    mod_key(f.overlays[0], Qt.Key_Z, "z", Qt.ControlModifier)
    assert f.marks == (thick,)


def test_rewidthing_emits_undo_changed_before_style_changed(frame_for):
    f = frame_for([A], (A, FRAME))
    f.show()
    f._layer.marks.append(DRAWN)                       # 되돌리기 기록이 없는 표시 하나 — 굵기 바꾸기가 첫 단계가 되게
    f._repaint()
    press(f.overlays[0], (180, 120))
    release(f.overlays[0], (180, 120))
    assert f.selected_mark == 0 and not f._layer.can_undo
    order = []
    f.undoChanged.connect(lambda can: order.append(("undo", can)))
    f.styleChanged.connect(lambda style: order.append(("style", style)))
    f.marksChanged.connect(lambda count: order.append(("count", count)))
    width_button(f, 2).click()
    assert order == [("undo", True), ("style", sm.Style("move", "#ff3333", 2))]   # 표시 수는 그대로 — marksChanged 없음
    assert f.marks == (DRAWN._replace(width=2),)


def test_width_button_on_a_selected_text_changes_only_the_next_text_size(frame_for):
    f, placed, _ = placed_text(frame_for, sm.DEFAULT_STYLE)
    order = []
    f.undoChanged.connect(lambda can: order.append(("undo", can)))
    f.styleChanged.connect(lambda style: order.append(("style", style)))
    calls, restore = update_calls(f.overlays[0])
    try:
        width_button(f, 8).click()
        width_button(f, 8).click()                                         # 다시 눌러도
    finally:
        restore()
    assert f.marks == (placed,) and f.selected_mark == 0                   # 글자는 그대로 (크기는 모서리 손잡이로)
    assert order == [("style", sm.Style("move", "#ff3333", 8))] and calls == []   # 다시 그리기·되돌리기 단계 없음
    assert f.undo() is True and f.marks == ()                              # 되돌릴 것은 글자 넣기 한 단계뿐


# 복사·저장·끌기 뒤에도 남는 틀 — 바쁨·다시 보임·비움·되살림 (2026-12-16) ------------------------------------------

from PyQt5.QtWidgets import QLabel, QToolButton  # noqa: E402

from yesoncheck import screenshot_toolbar  # noqa: E402


def press_key(overlay, k, text=""):
    QApplication.sendEvent(overlay, QKeyEvent(QEvent.KeyPress, k, Qt.NoModifier, text))


def active_overlay(frame):
    return frame.overlays[frame.screens.index(frame.spec)]


def open_with_a_mark(frame_for):
    """펜슬로 그은 표시 하나가 있는 틀 (A, FRAME)."""
    f = frame_for([A], (A, FRAME), style=PENCIL)
    f.show()
    drag(f.overlays[0], (150, 150), (220, 180))
    assert len(f.marks) == 1
    return f


def toolbar_of(f):
    (bar,) = [b for o in f.overlays for b in o.findChildren(screenshot_toolbar.MarkToolbar)]
    return bar


def test_copy_does_not_finish_the_frame_and_show_again_takes_input(frame_for):
    f = open_with_a_mark(frame_for)
    f.request_copy()
    assert f.is_busy and frame_for.copied
    f.hide_overlays()                                       # 부른 쪽이 찍는 동안 숨김
    press_key(active_overlay(f), Qt.Key_Return); assert len(frame_for.copied) == 1   # 바쁨 — 무시
    f.show_again()
    assert not f.is_busy and len(f.marks) == 1 and all(o.isVisible() and o.windowOpacity() == 1.0 for o in f.overlays)
    assert f.is_open and not f.is_away and frame_for.cancelled == []
    press_key(active_overlay(f), Qt.Key_Return); assert len(frame_for.copied) == 2


def test_save_and_drag_requests_emit_spec_and_rect(frame_for):
    f = open_with_a_mark(frame_for)
    f.request_save()
    assert frame_for.saved == [(A, FRAME)] and f.is_busy
    f.request_save()                                        # 바쁨 — 겹치지 않음
    f.request_drag()
    f.request_copy()
    assert frame_for.saved == [(A, FRAME)] and frame_for.dragged == [] and frame_for.copied == []
    f.show_again()
    f.request_drag()
    assert frame_for.dragged == [(A, FRAME)] and f.is_busy
    assert frame_for.copied == [] and frame_for.cancelled == []


def test_ctrl_s_saves_and_plain_s_copies(frame_for):
    f = frame_for([A], (A, FRAME))
    f.show()
    assert mod_key(f.overlays[0], Qt.Key_S, "s", Qt.ControlModifier).isAccepted()     # Mac ⌘S
    assert frame_for.saved == [(A, FRAME)] and frame_for.copied == []
    f.show_again()
    key(f.overlays[0], Qt.Key_S, "s")
    assert frame_for.copied == [(A, FRAME)] and len(frame_for.saved) == 1
    f.show_again()
    for k, text, mods in ((Qt.Key_S, "s", Qt.MetaModifier), (Qt.Key_S, "s", Qt.AltModifier),
                          (Qt.Key_S, "S", Qt.ControlModifier | Qt.ShiftModifier), (Qt.Key_Return, "\r", Qt.ControlModifier),
                          (Qt.Key_R, "r", Qt.ControlModifier)):
        assert mod_key(f.overlays[0], k, text, mods).isAccepted()
    assert len(frame_for.saved) == 1 and len(frame_for.copied) == 1 and not f.is_busy and f.rect == FRAME


def test_ctrl_s_while_drawing_finishes_the_stroke_first(frame_for):
    f = frame_for([A], (A, FRAME), style=PENCIL)
    seen = []
    f.saveRequested.connect(lambda spec, rect: seen.append(f.marks))
    f.show()
    press(f.overlays[0], (150, 120))
    move(f.overlays[0], (200, 130))
    mod_key(f.overlays[0], Qt.Key_S, "s", Qt.ControlModifier)
    assert len(seen) == 1 and len(seen[0]) == 1
    assert seen[0][0].points[0] == (150, 120) and seen[0][0].points[-1] == (200, 130)
    release(f.overlays[0], (200, 130))
    assert f.marks == seen[0]


def test_toolbar_drag_and_save_buttons_reach_the_frame(frame_for):
    f = open_with_a_mark(frame_for)
    bar = toolbar_of(f)
    drag_button = bar.findChild(QToolButton, "shotDrag")
    assert f.drag_source() is drag_button
    QTest.mousePress(drag_button, Qt.LeftButton)            # 누르는 순간 (움직임을 기다리지 않음)
    assert frame_for.dragged == [(A, FRAME)] and f.is_busy and drag_button.isDown()
    f.show_again()
    assert not drag_button.isDown()                         # 끌기 뒤 눌린 채 남지 않음
    bar.findChild(QToolButton, "shotSave").click()
    assert frame_for.saved == [(A, FRAME)] and frame_for.copied == [] and frame_for.cancelled == []


def test_fade_keeps_overlays_shown_but_invisible(frame_for):
    f = open_with_a_mark(frame_for)
    f.request_drag()
    f.fade_overlays()
    assert all(o.isVisible() and o.windowOpacity() == 0.0 for o in f.overlays)
    f.show_again()
    assert all(o.isVisible() and o.windowOpacity() == 1.0 for o in f.overlays)


def test_a_modal_hides_the_frame_and_it_comes_back_without_taking_focus(frame_for, qapp, capsys):
    f = open_with_a_mark(frame_for)
    calls = []
    f.activate = lambda: calls.append("activate")
    f.modal_open = lambda: True
    qapp.focusWindowChanged.emit(QWindow())
    assert f.is_away and f.away_reason == "modal" and not any(o.isVisible() for o in f.overlays)
    assert len(f.marks) == 1 and frame_for.cancelled == []
    f.modal_open = lambda: False
    qapp.focusWindowChanged.emit(QWindow())
    assert not f.is_away and all(o.isVisible() and o.windowOpacity() == 1.0 for o in f.overlays)
    assert calls == []                                       # 되살림은 포커스를 뺏지 않음
    out = capsys.readouterr().out
    assert "[스크린샷] 틀 비움 (modal)" in out and "[스크린샷] 틀 되살림" in out


def test_focus_none_with_a_modal_open_hides_the_frame(frame_for, qapp):
    f = open_with_a_mark(frame_for)
    qapp.focusWindowChanged.emit(None)
    assert not f.is_away                                     # 모달 없이 앱 밖 — 그대로
    f.modal_open = lambda: True
    qapp.focusWindowChanged.emit(None)                       # Mac 네이티브 파일 대화 모양
    assert f.is_away and f.away_reason == "modal"
    f.modal_open = lambda: False
    qapp.focusWindowChanged.emit(None)
    assert not f.is_away


def test_error_away_does_not_come_back_on_focus(frame_for, qapp):
    f = open_with_a_mark(frame_for)
    f.request_copy(); f.hide_overlays(); f.go_away("error")
    qapp.focusWindowChanged.emit(QWindow())
    assert f.is_away and f.away_reason == "error"
    f.activate()
    assert not f.is_away


def test_go_away_for_error_keeps_marks_and_waits_for_activate(frame_for, qapp):
    f = open_with_a_mark(frame_for)
    marks = f.marks
    with pytest.raises(ValueError):
        f.go_away("lunch")
    f.request_copy()
    f.hide_overlays()
    f.go_away("error")
    assert f.is_away and f.away_reason == "error" and not f.is_busy and f.marks == marks
    assert not any(o.isVisible() for o in f.overlays) and frame_for.cancelled == []
    qapp.focusWindowChanged.emit(QWindow())
    assert f.is_away and f.away_reason == "error"
    f.activate()
    assert not f.is_away and all(o.isVisible() and o.windowOpacity() == 1.0 for o in f.overlays)
    assert f.marks == marks
    press_key(active_overlay(f), Qt.Key_Return)
    assert len(frame_for.copied) == 2


def test_app_state_and_focus_are_ignored_while_busy(frame_for, qapp):
    f = open_with_a_mark(frame_for)
    f.request_copy()
    f.hide_overlays()
    f.modal_open = lambda: True
    qapp.focusWindowChanged.emit(QWindow())
    assert f.is_busy and not f.is_away and frame_for.cancelled == []     # 바쁜 동안은 모달이어도 비우지 않음
    assert not any(o.isVisible() for o in f.overlays)
    f.modal_open = lambda: False
    f.show_again()
    assert not f.is_away and active_overlay(f).isVisible()
    qapp.applicationStateChanged.emit(Qt.ApplicationInactive)   # 앱 상태는 더 이상 듣지 않음 — 그대로
    assert not f.is_away
    f.modal_open = lambda: True
    qapp.focusWindowChanged.emit(QWindow())                     # 숨기기가 신호를 끊지 않았음 — 바쁨이 끝나면 다시 들음
    assert f.is_away and f.away_reason == "modal"


def test_show_again_while_app_inactive_shows_without_activating(frame_for):
    f = open_with_a_mark(frame_for); f.request_copy(); f.hide_overlays()
    calls = []
    f.activate = lambda: calls.append("activate")
    f.app_state = lambda: Qt.ApplicationInactive
    f.show_again()
    assert not f.is_away and not f.is_busy and calls == []
    assert all(o.isVisible() and o.windowOpacity() == 1.0 for o in f.overlays)


def test_show_again_while_app_active_activates(frame_for):
    f = open_with_a_mark(frame_for); f.request_copy(); f.hide_overlays()
    calls = []
    f.activate = lambda: calls.append("activate")
    f.app_state = lambda: Qt.ApplicationActive
    f.show_again()
    assert calls == ["activate"]


def test_press_on_the_frame_makes_it_active_again(frame_for):
    f = frame_for([A], (A, (100, 100, 200, 100)))
    parent = f_parent(frame_for, f)
    parent.show()
    f.show()
    parent.activateWindow()
    assert wait_until(lambda: parent.isActiveWindow()) and f.overlays[0].isVisible()
    press(f.overlays[0], (150, 150)); release(f.overlays[0], (150, 150))
    assert wait_until(lambda: f.overlays[0].isActiveWindow())


def test_screens_change_while_busy_cancels_at_show_again(frame_for, qapp):
    f = open_with_a_mark(frame_for); f.request_copy()
    qapp.screenAdded.emit(qapp.primaryScreen())
    assert frame_for.cancelled == []
    f.show_again()
    assert frame_for.cancelled == ["screens_changed"]


def test_screens_change_while_busy_cancels_when_it_goes_away(frame_for, qapp):
    """바쁨이 비움으로 끝나도(찍기 오류·권한) 미뤄 둔 화면 바뀜은 그 자리에서 취소 — 사라진 화면에 되살리지 않게."""
    f = open_with_a_mark(frame_for); f.request_copy()
    qapp.screenRemoved.emit(qapp.primaryScreen())
    f.go_away("error")
    assert frame_for.cancelled == ["screens_changed"] and not f.is_away


def test_screens_change_while_away_cancels(frame_for, qapp):
    f = open_with_a_mark(frame_for)
    go_modal(f, qapp)
    assert f.is_away
    qapp.screenAdded.emit(qapp.primaryScreen())
    assert frame_for.cancelled == ["screens_changed"]
    f.modal_open = lambda: False
    qapp.focusWindowChanged.emit(None)                          # 취소된 틀은 되살리지 않음
    assert not any(o.isVisible() for o in f.overlays)


def test_going_away_mid_stroke_keeps_the_stroke(frame_for, qapp):
    f = open_with_a_mark(frame_for)
    press(f.overlays[0], (150, 120))
    move(f.overlays[0], (200, 130))
    go_modal(f, qapp)
    assert f.is_away and len(f.marks) == 2
    assert f.marks[1].points[0] == (150, 120) and f.marks[1].points[-1] == (200, 130)
    release(f.overlays[0], (230, 160))
    assert len(f.marks) == 2 and f.marks[1].points[-1] == (200, 130)


def test_going_away_mid_frame_drag_ends_the_drag_there(frame_for, qapp):
    f = frame_for([A], (A, FRAME))
    f.show()
    press(f.overlays[0], (150, 150))
    move(f.overlays[0], (170, 160))
    go_modal(f, qapp)
    assert f.is_away and f.rect == (120, 110, 200, 100)
    f.activate()
    move(f.overlays[0], (300, 300))                         # 끌기는 끝났음
    assert f.rect == (120, 110, 200, 100)


def test_going_away_closes_the_phrase_menu(frame_for, qapp):
    f = open_with_a_mark(frame_for)
    right_click(f.overlays[0], (150, 140))
    menu = frame_for.menus[0][0]
    go_modal(f, qapp)
    assert f.is_away and f.phrase_menu is None
    assert sip.isdeleted(menu) or not menu.isVisible()
    assert wait_until(lambda: sip.isdeleted(menu))


def test_show_note_and_save_folder_reach_the_toolbar(frame_for):
    f = frame_for([A], (A, FRAME))
    f.set_save_folder("/first/yesoncheck_screenshot")           # 도구 줄을 만들기 전에 불러도
    f.show()
    bar = toolbar_of(f)
    save = bar.findChild(QToolButton, "shotSave")
    assert save.toolTip() == ui_text.text("shot.save", folder="/first/yesoncheck_screenshot")
    f.set_save_folder("/second/yesoncheck_screenshot")
    assert save.toolTip() == ui_text.text("shot.save", folder="/second/yesoncheck_screenshot")
    hint = bar.findChild(QLabel, "shotHint")
    f.show_note("저장됨: clip_f12.png", 3000)
    assert note_of(f).text() == "저장됨: clip_f12.png" and note_of(f).isVisible()
    assert hint.text() == f.hint_text()            # 크기 글은 그대로 — 잠깐 글은 옆의 따로 된 라벨


def button_places(bar):
    """도구 줄 단추마다 화면(전역) 위의 사각형 — 이름 → (x, y, w, h)."""
    places = {}
    for b in bar.findChildren(QToolButton):
        top_left = b.mapToGlobal(QPoint(0, 0))
        places[b.objectName()] = (top_left.x(), top_left.y(), b.width(), b.height())
    assert len(places) >= 20
    return places


def note_of(f):
    (note,) = [n for o in f.overlays for n in o.findChildren(QLabel, "shotNote")]
    return note


def assert_note_beside_bar_inside_screen(f, bar, text):
    """잠깐 글: 보이고, 글 전부(줄 바꿈만 더함), 규칙(sm.note_place)의 자리, 그 화면 안, 도구 줄과 겹치지 않음, 줄마다 라벨 안에 다 들어감."""
    note = note_of(f)
    g = f.spec.geometry
    assert note.isVisible() and note.parent() is bar.parent() and note.text().replace("\n", "") == text
    assert (note.x(), note.y()) == sm.note_place((bar.x(), bar.y(), bar.width(), bar.height()), (note.width(), note.height()),
                                                 (g[2], g[3]), screenshot_toolbar.NOTE_GAP)
    assert QRect(0, 0, g[2], g[3]).contains(note.geometry()), (note.geometry(), g)
    assert not note.geometry().intersects(bar.geometry())
    fm = note.fontMetrics()
    assert all(fm.horizontalAdvance(line) <= note.contentsRect().width() for line in note.text().split("\n"))


LONG_NOTE = "저장됨: " + "a_long_video_name_for_the_note_" * 2 + "f0042.png"
SHORT_NOTE = "저장됨: clip_f0042.png"


@pytest.mark.parametrize("spec, rect, text, clamped, side", [
    (B, (1650, 100, 150, 100), SHORT_NOTE, True, "left"),     # 화면 오른쪽 끝 — 도구 줄이 오른쪽 끝에 맞춰 놓임, 글은 같은 줄 왼쪽
    (A, (600, 100, 150, 100), LONG_NOTE, True, "below"),      # 좁은 화면 오른쪽 끝, 긴 글 — 양옆이 모자라 도구 줄 아래
    (A, (300, 300, 150, 100), LONG_NOTE, False, "below"),     # 맞추지 않음 — 양옆이 모자라 글은 도구 줄 아래 (좁은 틀이라 도구 줄이 세 줄 —
                                                              # 그 아래에 글이 들 만큼 위로; 예전 (0, 400)은 세 줄 도구 줄 아래 자리가 모자람)
    (B, (850, 100, 150, 100), SHORT_NOTE, False, "right"),    # 넓은 화면 — 맞추지 않음, 글은 같은 줄 오른쪽
    (A, (0, 0, 800, 600), LONG_NOTE, False, "above"),         # 화면 가득한 틀 — 도구 줄이 틀 안 아래 끝, 글은 그 위
])
def test_note_does_not_move_the_toolbar_buttons(frame_for, spec, rect, text, clamped, side):
    """잠깐 글(복사됨·저장됨·끌기 안내)이 뜨고 지는 동안 도구 줄 단추는 화면 위 그 자리 그대로 — 커서 밑의 단추가 밀려 다른 단추(닫기 포함)를
    누르지 않게(최종 리뷰 M-2). 글은 도구 줄 옆의 따로 된 라벨로 화면 안에 다 보임."""
    f = frame_for([A, B], (spec, rect))
    f.show()
    bar = toolbar_of(f)
    assert (bar.x() + bar.width() == spec.geometry[2]) is clamped
    before = button_places(bar)
    f.show_note(text, 300)
    assert button_places(bar) == before
    assert_note_beside_bar_inside_screen(f, bar, text)
    note = note_of(f)
    actual = ("right" if note.x() >= bar.x() + bar.width() else "left" if note.x() + note.width() <= bar.x()
              else "below" if note.y() >= bar.y() + bar.height() else "above")
    # 어느 쪽에 들어가는지는 글의 실제 너비·도구 줄 너비 = 그 플랫폼의 글꼴 크기에 달림 (Windows CI에서 left가 below로 나옴) — 기대하는 쪽은
    # 앱이 쓰는 순수 규칙에 잰 크기를 넣어 구하고 (자리 단언은 위 assert_note_beside_bar_inside_screen), 쪽마다 다 도는지는 글꼴을 아는
    # 이 Mac에서만 정해 둔 쪽으로 고정
    place = sm.note_place((bar.x(), bar.y(), bar.width(), bar.height()), (note.width(), note.height()),
                          (spec.geometry[2], spec.geometry[3]), screenshot_toolbar.NOTE_GAP)
    assert (note.x(), note.y()) == place
    if sys.platform == "darwin":
        assert actual == side
    assert wait_until(lambda: note_of(f).isHidden())                           # 글이 끝나도
    assert button_places(bar) == before


def test_note_wider_than_the_screen_wraps_and_stays_on_the_screen(frame_for):
    f = frame_for([A], (A, (600, 100, 150, 100)))
    f.show()
    bar = toolbar_of(f)
    before = button_places(bar)
    text = "저장됨: " + "x" * 400 + ".png"                                   # 한 줄이면 800px 화면보다 넓음
    f.show_note(text, 3000)
    assert button_places(bar) == before
    assert "\n" in note_of(f).text()
    assert_note_beside_bar_inside_screen(f, bar, text)


# 마지막 검토 뒤 보탬 (2026-12-17 오후 — 설계 §7) ---------------------------------------------------------------------

def sleep_frame(frame_for, f):
    """틀 창이 활성이 아닌 상태로 — 부모(플레이어) 창을 앞으로 (다른 창을 쓰다 돌아온 모습)."""
    parent = f_parent(frame_for, f)
    parent.show()
    parent.activateWindow()
    assert wait_until(parent.isActiveWindow)
    assert not f.overlays[0].isActiveWindow()
    return parent


def test_overlays_never_take_the_keys_when_shown_by_themselves(frame_for):
    """I-1 — show()가 키를 가져가지 않게 WA_ShowWithoutActivating. 활성화는 명시적인 길(S·activate·눌림)만.
    (offscreen 플랫폼은 이 속성과 상관없이 show에서 창을 활성으로 만들어 포커스 쪽은 여기서 볼 수 없음 — 속성이 켜졌는지를 봄.)"""
    f = frame_for([A, B], (A, (100, 100, 200, 100)))
    f.show()
    assert all(o.testAttribute(Qt.WA_ShowWithoutActivating) for o in f.overlays)


def test_first_show_still_activates_and_keys_reach_the_frame(frame_for):
    f = frame_for([A], (A, (100, 100, 200, 100)))
    parent = f_parent(frame_for, f)
    parent.show()
    f.show()
    assert wait_until(lambda: f.overlays[0].isActiveWindow() and QApplication.focusWidget() is f.overlays[0])
    press_key(f.overlays[0], Qt.Key_Return)
    assert frame_for.copied == [(A, (100, 100, 200, 100))]
    f.show_again()
    press_key(f.overlays[0], Qt.Key_Escape)
    assert frame_for.cancelled == ["esc"]


def test_automatic_revive_does_not_call_activate_or_raise_the_frame_window(frame_for, qapp):
    f = frame_for([A], (A, (100, 100, 200, 100)))
    f.show()
    parent = f_parent(frame_for, f)
    parent.show()
    parent.activateWindow()
    assert wait_until(parent.isActiveWindow)
    go_modal(f, qapp)
    f.modal_open = lambda: False
    calls = []
    f.activate = lambda: calls.append("activate")
    qapp.focusWindowChanged.emit(None)
    assert not f.is_away and calls == [] and all(o.isVisible() for o in f.overlays)
    assert all(o.testAttribute(Qt.WA_ShowWithoutActivating) for o in f.overlays)


def test_dragging_into_another_app_keeps_the_frame_inactive_and_shown(frame_for):
    """끌기가 끝나 다시 보일 때(앱이 활성이 아님) 틀 창은 활성이 되지 않고 플레이어 창이 그대로 활성 (T2 coverage)."""
    f = frame_for([A], (A, (100, 100, 200, 100)))
    f.show()
    parent = sleep_frame(frame_for, f)
    f.request_drag()
    f.fade_overlays()
    f.app_state = lambda: Qt.ApplicationInactive
    f.show_again()
    assert not f.is_away and not f.is_busy and f.overlays[0].isVisible()
    assert not f.overlays[0].isActiveWindow() and parent.isActiveWindow()


# 첫 누름은 깨우기만 (§7.2) — 틀이 활성이 아닐 때 그림 도구로 틀 안을 왼쪽으로 누르면 깨우기만 --------------------------------------

def test_first_press_with_the_pencil_only_wakes_the_frame(frame_for):
    f = frame_for([A], (A, FRAME), style=PENCIL)
    f.show()
    sleep_frame(frame_for, f)
    started = []
    f.markStarted.connect(lambda: started.append(1))
    o = f.overlays[0]
    press(o, (150, 130)); move(o, (200, 140)); release(o, (200, 140))
    assert f.marks == () and started == [] and f.rect == FRAME and frame_for.copied == []
    assert wait_until(o.isActiveWindow)
    drag(o, (150, 130), (200, 140))                          # 이제 깨어 있음 — 다음 누름은 그림
    assert len(f.marks) == 1 and started == [1]


def test_first_press_with_the_pencil_makes_no_dot_either(frame_for):
    f = frame_for([A], (A, FRAME), style=PENCIL)
    f.show()
    sleep_frame(frame_for, f)
    press(f.overlays[0], (150, 130)); release(f.overlays[0], (150, 130))
    assert f.marks == ()


def test_first_press_with_the_eraser_erases_nothing(frame_for):
    f = frame_for([A], (A, FRAME), style=PENCIL)
    f.show()
    drag(f.overlays[0], (110, 150), (290, 150))
    marks = f.marks
    assert len(marks) == 1
    f.set_tool("eraser")
    sleep_frame(frame_for, f)
    o = f.overlays[0]
    press(o, (200, 150)); move(o, (200, 170)); release(o, (200, 170))
    assert f.marks == marks and f.undo() is True and f.marks == ()      # 되돌릴 것은 그은 한 단계뿐 — 지움은 없었음


@pytest.mark.parametrize("tool", ["rect", "ellipse", "line", "arrow"])
def test_first_press_with_a_shape_tool_makes_no_shape(frame_for, tool):
    f = frame_for([A], (A, FRAME), style=sm.Style(tool, "#ff3333", 4))
    f.show()
    sleep_frame(frame_for, f)
    o = f.overlays[0]
    press(o, (130, 120)); move(o, (230, 180)); release(o, (230, 180))
    assert f.marks == () and f.rect == FRAME
    assert wait_until(o.isActiveWindow)
    drag(o, (130, 120), (230, 180))
    assert len(f.marks) == 1


def test_first_press_with_a_shape_tool_does_not_select_or_edit_a_mark(frame_for):
    f = frame_with_rect(frame_for)                           # 사각형 도구, 표시 하나
    sleep_frame(frame_for, f)
    o = f.overlays[0]
    marks = f.marks
    press(o, (130, 150)); move(o, (160, 150)); release(o, (160, 150))      # 사각형의 선 위
    assert f.marks == marks and f.selected_mark is None


def test_first_press_with_the_move_tool_still_moves_the_frame(frame_for):
    f = frame_for([A], (A, FRAME))
    f.show()
    sleep_frame(frame_for, f)
    drag(f.overlays[0], (150, 150), (170, 160))
    assert f.rect == (120, 110, 200, 100)
    assert wait_until(f.overlays[0].isActiveWindow)


def test_first_press_on_a_handle_still_resizes_with_a_draw_tool(frame_for):
    f = frame_for([A], (A, FRAME), style=PENCIL)
    f.show()
    sleep_frame(frame_for, f)
    drag(f.overlays[0], (300, 200), (320, 220))               # 오른쪽 아래 손잡이
    assert f.rect == (100, 100, 220, 120) and f.marks == ()
    assert wait_until(f.overlays[0].isActiveWindow)


def test_right_press_on_an_inactive_frame_still_wakes_and_opens_the_menu(frame_for):
    f = frame_for([A], (A, FRAME), style=PENCIL)
    f.show()
    sleep_frame(frame_for, f)
    right_click(f.overlays[0], (150, 140))
    assert wait_until(f.overlays[0].isActiveWindow) and len(frame_for.menus) == 1


def test_press_on_an_active_frame_with_the_pencil_draws_at_once(frame_for):
    f = frame_for([A], (A, FRAME), style=PENCIL)
    f.show()
    assert wait_until(f.overlays[0].isActiveWindow)
    drag(f.overlays[0], (150, 130), (200, 140))
    assert len(f.marks) == 1


# 도구 줄을 누르면 틀도 깨움 — 그다음 첫 그리기를 먹지 않음 -------------------------------------------------------------

RECT_STYLE = sm.Style("rect", "#ff3333", 4)


def test_toolbar_press_wakes_the_frame_so_the_next_pencil_press_draws(frame_for):
    f = frame_for([A], (A, FRAME), style=RECT_STYLE)
    f.show()
    sleep_frame(frame_for, f)                                # 다른 창을 쓰다 돌아온 모습 — 틀은 안 깨어 있음
    QTest.mouseClick(toolbar_of(f).findChild(QWidget, "shotTool_pencil"), Qt.LeftButton)
    assert f.style.tool == "pencil"                          # 단추 자신의 동작은 그대로
    assert wait_until(f.overlays[0].isActiveWindow)
    drag(f.overlays[0], (150, 130), (200, 140))
    assert len(f.marks) == 1                                 # 깨어 있으므로 첫 누름이 그림


def test_without_a_toolbar_press_the_first_pencil_press_is_still_swallowed(frame_for):
    f = frame_for([A], (A, FRAME), style=PENCIL)
    f.show()
    sleep_frame(frame_for, f)
    drag(f.overlays[0], (150, 130), (200, 140))
    assert f.marks == ()


def test_toolbar_press_on_the_bar_itself_wakes_too_and_an_awake_frame_is_untouched(frame_for):
    f = frame_for([A], (A, FRAME), style=PENCIL)
    f.show()
    sleep_frame(frame_for, f)
    QTest.mouseClick(toolbar_of(f), Qt.LeftButton, pos=QPoint(1, 1))     # 단추 아닌 빈 곳
    assert wait_until(f.overlays[0].isActiveWindow)
    drag(f.overlays[0], (150, 130), (200, 140))
    assert len(f.marks) == 1
    QTest.mouseClick(toolbar_of(f).findChild(QWidget, "shotTool_rect"), Qt.LeftButton)   # 깨어 있을 때의 눌림은 아무것도 더 하지 않음
    assert f.style.tool == "rect" and len(f.marks) == 1


# 칠한 화소는 모두 잡는 자리 안 (§7.4 — 검토 Minor 2·11) ------------------------------------------------------------

def catch_mask(rect, geometry, size):
    gx, gy = geometry[:2]
    mask = set()
    for cx, cy, cw, ch in sr.catch_rects(rect):
        for x in range(max(cx - gx, 0), min(cx - gx + cw, size[0])):
            for y in range(max(cy - gy, 0), min(cy - gy + ch, size[1])):
                mask.add((x, y))
    return mask


def assert_paint_matches_catch_area(f, index=0):
    overlay = f.overlays[index]
    img = QImage(overlay.size(), QImage.Format_ARGB32_Premultiplied)
    img.fill(0)
    overlay.render(img, QPoint(), QRegion(), QWidget.RenderFlags(QWidget.DrawWindowBackground))   # 자식(도구 줄)은 빼고 창이 칠한 것만
    mask = catch_mask(f.rect, f.spec.geometry, (img.width(), img.height()))
    painted = {(x, y) for x in range(img.width()) for y in range(img.height()) if alpha(img, x, y) > 0}
    assert painted - mask == set(), sorted(painted - mask)[:10]       # 칠했는데 클릭이 밑으로 가는 화소 없음
    assert mask - painted == set(), sorted(mask - painted)[:10]       # 잡는 자리인데 알파 0인 화소 없음


def test_every_painted_pixel_is_in_the_catch_area_and_every_catch_pixel_is_painted(frame_for):
    f = frame_for([A, B], (A, (100, 100, 200, 100)))
    f.show()
    assert_paint_matches_catch_area(f)
    assert alpha(f.overlays[1].grab().toImage(), 500, 300) == 0


def test_paint_with_marks_handles_and_the_eraser_ring_at_the_edge_stays_in_the_catch_area(frame_for):
    f = frame_for([A], (A, (100, 100, 200, 100)), style=sm.Style("rect", "#ff3333", 8))
    f.show()
    drag(f.overlays[0], (112, 112), (288, 188))             # 틀 가장자리 가까이의 두꺼운 도형 (손잡이 자리 밖에서 시작)
    f.set_tool("line")
    drag(f.overlays[0], (112, 150), (288, 150))
    f.set_tool("eraser")
    move(f.overlays[0], (101, 150), Qt.NoButton)                        # 지우개 동그라미가 왼쪽 가장자리를 넘음
    assert f.eraser_ring is not None
    assert_paint_matches_catch_area(f)
    move(f.overlays[0], (298, 198), Qt.NoButton)                        # 오른쪽 아래 모서리 — 손잡이 위
    assert_paint_matches_catch_area(f)


def test_dark_edge_line_is_just_inside_the_white_one(frame_for):
    f = frame_for([A], (A, (100, 100, 200, 100)))
    f.show()
    img = f.overlays[0].grab().toImage()
    white = QColor.fromRgba(img.pixel(100, 120))
    dark = QColor.fromRgba(img.pixel(101, 120))
    assert white.name() == "#ffffff"
    assert dark.alpha() >= 180 and (dark.red(), dark.green(), dark.blue()) == (0, 0, 0)
    assert alpha(img, 99, 120) == 0                          # 바깥은 투명 — 클릭이 밑으로
    assert QColor.fromRgba(img.pixel(299, 120)).name() == "#ffffff" and QColor.fromRgba(img.pixel(298, 120)).alpha() >= 180
    assert QColor.fromRgba(img.pixel(120, 199)).name() == "#ffffff" and QColor.fromRgba(img.pixel(120, 198)).alpha() >= 180
    assert alpha(img, 120, 200) == 0 and alpha(img, 300, 120) == 0


# 모달 비움 중 포커스가 바뀐 뒤 한 번 더 봄 (§7.4 — 검토 Minor 6) ------------------------------------------------------

def test_modal_closing_with_a_stale_last_focus_signal_is_rechecked_once_later(frame_for, qapp):
    f = open_with_a_mark(frame_for)
    go_modal(f, qapp)
    assert f.is_away and f.away_reason == "modal"
    still_reported = {"open": True}
    f.modal_open = lambda: still_reported["open"]
    qapp.focusWindowChanged.emit(None)                       # 닫히는 대화 상자의 마지막 포커스 신호 — 아직 모달이 있다고 보임
    assert f.is_away
    still_reported["open"] = False                           # 그 뒤 모달이 사라졌지만 포커스 신호는 더 안 옴
    assert wait_until(lambda: not f.is_away)
    assert all(o.isVisible() for o in f.overlays) and len(f.marks) == 1 and frame_for.cancelled == []


def test_recheck_keeps_the_frame_away_while_a_modal_is_still_open(frame_for, qapp):
    f = open_with_a_mark(frame_for)
    go_modal(f, qapp)
    qapp.focusWindowChanged.emit(None)
    QTest.qWait(50)
    assert f.is_away and f.away_reason == "modal"


def test_recheck_does_not_revive_error_or_permission_away(frame_for, qapp):
    f = open_with_a_mark(frame_for)
    f.request_copy(); f.hide_overlays(); f.go_away("error")
    qapp.focusWindowChanged.emit(None)
    QTest.qWait(50)
    assert f.is_away and f.away_reason == "error"


def test_recheck_after_close_does_nothing(frame_for, qapp):
    f = open_with_a_mark(frame_for)
    go_modal(f, qapp)
    qapp.focusWindowChanged.emit(None)
    f.close(immediate=True)
    QTest.qWait(50)                                          # 지운 틀에 남은 0ms 타이머가 오류를 내지 않음
    assert frame_for.cancelled == []


# 영상 그림을 따라감 (follow_picture) -------------------------------------------------

PIC = (0.0, 0.0, 400.0, 300.0)


def mapped(marks, old, new):
    return tuple(m._replace(points=tuple(sr.map_point(p, old, new) for p in m.points)) for m in marks)


def open_following(frame_for, specs=None, rect=(100, 100, 200, 100)):
    specs = specs or [A, B]
    f = frame_for(specs, (A, rect))
    f.show()
    f.set_tool("pencil")
    drag(f.overlays[0], (150, 150), (220, 180))             # 펜 한 획
    assert len(f.marks) == 1
    return f


def test_follow_picture_moves_frame_marks_and_toolbar(frame_for):
    f = open_following(frame_for)
    before, bar_before, width = f.marks, toolbar_of(f).pos(), f.marks[0].width
    new = (30.0, -20.0, 430.0, 280.0)
    f.follow_picture(PIC, new)
    assert f.spec == A and f.rect == (130, 80, 200, 100)
    assert f.marks == mapped(before, PIC, new) and f.marks[0].width == width
    assert toolbar_of(f).pos() != bar_before
    assert f.following and frame_for.cancelled == []


def test_follow_picture_scales_frame_and_marks_but_not_the_stroke_width(frame_for):
    f = open_following(frame_for)
    before = f.marks
    new = (0.0, 0.0, 800.0, 600.0)
    f.follow_picture(PIC, new)
    assert f.rect == (200, 200, 400, 200)
    assert f.marks == mapped(before, PIC, new) and f.marks[0].width == before[0].width


def test_follow_picture_pushes_only_the_frame_when_it_leaves_the_screen(frame_for):
    f = open_following(frame_for, specs=[A])
    before = f.marks
    new = (600.0, 0.0, 1000.0, 300.0)
    f.follow_picture(PIC, new)
    assert f.rect == (600, 100, 200, 100)                   # 화면 안으로 눌림
    assert f.marks == mapped(before, PIC, new)              # 표시는 내용 자리 그대로


def test_follow_picture_crosses_to_the_other_screen_by_the_centre(frame_for):
    f = open_following(frame_for)
    new = (600.0, 0.0, 1000.0, 300.0)
    f.follow_picture(PIC, new)
    assert f.spec == B and toolbar_of(f).window() is f.overlays[1]
    assert (f.spec, f.rect) == sr.move_across(sr.map_rect((100, 100, 200, 100), PIC, new), 0, 0, A, [A, B])


def test_follow_picture_computes_from_the_anchor_so_rounding_does_not_pile_up(frame_for):
    f = open_following(frame_for)
    g = open_following(frame_for)
    last = PIC
    for _ in range(50):
        nxt = tuple(v * 1.01 for v in last)
        f.follow_picture(last, nxt)
        last = nxt
        assert f.following
    g.follow_picture(PIC, last)
    assert f.rect == g.rect and f.marks == g.marks
    assert abs(f.rect[2] - 200 * 1.01 ** 50) <= 1


def test_drawing_drops_the_anchor_and_the_next_follow_anchors_again(frame_for):
    f = open_following(frame_for)
    e1 = (10.0, 10.0, 410.0, 310.0)
    f.follow_picture(PIC, e1)
    assert f.following
    x, y = f.rect[0] + 20, f.rect[1] + 10
    drag(f.overlays[0], (x, y), (x + 40, y + 10))           # 사용자가 그림
    assert not f.following and len(f.marks) == 2
    before, rect = f.marks, f.rect
    e2 = (30.0, 10.0, 430.0, 310.0)
    f.follow_picture(e1, e2)                                # 닻은 지금(그린 뒤) 것에서
    assert f.rect == sr.map_rect(rect, e1, e2) and f.marks == mapped(before, e1, e2)


def test_undo_after_following_restores_marks_at_the_followed_places(frame_for):
    f = open_following(frame_for)
    first = f.marks
    drag(f.overlays[0], (150, 120), (220, 130))
    new = (25.0, 10.0, 425.0, 310.0)
    f.follow_picture(PIC, new)
    assert f.undo() is True
    assert f.marks == mapped(first, PIC, new)
    assert not f.following


def test_reset_drops_the_anchor(frame_for):
    f = open_following(frame_for)
    f.follow_picture(PIC, (10.0, 10.0, 410.0, 310.0))
    assert f.following
    f.request_reset()
    assert not f.following


def test_follow_picture_finishes_a_stroke_in_progress_first(frame_for):
    f = frame_for([A], (A, (100, 100, 200, 100)))
    f.show()
    f.set_tool("pencil")
    press(f.overlays[0], (150, 150))
    move(f.overlays[0], (220, 180))                         # 놓지 않음
    f.follow_picture(PIC, (10.0, 10.0, 410.0, 310.0))
    assert len(f.marks) == 1 and f.marks[0].points[-1] == (230, 190)
    assert f.rect == (110, 110, 200, 100)


def test_follow_picture_updates_an_away_frame(frame_for, qapp):
    f = frame_for([A], (A, (100, 100, 200, 100)))
    f.show()
    go_modal(f, qapp)
    assert f.is_away
    f.follow_picture(PIC, (5.0, 6.0, 405.0, 306.0))
    assert f.rect == (105, 106, 200, 100)


def test_follow_picture_does_nothing_when_busy_or_finished(frame_for):
    f = open_following(frame_for)
    f.request_copy()
    assert f.is_busy
    before = (f.rect, f.marks)
    f.follow_picture(PIC, (30.0, 30.0, 430.0, 330.0))
    assert (f.rect, f.marks) == before and not f.following
    g = frame_for([A], (A, (100, 100, 200, 100)))
    g.show()
    g.request_cancel()
    assert frame_for.cancelled == ["button"]
    g.follow_picture(PIC, (30.0, 30.0, 430.0, 330.0))
    assert g.rect == (100, 100, 200, 100)


def test_follow_picture_with_an_empty_old_picture_is_reported(frame_for):
    frame_for.expect_errors = True
    f = frame_for([A], (A, (100, 100, 200, 100)))
    f.show()
    f.follow_picture((5.0, 5.0, 5.0, 5.0), (0.0, 0.0, 10.0, 10.0))
    assert len(frame_for.errors.reports) == 1 and "따라" in frame_for.errors.reports[0][1]
    assert frame_for.cancelled == ["error"]


def place_phrase(frame_for, f, phrase, at):
    right_click(f.overlays[0], at)
    phrase_action(frame_for.menus[-1][0], phrase).trigger()


@pytest.mark.parametrize("new", [(0.0, 0.0, 800.0, 600.0), (37.0, 11.0, 437.0, 311.0)])
def test_follow_picture_keeps_a_text_mark_box_size_and_maps_its_top_left(frame_for, new):
    f = frame_for([A], (A, (100, 100, 200, 150)))
    f.show()
    place_phrase(frame_for, f, "하이라이트 빠짐", (150, 140))
    (mark,) = f.marks
    (x0, y0), (x1, y1) = mark.points
    f.follow_picture(PIC, new)
    (after,) = f.marks
    (nx0, ny0), (nx1, ny1) = after.points
    assert (nx1 - nx0, ny1 - ny0) == pytest.approx((x1 - x0, y1 - y0))      # 글자 크기(상자)는 그대로
    assert (nx0, ny0) == sr.map_point((x0, y0), PIC, new)                    # 왼쪽 위만 사상
    assert after.text == mark.text and after.width == mark.width


def test_follow_picture_after_delete_keeps_the_deleted_mark_in_undo(frame_for):
    f = open_following(frame_for)
    e1, e2 = (10.0, 10.0, 410.0, 310.0), (30.0, 10.0, 430.0, 310.0)
    f.follow_picture(PIC, e1)
    f.set_tool("rect")
    x, y = f.rect[0] + 20, f.rect[1] + 10
    drag(f.overlays[0], (x, y), (x + 40, y + 30))
    assert len(f.marks) == 2
    f.set_tool("move")
    press(f.overlays[0], (x, y + 15)); release(f.overlays[0], (x, y + 15))       # 선을 눌러 고름
    assert f.selected_mark == 1 and f.delete_selected() is True
    assert len(f.marks) == 1
    f.follow_picture(e1, e2)
    assert f.undo() is True                                                     # 지운 사각형이 돌아옴
    assert len(f.marks) == 2 and f.marks[1].tool == "rect"


def test_follow_picture_keeps_the_undo_signal_right(frame_for):
    f = frame_for([A], (A, (100, 100, 200, 100)))
    f.show()
    undos = []
    f.undoChanged.connect(undos.append)
    f.follow_picture(PIC, (10.0, 10.0, 410.0, 310.0))
    assert undos == []                                  # 되돌릴 것이 없는 채로
    f.set_tool("pencil")
    drag(f.overlays[0], (150, 150), (220, 180))
    f.follow_picture(PIC, (20.0, 10.0, 420.0, 310.0))
    assert f.undo() is True and undos == [True, False]


def test_follow_picture_uses_the_current_screen_when_the_centre_is_in_a_gap(frame_for):
    gap = sr.ScreenSpec("", (900, 0, 1000, 700), 1.0)           # A(0..800)와 사이에 빈 곳 800..900
    f = frame_for([A, gap], (A, (100, 100, 200, 100)))
    f.show()
    f.follow_picture(PIC, (850.0, 0.0, 1250.0, 300.0))          # 가운데 1050 → 화면 gap
    assert f.spec == gap
    f.follow_picture(PIC, (600.0, 0.0, 1000.0, 300.0))          # 사상한 가운데 800 = 빈 곳 — 지금 화면(gap)에 머묾 (닻의 화면 A로 돌아가지 않음)
    assert f.spec == gap and f.rect[0] >= 900


# 틀 창은 맨 위 표지 없이(높이는 Qt) — Mac은 영상 위의 틀을 플레이어 창에 붙임 (설계 §7.7) -----------------

class FakeScreen:
    """QScreen 대역 — 이름·geometry만(틀은 플레이어 창의 화면을 틀 창의 제 화면 ScreenSpec과 이름·geometry로 견줌), 같음은 그 화면(spec)."""

    def __init__(self, spec):
        self.spec = spec

    def name(self):
        return self.spec.name

    def geometry(self):
        return QRect(*self.spec.geometry)

    def __eq__(self, other):
        return isinstance(other, FakeScreen) and other.spec == self.spec

    def __hash__(self):
        return hash(self.spec)


class LayerRecorder:
    """틀 모듈의 층 함수 대역(mac_window_layer와 같은 이름 — `patch_frame_global`로 바꿔 끼움) — 부름을 (이름, 창…)으로 적음. fail에 이름을 넣으면 그 부름에서 RuntimeError.

    screen_of는 틀 모듈의 window_screen 대역(`patch_frame_global`로 바꿔 끼움 — offscreen에는 화면이 하나뿐) — 화면 번호는 specs(A, B)의 차례: 틀 창은
    overlay_screen[번호](없으면 제 화면 번호 _index), 그 밖(플레이어 창)은 player_screen(None이면 '모름')."""

    def __init__(self):
        self.calls = []
        self.fail = set()
        self.player_screen = 0
        self.specs = (A, B)
        self.overlay_screen = {}

    def _record(self, name, *widgets):
        self.calls.append((name,) + widgets)
        if name in self.fail:
            raise RuntimeError(f"시험용 {name} 실패")

    def attach_child(self, parent, child):
        self._record("attach", parent, child)

    def detach_child(self, parent, child):
        self._record("detach", parent, child)

    def restore_level(self, parent, child):
        self._record("restore", parent, child)

    def match_parent_level(self, parent, child):
        self._record("match", parent, child)

    def screen_of(self, widget):
        if isinstance(widget, screenshot_frame._FrameOverlay):
            return FakeScreen(self.specs[self.overlay_screen.get(widget._index, widget._index)])
        return None if self.player_screen is None else FakeScreen(self.specs[self.player_screen])


@pytest.fixture
def mac_layer(monkeypatch):
    """Mac(cocoa)인 것으로 — 층 함수는 기록 대역 (offscreen에는 NSWindow가 없음), 창의 화면은 rec.screen_of (플레이어 창은 처음에 화면 A)."""
    rec = LayerRecorder()
    patch_frame_global(monkeypatch, "uses_mac_window_layer", lambda: True)
    patch_frame_global(monkeypatch, "mac_window_layer", rec)
    patch_frame_global(monkeypatch, "window_screen", rec.screen_of)
    return rec


def test_mac_window_layer_is_used_only_on_cocoa_mac():
    assert screenshot_frame.uses_mac_window_layer("darwin", "cocoa")
    assert not screenshot_frame.uses_mac_window_layer("darwin", "offscreen")     # 시험 — NSWindow 없음
    assert not screenshot_frame.uses_mac_window_layer("win32", "windows")
    assert not screenshot_frame.uses_mac_window_layer("linux", "xcb")
    assert not screenshot_frame.uses_mac_window_layer()      # 이 시험 프로세스는 offscreen


def test_show_leaves_the_level_to_qt_and_attaches_nothing_until_asked(frame_for, mac_layer, qapp):
    """높이는 Qt가 정함(앱이 앞이면 뜨는 높이, 다른 앱으로 가면 보통 — Task 7 리뷰 Important 1) — 한 번도 붙인 적 없는 틀은 보일 때도
    되살릴 때도 층 함수를 부르지 않음(높이를 AppKit이 바꾼 적이 없음)."""
    f = frame_for([A, B], (A, (100, 100, 200, 100)))
    f.show()
    assert mac_layer.calls == []
    assert not f.attached
    go_modal(f, qapp)
    f.modal_open = lambda: False
    qapp.focusWindowChanged.emit(None)
    assert not f.is_away and mac_layer.calls == []


def test_set_attached_attaches_and_detaches_only_the_overlay_of_the_frame_screen(frame_for, mac_layer):
    """붙이는 창은 틀이 든 화면의 창 하나(설계 §7.7 바로잡음 ① — 다른 디스플레이의 창을 붙였다 떼면 그 뒤 화면에 합성되지 않음)."""
    f = frame_for([A, B], (A, (100, 100, 200, 100)))
    f.show()
    parent = f_parent(frame_for, f)
    mac_layer.calls.clear()
    f.set_attached(True)
    assert mac_layer.calls == [("attach", parent, f.overlays[0])] and f.attached
    assert f.attached_overlay is f.overlays[0]
    f.set_attached(True)                                    # 같은 값·같은 창 — 층 함수를 부르지 않음
    assert len(mac_layer.calls) == 1
    f.set_attached(False)
    assert mac_layer.calls[1:] == [("detach", parent, f.overlays[0])] and not f.attached
    assert f.attached_overlay is None
    f.set_attached(False)
    assert len(mac_layer.calls) == 2


def test_the_frame_on_the_player_screen_attaches_that_screen_overlay(frame_for, mac_layer):
    mac_layer.player_screen = 1
    f = frame_for([A, B], (B, (900, 100, 200, 100)))
    f.show()
    f.set_attached(True)
    assert mac_layer.calls == [("attach", f_parent(frame_for, f), f.overlays[1])]
    assert f.attached_overlay is f.overlays[1]


def test_a_frame_on_another_screen_than_the_player_attaches_nothing(frame_for, mac_layer):
    """틀의 화면이 플레이어 창의 화면이 아니면 아무 창도 붙이지 않음 — 다른 화면의 틀 창은 붙이지 않음."""
    f = frame_for([A, B], (B, (900, 100, 200, 100)))
    f.show()
    f.set_attached(True)
    assert mac_layer.calls == [] and f.attached_overlay is None


def test_unknown_screens_attach_nothing(frame_for, mac_layer):
    """플레이어 창(또는 틀 창)의 화면을 모르면(네이티브 창이 아직 없음) 붙이지 않음."""
    mac_layer.player_screen = None
    f = frame_for([A, B], (A, (100, 100, 200, 100)))
    f.show()
    f.set_attached(True)
    assert mac_layer.calls == [] and f.attached_overlay is None


def test_the_same_value_re_decides_and_moves_the_attachment_with_the_frame(frame_for, mac_layer):
    """따라가기 틱은 같은 값으로도 set_attached를 부름 — 붙일 창이 바뀌었으면(틀이 다른 화면으로 감) 옛 창을 떼고(높이·차례 되돌림) 새 창을 붙임."""
    f = frame_for([A, B], (A, (700, 100, 80, 60)))
    f.show()
    parent = f_parent(frame_for, f)
    f.set_attached(True)
    mac_layer.calls.clear()
    drag(f.overlays[0], (740, 130), (940, 130))             # 가운데가 B로 — 틀이 B로 넘어감
    assert f.spec == B
    mac_layer.player_screen = 1                             # 플레이어 창도 B로 (그림을 따라감)
    f.set_attached(True)
    assert mac_layer.calls == [("detach", parent, f.overlays[0]), ("attach", parent, f.overlays[1])]
    assert f.attached_overlay is f.overlays[1]


def test_the_player_moving_to_another_screen_detaches_and_coming_back_reattaches(frame_for, mac_layer):
    f = frame_for([A, B], (A, (100, 100, 200, 100)))
    f.show()
    parent = f_parent(frame_for, f)
    f.set_attached(True)
    mac_layer.calls.clear()
    mac_layer.player_screen = 1
    f.set_attached(True)
    assert mac_layer.calls == [("detach", parent, f.overlays[0])] and f.attached_overlay is None
    f.set_attached(True)
    assert len(mac_layer.calls) == 1                         # 붙일 창이 없는 채 그대로 — 다시 부르지 않음
    mac_layer.player_screen = 0
    f.set_attached(True)
    assert mac_layer.calls[1:] == [("attach", parent, f.overlays[0])]


def test_a_faded_frame_shown_again_detaches_an_overlay_that_is_no_longer_the_target(frame_for, mac_layer):
    """끄는 동안(불투명도 0 — 숨기지 않으므로 AppKit이 떼지 않음) 플레이어 창이 다른 화면으로 가면 다시 보일 때 붙은 창을 뗌(높이 되돌리기만이 아님)."""
    f = frame_for([A, B], (A, (100, 100, 200, 100)))
    f.show()
    f.set_attached(True)
    f.request_drag()
    f.fade_overlays()
    mac_layer.player_screen = 1
    mac_layer.calls.clear()
    f.show_again()
    assert mac_layer.calls == [("detach", f_parent(frame_for, f), f.overlays[0])] and f.attached_overlay is None


def test_the_attach_target_is_the_overlay_home_screen_not_where_the_window_was_dragged(frame_for, mac_layer):
    """붙일지는 틀 창의 제 화면(screens — settle이 창을 되돌리는 자리)과 플레이어 창의 지금 화면으로 가름 — 틀 창의 지금 화면(QWindow.screen())이
    아님: 두 디스플레이에 걸친 플레이어 창이 붙인 틀 창을 끌고 가면 그 창의 지금 화면이 다른 디스플레이가 될 수 있음."""
    f = frame_for([A, B], (A, (100, 100, 200, 100)))
    f.show()
    parent = f_parent(frame_for, f)
    mac_layer.overlay_screen[0] = 1                         # A 화면의 틀 창이 B 디스플레이로 끌려가 있음 (settle 전)
    f.set_attached(True)
    assert f.attached_overlay is f.overlays[0]              # 제 화면 A = 플레이어 창의 화면 A → 붙임
    mac_layer.player_screen = 1                             # 플레이어 창이 B로 — 틀 창의 지금 화면과는 같지만 제 화면(A)이 아님
    f.set_attached(True)
    assert f.attached_overlay is None
    assert mac_layer.calls == [("attach", parent, f.overlays[0]), ("detach", parent, f.overlays[0])]


def test_window_screen_is_the_screen_of_the_native_window(qapp):
    w = QWidget()
    assert screenshot_frame.window_screen(w) is None            # 네이티브 창이 아직 없음
    w.show()
    assert screenshot_frame.window_screen(w) is w.windowHandle().screen() is not None
    sip.delete(w)


def test_level_restoring_is_kept_per_overlay(frame_for, mac_layer):
    """높이 되돌리기는 한 번이라도 붙였던 창마다 — 붙인 적 없는 창은 건드리지 않음."""
    f = frame_for([A, B], (A, (100, 100, 200, 100)))
    f.show()
    parent = f_parent(frame_for, f)
    f.set_attached(True)                                    # A 창만 붙임
    f.request_copy()
    f.hide_overlays()
    f.set_attached(False)
    mac_layer.calls.clear()
    f.show_again()
    assert mac_layer.calls == [("restore", parent, f.overlays[0])]
    f.set_attached(True)
    mac_layer.player_screen = 1
    drag(f.overlays[0], (200, 150), (1000, 150))            # B로 옮기고 B 창을 붙임 → 둘 다 한 번씩 붙였음
    f.set_attached(True)
    f.request_copy()
    f.hide_overlays()
    f.set_attached(False)
    mac_layer.calls.clear()
    f.show_again()
    assert mac_layer.calls == [("restore", parent, o) for o in f.overlays]


def test_revive_after_away_reapplies_the_attachment(frame_for, mac_layer, qapp):
    """숨기면(orderOut) AppKit이 자식 창을 뗌 — 다시 보일 때마다 다시 붙임."""
    f = frame_for([A, B], (A, (100, 100, 200, 100)))
    f.show()
    f.set_attached(True)
    mac_layer.calls.clear()
    go_modal(f, qapp)
    assert f.is_away and mac_layer.calls == []              # 숨기기는 층 함수 없이 (AppKit이 뗌)
    f.modal_open = lambda: False
    qapp.focusWindowChanged.emit(None)
    assert not f.is_away
    assert mac_layer.calls == [("attach", f_parent(frame_for, f), f.overlays[0])]


def test_show_again_after_a_capture_reapplies_the_attachment(frame_for, mac_layer):
    f = frame_for([A, B], (A, (100, 100, 200, 100)))
    f.show()
    f.set_attached(True)
    f.request_copy()
    f.hide_overlays()
    mac_layer.calls.clear()
    f.show_again()
    assert mac_layer.calls == [("attach", f_parent(frame_for, f), f.overlays[0])]


def test_shown_again_unattached_after_being_attached_restores_the_level(frame_for, mac_layer, qapp):
    """붙인 채 숨기면 AppKit이 떼지만 높이(플레이어 창의 0)는 남고 Qt가 다시 보여도 그대로(이 Mac 실측) — 숨은 동안 영상 밖이 돼
    붙이지 않은 채 다시 보이면 붙였던 창마다 restore_level(Qt가 줄 높이 + 플레이어 창 바로 위), 떼기는 부르지 않음(이미 떨어짐)."""
    f = frame_for([A, B], (A, (100, 100, 200, 100)))
    f.show()
    f.set_attached(True)
    go_modal(f, qapp)
    mac_layer.calls.clear()
    f.set_attached(False)                                   # 숨은 동안 — 층 함수 없이 상태만
    assert mac_layer.calls == []
    f.modal_open = lambda: False
    qapp.focusWindowChanged.emit(None)
    assert not f.is_away and not f.attached
    assert mac_layer.calls == [("restore", f_parent(frame_for, f), f.overlays[0])]       # 붙인 적 없는 B 창은 건드리지 않음


def test_shown_again_after_a_detach_restores_the_level_again(frame_for, mac_layer):
    """한 번 붙였던 틀은 떨어진 채 다시 보일 때마다 높이를 되돌림 — 숨은 동안 앱이 오가면 Qt가 숨은 창의 높이를 못 바꿨을 수 있음."""
    f = frame_for([A, B], (A, (100, 100, 200, 100)))
    f.show()
    parent = f_parent(frame_for, f)
    f.set_attached(True)
    f.set_attached(False)
    assert mac_layer.calls[-1:] == [("detach", parent, f.overlays[0])]
    f.request_copy()
    f.hide_overlays()
    mac_layer.calls.clear()
    f.show_again()
    assert mac_layer.calls == [("restore", parent, f.overlays[0])]


def test_a_restore_failure_is_reported_once(frame_for, mac_layer):
    frame_for.expect_errors = True
    f = frame_for([A, B], (A, (100, 100, 200, 100)))
    f.show()
    f.set_attached(True)
    f.request_copy()
    f.hide_overlays()
    f.set_attached(False)
    mac_layer.calls.clear()
    mac_layer.fail.add("restore")
    f.show_again()
    assert mac_layer.calls == [("restore", f_parent(frame_for, f), f.overlays[0])]
    assert len(frame_for.errors.reports) == 1 and "플레이어 창에 붙이거나 떼지 못했습니다" in frame_for.errors.reports[0][1]
    assert f.is_open


def test_hidden_overlays_are_not_attached_until_shown(frame_for, mac_layer, qapp):
    """숨은 창을 addChildWindow하면 AppKit이 그 창을 보이게 함(이 Mac에서 확인) — 숨은 동안은 상태만 적고 보일 때 붙임."""
    f = frame_for([A, B], (A, (100, 100, 200, 100)))
    f.show()
    go_modal(f, qapp)
    mac_layer.calls.clear()
    f.set_attached(True)
    assert mac_layer.calls == [] and f.attached
    f.activate()                                            # S — 되살림
    assert mac_layer.calls == [("attach", f_parent(frame_for, f), f.overlays[0])]


def test_off_mac_the_layer_functions_are_never_called(frame_for, monkeypatch, qapp):
    rec = LayerRecorder()
    patch_frame_global(monkeypatch, "mac_window_layer", rec)
    patch_frame_global(monkeypatch, "sys", platform_sys("win32"))
    f = frame_for([A, B], (A, (100, 100, 200, 100)))
    f.show()
    f.set_attached(True)
    go_modal(f, qapp)
    f.activate()
    f.set_attached(False)
    assert rec.calls == [] and not f.attached


def test_a_layer_failure_is_reported_once_and_the_frame_stays_usable(frame_for, mac_layer, qapp):
    """층 함수 실패 — 트레이스백 + 오류 창 1회(report_from_handler), 그 뒤 층 함수를 다시 부르지 않음(붙이지 않은 채 남음), 틀은 그대로."""
    frame_for.expect_errors = True
    mac_layer.fail.add("attach")
    f = frame_for([A, B], (A, (100, 100, 200, 100)))
    f.show()
    f.set_attached(True)
    assert len(frame_for.errors.reports) == 1 and "플레이어 창에 붙이거나 떼지 못했습니다" in frame_for.errors.reports[0][1]
    assert not f.attached
    calls = len(mac_layer.calls)
    f.set_attached(False); f.set_attached(True)
    go_modal(f, qapp); f.activate()
    assert len(mac_layer.calls) == calls and len(frame_for.errors.reports) == 1
    assert f.is_open and frame_for.cancelled == []
    drag(f.overlays[0], (150, 150), (170, 160))             # 틀은 계속 씀
    assert f.rect == (120, 110, 200, 100)


def test_an_attach_failure_when_shown_again_is_reported_once(frame_for, mac_layer, qapp):
    """되살릴 때 다시 붙이다 실패 — 한 번만 알리고 그 뒤 층 함수를 부르지 않음, 틀은 열린 채."""
    frame_for.expect_errors = True
    f = frame_for([A, B], (A, (100, 100, 200, 100)))
    f.show()
    f.set_attached(True)
    go_modal(f, qapp)
    mac_layer.calls.clear()
    mac_layer.fail.add("attach")
    f.activate()
    assert mac_layer.calls == [("attach", f_parent(frame_for, f), f.overlays[0])]
    assert len(frame_for.errors.reports) == 1 and f.is_open and not f.attached


# 붙인 틀 창은 늘 플레이어 창의 높이 — 앱이 활성이 된 뒤 Qt가 올린 높이를 되돌림 (설계 §7.7 바로잡음 ③) -----------------

def test_app_activation_gives_the_attached_overlay_the_player_level(frame_for, mac_layer, qapp):
    """Qt cocoa는 앱이 활성이 될 때 붙인 틀 창도 Tool 창의 뜨는 높이(3)로 올림 — 그 처리 뒤에 오는 applicationStateChanged(Active)에서
    붙인 창의 높이를 플레이어 창의 높이로(차례는 진짜 활성화 프로브로 확인 — 슬롯에서 읽은 높이가 이미 3). 비활성·숨김 신호는 아무것도 안 함."""
    f = frame_for([A, B], (A, (100, 100, 200, 100)))
    f.show()
    f.set_attached(True)
    mac_layer.calls.clear()
    qapp.applicationStateChanged.emit(Qt.ApplicationInactive)
    qapp.applicationStateChanged.emit(Qt.ApplicationHidden)
    assert mac_layer.calls == []
    qapp.applicationStateChanged.emit(Qt.ApplicationActive)
    assert mac_layer.calls == [("match", f_parent(frame_for, f), f.overlays[0])]


def test_app_activation_leaves_unattached_overlays_to_qt(frame_for, mac_layer, qapp):
    """떨어진 틀 창·숨은(비운) 틀은 Qt의 높이 모델 그대로 — 붙인 창이 없으면 층 함수를 부르지 않음."""
    f = frame_for([A, B], (A, (100, 100, 200, 100)))
    f.show()
    qapp.applicationStateChanged.emit(Qt.ApplicationActive)     # 한 번도 붙이지 않음
    f.set_attached(True)
    f.set_attached(False)
    mac_layer.calls.clear()
    qapp.applicationStateChanged.emit(Qt.ApplicationActive)     # 뗀 뒤
    f.set_attached(True)
    go_modal(f, qapp)
    mac_layer.calls.clear()
    qapp.applicationStateChanged.emit(Qt.ApplicationActive)     # 붙이려는 중이지만 숨김 (AppKit이 뗌)
    assert mac_layer.calls == []


def test_app_activation_does_nothing_off_mac(frame_for, monkeypatch, qapp):
    rec = LayerRecorder()
    patch_frame_global(monkeypatch, "mac_window_layer", rec)
    patch_frame_global(monkeypatch, "sys", platform_sys("win32"))
    f = frame_for([A, B], (A, (100, 100, 200, 100)))
    f.show()
    f.set_attached(True)
    qapp.applicationStateChanged.emit(Qt.ApplicationActive)
    assert rec.calls == []


def test_app_activation_is_not_heard_after_close(frame_for, mac_layer, qapp):
    f = frame_for([A, B], (A, (100, 100, 200, 100)))
    f.show()
    f.set_attached(True)
    f.close(immediate=True)
    mac_layer.calls.clear()
    qapp.applicationStateChanged.emit(Qt.ApplicationActive)
    assert mac_layer.calls == []


def test_a_level_match_failure_is_reported_once_and_the_frame_stays_open(frame_for, mac_layer, qapp):
    frame_for.expect_errors = True
    f = frame_for([A, B], (A, (100, 100, 200, 100)))
    f.show()
    f.set_attached(True)
    mac_layer.fail.add("match")
    qapp.applicationStateChanged.emit(Qt.ApplicationActive)
    qapp.applicationStateChanged.emit(Qt.ApplicationActive)
    assert [c[0] for c in mac_layer.calls].count("match") == 1
    assert len(frame_for.errors.reports) == 1 and "플레이어 창에 붙이거나 떼지 못했습니다" in frame_for.errors.reports[0][1]
    assert f.is_open and frame_for.cancelled == []


def test_an_app_state_slot_failure_is_reported_and_cancels(frame_for, mac_layer, qapp, monkeypatch):
    """신호 슬롯이라 예외를 내보내지 않음 — _handler_failed(알림 + cancelled("error"))."""
    frame_for.expect_errors = True
    f = frame_for([A, B], (A, (100, 100, 200, 100)))
    f.show()
    f.set_attached(True)

    def boom():
        raise RuntimeError("시험용 실패")

    patch_frame_global(monkeypatch, "uses_mac_window_layer", boom)
    qapp.applicationStateChanged.emit(Qt.ApplicationActive)
    assert len(frame_for.errors.reports) == 1 and frame_for.cancelled == ["error"]


# 좌표는 틀 창의 지금 자리 — 붙인 창은 창 서버가 옮김 (설계 §7.7) ----------------------------------

D = (30, 20)                                               # 창 서버가 틀 창을 옮긴 만큼 (플레이어 창을 끈 것처럼)


def shift_overlay(overlay, d=D):
    g = overlay.geometry()
    overlay.setGeometry(g.translated(*d))
    QApplication.processEvents()
    assert overlay.geometry().topLeft() == g.topLeft() + QPoint(*d)


def test_mouse_on_a_moved_overlay_uses_its_current_place(frame_for):
    f = frame_for([A, B], (A, (100, 100, 200, 100)))
    f.show()
    o = f.overlays[0]
    shift_overlay(o)
    press(o, (150 - D[0], 115 - D[1]))                      # 지역 (120, 95) = 전역 (150, 115) — 틀 안 (화면 원점으로 읽으면 틀 위의 빈 곳)
    move(o, (170 - D[0], 125 - D[1]))
    release(o, (170 - D[0], 125 - D[1]))
    assert f.rect == (120, 110, 200, 100)
    f.set_tool("pencil")
    drag(o, (150 - D[0], 150 - D[1]), (180 - D[0], 160 - D[1]))
    assert f.marks[0].points[0] == (150, 150) and f.marks[0].points[-1] == (180, 160)    # 표시는 전역 좌표


def test_paint_on_a_moved_overlay_keeps_the_frame_at_its_global_place(frame_for):
    f = frame_for([A, B], (A, (100, 100, 200, 100)))
    f.show()
    o = f.overlays[0]
    shift_overlay(o)
    img = o.grab().toImage()
    lx, ly = 100 - D[0], 100 - D[1]                         # 전역 (100, 100) = 이 창의 지역 (70, 80)
    assert QColor.fromRgba(img.pixel(lx, ly + 20)).name() == "#ffffff"     # 왼쪽 테두리 — 흰 줄
    assert alpha(img, lx + 100, ly + 50) == 1 and alpha(img, lx - 1, ly + 20) == 0
    assert QColor.fromRgba(img.pixel(100, 120)).name() != "#ffffff"     # 화면 원점으로 계산한 테두리 자리 — 테두리가 아님(틀 안)


def test_partial_repaint_on_a_moved_overlay_uses_its_current_place(frame_for):
    f = frame_for([A], (A, (100, 100, 200, 100)))
    f.show()
    o = f.overlays[0]
    shift_overlay(o)
    updates = []
    o.update = lambda *args: updates.append(args)
    f._repaint((150, 120, 10, 10))
    assert updates == [(QRect(150 - D[0], 120 - D[1], 10, 10),)]


def test_toolbar_on_a_moved_overlay_stays_at_its_global_place(frame_for):
    f = frame_for([A, B], (A, (100, 100, 200, 100)))
    f.show()
    bar = toolbar_of(f)
    before = bar.mapToGlobal(QPoint(0, 0))
    shift_overlay(f.overlays[0])
    f._place_toolbar()                                      # 틀이 바뀔 때마다 부르는 자리 — 창의 지금 자리로
    assert bar.mapToGlobal(QPoint(0, 0)) == before


def test_settle_puts_moved_overlays_back_and_keeps_the_frame_on_screen(frame_for):
    """SETTLE — 자리를 벗어난 틀 창만 자기 화면 자리로 되돌리고 같은 차례에 다시 그림: 화면의 틀·도구 줄 자리는 그대로."""
    f = frame_for([A, B], (A, (100, 100, 200, 100)))
    f.show()
    bar = toolbar_of(f)
    for o in f.overlays:
        shift_overlay(o)
    f._place_toolbar()
    before_bar = bar.mapToGlobal(QPoint(0, 0))
    placed = []
    f.overlays[1].setGeometry = lambda *args: placed.append(args)     # 둘째 창은 지켜보기만 — 자리를 벗어남
    f.settle()
    assert f.overlays[0].geometry().getRect() == A.geometry
    assert len(placed) == 1                                 # 벗어난 창만 다시 놓음
    assert f.rect == (100, 100, 200, 100) and f.spec == A
    assert bar.mapToGlobal(QPoint(0, 0)) == before_bar
    img = f.overlays[0].grab().toImage()
    assert QColor.fromRgba(img.pixel(100, 120)).name() == "#ffffff"


def test_settle_repaints_a_moved_overlay_in_the_same_call(frame_for):
    """되돌린 창은 같은 차례에 바로(동기 repaint) 다시 그림 — 다음 차례(update)로 미루면 그사이 창 서버가 옛 그림을 새 자리에 한 프레임
    보임(진짜 화면 녹화 6번 중 5번 — 설계 §7.7 바로잡음 ②). 제자리의 창은 다시 그리지 않음."""
    f = frame_for([A, B], (A, (100, 100, 200, 100)))
    f.show()
    moved, still = f.overlays
    bar = toolbar_of(f)
    home = bar.pos()
    shift_overlay(moved)
    f._place_toolbar()                                      # 옮겨진 창 안의 자리 (전역 자리는 그대로)
    painted, updated = [], []
    for o in f.overlays:
        o.repaint = (lambda w: lambda *args: painted.append((w, w.geometry().getRect(), bar.pos())))(o)
        o.update = (lambda w: lambda *args: updated.append(w))(o)
    f.settle()
    assert painted == [(moved, A.geometry, home)]           # 자리를 옮긴 뒤 그 창만 — 도구 줄도 이미 제자리
    assert updated == []


def test_settle_leaves_overlays_in_place_alone(frame_for):
    f = frame_for([A, B], (A, (100, 100, 200, 100)))
    f.show()
    placed = []
    for o in f.overlays:
        o.setGeometry = (lambda w: lambda *args: placed.append(w))(o)
    f.settle()
    assert placed == []


# 다시 그리기 — 창 안의 틀 자리가 그 창이 마지막으로 그린 자리와 다르면 같은 차례에 (설계 §7.10 — 바로잡음: 창 서버가 저절로 옮긴 창) ------

def spy_paints(f):
    """창마다 repaint(같은 차례 — 동기)·update(다음 차례) 부름을 적음 → (painted, updated). 가짜라 실제로 그리지 않음(painted_frame 그대로)."""
    painted, updated = [], []
    for o in f.overlays:
        o.repaint = (lambda w: lambda *args: painted.append(w))(o)
        o.update = (lambda w: lambda *args: updated.append(w))(o)
    return painted, updated


def drawn_now(f):
    """모든 창을 지금 자리에 그려 둠 (그린 틀 자리 = 지금 자리) — offscreen은 repaint가 paintEvent를 부르지 않아 grab()으로."""
    for o in f.overlays:
        o.grab()
    assert f.overlays[0].painted_frame == local_frame_of(f, 0)


def local_frame_of(f, index):
    place = f.overlays[index].geometry()
    x, y, w, h = f.rect
    return (x - place.x(), y - place.y(), w, h)


def move_player(frame_for, f, dx, dy):
    """플레이어 창(틀의 부모)을 옮김 — 붙인 틀 창은 창 서버가 그 뒤에 함께 옮김(시험은 따로 흉내)."""
    parent = frame_for.parent_of[id(f)]
    parent.move(parent.pos() + QPoint(dx, dy))


def bar_from_frame(f):
    """도구 줄이 틀에서 떨어진 자리 (틀이 든 창 안 — 화면에 보이는 것)."""
    bar = toolbar_of(f)
    lx, ly, _, _ = local_frame_of(f, 0)
    return (bar.x() - lx, bar.y() - ly)


def bar_in_place(f):
    bar = toolbar_of(f)
    return (bar.x(), bar.y()) == sm.toolbar_place(local_frame_of(f, 0), (bar.width(), bar.height()), (800, 600),
                                                  screenshot_frame.HINT_GAP)


def test_a_full_paint_remembers_where_it_drew_the_frame(frame_for):
    """창 전체를 그리면 그 창 안의 틀 자리를 적음 — 틀이 없는 화면의 창은 None, 일부만 그린 것은 적지 않음."""
    f = frame_for([A, B], (A, (100, 100, 200, 100)))
    f.show()
    drawn_now(f)
    assert f.overlays[0].painted_frame == (100, 100, 200, 100) and f.overlays[1].painted_frame is None
    f.overlays[0].setGeometry(QRect(0, -40, 800, 600))
    f.overlays[0].grab(QRect(0, 0, 10, 10))
    assert f.overlays[0].painted_frame == (100, 100, 200, 100)
    f.overlays[0].grab()
    assert f.overlays[0].painted_frame == (100, 140, 200, 100)


def test_follow_with_a_new_picture_size_repaints_the_frame_overlay_at_once(frame_for, mac_layer):
    """창 크기 바꾸기 동안 Mac은 틀 창에 그리기를 주지 않음(따라가기 33·66번에 그리기 1번) — 창 안의 틀 크기가 바뀐 따라가기는 붙인 창이어도 바로 그림."""
    f = open_following(frame_for)
    f.set_attached(True)
    assert f.attached_overlay is f.overlays[0]
    drawn_now(f)
    painted, _ = spy_paints(f)
    f.follow_picture(PIC, (0.0, 0.0, 800.0, 600.0))
    assert painted == [f.overlays[0]]


def test_follow_of_a_frame_carried_with_its_window_waits_for_the_next_paint(frame_for, mac_layer):
    """붙인 창을 창 서버가 플레이어 창과 함께 옮기면(창 자리와 틀이 같은 만큼) 창 안의 틀 자리는 그대로 — 다음 차례(update). 바로 그리면
    끄는 동안 6~11pt 엇갈림(실측). 창이 옮겨진 뒤의 다음 차례 확인(_overlay_moved)도 아무것도 안 함."""
    f = open_following(frame_for)
    f.set_attached(True)
    drawn_now(f)
    o = f.overlays[0]
    painted, updated = spy_paints(f)
    move_player(frame_for, f, 30, -20)
    o.setGeometry(o.geometry().translated(30, -20))         # 창 서버가 옮김 (흉내)
    f.follow_picture(PIC, (30.0, -20.0, 430.0, 280.0))
    QApplication.processEvents()
    assert local_frame_of(f, 0) == o.painted_frame
    assert painted == [] and o in updated


def test_follow_of_an_attached_frame_by_a_plain_move_waits_for_the_window_server(frame_for, mac_layer):
    """붙인 창의 옮기기만(크기 그대로)인 따라가기는 창 서버가 아직 창을 옮기지 않았어도 다음 차례(update) — 플레이어 창의 옮김이 먼저
    오고 창 서버가 붙인 창을 그 뒤에 옮기므로, 바로 그리면 그 그림이 옮긴 만큼 밀려 보임(진짜 빠른 아래로 끌기: 87pt 아래로 세 프레임).
    창 서버가 창을 옮기지 않거나 되돌리면 창의 옮김 다음 차례 확인·settle이 바로 그림 (아래 시험들)."""
    f = open_following(frame_for)
    f.set_attached(True)
    drawn_now(f)
    painted, updated = spy_paints(f)
    move_player(frame_for, f, 30, -20)
    f.follow_picture(PIC, (30.0, -20.0, 430.0, 280.0))
    move_player(frame_for, f, -17, 20)
    f.follow_picture(PIC, (13.37, 0.0, 413.37, 300.0))      # 실수 오차가 있는 같은 크기
    assert painted == [] and f.overlays[0] in updated
    o = f.overlays[0]
    o.setGeometry(o.geometry().translated(13, 0))           # 창 서버가 그 뒤에 함께 옮김 (흉내) — 창 안 자리는 그림과 같아짐
    QApplication.processEvents()
    assert painted == []


def test_a_same_size_shift_without_the_player_window_moving_repaints_at_once(frame_for, mac_layer):
    """플레이어 창은 그대로인데 그림만 같은 크기로 옮겨짐(높이에 맞춘 그림에서 창 오른쪽 가장자리를 끌면 그림이 가운데로 dw/2 옮겨짐) —
    창 서버가 붙인 창을 옮기지 않아 창의 옮김 다음 차례 확인도 없고 Mac은 크기를 바꾸는 동안 틀 창에 그리기를 주지 않으므로 같은 차례에
    바로 그리고 도구 줄도 놓음 (검토 I-2)."""
    f = open_following(frame_for)
    f.set_attached(True)
    assert f.attached_overlay is f.overlays[0]
    QTest.qWait(50)
    drawn_now(f)
    painted, _ = spy_paints(f)
    f.follow_picture(PIC, (-40.0, 0.0, 360.0, 300.0))
    assert painted == [f.overlays[0]]
    assert bar_in_place(f)


def test_a_carried_follow_leaves_the_toolbar_for_the_window_server_to_carry(frame_for, mac_layer):
    """플레이어 창을 옮긴 따라가기(붙인 창 — 창 서버가 그 뒤에 틀 창을 함께 옮김)는 도구 줄을 옮기지 않음: 옮기기 전의 창 자리로 놓으면
    창 서버가 옮긴 뒤 도구 줄이 옮긴 만큼 틀에서 떨어짐 (검토 I-1 — 끄는 동안 한 걸음 앞서고 settle까지 그대로였음)."""
    f = open_following(frame_for)
    f.set_attached(True)
    QTest.qWait(50)
    drawn_now(f)
    before = bar_from_frame(f)
    o = f.overlays[0]
    move_player(frame_for, f, 30, 40)
    f.follow_picture(PIC, (30.0, 40.0, 430.0, 340.0))       # 플레이어 창의 옮김이 먼저 (실측 차례)
    o.setGeometry(o.geometry().translated(30, 40))          # 창 서버가 그 뒤에 함께 옮김 (흉내)
    o.grab()                                                # 다음 차례의 그림 — 옮긴 뒤라 창 안 자리 그대로
    QTest.qWait(50)
    assert bar_from_frame(f) == before
    assert bar_in_place(f)


def test_after_a_carry_the_toolbar_follows_a_frame_that_moved_inside_its_window(frame_for, mac_layer):
    """창 서버가 옮긴 만큼과 그림이 옮긴 만큼이 다르면(창 왼쪽 가장자리를 끌면 창은 dx, 높이에 맞춘 그림은 dx/2) 창 안의 틀 자리가 바뀜 —
    창이 옮겨진 다음 차례 확인이 그 사이 그림이 이미 새 자리에 그려졌어도 도구 줄을 새 자리에 놓음."""
    f = open_following(frame_for)
    f.set_attached(True)
    QTest.qWait(50)
    drawn_now(f)
    o = f.overlays[0]
    move_player(frame_for, f, 30, 40)
    f.follow_picture(PIC, (20.0, 40.0, 420.0, 340.0))
    o.setGeometry(o.geometry().translated(30, 40))
    o.grab()
    assert o.painted_frame == local_frame_of(f, 0)          # 그림은 이미 맞음 — 도구 줄만 남음
    assert wait_until(lambda: bar_in_place(f)), (toolbar_of(f).pos(), local_frame_of(f, 0))


@pytest.mark.parametrize("on_mac", [False, True])
def test_follow_of_an_unattached_frame_repaints_at_once(frame_for, monkeypatch, on_mac):
    """붙어 있지 않은 틀 창(Windows·Mac의 떨어진 창)은 창 서버가 옮겨 주지 않음 — 옮기기만이어도 같은 차례에 다시 그림."""
    if on_mac:
        rec = LayerRecorder()
        patch_frame_global(monkeypatch, "uses_mac_window_layer", lambda: True)
        patch_frame_global(monkeypatch, "mac_window_layer", rec)
        patch_frame_global(monkeypatch, "window_screen", rec.screen_of)
    f = open_following(frame_for)
    assert f.attached_overlay is None
    drawn_now(f)
    painted, _ = spy_paints(f)
    f.follow_picture(PIC, (30.0, -20.0, 430.0, 280.0))
    assert painted == [f.overlays[0]]


def test_follow_to_another_screen_repaints_the_overlay_it_left_and_the_new_one(frame_for, mac_layer):
    f = open_following(frame_for)
    f.set_attached(True)
    drawn_now(f)
    painted, _ = spy_paints(f)
    f.follow_picture(PIC, (800.0, 0.0, 1200.0, 300.0))      # 같은 크기 — 가운데가 B로
    assert f.spec == B
    assert sorted(o._index for o in painted) == [0, 1]


def test_a_window_moved_by_the_system_repaints_on_the_next_turn(frame_for, mac_layer):
    """창 서버가 틀 창만 저절로 옮김(빠르게 위로 끈 뒤 화면 자리로 되돌림 — 진짜 끌기 실측, 그 뒤 아무것도 그리지 않아 틀이 100pt 아래에
    남았음) — 창이 옮겨진 다음 차례에 창 안의 틀 자리가 마지막 그림과 다르면 도구 줄을 다시 놓고 바로 그림."""
    f = open_following(frame_for)
    f.set_attached(True)
    o = f.overlays[0]
    o.setGeometry(o.geometry().translated(0, -100))         # 플레이어 창과 함께 위로 (흉내)
    f.follow_picture(PIC, (0.0, -100.0, 400.0, 200.0))
    drawn_now(f)
    painted, _ = spy_paints(f)
    o.setGeometry(QRect(*A.geometry))                       # 창 서버가 창만 화면 자리로 되돌림
    assert painted == []                                    # 같은 차례의 플레이어 창 옮김이 먼저 반영되게 다음 차례로
    assert wait_until(lambda: painted), painted
    assert set(painted) == {o}, painted
    bar = toolbar_of(f)
    assert (bar.x(), bar.y()) == sm.toolbar_place(local_frame_of(f, 0), (bar.width(), bar.height()), (800, 600), screenshot_frame.HINT_GAP)


def test_settle_also_repaints_a_window_at_home_that_drew_the_frame_elsewhere(frame_for, mac_layer):
    """settle은 자리를 벗어난 창을 되돌려 그리고, 자리에 있어도 마지막 그림의 틀 자리가 지금과 다른 창도 바로 그림."""
    f = open_following(frame_for)
    f.set_attached(True)
    o = f.overlays[0]
    o.setGeometry(o.geometry().translated(0, -100))
    drawn_now(f)
    painted, _ = spy_paints(f)
    o.setGeometry(QRect(*A.geometry))                       # 창 서버가 되돌림 — 다음 차례 확인보다 settle이 먼저
    f.settle()
    assert painted == [o]


def test_settle_places_a_toolbar_the_window_server_did_not_carry(frame_for, mac_layer):
    """플레이어 창을 옮긴 따라가기는 도구 줄을 창 서버의 함께 옮김에 맡기는데, 창 서버가 틀 창을 옮기지 않으면(창의 옮김도 다음 차례
    확인도 없음) 그림은 다음 차례에 새 자리로 그려져도 도구 줄은 옛 자리 — settle이 놓음."""
    f = open_following(frame_for)
    f.set_attached(True)
    QTest.qWait(50)
    drawn_now(f)
    move_player(frame_for, f, 30, 40)
    f.follow_picture(PIC, (30.0, 40.0, 430.0, 340.0))
    f.overlays[0].grab()
    QTest.qWait(50)
    assert not bar_in_place(f)
    f.settle()
    assert bar_in_place(f)


def test_other_frame_changes_keep_the_next_paint(frame_for):
    """사용자가 틀을 끌 때 등 따라가기가 아닌 바뀜은 그대로 다음 차례(update)."""
    f = frame_for([A, B], (A, (100, 100, 200, 100)))
    f.show()
    painted, updated = spy_paints(f)
    drag(f.overlays[0], (150, 150), (170, 160))
    assert f.rect == (120, 110, 200, 100)
    assert painted == [] and f.overlays[0] in updated


# 붙인 창이 바뀔 때 기록 한 줄 (설계 §7.10 — 옮길 때 시차 보고가 다시 오면 그때 붙어 있었는지 가름) ---------------------

ATTACH_LINE = "[스크린샷] 틀 창을 플레이어 창에 붙임 (화면 {})"
DETACH_LINE = "[스크린샷] 틀 창을 플레이어 창에서 뗌 (화면 {})"


def attach_lines(capsys):
    return [line for line in capsys.readouterr().out.splitlines() if "틀 창을 플레이어 창" in line]


def test_attach_detach_and_retarget_each_print_one_line(frame_for, mac_layer, capsys):
    f = frame_for([A, B], (A, (700, 100, 80, 60)))
    f.show()
    capsys.readouterr()
    f.set_attached(True)
    f.set_attached(True)                                    # 같은 창 — 줄 없음 (틱마다 아님)
    assert attach_lines(capsys) == [ATTACH_LINE.format(1)]
    drag(f.overlays[0], (740, 130), (940, 130))             # 틀이 B로
    mac_layer.player_screen = 1
    f.set_attached(True)                                    # 옮겨 붙임 — 뗌 뒤 붙임
    assert attach_lines(capsys) == [DETACH_LINE.format(1), ATTACH_LINE.format(2)]
    f.set_attached(False)
    f.set_attached(False)
    assert attach_lines(capsys) == [DETACH_LINE.format(2)]


def test_showing_again_prints_the_re_attach_and_a_detach_of_a_faded_overlay(frame_for, mac_layer, capsys):
    """다시 보일 때(_apply_attachment) 붙인 창이 바뀌면 같은 줄 — 숨기면 AppKit이 떼므로 다시 붙임은 한 줄, 흐리게만 한 창이 이제 붙일
    창이 아니면 뗌 한 줄. 붙인 창이 그대로면(다시 붙여도) 줄 없음."""
    f = frame_for([A, B], (A, (100, 100, 200, 100)))
    f.show()
    f.set_attached(True)
    f.request_copy()
    f.hide_overlays()
    capsys.readouterr()
    f.show_again()
    assert attach_lines(capsys) == [ATTACH_LINE.format(1)]
    f.request_drag()
    f.fade_overlays()
    f.show_again()                                          # 흐리게만 — 붙인 창 그대로
    assert attach_lines(capsys) == []
    f.request_drag()
    f.fade_overlays()
    mac_layer.player_screen = 1
    f.show_again()
    assert attach_lines(capsys) == [DETACH_LINE.format(1)]


def test_no_attach_lines_off_mac_or_after_a_layer_failure(frame_for, mac_layer, monkeypatch, capsys):
    frame_for.expect_errors = True
    f = frame_for([A, B], (A, (100, 100, 200, 100)))
    f.show()
    mac_layer.fail.add("attach")
    capsys.readouterr()
    f.set_attached(True)
    assert attach_lines(capsys) == [] and f.attached_overlay is None
    patch_frame_global(monkeypatch, "uses_mac_window_layer", lambda: False)
    g = frame_for([A, B], (A, (100, 100, 200, 100)))
    g.show()
    g.set_attached(True)
    g.set_attached(False)
    assert attach_lines(capsys) == []


def test_paint_frame_draws_at_the_given_origin_without_clearing(frame_for):
    f = frame_for([A], (A, (50, 40, 100, 80)))
    image = QImage(300, 200, QImage.Format_ARGB32)
    image.fill(QColor(0, 0, 255))
    painter = QPainter(image)
    try:
        drawn = f._paint_frame(painter, (20, 10), None)
    finally:
        painter.end()
    assert drawn == (30, 30, 100, 80)
    assert image.pixelColor(30, 30) == QColor(255, 255, 255)              # 가장자리 흰 줄
    assert image.pixelColor(50, 31) == QColor(0, 0, 75)                   # 위쪽 테두리 안쪽 어두운 줄(손잡이에서 떨어진 자리) — EDGE_DARK(알파 180)를 파랑 위에 섞은 값
    assert image.pixelColor(80, 70) == QColor(0, 0, 255)                  # 틀 안: 지우지도 INSIDE로 칠하지도 않음
    assert image.pixelColor(5, 5) == QColor(0, 0, 255)


HANDLERS = {"event", "mousePressEvent", "mouseMoveEvent", "mouseReleaseEvent", "leaveEvent", "mouseDoubleClickEvent", "keyPressEvent"}


def test_frame_overlay_takes_its_input_handlers_from_the_shared_mixin():
    assert issubclass(screenshot_frame._FrameOverlay, screenshot_holder_input.HolderInput)
    assert not HANDLERS & set(vars(screenshot_frame._FrameOverlay))      # 한 벌만 (사전 검사 6)
    assert HANDLERS <= set(vars(screenshot_holder_input.HolderInput))


def test_holder_input_does_not_import_the_frame_module():
    code = "import sys, yesoncheck.screenshot_holder_input; assert 'yesoncheck.screenshot_frame' not in sys.modules"
    subprocess.run([sys.executable, "-c", code], check=True)


# 틀을 든 그릇(_holder) — 도구 줄 자리는 _bar_space 기준·그릇 없이는 크게 실패·지워진 그릇·누름의 그릇 다시 읽기 (Task 2 리뷰 고침) ----------

def test_bar_stale_compares_against_the_bar_space_like_place_toolbar(frame_for, monkeypatch):
    """도구 줄이 낡았는지는 _place_toolbar가 놓을 때 쓰는 _bar_space 기준으로 가름 — 틀 창의 자리(_local_frame) 기준이 아님. 도구 줄 부모의
    원점이 틀 창의 자리와 다른 그릇(Task 4의 플레이어 창)에서 놓자마자 낡았다고 하면 따라가기 틱마다 도구 줄을 다시 놓음."""
    f = frame_for([A], (A, (50, 40, 100, 80)))
    f.show()
    holder, origin = f._holder(), [(30, 20)]
    monkeypatch.setattr(f, "_bar_space", lambda: (holder, origin[0], (800, 600)))
    f._place_toolbar()
    assert f._bar_at == (0, (20, 20, 100, 80))
    assert not f._bar_stale()             # 놓은 그대로
    origin[0] = (40, 20)                  # 도구 줄의 부모가 옮겨짐 — 부모 기준 틀 자리가 달라짐
    assert f._bar_stale()
    f._place_toolbar()
    assert f._bar_at == (0, (10, 20, 100, 80))
    assert not f._bar_stale()
    f._rect = (60, 40, 100, 80)           # 틀이 옮겨짐
    assert f._bar_stale()


@pytest.mark.parametrize("call, args, owner, widget", [
    ("_open_phrase_menu", ((60, 60),), screenshot_frame, "QMenu"),
    ("_dialog_phrase_text", ((60, 60),), screenshot_frame, "QInputDialog"),
    ("_make_toolbar", (), screenshot_toolbar, "MarkToolbar"),
])
def test_callers_that_need_a_holder_fail_loudly_without_one(frame_for, monkeypatch, call, args, owner, widget):
    """그릇이 없는 틀(보이기 전)에서 문구 메뉴·직접 입력 창·도구 줄을 만들려 하면 RuntimeError — QMenu(None)·QInputDialog(None)·
    MarkToolbar(None)은 오류 없이 만들어져 부모 없는 최상위 위젯이 조용히 생김. 위젯 클래스는 '만들면 실패'하는 대역: 가드가 빠지면
    진짜 입력 창의 exec_에서 멈추지 않고 실패로 드러나고, 남는 위젯도 없음."""
    f = frame_for([A], (A, (50, 40, 100, 80)))
    assert f._holder() is None

    def built(*parents):
        raise AssertionError(f"그릇 없이 {widget}{parents}을 만들려 함 — 부모 없는 최상위 위젯")

    monkeypatch.setattr(owner, widget, built)
    with pytest.raises(RuntimeError, match="틀을 든 그릇이 없습니다"):
        getattr(f, call)(*args)


def frame_with_a_deleted_holder(frame_for):
    """(틀, 도구 줄) — 틀은 화면 B로 갔는데 그 화면의 틀 창(그릇)은 이미 지워졌고, 도구 줄은 아직 화면 A의 창에 살아 있음.
    (도구 줄은 그릇의 자식이라 그릇과 함께 지워짐 — 살아 있는 도구 줄과 지워진 그릇이 함께 있는 것은 다른 창으로 옮기기 전뿐.)"""
    f = frame_for([A, B], (A, (50, 40, 100, 80)))
    f.show()
    bar = toolbar_of(f)
    sip.delete(f.overlays[1])
    f._spec, f._rect = B, (900, 100, 100, 80)
    assert sip.isdeleted(f._holder()) and not sip.isdeleted(bar)
    return f, bar


def test_place_toolbar_leaves_the_bar_alone_when_the_holder_is_deleted(frame_for):
    f, bar = frame_with_a_deleted_holder(frame_for)
    spot, at = bar.pos(), f._bar_at
    f._place_toolbar()                    # 예외 없이 돌아옴 — 지워진 그릇의 geometry를 읽기 전에 그만둠
    assert bar.parent() is f.overlays[0] and bar.pos() == spot and f._bar_at == at     # 옮기지도 놓지도 적지도 않음


def test_bar_stale_is_false_when_the_holder_is_deleted(frame_for):
    f, _ = frame_with_a_deleted_holder(frame_for)
    assert not f._bar_stale()             # 놓을 그릇이 없음 — 따라가기 틱(_catch_up)이 다시 놓으려 들지 않고 예외도 없음


def test_press_rereads_the_holder_after_finishing_a_missed_release(frame_for, monkeypatch):
    """놓친 놓음을 정리하는 동안(_finish_missed_release) 그릇이 바뀌면 그 누름은 옛 그릇의 것 — 틀 누름으로 치지 않음
    (정리 앞에서 읽어 둔 답을 다시 쓰지 않고 그 자리에서 다시 읽음; Task 4에서는 그 정리 안에서 그릇을 다시 고름)."""
    f = frame_for([A, B], (A, (50, 40, 100, 80)))
    f.show()

    def crossed():                        # 정리 안에서 틀이 화면 B로 넘어감 — 그릇은 이제 화면 B의 창
        f._spec, f._rect = B, (850, 40, 100, 80)

    monkeypatch.setattr(f, "_finish_missed_release", crossed)
    f._press(f.overlays[0], (880, 70), Qt.LeftButton)
    assert f._holder() is f.overlays[1]
    assert f._drag is None                # 옛 그릇(화면 A의 창)에서 온 누름 — 틀 안의 점이어도 끌기를 시작하지 않음
    f._press(f.overlays[1], (880, 70), Qt.LeftButton)
    assert f._drag is not None and f._drag["kind"] == "move"      # 같은 점을 지금 그릇에서 누르면 끌기 (위 누름이 버려진 까닭은 그릇뿐)
