"""스크린샷 저장 (PlayerScreenshotMixin의 저장 길) — Ctrl+S·저장 단추 → 저장 폴더에 이름 붙은 PNG, 틀·표시·클립보드는 그대로,
실패(폴더 설정·폴더 없음·권한)는 다른 폴더에 쓰지 않고 오류 창(트레이스백째) + 틀을 비움.

저장 폴더는 시험마다 임시 prefs 파일 + conftest의 임시 표준 폴더 — 진짜 사진·다운로드 폴더는 건드리지 않음.
"""

import os
import re
import sys
from datetime import datetime

import pytest
from PyQt5.QtCore import QEvent, Qt
from PyQt5.QtGui import QKeyEvent
from PyQt5.QtWidgets import QApplication, QToolButton

from tests.shot_slot_errors import slot_errors  # noqa: F401 (autouse 픽스처 — Qt 슬롯에서 빠져나간 예외를 실패로)
from tests.test_screenshot_capture import (  # noqa: F401 (픽스처)
    active_overlay, draw_a_rect, fake_grab, hint_text, make_config, new_player, note_text, platform_sys, player, press_key,
    wait_until)
from yesoncheck import mac_screen_access, player_screenshot, screenshot_files, screenshot_save, ui_text

# 폴더 권한 비트(chmod 0o500)로 쓰기를 막는 시험 — Windows의 chmod는 읽기 전용 표시만 바꾸고, root는 권한 비트를 무시함
needs_posix_permissions = pytest.mark.skipif(
    sys.platform == "win32" or (hasattr(os, "geteuid") and os.geteuid() == 0),
    reason="chmod 0o500으로 폴더 쓰기를 막을 수 없음 (Windows의 chmod는 읽기 전용 표시만, root는 권한 비트를 무시)")


@pytest.fixture(autouse=True)
def prefs(tmp_path, monkeypatch):
    path = tmp_path / "prefs.json"
    monkeypatch.setattr(screenshot_save, "prefs_path", lambda: str(path))
    return path


FIXED_NOW = datetime(2026, 12, 16, 9, 8, 7)
FIXED_NAME = "YesonCheck_20261216_090807.jpg"     # 영상이 없는 창의 이름 — 시각을 초까지 씀


class FrozenDatetime:
    """player_screenshot의 `datetime` 대역 — now()가 늘 같은 때."""

    @staticmethod
    def now():
        return FIXED_NOW


@pytest.fixture
def frozen_clock(monkeypatch):
    monkeypatch.setattr(player_screenshot, "datetime", FrozenDatetime)


def finished(player, frame):
    return wait_until(lambda: player._screenshot_pending is None and not frame.is_busy)


def save_and_wait(player):
    """Ctrl+S로 저장하고 찍기가 끝나기를 기다림."""
    frame = player._screenshot_frame
    QApplication.sendEvent(active_overlay(frame), QKeyEvent(QEvent.KeyPress, Qt.Key_S, Qt.ControlModifier, "s"))
    assert finished(player, frame)


def saved_files(folder):
    return sorted(os.listdir(folder))


def test_save_writes_a_named_png_and_keeps_frame_and_clipboard(player, capsys, frozen_clock):
    QApplication.clipboard().setText("before")
    player.start_screenshot()
    draw_a_rect(player._screenshot_frame)
    save_and_wait(player)
    folder, is_default = screenshot_save.current_folder()
    assert is_default
    [name] = saved_files(folder)
    assert name == FIXED_NAME == screenshot_files.file_name(player.filename_a, player.get_current_frame_index() + 1, FIXED_NOW)
    assert QApplication.clipboard().text() == "before"
    frame = player._screenshot_frame
    assert frame.is_open and not frame.is_away and len(frame.marks) == 1
    out = capsys.readouterr().out
    assert re.search(r"\[스크린샷\] 저장함: \d+×\d+px — ", out) and os.path.join(folder, name) in out
    assert note_text(player) == ui_text.text("shot.saved", name=name)
    assert hint_text(player) == frame.hint_text()                 # 크기 글은 그대로 — 저장됨 글은 도구 줄 옆에


def test_second_save_gets_number_two(player, frozen_clock):
    player.start_screenshot()
    save_and_wait(player)
    save_and_wait(player)
    folder, _ = screenshot_save.current_folder()
    assert saved_files(folder) == [FIXED_NAME, FIXED_NAME[:-len(".jpg")] + "_2.jpg"]


def test_save_button_does_the_same_as_ctrl_s(player):
    player.start_screenshot()
    frame = player._screenshot_frame
    active_overlay(frame).findChild(QToolButton, "shotSave").click()
    assert finished(player, frame)
    folder, _ = screenshot_save.current_folder()
    [name] = saved_files(folder)
    assert note_text(player) == ui_text.text("shot.saved", name=name)


def test_default_folder_is_created_without_asking(player, dialogs):
    folder, _ = screenshot_save.current_folder()
    assert not os.path.exists(folder)
    player.start_screenshot()
    save_and_wait(player)
    assert os.path.isdir(folder) and len(saved_files(folder)) == 1
    assert dialogs.messages == []


