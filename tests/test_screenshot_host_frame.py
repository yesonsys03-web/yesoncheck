"""스크린샷 틀이 그릇을 고르고 바꿈 (Windows 창 안 틀) — 진짜 ScreenshotFrame + 진짜 WindowHost, 고르기의 재료(영상 영역·창 안쪽·창의 화면·
최소화)는 시험이 줌(플레이어에 잇는 것은 Task 5).

화면은 offscreen — ScreenSpec은 지어낸 것이고 마우스·키는 QApplication.sendEvent로 그릇에 직접 보냄(전역 점 → 그 그릇의 지역 점).
offscreen은 보인 창을 (나중에) 활성으로 만들어 틀을 연 뒤에는 따로 된 틀 창이 활성 — 포커스를 보는 시험은 f.activate() 뒤 이벤트를 한 번 돌림.
"""

from types import SimpleNamespace

import pytest
from PyQt5 import sip
from PyQt5.QtCore import QEvent, QPoint, QRect, Qt
from PyQt5.QtGui import QKeyEvent, QMouseEvent
from PyQt5.QtWidgets import QApplication, QMainWindow, QWidget

from tests.shot_slot_errors import slot_errors  # noqa: F401 (autouse 픽스처 — Qt 슬롯에서 빠져나간 예외를 실패로)
from tests.shot_frame_patch import patch_frame_global
from tests.test_screenshot_frame import A, B, ErrorRecorder, alpha, wait_until
from yesoncheck import screenshot_frame
from yesoncheck import screenshot_marks as sm
from yesoncheck import screenshot_rules as sr
from yesoncheck import screenshot_toolbar
from yesoncheck import screenshot_window_host

START = (200, 180, 120, 90)     # 가운데 (260, 225)는 영상 안, 잡는 바깥 사각형 (194, 174, 133, 103)도 창 안쪽 (100..700, 80..480) 안

_seen_lines = []                # lines()가 이 시험에서 지금까지 읽은 기록 줄 (capsys는 읽을 때마다 비움)


@pytest.fixture(autouse=True)
def _fresh_lines():
    _seen_lines.clear()
    yield


def lines(capsys):
    """이 시험이 지금까지 남긴 기록 중 그릇 줄(`틀을 `이 든 줄) — 여러 번 불러도 처음부터."""
    _seen_lines.extend(line for line in capsys.readouterr().out.splitlines() if "틀을 " in line)
    return list(_seen_lines)


def on(widget, kind, point_global, button=Qt.LeftButton):
    """전역 점의 마우스 이벤트를 그릇에 보냄 — 창 안 위젯이면 origin(), 틀 창이면 geometry의 왼쪽 위를 빼서. MouseMove의 button은 눌린 단추들."""
    if isinstance(widget, screenshot_window_host.WindowHost):
        ox, oy = widget.origin()
    else:
        corner = widget.geometry().topLeft()
        ox, oy = corner.x(), corner.y()
    local = QPoint(point_global[0] - ox, point_global[1] - oy)
    if kind == QEvent.MouseMove:
        event = QMouseEvent(kind, local, Qt.NoButton, button, Qt.NoModifier)
    else:
        buttons = Qt.NoButton if kind == QEvent.MouseButtonRelease else button
        event = QMouseEvent(kind, local, button, buttons, Qt.NoModifier)
    QApplication.sendEvent(widget, event)


def send_key(widget, key, text="", repeat=False):
    """tests/test_screenshot_player.py의 send_key와 같은 모양."""
    event = QKeyEvent(QEvent.KeyPress, key, Qt.NoModifier, text, repeat)
    event.ignore()
    QApplication.sendEvent(widget, event)
    return event


def expected_geometry(frame):
    """창 안 위젯이 있어야 할 자리(창 기준) — 틀의 잡는 바깥 사각형을 창 안쪽으로 자른 것 − 창 원점."""
    window = frame.parent()
    o = window.mapToGlobal(QPoint(0, 0))
    bx, by, bw, bh = sr.host_bounds(frame.rect, (o.x(), o.y(), window.width(), window.height()))
    return (bx - o.x(), by - o.y(), bw, bh)


def window_bar_place(frame):
    """창 안일 때 도구 줄이 있어야 할 자리(창 기준) — 지금 틀·지금 창 안쪽 크기로 sm.toolbar_place가 주는 곳."""
    window, bar = frame.parent(), frame._toolbar
    o = window.mapToGlobal(QPoint(0, 0))
    x, y, w, h = frame.rect
    return sm.toolbar_place((x - o.x(), y - o.y(), w, h), (bar.width(), bar.height()), (window.width(), window.height()), screenshot_frame.HINT_GAP)


@pytest.fixture
def host_frame(qapp, monkeypatch):
    """host_frame.make(…) → 보인 틀. 플레이어 창 대역 host_frame.window(자리 (100, 80), 600×400, 활성), 바꿀 수 있는 재료 host_frame.mats.
    틀의 error_window는 기록 대역(host_frame.errors) — 끝날 때 기록이 있으면 실패(처리기가 조용히 실패하지 않게)."""
    errors = ErrorRecorder()
    patch_frame_global(monkeypatch, "error_window", errors)
    window = QMainWindow()
    window.setGeometry(100, 80, 600, 400)
    window.show()
    window.activateWindow()
    assert wait_until(window.isActiveWindow)
    mats = {"video": (150, 130, 300, 200), "screen": ("", A.geometry), "minimized": False}
    made = []

    def read_materials():
        o = window.mapToGlobal(QPoint(0, 0))
        return sr.HostMaterials(mats["video"], (o.x(), o.y(), window.width(), window.height()), mats["screen"], mats["minimized"])

    def make(screens=(A,), start=(A, START), mode="auto", materials=True):
        frame = screenshot_frame.ScreenshotFrame(screens, start, lambda: (A, START), window)
        if materials:
            frame.host_materials = read_materials
        frame.host_mode = mode
        frame.show_phrase_menu = lambda m, p: None
        frame.app_state = lambda: Qt.ApplicationActive
        made.append(frame)
        frame.show()
        qapp.processEvents()
        return frame

    yield SimpleNamespace(make=make, window=window, mats=mats, errors=errors)
    for frame in made:
        if not sip.isdeleted(frame):
            frame.close(immediate=True)
    if not sip.isdeleted(window):
        sip.delete(window)
    assert errors.reports == [], f"틀의 처리기가 실패함: {errors.reports}"


