"""4K H.264 메모리 캐시의 순수 규칙 시험 — PyObjC·Qt 없이 세 플랫폼에서 돈다."""

import subprocess
import sys

from yesoncheck import h264_cache_rules as rules
from yesoncheck.h264_cache_rules import (
    Window,
    capacity,
    farthest_first,
    fill_chunks,
    frames_to_free,
    limit_bytes,
    menu_numbers,
    needs_new_window,
    park_target,
    share_bytes,
    target_reason,
    window_for,
)

GiB = 2**30


def test_menu_numbers_match_spec_table():
    assert [menu_numbers(p, 128 * GiB) for p in (10, 20, 30, 40, 50)] == [
        (14, 17), (27, 34), (41, 52), (55, 69), (69, 86)]
    assert menu_numbers(20, 16 * GiB) == (3, 4)


def test_window_whole_file_when_it_fits():
    assert window_for(300, 540, 540) == Window(0, 540)
    assert Window(0, 540).whole(540)
    assert not Window(0, 100).whole(540)


def test_window_three_quarters_behind_and_shifted_at_edges():
    assert window_for(300, 540, 100) == Window(225, 325)
    assert window_for(10, 540, 100) == Window(0, 100)
    assert window_for(530, 540, 100) == Window(440, 540)


def test_window_empty_when_cap_zero():
    w = window_for(300, 540, 0)
    assert w.end - w.start == 0


def test_rewindow_only_when_outside_or_behind_margin_low():
    w = Window(225, 325)
    assert needs_new_window(249, w, 540) and not needs_new_window(250, w, 540)
    assert needs_new_window(325, w, 540) and needs_new_window(224, w, 540)
    assert not needs_new_window(3, Window(0, 100), 540)
    assert not needs_new_window(0, Window(0, 540), 540)


def test_fill_chunks_nearest_behind_first_then_ahead():
    assert fill_chunks(100, Window(0, 200), lambda i: False, 48) == [
        (53, 101), (5, 53), (0, 5), (101, 149), (149, 197), (197, 200)]
    assert fill_chunks(0, Window(0, 100), lambda i: False, 48)[:2] == [(0, 1), (1, 49)]
    assert fill_chunks(100, Window(0, 200), lambda i: i != 60, 48) == [(60, 61)]


def test_park_target():
    have = lambda i: 10 <= i < 50
    assert park_target(20, 300, 540, have) == 50
    assert park_target(20, 40, 540, have) is None          # 스트림이 이미 그 구간 안
    assert park_target(20, 300, 50, have) is None          # 끝까지 다 있음


def test_farthest_first_keeps_3_to_1_shape():
    assert farthest_first([10, 90, 110, 130], 100) == [130, 10, 110, 90]


def test_target_reason():
    assert target_reason("h264", 3840) is None
    assert target_reason("h264", 4096) is None
    assert "가로" in target_reason("h264", 1920)
    assert "1920" in target_reason("h264", 1920)
    assert "코덱" in target_reason("prores", 3840)
    assert "prores" in target_reason("prores", 3840)


def test_frames_to_free():
    assert frames_to_free(10, 10, 100) == 0
    assert frames_to_free(20, 10, 100) == 0
    assert frames_to_free(9, 10, 100) == 1
    assert frames_to_free(0, 250, 100) == 3


def test_capacity_and_share():
    limit = limit_bytes(20, 100)
    assert limit == 20
    assert share_bytes(1000, 2) == 500
    assert share_bytes(1000, 1) == 1000
    assert share_bytes(1000, 0) == 1000
    assert capacity(1000, 300) == 3
    assert capacity(299, 300) == 0


def test_module_imports_without_qt_or_pyobjc():
    code = (
        "import sys, yesoncheck.h264_cache_rules\n"
        "bad = [m for m in ('PyQt5', 'objc', 'yesoncheck.mac_native_source') if m in sys.modules]\n"
        "assert not bad, bad\n"
    )
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_constants_read_at_call_time(monkeypatch):
    monkeypatch.setattr(rules, "BEHIND_FRACTION", 0.5)
    assert window_for(300, 540, 100) == Window(250, 350)
