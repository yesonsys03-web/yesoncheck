"""스크린샷 — Mac 화면 기록 권한 흐름 (임시 규칙: 앱 창 밖 영역 + 권한 없음이면 틀을 비우고(permission — 표시 그대로, S로 되살림)
안내하고 복사하지 않음).

mac_screen_access의 진짜 함수는 부르지 않음(대역). 안내 창·시스템 물음은 틀의 슬롯 밖(0ms 타이머)에서 — 조건을 기다려 봄.
"""

from types import SimpleNamespace

import pytest
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QImage
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

from tests.shot_slot_errors import slot_errors  # noqa: F401 (autouse 픽스처 — Qt 슬롯에서 빠져나간 예외를 실패로)
from tests.test_screenshot_capture import (  # noqa: F401 (픽스처)
    active_overlay, fake_grab, make_config, new_player, platform_sys, player, press_key, wait_until)
from yesoncheck import mac_screen_access, player_screenshot, screenshot_inwindow
from yesoncheck.gl_bindings import GLBindingError


@pytest.fixture
def calls():
    """preflight·grab이 불린 차례를 한 목록에."""
    return []


@pytest.fixture
def mac(monkeypatch):
    monkeypatch.setattr(player_screenshot, "sys", platform_sys("darwin"))


@pytest.fixture
def access(monkeypatch, calls):
    rec = SimpleNamespace(preflight_value=False, requests=0)

    def preflight():
        calls.append("preflight")
        return rec.preflight_value

    def request():
        calls.append("request")
        rec.requests += 1
        return False

    monkeypatch.setattr(mac_screen_access, "preflight", preflight)
    monkeypatch.setattr(mac_screen_access, "request", request)
    return rec


@pytest.fixture
def render(player, calls):
    """앱 그림 기록기 — 진짜 window_picture를 부르며 calls에 'render'를 적음; fail에 예외를 넣으면 그것을 올림."""
    rec = SimpleNamespace(fail=None)
    real = screenshot_inwindow.window_picture

    def picture(window, viewport, rect):
        calls.append("render")
        if rec.fail is not None:
            raise rec.fail
        return real(window, viewport, rect)

    player._screenshot_render = picture
    return rec


def open_frame_at(player, rect, calls):
    """rect(전역)로 틀을 열고 찍기 대역을 끼움 — 찍기는 calls에 'grab'을 적음."""
    player.start_screenshot()
    frame = player._screenshot_frame
    frame._rect = rect
    order = []
    inner = fake_grab(order, player)

    def grab(spec, r):
        calls.append("grab")
        return inner(spec, r)

    player._screenshot_grab = grab
    return frame, order


@pytest.fixture(autouse=True)
def small_window(player, qapp):
    """창을 화면(800×600)보다 작게 둬 화면 안에 창 밖 영역이 있게."""
    player.resize(400, 300)
    player.move(20, 20)
    qapp.processEvents()


def outside_rect(player):
    """앱 창(frameGeometry) 밖으로 나가는 화면 안 사각형."""
    return (500, 400, 100, 100)


def inside_rect(player):
    geo = player.frameGeometry()
    return (geo.left() + 50, geo.top() + 50, 200, 150)


def press_enter(player):
    press_key(active_overlay(player._screenshot_frame), Qt.Key_Return)


def assert_away_for_permission(player, frame):
    assert player._screenshot_frame is frame and frame.is_away and frame.away_reason == "permission"
    assert not frame.is_busy and not any(o.isVisible() for o in frame.overlays)
    assert player._screenshot_pending is None


def test_outside_window_without_permission_does_not_copy(player, mac, access, calls, dialogs):
    access.preflight_value = False
    rect = outside_rect(player)
    assert not player_screenshot.sr.contains(player.frameGeometry().getRect(), rect)
    frame, _ = open_frame_at(player, rect, calls)
    press_enter(player)
    assert wait_until(lambda: len(dialogs.boxes) == 1)
    assert "grab" not in calls and access.requests == 1
    assert "화면 기록" in dialogs.boxes[0].text
    assert "CGPreflightScreenCaptureAccess" in dialogs.boxes[0].details
    assert_away_for_permission(player, frame)