def test_opens_in_window_from_the_first_paint(host_frame, monkeypatch, capsys):
    painted = []
    real = screenshot_frame.ScreenshotFrame._paint
    monkeypatch.setattr(screenshot_frame.ScreenshotFrame, "_paint", lambda self, *a: painted.append(real(self, *a)) or painted[-1])
    f = host_frame.make()
    host = f.window_host
    assert f.in_window and host.isVisible() and host.parentWidget() is host_frame.window and host.windowHandle() is None and not host.testAttribute(Qt.WA_NativeWindow)
    assert host.geometry().getRect() == expected_geometry(f)
    assert painted and all(p is None for p in painted) and f.overlays[0].painted_frame is None
    assert all(o.isVisible() for o in f.overlays)                   # 틀 창은 보인 채 아무것도 그리지 않음 (§7.11.1)
    assert lines(capsys) == ["[스크린샷] 틀을 플레이어 창 안에 그림 (화면 1)"]


def test_drag_off_the_video_inside_the_window_switches_on_release(host_frame, capsys):
    f = host_frame.make(); f.set_tool("move"); host = f.window_host
    on(host, QEvent.MouseButtonPress, (260, 225))
    on(host, QEvent.MouseMove, (460, 225), Qt.LeftButton)          # 가운데 (460, 225): 영상(150..450) 밖, 창 안 — 누르는 동안은 그대로
    assert f.rect[0] == 400 and f.in_window
    on(host, QEvent.MouseButtonRelease, (460, 225))
    assert not f.in_window and not host.isVisible()
    assert lines(capsys)[-1] == "[스크린샷] 틀을 따로 된 창에 그림 (화면 1 — 영상 밖)"


def drag_off_video(f):
    """창 안에서 틀을 x 400(가운데 460 — 영상 밖, 창 안)으로 옮겨 놓음 → 따로 된 창."""
    f.set_tool("move"); host = f.window_host
    on(host, QEvent.MouseButtonPress, (260, 225))
    on(host, QEvent.MouseMove, (460, 225), Qt.LeftButton)
    on(host, QEvent.MouseButtonRelease, (460, 225))
    assert not f.in_window


def test_drag_back_onto_video_switches_on_release(host_frame, capsys):
    f = host_frame.make(); drag_off_video(f); overlay = f.overlays[0]
    on(overlay, QEvent.MouseButtonPress, (460, 225))
    on(overlay, QEvent.MouseMove, (260, 225), Qt.LeftButton)
    assert f.rect[0] == 200 and not f.in_window                    # 놓기 전 — 누르는 동안은 그대로
    on(overlay, QEvent.MouseButtonRelease, (260, 225))
    assert f.in_window and f.window_host.isVisible() and lines(capsys)[-1] == "[스크린샷] 틀을 플레이어 창 안에 그림 (화면 1)"


def test_drag_out_of_window_switches_at_the_clip_moment_and_host_keeps_the_press(host_frame, capsys):
    f = host_frame.make(); f.set_tool("move"); host = f.window_host; at = host.geometry()
    on(host, QEvent.MouseButtonPress, (260, 225))
    on(host, QEvent.MouseMove, (660, 225), Qt.LeftButton)          # 틀 x 600 → 틀 오른쪽 720 > 700 (틀 자체가 창 밖)
    assert not f.in_window and host.is_empty and host.isVisible() and host.pressed
    assert f.overlays[0].painted_frame == (600, 180, 120, 90)      # 따로 된 창이 바로(동기) 그림
    on(host, QEvent.MouseMove, (680, 225), Qt.LeftButton)          # 누름은 비운 위젯이 계속 받음 (자리는 그대로)
    assert host.geometry() == at and f.rect[0] == 620
    on(host, QEvent.MouseButtonRelease, (680, 225))
    assert not host.isVisible() and not host.pressed and not f.in_window
    assert lines(capsys)[-1] == "[스크린샷] 틀을 따로 된 창에 그림 (화면 1 — 창 밖으로 나감)" and len(lines(capsys)) == 2


def test_right_click_cancel_after_the_drag_left_the_window_hides_the_emptied_host_on_the_release(host_frame):
    """창 밖으로 끌어 비운 창 안 위젯 — 오른쪽 클릭으로 끌기를 버려도 왼쪽은 아직 눌림(놓음을 받을 위젯이라 그때는 비운 채 둠), 왼쪽을 놓는
    그 차례에 숨김 (따라가기 확인을 기다리지 않음 — 이 준비물에는 확인 타이머가 없음)."""
    f = host_frame.make(); f.set_tool("move"); host = f.window_host
    on(host, QEvent.MouseButtonPress, (260, 225))
    on(host, QEvent.MouseMove, (660, 225), Qt.LeftButton)
    assert not f.in_window and host.is_empty and host.isVisible() and host.pressed
    on(host, QEvent.MouseButtonPress, (660, 225), Qt.RightButton)
    on(host, QEvent.MouseButtonRelease, (660, 225), Qt.RightButton)
    assert f.rect[0] == 600 and not f.in_window and host.isVisible() and host.pressed
    on(host, QEvent.MouseButtonRelease, (660, 225))
    assert not host.isVisible() and not host.pressed and not f.in_window


def test_right_click_cancel_off_the_video_switches_at_the_cancel(host_frame, capsys):
    """창 안에서 영상 밖으로 끄는 중(누르는 동안 그대로 창 안) 오른쪽 클릭으로 끌기를 버리면 그 차례에 다시 고름 — 끌기가 끝났으므로 놓을 때까지
    미루지 않고 따로 된 창으로(왼쪽은 아직 눌림이라 창 안 위젯은 비우기만), 왼쪽을 놓으면 숨김."""
    f = host_frame.make(); f.set_tool("move"); host = f.window_host
    on(host, QEvent.MouseButtonPress, (260, 225))
    on(host, QEvent.MouseMove, (460, 225), Qt.LeftButton)
    assert f.in_window
    on(host, QEvent.MouseButtonPress, (460, 225), Qt.RightButton)
    on(host, QEvent.MouseButtonRelease, (460, 225), Qt.RightButton)
    assert f.rect[0] == 400 and not f.in_window and host.is_empty and host.isVisible()
    assert lines(capsys)[-1] == "[스크린샷] 틀을 따로 된 창에 그림 (화면 1 — 영상 밖)"
    on(host, QEvent.MouseButtonRelease, (460, 225))
    assert not host.isVisible() and not f.in_window


def test_handle_drag_past_the_window_switches_at_that_moment(host_frame):
    f = host_frame.make(); host = f.window_host
    on(host, QEvent.MouseButtonPress, (320, 270))                  # 오른쪽 아래 손잡이
    on(host, QEvent.MouseMove, (720, 300), Qt.LeftButton)
    assert f.rect == (200, 180, 520, 120) and not f.in_window and host.is_empty


def test_reset_brings_the_frame_back_into_the_window(host_frame):
    f = host_frame.make(); drag_off_video(f)
    f.request_reset()
    assert f.rect == START and f.in_window and f.window_host.isVisible()


