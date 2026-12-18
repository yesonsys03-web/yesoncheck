"""스크린샷 찍기 (PlayerScreenshotMixin) — 틀을 열고, 고른 사각형을 기억하고, 틀을 숨긴 뒤 찍어 클립보드에(장치 픽셀),
도구 줄에 복사됨 글·기록 줄, 틀은 Esc까지 남음(찍은 뒤 다시 보임), 오류는 틀을 비운 뒤 트레이스백째.

화면은 offscreen — 진짜 grab_region을 쓰는 시험은 한 창(플레이어) 안의 영역만 찍음(offscreen grab은 그 창의 그림). 그 밖은 찍기 대역(fake_grab).
마우스·키는 QApplication.sendEvent로 틀 창에 직접 보냄.
"""

import math
import os
import pathlib
import re
import sys
import time
from types import SimpleNamespace

import pytest
from PIL import Image, JpegImagePlugin
from PyQt5 import sip
from PyQt5.QtCore import QEvent, QPoint, QRect, Qt
from PyQt5.QtGui import QColor, QGuiApplication, QImage, QKeyEvent, QMouseEvent, QPixmap
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QLabel, QToolButton, QWidget

from tests.conftest import write_test_video
from tests.shot_slot_errors import slot_errors  # noqa: F401 (autouse 픽스처 — Qt 슬롯에서 빠져나간 예외를 실패로)
from tests.test_work_paths_ui import make_config, new_player  # noqa: F401 (픽스처)
from yesoncheck import player_screenshot, ui_text
from yesoncheck import screenshot_markup as markup_mod
from yesoncheck import screenshot_marks as sm
from yesoncheck import screenshot_rules as sr


class platform_sys:
    """player_screenshot의 `sys` 대역 — platform만 바꾸고 나머지(stderr 등)는 그때의 진짜 sys로 (capsys가 바꾼 stderr도 보임)."""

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


def press_key(overlay, k, text=""):
    QApplication.sendEvent(overlay, QKeyEvent(QEvent.KeyPress, k, Qt.NoModifier, text))


def mouse(overlay, kind, local, button=Qt.LeftButton):
    buttons = Qt.NoButton if kind == QEvent.MouseButtonRelease else button
    QApplication.sendEvent(overlay, QMouseEvent(kind, QPoint(*local), button, buttons, Qt.NoModifier))


def drag(overlay, spec, start, end):
    """전역 좌표 start → end로 끌기 (그 화면 창의 지역 좌표로 바꿔 보냄)."""
    gx, gy = spec.geometry[:2]
    mouse(overlay, QEvent.MouseButtonPress, (start[0] - gx, start[1] - gy))
    mouse(overlay, QEvent.MouseMove, (end[0] - gx, end[1] - gy), Qt.LeftButton)
    mouse(overlay, QEvent.MouseButtonRelease, (end[0] - gx, end[1] - gy))


def resize_to(frame, w, h):
    """틀의 오른쪽 아래 손잡이를 끌어 크기를 (w, h)로 — 왼쪽 위는 그대로."""
    x, y, rw, rh = frame.rect
    overlay = frame.overlays[frame.screens.index(frame.spec)]
    drag(overlay, frame.spec, (x + rw, y + rh), (x + w, y + h))
    assert frame.rect == (x, y, w, h)


def active_overlay(frame):
    return frame.overlays[frame.screens.index(frame.spec)]


def fake_grab(order, player, fail=None):
    """찍기 대역 — 불린 때 틀 창들의 보임을 적고 (사각형 × 배율) 크기의 채운 그림(배율 dpr)을 돌려줌.
    fail="null"이면 빈 그림, "raises"면 예외."""

    def grab(spec, rect):
        order.append({"spec": spec, "rect": rect,
                      "overlays_visible": [o.isVisible() for o in player._screenshot_frame.overlays]})
        if fail == "null":
            return QPixmap()
        if fail == "raises":
            raise RuntimeError("대역 찍기 실패")
        w, h = sr.pixel_size(rect, spec.dpr)
        pixmap = QPixmap(w, h)
        pixmap.fill(QColor(30, 120, 200))
        pixmap.setDevicePixelRatio(spec.dpr)
        return pixmap

    return grab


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
def two_screens(monkeypatch):
    """화면 A(지금 offscreen 화면, 배율 1)와 그 오른쪽의 B(배율 2)."""
    screen = QGuiApplication.primaryScreen()
    ax, ay, aw, ah = screen.geometry().getRect()
    a = sr.ScreenSpec(screen.name(), (ax, ay, aw, ah), 1.0)
    b = sr.ScreenSpec("B", (ax + aw, 0, 1000, 700), 2.0)
    monkeypatch.setattr(player_screenshot, "screen_specs", lambda: [a, b])
    return SimpleNamespace(a=a, b=b)


def copy_and_wait(player):
    """Enter로 복사하고 찍기가 끝나기를 기다림 — 틀은 남음(다시 보이거나 오류·권한이면 비움; 어느 쪽이든 바쁨이 풀림)."""
    frame = player._screenshot_frame
    press_key(active_overlay(frame), Qt.Key_Return)
    assert wait_until(lambda: player._screenshot_pending is None and frame is not None and not frame.is_busy)


def draw_a_rect(frame):
    """틀 안 왼쪽 위에 사각형 표시 하나 (사각형 도구로 끎 — 도구는 사각형으로 남음)."""
    x, y = frame.rect[:2]
    frame.set_tool("rect")
    drag(active_overlay(frame), frame.spec, (x + 20, y + 20), (x + 60, y + 50))


def clipboard_file():
    """클립보드가 가리키는 JPG 파일의 경로."""
    return QApplication.clipboard().mimeData().urls()[0].toLocalFile()


def hint_text(player):
    """열린 틀의 도구 줄 오른쪽 끝 글 (그림 크기 — 잠깐 글은 note_text)."""
    return active_overlay(player._screenshot_frame).findChild(QLabel, "shotHint").text()


def note_text(player):
    """도구 줄 옆 잠깐 글(shotNote — 도구 줄 밖의 따로 된 라벨) — 숨었으면 "". 좁은 화면에서 접힌 줄은 이어 붙임.
    틀이 비워져(오류) 창이 숨어 있어도 글이 아직 살아 있으면 그 글 (라벨 자신이 숨지 않았으면)."""
    (note,) = [n for o in player._screenshot_frame.overlays for n in o.findChildren(QLabel, "shotNote")]
    return "" if note.isHidden() else note.text().replace("\n", "")


def video_area(player):
    vp = player.videoWidget.viewport()
    return QRect(vp.mapToGlobal(QPoint(0, 0)), vp.size())


def test_frame_starts_on_video_area(player):
    player.start_screenshot()
    expected = video_area(player).intersected(player.screen().geometry())
    assert not expected.isEmpty()
    assert player._screenshot_frame.rect == expected.getRect()
    assert player._screenshot_frame.overlays[0].parent() is player


def test_overlays_hidden_before_grab_and_grab_after_delay(player):
    order = []
    player._screenshot_grab = fake_grab(order, player)
    player.start_screenshot()
    frame = player._screenshot_frame
    count = len(frame.overlays)
    press_key(frame.overlays[0], Qt.Key_Return)
    assert order == [] and all(not o.isVisible() for o in frame.overlays)   # 같은 차례에는 찍지 않음
    assert player._screenshot_pending is not None
    assert wait_until(lambda: order)
    assert order[0]["overlays_visible"] == [False] * count and count >= 1
    assert wait_until(lambda: player._screenshot_pending is None and not frame.is_busy)   # 복사 뒤 틀은 남음 — 다시 보임
    assert player._screenshot_frame is frame and all(o.isVisible() for o in frame.overlays)
    assert QApplication.clipboard().image().width() > 0


def move_frame_to(frame, x, y, w=101, h=81):
    """틀을 진짜 끌기로 전역 (x, y)·크기 (w, h)로 — 먼저 지금 화면에서 손잡이로 크기를 맞추고, 틀 안쪽을 잡아 옮김(가운데가 든 화면으로 넘어감)."""
    resize_to(frame, w, h)
    cx, cy = frame.rect[0] + w // 2, frame.rect[1] + h // 2
    frame.set_tool("move")
    drag(active_overlay(frame), frame.spec, (cx, cy), (cx + x - frame.rect[0], cy + y - frame.rect[1]))


def test_clipboard_image_is_rect_times_screen_dpr(player, two_screens):
    """B(배율 2)에 (900, 50, 101, 81)을 고르면 클립보드 그림 202×162, 그림의 배율은 1."""
    order = []
    player._screenshot_grab = fake_grab(order, player)
    player.start_screenshot()
    frame = player._screenshot_frame
    b = two_screens.b
    bx = b.geometry[0]
    move_frame_to(frame, bx + 100, 50)
    assert frame.spec == b and frame.rect == (bx + 100, 50, 101, 81)
    copy_and_wait(player)
    assert order[0]["spec"] == b and order[0]["rect"] == (bx + 100, 50, 101, 81)
    image = QApplication.clipboard().image()
    assert (image.width(), image.height()) == (202, 162)
    assert image.devicePixelRatio() == 1.0


def test_real_offscreen_grab_inside_window(player):
    """대역 없이(진짜 grab_region) 영상 영역 안 100×80 → 클립보드 100×80 (offscreen grab은 한 창 안의 영역이면 그 창의 그림 — 탐침)."""
    QApplication.clipboard().setImage(QImage(3, 3, QImage.Format_RGB32))
    player.start_screenshot()
    frame = player._screenshot_frame
    resize_to(frame, 100, 80)
    assert sr.contains(video_area(player).getRect(), frame.rect)
    copy_and_wait(player)
    image = QApplication.clipboard().image()
    assert (image.width(), image.height()) == (100, 80)


