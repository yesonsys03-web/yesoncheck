"""스크린샷 틀의 창 안 그릇을 플레이어에 잇는 길 (Windows 창 안 틀) — 진짜 VideoPlayer + 진짜 ScreenshotFrame + 진짜 WindowHost.

플레이어가 틀을 열 때 고르기의 재료(_screenshot_host_materials)를 주고, 따라가기 확인(_screenshot_follow_check)마다 그릇을 다시 봄
(frame.check_holder). 틀이 그릇을 고르고 바꾸는 규칙 자체는 test_screenshot_host_frame·test_screenshot_rules, 위젯은 test_screenshot_window_host.
같은 블록에서 플레이어는 틀의 '앱이 활성인가'(app_state)를 OS 앞 창의 프로세스로 바꿔 끼움(맨 아래 묶음 — 물음 자체는 test_windows_foreground).

새 길은 `screenshot_window_host.uses_window_host`를 참으로 바꿔 켬(host_player) — 그대로면(offscreen·Mac) 플레이어는 재료를 주지 않음.
offscreen 함정: offscreen 화면(800×600)은 플레이어(1000×700)보다 작아 틀이 화면 안으로 잘림 — 기대값은 고정 숫자가 아니라 지금 geometry에서
계산하고, 시험마다 전제(sr.host_reason이 기대한 사유인지)를 먼저 단언함.
offscreen 함정 둘: offscreen은 보인 창을 다음 이벤트 차례에 활성으로 만듦(WA_ShowWithoutActivating을 모름) — 틀을 열면 함께 보인 따로 된 틀 창
(창 안에서는 아무것도 그리지 않음)이 활성이 되어 키 포커스가 창 안 위젯을 떠남. 포커스·키를 보는 시험은 준비물 active_host_player(이벤트를 한 번
돌린 뒤 틀을 다시 활성화하고, 그 활성화가 남긴 100ms force_focus 타이머를 보낸 뒤 넘김)와 host_with_focus를 씀.
"""

import os
import sys
import traceback
from types import SimpleNamespace
from typing import List, Tuple

import cv2
import numpy as np
import pytest
from PyQt5 import sip
from PyQt5.QtCore import QEvent, QEventLoop, QObject, QPoint, QPointF, QRect, Qt, QTimer
from PyQt5.QtGui import QContextMenuEvent, QGuiApplication, QRegion, QWheelEvent
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QInputDialog, QLineEdit, QWidget

from tests.conftest import write_test_video
from tests.test_force_focus import _record_focus_calls
from tests.test_screenshot_capture import copy_and_wait, fake_grab, open_video, two_screens, wait_until  # noqa: F401 (two_screens: 픽스처)
from tests.test_screenshot_drag import DROP, ReleaseLog, release_left_button, settled  # noqa: F401 (release_left_button: autouse 픽스처 — QTest.mousePress가 남긴 눌린 단추를 시험마다 놓음)
from tests.test_screenshot_frame import ErrorRecorder, _FakeDialog
from tests.test_screenshot_host_frame import _fresh_lines, host_frame, lines, on  # noqa: F401 (_fresh_lines: autouse 픽스처 — lines의 기록을 시험마다 비움, host_frame: 픽스처)
from tests.test_screenshot_inwindow import as_array
from tests.test_screenshot_player import f5_recorder, overlay_with_focus, player, send_key  # noqa: F401 (player: 픽스처)
from tests.test_sequence_frame_open import deliver_drag
from tests.test_work_paths_ui import new_player  # noqa: F401 (픽스처 — player가 씀)
from yesoncheck import player_screenshot, screenshot_drag, screenshot_frame
from yesoncheck import screenshot_rules as sr
from yesoncheck import screenshot_toolbar, screenshot_window_host, windows_foreground


@pytest.fixture(autouse=True)
def shot_errors(monkeypatch):
    """틀의 error_window를 기록 대역으로(이 파일의 모든 시험 — test_screenshot_host_frame의 host_frame과 같은 방법): 틀의 처리기가 실패하면 진짜
    알림은 모달 창(QMessageBox)이라 화면 없는 시험에서는 닫히지 않아 시험이 실패가 아니라 멈춤 — 기록으로 받고, 시험이 예상하지 않은 기록이 있으면
    끝날 때 실패. 일부러 실패를 만드는 시험은 shot_errors.expected = True로 알리고 기록(shot_errors.reports)을 직접 봄.
    (host_frame을 쓰는 시험은 그 준비물이 제 기록 대역으로 다시 바꿔 끼우고 제가 검사함.)
    Qt 슬롯(타이머·신호 — 예: 100ms 뒤의 force_focus)에서 빠져나간 예외도 끝날 때 실패: PyQt5는 sys.excepthook이 기본값이 아니면 qFatal 대신 그
    훅만 부르는데, 이 환경(파이썬 3.10)에서는 pytest가 끌어오는 exceptiongroup이 sys.excepthook을 바꿔 끼워 두어 트레이스백만 찍히고 시험은
    통과했음 — 이 파일의 시험 동안만 훅을 바꿔 끼워 적어 두고(앞 훅에도 넘겨 그대로 찍힘) 끝에 단언."""
    errors = ErrorRecorder()
    errors.expected = False
    monkeypatch.setattr(screenshot_frame, "error_window", errors)
    escaped, hook = [], sys.excepthook

    def record(kind, value, tb):
        escaped.append("".join(traceback.format_exception(kind, value, tb)))
        hook(kind, value, tb)

    monkeypatch.setattr(sys, "excepthook", record)
    yield errors
    assert errors.expected or errors.reports == [], f"틀의 처리기가 실패함: {errors.reports}"
    assert escaped == [], "Qt 슬롯에서 예외가 빠져나감:\n" + "\n".join(escaped)


@pytest.fixture
def host_player(player, monkeypatch, tmp_path, qapp):  # noqa: F811
    """창 안 틀 길을 켠 플레이어 — 영상을 열고 창에 맞춘 뒤."""
    monkeypatch.setattr(screenshot_window_host, "uses_window_host", lambda: True)
    monkeypatch.setattr(windows_foreground, "foreground_is_ours", lambda: True)   # 기본은 '이 앱이 앞' — 진짜 물음(user32)은 Windows 밖에서는 예외, Windows CI 러너에서는 그때 앞에 있는 창에 따라 갈림
    open_video(player, tmp_path)
    player.videoWidget.fit_to_window()
    qapp.processEvents()
    return player


def client_of(player) -> sr.Rect:
    """플레이어 창 안쪽(전역) — 창 안 위젯이 잘리는 사각형(WindowHost.fit의 부모 사각형)."""
    return QRect(player.mapToGlobal(QPoint(0, 0)), player.size()).getRect()


def expected_geometry(player, frame) -> sr.Rect:
    """창 안 위젯이 있어야 할 자리(창 기준) — 틀의 잡는 바깥 사각형을 창 안쪽으로 자른 것 − 창 원점."""
    client = client_of(player)
    bx, by, bw, bh = sr.host_bounds(frame.rect, client)
    return (bx - client[0], by - client[1], bw, bh)


def video_rect_in(player) -> QRect:
    """영상 위젯의 자리 (플레이어 좌표)."""
    return QRect(player.videoWidget.mapTo(player, QPoint(0, 0)), player.videoWidget.size())


def frame_local(player, frame) -> QRect:
    """틀의 자리 (플레이어 좌표)."""
    return QRect(*frame.rect).translated(-player.mapToGlobal(QPoint(0, 0)))


def changed_points(before, after, rect: QRect) -> List[QPoint]:
    """rect(플레이어 좌표 — 그림 밖은 자름) 안에서 두 그림(as_array)의 화소가 다른 자리, 플레이어 좌표."""
    assert before.shape == after.shape
    height, width = before.shape[:2]
    area = rect.intersected(QRect(0, 0, width, height))
    if area.isEmpty():
        return []
    x0, y0 = area.x(), area.y()
    x1, y1 = x0 + area.width(), y0 + area.height()
    differ = (before[y0:y1, x0:x1] != after[y0:y1, x0:x1]).any(axis=2)
    return [QPoint(x0 + int(x), y0 + int(y)) for y, x in np.argwhere(differ)]


def test_s_opens_in_the_window_from_the_first_paint(host_player, qapp, capsys):
    host_player.start_screenshot(); qapp.processEvents()
    f = host_player._screenshot_frame
    assert f.in_window and f.window_host.parentWidget() is host_player
    assert f.window_host.geometry().getRect() == expected_geometry(host_player, f)
    assert all(o.painted_frame is None for o in f.overlays)
    assert lines(capsys) == ["[스크린샷] 틀을 플레이어 창 안에 그림 (화면 1)"]


def test_window_resize_and_move_carry_the_frame_without_the_tick(host_player, qapp):
    host_player.start_screenshot(); f = host_player._screenshot_frame
    host_player._screenshot_follow_timer.stop()
    before = f.rect
    host_player.resize(host_player.width() - 120, host_player.height() - 60); qapp.processEvents()
    assert not host_player._screenshot_follow_timer.isActive() and f.rect != before
    assert f.in_window and f.window_host.geometry().getRect() == expected_geometry(host_player, f)
    moved = f.rect
    host_player.move(host_player.x() + 30, host_player.y() + 20); qapp.processEvents()
    assert f.rect != moved and f.window_host.geometry().getRect() == expected_geometry(host_player, f)


def test_zoom_out_of_window_and_back(host_player, qapp, capsys):
    host_player.move(0, 0); host_player.resize(700, 590); qapp.processEvents()   # 화면(800×600) 안 — 화면에 잘린 틀도 창 밖으로 나가게
    host_player.start_screenshot(); f = host_player._screenshot_frame
    host_player.videoWidget.scale(3.0, 3.0); qapp.processEvents(); host_player._screenshot_follow_check()
    assert sr.host_reason(f.rect, f.spec, f.following, host_player._screenshot_host_materials(), "auto") == sr.HOST_OUT_OF_WINDOW  # 전제
    assert not f.in_window
    host_player.videoWidget.fit_to_window(); qapp.processEvents(); host_player._screenshot_follow_check()
    assert f.in_window and lines(capsys)[-1] == "[스크린샷] 틀을 플레이어 창 안에 그림 (화면 1)"


def test_minimized_player_keeps_the_holder(host_player, qapp):
    host_player.start_screenshot(); f = host_player._screenshot_frame
    host_player.showMinimized(); qapp.processEvents()
    assert host_player._screenshot_host_materials().minimized and f.in_window
    host_player.showNormal(); qapp.processEvents(); host_player._screenshot_follow_check()
    assert f.in_window


def test_modal_hides_both_holders_and_revive_rechooses(host_player, qapp):
    host_player.start_screenshot(); f = host_player._screenshot_frame
    f.modal_open = lambda: True; f._on_focus_window(None)
    assert not f.window_host.isVisible() and not f._toolbar.isVisible()
    f.modal_open = lambda: False; f._on_focus_window(host_player.windowHandle())
    assert f.in_window and f.window_host.isVisible() and f._toolbar.isVisible()


def test_screens_changed_cancels_and_hides_the_host(host_player, qapp):
    host_player.start_screenshot(); f = host_player._screenshot_frame; host = f.window_host
    f._on_screens_changed(None); qapp.processEvents()
    assert host_player._screenshot_frame is None and (sip.isdeleted(host) or not host.isVisible())