def test_minimized_window_never_switches(host_frame, capsys):
    f = host_frame.make()
    host_frame.mats.update(minimized=True, video=(600, 400, 10, 10))
    f.check_holder()
    assert f.in_window and len(lines(capsys)) == 1
    host_frame.mats["minimized"] = False
    f.check_holder()
    assert not f.in_window and lines(capsys)[-1].endswith("(화면 1 — 영상 밖)")


def test_other_window_screen_is_overlay(host_frame, capsys):
    f = host_frame.make(); host_frame.mats["screen"] = ("X", A.geometry); f.check_holder()
    assert not f.in_window and lines(capsys)[-1] == "[스크린샷] 틀을 따로 된 창에 그림 (화면 1 — 다른 화면)"


def test_drag_to_another_screen_switches_while_pressing(host_frame, capsys):
    f = host_frame.make(screens=(A, B)); f.set_tool("move"); host = f.window_host
    on(host, QEvent.MouseButtonPress, (260, 225))
    on(host, QEvent.MouseMove, (900, 225), Qt.LeftButton)          # 가운데가 B로 — 누르는 중에도 바로
    assert f.spec == B and not f.in_window and host.is_empty and f.overlays[1].painted_frame is not None
    assert lines(capsys)[-1] == "[스크린샷] 틀을 따로 된 창에 그림 (화면 2 — 다른 화면)"


def test_escape_mode_never_makes_a_host(host_frame, capsys):
    f = host_frame.make(mode="overlay"); f.check_holder(); f.check_holder()
    assert f.window_host is None and not f.in_window
    assert lines(capsys) == ["[스크린샷] 틀을 따로 된 창에 그림 (화면 1 — 탈출구)"]


def test_no_materials_is_the_old_path(host_frame, capsys):
    f = host_frame.make(materials=False); f.check_holder()
    assert f.window_host is None and not f.in_window and lines(capsys) == []
    assert f._toolbar.parent() is f.overlays[0]


def test_toolbar_and_note_are_window_children(host_frame):
    f = host_frame.make(); bar = f._toolbar; w = host_frame.window; o = w.mapToGlobal(QPoint(0, 0))
    x, y, fw, fh = f.rect
    assert bar.parent() is w and bar.note_label.parent() is w
    assert (bar.x(), bar.y()) == sm.toolbar_place((x - o.x(), y - o.y(), fw, fh), (bar.width(), bar.height()),
                                                   (w.width(), w.height()), screenshot_frame.HINT_GAP)
    assert f.window_host.stack_ok([bar, bar.note_label])
    drag_off_video(f)
    assert bar.parent() is f.overlays[0] and bar.note_label.parent() is f.overlays[0] and bar.isVisible()


def test_toolbar_is_left_aligned_in_a_narrow_window(host_frame):
    host_frame.window.resize(220, 400); host_frame.mats["video"] = (100, 90, 200, 200)
    f = host_frame.make(start=(A, (110, 100, 60, 40)))
    assert f.in_window and f._toolbar.width() > 220 and f._toolbar.x() == 0


def test_log_lines_only_on_change(host_frame, capsys):
    f = host_frame.make()
    for _ in range(3):
        f.check_holder()
    assert len(lines(capsys)) == 1


def test_lost_release_after_drag_out_is_cleared_by_the_next_press(host_frame):     # Review Focus 2
    f = host_frame.make(); f.set_tool("move"); host = f.window_host
    on(host, QEvent.MouseButtonPress, (260, 225))
    on(host, QEvent.MouseMove, (660, 225), Qt.LeftButton)          # 비움 — 놓음은 오지 않음(잃음)
    overlay = f.overlays[0]
    on(overlay, QEvent.MouseButtonPress, (660, 225))               # 새 누름은 따로 된 창에
    assert not host.isVisible() and not host.pressed
    on(overlay, QEvent.MouseMove, (680, 225), Qt.LeftButton)
    on(overlay, QEvent.MouseButtonRelease, (680, 225))
    assert f.rect[0] == 620 and not f.in_window


def test_press_that_hides_the_host_is_not_kept_as_its_press(host_frame, qapp):     # Review Focus 2의 형제
    """놓음을 잃은 끌기가 영상 밖·창 안에서 멈춤(누르는 동안 그대로 — 창 안 위젯이 보이고 잡는 자리도 그대로) → 다음 누름이 그 위젯에 옴:
    놓음 정리가 따로 된 창으로 바꾸며 그 위젯을 숨기므로 이 누름은 숨은 위젯의 누름으로 남지 않음. 남으면 다음 왼쪽 누름 전까지 R로 창 안에
    돌아와도 키 포커스가 옮겨지지 않고, 다시 나갈 때 위젯이 숨지 않고 빈 채 보임."""
    f = host_frame.make(); f.set_tool("move"); host = f.window_host
    f.activate(); qapp.processEvents()
    on(host, QEvent.MouseButtonPress, (260, 225))
    on(host, QEvent.MouseMove, (460, 225), Qt.LeftButton)          # 영상 밖, 창 안 — 놓음은 오지 않음(잃음)
    assert f.in_window and host.isVisible() and host.pressed
    on(host, QEvent.MouseButtonPress, (460, 225))                  # 새 누름이 아직 보이는 창 안 위젯에
    qapp.processEvents()
    assert not f.in_window and not host.isVisible() and not host.pressed
    assert QApplication.focusWidget() is f.overlays[0]
    f.request_reset()                                               # R — 창 안으로 (왼쪽 누름 없이)
    qapp.processEvents()
    assert f.in_window and QApplication.focusWidget() is host
    host_frame.mats["video"] = (600, 400, 10, 10); f.check_holder()
    assert not f.in_window and not host.isVisible()


def test_eraser_tracking_on_the_host(host_frame):
    f = host_frame.make(); f.set_tool("eraser"); host = f.window_host
    assert host.hasMouseTracking()
    on(host, QEvent.MouseMove, (260, 225), Qt.NoButton)
    assert f._ring == (260, 225)
    f.set_tool("move")
    assert not host.hasMouseTracking()


def test_go_away_hides_both_holders_and_revive_rechooses(host_frame, capsys):
    f = host_frame.make(); host, bar = f.window_host, f._toolbar
    f.go_away("modal")
    assert not host.isVisible() and not bar.isVisible() and not any(o.isVisible() for o in f.overlays)
    host_frame.mats["video"] = (600, 400, 10, 10)
    f.activate()                                                    # 비움이면 되살림 → 규칙으로 다시 고름
    assert not f.in_window and bar.parent() is f.overlays[0] and bar.isVisible()
    assert lines(capsys)[-1].endswith("(화면 1 — 영상 밖)")


def test_activate_in_window_focuses_the_host_and_player_window_focus_keeps_it_awake(host_frame, qapp):
    f = host_frame.make(); f.activate(); qapp.processEvents()
    assert QApplication.focusWidget() is f.window_host and f._awake
    f._on_focus_window(host_frame.window.windowHandle())
    assert f._awake                                                 # 플레이어 창 자신은 깨우기를 끄지 않음
    f.go_away("modal"); f.modal_open = lambda: False
    f._on_focus_window(host_frame.window.windowHandle())            # 모달이 닫혀 포커스가 돌아옴 — 되살림은 그대로
    assert f.window_host.isVisible()