def test_copied_note_on_the_toolbar_and_log_line(player, capsys, monkeypatch):
    """복사됨 글은 도구 줄 옆 따로 된 라벨에 COPIED_NOTE_MS 동안(그 뒤 숨음) — 도구 줄의 크기 글은 그대로, 영상 영역의 글은 없어짐. 기록 줄은 그대로."""
    monkeypatch.setattr(player_screenshot.screenshot_toolbar, "COPIED_NOTE_MS", 300)
    order = []
    player._screenshot_grab = fake_grab(order, player)
    player.start_screenshot()
    frame = player._screenshot_frame
    resize_to(frame, 100, 80)
    spec, rect = frame.spec, frame.rect
    copy_and_wait(player)
    assert player._screenshot_frame is frame
    hint = active_overlay(frame).findChild(QLabel, "shotHint")
    assert note_text(player) == ui_text.text("shot.copied", size="100×80") == "스크린샷 복사됨 (100×80)"
    assert note_text(player).startswith(ui_text.text("shot.copied", size="").split("(")[0])
    assert hint.text() == frame.hint_text()                         # 크기 글 자리는 그대로 (도구 줄이 넓어지지 않게)
    out = capsys.readouterr().out
    assert (f"[스크린샷] 복사함: 100×80px (화면 찍기) — 화면 {spec.name!r} 배율 {spec.dpr}, "
            f"영역 ({rect[0]}, {rect[1]}) 100×80") in out
    assert not hasattr(player.videoWidget, "show_screenshot_note")
    assert not hasattr(player.videoWidget, "screenshot_note_label")
    assert wait_until(lambda: note_text(player) == "")              # 잠깐 글이 끝나면 숨음
    assert hint.text() == frame.hint_text()


def assert_away_for_error(player, frame, marks):
    """찍기 오류 뒤 — 같은 틀이 비움(error)·바쁘지 않음·창 숨김, 표시 그대로, 도구 줄에 복사됨 글 없음."""
    assert player._screenshot_frame is frame and frame.is_away and frame.away_reason == "error"
    assert not frame.is_busy and frame.marks == marks
    assert not any(o.isVisible() for o in frame.overlays)
    assert not note_text(player).startswith("스크린샷 복사됨")
    assert not hint_text(player).startswith("스크린샷 복사됨")


@pytest.mark.parametrize("bad", ["null", "raises"])
def test_empty_grab_or_error_shows_error_with_traceback(player, dialogs, bad):
    """빈 그림·예외 → dialogs에 critical 한 번(글에 'Traceback'과 '스크린샷을 찍지 못했습니다'), 클립보드 그대로, 틀은 비움(error)·표시 그대로."""
    QApplication.clipboard().setImage(QImage(7, 5, QImage.Format_RGB32))
    order = []
    player._screenshot_grab = fake_grab(order, player, fail=bad)
    player.start_screenshot()
    frame = player._screenshot_frame
    draw_a_rect(frame)
    marks = frame.marks
    copy_and_wait(player)
    assert len(order) == 1
    assert len(dialogs.criticals) == 1
    text = dialogs.criticals[0]
    assert "Traceback" in text and "스크린샷을 찍지 못했습니다" in text
    image = QApplication.clipboard().image()
    assert (image.width(), image.height()) == (7, 5)
    assert_away_for_error(player, frame, marks)


def test_grab_region_unknown_screen_raises():
    with pytest.raises(player_screenshot.ScreenshotError):
        player_screenshot.grab_region(sr.ScreenSpec("없는 화면", (0, 0, 1, 1), 1.0), (0, 0, 1, 1))


@pytest.mark.parametrize("platform, origin", [("darwin", (900, -50)), ("win32", (100, 50))])
def test_grab_region_uses_platform_origin(qapp, monkeypatch, platform, origin):
    calls = []

    class FakeScreen:
        def name(self):
            return "B"

        def geometry(self):
            return QRect(800, -100, 1000, 700)

        def grabWindow(self, wid, x, y, w, h):
            calls.append((wid, x, y, w, h))
            return QPixmap(1, 1)

    monkeypatch.setattr(player_screenshot, "QGuiApplication", SimpleNamespace(screens=lambda: [FakeScreen()]))
    monkeypatch.setattr(player_screenshot, "sys", SimpleNamespace(platform=platform))
    spec = sr.ScreenSpec("B", (800, -100, 1000, 700), 2.0)
    player_screenshot.grab_region(spec, (900, -50, 101, 81))
    assert calls == [(0, *origin, 101, 81)]


def test_screen_specs_follow_qt_screens(qapp):
    specs = player_screenshot.screen_specs()
    screens = QGuiApplication.screens()
    assert specs == [sr.ScreenSpec(s.name(), s.geometry().getRect(), s.devicePixelRatio()) for s in screens]


def test_playback_untouched(player, tmp_path):
    """영상을 열고 player.timer.start(600000)(재생 대역) → 틀 열기·복사 내내 timer.isActive(), pause_video 0번."""
    video = write_test_video(str(tmp_path / "clip.mov"), frames=24)
    assert player.open_file("A", video)
    QApplication.processEvents()
    paused = []
    original = player.pause_video

    def counting_pause(*args, **kwargs):
        paused.append(args)
        return original(*args, **kwargs)

    player.pause_video = counting_pause
    order = []
    player._screenshot_grab = fake_grab(order, player)
    player.timer.start(600000)
    try:
        player.start_screenshot()
        assert player.timer.isActive()
        press_key(active_overlay(player._screenshot_frame), Qt.Key_Return)
        assert player.timer.isActive()
        frame = player._screenshot_frame
        assert wait_until(lambda: order and player._screenshot_pending is None and not frame.is_busy)   # 틀은 남음
        assert player.timer.isActive() and paused == []
    finally:
        player.timer.stop()


def test_next_frame_after_copy_starts_at_default(player):
    """사용자 12-16 — 틀을 옮기고 복사한 뒤 Esc로 닫으면 다음 S는 기본 자리(보이는 영상 그림)."""
    order = []
    player._screenshot_grab = fake_grab(order, player)
    player.start_screenshot()
    frame = player._screenshot_frame
    default_name, default_rect = frame.spec.name, frame.rect
    resize_to(frame, 120, 90)
    assert frame.rect != default_rect
    copy_and_wait(player)
    assert player._screenshot_frame is frame and frame.rect != default_rect     # 복사 뒤에도 같은 틀·같은 자리
    press_key(active_overlay(frame), Qt.Key_Escape)
    assert player._screenshot_frame is None
    player.start_screenshot()
    frame = player._screenshot_frame
    assert (frame.spec.name, frame.rect) == (default_name, default_rect)


def test_cancel_after_adjusting_opens_next_frame_at_default(player, capsys):
    """취소(Esc)로 끝난 틀도 옮긴 자리를 기억하지 않음: 다음 S는 기본 자리 (복사도 같음 — 위 시험)."""
    player.start_screenshot()
    frame = player._screenshot_frame
    default_rect, default_name = frame.rect, frame.spec.name
    resize_to(frame, 110, 70)
    assert frame.rect != default_rect
    press_key(active_overlay(frame), Qt.Key_Escape)
    assert player._screenshot_frame is None
    assert "[스크린샷] 취소 (esc)" in capsys.readouterr().out
    player.start_screenshot()
    frame = player._screenshot_frame
    assert (frame.spec.name, frame.rect) == (default_name, default_rect)


def test_window_closed_cancel_closes_frame(player, capsys):
    player.start_screenshot()
    frame = player._screenshot_frame
    active_overlay(frame).close()
    assert player._screenshot_frame is None
    assert "[스크린샷] 취소 (window_closed)" in capsys.readouterr().out


def test_second_start_while_open_or_pending_does_nothing(player):
    order = []
    player._screenshot_grab = fake_grab(order, player)
    player.start_screenshot()
    frame = player._screenshot_frame
    player.start_screenshot()
    assert player._screenshot_frame is frame and len(frame.overlays) == len(frame.screens)
    press_key(active_overlay(frame), Qt.Key_Return)
    pending = player._screenshot_pending
    assert pending is not None
    player.start_screenshot()
    assert player._screenshot_frame is frame and player._screenshot_pending == pending
    assert all(not o.isVisible() for o in frame.overlays)
    assert wait_until(lambda: order and not frame.is_busy)
    assert len(order) == 1 and player._screenshot_frame is frame      # 찍은 뒤에도 같은 틀


def test_close_immediate_stops_pending_capture(player):
    order = []
    player._screenshot_grab = fake_grab(order, player)
    player.start_screenshot()
    press_key(active_overlay(player._screenshot_frame), Qt.Key_Return)
    player._screenshot_close(immediate=True)
    assert player._screenshot_frame is None and player._screenshot_pending is None
    assert not player._screenshot_timer.isActive()
    QTest.qWait(80)
    assert order == []


# 최종 리뷰 고침 (F1·F6·F7·F11·F17) --------------------------------------------------------------------------

def test_every_real_cancel_route_opens_next_frame_at_default(player):
    """Esc·도구 줄의 취소 단추 — 어느 길로 취소해도 같은 결과 (오른쪽 클릭은 취소가 아님 — 아래 시험; 앱 비활성은 취소가
    아니라 비움 — test_screenshot_frame·아래 test_inactive_app_puts_the_frame_away_and_esc_then_s_opens_default)."""
    def esc(frame):
        press_key(active_overlay(frame), Qt.Key_Escape)

    def button(frame):
        frame.request_cancel()

    for route in (esc, button):
        player.start_screenshot()
        frame = player._screenshot_frame
        default_rect = frame.rect
        resize_to(frame, 110, 70)
        route(frame)
        assert player._screenshot_frame is None, route.__name__
        player.start_screenshot()
        assert player._screenshot_frame.rect == default_rect, route.__name__
        press_key(active_overlay(player._screenshot_frame), Qt.Key_Escape)


