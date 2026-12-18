"""스크린샷 틀의 창 안 그릇을 플레이어에 잇는 길 (Windows 창 안 틀) — 진짜 VideoPlayer + 진짜 ScreenshotFrame + 진짜 WindowHost.

플레이어가 틀을 열 때 고르기의 재료(_screenshot_host_materials)를 주고, 따라가기 확인(_screenshot_follow_check)마다 그릇을 다시 봄
(frame.check_holder). 틀이 그릇을 고르고 바꾸는 규칙 자체는 test_screenshot_host_frame·test_screenshot_rules, 위젯은 test_screenshot_window_host.

새 길은 `screenshot_window_host.uses_window_host`를 참으로 바꿔 켬(host_player) — 그대로면(offscreen·Mac) 플레이어는 재료를 주지 않음.
offscreen 함정: offscreen 화면(800×600)은 플레이어(1000×700)보다 작아 틀이 화면 안으로 잘림 — 기대값은 고정 숫자가 아니라 지금 geometry에서
계산하고, 시험마다 전제(sr.host_reason이 기대한 사유인지)를 먼저 단언함.
"""

from typing import List

import numpy as np
import pytest
from PyQt5 import sip
from PyQt5.QtCore import QEvent, QPoint, QRect, Qt
from PyQt5.QtGui import QRegion

from tests.conftest import write_test_video
from tests.test_screenshot_capture import open_video, two_screens  # noqa: F401 (two_screens: 픽스처)
from tests.test_screenshot_host_frame import _fresh_lines, lines, on  # noqa: F401 (_fresh_lines: autouse 픽스처 — lines의 기록을 시험마다 비움)
from tests.test_screenshot_inwindow import as_array
from tests.test_screenshot_player import player  # noqa: F401 (픽스처)
from tests.test_work_paths_ui import new_player  # noqa: F401 (픽스처 — player가 씀)
from yesoncheck import screenshot_frame
from yesoncheck import screenshot_rules as sr
from yesoncheck import screenshot_window_host


@pytest.fixture
def host_player(player, monkeypatch, tmp_path, qapp):  # noqa: F811
    """창 안 틀 길을 켠 플레이어 — 영상을 열고 창에 맞춘 뒤."""
    monkeypatch.setattr(screenshot_window_host, "uses_window_host", lambda: True)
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
        after = as_array(host_player.grab().toImage())
        inner = frame_local(host_player, f).adjusted(8, 8, -8, -8)
        assert [p for p in changed_points(before, after, inner) if not bar.geometry().contains(p)] == []


def test_other_controls_raising_themselves_are_covered_again_after_one_check(host_player, qapp):
    host_player.start_screenshot(); f = host_player._screenshot_frame; widgets = [f._toolbar, f._toolbar.note_label]
    host_player.overlayFrame.raise_()
    assert not f.window_host.stack_ok(widgets)
    host_player._screenshot_follow_check()
    assert f.window_host.stack_ok(widgets)


def test_opening_another_video_reevaluates_the_holder(host_player, tmp_path, qapp, dialogs):   # Review Focus 4
    host_player.start_screenshot(); f = host_player._screenshot_frame
    other = str(tmp_path / "EP101_SC002_TK1.mp4"); write_test_video(other, size=(480, 200))
    host_player.open_file("A", other); qapp.processEvents(); host_player._screenshot_follow_check()
    reason = sr.host_reason(f.rect, f.spec, f.following, host_player._screenshot_host_materials(), "auto")
    assert host_player._screenshot_frame is f and f.in_window == (reason is None)
    if f.in_window:
        assert f.window_host.geometry().getRect() == expected_geometry(host_player, f)
    assert dialogs.criticals == []


def test_picture_touching_the_window_edge_opens_in_window(player, monkeypatch, tmp_path, qapp, capsys):  # noqa: F811 — Review Focus 5
    monkeypatch.setattr(screenshot_window_host, "uses_window_host", lambda: True)
    player.move(0, 0); player.resize(700, 590)                       # 화면(offscreen) 안 · 가로가 꽉 차는 뷰포트
    open_video(player, tmp_path); player.videoWidget.fit_to_window(); qapp.processEvents()
    l, t, r, b = player._screenshot_picture_edges(); client = client_of(player); cx, cy, cw, ch = client
    gap = 2 + player.videoWidget.frameWidth()                        # 창에 맞춘 그림과 창 안쪽 끝 사이 — Qt fitInView의 여백 2 + 영상 위젯 테두리(이 Mac 1)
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