def test_frame_change_while_minimized_skips_fit(host_frame):                       # 사전 검사 8
    f = host_frame.make(); host = f.window_host; at = host.geometry()
    host_frame.mats["minimized"] = True
    host_frame.window.resize(50, 50)                                 # 창 안쪽 (100, 80, 50, 50) — 틀과 안 만남: 여기서 fit을 부르면 host_bounds가 ValueError
    f.follow_picture((150, 130, 450, 330), (160, 130, 460, 330))     # 그림이 10px 옮겨짐 → 틀도 → _frame_changed
    assert f.rect[0] == START[0] + 10 and f.in_window and host.geometry() == at


def test_busy_frame_does_not_switch(host_frame):
    f = host_frame.make()
    send_key(f.window_host, Qt.Key_Return)                          # 복사 청함 → 바쁨
    assert f.is_busy
    host_frame.mats["video"] = (600, 400, 10, 10); f.check_holder()
    assert f.in_window


# 계획의 시험 목록 밖 — 구현 설명이 약속한 것을 고정 ---------------------------------------------------

def test_moving_inside_the_window_refits_the_host(host_frame):
    """창 안에서 틀을 옮기거나 키우면 창 안 위젯의 자리가 그 차례에 따라옴(_frame_changed → fit)."""
    f = host_frame.make(); f.set_tool("move"); host = f.window_host
    on(host, QEvent.MouseButtonPress, (260, 225))
    on(host, QEvent.MouseMove, (300, 245), Qt.LeftButton)          # 가운데 (300, 245) — 영상 안
    assert f.rect == (240, 200, 120, 90) and f.in_window and host.geometry().getRect() == expected_geometry(f) == (134, 114, 133, 103)
    on(host, QEvent.MouseButtonRelease, (300, 245))
    on(host, QEvent.MouseButtonPress, (360, 290))                  # 오른쪽 아래 손잡이
    on(host, QEvent.MouseMove, (380, 300), Qt.LeftButton)
    on(host, QEvent.MouseButtonRelease, (380, 300))
    assert f.rect == (240, 200, 140, 100) and f.in_window and host.geometry().getRect() == expected_geometry(f) == (134, 114, 153, 113)


def test_holder_helpers_name_the_window_holder(host_frame, qapp):
    f = host_frame.make(); w = host_frame.window; o = w.mapToGlobal(QPoint(0, 0))
    assert f._holder() is f.window_host and f._holder_key() == "window"
    assert f._bar_space() == (w, (o.x(), o.y()), (w.width(), w.height())) and f._local_frame(0) is None
    f.activate(); qapp.processEvents()
    assert f._holder_active()
    w.setFocus()                                                    # 플레이어 창은 활성 그대로, 포커스만 창 안 위젯 밖으로
    assert w.isActiveWindow() and not f._holder_active()
    bar = f._toolbar
    assert f._host_widgets() == [bar, bar.note_label]               # 플레이어 창의 자식일 때만 창 안 위젯과 함께 다룸
    drag_off_video(f)
    assert f._holder() is f.overlays[0] and f._holder_key() == 0 and f._host_widgets() == []


def test_failed_fit_leaves_the_frame_in_the_overlay(host_frame, monkeypatch, capsys):
    """창 안으로 바꾸다 창 안 위젯 맞추기가 실패하면 예외는 그대로 올라가고 틀은 따로 된 창 그대로 — '창 안'으로 적히거나(위젯은 숨은 채)
    바꿈 기록 줄이 남지 않음. 다음 고르기가 다시 시도함."""
    host_frame.mats["video"] = (600, 400, 10, 10)
    f = host_frame.make()
    assert not f.in_window and len(lines(capsys)) == 1
    failing = {"on": True}
    real_fit = screenshot_window_host.WindowHost.fit

    def fit(self, rect):
        if failing["on"]:
            raise RuntimeError("시험: 창 안 위젯 맞추기 실패")
        return real_fit(self, rect)

    monkeypatch.setattr(screenshot_window_host.WindowHost, "fit", fit)
    host_frame.mats["video"] = (150, 130, 300, 200)
    with pytest.raises(RuntimeError, match="맞추기 실패"):
        f.check_holder()
    assert not f.in_window and not f.window_host.isVisible() and f._toolbar.parent() is f.overlays[0]
    assert len(lines(capsys)) == 1
    failing["on"] = False
    f.check_holder()
    assert f.in_window and f.window_host.isVisible() and lines(capsys)[-1] == "[스크린샷] 틀을 플레이어 창 안에 그림 (화면 1)"


@pytest.mark.parametrize("minimized", [False, True], ids=["normal", "minimized"])
def test_one_decision_reads_the_materials_once(host_frame, minimized):
    """한 결정(따라가기 확인 한 번·틀이 바뀐 차례 한 번)은 재료(플레이어 상태)를 한 번만 읽음 — 고르기와 창 안 위젯 맞추기가 같은 값을 봄."""
    f = host_frame.make(); f.set_tool("move"); host = f.window_host
    host_frame.mats["minimized"] = minimized
    reads, read = [], f.host_materials
    f.host_materials = lambda: reads.append(1) or read()
    f.check_holder()
    assert len(reads) == 1
    del reads[:]
    on(host, QEvent.MouseButtonPress, (260, 225))
    assert reads == []
    on(host, QEvent.MouseMove, (300, 245), Qt.LeftButton)          # 틀이 옮겨짐 → _frame_changed 한 번
    assert f.rect == (240, 200, 120, 90) and f.in_window and len(reads) == 1


def test_check_holder_puts_the_stack_back_on_top(host_frame):
    f = host_frame.make(); host, bar = f.window_host, f._toolbar
    other = QWidget(host_frame.window)                             # 다른 코드가 나중에 올린 자식 (V 모드의 영상 위 컨트롤 등)
    other.show()
    other.raise_()
    assert not host.stack_ok([bar, bar.note_label])
    f.check_holder()
    assert host.stack_ok([bar, bar.note_label])


def test_host_paints_the_frame(host_frame, qapp):
    """창 안 위젯이 틀을 창 그림 안에 그림 — 테두리의 흰 줄이 창을 그린 그림의 그 자리에."""
    f = host_frame.make(); w = host_frame.window; o = w.mapToGlobal(QPoint(0, 0))
    image = w.grab().toImage()
    x, y = f.rect[0] - o.x(), f.rect[1] + 20 - o.y()               # 왼쪽 테두리, 손잡이(모서리·가운데)에서 떨어진 곳
    assert image.pixelColor(x, y).getRgb()[:3] == (255, 255, 255)
    assert image.pixelColor(x - 2, y).getRgb()[:3] != (255, 255, 255)      # 테두리 밖은 창 바탕 그대로