def test_permission_block_keeps_the_frame_away(player, mac, access, calls, dialogs):
    """막음 → 같은 틀이 비움(permission — 안내·시스템 물음이 틀에 가리지 않게), 표시 그대로, 안내 한 번, S → 되살림(같은 표시·자리)."""
    from tests.test_screenshot_capture import draw_a_rect
    rect = outside_rect(player)
    frame, _ = open_frame_at(player, rect, calls)
    draw_a_rect(frame)
    marks = frame.marks
    assert len(marks) == 1
    press_enter(player)
    assert wait_until(lambda: len(dialogs.boxes) == 1)
    assert_away_for_permission(player, frame)
    assert frame.marks == marks
    QTest.qWait(30)
    assert len(dialogs.boxes) == 1 and "grab" not in calls
    player.start_screenshot()                                  # S — 되살림
    assert player._screenshot_frame is frame and not frame.is_away
    assert active_overlay(frame).isVisible() and frame.marks == marks and frame.rect == rect


def test_second_block_in_same_window_does_not_ask_again(player, mac, access, calls, dialogs):
    for _ in range(2):
        open_frame_at(player, outside_rect(player), calls)      # 두 번째는 S가 비운 틀을 되살림
        press_enter(player)
        n = len(dialogs.boxes)
        assert wait_until(lambda: len(dialogs.boxes) == n + 1 and player._screenshot_frame.is_away)
        QTest.qWait(30)
    assert len(dialogs.boxes) == 2 and access.requests == 1


def settled(player):
    """찍기가 끝남 — 기다림 없음, 틀은 남고 바쁘지 않음(복사 뒤 다시 보임·오류 뒤 비움)."""
    frame = player._screenshot_frame
    return player._screenshot_pending is None and frame is not None and not frame.is_busy


def copied(player):
    return wait_until(lambda: settled(player))


def test_inside_window_is_drawn_by_the_app_without_asking(player, mac, access, calls, render, dialogs, capsys):
    """Mac 창 안은 앱이 그림 — macOS 화면 찍기(grab)도 권한 확인(preflight)도 없음 (사용자 12-16 '팝업창 뜨지 않는게 좋아')."""
    rect = inside_rect(player)
    open_frame_at(player, rect, calls)
    press_enter(player)
    assert copied(player)
    assert calls == ["render"]
    assert access.requests == 0 and dialogs.boxes == [] and dialogs.messages == []
    image = QApplication.clipboard().image()
    assert (image.width(), image.height()) == (rect[2], rect[3])
    out = capsys.readouterr().out
    assert "(앱 그림)" in out and "화면 기록 권한(Mac)" not in out


def test_outside_window_with_permission_copies(player, mac, access, calls, dialogs, capsys):
    access.preflight_value = True
    open_frame_at(player, outside_rect(player), calls)
    press_enter(player)
    assert wait_until(lambda: "grab" in calls and settled(player))
    assert access.requests == 0 and dialogs.boxes == []
    out = capsys.readouterr().out
    assert "(화면 찍기)" in out and "화면 기록 권한(Mac): 있음" in out


def test_in_window_render_failure_shows_error_and_never_grabs(player, mac, access, calls, render, dialogs):
    """앱 그림이 실패하면 오류 창 — 화면 찍기로 넘어가지 않음(물음이 다시 생기므로), 클립보드 그대로."""
    QApplication.clipboard().setImage(QImage(3, 3, QImage.Format_RGB32))
    render.fail = GLBindingError("대역 GL 오류 0x0502")
    open_frame_at(player, inside_rect(player), calls)
    press_enter(player)
    assert copied(player)
    assert wait_until(lambda: len(dialogs.criticals) == 1)
    assert "GLBindingError" in dialogs.criticals[0] and "대역 GL 오류 0x0502" in dialogs.criticals[0]
    assert calls == ["render"] and "grab" not in calls
    image = QApplication.clipboard().image()
    assert (image.width(), image.height()) == (3, 3)


def test_in_window_decision_is_taken_at_copy_time(player, mac, access, calls, render, dialogs):
    """창 안인지는 Enter를 누른 때 한 번 — 찍기 타이머 전에 창이 옮겨져도 다시 가르지 않음(권한도 묻지 않음)."""
    open_frame_at(player, inside_rect(player), calls)
    press_enter(player)
    player.move(500, 400)
    assert copied(player)
    assert calls == ["render"]


def test_windows_in_window_still_grabs(player, monkeypatch, access, calls, render, dialogs):
    monkeypatch.setattr(player_screenshot, "sys", platform_sys("win32"))
    open_frame_at(player, inside_rect(player), calls)
    press_enter(player)
    assert wait_until(lambda: "grab" in calls and settled(player))
    assert "render" not in calls