def test_right_click_leaves_the_frame_open(player, capsys):
    """Ruling 19 — 오른쪽 클릭은 취소가 아님: 틀이 그대로 떠 있고 기록에 취소 줄이 없음. 틀 안이면 문구 메뉴(Task 14 — 띄우지 않는 대역)."""
    player.start_screenshot()
    frame = player._screenshot_frame
    menus = []
    frame.show_phrase_menu = lambda menu, point: menus.append(point)
    resize_to(frame, 110, 70)
    rect = frame.rect
    o = active_overlay(frame)
    gx, gy = frame.spec.geometry[:2]
    local = (rect[0] + 5 - gx, rect[1] + 5 - gy)
    mouse(o, QEvent.MouseButtonPress, local, Qt.RightButton)
    mouse(o, QEvent.MouseButtonRelease, local, Qt.RightButton)
    assert player._screenshot_frame is frame and frame.rect == rect
    assert menus == [(rect[0] + 5, rect[1] + 5)] and frame.marks == ()
    assert "right_click" not in capsys.readouterr().out
    press_key(active_overlay(frame), Qt.Key_Escape)
    assert player._screenshot_frame is None


def test_cancel_still_remembers_tool_color_and_width(player):
    """취소해도 도구·색·굵기는 기억 — 자리는 기억하지 않음."""
    player.start_screenshot()
    frame = player._screenshot_frame
    frame.set_tool("rect")
    frame.set_color("#33cc66")
    frame.set_width(8)
    resize_to(frame, 110, 70)
    press_key(active_overlay(frame), Qt.Key_Escape)
    player.start_screenshot()
    assert tuple(player._screenshot_frame.style) == ("rect", "#33cc66", 8)


def test_modal_puts_the_frame_away_and_esc_then_s_opens_default(player):
    """모달 창은 취소가 아니라 비움(같은 틀·옮긴 자리 그대로) — S로 되살린 뒤 Esc로 닫으면 다음 S는 기본 자리."""
    player.start_screenshot()
    frame = player._screenshot_frame
    default_rect = frame.rect
    resize_to(frame, 110, 70)
    moved = frame.rect
    frame.modal_open = lambda: True
    frame._on_focus_window(None)
    assert player._screenshot_frame is frame and frame.is_away and frame.away_reason == "modal"
    frame.modal_open = lambda: False
    player.start_screenshot()                                   # S — 되살림
    assert player._screenshot_frame is frame and not frame.is_away and frame.rect == moved
    press_key(active_overlay(frame), Qt.Key_Escape)
    assert player._screenshot_frame is None
    player.start_screenshot()
    assert player._screenshot_frame is not frame and player._screenshot_frame.rect == default_rect


# --- 복사 뒤에도 틀이 남음 (2026-12-16) ---

def test_frame_stays_after_copy_with_its_marks(player):
    player._screenshot_grab = fake_grab([], player)
    player.start_screenshot()
    frame = player._screenshot_frame
    draw_a_rect(frame)
    copy_and_wait(player)
    assert player._screenshot_frame is frame and frame.is_open and len(frame.marks) == 1
    assert not frame.is_away and not frame.is_busy
    assert active_overlay(frame).isVisible() and active_overlay(frame).windowOpacity() == 1.0
    QApplication.clipboard().setImage(QImage(3, 3, QImage.Format_RGB32))
    copy_and_wait(player)                                   # 다시 Enter — 또 복사
    assert QApplication.clipboard().image().width() > 3
    assert player._screenshot_frame is frame and len(frame.marks) == 1


def test_esc_after_copy_closes_and_next_s_is_a_new_frame(player, capsys):
    player._screenshot_grab = fake_grab([], player)
    player.start_screenshot()
    frame = player._screenshot_frame
    default_rect = frame.rect
    draw_a_rect(frame)
    resize_to(frame, 120, 90)
    copy_and_wait(player)
    press_key(active_overlay(frame), Qt.Key_Escape)
    assert player._screenshot_frame is None and "[스크린샷] 취소 (esc)" in capsys.readouterr().out
    player.start_screenshot()
    new = player._screenshot_frame
    assert new is not frame and new.marks == () and new.rect == default_rect


def test_each_copy_writes_its_own_subfolder(player, tmp_path):
    """Review Focus 5 — Enter로 복사한 뒤 표시를 고쳐 다시 복사해도 앞서 클립보드가 가리키던 파일은 그대로 (찍을 때마다 새 하위 폴더)."""
    open_video(player, tmp_path)
    player._screenshot_grab = fake_grab([], player)
    player.start_screenshot()
    copy_and_wait(player)
    first = clipboard_file()
    with open(first, "rb") as f:
        first_bytes = f.read()
    draw_a_rect(player._screenshot_frame)
    copy_and_wait(player)
    second = clipboard_file()
    assert os.path.dirname(first) != os.path.dirname(second)
    assert os.path.basename(first) == os.path.basename(second)          # 이름 규칙 그대로
    with open(first, "rb") as f:
        assert f.read() == first_bytes                                  # 앞 파일은 그대로
    with open(second, "rb") as f:
        assert f.read() != first_bytes                                  # 뒤 파일에는 표시가 들어감
    base = player_screenshot.screenshot_files.folder()
    for path in (first, second):                                        # 하위 폴더는 캐시 폴더 바로 아래
        assert pathlib.Path(path).parent.parent == pathlib.Path(base)


def capture_error_seen(player, monkeypatch):
    """player_screenshot.error_window 대역 — show_unexpected가 불린 때의 틀 창 보임을 적고 진짜 창(dialogs)으로."""
    from yesoncheck import error_window
    seen = []

    def show_unexpected(prefix, context):
        frame = player._screenshot_frame
        seen.append([o.isVisible() for o in frame.overlays] if frame is not None else None)
        error_window.show_unexpected(prefix, context)

    stub = SimpleNamespace(show_unexpected=show_unexpected, report_from_handler=error_window.report_from_handler,
                           show_notice=error_window.show_notice)
    monkeypatch.setattr(player_screenshot, "error_window", stub)
    return seen


def test_capture_error_puts_the_frame_away_then_shows_the_error(player, dialogs, monkeypatch):
    """찍기 실패 → 틀을 비운 뒤(error — 숨김, 바쁨이 풀림, 표시 그대로) 오류 창 하나, S로 되살린 뒤 Esc가 먹음."""
    seen = capture_error_seen(player, monkeypatch)
    player._screenshot_grab = fake_grab([], player, fail="null")
    player.start_screenshot()
    frame = player._screenshot_frame
    draw_a_rect(frame)
    marks = frame.marks
    copy_and_wait(player)
    assert len(dialogs.criticals) == 1 and "스크린샷을 찍지 못했습니다" in dialogs.criticals[0]
    assert seen == [[False] * len(frame.overlays)]               # 오류 창이 뜬 때 틀 창은 숨어 있음
    assert_away_for_error(player, frame, marks)
    player.start_screenshot()                                   # S — 되살림
    assert player._screenshot_frame is frame and not frame.is_away and active_overlay(frame).isVisible()
    assert frame.marks == marks
    press_key(active_overlay(frame), Qt.Key_Escape)             # 바쁜 채 남지 않음 — Esc가 먹음
    assert player._screenshot_frame is None


def test_error_while_putting_the_frame_away_closes_it(player, dialogs):
    """틀을 비우다가도 실패하면 그 오류와 원래 오류를 모두 알리고 틀을 닫음 — 바쁜 틀이 남지 않게, S로 새 틀."""
    player._screenshot_grab = fake_grab([], player, fail="raises")
    player.start_screenshot()
    frame = player._screenshot_frame

    def boom(reason):
        raise RuntimeError("비우기 실패")

    frame.go_away = boom
    press_key(active_overlay(frame), Qt.Key_Return)
    assert wait_until(lambda: player._screenshot_frame is None and player._screenshot_pending is None)
    assert not any(o.isVisible() for o in frame.overlays if not sip.isdeleted(o))
    assert len(dialogs.criticals) == 2
    assert "비우기 실패" in dialogs.criticals[0] and "Traceback" in dialogs.criticals[0]
    assert "스크린샷을 찍지 못했습니다" in dialogs.criticals[1] and "대역 찍기 실패" in dialogs.criticals[1]
    player.start_screenshot()
    assert player._screenshot_frame is not None and player._screenshot_frame is not frame


@pytest.fixture
def handler_reports(monkeypatch):
    """player_screenshot.error_window 대역 — report_from_handler는 적고, 그 밖은 진짜 모듈로."""
    from yesoncheck import error_window
    rec = SimpleNamespace(reports=[])

    def report_from_handler(prefix, context):
        rec.reports.append((prefix, context))

    stub = SimpleNamespace(report_from_handler=report_from_handler, show_unexpected=error_window.show_unexpected,
                           show_notice=error_window.show_notice)
    monkeypatch.setattr(player_screenshot, "error_window", stub)
    return rec


def test_copy_slot_error_cleans_up_the_frame(player, handler_reports):
    """F7 — copyRequested 슬롯에서 예외(hide_overlays) → 틀 창이 안 보이고 참조·기다림 없음, 알림 한 번, S가 다시 열림."""
    player.start_screenshot()
    frame = player._screenshot_frame
    overlays = list(frame.overlays)

    def boom():
        raise RuntimeError("시험용 실패")

    frame.hide_overlays = boom
    press_key(active_overlay(frame), Qt.Key_Return)
    assert player._screenshot_frame is None and player._screenshot_pending is None
    assert not player._screenshot_timer.isActive()
    assert all(not o.isVisible() for o in overlays)
    assert len(handler_reports.reports) == 1 and handler_reports.reports[0][0] == "[스크린샷]"
    player.start_screenshot()
    assert player._screenshot_frame is not None and player._screenshot_frame is not frame