def test_marks_repaint_the_host_only(host_frame):
    """창 안이면 표시의 다시 그리기는 창 안 위젯의 그 자리만(위젯 기준 좌표) — 따로 된 창은 건드리지 않음."""
    f = host_frame.make(); f.set_tool("pencil"); host = f.window_host; overlay = f.overlays[0]
    seen, other = [], []
    host.update = lambda *args: seen.append(args)
    overlay.update = lambda *args: other.append(args)
    on(host, QEvent.MouseButtonPress, (260, 225))
    ox, oy = host.origin()
    assert seen and all(len(args) == 1 and isinstance(args[0], QRect) for args in seen) and other == []
    assert seen[-1][0].contains(QPoint(260 - ox, 225 - oy))
    del seen[:]
    f._repaint()                                                    # 전부 — 틀 창들과 함께 창 안 위젯도
    assert seen == [()] and other == [()]


def test_shut_hides_the_host_and_the_toolbar(host_frame, qapp):
    f = host_frame.make(); host, bar = f.window_host, f._toolbar
    f.activate(); qapp.processEvents()
    f.show_note("복사됨", 5000)
    assert QApplication.focusWidget() is host and bar.note_label.isVisible()
    f.shut()
    assert not host.isVisible() and not bar.isVisible() and not bar.note_label.isVisible()
    assert QApplication.focusWidget() is host_frame.window         # 포커스가 숨은 위젯에 남지 않음


def test_revive_in_window_shows_the_toolbar_again(host_frame):
    f = host_frame.make(); host, bar = f.window_host, f._toolbar
    f.go_away("modal")
    f.activate()
    assert f.in_window and host.isVisible() and bar.isVisible() and not bar.note_label.isVisible()
    assert host.stack_ok([bar, bar.note_label])
    f.show_note("복사됨", 5000)
    f.go_away("modal")
    assert not bar.note_label.isVisible()
    f.activate()
    assert bar.isVisible() and bar.note_label.isVisible()          # 잠깐 글은 타이머가 도는 동안만 함께 되살아남


def test_revive_refits_a_frame_that_moved_while_away(host_frame):
    """비운 동안 따라간 틀 — 숨은 창 안 위젯은 맞추지 않고(보이지 않음), 되살릴 때 맞춤."""
    f = host_frame.make(); host = f.window_host; at = host.geometry()
    f.go_away("modal")
    f.follow_picture((150, 130, 450, 330), (160, 130, 460, 330))
    assert f.rect[0] == START[0] + 10 and host.geometry() == at
    f.activate()
    assert host.isVisible() and host.geometry().getRect() == expected_geometry(f) == (104, 94, 133, 103)


def test_toolbar_set_shown(qapp):
    parent = QWidget()
    try:
        bar = screenshot_toolbar.MarkToolbar(parent)
        parent.show()
        bar.show()
        bar.set_shown(False)
        assert not bar.isVisible() and not bar.note_label.isVisible()
        bar.set_shown(True)
        assert bar.isVisible() and not bar.note_label.isVisible()  # 떠 있지 않던 잠깐 글은 그대로 숨음
        bar.show_note("복사됨", 5000)
        bar.set_shown(False)
        assert not bar.isVisible() and not bar.note_label.isVisible()
        bar.set_shown(True)
        assert bar.isVisible() and bar.note_label.isVisible()      # 타이머가 도는 동안만 함께 보임
    finally:
        sip.delete(parent)


def test_switching_moves_focus_only_when_it_was_on_the_old_holder(host_frame, qapp):
    f = host_frame.make(); host, overlay = f.window_host, f.overlays[0]
    f.activate(); qapp.processEvents()
    assert QApplication.focusWidget() is host
    host_frame.mats["video"] = (600, 400, 10, 10); f.check_holder(); qapp.processEvents()
    assert not f.in_window and QApplication.focusWidget() is overlay and f._awake      # 창 안 위젯 → 따로 된 창
    host_frame.mats["video"] = (150, 130, 300, 200); f.check_holder(); qapp.processEvents()
    assert f.in_window and QApplication.focusWidget() is host and f._awake             # 따로 된 창 → 창 안 위젯
    host_frame.window.setFocus()                                    # 포커스가 틀 밖(플레이어의 다른 칸)이면 그릇을 바꿔도 그대로
    host_frame.mats["video"] = (600, 400, 10, 10); f.check_holder(); qapp.processEvents()
    assert not f.in_window and QApplication.focusWidget() is host_frame.window and host_frame.window.isActiveWindow()


def test_reset_from_another_screen_moves_focus_into_the_window(host_frame, qapp):
    """다른 화면의 틀 창이 키 포커스를 가진 채 R로 창 안에 오면 포커스도 창 안 위젯으로 — 바꾸는 차례에는 틀의 화면이 이미 처음 자리의
    화면이라 '옛 그릇'이 포커스를 가진 창(다른 화면의 틀 창)이 아님."""
    f = host_frame.make(screens=(A, B)); f.set_tool("move"); host = f.window_host
    on(host, QEvent.MouseButtonPress, (260, 225))
    on(host, QEvent.MouseMove, (900, 225), Qt.LeftButton)
    on(host, QEvent.MouseButtonRelease, (900, 225))
    f.activate(); qapp.processEvents()
    other = f.overlays[1]
    assert f.spec == B and not f.in_window and QApplication.focusWidget() is other
    send_key(other, Qt.Key_R, "r")
    qapp.processEvents()
    assert f.spec == A and f.in_window and QApplication.focusWidget() is host and f._awake


def test_focus_to_another_window_still_turns_awake_off(host_frame, qapp):
    """깨우기 끄기를 건너뛰는 것은 창 안일 때의 플레이어 창뿐 — 앱 밖(None)과, 따로 된 창일 때의 플레이어 창은 예전처럼 끔."""
    f = host_frame.make(); f.activate(); qapp.processEvents()
    f._on_focus_window(None)
    assert not f._awake
    f.activate(); qapp.processEvents()
    host_frame.mats["video"] = (600, 400, 10, 10); f.check_holder()
    assert not f.in_window and f._awake
    f._on_focus_window(host_frame.window.windowHandle())
    assert not f._awake


def test_bar_target_is_none_once_the_host_is_deleted(host_frame):
    """_bar_target의 '지워짐' 검사는 그릇(창 안 위젯)을 봄 — 그릇이 지워졌으면 플레이어 창이 살아 있어도 놓을 곳이 없음: 낡음 판정은 거짓,
    도구 줄 놓기는 아무것도 안 함(예외 없음)."""
    f = host_frame.make(); bar = f._toolbar; at = (bar.x(), bar.y())
    sip.delete(f.window_host)
    assert f._bar_target() is None and f._bar_stale() is False
    f._place_toolbar()
    assert (bar.x(), bar.y()) == at
    f.check_holder()                                                # 따라가기 확인도 예외 없음
    assert f.in_window


