"""스크린샷 틀 그릇(Windows 창 안) — 토글과 고르는 길."""

import os
import re

import pytest

from yesoncheck import app as app_module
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