def test_dragging_to_the_other_screen_and_back(host_player, two_screens, qapp, capsys):  # noqa: F811
    host_player.start_screenshot(); f = host_player._screenshot_frame; f.set_tool("move"); host = f.window_host
    cx, cy = f.rect[0] + f.rect[2] // 2, f.rect[1] + f.rect[3] // 2
    to = (two_screens.b.geometry[0] + 100, cy)
    on(host, QEvent.MouseButtonPress, (cx, cy)); on(host, QEvent.MouseMove, to, Qt.LeftButton)
    assert f.spec == two_screens.b and not f.in_window and lines(capsys)[-1].endswith("(화면 2 — 다른 화면)")
    on(host, QEvent.MouseMove, (cx, cy), Qt.LeftButton); on(host, QEvent.MouseButtonRelease, (cx, cy))
    assert f.spec == two_screens.a and f.in_window


def test_painting_changes_only_the_frame_toolbar_and_note(host_player, qapp):
    before = as_array(host_player.grab().toImage())
    host_player.start_screenshot(); qapp.processEvents()
    f = host_player._screenshot_frame; host, bar = f.window_host, f._toolbar
    after = as_array(host_player.grab().toImage())
    allowed = host.mask().translated(host.pos()).united(QRegion(bar.geometry()))
    if bar.note_label.isVisible():
        allowed = allowed.united(QRegion(bar.note_label.geometry()))
    assert [p for p in changed_points(before, after, video_rect_in(host_player)) if not allowed.contains(p)] == []
    edge = frame_local(host_player, f).topLeft()
    assert tuple(after[edge.y(), edge.x(), :3]) == (255, 255, 255)   # 흰 테두리 (흰색은 바이트 차례와 무관)
    inner = frame_local(host_player, f).adjusted(8, 8, -8, -8)
    assert [p for p in changed_points(before, after, inner) if not bar.geometry().contains(p)] == []   # 틀 안: 검정·시트 배경 없음 — 영상 그대로


def test_theme_switch_keeps_the_host_transparent(host_player, qapp):                  # Review Focus 1
    before = as_array(host_player.grab().toImage())
    host_player.start_screenshot(); qapp.processEvents()
    f = host_player._screenshot_frame; bar = f._toolbar
    for switch in (host_player.set_light_theme, host_player.set_dark_theme):
        switch(); qapp.processEvents()
        assert f.in_window and f.window_host.isVisible()
        after = as_array(host_player.grab().toImage())
        inner = frame_local(host_player, f).adjusted(8, 8, -8, -8)
        assert [p for p in changed_points(before, after, inner) if not bar.geometry().contains(p)] == []


def test_other_controls_raising_themselves_are_covered_again_after_one_check(host_player, qapp):
    host_player.start_screenshot(); f = host_player._screenshot_frame; widgets = [f._toolbar, f._toolbar.note_label]
    host_player.overlayFrame.raise_()
    assert not f.window_host.stack_ok(widgets)
    host_player._screenshot_follow_check()
    assert f.window_host.stack_ok(widgets)


# Review Focus 4 — 다른 영상을 열면 그릇을 다시 봄. 길이 둘이라(틀이 바뀐 차례 — follow_picture → _frame_changed, 따라가기 확인의 고르기 —
# check_holder) 한 시험에서 둘을 함께 돌리면 한쪽이 빠져도 다른 쪽이 메워 통과함 → 시험마다 한 길만 열어 둠.

def test_opening_another_video_reevaluates_the_holder(host_player, tmp_path, qapp, monkeypatch, dialogs):   # Review Focus 4 — 틀이 바뀐 차례의 길
    """따라가는 틀: 새 그림을 따라 옮겨진 그 차례(_frame_changed)가 창 안 위젯을 맞춤 — 따라가기 확인의 고르기(check_holder)는 꺼 둠."""
    host_player.start_screenshot(); f = host_player._screenshot_frame
    before = f.rect
    monkeypatch.setattr(f, "check_holder", lambda: None)
    other = str(tmp_path / "EP101_SC002_TK1.mp4"); write_test_video(other, size=(480, 200))
    host_player.open_file("A", other); qapp.processEvents(); host_player._screenshot_follow_check()
    assert f.rect != before                                          # 전제: 틀이 따라갔음
    reason = sr.host_reason(f.rect, f.spec, f.following, host_player._screenshot_host_materials(), "auto")
    assert host_player._screenshot_frame is f and reason is None and f.in_window     # 그림을 따라간 틀은 새 그림 위 — 창 안 그대로 (그림은 창 안의 뷰에 맞춰짐)
    assert f.window_host.geometry().getRect() == expected_geometry(host_player, f)
    assert dialogs.criticals == []