def test_deleted_host_is_not_active(host_frame, qapp):
    """그릇이 활성인가 — 창 안 위젯의 C++ 객체가 지워졌으면(플레이어 창의 자식) 예외 없이 거짓 (이웃 접근자들처럼 지워짐을 먼저 봄)."""
    f = host_frame.make(); f.activate(); qapp.processEvents()
    assert f._holder_active()
    sip.delete(f.window_host)
    assert f._holder_active() is False


def test_deleting_the_player_window_deletes_the_host(host_frame):
    """창 안 위젯은 플레이어 창의 자식 — 창이 지워지면 함께 지워져, 창 안일 때 _bar_target은 플레이어 창(도구 줄의 부모)을 읽기 전에 돌아감."""
    f = host_frame.make(); host, bar = f.window_host, f._toolbar
    f.shut()
    sip.delete(host_frame.window)
    assert sip.isdeleted(host) and sip.isdeleted(bar)
    assert f._bar_target() is None and f._bar_stale() is False


@pytest.mark.parametrize("ring, kept", [((260, 225), True), ((205, 225), False)])
def test_eraser_ring_is_redrawn_when_the_window_carries_the_frame(host_frame, qapp, ring, kept):
    """플레이어 창과 함께 옮겨진 틀은 창 안 자리가 그대로라 fit이 아무것도 안 함 — 그래도 지우개 동그라미가 있었으면 창 안 위젯을 다시 그림:
    동그라미는 포인터의 전역 자리라 위젯 안 자리가 달라졌거나(틀 안에 남음), 새 틀 밖이 되어 거둠."""
    f = host_frame.make(); f.set_tool("eraser"); host = f.window_host; w = host_frame.window
    on(host, QEvent.MouseMove, ring, Qt.NoButton)
    assert f._ring == ring
    w.setGeometry(110, 80, 600, 400); qapp.processEvents()          # 창이 오른쪽으로 10px
    assert w.mapToGlobal(QPoint(0, 0)) == QPoint(110, 80)
    at = host.geometry(); seen = []
    host.update = lambda *args: seen.append(args)
    f.follow_picture((150, 130, 450, 330), (160, 130, 460, 330))     # 그림도 창과 함께 10px → 틀도
    assert f.rect[0] == START[0] + 10 and f.in_window and host.geometry() == at
    assert f._ring == (ring if kept else None) and seen == [()]


def test_window_carrying_the_frame_without_a_ring_redraws_nothing(host_frame, qapp):
    """플레이어 창을 옮기기만 하면(틀도 함께 — 창 안 자리 그대로) 창 안 위젯도 틀 창도 다시 그리지 않음 (설계 §7.11.4)."""
    f = host_frame.make(); host = f.window_host; w = host_frame.window; overlay = f.overlays[0]
    qapp.processEvents()
    w.setGeometry(110, 80, 600, 400); qapp.processEvents()
    seen = []
    host.update = lambda *args: seen.append(("host", args))
    overlay.update = lambda *args: seen.append(("overlay", args))
    overlay.repaint = lambda *args: seen.append(("overlay repaint", args))
    f.follow_picture((150, 130, 450, 330), (160, 130, 460, 330))
    assert f.rect[0] == START[0] + 10 and f.in_window and seen == []


def test_away_frame_does_not_switch(host_frame, capsys):
    f = host_frame.make(); bar = f._toolbar
    f.go_away("modal")
    host_frame.mats["video"] = (600, 400, 10, 10); f.check_holder()
    assert f.in_window and bar.parent() is host_frame.window and len(lines(capsys)) == 1


def test_closed_or_cancelled_frame_does_not_switch(host_frame, capsys):
    f = host_frame.make()
    f.request_cancel()                                              # 취소 — 닫는 것은 부른 쪽
    host_frame.mats["video"] = (600, 400, 10, 10); f.check_holder()
    assert f.in_window and len(lines(capsys)) == 1
    host_frame.mats["video"] = (150, 130, 300, 200)
    g = host_frame.make()
    g.shut()                                                        # 닫힘 — 한 번 고른 뒤 열려 있지 않은 틀
    host_frame.mats["video"] = (600, 400, 10, 10); g.check_holder()
    assert g.in_window and not g.window_host.isVisible() and len(lines(capsys)) == 2      # 둘째 줄은 g를 열 때의 것


@pytest.mark.parametrize("screens, to, drew", [((A,), (460, 225), 0), ((A, B), (900, 225), 1)])
def test_reset_back_into_the_window_draws_the_host_before_clearing_the_old_overlay(host_frame, qapp, screens, to, drew):
    """따로 된 창이 틀을 그려 둔 채 창 안으로 돌아오면(R) 새 그릇이 먼저: 창 안 위젯을 맞추고 그리게 한 뒤에야 틀을 그려 둔 창(같은 화면의
    창이든, 틀이 떠나온 다른 화면의 창이든)을 다음 그림(update)에서 지움 — 같은 차례에 바로(repaint) 지우면 창 안 위젯이 그리기 전 한 프레임
    틀이 사라짐(설계 §7.11.4: 한 프레임 둘이 겹쳐 보이는 것이 한 프레임 비는 것보다 덜 눈에 띔)."""
    f = host_frame.make(screens=screens); f.set_tool("move"); host = f.window_host
    on(host, QEvent.MouseButtonPress, (260, 225))
    on(host, QEvent.MouseMove, to, Qt.LeftButton)
    on(host, QEvent.MouseButtonRelease, to)
    old = f.overlays[drew]; spec = screens[drew]
    assert f.spec == spec and not f.in_window and not host.isVisible() and old.painted_frame is not None
    edge = (f.rect[0] - spec.geometry[0], f.rect[1] + 20 - spec.geometry[1])      # 그 창 안의 틀 왼쪽 테두리 (손잡이에서 떨어진 곳)
    assert old.grab().toImage().pixelColor(*edge).getRgb()[:3] == (255, 255, 255)
    calls = []

    def spy(widget, name, method):
        real = getattr(widget, method)
        setattr(widget, method, lambda *args: calls.append((name, method)) or real(*args))

    for name, widget in [("host", host)] + list(enumerate(f.overlays)):
        spy(widget, name, "update")
        spy(widget, name, "repaint")
    spy(host, "host", "fit")
    f.request_reset()
    assert f.spec == A and f.rect == START and f.in_window and host.isVisible()
    assert [call for call in calls if call[1] == "repaint"] == []   # 창 안이면 어느 창도 같은 차례에 바로 그리지 않음
    assert calls.index(("host", "fit")) < calls.index(("host", "update")) < calls.index((drew, "update"))
    assert old.painted_frame is not None                            # 이벤트를 돌리기 전 — 옛 그림 그대로(새 그릇과 한 프레임 겹침)
    qapp.processEvents()
    assert all(o.painted_frame is None for o in f.overlays)
    assert alpha(old.grab().toImage(), *edge) == 0                  # 틀을 그려 두었던 자리가 투명