def test_cancel_slot_error_cleans_up_the_frame(player, handler_reports, monkeypatch):
    player.start_screenshot()
    frame = player._screenshot_frame
    overlays = list(frame.overlays)

    def boom(_frame):
        raise RuntimeError("시험용 실패")

    monkeypatch.setattr(player, "_screenshot_remember_style", boom)
    press_key(active_overlay(frame), Qt.Key_Escape)
    assert player._screenshot_frame is None and player._screenshot_pending is None
    assert all(not o.isVisible() for o in overlays)
    assert len(handler_reports.reports) == 1
    monkeypatch.undo()
    player.start_screenshot()
    assert player._screenshot_frame is not None and player._screenshot_frame is not frame


def test_cleanup_clears_references_even_if_closing_the_frame_fails(player, handler_reports, monkeypatch):
    """F7 — 틀 정리(_screenshot_close)까지 실패해도 참조·기다림은 비고 그 예외도 알림."""
    player.start_screenshot()
    frame = player._screenshot_frame
    overlays = list(frame.overlays)

    def boom(*args):
        raise RuntimeError("시험용 실패")

    frame.hide_overlays = boom
    frame.close = boom
    press_key(active_overlay(frame), Qt.Key_Return)
    assert player._screenshot_frame is None and player._screenshot_pending is None
    assert len(handler_reports.reports) == 2
    for o in overlays:            # 시험이 남긴 창 정리
        o.hide()


def test_start_error_cleans_up_and_reraises(player, monkeypatch):
    """F7 — 틀을 보이다가 예외면 정리하고 그 예외를 올림 (죽은 틀 참조가 남아 S가 막히지 않게)."""

    class BadFrame(player_screenshot.ScreenshotFrame):
        def show(self):
            raise RuntimeError("보이기 실패")

    monkeypatch.setattr(player_screenshot, "ScreenshotFrame", BadFrame)
    with pytest.raises(RuntimeError, match="보이기 실패"):
        player.start_screenshot()
    assert player._screenshot_frame is None and player._screenshot_pending is None
    monkeypatch.undo()
    player.start_screenshot()
    assert player._screenshot_frame is not None


def test_fully_transparent_grab_is_an_error(player, dialogs):
    """F11 — 모든 픽셀의 알파가 0인 그림은 빈 그림: 오류 창 한 번, 클립보드 그대로, 틀은 비움(error)·표시 그대로."""
    QApplication.clipboard().setImage(QImage(7, 5, QImage.Format_RGB32))

    def grab(spec, rect):
        pixmap = QPixmap(rect[2], rect[3])
        pixmap.fill(Qt.transparent)
        return pixmap

    player._screenshot_grab = grab
    player.start_screenshot()
    frame = player._screenshot_frame
    draw_a_rect(frame)
    marks = frame.marks
    copy_and_wait(player)
    assert len(dialogs.criticals) == 1 and "전부 투명" in dialogs.criticals[0]
    image = QApplication.clipboard().image()
    assert (image.width(), image.height()) == (7, 5)
    assert_away_for_error(player, frame, marks)


def test_one_opaque_pixel_is_copied(player, dialogs):
    def grab(spec, rect):
        image = QImage(rect[2], rect[3], QImage.Format_ARGB32)
        image.fill(Qt.transparent)
        image.setPixelColor(rect[2] - 1, rect[3] - 1, QColor(10, 20, 30, 255))
        return QPixmap.fromImage(image)

    player._screenshot_grab = grab
    player.start_screenshot()
    resize_to(player._screenshot_frame, 37, 23)
    copy_and_wait(player)
    assert dialogs.criticals == []
    image = QApplication.clipboard().image()
    assert (image.width(), image.height()) == (37, 23)


def test_error_after_copy_keeps_clipboard_and_says_copied(player, dialogs):
    """F17 (a) — 클립보드에 넣은 뒤의 일(도구 줄의 복사됨 글)이 실패해도 그림은 클립보드에, 오류 글은 '복사했지만 …',
    틀은 비움(error)·표시 그대로."""
    order = []
    player._screenshot_grab = fake_grab(order, player)

    def boom(*args):
        raise RuntimeError("글 실패")

    QApplication.clipboard().setImage(QImage(7, 5, QImage.Format_RGB32))
    player.start_screenshot()
    frame = player._screenshot_frame
    frame.show_note = boom
    resize_to(frame, 40, 30)
    draw_a_rect(frame)
    marks = frame.marks
    copy_and_wait(player)
    image = QApplication.clipboard().image()
    assert (image.width(), image.height()) == (40, 30)
    assert len(dialogs.criticals) == 1 and "스크린샷은 복사했지만 표시·기록하다가 오류가 났습니다" in dialogs.criticals[0]
    assert_away_for_error(player, frame, marks)


# --- 이름 있는 파일 (클립보드에 그림 + 파일 URL) ---

@pytest.fixture
def shots(tmp_path, monkeypatch):
    """스크린샷 폴더를 이 시험의 임시 폴더로 (conftest의 HOME 바꾸기에 더해 위치를 분명히)."""
    folder = tmp_path / "shots"
    monkeypatch.setattr(player_screenshot.screenshot_files, "folder", lambda platform=None: str(folder))
    return folder


def take(player, size=(40, 30)):
    player._screenshot_grab = fake_grab([], player)
    player.start_screenshot()
    resize_to(player._screenshot_frame, *size)
    copy_and_wait(player)


def open_video(player, tmp_path, name="EP101_SC001_TK1.mp4"):
    path = str(tmp_path / name)
    write_test_video(path)
    player.open_file("A", path)
    return path


def test_clipboard_has_image_and_one_file_url(player, shots, tmp_path):
    open_video(player, tmp_path)
    take(player)
    mime = QApplication.clipboard().mimeData()
    assert mime.hasImage() and len(mime.urls()) == 1
    path = mime.urls()[0].toLocalFile()
    assert pathlib.Path(path).parent.parent == shots  # 이번 찍기의 새 하위 폴더 — toLocalFile은 Windows에서도 '/' 경로라 경로로 견줌
    assert os.path.basename(path) == f"EP101_SC001_TK1_f{player.get_current_frame_index() + 1:04d}.jpg"
    with Image.open(path) as saved:                  # 파일은 JPG (Pillow가 JPEG로 엶, 4:4:4)
        assert saved.format == "JPEG" and saved.size == (40, 30)
        assert JpegImagePlugin.get_sampling(saved) == 0
        assert all(abs(a - b) <= 3 for a, b in zip(saved.convert("RGB").getpixel((5, 5)), (30, 120, 200)))
    assert QApplication.clipboard().image().pixelColor(5, 5).getRgb()[:3] == (30, 120, 200)


def test_no_video_uses_date_name(player, shots):
    take(player)
    path = QApplication.clipboard().mimeData().urls()[0].toLocalFile()
    assert re.fullmatch(r"YesonCheck_\d{8}_\d{6}\.jpg", os.path.basename(path))


def test_write_failure_copies_image_only_and_alerts(player, shots, dialogs, capsys):
    shots.parent.mkdir(exist_ok=True)
    shots.write_bytes(b"x")      # 폴더 자리에 파일 — 폴더를 만들 수 없음
    QApplication.clipboard().setImage(QImage(7, 5, QImage.Format_RGB32))
    take(player)
    mime = QApplication.clipboard().mimeData()
    assert mime.hasImage() and mime.urls() == []
    assert len(dialogs.criticals) == 1
    assert "이름 있는 파일을 만들지 못해 그림만 복사했습니다" in dialogs.criticals[0] and "Traceback" in dialogs.criticals[0]
    assert note_text(player) == "스크린샷 복사됨 (40×30)"          # 그림은 복사했음 — 글은 도구 줄에
    frame = player._screenshot_frame
    assert frame.is_away and frame.away_reason == "error" and not frame.is_busy   # 오류 창이 틀에 가리지 않게
    assert "파일 없음(그림만)" in capsys.readouterr().out


def test_old_files_removed_only_on_first_screenshot(player, shots, monkeypatch):
    calls = []
    monkeypatch.setattr(player_screenshot.screenshot_files, "remove_old",
                        lambda folder, now: calls.append(folder) or ["/x/a.png: PermissionError: 잠김"])
    take(player)
    take(player)
    assert calls == [str(shots)]


def test_remove_old_failures_go_to_stderr_without_window(player, shots, dialogs, monkeypatch, capsys):
    monkeypatch.setattr(player_screenshot.screenshot_files, "remove_old",
                        lambda folder, now: ["/x/a.png: PermissionError: 잠김"])
    take(player)
    assert "[스크린샷] 옛 스크린샷 파일을 지우지 못함: /x/a.png: PermissionError: 잠김" in capsys.readouterr().err
    assert dialogs.criticals == []


def test_remove_old_crash_does_not_stop_capture(player, shots, dialogs, monkeypatch, capsys):
    def boom(folder, now):
        raise OSError("읽기 실패")

    monkeypatch.setattr(player_screenshot.screenshot_files, "remove_old", boom)
    take(player)
    assert "Traceback" in capsys.readouterr().err
    assert QApplication.clipboard().mimeData().urls() and dialogs.criticals == []


def test_log_line_ends_with_file_name(player, shots, tmp_path, capsys):
    open_video(player, tmp_path)
    take(player)
    name = os.path.basename(QApplication.clipboard().mimeData().urls()[0].toLocalFile())
    out = capsys.readouterr().out
    assert "[스크린샷] 복사함: 40×30px" in out and f"— 파일 {name}\n" in out