def test_opening_another_video_rechooses_a_frame_that_does_not_follow(host_player, tmp_path, qapp, monkeypatch, capsys, dialogs):  # Review Focus 4 — 확인의 길
    """영상 밖에 연 틀(가운데가 보이는 그림 밖 — 따라가지 않음): 다른 영상을 열어 새 그림이 틀 밑에 와도 follow_picture는 없고, 따라가기 확인의
    고르기(check_holder)만이 창 안으로 데려옴."""
    wide = str(tmp_path / "EP101_SC002_TK1.mp4"); write_test_video(wide, size=(480, 200))
    host_player.open_file("A", wide); host_player.videoWidget.fit_to_window(); qapp.processEvents()
    spec, (x, y, w, h) = sr.default_rect(host_player._screenshot_video_area(), player_screenshot.screen_specs())
    above = (x + w // 2 - 60, y - 30 - 45, 120, 90)                  # 가운데가 넓은 그림 위 30px — 뷰 안·창 안, 그림 밖
    monkeypatch.setattr(sr, "default_rect", lambda area, screens: (spec, above))
    host_player.start_screenshot(); f = host_player._screenshot_frame
    assert f.rect == above and not f.following and not f.in_window and lines(capsys)[-1].endswith("— 영상 밖)")    # 전제
    follows = []
    monkeypatch.setattr(f, "follow_picture", lambda old, new: follows.append(new))
    tall = str(tmp_path / "EP101_SC003_TK1.mp4"); write_test_video(tall)          # 4:3 — 뷰를 채워 틀 밑으로
    host_player.open_file("A", tall); qapp.processEvents(); host_player._screenshot_follow_check()
    assert follows == [] and f.rect == above                         # 전제: 따라가지 않음
    assert host_player._screenshot_frame is f and f.in_window and lines(capsys)[-1] == "[스크린샷] 틀을 플레이어 창 안에 그림 (화면 1)"
    assert f.window_host.geometry().getRect() == expected_geometry(host_player, f)
    assert dialogs.criticals == []


def test_picture_touching_the_window_edge_opens_in_window(player, monkeypatch, tmp_path, qapp, capsys):  # noqa: F811 — Review Focus 5
    monkeypatch.setattr(screenshot_window_host, "uses_window_host", lambda: True)
    player.move(0, 0); player.resize(700, 590)                       # 화면(offscreen) 안 · 가로가 꽉 차는 뷰포트
    open_video(player, tmp_path); player.videoWidget.fit_to_window(); qapp.processEvents()
    l, t, r, b = player._screenshot_picture_edges(); client = client_of(player); cx, cy, cw, ch = client
    gap = 2 + player.videoWidget.frameWidth()                        # 그림 오른쪽과 창 안쪽 오른쪽의 허용 차 = Qt fitInView가 남기는 여백 2 + 영상 위젯 테두리 폭(frameWidth — 실행 때 읽음)
    assert abs(r - (cx + cw)) <= gap                                 # 전제: 그림 오른쪽 = 창 안쪽 오른쪽 (도구 패널 닫힘)
    player.start_screenshot(); f = player._screenshot_frame
    assert abs(f.rect[0] + f.rect[2] - r) <= 1                        # 전제: 틀이 화면에 잘리지 않음
    assert sr.contains(client, f.rect) and not sr.contains(client, sr.catch_bounds(f.rect))   # 전제: 틀은 창 안, 잡는 칸은 넘침
    host = f.window_host
    assert f.in_window and lines(capsys) == ["[스크린샷] 틀을 플레이어 창 안에 그림 (화면 1)"]
    assert host.geometry().getRect() == expected_geometry(player, f) and host.geometry().right() == player.width() - 1
    ox, oy = host.origin(); y = f.rect[1] + f.rect[3] + 3 - oy        # 틀 아래 3px — 아래 손잡이들의 잡는 칸만 지나는 줄
    hx = f.rect[0] + f.rect[2] - sr.HANDLE_HIT                        # 오른쪽 아래 손잡이 잡는 칸의 왼쪽 (전역)
    piece = host.mask().intersected(QRegion(hx - ox, y, host.width(), 1)).boundingRect()
    assert piece.width() == cx + cw - hx < 2 * sr.HANDLE_HIT + 1      # 오른쪽 손잡이는 창 안 몫만 잡힘
    assert host.mask().boundingRect().right() == host.width() - 1    # 창 밖 몫 없음


def test_escape_env_keeps_the_overlay_path(host_player, monkeypatch, capsys):
    monkeypatch.setenv("YESONCHECK_SHOT_HOST", "overlay")
    host_player.start_screenshot(); f = host_player._screenshot_frame
    assert f.window_host is None and lines(capsys) == ["[스크린샷] 틀을 따로 된 창에 그림 (화면 1 — 탈출구)"]


def test_default_offscreen_player_has_no_host(player, tmp_path, qapp, capsys):        # noqa: F811 — Mac(그리고 offscreen 기본) 길
    open_video(player, tmp_path); player.start_screenshot(); f = player._screenshot_frame
    assert f.host_materials is None and f.window_host is None and lines(capsys) == []


# 계획의 시험 목록 밖 — 계획이 적은 것(재료는 틀을 보이기 전에, 재료의 모양) 중 위 시험이 물지 않는 둘 (변이로 확인: 재료를 show 뒤에 줌·client나 video를 다른 사각형으로)

def test_materials_are_given_before_the_frame_is_shown(host_player, monkeypatch):
    """재료·탈출구 값은 틀을 보이기 전에 — 뒤에 주면 틀은 재료 없이 보여(따로 된 창에서 열림) 그 뒤 첫 확인에서야 창 안으로 옮김."""
    seen = []
    real = screenshot_frame.ScreenshotFrame.show
    monkeypatch.setattr(screenshot_frame.ScreenshotFrame, "show", lambda self: seen.append((self.host_materials, self.host_mode)) or real(self))
    host_player.start_screenshot()
    assert seen == [(host_player._screenshot_host_materials, "auto")]


def test_materials_client_is_the_rectangle_the_host_is_clipped_to(host_player):
    """재료의 client(규칙이 '틀이 창 안인가'를 보는 사각형)는 창 안 위젯이 잘리는 사각형(WindowHost.fit — 부모의 사각형 전체)과 같아야 함 —
    다르면 규칙은 창 안이라는데 위젯은 잘리거나(틀이 창 밖으로 걸침) 그 반대. 나머지 재료도 정한 모양대로(화면의 geometry는 QRect가 아니라 튜플 —
    sr.host_reason이 ScreenSpec의 튜플과 견줌)."""
    host_player.start_screenshot(); host = host_player._screenshot_frame.window_host
    materials = host_player._screenshot_host_materials()
    parent = host.parentWidget(); o = parent.mapToGlobal(QPoint(0, 0))
    assert parent is host_player and materials.client == (o.x(), o.y(), parent.width(), parent.height()) == client_of(host_player)
    screen = host_player.windowHandle().screen()
    assert materials.video == host_player._screenshot_video_area() != materials.client
    assert materials.window_screen == (screen.name(), screen.geometry().getRect()) and type(materials.window_screen[1]) is tuple
    assert materials.minimized is False


def test_materials_client_and_the_host_clip_are_one_computation(host_player, monkeypatch):
    """위 시험이 보는 '같은 사각형'은 한 셈(screenshot_window_host.client_rect)에서 옴 — 재료와 창 안 위젯 맞추기가 따로 세지 않음(한쪽만 바뀌어
    어긋나지 않게)."""
    host_player.start_screenshot(); f = host_player._screenshot_frame; host = f.window_host
    asked = []
    real = screenshot_window_host.client_rect
    monkeypatch.setattr(screenshot_window_host, "client_rect", lambda window: asked.append(window) or real(window))
    host_player._screenshot_host_materials()
    host.fit(f.rect)
    assert asked == [host_player, host_player]


def test_materials_without_a_native_window_have_no_screen(host_player, monkeypatch, capsys):
    """플레이어 창의 네이티브 창이 없으면(screenshot_frame.window_screen이 None) 재료의 화면도 None — 나머지 재료는 그대로이고, 규칙은 그 틀을
    다른 화면으로 보아 따로 된 창에 그림."""
    host_player.start_screenshot(); f = host_player._screenshot_frame
    assert f.in_window                                               # 전제
    monkeypatch.setattr(screenshot_frame, "window_screen", lambda widget: None)
    materials = host_player._screenshot_host_materials()
    assert materials.window_screen is None and materials.client == client_of(host_player) and materials.minimized is False
    host_player._screenshot_follow_check()
    assert not f.in_window and lines(capsys)[-1] == "[스크린샷] 틀을 따로 된 창에 그림 (화면 1 — 다른 화면)"


# 포커스·키·깨우기·끌어다 놓기 (설계 §7.11.5) -----------------------------------------------------------------

@pytest.fixture
def active_host_player(host_player, qapp):
    """활성으로 만든 host_player에서 S로 틀을 연 것 — 키 포커스는 창 안 위젯에(host_with_focus가 기다려 돌려줌).
    offscreen은 틀과 함께 보인 따로 된 틀 창을 다음 이벤트 차례에 활성으로 만들어 포커스가 창 안 위젯을 떠나므로(머리말의 함정 둘 — 실측: 활성 창
    _FrameOverlay, 포커스 위젯 None) 이벤트를 한 번 돌린 뒤 틀을 다시 활성화함(S를 한 번 더 누른 것과 같은 길).
    그 활성화가 플레이어 창을 다시 활성으로 만들어 changeEvent가 100ms 뒤의 force_focus를 하나 예약함 — 남긴 채 넘기면 시험 본문이 그 타이머와
    시간을 다툼(포커스를 다른 칸으로 옮기거나 틀을 닫은 뒤에 돌면 포커스를 플레이어 창으로 가져가고 호출 기록도 늘림). 그래서 여기서 보냄:
    플레이어 창이 활성이 된 것(키 포커스가 창 안 위젯에 옴 = 타이머가 이미 예약됨)을 본 뒤 150ms를 기다리고 이벤트를 한 번 더 돌림(기다리는
    고리가 굶었어도 때가 지난 타이머가 그때 돎). 그 타이머는 틀이 키 포커스를 가진 동안이라 아무것도 하지 않음 — 넘기기 전에 전제(포커스·깨움)를 단언.
    예약된 타이머가 없었어도(플레이어 창이 이미 활성) 기다림만 남고 결과는 같음."""
    QApplication.setActiveWindow(host_player)
    QTest.qWait(250)        # show() 100ms 뒤의 force_focus 타이머를 먼저 보냄 (test_screenshot_player의 shown과 같음)
    host_player.start_screenshot(); qapp.processEvents()
    frame = host_player._screenshot_frame
    frame.activate(); qapp.processEvents()
    host = host_with_focus(host_player)
    QTest.qWait(150); qapp.processEvents()
    assert QApplication.focusWidget() is host and frame._awake, \
        f"자기 활성화가 남긴 force_focus 타이머를 보낸 뒤 전제가 깨짐 — 포커스 {QApplication.focusWidget()!r} · 깨움 {frame._awake}"
    return host_player


def host_with_focus(player):
    """틀이 열린 뒤 키 포커스가 창 안 위젯에 올 때까지 기다려 그 위젯을 돌려줌 (test_screenshot_player의 overlay_with_focus와 같은 모양)."""
    frame = player._screenshot_frame
    assert wait_until(lambda: QApplication.focusWidget() is frame.window_host), \
        f"포커스 위젯이 창 안 위젯이 아님: {QApplication.focusWidget()!r}"
    return frame.window_host


def centre(frame) -> Tuple[int, int]:
    """틀의 가운데 (전역)."""
    x, y, w, h = frame.rect
    return (x + w // 2, y + h // 2)


def offset(point: Tuple[int, int], dx: int, dy: int) -> Tuple[int, int]:
    return (point[0] + dx, point[1] + dy)


def current_frame(player) -> int:
    """A 캡처가 다음에 읽을 프레임 번호 — 키·휠이 플레이어로 새면(프레임 이동) 바뀜."""
    return int(player.cap_a.get(cv2.CAP_PROP_POS_FRAMES))


def resize_on_host(frame, w: int, h: int) -> None:
    """창 안 위젯에서 틀의 오른쪽 아래 손잡이를 끌어 크기를 (w, h)로 — 왼쪽 위는 그대로 (test_screenshot_capture의 resize_to와 같은 일, 그릇만 창 안 위젯)."""
    host = frame.window_host
    x, y, rw, rh = frame.rect
    on(host, QEvent.MouseButtonPress, (x + rw, y + rh)); on(host, QEvent.MouseMove, (x + w, y + h), Qt.LeftButton)
    on(host, QEvent.MouseButtonRelease, (x + w, y + h))
    assert frame.rect == (x, y, w, h)


def stroke(frame, start: Tuple[int, int]) -> None:
    """창 안 위젯에서 start부터 오른쪽으로 20 긋고 놓음."""
    host, end = frame.window_host, offset(start, 20, 0)
    on(host, QEvent.MouseButtonPress, start); on(host, QEvent.MouseMove, end, Qt.LeftButton)
    on(host, QEvent.MouseButtonRelease, end)


def test_frame_keys_work_the_same_on_the_host(active_host_player):
    f = active_host_player._screenshot_frame; host = host_with_focus(active_host_player)
    send_key(host, Qt.Key_E, "e"); assert f.style.tool == "eraser"
    send_key(host, Qt.Key_D, "d"); assert f.style.tool == "pencil"
    start = f.rect; resize_on_host(f, start[2] - 20, start[3] - 20)   # 손잡이 끌기 도우미 — 창 안 위젯에 보냄
    send_key(host, Qt.Key_R, "r"); assert f.rect == start


def test_space_arrows_and_tab_stay_with_the_frame(active_host_player, monkeypatch):
    seen = []
    monkeypatch.setattr(active_host_player, "run_key_shortcut", lambda e: seen.append(e.key()) or False)
    monkeypatch.setattr(active_host_player, "keyPressEvent", lambda e: seen.append(e.key()))
    host = host_with_focus(active_host_player); frame_no = current_frame(active_host_player)
    for k, t in ((Qt.Key_Space, " "), (Qt.Key_Left, ""), (Qt.Key_Right, ""), (Qt.Key_Up, ""), (Qt.Key_Down, "")):
        assert send_key(host, k, t).isAccepted(), k
    QTest.keyClick(host, Qt.Key_Tab)
    assert seen == [] and QApplication.focusWidget() is host and current_frame(active_host_player) == frame_no


def test_wheel_and_right_click_do_not_reach_the_player(active_host_player, monkeypatch):
    seen = []
    monkeypatch.setattr(active_host_player, "wheelEvent", lambda e: seen.append("wheel"))
    monkeypatch.setattr(active_host_player, "contextMenuEvent", lambda e: seen.append("menu"))
    f = active_host_player._screenshot_frame; host = f.window_host; frame_no = current_frame(active_host_player)
    (cx, cy), (ox, oy) = centre(f), host.origin(); at = QPoint(cx - ox, cy - oy)   # 틀 안 한 점 (위젯 좌표)
    wheel = QWheelEvent(QPointF(at), QPointF(host.mapToGlobal(at)), QPoint(), QPoint(0, 120),
                        Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
    QApplication.sendEvent(host, wheel)
    menu = QContextMenuEvent(QContextMenuEvent.Mouse, at, host.mapToGlobal(at))
    QApplication.sendEvent(host, menu)
    assert wheel.isAccepted() and menu.isAccepted()                  # 틀 위젯이 받아 삼킴 — 받지 않으면 플레이어로 올라감
    assert seen == [] and current_frame(active_host_player) == frame_no and QApplication.activePopupWidget() is None   # 번호 그대로·메뉴 안 뜸


def test_f5_shortcut_does_not_fire_from_the_host(active_host_player):
    fired = f5_recorder(active_host_player)
    QTest.keyClick(active_host_player, Qt.Key_F5)          # 대조 — 틀 위젯이 아닌 곳에서는 돎 (S 전 shown 픽스처와 같은 방법)
    count = len(fired)
    assert count == 1
    QTest.keyClick(host_with_focus(active_host_player), Qt.Key_F5)
    assert len(fired) == count and active_host_player._screenshot_frame.is_open


def test_focus_to_another_player_widget_turns_awake_off(active_host_player, qapp):
    f = active_host_player._screenshot_frame; host_with_focus(active_host_player)
    assert f._awake
    active_host_player.sidebar.setFocus(); qapp.processEvents()
    assert not f._awake
    f.set_tool("pencil"); marks = len(f.marks)
    stroke(f, centre(f))
    assert len(f.marks) == marks and f._awake                        # 첫 누름은 깨우기만 (§7.2)
    stroke(f, centre(f))
    assert len(f.marks) == marks + 1                                 # 대조 — 깨어난 뒤의 같은 누름은 그림


def test_phrase_menu_keeps_the_frame_awake(active_host_player, qapp):
    f = active_host_player._screenshot_frame; host = host_with_focus(active_host_player)
    f.show_phrase_menu = lambda menu, point: menu.winId()            # 창 손잡이만 만듦 — 진짜 팝업을 띄우지 않음(Windows의 화면 없는 CI는 진짜 팝업을 띄우다 죽은 적이 있음)
    f._open_phrase_menu(centre(f)); menu = f._phrase_menu
    assert menu.parent() is host and menu.windowHandle() is not None and not menu.isVisible()
    f._on_focus_window(menu.windowHandle()); f._on_focus_widget(host, menu)
    assert f._awake
    menu.close()


def test_custom_phrase_dialog_keeps_the_frame_awake(active_host_player, monkeypatch):
    """직접 입력 창도 틀의 것(문구 메뉴 시험과 같은 모양) — 창 안이면 그 창의 transientParent가 플레이어 창이라 창 수준 신호의 사슬로는 못 가름.
    입력 창은 test_screenshot_frame의 대역(_FakeDialog — exec_로 막지 않고 정해 둔 일을 함)으로 열고, 화면에 띄우지 않고 창 손잡이만 만듦(winId —
    Windows의 화면 없는 CI는 진짜 대화 상자를 띄우다 죽은 적이 있음: test_screenshot_frame의 진짜 팝업 시험이 그래서 건너뜀)."""
    monkeypatch.setattr(screenshot_frame, "QInputDialog", _FakeDialog)
    monkeypatch.setattr(_FakeDialog, "seen", [])
    f = active_host_player._screenshot_frame; host = host_with_focus(active_host_player)
    awake = []

    def while_open(dialog):
        dialog.winId(); edit = dialog.findChild(QLineEdit)
        assert dialog.parent() is host and f._phrase_dialog is dialog and dialog.windowHandle() is not None and edit is not None   # 전제
        f._on_focus_window(dialog.windowHandle()); f._on_focus_widget(host, edit)
        awake.append(f._awake)
        return QInputDialog.Rejected

    monkeypatch.setattr(_FakeDialog, "plan", while_open)
    assert f._dialog_phrase_text(centre(f)) is None and awake == [True]


def test_dropping_a_file_on_the_frame_opens_it_in_the_player(active_host_player, tmp_path, qapp):
    other = str(tmp_path / "EP101_SC003_TK1.mp4"); write_test_video(other)
    deliver_drag(active_host_player._screenshot_frame.window_host, [other])    # tests/test_sequence_frame_open.py의 도우미
    qapp.processEvents()
    assert os.path.basename(active_host_player.filename_a) == "EP101_SC003_TK1.mp4"
    assert active_host_player._screenshot_frame is not None


def test_s_again_focuses_the_host(active_host_player, qapp):
    f = active_host_player._screenshot_frame
    active_host_player.sidebar.setFocus(); qapp.processEvents()
    active_host_player.start_screenshot(); qapp.processEvents()
    assert QApplication.focusWidget() is f.window_host and f._awake


def test_no_focus_signal_without_the_window_path(player, tmp_path, monkeypatch, qapp):  # noqa: F811
    open_video(player, tmp_path)
    app = QApplication.instance(); base = app.receivers(app.focusChanged)
    player.start_screenshot()                                            # 새 길 꺼짐(Mac·offscreen 기본)
    assert app.receivers(app.focusChanged) == base
    player._screenshot_close(immediate=True)
    monkeypatch.setenv("YESONCHECK_SHOT_HOST", "overlay"); monkeypatch.setattr(screenshot_window_host, "uses_window_host", lambda: True)
    player.start_screenshot()                                            # 탈출구 — 창 안 위젯을 만들지 않으니 잇지 않음
    assert app.receivers(app.focusChanged) == base
    player._screenshot_close(immediate=True); monkeypatch.delenv("YESONCHECK_SHOT_HOST")
    player.start_screenshot()                                            # 창 안 — 하나 이음, 닫으면 끊음
    assert app.receivers(app.focusChanged) == base + 1
    player._screenshot_close(immediate=True)
    assert app.receivers(app.focusChanged) == base


def test_failing_show_after_the_host_leaves_no_focus_connection(host_player, monkeypatch):     # 사전 검사 7
    app = QApplication.instance(); base = app.receivers(app.focusChanged)

    def broken(self):
        raise RuntimeError("도구 줄을 만들다 실패 (시험)")

    monkeypatch.setattr(screenshot_frame.ScreenshotFrame, "_make_toolbar", broken)   # 창 안 위젯(_ensure_host — 이음) 뒤, _connected = True 전
    with pytest.raises(RuntimeError, match="시험"):
        host_player.start_screenshot()
    assert host_player._screenshot_frame is None and app.receivers(app.focusChanged) == base


class _NoWindow(QWidget):
    """포커스를 받은 위젯 대역 — window()를 묻는 자리에서 실패함(_on_focus_widget의 몸통을 실패시키려고)."""

    def window(self):
        raise RuntimeError("시험용 실패")


def test_a_failing_focus_widget_slot_is_reported_and_cancels(active_host_player, shot_errors, capsys):
    """신호 슬롯이라 예외를 내보내지 않음 — _handler_failed(알림 + cancelled("error")). 진짜 신호(QApplication.focusChanged)로 부름."""
    shot_errors.expected = True
    host = host_with_focus(active_host_player)
    stray = _NoWindow(active_host_player)
    QApplication.instance().focusChanged.emit(host, stray)
    assert shot_errors.reports == [("[스크린샷]", "키 포커스가 다른 위젯으로 옮긴 것을 처리하다가 오류가 났습니다")]
    assert active_host_player._screenshot_frame is None and "[스크린샷] 취소 (error)" in capsys.readouterr().out


# 위젯 수준 신호의 나머지 갈래 — 틀만으로 봄 (test_screenshot_host_frame의 준비물 host_frame: 플레이어 창 대역 + 시험이 주는 재료)

def test_focus_on_the_toolbar_or_note_keeps_the_frame_awake(host_frame, qapp):  # noqa: F811
    """도구 줄·잠깐 글(창 안에서는 플레이어 창의 자식 — 창 안 위젯의 형제)과 그 자식은 틀의 것. 모두 NoFocus라 클릭·Tab으로는 포커스를 받지 않음 —
    코드가 준 포커스(진짜 신호)와 슬롯을 직접 부른 것으로 봄."""
    f = host_frame.make(); f.activate(); qapp.processEvents(); bar = f._toolbar
    assert bar.parent() is host_frame.window and QApplication.focusWidget() is f.window_host and f._awake      # 전제
    bar.setFocus(); qapp.processEvents()
    assert QApplication.focusWidget() is bar and f._awake
    child = bar.findChildren(QWidget)[0]
    assert bar.isAncestorOf(child) and bar.note_label.parent() is host_frame.window                             # 전제
    for mine in (child, bar.note_label):
        f._on_focus_widget(bar, mine)
        assert f._awake


def test_frame_out_of_the_window_leaves_widget_focus_to_the_window_signal(host_frame, qapp):  # noqa: F811
    """창 안이 아닌 틀(따로 된 창에 그림)은 위젯 수준 신호에 아무것도 안 함 — 그때 포커스가 틀을 떠나는 것은 창 수준 신호의 몫(_on_focus_window).
    창 안 위젯을 한 번 만든 틀은 따로 된 창으로 바뀐 뒤에도 신호가 이어진 채라 이 갈래가 막음."""
    f = host_frame.make(); f.activate(); qapp.processEvents(); other = QWidget(host_frame.window)
    host_frame.mats["video"] = (600, 400, 10, 10); f.check_holder()
    assert not f.in_window and f.window_host is not None and f._awake                                           # 전제
    f._on_focus_widget(None, other)
    assert f._awake


def test_a_cancelled_frame_ignores_the_focus_widget_signal(host_frame, qapp):  # noqa: F811
    f = host_frame.make(); f.activate(); qapp.processEvents(); other = QWidget(host_frame.window)
    f.request_cancel()                                              # 취소 — 닫는 것은 부른 쪽 (신호는 닫을 때까지 이어진 채)
    assert f.in_window and f._awake                                 # 전제
    f._on_focus_widget(f.window_host, other)
    assert f._awake


def test_a_host_made_again_does_not_connect_the_focus_signal_twice(host_frame):  # noqa: F811
    """신호는 창 안 위젯을 처음 만들 때 한 번만 — 그 위젯만 지워진 뒤 다시 만들어도 하나, 닫으면 남는 것 없음."""
    app = QApplication.instance(); base = app.receivers(app.focusChanged)
    f = host_frame.make()
    assert app.receivers(app.focusChanged) == base + 1
    gone = f.window_host; sip.delete(gone)
    again = f._ensure_host()
    assert again is not gone and again is f.window_host and app.receivers(app.focusChanged) == base + 1
    f.close(immediate=True)
    assert app.receivers(app.focusChanged) == base


# 플레이어의 force_focus와 창 안 틀 (설계 §4.2·§7.11.5) — force_focus는 플레이어 창이 다시 활성이 된 100ms 뒤(changeEvent)·창 상태가 바뀐 뒤 등에
# 포커스를 플레이어 창 자신으로 가져감. 따로 된 틀 창은 '이 앱의 다른 창이 활성' 검사가 지키는데 창 안 틀은 플레이어 창과 한 창 — 틀이 키
# 포커스를 가진 동안은 가져가지 않음(가져가면 Enter·Ctrl+S·도구 키가 플레이어로 가고 깨우기도 꺼짐).

def test_force_focus_leaves_the_frame_that_holds_key_focus(active_host_player, monkeypatch, qapp):
    f = active_host_player._screenshot_frame; host = host_with_focus(active_host_player)
    calls = _record_focus_calls(active_host_player, monkeypatch)   # tests/test_force_focus.py의 도우미 — setFocus·activateWindow 호출 기록(진짜로도 부름)
    active_host_player.force_focus(); qapp.processEvents()
    assert calls == [] and QApplication.focusWidget() is host and f._awake
    f.set_tool("pencil"); marks = len(f.marks)
    stroke(f, centre(f))
    assert len(f.marks) == marks + 1                                 # 깨운 채 — 다음 획은 바로 그림


def test_force_focus_timer_after_reactivation_leaves_the_frame(active_host_player, monkeypatch, qapp):
    """진짜 흐름: 이 앱의 다른 창이 활성 → 틀을 다시 활성화(플레이어 창이 활성이 됨 — changeEvent가 100ms 뒤 force_focus를 예약) → 그 타이머가
    돈 뒤에도 키 포커스는 틀에, 깨운 채."""
    f = active_host_player._screenshot_frame; host = host_with_focus(active_host_player)
    ran = []; real = active_host_player.force_focus
    monkeypatch.setattr(active_host_player, "force_focus", lambda: ran.append(QApplication.focusWidget()) or real())
    other = QWidget(); other.show()
    try:
        QApplication.setActiveWindow(other); qapp.processEvents()
        assert QApplication.activeWindow() is other and not f._awake                 # 전제: 플레이어 창이 활성이 아님 (창 수준 신호가 깨우기를 끔)
        f.activate(); qapp.processEvents()
        assert QApplication.focusWidget() is host and f._awake
        assert wait_until(lambda: ran != [])                                          # 전제: 예약된 force_focus가 정말 돎
        qapp.processEvents()
        assert ran == [host] and QApplication.focusWidget() is host and f._awake
    finally:
        other.close(); other.deleteLater()


def test_force_focus_still_takes_focus_from_another_player_widget_while_a_frame_is_open(active_host_player, monkeypatch, qapp):
    f = active_host_player._screenshot_frame; host_with_focus(active_host_player)
    active_host_player.sidebar.setFocus(); qapp.processEvents()
    assert QApplication.focusWidget() is active_host_player.sidebar and f.in_window and f.is_open      # 전제: 틀은 창 안에 열린 채, 포커스는 다른 칸
    calls = _record_focus_calls(active_host_player, monkeypatch)
    active_host_player.force_focus(); qapp.processEvents()
    assert calls == ["setFocus", "activateWindow"] and QApplication.focusWidget() is active_host_player


def test_force_focus_works_as_before_once_the_frame_is_closed(active_host_player, monkeypatch, qapp):
    f = active_host_player._screenshot_frame; host_with_focus(active_host_player)
    f.request_cancel(); qapp.processEvents()
    assert active_host_player._screenshot_frame is None             # 전제: 취소 — 플레이어가 틀을 닫음
    calls = _record_focus_calls(active_host_player, monkeypatch)
    active_host_player.force_focus(); qapp.processEvents()
    assert calls == ["setFocus", "activateWindow"] and QApplication.focusWidget() is active_host_player


def test_a_deleted_frame_does_not_hold_key_focus(active_host_player, monkeypatch, qapp):
    """플레이어가 쥔 틀의 C++ 객체가 이미 지워졌으면(플레이어 창의 자식 — 창을 지우는 중 등) 틀이 없는 것과 같음: 창 안 위젯(플레이어 창의
    자식이라 남음)에 포커스가 있어도 거짓, force_focus는 예전처럼 포커스를 가져감."""
    f = active_host_player._screenshot_frame; host = host_with_focus(active_host_player)
    assert active_host_player.screenshot_holds_key_focus()          # 전제
    sip.delete(f)
    assert active_host_player._screenshot_frame is f and not sip.isdeleted(host) and QApplication.focusWidget() is host
    assert active_host_player.screenshot_holds_key_focus() is False
    calls = _record_focus_calls(active_host_player, monkeypatch)
    active_host_player.force_focus(); qapp.processEvents()
    assert calls == ["setFocus", "activateWindow"]
    active_host_player._screenshot_frame = None                     # 지운 틀을 닫는 길로 보내지 않음 (준비물의 뒷정리)


def test_force_focus_is_unchanged_for_the_separate_frame_window(host_player, monkeypatch, qapp):
    """탈출구(따로 된 틀 창): 예전처럼 '이 앱의 다른 창이 활성' 검사로 돌아감 — 새 물음(holds_key_focus)은 거짓."""
    monkeypatch.setenv("YESONCHECK_SHOT_HOST", "overlay")
    QApplication.setActiveWindow(host_player); QTest.qWait(250)
    host_player.start_screenshot(); f = host_player._screenshot_frame
    overlay = overlay_with_focus(host_player)
    assert f.window_host is None and QApplication.activeWindow() is overlay and f._awake and not f.holds_key_focus()   # 전제
    calls = _record_focus_calls(host_player, monkeypatch)
    host_player.force_focus(); qapp.processEvents()
    assert calls == [] and QApplication.focusWidget() is overlay and f._awake


def test_holds_key_focus_is_for_an_open_frame_in_the_window_with_focus_on_its_own_widgets(host_frame, qapp):  # noqa: F811
    """force_focus가 묻는 것(틀만으로 봄): 열려 있고(끝나지 않음) 창 안이고 키 포커스가 틀의 것(창 안 위젯·도구 줄·잠깐 글과 그 자식)일 때만 참."""
    f = host_frame.make(); f.set_tool("move"); host, bar = f.window_host, f._toolbar
    other = QWidget(host_frame.window); other.show()
    f.activate(); qapp.processEvents()
    assert QApplication.focusWidget() is host and f.holds_key_focus()
    bar.setFocus(); qapp.processEvents()
    assert QApplication.focusWidget() is bar and f.holds_key_focus()                 # 도구 줄
    other.setFocus(); qapp.processEvents()
    assert QApplication.focusWidget() is other and not f.holds_key_focus()           # 플레이어 창의 다른 칸
    f.activate(); qapp.processEvents()
    on(host, QEvent.MouseButtonPress, (260, 225)); on(host, QEvent.MouseMove, (660, 225), Qt.LeftButton); qapp.processEvents()
    assert not f.in_window and QApplication.focusWidget() is host and not f.holds_key_focus()   # 누른 채 창 밖으로 — 따로 된 창에 그리는 틀(포커스는 놓을 때까지 창 안 위젯에)
    on(host, QEvent.MouseMove, (260, 225), Qt.LeftButton); on(host, QEvent.MouseButtonRelease, (260, 225)); qapp.processEvents()
    assert f.in_window and QApplication.focusWidget() is host and f.holds_key_focus()
    f.request_cancel()                                              # 취소 — 닫는 것은 부른 쪽 (포커스는 아직 창 안 위젯에)
    assert QApplication.focusWidget() is host and not f.holds_key_focus()


def test_activate_keeps_the_frame_awake_when_activation_gives_focus_elsewhere_first(active_host_player, monkeypatch, qapp):
    """activate()가 플레이어 창을 활성으로 만드는 그 자리에서(큐에 넣지 않고) 창이 포커스를 다른 칸에 먼저 주는 플랫폼에서도 깨운 채 —
    그 옮김은 위젯 수준 신호가 깨우기를 끄는 길(_on_focus_widget)이라, 포커스를 틀에 준 뒤 다시 켬. 시험은 플레이어 창의 activateWindow를
    그 자리에서 활성 + 다른 칸에 포커스를 주는 것으로 바꿔 그 차례를 만듦."""
    f = active_host_player._screenshot_frame; host = host_with_focus(active_host_player)
    other = QWidget(); other.show()
    try:
        QApplication.setActiveWindow(other); qapp.processEvents()
        assert not active_host_player.isActiveWindow() and not f._awake                # 전제: activate가 창을 활성으로 만드는 갈래
        stolen = []

        def activate_at_once():
            QApplication.setActiveWindow(active_host_player); active_host_player.sidebar.setFocus()
            stolen.append((QApplication.focusWidget(), f._awake))

        monkeypatch.setattr(active_host_player, "activateWindow", activate_at_once)
        f.activate()
        assert stolen == [(active_host_player.sidebar, False)]                         # 전제: 그 자리에서 포커스가 다른 칸으로 가 깨우기가 꺼졌음
        assert QApplication.focusWidget() is host and f._awake
    finally:
        other.close(); other.deleteLater()


# 찍기와 닫기 (설계 §7.11.6) ---------------------------------------------------------------------------------
# 찍기(화면 찍기 — Windows는 틀을 숨기고 CAPTURE_DELAY_MS 뒤 찍음): 틀 창을 숨겨도 플레이어 창의 자식(창 안 위젯·도구 줄·잠깐 글)은 함께 숨지 않음 —
# 포커스를 플레이어 창으로 옮기고 숨긴 뒤 그 자리를 바로 다시 그림(WindowHost.hide_with(…, repaint=True)). 닫기: 그 자식들은 틀 창과 함께 지워지지
# 않으므로 틀이 틀 창과 같은 길로(바로 sip.delete·미루면 deleteLater) 지움.

def test_copy_hides_the_host_toolbar_and_note_and_focuses_the_player(active_host_player):
    p = active_host_player; f = p._screenshot_frame; host, bar = f.window_host, f._toolbar
    seen, order = [], []
    inner = fake_grab(order, p)
    p._screenshot_grab = lambda spec, rect: (seen.append((host.isVisible(), bar.isVisible(), bar.note_label.isVisible(),
                                                          QApplication.focusWidget() is p)), inner(spec, rect))[1]
    send_key(host_with_focus(p), Qt.Key_Return)
    assert wait_until(lambda: p._screenshot_pending is None and not f.is_busy)
    assert seen == [(False, False, False, True)]


def test_hidden_host_leaves_no_border_in_an_immediate_grab(host_player, qapp):
    rect = sr.default_rect(host_player._screenshot_video_area(), player_screenshot.screen_specs())[1]
    screen = QGuiApplication.primaryScreen()
    before = as_array(screen.grabWindow(0, *rect).toImage())
    host_player.start_screenshot(); qapp.processEvents()
    f = host_player._screenshot_frame
    assert f.in_window
    assert (as_array(screen.grabWindow(0, *rect).toImage()) != before).any()     # 전제: 이 찍기에 틀이 보임(화면 없는 화면의 찍기는 플레이어 창이 그린 그림을 읽음) — 안 보이면 아래가 헛통과
    f.hide_overlays()                                                 # 이벤트를 돌리지 않고 곧바로 찍음
    after = as_array(screen.grabWindow(0, *rect).toImage())
    assert (after == before).all()


def test_drag_source_stays_alive_while_hidden(active_host_player):
    p = active_host_player; f = p._screenshot_frame; source = f.drag_source(); state = []
    p._screenshot_grab = fake_grab([], p)
    p._screenshot_button_down = lambda: True
    p._screenshot_exec_drag = lambda drag: (state.append((sip.isdeleted(source), source.isVisible(), f.window_host.isVisible())),
                                            Qt.IgnoreAction)[1]
    QTest.mousePress(source, Qt.LeftButton)                          # drag_source() = 도구 줄의 끌기 단추 — drag_and_wait와 같은 누름
    assert wait_until(lambda: settled(p, f)) and state == [(False, False, False)]


def test_drag_capture_hides_the_host_and_focuses_the_player(active_host_player):
    """복사 길 시험(test_copy_hides_the_host_toolbar_and_note_and_focuses_the_player)의 끌기 짝: 끌기 목적으로 찍을 때도(Windows — 찍기 전에
    hide_overlays) 창 안 위젯·도구 줄이 숨으며 키 포커스가 플레이어 창으로 옮겨진 뒤 찍음 — 숨은 위젯에 포커스가 남지 않게."""
    p = active_host_player; f = p._screenshot_frame; host, bar = f.window_host, f._toolbar
    seen = []
    inner = fake_grab([], p)
    p._screenshot_grab = lambda spec, rect: (seen.append((host.isVisible(), bar.isVisible(), QApplication.focusWidget() is p)),
                                             inner(spec, rect))[1]
    p._screenshot_button_down = lambda: True
    p._screenshot_exec_drag = lambda drag: Qt.IgnoreAction
    assert QApplication.focusWidget() is host                          # 전제: 누르기 전 키 포커스는 창 안 위젯에
    QTest.mousePress(f.drag_source(), Qt.LeftButton)
    assert wait_until(lambda: settled(p, f)) and seen == [(False, False, True)]


def test_show_again_restores_the_window_holder_and_focus(active_host_player, capsys):
    p = active_host_player; f = p._screenshot_frame; f.app_state = lambda: Qt.ApplicationActive
    p._screenshot_grab = fake_grab([], p)
    send_key(host_with_focus(p), Qt.Key_Return)
    assert wait_until(lambda: not f.is_busy)
    assert f.in_window and f.window_host.isVisible() and f._toolbar.isVisible()
    assert p.focusWidget() is f.window_host and f._awake              # 포커스는 플레이어 창이 기억하는 칸으로 봄 — 화면 없는 화면은 다시 보인 따로 된 틀 창을 다음 차례에 활성으로 만들어(머리말의 함정 둘) 앱의 포커스 위젯은 None
    p._screenshot_follow_timer.stop()                                 # 틱을 멈춤 — 돌게 두면 틱의 확인(check_holder)이 대신 그릇을 바꿔 아래가 '다시 보일 때 고름'을 가르지 못함(틱과의 경주)
    real = f.host_materials                                            # 찍는 동안 바뀐 것은 다시 보일 때 고름
    f.host_materials = lambda: real()._replace(video=(0, 0, 1, 1))
    send_key(f.window_host, Qt.Key_Return)
    assert wait_until(lambda: not f.is_busy)
    assert not f.in_window and lines(capsys)[-1].endswith("— 영상 밖)")


def test_esc_close_leaves_no_host_or_toolbar_children(active_host_player, qapp):
    p = active_host_player
    send_key(host_with_focus(p), Qt.Key_Escape)
    QApplication.sendPostedEvents(None, QEvent.DeferredDelete); qapp.processEvents()
    assert p._screenshot_frame is None
    assert p.findChildren(screenshot_window_host.WindowHost) == [] and p.findChildren(screenshot_toolbar.MarkToolbar) == []


def test_closing_the_player_with_the_frame_in_window(active_host_player, dialogs):     # Review Focus 3
    f = active_host_player._screenshot_frame; host, bar, note = f.window_host, f._toolbar, f._toolbar.note_label
    active_host_player.close()
    assert sip.isdeleted(host) and sip.isdeleted(bar) and sip.isdeleted(note)
    assert dialogs.criticals == [] and dialogs.messages == []


# 계획의 여섯 밖 — 과제의 요구 중 위 여섯이 물지 않는 것 (구현 전 제품 코드에서 실패를 봄)

def test_a_note_showing_at_capture_is_hidden_too(active_host_player):
    """찍을 때 떠 있던 잠깐 글(앞 복사의 '복사됨' 등 — 창 안에서는 플레이어 창의 자식이라 도구 줄을 숨겨도 함께 숨지 않음)도 찍는 동안 숨음.
    위의 복사 시험은 글이 떠 있지 않을 때라 그 칸을 가르지 못함."""
    p = active_host_player; f = p._screenshot_frame; note = f._toolbar.note_label; seen = []
    inner = fake_grab([], p)
    p._screenshot_grab = lambda spec, rect: (seen.append(note.isVisible()), inner(spec, rect))[1]
    f.show_note("앞 복사의 글", 60_000)
    assert note.isVisible() and note.parent() is p                   # 전제
    send_key(host_with_focus(p), Qt.Key_Return)
    assert wait_until(lambda: p._screenshot_pending is None and not f.is_busy)
    assert seen == [False] and note.isVisible()                      # 찍는 동안 숨고, 다시 보일 때는 복사됨 글로 떠 있음


@pytest.mark.parametrize("immediate", [False, True])
@pytest.mark.parametrize("state", ["hidden", "out", "out_and_back"])
def test_close_leaves_nothing_of_the_frame_in_the_player(host_player, state, immediate):
    """닫은 뒤 플레이어 창의 자식으로 남는 틀의 것이 없음 — 닫을 때 숨어 있었어도(비움), 따로 된 창으로 바뀌어 있었어도(창 안 위젯은 숨긴 채 남고
    도구 줄·잠깐 글은 틀 창의 자식), 따로 된 창에 갔다가 돌아왔어도(도구 줄·잠깐 글이 다시 플레이어 창의 자식). 바로 지우는 길도 미루는 길도."""
    host_player.start_screenshot(); f = host_player._screenshot_frame; real = f.host_materials
    if state == "hidden":
        f.go_away("error")
    else:
        f.host_materials = lambda: real()._replace(video=(0, 0, 1, 1)); f.check_holder()
        assert not f.in_window and f._toolbar.parent() is not host_player                          # 전제: 따로 된 창으로 — 도구 줄도 그 창으로
        if state == "out_and_back":
            f.host_materials = real; f.check_holder()
    host, bar, note = f.window_host, f._toolbar, f._toolbar.note_label
    assert f.in_window == (state != "out") and (bar.parent() is host_player) == (state != "out")   # 전제
    assert host.isVisible() == (state == "out_and_back") and note.parent() is bar.parent()         # 전제
    host_player._screenshot_close(immediate=immediate)
    if not immediate:
        QApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert sip.isdeleted(host) and sip.isdeleted(bar) and sip.isdeleted(note) and f.window_host is None
    assert host_player.findChildren(screenshot_window_host.WindowHost) == [] and host_player.findChildren(screenshot_toolbar.MarkToolbar) == []


def test_window_close_during_drag_keeps_the_in_window_widgets_alive_until_exec_returns(active_host_player, dialogs):
    """결정 E의 창 안 쪽(test_screenshot_drag의 test_window_close_during_drag_keeps_the_drag_source_alive_until_exec_returns와 한 벌 — 그쪽은 따로
    된 틀 창): 끄는 중(끌기 루프 안)에 창이 닫히면 틀은 숨고 끊기만(shut) — 끌기의 출발 위젯(도구 줄의 끌기 단추: 창 안에서는 플레이어 창의
    자식)·QDrag·도구 줄·잠깐 글·창 안 위젯은 그 루프가 도는 동안 지워지지 않고, 끌기가 돌아온 뒤(바깥 루프) 지워짐.
    대역 exec는 진짜 QEventLoop를 돌림 — QTest.qWait는 DeferredDelete를 따로 비워 진짜 끌기 루프를 흉내 내지 못함."""
    p = active_host_player; f = p._screenshot_frame; host, bar, note = f.window_host, f._toolbar, f._toolbar.note_label; seen = {}
    p._screenshot_grab = fake_grab([], p)
    p._screenshot_button_down = lambda: True

    def exec_drag(drag):
        source, loop = drag.source(), QEventLoop()

        def probe():
            try:
                seen["alive"] = not any(sip.isdeleted(w) for w in (source, drag, host, bar, note))
                seen["frame"] = p._screenshot_frame
            finally:
                loop.quit()         # 여기서 예외가 나도 이 루프는 끝남(안 끝나면 실패가 아니라 멈춤) — 예외는 삼키지 않음: 그대로 나가 기록에 남고, seen이 덜 차 아래 단언이 실패

        QTimer.singleShot(0, p.close)                                # closeEvent → _screenshot_close(immediate=True) — 끌기 루프가 돌림
        QTimer.singleShot(50, probe)
        loop.exec_()
        return Qt.IgnoreAction

    p._screenshot_exec_drag = exec_drag
    QTest.mousePress(f.drag_source(), Qt.LeftButton)
    assert wait_until(lambda: "frame" in seen and p._screenshot_drag_frame is None)
    assert seen == {"alive": True, "frame": None} and not f.is_open     # 끄는 동안 살아 있음 — 그래도 닫힘(잊힘; 숨김은 끌기용 찍기가 이미 해 둬 여기서 가를 수 없음)
    assert wait_until(lambda: sip.isdeleted(host) and sip.isdeleted(bar) and sip.isdeleted(note))    # 끌기가 돌아온 뒤(바깥 루프) 지워짐
    assert dialogs.criticals == []


# '앱이 활성인가'는 OS 앞 창의 프로세스로 (설계 §7.12 '놓은 뒤 앞 창') -------------------------------------------------
# 틀을 다른 앱에 끌어 놓으면 그 앱이 앞 창이 되는데, 끌기가 돌아온 순간 Qt의 applicationState()는 아직 Active(Windows 러너 실측 — 약 0.1초 뒤에야
# Inactive). 그 값으로 show_again이 틀을 활성화하면 이 앱이 앞 창을 되찾음 → 창 안 틀 길(Windows의 진짜 화면)에서는 플레이어가 틀의 app_state를
# OS 앞 창의 프로세스로 판단하는 것(player_screenshot._windows_app_state → windows_foreground.foreground_is_ours)으로 바꿔 끼움. 여기서는 그 물음을
# 가짜로 바꿔 배선만 봄. 활성화는 사용자가 보는 것으로 관찰: 플레이어 창의 activateWindow·창 안 위젯의 setFocus 호출(진짜로도 부름)과 깨우기,
# 키 포커스가 가 있는 곳(test_screenshot_host_frame의 활성화 시험과 같은 관찰).

def test_windows_frame_judges_activity_by_the_os_foreground_window(host_player, monkeypatch):
    ours = [False]
    monkeypatch.setattr(windows_foreground, "foreground_is_ours", lambda: ours[0])
    host_player.start_screenshot(); f = host_player._screenshot_frame
    assert f.in_window and f.app_state() == Qt.ApplicationInactive
    ours[0] = True
    assert f.app_state() == Qt.ApplicationActive                     # 같은 틀 — 부를 때마다 OS에 물음(값을 쥐지 않음)


@pytest.fixture
def another_window():
    """다른 앱의 창 대역 — 화면 없는 시험에는 다른 앱이 없어 이 프로세스의 다른 최상위 창으로(보이고 활성으로 만드는 것은 drop_on). 그 창이
    활성이어도 Qt가 보기에는 이 앱이 활성(applicationState Active) — 끌기가 돌아온 순간의 Windows와 같은 어긋남이고, OS 앞 창이 누구 것인지는
    가짜 foreground_is_ours가 답함."""
    other = QWidget()
    yield other
    other.close(); other.deleteLater()


def drop_on(player, other, monkeypatch, ours: bool) -> SimpleNamespace:
    """열린 틀을 끌어 other 위에 놓음: 끌기를 청하고(끌기 단추를 누른 것) 끄는 동안 other가 활성이 된 뒤 끌기가 돌아와 틀이 다시 보일 때까지 기다림.
    진짜 끌기 루프 대신 대역(_screenshot_exec_drag — test_screenshot_drag와 같은 방법; 진짜 루프처럼 그 안에서 Qt 이벤트가 돎), 화면 찍기도 대역.
    OS 앞 창이 이 프로세스의 것인지는 ours(가짜 windows_foreground.foreground_is_ours — 물은 순간의 Qt 앱 상태를 asked에 적음).
    돌려주는 것: asked · dropped(끌기가 돌아오기 직전의 (플레이어 창이 활성인가, 틀이 깨어 있는가)) · player_calls·host_calls(놓은 뒤 — 끌기가
    돌아오기 직전부터 — 플레이어 창·창 안 위젯의 setFocus·activateWindow 호출 — tests/test_force_focus.py의 도우미: 기록하고 진짜로도 부름. 끌기를
    청할 때 틀을 숨기며 포커스를 플레이어 창으로 옮기는 setFocus(설계 §7.11.6 ① — hide_overlays)는 그 앞이라 세지 않음)."""
    frame = player._screenshot_frame
    seen = SimpleNamespace(asked=[], dropped=None)
    monkeypatch.setattr(windows_foreground, "foreground_is_ours", lambda: seen.asked.append(QGuiApplication.applicationState()) or ours)

    def exec_drag(drag):
        other.show(); QApplication.setActiveWindow(other); QApplication.processEvents()
        seen.dropped = (player.isActiveWindow(), frame._awake)
        seen.player_calls = _record_focus_calls(player, monkeypatch)
        seen.host_calls = _record_focus_calls(frame.window_host, monkeypatch)
        return Qt.CopyAction

    player._screenshot_grab = fake_grab([], player)
    player._screenshot_button_down = lambda: True
    player._screenshot_exec_drag = exec_drag
    frame.request_drag()
    assert wait_until(lambda: player._screenshot_pending is None and not frame.is_busy and player._screenshot_drag_frame is None)
    return seen


def test_show_again_does_not_take_focus_when_another_app_is_in_front(active_host_player, another_window, monkeypatch, qapp):
    f = active_host_player._screenshot_frame; host = host_with_focus(active_host_player)
    seen = drop_on(active_host_player, another_window, monkeypatch, ours=False)
    assert seen.dropped == (False, False)                            # 전제: 놓을 때 플레이어 창은 활성이 아니고 틀은 깨어 있지 않음
    assert seen.asked == [Qt.ApplicationActive]                      # 전제: 틀이 물은 그 순간 Qt는 이 앱이 활성이라고 함 — 그래도 OS 앞 창을 따름
    assert f.in_window and host.isVisible() and f._toolbar.isVisible() and not f.is_away         # 틀은 다시 보임
    assert seen.player_calls == [] and seen.host_calls == [] and not f._awake                     # 활성화·포커스 주기 없음 — 다음 누름은 틀을 깨우기만
    qapp.processEvents()
    assert QApplication.focusWidget() is not host and not active_host_player.isActiveWindow()    # 키 포커스는 틀로 오지 않고 플레이어 창도 활성이 되지 않음


def test_show_again_takes_focus_when_this_app_is_in_front(active_host_player, another_window, monkeypatch, qapp):
    f = active_host_player._screenshot_frame; host = host_with_focus(active_host_player)
    seen = drop_on(active_host_player, another_window, monkeypatch, ours=True)
    assert seen.dropped == (False, False) and seen.asked == [Qt.ApplicationActive]               # 전제는 위 시험과 같음 — 다른 것은 OS의 답뿐
    assert f.in_window and host.isVisible() and f._toolbar.isVisible() and not f.is_away
    assert seen.player_calls == ["activateWindow"] and seen.host_calls == ["setFocus"] and f._awake      # 지금처럼 활성화
    assert wait_until(lambda: QApplication.focusWidget() is host) and active_host_player.isActiveWindow()


def test_failed_foreground_question_after_a_drag_is_reported_as_showing_again(host_player, monkeypatch, dialogs):
    """끌기는 끝났는데 틀을 다시 보이다가 앞 창 물음(windows_foreground.foreground_is_ours)이 실패 — 오류 창은 그대로(트레이스백째, 틀은
    비움)이되 머리글은 '끌지 못함'이 아니라 끈 뒤 다시 보이기가 실패했다고."""
    host_player.start_screenshot(); f = host_player._screenshot_frame
    drags = []

    def ask():
        raise RuntimeError("시험: 앞 창 물음 실패")

    monkeypatch.setattr(windows_foreground, "foreground_is_ours", ask)
    host_player._screenshot_grab = fake_grab([], host_player)
    host_player._screenshot_button_down = lambda: True
    host_player._screenshot_exec_drag = lambda drag: drags.append(drag) or Qt.CopyAction
    f.request_drag()
    assert wait_until(lambda: host_player._screenshot_pending is None and not f.is_busy and host_player._screenshot_drag_frame is None)
    assert len(drags) == 1 and len(dialogs.criticals) == 1
    text = dialogs.criticals[0]
    assert "Traceback" in text and "시험: 앞 창 물음 실패" in text
    assert "끌지 못했습니다" not in text and "스크린샷은 끌었지만 틀을 다시 보이다가 오류가 났습니다" in text
    assert host_player._screenshot_frame is f and f.is_away and f.away_reason == "error"


def test_overlay_holder_uses_the_same_judgement(host_player, monkeypatch):
    monkeypatch.setenv("YESONCHECK_SHOT_HOST", "overlay")
    monkeypatch.setattr(windows_foreground, "foreground_is_ours", lambda: False)
    host_player.start_screenshot(); f = host_player._screenshot_frame
    assert f.window_host is None and f.app_state is player_screenshot._windows_app_state         # 탈출구(따로 된 틀 창)도 같은 판단
    assert f.app_state() == Qt.ApplicationInactive


def test_without_the_window_path_the_frame_keeps_the_qt_state(player, tmp_path, monkeypatch):    # noqa: F811 — Mac(그리고 offscreen 기본) 길
    asked = []

    def must_not_ask():
        asked.append("foreground_is_ours")
        raise AssertionError("창 안 틀 길이 꺼져 있는데 OS 앞 창을 물음")

    monkeypatch.setattr(windows_foreground, "foreground_is_ours", must_not_ask)
    open_video(player, tmp_path); player.start_screenshot(); f = player._screenshot_frame
    assert f.host_materials is None and f.app_state == QGuiApplication.applicationState          # 틀의 기본값 그대로 (PyQt는 이 함수 객체를 읽을 때마다 새로 줌 — is가 아니라 ==)
    player._screenshot_grab = fake_grab([], player)
    copy_and_wait(player)                                            # 복사 뒤 틀을 다시 보이는 길(show_again)까지 — 거기서도 묻지 않음
    assert asked == [] and player._screenshot_frame is f and not f.is_away


# 창 크기 이벤트와 그릇 (끝 고침 F-1 — Windows 러너 실측에서 나온 결함) ---------------------------------------------
# 창을 줄이면 영상 뷰포트의 Resize가 플레이어 창의 Resize 필터보다 먼저 온다(레이아웃이 자식부터 놓음). 그 필터(_ScreenshotWindowWatch)는 뷰 자신의
# resizeEvent(그림을 창에 맞춤 — fitInView)보다 먼저 돌아, 그 순간은 '창 안쪽은 새 크기·그림과 틀 자리는 옛것'. 그때 그릇을 고르면 옛 틀 자리가 새 창
# 안쪽을 벗어나 따로 된 창으로 갔다가(창 밖으로 나감) 곧이어 플레이어 창의 Resize에서 돌아옴 — 러너에서는 두 기록 줄이 번갈아(7·8줄) 그사이 틀이
# 안 보이는 화면, 이 Mac의 offscreen 재현에서는 걸음마다 한 쌍.
# 창 안 길은 뷰포트 Resize에서 따라가기 확인을 하지 않음(player_screenshot._screenshot_window_event). 아래는 틱 타이머를 멈추고 이벤트 길만 봄.

@pytest.fixture
def switches(monkeypatch):
    """그릇 갈아타기 기록 — ScreenshotFrame._switch_holder를 감싸 부른 차례대로 (to_window, reason)을 적고 진짜로도 부름(처음 고르기도 적힘)."""
    seen = []
    real = screenshot_frame.ScreenshotFrame._switch_holder
    monkeypatch.setattr(screenshot_frame.ScreenshotFrame, "_switch_holder",
                        lambda self, to_window, reason: seen.append((to_window, reason)) or real(self, to_window, reason))
    return seen


def test_shrinking_the_player_in_small_steps_never_leaves_the_window_holder(host_player, switches, qapp, capsys):
    p = host_player
    p.resize(760, 560); qapp.processEvents()
    p.start_screenshot(); qapp.processEvents(); f = p._screenshot_frame
    p._screenshot_follow_timer.stop()                                 # 틱이 가리지 않게 — 이벤트 길만
    start = f.rect
    assert f.in_window and switches == [(True, None)] and (p.width(), p.height()) == (760, 560)     # 전제: 창 안에서 시작
    del switches[:]
    for k in range(1, 23):
        size = (760 - 4 * k, 560 - 3 * k)
        p.resize(*size); qapp.processEvents()
        assert (p.width(), p.height()) == size, k                     # 전제: 창 크기가 정말 바뀜
        assert switches == [] and f.in_window, (k, switches)
        assert sr.contains(p._screenshot_host_materials().client, f.rect), (k, f.rect)
    assert f.rect != start and not p._screenshot_follow_timer.isActive()      # 틀은 줄어든 그림을 따라갔고, 틱은 멈춘 채(이벤트만으로)
    assert [line for line in lines(capsys) if "따로 된 창에 그림" in line] == []


def test_restoring_from_maximized_keeps_the_frame_in_window_and_focused(host_player, switches, qapp):
    p = host_player
    p.resize(560, 420); qapp.processEvents()
    p.showMaximized(); qapp.processEvents()
    assert p.isMaximized() and (p.width(), p.height()) != (560, 420)                                # 전제: 최대화됨
    QApplication.setActiveWindow(p); QTest.qWait(250)                 # 아래 넉 줄은 active_host_player와 같은 차례 (최대화한 뒤에 S를 눌러야 해서 여기서)
    p.start_screenshot(); qapp.processEvents(); f = p._screenshot_frame
    f.activate(); qapp.processEvents()
    host = host_with_focus(p)
    QTest.qWait(150); qapp.processEvents()
    p._screenshot_follow_timer.stop()                                 # 틱이 가리지 않게 — 이벤트 길만
    before = f.rect
    assert f.in_window and QApplication.focusWidget() is host and f.holds_key_focus()               # 전제: 창 안에서 시작, 키 포커스는 창 안 위젯에
    del switches[:]
    p.showNormal(); qapp.processEvents()
    assert not p.isMaximized() and (p.width(), p.height()) == (560, 420)                            # 전제: 복원되어 창이 줄어듦
    assert switches == [] and f.in_window
    assert f.rect != before and sr.contains(p._screenshot_host_materials().client, f.rect)          # 틀이 새 그림을 따라가 창 안쪽 안
    QTest.qWait(150); qapp.processEvents()                            # 창 상태가 바뀐 100ms 뒤의 force_focus 타이머까지 보냄
    assert switches == [] and f.window_host is host
    assert QApplication.focusWidget() is f.window_host and f.holds_key_focus()


def test_viewport_resize_does_not_run_the_follow_check_on_the_window_path(host_player, monkeypatch):
    """창 안 길: 뷰포트 Resize(필터가 뷰의 맞춤보다 먼저 돎)에서는 따라가기 확인을 하지 않음 — 플레이어 창의 WINDOW_EVENTS는 종류마다 한 번 + settle을
    다시 셈. Mac 길(재료 없음)은 뷰포트 Resize에서도 바로 확인: test_screenshot_player의
    test_window_and_viewport_events_call_the_follow_check_and_window_events_restart_settle."""
    player = host_player
    player.start_screenshot(); f = player._screenshot_frame
    assert f.host_materials is not None and f.in_window              # 전제: 창 안 길
    checks = []
    monkeypatch.setattr(player, "_screenshot_follow_check", lambda: checks.append("check"))
    watch, settle = player._screenshot_watch, player._screenshot_settle_timer
    viewport = player.videoWidget.viewport()
    settle.stop()
    assert watch.eventFilter(viewport, QEvent(QEvent.Resize)) is False          # 이벤트는 늘 그대로 보냄
    assert checks == [] and not settle.isActive()
    for kind in player_screenshot.WINDOW_EVENTS:
        settle.stop(); before = len(checks)
        assert watch.eventFilter(player, QEvent(kind)) is False
        assert len(checks) == before + 1 and settle.isActive(), kind
    assert checks == ["check"] * 3 and player_screenshot.WINDOW_EVENTS == (QEvent.Move, QEvent.Resize, QEvent.WindowStateChange)


def test_a_frame_that_really_leaves_the_window_still_goes_to_the_separate_window_on_a_window_resize(host_player, switches, qapp, capsys):
    """진짜로 창 밖에 나가는 경우는 그대로(위 고침이 삼키지 않음): 창에 맞추지 않은(확대해 뷰포트를 덮는) 그림은 창을 줄여도 다시 맞추지 않아 틀이 줄어든
    창 안쪽을 벗어남 — 플레이어 창의 Resize(이벤트 길 — 틱은 멈춤)에서 따로 된 창으로 한 번. 규칙 자체는 test_screenshot_host_frame의
    test_check_holder_switches_before_fitting_when_the_frame_left_the_window(check_holder를 직접 부름)가 고정."""
    p = host_player
    p.resize(760, 560); qapp.processEvents()
    for _ in range(12):
        p.videoWidget.zoom_in(QPoint(0, 0))                           # 창에 맞춤을 끔 — 그림이 뷰포트보다 큼 (자리는 커서가 아니라 뷰의 왼쪽 위 기준)
    qapp.processEvents()
    p.start_screenshot(); qapp.processEvents(); f = p._screenshot_frame
    p._screenshot_follow_timer.stop()                                 # 틱이 가리지 않게 — 이벤트 길만
    assert not p.videoWidget.is_fit_to_window and f.in_window and switches == [(True, None)]        # 전제: 맞춤 꺼짐, 창 안에서 시작
    del switches[:]
    p.resize(700, 500); qapp.processEvents()
    materials = p._screenshot_host_materials()
    assert (p.width(), p.height()) == (700, 500) and not sr.contains(materials.client, f.rect)      # 전제: 창이 줄어 틀이 창 안쪽을 벗어남
    assert sr.host_reason(f.rect, f.spec, f.following, materials, "auto") == sr.HOST_OUT_OF_WINDOW  # 전제: 사유는 '창 밖으로 나감'
    assert switches == [(False, sr.HOST_OUT_OF_WINDOW)] and not f.in_window
    assert lines(capsys)[-1] == "[스크린샷] 틀을 따로 된 창에 그림 (화면 1 — 창 밖으로 나감)"


# 창 안 틀에서 시작한 Windows 셸 끌기 (끝 고침 F-2 — 최종 리뷰 I-1) ---------------------------------------------------
# Windows의 기본 길: 영상 위의 틀 = 창 안 → 끌기 단추(도구 줄 — 창 안에서는 플레이어 창의 자식) → screenshot_drag.run_drag의 win32 갈래 → 셸 끌기가
# 돌아오면 _tell_qt_the_button_is_up이 왼쪽 단추 놓음을 '끌기 단추가 든 창' = 플레이어 메인 창의 핸들에 보냄. 따로 된 틀 창의 같은 길은
# test_screenshot_drag의 test_windows_shell_drag_through_the_player가 보고, 위의 drop_on 시험들은 _screenshot_exec_drag를 통째로 대역으로 바꿔
# run_drag를 거치지 않음 — 여기서는 셸 함수만 대역이고 나머지(플레이어·틀·창 안 위젯·run_drag)는 진짜.

class ReleaseReceivers(QObject):
    """앱 전체 이벤트 필터 — 마우스 놓음을 건네받은 위젯을 차례대로 적음(받지 않아 부모로 넘어가면 넘겨받은 위젯마다 한 번). 창 핸들(QWindow)이
    받은 것은 위젯이 아니라 세지 않음 — 그쪽은 test_screenshot_drag의 ReleaseLog."""

    def __init__(self):
        super().__init__()
        self.seen = []

    def eventFilter(self, watched, event):
        if event.type() == QEvent.MouseButtonRelease and isinstance(watched, QWidget):
            self.seen.append(watched)
        return False


@pytest.fixture
def release_receivers(qapp):
    receivers = ReleaseReceivers()
    qapp.installEventFilter(receivers)
    yield receivers
    qapp.removeEventFilter(receivers)


def test_windows_shell_drag_from_the_in_window_frame_goes_through_the_player_window(active_host_player, release_receivers, monkeypatch,
                                                                                    dialogs, capsys):
    """창 안 틀의 끌기 단추 → 찍기 → run_drag의 win32 갈래. 찍으려고 틀을 숨길 때 키 포커스는 플레이어 창으로 옮겨져 있고(창 안 위젯·도구 줄에
    남지 않음 — WindowHost.hide_with), 셸 끌기가 돌아오면 놓음이 플레이어 메인 창의 핸들에 꼭 한 번 가서 끌기 단추가 풀림. 그 놓음은 도구 줄
    안에서 멈춤 — 포인터가 이 앱의 영상 위에 있어도(이 앱 위에 놓은 끌기) 플레이어 창·영상으로 새지 않아 프레임·재생이 그대로. 끝나면 틀은 창
    안에 다시 보임."""
    p = active_host_player; f = p._screenshot_frame; host, bar, button = f.window_host, f._toolbar, f.drag_source()
    handle, view = p.windowHandle(), p.videoWidget
    assert f.in_window and button.window() is p and bar.isAncestorOf(button)        # 전제: 끌기 단추가 든 창 = 플레이어 메인 창

    class Cursor:
        @staticmethod
        def pos():
            return view.viewport().mapToGlobal(view.viewport().rect().center())     # 놓은 곳 = 이 앱의 영상 위 — 놓음이 영상으로 샐 수 있는 자리

    monkeypatch.setattr(screenshot_drag, "QCursor", Cursor)
    log = ReleaseLog(handle)
    during = []

    def shell(path, image):
        during.append(SimpleNamespace(written=os.path.isfile(path), focus=QApplication.focusWidget(), shown=(host.isVisible(), bar.isVisible()),
                                      down=button.isDown(), releases=len(log.seen), under=p.childAt(p.mapFromGlobal(Cursor.pos()))))
        return DROP, 1

    p._screenshot_button_down = lambda: True
    p._screenshot_grab = fake_grab([], p)
    p._screenshot_exec_drag = lambda drag: screenshot_drag.run_drag(drag, platform="win32", shell_drag=shell)
    before = (current_frame(p), p.timer.isActive())
    QTest.mousePress(handle, Qt.LeftButton, Qt.NoModifier, button.mapTo(p, button.rect().center()))    # 진짜 누름처럼 창 핸들을 거쳐 — Qt가 끌기 단추를 '눌린 위젯'으로 묶음 (test_screenshot_drag의 DragWindow.press_button과 같은 까닭)
    assert button.isDown()                                           # 전제
    assert wait_until(lambda: settled(p, f))
    [seen] = during                                                  # 가짜 셸 끌기가 꼭 한 번 불림
    got = release_receivers.seen
    assert seen.written and seen.shown == (False, False) and seen.down and seen.releases == 0      # 끄는 동안: 파일은 쓰였고 틀·도구 줄은 숨었고 단추는 눌린 채 — 놓음은 아직
    assert seen.focus is p and seen.focus is not host and seen.focus is not bar and not bar.isAncestorOf(seen.focus)   # 찍으려고 숨길 때 키 포커스를 플레이어 창으로 옮김 — 창 안 위젯·도구 줄에 남지 않음
    assert seen.under is view.viewport()                             # 전제: 놓는 순간 포인터 밑은 영상 — 눌린 단추로 가지 않는 놓음이면 영상이 받을 자리
    assert len(log.seen) == 1 and log.seen[0][:2] == (Qt.LeftButton, int(Qt.NoButton))             # 놓음이 플레이어 메인 창의 핸들에 꼭 한 번 — 왼쪽, 눌린 단추 없음
    assert log.seen[0][5] == QPointF(Cursor.pos())                   # 그 자리 = 지금 포인터(영상 위)
    assert not button.isDown()                                       # 끌기 단추가 풀림
    assert got[:1] == [button] and all(w is bar or bar.isAncestorOf(w) for w in got)               # 놓음은 눌린 끌기 단추로 가서 도구 줄 안에서 멈춤
    assert p not in got and view not in got and view.viewport() not in got                         # — 플레이어 창·영상으로 새지 않음
    assert (current_frame(p), p.timer.isActive()) == before          # 프레임 번호·재생 상태 그대로
    assert p._screenshot_frame is f and f.in_window and not f.is_away and host.isVisible() and bar.isVisible()     # 끝나면 틀은 창 안에 다시 보임
    assert "[스크린샷] Windows 셸 끌기: 놓음 효과 1\n" in capsys.readouterr().out
    assert dialogs.criticals == [] and dialogs.messages == []


# 비운 창 안 틀의 잠깐 글 (끝 고침 F-3 — 최종 리뷰 M-1) ---------------------------------------------------------------
# 복사하다 이름 있는 파일을 쓰지 못하면 그림만 복사하고 틀을 비운 뒤(go_away("error")) 오류 창 — 그 뒤에도 복사의 마무리는 '복사됨' 글을 띄움
# (player_screenshot._screenshot_finish_copy → frame.show_note). 창 안에서는 잠깐 글이 플레이어 창의 자식이라, 도구 줄이 숨어 있는데 글만 보이게 하면
# 플레이어 창에 글 혼자 뜸. 따로 된 틀 창·Mac은 글의 부모인 틀 창이 숨어 있어 보이지 않음(test_screenshot_capture의
# test_write_failure_copies_image_only_and_alerts — 그쪽은 글이 살아 있는 것까지 봄).

def test_write_failure_on_the_in_window_frame_shows_no_note_alone_in_the_player(active_host_player, monkeypatch, tmp_path, dialogs):
    folder = tmp_path / "shots"
    folder.write_bytes(b"x")                                         # 캐시 폴더 자리에 파일 — 폴더를 만들 수 없음(진짜 쓰기 실패)
    monkeypatch.setattr(player_screenshot.screenshot_files, "folder", lambda platform=None: str(folder))
    p = active_host_player; f = p._screenshot_frame; host, bar, note = f.window_host, f._toolbar, f._toolbar.note_label
    p._screenshot_grab = fake_grab([], p)
    assert f.in_window and bar.parent() is p and note.parent() is p  # 전제: 도구 줄·잠깐 글이 플레이어 창의 자식
    send_key(host_with_focus(p), Qt.Key_Return)
    assert wait_until(lambda: p._screenshot_pending is None and not f.is_busy)
    assert len(dialogs.criticals) == 1 and "이름 있는 파일을 만들지 못해 그림만 복사했습니다" in dialogs.criticals[0]     # 오류 창 하나
    assert p._screenshot_frame is f and f.is_away and f.away_reason == "error"                      # 틀은 비움(S로 되살림)
    assert not host.isVisible() and not bar.isVisible()
    assert not note.isVisible()                                      # 비운 틀의 글이 플레이어 창에 혼자 보이지 않음


def test_reviving_the_emptied_frame_while_the_note_runs_shows_the_copied_note_with_the_toolbar(active_host_player, monkeypatch, tmp_path, dialogs):
    """지금 동작을 고정(끝 리뷰 뒤 미룬 것 — 글은 사실): 잠깐 글은 도구 줄이 숨은 동안에도 시간을 재므로, 쓰기 실패로 비운 창 안 틀을 그 시간
    (COPIED_NOTE_MS — 1.5초) 안에 S로 되살리면 '복사됨' 글이 도구 줄과 함께 보임(그림은 클립보드에 들어갔음). 시험이 1.5초와 다투지 않게 글
    시간만 늘림 — 규칙(타이머가 도는 동안만 함께 보임)은 그대로."""
    monkeypatch.setattr(screenshot_toolbar, "COPIED_NOTE_MS", 60000)
    folder = tmp_path / "shots"
    folder.write_bytes(b"x")                                         # 캐시 폴더 자리에 파일 — 폴더를 만들 수 없음(진짜 쓰기 실패)
    monkeypatch.setattr(player_screenshot.screenshot_files, "folder", lambda platform=None: str(folder))
    p = active_host_player; f = p._screenshot_frame; host, bar, note = f.window_host, f._toolbar, f._toolbar.note_label
    p._screenshot_grab = fake_grab([], p)
    send_key(host_with_focus(p), Qt.Key_Return)
    assert wait_until(lambda: p._screenshot_pending is None and not f.is_busy)
    assert len(dialogs.criticals) == 1 and f.is_away and not note.isVisible()     # 전제: 비운 틀 — 글은 숨어 있음
    p.start_screenshot()                                             # S — 비운 틀을 되살림
    assert p._screenshot_frame is f and not f.is_away and f.in_window and host.isVisible() and bar.isVisible()
    assert note.isVisible() and note.text().startswith("스크린샷 복사됨 (")    # 글 시간 안이라 도구 줄과 함께 보임