def test_back_in_window_the_stack_is_on_top_and_the_overlay_stops_drawing(host_frame, qapp):
    """따로 된 창에 있는 동안 다른 자식이 올라와 있어도, 창 안으로 돌아오면 창 안 위젯·도구 줄·잠깐 글이 다시 맨 위 — 옛 틀 창은 틀을 지움."""
    f = host_frame.make(); drag_off_video(f); host, bar, overlay = f.window_host, f._toolbar, f.overlays[0]
    assert overlay.painted_frame == (400, 180, 120, 90)
    other = QWidget(host_frame.window)
    other.show()
    other.raise_()
    on(overlay, QEvent.MouseButtonPress, (460, 225))
    on(overlay, QEvent.MouseMove, (260, 225), Qt.LeftButton)
    on(overlay, QEvent.MouseButtonRelease, (260, 225))
    assert f.in_window and host.stack_ok([bar, bar.note_label])
    qapp.processEvents()
    assert overlay.painted_frame is None


def test_host_made_later_follows_the_eraser_tracking(host_frame):
    """따로 된 창에서 열린 뒤 지우개 도구로 바꾸고 창 안으로 — 그때 만드는 창 안 위젯도 마우스 추적이 켜져 있음."""
    host_frame.mats["video"] = (600, 400, 10, 10)
    f = host_frame.make(); f.set_tool("eraser")
    assert not f.in_window and f.window_host is None
    host_frame.mats["video"] = (150, 130, 300, 200); f.check_holder()
    assert f.in_window and f.window_host.hasMouseTracking()


def test_revive_without_activation_puts_the_stack_back_on_top(host_frame):
    """모달이 닫혀 저절로 되살아날 때(활성·포커스는 뺏지 않음)도 창 안 위젯·도구 줄·잠깐 글이 맨 위 — 비운 동안 다른 자식이 올라왔어도."""
    f = host_frame.make(); host, bar = f.window_host, f._toolbar
    f.go_away("modal")
    other = QWidget(host_frame.window)
    other.show()
    other.raise_()
    f.modal_open = lambda: False
    f._on_focus_window(host_frame.window.windowHandle())
    assert not f.is_away and host.isVisible() and bar.isVisible() and host.stack_ok([bar, bar.note_label])


def test_focus_moves_to_the_overlay_only_after_the_release(host_frame, qapp):
    """누르는 중에 따로 된 창으로 바뀌면 키 포커스는 놓을 때까지 창 안 위젯에 — 마우스를 잡은 창이 있는 동안 다른 창을 활성으로 만들지 않음."""
    f = host_frame.make(); f.set_tool("move"); host, overlay = f.window_host, f.overlays[0]
    f.activate(); qapp.processEvents()
    assert QApplication.focusWidget() is host
    on(host, QEvent.MouseButtonPress, (260, 225))
    on(host, QEvent.MouseMove, (660, 225), Qt.LeftButton)          # 창 밖으로 — 그 순간 따로 된 창
    qapp.processEvents()
    assert not f.in_window and host.pressed and QApplication.focusWidget() is host and host_frame.window.isActiveWindow()
    on(host, QEvent.MouseButtonRelease, (660, 225))
    qapp.processEvents()
    assert not host.isVisible() and QApplication.focusWidget() is overlay and f._awake


# 따라가기 확인(check_holder)이 창 안 위젯을 틀에 맞춰 둠 — 그리기와 입력이 늘 같은 변환 (설계 §7.11.4) -----------------------

def test_check_holder_refits_the_host_after_the_window_moved_without_the_frame(host_frame, qapp):
    """따라가지 않는 틀(영상이 없을 때 등)은 창을 옮겨도 화면의 제자리 — 창 안 위젯은 창의 자식이라 창과 함께 옮겨져 틀에서 벗어나므로, 다음
    확인이 틀의 자리로 다시 맞추고 도구 줄도 다시 놓음: 그린 틀이 찍을 자리에."""
    f = host_frame.make(); host, bar, w = f.window_host, f._toolbar, host_frame.window
    before = (bar.x(), bar.y())
    assert not f.following
    w.setGeometry(132, 102, 600, 400); qapp.processEvents()         # 창만 (32, 22) — 따라가기 없음
    o = w.mapToGlobal(QPoint(0, 0))
    assert o == QPoint(132, 102) and f.rect == START and host.geometry().getRect() != expected_geometry(f)
    f.check_holder()
    assert f.in_window and host.geometry().getRect() == expected_geometry(f) == (62, 72, 133, 103)
    x, y, fw, fh = f.rect
    assert (bar.x(), bar.y()) == sm.toolbar_place((x - o.x(), y - o.y(), fw, fh), (bar.width(), bar.height()),
                                                   (w.width(), w.height()), screenshot_frame.HINT_GAP) != before
    assert not f._bar_stale()
    image = w.grab().toImage()
    assert image.pixelColor(x - o.x(), y + 20 - o.y()).getRgb()[:3] == (255, 255, 255)      # 틀의 왼쪽 테두리가 찍을 자리에
    assert image.pixelColor(x - o.x() - 2, y + 20 - o.y()).getRgb()[:3] != (255, 255, 255)


def test_check_holder_fits_the_host_once_the_window_is_no_longer_minimized(host_frame):
    """최소화된 동안 되살아난 틀 — 그때는 고르지도 맞추지도 않음(창 안쪽을 믿을 수 없음). 최소화가 풀린 뒤의 확인이 맞춤."""
    f = host_frame.make(); host = f.window_host; at = host.geometry()
    f.go_away("modal")
    f.follow_picture((150, 130, 450, 330), (160, 130, 460, 330))     # 비운 동안 틀이 10px 따라감
    host_frame.mats["minimized"] = True
    f.activate()                                                    # 되살림
    assert host.isVisible() and host.geometry() == at and f.rect[0] == START[0] + 10
    host_frame.mats["minimized"] = False
    f.check_holder()
    assert f.in_window and host.geometry().getRect() == expected_geometry(f) == (104, 94, 133, 103)
    assert not f._bar_stale()