def test_write_jpg_uses_next_name_when_replace_is_denied(tmp_path, monkeypatch):
    real = os.replace
    denied = {str(tmp_path / "a_f0001.jpg")}

    def replace(src, dst):
        if dst in denied:
            raise PermissionError("열려 있음")
        return real(src, dst)

    monkeypatch.setattr(player_screenshot.os, "replace", replace)
    image = QImage(4, 3, QImage.Format_RGB32)
    image.fill(0xFF102030)
    path = player_screenshot.write_jpg(image, str(tmp_path), "a_f0001.jpg")
    assert os.path.basename(path) == "a_f0001_2.jpg" and os.listdir(tmp_path) == ["a_f0001_2.jpg"]


def test_write_jpg_all_denied_raises_and_cleans_tmp(tmp_path, monkeypatch):
    def replace(src, dst):
        raise PermissionError("열려 있음")

    monkeypatch.setattr(player_screenshot.os, "replace", replace)
    with pytest.raises(PermissionError):
        player_screenshot.write_jpg(QImage(4, 3, QImage.Format_RGB32), str(tmp_path), "a.jpg")
    assert os.listdir(tmp_path) == []


def test_encoder_failure_copies_image_only_and_alerts_once(player, shots, dialogs, capsys, monkeypatch):
    """JPG 인코더(Pillow) 예외는 삼키지 않고 지금의 실패 길로 — 트레이스백 + 오류 창 1회, 클립보드엔 그림만."""
    def boom(image):
        raise OSError("encoder exploded")

    monkeypatch.setattr(player_screenshot.screenshot_encode, "jpeg_bytes", boom)
    take(player)
    assert len(dialogs.criticals) == 1
    assert "encoder exploded" in dialogs.criticals[0] and "Traceback" in dialogs.criticals[0]
    mime = QApplication.clipboard().mimeData()
    assert mime.hasImage() and mime.urls() == []


def test_written_jpg_is_compressed(tmp_path):
    """평평한 한 색 그림의 JPG가 원본 바이트(가로×세로×3)의 1/10보다 작음."""
    image = QImage(800, 600, QImage.Format_RGB32)
    image.fill(0xFF1E78C8)
    path = player_screenshot.write_jpg(image, str(tmp_path), "flat.jpg")
    assert os.path.getsize(path) < 800 * 600 * 3 // 10


# --- 클립보드에 올리는 일 전체가 '찍기·클립보드' try 안 / 이름 재료 ---

def capture_directly(player):
    """타이머 슬롯을 직접 부름 — 슬롯 밖으로 예외가 새면 이 호출에서 올라옴. 기다림(목적·틀 바쁨)은 진짜 Enter 길로 만들고
    찍기 타이머만 멈춤."""
    player._screenshot_grab = fake_grab([], player)
    player.start_screenshot()
    resize_to(player._screenshot_frame, 40, 30)
    press_key(active_overlay(player._screenshot_frame), Qt.Key_Return)
    assert player._screenshot_pending is not None
    player._screenshot_timer.stop()
    player._screenshot_capture()


def assert_image_only_with_alert(player, dialogs):
    mime = QApplication.clipboard().mimeData()
    assert mime.hasImage() and mime.urls() == []
    assert len(dialogs.criticals) == 1 and "이름 있는 파일을 만들지 못해" in dialogs.criticals[0]
    assert note_text(player) == "스크린샷 복사됨 (40×30)"          # 글은 도구 줄에
    frame = player._screenshot_frame
    assert frame.is_away and frame.away_reason == "error" and not frame.is_busy   # 오류 창이 틀에 가리지 않게


def test_name_error_copies_image_only_and_does_not_escape(player, shots, dialogs, monkeypatch):
    def boom(*args):
        raise RuntimeError("이름 실패")

    monkeypatch.setattr(player_screenshot.screenshot_files, "file_name", boom)
    capture_directly(player)
    assert_image_only_with_alert(player, dialogs)


def test_frame_number_error_copies_image_only_and_does_not_escape(player, shots, dialogs):
    def boom():
        raise RuntimeError("프레임 번호 실패")

    player.get_current_frame_index = boom
    capture_directly(player)
    assert_image_only_with_alert(player, dialogs)


def test_clipboard_failure_is_a_grab_failure_without_note(player, shots, dialogs, monkeypatch):
    class Boom:
        def setMimeData(self, mime):
            raise RuntimeError("클립보드 실패")

        def setImage(self, image):
            raise RuntimeError("클립보드 실패")

    monkeypatch.setattr(player_screenshot.QApplication, "clipboard", staticmethod(lambda: Boom()))
    capture_directly(player)
    assert len(dialogs.criticals) == 1 and "스크린샷을 찍지 못했습니다" in dialogs.criticals[0]
    frame = player._screenshot_frame
    assert_away_for_error(player, frame, ())


def test_write_jpg_tmp_cleanup_failure_does_not_hide_original_error(tmp_path, monkeypatch, capsys):
    def replace(src, dst):
        raise PermissionError("열려 있음")

    def remove(path):
        raise OSError("지우기 실패")

    monkeypatch.setattr(player_screenshot.os, "replace", replace)
    monkeypatch.setattr(player_screenshot.os, "remove", remove)
    with pytest.raises(PermissionError, match="열려 있음"):
        player_screenshot.write_jpg(QImage(4, 3, QImage.Format_RGB32), str(tmp_path), "a.jpg")
    assert "[스크린샷] 임시 파일을 지우지 못함" in capsys.readouterr().err


def test_sequence_name_uses_base(player, shots):
    player.filename_a = "/x/shots/BG_010.seq"
    take(player)
    assert os.path.basename(QApplication.clipboard().mimeData().urls()[0].toLocalFile()) == "BG_010_f0001.jpg"


def test_wipe_with_b_still_names_after_a(player, shots, tmp_path):
    open_video(player, tmp_path, "A_SHOT.mp4")
    b = str(tmp_path / "B_OTHER.mp4")
    write_test_video(b)
    player.open_file("B", b)
    assert player.cap_b is not None
    player.wipeCheckBox.setChecked(True)
    take(player)
    name = os.path.basename(QApplication.clipboard().mimeData().urls()[0].toLocalFile())
    assert name.startswith("A_SHOT_f") and "B_OTHER" not in name


# --- 틀 안 표시 (찍은 그림에 그려 넣기·재생 멈춤·도구 기억) ---

BLUE = (30, 120, 200)
RED = (255, 51, 51)


def rgb(image, x, y):
    return image.pixelColor(x, y).getRgb()[:3]


def near(colour, expected, tolerance=8):
    return all(abs(a - b) <= tolerance for a, b in zip(colour, expected))


def all_pixels_are(image, colour):
    return all(rgb(image, x, y) == colour for y in range(image.height()) for x in range(image.width()))


def open_frame(player, size=(200, 150)):
    """찍기 대역을 걸고 틀을 열어 size로 줄임 (옮기기 도구) — 틀을 돌려줌."""
    player._screenshot_grab = fake_grab([], player)
    player.start_screenshot()
    frame = player._screenshot_frame
    resize_to(frame, *size)
    return frame


def draw_line(frame, start, end, tool="pencil"):
    """그 도구로 틀이 있는 화면 창에 전역 start → end를 끎 (도구 줄 위가 아닌 틀 안쪽 좌표를 쓸 것)."""
    frame.set_tool(tool)
    drag(active_overlay(frame), frame.spec, start, end)


def test_marks_are_drawn_into_the_copied_picture(player, shots):
    frame = open_frame(player)
    x, y = frame.rect[:2]
    draw_line(frame, (x + 40, y + 75), (x + 160, y + 75))
    assert len(frame.marks) == 1
    copy_and_wait(player)
    image = QApplication.clipboard().image()
    assert (image.width(), image.height()) == (200, 150)
    assert near(rgb(image, 100, 75), RED)
    assert near(rgb(image, 60, 75), RED)
    assert rgb(image, 100, 10) == BLUE and rgb(image, 20, 75) == BLUE and rgb(image, 100, 140) == BLUE


def test_marks_land_at_the_same_place_on_a_scale_2_screen(player, shots, two_screens):
    player._screenshot_grab = fake_grab([], player)
    player.start_screenshot()
    frame = player._screenshot_frame
    b = two_screens.b
    bx = b.geometry[0]
    move_frame_to(frame, bx + 100, 50)
    assert frame.spec == b and frame.rect == (bx + 100, 50, 101, 81)
    draw_line(frame, (bx + 120, 90), (bx + 180, 90))
    copy_and_wait(player)
    image = QApplication.clipboard().image()
    assert (image.width(), image.height()) == (202, 162)
    column = (150 - 100) * 2     # 그림 좌표 = (전역 − 영역 원점) × 2
    rows = [yy for yy in range(image.height()) if near(rgb(image, column, yy), RED, 40)]
    assert rows, "그림에 표시가 없음"
    centre = sum(rows) / len(rows) + 0.5
    assert abs(centre - (90 - 50) * 2) <= 1
    assert len(rows) in (7, 8, 9)      # 굵기 4 × 배율 2
    assert rgb(image, column, 20) == BLUE


def test_written_jpg_file_has_the_marks_too(player, shots):
    frame = open_frame(player)
    x, y = frame.rect[:2]
    draw_line(frame, (x + 40, y + 75), (x + 160, y + 75))
    copy_and_wait(player)
    path = QApplication.clipboard().mimeData().urls()[0].toLocalFile()
    saved = QImage(path)
    assert not saved.isNull()
    assert near(rgb(saved, 100, 75), RED)
    assert near(rgb(saved, 100, 10), BLUE, 3)             # 파일은 JPG라 한두 단계 어긋날 수 있음


