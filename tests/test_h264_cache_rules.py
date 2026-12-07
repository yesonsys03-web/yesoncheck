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


# --- 끝 검토 I-3: 스트림이 그 자리에 서 있으면 스트림이 먼저, 보관 끝은 한 번 훑은 값으로 ---

def test_frontier_of_is_first_missing_after_n():
    have = lambda i: 10 <= i < 50
    assert rules.frontier_of(20, 540, have) == 50
    assert rules.frontier_of(49, 540, have) == 50
    assert rules.frontier_of(5, 540, have) == 6            # n 자신은 보지 않음 — n 다음부터
    assert rules.frontier_of(20, 30, have) == 30           # 파일 끝(count)에서 멈춤
    assert rules.frontier_of(539, 540, lambda i: True) == 540


def test_serve_from_store_stream_first_only_when_standing_there():
    serve = rules.serve_from_store
    assert serve(20, 20, 540, 50) is False     # 스트림이 n에 서 있고 보관이 끝까지 이어지지 않음 → 리더로(재시작 0)
    assert serve(20, 20, 540, 540) is True     # 서 있어도 n부터 파일 끝까지 다 있으면 보관에서(리더가 필요 없음)
    assert serve(539, 539, 540, 540) is True   # 마지막 장
    assert serve(20, 300, 540, 50) is True     # 스트림이 다른 자리(앞)
    assert serve(20, 0, 540, 50) is True       # 스트림이 다른 자리(뒤)
    assert serve(20, 21, 540, 50) is True      # 한 장 앞에 서 있어도 '그 자리'가 아님(방금 읽은 장으로 ←)
    assert serve(20, 19, 540, 50) is True


def test_park_at_takes_scanned_frontier_and_matches_park_target():
    have = lambda i: 10 <= i < 50
    assert rules.park_at(20, 300, 540, 50) == 50
    assert rules.park_at(20, 40, 540, 50) is None          # 스트림이 이미 그 구간 안
    assert rules.park_at(20, 50, 540, 50) is None          # 보관 끝에 서 있음
    assert rules.park_at(20, 20, 540, 50) == 50            # n에 서 있는 것은 구간 '안'이 아님(n < 스트림이어야)
    assert rules.park_at(20, 300, 50, 50) is None          # 끝까지 다 있음
    for n in (10, 20, 49):
        for stream in (0, 15, 21, 50, 51, 300):
            for count in (50, 51, 540):
                assert rules.park_at(n, stream, count, rules.frontier_of(n, count, have)) == park_target(n, stream, count, have)


def test_held_ranges_groups_consecutive_indices():
    """번호 모음(차례 없음) → 이어진 구간 (start, end — end 미포함)의 정렬된 목록. 빈 모음은 []. 같은 번호·목록·제너레이터도 받음."""
    assert rules.held_ranges({5, 6, 7, 10, 0, 1}) == [(0, 2), (5, 8), (10, 11)]
    assert rules.held_ranges(set()) == []
    assert rules.held_ranges([]) == []
    assert rules.held_ranges([3]) == [(3, 4)]
    assert rules.held_ranges(iter([9, 8, 7, 7, 2])) == [(2, 3), (7, 10)]
    assert rules.held_ranges(range(0, 540)) == [(0, 540)]