def test_unknown_permission_logs_and_copies(player, mac, access, calls, dialogs, capsys):
    access.preflight_value = None
    open_frame_at(player, outside_rect(player), calls)
    press_enter(player)
    assert wait_until(lambda: "grab" in calls and settled(player))
    assert "화면 기록 권한을 알 수 없어 그대로 찍음" in capsys.readouterr().out
    assert access.requests == 0 and dialogs.boxes == []


def test_windows_never_checks(player, monkeypatch, access, calls, dialogs):
    monkeypatch.setattr(player_screenshot, "sys", platform_sys("win32"))
    open_frame_at(player, outside_rect(player), calls)
    press_enter(player)
    assert wait_until(lambda: "grab" in calls and settled(player))
    assert "preflight" not in calls and access.requests == 0 and dialogs.boxes == []


def test_next_frame_after_a_blocked_copy_starts_at_default(player, mac, access, calls, dialogs):
    """권한으로 막힌 복사(창 밖 영역) 뒤 S는 비운 그 틀을 되살리고(자리 그대로), Esc로 닫은 뒤의 S는 기본 자리
    (2026-12-16 — 자리 기억 없음)."""
    player.start_screenshot()
    default = (player._screenshot_frame.spec.name, player._screenshot_frame.rect)
    player._screenshot_close(immediate=True)
    rect = outside_rect(player)
    frame, _ = open_frame_at(player, rect, calls)
    press_enter(player)
    assert wait_until(lambda: len(dialogs.boxes) == 1)
    assert "grab" not in calls
    player.start_screenshot()                                  # 되살림 — 같은 틀·같은 자리
    assert player._screenshot_frame is frame and frame.rect == rect
    press_key(active_overlay(frame), Qt.Key_Escape)
    assert wait_until(lambda: player._screenshot_frame is None)
    player.start_screenshot()
    assert (player._screenshot_frame.spec.name, player._screenshot_frame.rect) == default


def test_block_logs_line(player, mac, access, calls, dialogs, capsys):
    rect = outside_rect(player)
    open_frame_at(player, rect, calls)
    press_enter(player)
    assert wait_until(lambda: len(dialogs.boxes) == 1)
    x, y, w, h = rect
    assert f"[스크린샷] 화면 기록 권한이 없어 복사하지 않음 — 영역 ({x}, {y}) {w}×{h}" in capsys.readouterr().out


def test_notice_and_request_are_deferred_out_of_the_frame_slot(player, mac, access, calls, dialogs):
    """Ruling 10 (a) — 틀의 키 처리 안(동기)에서는 창도 시스템 물음도 없음, 이벤트 루프가 돈 뒤 한 번씩."""
    frame, _ = open_frame_at(player, outside_rect(player), calls)
    press_enter(player)
    assert dialogs.boxes == [] and access.requests == 0
    assert_away_for_permission(player, frame)                   # 틀은 키 처리 안에서 바로 비움 — 안내보다 먼저
    assert wait_until(lambda: len(dialogs.boxes) == 1)
    QTest.qWait(30)
    assert len(dialogs.boxes) == 1 and access.requests == 1


def test_closing_right_after_block_shows_nothing(player, mac, access, calls, dialogs):
    """Ruling 10 (b) — 막은 직후 루프가 돌기 전에 창을 닫으면 안내도 시스템 물음도 없음."""
    open_frame_at(player, outside_rect(player), calls)
    press_enter(player)
    player._screenshot_close(immediate=True)
    QTest.qWait(60)
    assert dialogs.boxes == [] and access.requests == 0


@pytest.mark.parametrize("how", ["hidden", "closing_for_update"])
def test_no_system_request_when_window_went_away_during_notice(player, mac, access, calls, dialogs, monkeypatch, how):
    """F15 — 안내 창이 떠 있는 동안 창이 닫히는 중이거나 숨으면 시스템 권한 물음을 띄우지 않음, 물었다고 적지도 않음."""
    real_notice = player_screenshot.error_window.show_notice

    def notice(text, details):
        real_notice(text, details)
        if how == "hidden":
            player.hide()
        else:
            player._closing_for_update = True

    monkeypatch.setattr(player_screenshot.error_window, "show_notice", notice)
    open_frame_at(player, outside_rect(player), calls)
    press_enter(player)
    assert wait_until(lambda: len(dialogs.boxes) == 1)
    QTest.qWait(30)
    assert access.requests == 0 and player._screenshot_asked is False