def test_no_marks_means_the_picture_is_untouched_and_no_draw_call(player, shots, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("표시가 없는데 draw_marks_on_image를 부름")

    monkeypatch.setattr(player_screenshot.screenshot_markup, "draw_marks_on_image", forbidden)
    open_frame(player, (40, 30))
    copy_and_wait(player)
    image = QApplication.clipboard().image()
    assert (image.width(), image.height()) == (40, 30)
    assert all_pixels_are(image, BLUE)
    assert note_text(player) == "스크린샷 복사됨 (40×30)"


def test_marks_outside_the_frame_are_not_in_the_picture_or_the_log(player, shots, capsys):
    frame = open_frame(player)
    x, y = frame.rect[:2]
    draw_line(frame, (x + 40, y + 75), (x + 160, y + 75))
    frame.set_tool("move")
    resize_to(frame, 200, 40)      # 표시(y + 75)는 틀 밖 — 화면 제자리에 남음
    assert len(frame.marks) == 1
    copy_and_wait(player)
    image = QApplication.clipboard().image()
    assert (image.width(), image.height()) == (200, 40)
    assert all_pixels_are(image, BLUE)
    out = capsys.readouterr().out
    assert "[스크린샷] 복사함: 200×40px" in out and "표시" not in out


def test_log_line_counts_drawn_marks_after_the_file_name(player, shots, tmp_path, capsys):
    open_video(player, tmp_path)
    frame = open_frame(player)
    x, y = frame.rect[:2]
    draw_line(frame, (x + 40, y + 50), (x + 160, y + 50))
    draw_line(frame, (x + 40, y + 100), (x + 160, y + 100), tool="line")
    copy_and_wait(player)
    name = os.path.basename(QApplication.clipboard().mimeData().urls()[0].toLocalFile())
    out = capsys.readouterr().out
    assert f"— 파일 {name} · 표시 2개\n" in out


def test_draw_failure_is_a_grab_failure_and_clipboard_is_untouched(player, shots, dialogs, monkeypatch):
    def boom(image, marks, rect):
        raise RuntimeError("대역 그려 넣기 실패")

    monkeypatch.setattr(player_screenshot.screenshot_markup, "draw_marks_on_image", boom)
    QApplication.clipboard().setImage(QImage(7, 5, QImage.Format_RGB32))
    frame = open_frame(player)
    x, y = frame.rect[:2]
    draw_line(frame, (x + 40, y + 75), (x + 160, y + 75))
    marks = frame.marks
    copy_and_wait(player)
    assert len(dialogs.criticals) == 1
    text = dialogs.criticals[0]
    assert "스크린샷을 찍지 못했습니다" in text and "대역 그려 넣기 실패" in text and "Traceback" in text
    image = QApplication.clipboard().image()
    assert (image.width(), image.height()) == (7, 5)
    assert_away_for_error(player, frame, marks)
    assert not os.path.exists(shots) or os.listdir(shots) == []


def test_starting_a_mark_pauses_playback_but_moving_the_frame_does_not(player, shots, tmp_path):
    open_video(player, tmp_path)
    QApplication.processEvents()
    paused = []
    original = player.pause_video

    def counting_pause(*args, **kwargs):
        paused.append(args)
        return original(*args, **kwargs)

    player.pause_video = counting_pause
    player.timer.start(600000)      # 재생 대역 (test_playback_untouched와 같음)
    try:
        frame = open_frame(player)
        x, y = frame.rect[:2]
        drag(active_overlay(frame), frame.spec, (x + 100, y + 75), (x + 90, y + 70))   # 옮기기 도구: 틀 옮기기
        assert frame.rect[:2] == (x - 10, y - 5)
        assert player.timer.isActive() and paused == []
        x, y = frame.rect[:2]
        frame.set_tool("pencil")
        mouse(active_overlay(frame), QEvent.MouseButtonPress,
              (x + 100 - frame.spec.geometry[0], y + 75 - frame.spec.geometry[1]))
        assert not player.timer.isActive() and len(paused) == 1
    finally:
        player.timer.stop()


def test_tool_colour_and_width_are_remembered_for_the_next_frame(player, shots):
    frame = open_frame(player)
    x, y = frame.rect[:2]
    draw_line(frame, (x + 40, y + 75), (x + 160, y + 75), tool="arrow")
    frame.set_color("#ffcc00")
    frame.set_width(8)
    press_key(active_overlay(frame), Qt.Key_Escape)
    assert wait_until(lambda: player._screenshot_frame is None)
    player.start_screenshot()
    frame = player._screenshot_frame
    assert tuple(frame.style) == ("arrow", "#ffcc00", 8)
    assert frame.marks == ()
    copy_and_wait(player)
    press_key(active_overlay(frame), Qt.Key_Escape)                 # 복사 뒤에도 틀이 남음 — Esc로 닫은 뒤 S
    assert player._screenshot_frame is None
    player.start_screenshot()
    assert tuple(player._screenshot_frame.style) == ("arrow", "#ffcc00", 8)    # 복사해도 기억


def written_files(folder):
    """폴더 아래(찍을 때마다의 하위 폴더 포함)의 모든 파일 이름."""
    return [name for _root, _dirs, names in os.walk(folder) for name in names]


def test_marks_are_not_remembered_and_not_saved_anywhere(player, shots):
    before = player.annotation_store.total_count()
    frame = open_frame(player)
    x, y = frame.rect[:2]
    draw_line(frame, (x + 40, y + 75), (x + 160, y + 75))
    copy_and_wait(player)
    assert player.annotation_store.total_count() == before
    assert written_files(shots) and all(n.endswith(".jpg") for n in written_files(shots))   # 쓴 것은 JPG뿐
    press_key(active_overlay(frame), Qt.Key_Escape)                 # 복사 뒤에도 틀이 남음 — Esc로 닫은 뒤 S
    player.start_screenshot()
    assert player._screenshot_frame.marks == ()


def test_marks_are_cleared_when_the_frame_closes(player, shots):
    frame = open_frame(player)
    x, y = frame.rect[:2]
    draw_line(frame, (x + 40, y + 75), (x + 160, y + 75))
    press_key(active_overlay(frame), Qt.Key_Return)
    assert len(player._screenshot_marks) == 1      # 복사를 청한 순간의 표시
    assert wait_until(lambda: player._screenshot_pending is None and not frame.is_busy)
    assert player._screenshot_marks == ()          # 찍은 뒤 놓음 — 표시는 틀에 그대로
    assert player._screenshot_frame is frame and len(frame.marks) == 1
    press_key(active_overlay(frame), Qt.Key_Escape)
    assert player._screenshot_frame is None and player._screenshot_marks == ()
    frame = open_frame(player)
    assert frame.marks == ()                       # 닫은 틀의 표시는 다음 틀에 없음
    x, y = frame.rect[:2]
    draw_line(frame, (x + 40, y + 75), (x + 160, y + 75))
    press_key(active_overlay(frame), Qt.Key_Escape)
    assert wait_until(lambda: player._screenshot_frame is None)
    assert player._screenshot_marks == ()


def test_moved_mark_is_drawn_at_its_new_place(player, shots):
    frame = open_frame(player)
    x, y = frame.rect[:2]
    draw_line(frame, (x + 40, y + 75), (x + 100, y + 75), tool="line")
    frame.set_tool("move")
    drag(active_overlay(frame), frame.spec, (x + 70, y + 75), (x + 70, y + 115))     # 선을 눌러 아래로 40
    assert frame.marks[0].points == ((x + 40, y + 115), (x + 100, y + 115)) and frame.rect[:2] == (x, y)
    copy_and_wait(player)
    image = QApplication.clipboard().image()
    assert near(rgb(image, 70, 115), RED)
    assert rgb(image, 70, 75) == BLUE


def test_selected_mark_handles_are_not_in_the_picture(player, shots):
    frame = open_frame(player)
    x, y = frame.rect[:2]
    draw_line(frame, (x + 40, y + 75), (x + 160, y + 75), tool="line")
    drag(active_overlay(frame), frame.spec, (x + 100, y + 75), (x + 100, y + 75))   # 고르기만
    assert frame.selected_mark == 0
    copy_and_wait(player)
    image = QApplication.clipboard().image()
    whites = [(xx, yy) for yy in range(image.height()) for xx in range(image.width())
              if near(rgb(image, xx, yy), (255, 255, 255), 20)]
    assert whites == [], f"그림에 손잡이(흰 사각형)가 들어감: {whites[:5]}"
    assert near(rgb(image, 100, 75), RED) and rgb(image, 40, 60) == BLUE


def test_deleted_mark_is_not_in_the_picture(player, shots):
    frame = open_frame(player)
    x, y = frame.rect[:2]
    draw_line(frame, (x + 40, y + 40), (x + 160, y + 40), tool="line")
    draw_line(frame, (x + 40, y + 110), (x + 160, y + 110), tool="line")
    drag(active_overlay(frame), frame.spec, (x + 100, y + 40), (x + 100, y + 40))    # 첫 선을 고름
    assert frame.selected_mark == 0 and frame.delete_selected() is True
    copy_and_wait(player)
    image = QApplication.clipboard().image()
    assert rgb(image, 100, 40) == BLUE
    assert near(rgb(image, 100, 110), RED)


def test_eraser_is_not_remembered_as_the_next_tool(player, shots):
    frame = open_frame(player)
    x, y = frame.rect[:2]
    draw_line(frame, (x + 40, y + 75), (x + 160, y + 75), tool="arrow")
    press_key(active_overlay(frame), Qt.Key_Escape)                 # 화살표를 기억
    assert wait_until(lambda: player._screenshot_frame is None)
    player.start_screenshot()
    frame = player._screenshot_frame
    assert frame.style.tool == "arrow"
    frame.set_tool("eraser")
    frame.set_color("#33cc66")
    frame.set_width(2)
    press_key(active_overlay(frame), Qt.Key_Escape)
    assert wait_until(lambda: player._screenshot_frame is None)
    player.start_screenshot()
    assert tuple(player._screenshot_frame.style) == ("arrow", "#33cc66", 2)


def test_tool_used_just_before_the_eraser_is_remembered(player, shots):
    frame = open_frame(player)
    assert frame.style.tool == "move"
    x, y = frame.rect[:2]
    draw_line(frame, (x + 40, y + 75), (x + 160, y + 75), tool="pencil")
    frame.set_tool("eraser")
    assert frame.remembered_style == sm.Style("pencil", frame.style.color, frame.style.width)
    copy_and_wait(player)
    press_key(active_overlay(frame), Qt.Key_Escape)                 # 복사 뒤에도 틀이 남음 — Esc로 닫은 뒤 S
    player.start_screenshot()
    assert player._screenshot_frame.style.tool == "pencil"


def test_partly_erased_line_in_the_picture(player, shots):
    frame = open_frame(player)
    x, y = frame.rect[:2]
    draw_line(frame, (x + 40, y + 75), (x + 160, y + 75), tool="line")
    frame.set_tool("eraser")
    drag(active_overlay(frame), frame.spec, (x + 100, y + 50), (x + 100, y + 100))   # 가운데를 가로질러 지움
    assert len(frame.marks) == 2
    copy_and_wait(player)
    image = QApplication.clipboard().image()
    assert rgb(image, 100, 75) == BLUE                       # 지운 자리는 원래 화면 색
    assert near(rgb(image, 60, 75), RED) and near(rgb(image, 140, 75), RED)
    ring_colour = [rgb(image, xx, yy) for yy in range(image.height()) for xx in range(image.width())
                   if near(rgb(image, xx, yy), (255, 255, 255), 20)]
    assert ring_colour == []                                 # 지우개 동그라미는 그림에 없음


def test_enter_while_drawing_puts_the_stroke_into_the_picture(player, shots):
    frame = open_frame(player)
    x, y = frame.rect[:2]
    frame.set_tool("pencil")
    overlay = active_overlay(frame)
    gx, gy = frame.spec.geometry[:2]
    QApplication.sendEvent(overlay, QMouseEvent(QEvent.MouseButtonPress, QPoint(x + 40 - gx, y + 75 - gy), Qt.LeftButton, Qt.LeftButton, Qt.NoModifier))
    QApplication.sendEvent(overlay, QMouseEvent(QEvent.MouseMove, QPoint(x + 160 - gx, y + 75 - gy), Qt.NoButton, Qt.LeftButton, Qt.NoModifier))
    copy_and_wait(player)                                   # 놓기 전에 복사 — 긋던 획이 그림에 (Ruling 16)
    image = QApplication.clipboard().image()
    assert near(rgb(image, 100, 75), RED)


# --- 수정 문구 (오른쪽 클릭 → 문구 → 글자 표시, Task 14) ---

def place_phrase(frame, at, phrase):
    """틀 창에 오른쪽 클릭(전역 at)을 보내고 받은 메뉴(띄우지 않는 대역)에서 phrase를 고름."""
    menus = []
    frame.show_phrase_menu = lambda menu, point: menus.append(menu)
    o = active_overlay(frame)
    gx, gy = frame.spec.geometry[:2]
    local = (at[0] - gx, at[1] - gy)
    mouse(o, QEvent.MouseButtonPress, local, Qt.RightButton)
    mouse(o, QEvent.MouseButtonRelease, local, Qt.RightButton)
    assert len(menus) == 1
    [action] = [a for a in menus[0].actions() if a.text() == phrase]
    action.trigger()


def test_phrase_text_goes_into_the_copied_picture_and_the_log(player, shots, tmp_path, capsys):
    open_video(player, tmp_path)
    frame = open_frame(player)
    x, y = frame.rect[:2]
    place_phrase(frame, (x + 20, y + 40), "렌더링에러")
    assert [m.tool for m in frame.marks] == ["text"] and frame.marks[0].text == "렌더링에러"
    (bx0, by0), (bx1, by1) = frame.marks[0].points
    copy_and_wait(player)
    image = QApplication.clipboard().image()
    assert (image.width(), image.height()) == (200, 150)
    inside = [(px, py) for py in range(int(by0 - y), int(by1 - y)) for px in range(int(bx0 - x), int(bx1 - x))]
    changed = [p for p in inside if rgb(image, *p) != BLUE]
    if changed:                                     # 글리프를 그리는 환경 — 상자 안에 잉크
        assert any(near(rgb(image, *p), RED, 40) for p in changed)
    else:
        assert not glyphs_draw_here(), "글리프를 그리는 환경인데 상자 안에 잉크가 없음"
    assert rgb(image, 195, 145) == BLUE and rgb(image, 2, 2) == BLUE      # 상자 밖은 그대로
    name = os.path.basename(QApplication.clipboard().mimeData().urls()[0].toLocalFile())
    assert f"— 파일 {name} · 표시 1개\n" in capsys.readouterr().out


def test_phrase_text_is_not_saved_anywhere(player, shots):
    before = player.annotation_store.total_count()
    frame = open_frame(player)
    x, y = frame.rect[:2]
    place_phrase(frame, (x + 20, y + 40), "카메라팬수정")
    copy_and_wait(player)
    assert player.annotation_store.total_count() == before
    assert written_files(shots) and all(n.endswith(".jpg") for n in written_files(shots))
    press_key(active_overlay(frame), Qt.Key_Escape)                 # 복사 뒤에도 틀이 남음 — Esc로 닫은 뒤 S
    player.start_screenshot()
    assert player._screenshot_frame.marks == ()


def glyphs_draw_here():
    from PyQt5.QtGui import QPainter
    image = QImage(200, 60, QImage.Format_RGB32)
    image.fill(QColor("#ffffff"))
    painter = QPainter(image)
    try:
        painter.setPen(QColor("#000000"))
        painter.setFont(markup_mod.text_font(4))
        painter.drawText(5, 40, "렌더링에러 DX")
    finally:
        painter.end()
    return any(image.pixelColor(xx, yy).red() < 128 for yy in range(60) for xx in range(200))


# --- 넣은 글자의 크기 바꾸기 (모서리 손잡이, Task 15) ---

GROW = 1.6          # 넣은 글자를 키우는 배율 (오른쪽 아래 손잡이로)


def room_for_grown_text(phrase, width, click, grow=GROW, margin=8):
    """click(틀 왼쪽 위에서 잰 오른쪽 클릭 자리)에 넣은 phrase 상자를 grow배로 키워도 틀 안에 드는 틀 크기 — 적어도 200×150.
    상자 크기는 글꼴로 잰 값이라 환경마다 다름(글꼴 없는 Windows CI의 offscreen은 Mac보다 넓게 잼) — 틀을 거기에 맞춤."""
    w, h = markup_mod.text_box_size(phrase, width)
    left = click[0] + sm.TEXT_GAP                       # 틀이 넉넉하면 sm.place_text가 상자를 밀지 않음
    top = max(0.0, click[1] - h / 2)
    return max(200, math.ceil(left + grow * w) + margin), max(150, math.ceil(top + grow * h) + margin)


def test_resized_phrase_text_goes_into_the_copied_picture_at_its_new_size(player, shots, tmp_path, capsys):
    open_video(player, tmp_path)
    click = (20, 40)
    fw, fh = room_for_grown_text("렌더링에러", sm.DEFAULT_STYLE.width, click)
    frame = open_frame(player, size=(fw, fh))
    assert frame.style == sm.DEFAULT_STYLE                                      # 잰 굵기 = 넣을 글자의 굵기
    x, y = frame.rect[:2]
    place_phrase(frame, (x + click[0], y + click[1]), "렌더링에러")
    placed = frame.marks[0]
    (bx0, by0), (bx1, by1) = placed.points
    assert bx0 == x + click[0] + sm.TEXT_GAP                                    # 틀 오른쪽에 밀리지 않음
    overlay = active_overlay(frame)
    middle = (int((bx0 + bx1) / 2), int((by0 + by1) / 2))
    drag(overlay, frame.spec, middle, middle)                                   # 고르기만 (옮기기 도구)
    assert frame.selected_mark == 0 and frame.marks == (placed,)
    corner = (int(round(bx1)), int(round(by1)))
    target = (int(bx0 + GROW * (bx1 - bx0)), int(by0 + GROW * (by1 - by0)))
    drag(overlay, frame.spec, corner, target)                                   # 오른쪽 아래 손잡이
    grown = sm.resize_mark(placed, "br", target)
    assert frame.marks == (grown,) and frame.selected_mark == 0
    (gx0, gy0), (gx1, gy1) = grown.points
    assert gx1 - x <= fw and gy1 - y <= fh                                      # 키운 상자도 틀 안
    copy_and_wait(player)
    image = QApplication.clipboard().image()
    assert (image.width(), image.height()) == (fw, fh)
    ink = [(px, py) for py in range(fh) for px in range(fw) if rgb(image, px, py) != BLUE]
    if ink:                                         # 글리프를 그리는 환경 — 잉크가 키운 상자를 채움
        xs = [p[0] for p in ink]
        ys = [p[1] for p in ink]
        assert min(xs) >= gx0 - x - 3 and max(xs) <= gx1 - x + 3
        assert min(ys) >= gy0 - y - 3 and max(ys) <= gy1 - y + 3
        assert max(xs) > bx1 - x + 10 and max(ys) > by1 - y + 5             # 원래 상자보다 오른쪽·아래로 나감
        assert any(near(rgb(image, *p), RED, 40) for p in ink)
        assert not any(near(rgb(image, *p), (255, 255, 255), 20) for p in ink)   # 손잡이·둘레 선은 그림에 없음
    else:
        assert not glyphs_draw_here(), "글리프를 그리는 환경인데 그림에 잉크가 없음"
    name = os.path.basename(QApplication.clipboard().mimeData().urls()[0].toLocalFile())
    assert f"— 파일 {name} · 표시 1개\n" in capsys.readouterr().out


# --- 고른 표시의 색 바꾸기 (Task 16) ---

def click_color(frame, color):
    """틀이 있는 화면 창의 도구 줄에서 그 색의 단추를 진짜로 누름 (buttonClicked → colorChosen 길)."""
    from PyQt5.QtWidgets import QToolButton
    from yesoncheck import screenshot_toolbar
    (bar,) = active_overlay(frame).findChildren(screenshot_toolbar.MarkToolbar)
    bar.findChild(QToolButton, f"shotColor_{sm.COLORS.index(color)}").click()


def test_recolored_marks_go_into_the_copied_picture_in_their_new_color(player, shots):
    yellow, green = (255, 204, 0), (51, 204, 102)
    frame = open_frame(player)
    x, y = frame.rect[:2]
    place_phrase(frame, (x + 20, y + 30), "렌더링에러")                       # 빨간 글자
    draw_line(frame, (x + 20, y + 90), (x + 180, y + 140), tool="rect")       # 빨간 사각형
    frame.set_tool("move")
    text, box = frame.marks
    assert text.color == box.color == "#ff3333"
    overlay = active_overlay(frame)
    drag(overlay, frame.spec, (x + 100, y + 90), (x + 100, y + 90))           # 사각형의 윗변을 눌러 고름
    assert frame.selected_mark == 1
    click_color(frame, "#ffcc00")
    (bx0, by0), (bx1, by1) = text.points
    middle = (int((bx0 + bx1) / 2), int((by0 + by1) / 2))
    drag(overlay, frame.spec, middle, middle)                                 # 글자를 고름
    assert frame.selected_mark == 0
    click_color(frame, "#33cc66")
    assert frame.marks == (text._replace(color="#33cc66"), box._replace(color="#ffcc00"))
    copy_and_wait(player)
    image = QApplication.clipboard().image()
    assert (image.width(), image.height()) == (200, 150)
    assert near(rgb(image, 100, 90), yellow) and near(rgb(image, 20, 115), yellow)   # 사각형의 윗변·왼변이 새 색
    edge = [rgb(image, px, 90) for px in range(30, 170)] + [rgb(image, 20, py) for py in range(100, 130)]
    assert not any(near(c, RED, 40) for c in edge)
    inside = [(px, py) for py in range(int(by0 - y), int(by1 - y)) for px in range(int(bx0 - x), int(bx1 - x))]
    ink = [p for p in inside if rgb(image, *p) != BLUE]
    if ink:                                         # 글리프를 그리는 환경 — 글자의 잉크가 새 색
        assert any(near(rgb(image, *p), green, 40) for p in ink)
        assert not any(near(rgb(image, *p), RED, 40) for p in ink)
    else:
        assert not glyphs_draw_here(), "글리프를 그리는 환경인데 상자 안에 잉크가 없음"


# --- 고른 도형·펜슬의 굵기 바꾸기 (Task 17) ---

def click_width(frame, width):
    """틀이 있는 화면 창의 도구 줄에서 그 굵기의 단추를 진짜로 누름 (buttonClicked → widthChosen 길)."""
    from PyQt5.QtWidgets import QToolButton
    from yesoncheck import screenshot_toolbar
    (bar,) = active_overlay(frame).findChildren(screenshot_toolbar.MarkToolbar)
    bar.findChild(QToolButton, f"shotWidth_{width}").click()


def red_rows(image, x, rows):
    return sum(1 for py in range(*rows) if near(rgb(image, x, py), RED, 40))


def red_columns(image, y, columns):
    return sum(1 for px in range(*columns) if near(rgb(image, px, y), RED, 40))


def test_rewidthed_shape_goes_into_the_copied_picture_with_its_new_width(player, shots):
    frame = open_frame(player)
    x, y = frame.rect[:2]
    frame.set_width(2)
    draw_line(frame, (x + 20, y + 40), (x + 180, y + 120), tool="rect")       # 굵기 2 사각형
    draw_line(frame, (x + 40, y + 140), (x + 160, y + 140), tool="line")      # 굵기 2 선 — 그대로 둘 것
    frame.set_tool("move")
    box, line = frame.marks
    assert box.width == line.width == 2
    drag(active_overlay(frame), frame.spec, (x + 100, y + 40), (x + 100, y + 40))   # 사각형의 윗변을 눌러 고름
    assert frame.selected_mark == 0
    click_width(frame, 8)
    assert frame.marks == (box._replace(width=8), line)
    copy_and_wait(player)
    image = QApplication.clipboard().image()
    assert (image.width(), image.height()) == (200, 150)
    assert 7 <= red_rows(image, 100, (30, 50)) <= 9                           # 윗변(y 40)이 8픽셀 두께
    assert 7 <= red_columns(image, 80, (10, 30)) <= 9                          # 왼변(x 20)도
    assert 1 <= red_rows(image, 100, (134, 146)) <= 3                          # 고르지 않은 선은 2픽셀 그대로


# --- 저장 이름: 틀의 가운데가 영상 그림 위일 때만 영상 이름 (저장·복사·끌기 같은 규칙) ---

DATE_NAME = re.compile(r"^YesonCheck_\d{8}_\d{6}\.jpg$")


def named_by_all_three_ways(player, monkeypatch, tmp_path):
    """같은 틀로 복사·저장·끌기를 차례로 하고 (클립보드 파일·저장 파일·끌기 파일)의 이름을 돌려줌 — 끌기는 대역(_screenshot_exec_drag)."""
    from yesoncheck import screenshot_save
    monkeypatch.setattr(screenshot_save, "prefs_path", lambda: str(tmp_path / "prefs.json"))
    frame = player._screenshot_frame
    settled = lambda: player._screenshot_pending is None and not frame.is_busy and player._screenshot_drag_frame is None
    copy_and_wait(player)
    copied = os.path.basename(clipboard_file())
    QApplication.sendEvent(active_overlay(frame), QKeyEvent(QEvent.KeyPress, Qt.Key_S, Qt.ControlModifier, "s"))
    assert wait_until(settled)
    folder, _ = screenshot_save.current_folder()
    [saved] = os.listdir(folder)
    dragged = []
    player._screenshot_button_down = lambda: True
    player._screenshot_exec_drag = lambda d: dragged.append(os.path.basename(d.mimeData().urls()[0].toLocalFile())) or Qt.IgnoreAction
    QTest.mousePress(active_overlay(frame).findChild(QToolButton, "shotDrag"), Qt.LeftButton)
    assert wait_until(lambda: settled() and dragged)
    QTest.mouseRelease(QWidget(), Qt.LeftButton)
    return copied, saved, dragged[0]


def test_frame_over_the_video_is_named_after_the_video_in_all_three_ways(player, shots, tmp_path, monkeypatch):
    open_video(player, tmp_path, "A_SHOT.mp4")
    player._screenshot_grab = fake_grab([], player)
    player.start_screenshot()
    resize_to(player._screenshot_frame, 40, 30)
    assert sr.centre_inside(player._screenshot_frame.rect, player._screenshot_video_area())
    names = named_by_all_three_ways(player, monkeypatch, tmp_path)
    assert all(re.fullmatch(r"A_SHOT_f\d+(_\d+)?\.jpg", n) for n in names), names


def test_frame_dragged_off_the_video_picture_gets_the_date_name_in_all_three_ways(player, shots, tmp_path, monkeypatch):
    open_video(player, tmp_path, "A_SHOT.mp4")
    player._screenshot_grab = fake_grab([], player)
    player.start_screenshot()
    frame = player._screenshot_frame
    area = player._screenshot_video_area()
    move_frame_to(frame, 0, 0)                                      # 같은 화면의 왼쪽 위 끝 — 영상 그림(뷰포트) 밖
    assert not sr.centre_inside(frame.rect, area)
    names = named_by_all_three_ways(player, monkeypatch, tmp_path)
    assert all(DATE_NAME.match(re.sub(r"_\d+\.jpg$", ".jpg", n)) or DATE_NAME.match(n) for n in names), names
    assert not any("A_SHOT" in n for n in names)


def test_frame_dragged_to_another_screen_gets_the_date_name(player, shots, tmp_path, two_screens):
    open_video(player, tmp_path, "A_SHOT.mp4")
    player._screenshot_grab = fake_grab([], player)
    player.start_screenshot()
    move_frame_to(player._screenshot_frame, two_screens.b.geometry[0] + 800, 50)       # 플레이어 창(1000 너비)이 B로 삐져나온 곳보다 먼 쪽
    assert player._screenshot_frame.spec == two_screens.b
    assert not sr.centre_inside(player._screenshot_frame.rect, player._screenshot_video_area())
    copy_and_wait(player)
    assert DATE_NAME.match(os.path.basename(clipboard_file()))


def test_minimised_player_gets_the_date_name(player, shots, tmp_path):
    open_video(player, tmp_path, "A_SHOT.mp4")
    player._screenshot_grab = fake_grab([], player)
    player.start_screenshot()
    resize_to(player._screenshot_frame, 40, 30)
    player.setWindowState(player.windowState() | Qt.WindowMinimized)
    assert player.isMinimized()
    copy_and_wait(player)
    assert DATE_NAME.match(os.path.basename(clipboard_file()))


def test_no_video_gets_the_date_name(player, shots):
    assert not player.filename_a
    take(player)
    assert DATE_NAME.match(os.path.basename(clipboard_file()))