def test_missing_chosen_folder_fails_and_writes_nowhere(player, dialogs, tmp_path):
    gone = str(tmp_path / "gone")
    screenshot_save.set_folder(gone)
    default = screenshot_save.default_folder()
    player.start_screenshot()
    frame = player._screenshot_frame
    draw_a_rect(frame)
    marks = frame.marks
    save_and_wait(player)
    assert len(dialogs.criticals) == 1
    text = dialogs.criticals[0]
    assert gone in text and "저장 폴더가 없습니다" in text and "Traceback" in text
    assert not os.path.exists(gone) and not os.path.exists(default)
    assert player._screenshot_frame is frame and frame.is_away and frame.away_reason == "error" and frame.marks == marks


def test_broken_prefs_save_is_an_error_not_the_default_folder(player, dialogs, prefs):
    prefs.write_text("{ not json", encoding="utf-8")
    default = screenshot_save.default_folder()
    player.start_screenshot()
    frame = player._screenshot_frame
    save_and_wait(player)
    assert len(dialogs.criticals) == 1
    text = dialogs.criticals[0]
    assert "스크린샷을 저장하지 못했습니다" in text and str(prefs) in text and "Traceback" in text
    assert not os.path.exists(default)
    assert frame.is_away and frame.away_reason == "error" and not frame.is_busy


def test_failed_save_leaves_the_frame_usable(player, dialogs, tmp_path):
    screenshot_save.set_folder(str(tmp_path / "gone"))
    player.start_screenshot()
    frame = player._screenshot_frame
    save_and_wait(player)
    assert not frame.is_busy
    player.start_screenshot()      # S: 비운 틀을 되살림
    assert player._screenshot_frame is frame and not frame.is_away
    press_key(active_overlay(frame), Qt.Key_Escape)
    assert player._screenshot_frame is None and not frame.is_open


def test_mac_permission_error_adds_the_privacy_hint(player, dialogs, monkeypatch):
    monkeypatch.setattr(player_screenshot, "sys", platform_sys("darwin"))
    monkeypatch.setattr(mac_screen_access, "preflight", lambda: True)
    player._screenshot_grab = fake_grab([], player)
    player._screenshot_in_window = lambda spec, rect: False      # 창 밖 대역 — 앱 그림(GL) 길을 안 탐

    def denied(image, folder, name, create):
        raise PermissionError(1, "Operation not permitted")

    monkeypatch.setattr(screenshot_save, "save_jpg", denied)
    player.start_screenshot()
    save_and_wait(player)
    assert len(dialogs.criticals) == 1
    text = dialogs.criticals[0]
    assert screenshot_save.MAC_DENIED_HINT in text and "PermissionError" in text


@needs_posix_permissions
def test_mac_write_denied_folder_shows_the_privacy_hint_with_the_real_save(player, dialogs, monkeypatch, tmp_path, frozen_clock):
    """진짜 save_jpg로 쓰기가 막힌 폴더에 — 오류 창에 macOS 개인정보 안내와 저장하려던 경로(숨은 임시 파일 이름은 어디에도 없음)."""
    monkeypatch.setattr(player_screenshot, "sys", platform_sys("darwin"))
    monkeypatch.setattr(mac_screen_access, "preflight", lambda: True)
    player._screenshot_grab = fake_grab([], player)
    player._screenshot_in_window = lambda spec, rect: False      # 창 밖 대역 — 앱 그림(GL) 길을 안 탐
    denied = tmp_path / "denied"
    denied.mkdir()
    screenshot_save.set_folder(str(denied))
    denied.chmod(0o500)
    try:
        player.start_screenshot()
        frame = player._screenshot_frame
        save_and_wait(player)
        assert os.listdir(denied) == []
    finally:
        denied.chmod(0o700)
    assert len(dialogs.criticals) == 1
    text = dialogs.criticals[0]
    assert screenshot_save.MAC_DENIED_HINT in text and "PermissionError" in text
    assert screenshot_save.SAVE_FAILED.format(path=str(denied / FIXED_NAME)) in text
    assert ".tmp_" not in text
    assert frame.is_away and frame.away_reason == "error" and not frame.is_busy


def test_permission_error_off_mac_has_no_hint(player, dialogs, monkeypatch):
    def denied(image, folder, name, create):
        raise PermissionError(13, "denied")

    monkeypatch.setattr(screenshot_save, "save_jpg", denied)
    player.start_screenshot()
    save_and_wait(player)
    assert len(dialogs.criticals) == 1 and screenshot_save.MAC_DENIED_HINT not in dialogs.criticals[0]


def test_save_tooltip_shows_the_current_folder(player):
    player.start_screenshot()
    folder, _ = screenshot_save.current_folder()
    tip = active_overlay(player._screenshot_frame).findChild(QToolButton, "shotSave").toolTip()
    assert tip == ui_text.text("shot.save", folder=folder)


def test_save_tooltip_when_prefs_cannot_be_read(player, capsys, prefs):
    prefs.write_text("{ not json", encoding="utf-8")
    player.start_screenshot()
    frame = player._screenshot_frame
    assert frame is not None and frame.is_open
    tip = active_overlay(frame).findChild(QToolButton, "shotSave").toolTip()
    assert tip == ui_text.text("shot.save", folder=ui_text.text("shot.save.unreadable"))
    err = capsys.readouterr().err
    assert "Traceback" in err and player_screenshot.LOG_PREFIX in err