def test_check_holder_with_nothing_changed_only_looks(host_frame, qapp):
    """확인은 틱마다(30ms) 불림 — 바뀐 것이 없으면 도구 줄을 다시 놓지도, 창 안 위젯·틀 창을 다시 그리게 하지도 않고 쌓는 차례만 봄."""
    f = host_frame.make(); host, overlay = f.window_host, f.overlays[0]; at = host.geometry()
    qapp.processEvents()
    seen = []
    f._place_toolbar = lambda: seen.append("도구 줄")
    f._raise_stack = lambda: seen.append("올림")
    for name, widget in (("창 안 위젯", host), ("틀 창", overlay)):
        widget.update = (lambda n: lambda *args: seen.append(n + " update"))(name)
        widget.repaint = (lambda n: lambda *args: seen.append(n + " repaint"))(name)
    real = host.stack_ok
    host.stack_ok = lambda widgets: seen.append("차례 확인") or real(widgets)
    for _ in range(3):
        f.check_holder()
    assert seen == ["차례 확인"] * 3 and f.in_window and host.geometry() == at


def test_check_holder_switches_before_fitting_when_the_frame_left_the_window(host_frame, qapp, capsys):
    """창이 틀을 두고 멀리 옮겨져 틀이 창 안쪽과 만나지도 않음 — 고르기가 먼저라 맞추기(만나지 않으면 ValueError)에 닿지 않고 따로 된 창으로."""
    f = host_frame.make(); host, w = f.window_host, host_frame.window
    w.setGeometry(400, 300, 600, 400); qapp.processEvents()         # 창 안쪽 (400.., 300..) — 틀 (200..320, 180..270)과 안 만남
    assert w.mapToGlobal(QPoint(0, 0)) == QPoint(400, 300)
    f.check_holder()
    assert not f.in_window and not host.isVisible() and f.overlays[0].painted_frame == START
    assert f._toolbar.parent() is f.overlays[0]
    assert lines(capsys)[-1] == "[스크린샷] 틀을 따로 된 창에 그림 (화면 1 — 창 밖으로 나감)"


@pytest.mark.parametrize("state", ["busy", "finished", "away", "minimized"])
def test_check_holder_leaves_alone_a_frame_it_did_not_choose_for(host_frame, qapp, state):
    """바쁜·끝난·비운 틀과 최소화된 창은 고르지 않음 — 그때는 틀이 창 안 규칙을 지키는지 모르므로 창 안 위젯을 맞추지도, 도구 줄을 다시 놓지도
    않음(창이 틀과 안 만나는 곳으로 옮겨지고 크기가 바뀌어 있어도 — 예외 없음)."""
    f = host_frame.make(); host, bar, w = f.window_host, f._toolbar, host_frame.window; at = host.geometry()
    if state == "busy":
        send_key(host, Qt.Key_Return)                               # 복사 청함 → 바쁨
        assert f.is_busy
    elif state == "finished":
        f.request_cancel()                                          # 취소 — 닫는 것은 부른 쪽
    elif state == "away":
        f.go_away("modal")
    else:
        host_frame.mats["minimized"] = True
    spot = (bar.x(), bar.y()); placed = []
    f._place_toolbar = lambda: placed.append("도구 줄")
    w.setGeometry(400, 300, 420, 300); qapp.processEvents()
    assert (w.mapToGlobal(QPoint(0, 0)), w.width(), w.height()) == (QPoint(400, 300), 420, 300)
    f.check_holder()
    assert f.in_window and host.geometry() == at and host.isVisible() == (state != "away")
    assert placed == [] and (bar.x(), bar.y()) == spot


# 창 안에서는 도구 줄을 창 안쪽 크기 안으로 밀어 놓음 (설계 §7.11.3) — 그 크기가 바뀌면 확인이 다시 놓음 -----------------------------

def test_check_holder_replaces_the_toolbar_when_the_window_gets_narrower(host_frame, qapp):
    """따라가지 않는 틀 — 창을 좁혀도(왼쪽 위 그대로) 틀의 창 안 자리는 그대로라 창 안 위젯은 바뀔 것이 없음. 그래도 도구 줄을 놓을 때의 창 안쪽
    크기가 달라졌으므로 다시 놓음 — 창 가장자리 밖에 걸려 잘리지 않게. 한 번만: 놓은 뒤의 확인은 다시 보기만 함."""
    f = host_frame.make(); host, bar, w = f.window_host, f._toolbar, host_frame.window; at = host.geometry()
    narrow = bar.width() + 10                                       # 틀(창 안 x 100..220)은 그대로 창 안, 도구 줄(x 100)은 오른쪽이 창 밖
    w.setGeometry(100, 80, narrow, 400); qapp.processEvents()
    assert (w.mapToGlobal(QPoint(0, 0)), w.width()) == (QPoint(100, 80), narrow) and bar.x() + bar.width() > narrow
    f.check_holder()
    assert f.in_window and host.geometry() == at
    assert (bar.x(), bar.y()) == window_bar_place(f) and 0 <= bar.x() and bar.x() + bar.width() <= narrow
    spot = (bar.x(), bar.y()); placed = []; real = f._place_toolbar
    f._place_toolbar = lambda: placed.append("도구 줄") or real()
    f.check_holder(); f.check_holder()
    assert placed == []                                             # 크기가 그대로면 다시 놓지 않음
    real()
    assert (bar.x(), bar.y()) == spot                               # 바로 놓아도 같은 자리


def test_check_holder_replaces_the_toolbar_when_the_window_gets_shorter(host_frame, qapp):
    """틀 아래에 놓인 도구 줄 — 창을 낮춰 그 자리가 창 밖이 되면(틀은 그대로 창 안) 다음 확인이 창 안으로 다시 놓음(틀 위, 안 되면 틀 안)."""
    f = host_frame.make(); host, bar, w = f.window_host, f._toolbar, host_frame.window; at = host.geometry()
    assert bar.y() == 100 + START[3] + screenshot_frame.HINT_GAP     # 틀(창 안 y 100..190) 아래
    short = bar.y() + bar.height() // 2                             # 틀과 잡는 여유(..197)는 창 안, 도구 줄의 아래쪽 반은 창 밖
    w.setGeometry(100, 80, 600, short); qapp.processEvents()
    assert (w.mapToGlobal(QPoint(0, 0)), w.height()) == (QPoint(100, 80), short) and bar.y() + bar.height() > short
    f.check_holder()
    assert f.in_window and host.geometry() == at
    assert (bar.x(), bar.y()) == window_bar_place(f) and 0 <= bar.y() and bar.y() + bar.height() <= short


def test_check_holder_does_not_place_a_toolbar_that_is_gone(host_frame, qapp):
    """도구 줄이 없으면(이미 지워짐) 창 크기가 바뀌어도 놓을 것이 없음 — 틱마다 놓기를 부르지 않음."""
    f = host_frame.make(); w = host_frame.window
    sip.delete(f._toolbar)
    placed = []
    f._place_toolbar = lambda: placed.append("도구 줄")
    w.setGeometry(100, 80, 500, 300); qapp.processEvents()
    f.check_holder(); f.check_holder()
    assert f.in_window and placed == [] and not f._bar_room_changed()
