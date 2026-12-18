"""스크린샷 틀의 순수 규칙 (Qt 없음)."""

import subprocess
import sys

import pytest

from tests.shot_slot_errors import slot_errors  # noqa: F401 (autouse 픽스처 — Qt 슬롯에서 빠져나간 예외를 실패로)
from yesoncheck import screenshot_rules as sr

SCREEN = (0, 0, 800, 600)
RIGHT = (800, -100, 1000, 700)          # 원점이 0이 아닌 둘째 화면


def test_clamp_pushes_inside_and_bounds_size():
    assert sr.clamp_rect((-10, 590, 100, 50), SCREEN) == (0, 550, 100, 50)
    assert sr.clamp_rect((10, 10, 5, 2), SCREEN) == (10, 10, 16, 16)
    assert sr.clamp_rect((0, 0, 900, 700), SCREEN) == (0, 0, 800, 600)


L = sr.ScreenSpec("L", (0, 0, 800, 600), 1.0)
R = sr.ScreenSpec("R", (800, 0, 1000, 700), 2.0)


def test_move_across_stays_on_the_same_screen():
    assert sr.move_across((100, 100, 200, 100), 50, 20, L, [L, R]) == (L, (150, 120, 200, 100))


def test_move_across_stops_at_the_screen_edge():
    assert sr.move_across((100, 100, 200, 100), 1000, 0, L, [L]) == (L, (600, 100, 200, 100))


def test_move_across_switches_when_the_centre_crosses():
    assert sr.move_across((100, 100, 200, 100), 800, 0, L, [L, R]) == (R, (900, 100, 200, 100))
    assert sr.move_across((100, 100, 200, 100), 650, 0, L, [L, R]) == (R, (800, 100, 200, 100))   # 가운데만 넘음 → 그 화면 안으로
    assert sr.move_across((100, 100, 200, 100), 550, 0, L, [L, R]) == (L, (600, 100, 200, 100))   # 가운데가 아직 L


def test_move_across_keeps_the_screen_when_the_centre_is_in_a_gap():
    far = sr.ScreenSpec("F", (1000, 0, 800, 600), 1.0)
    assert sr.move_across((100, 100, 200, 100), 750, 0, L, [L, far]) == (L, (600, 100, 200, 100))


def test_move_across_shrinks_to_a_smaller_screen():
    big = sr.ScreenSpec("B", (0, 0, 1920, 1080), 1.0)
    small = sr.ScreenSpec("S", (1920, 0, 800, 600), 1.0)
    assert sr.move_across((100, 100, 1000, 700), 1900, 0, big, [big, small]) == (small, (1920, 0, 800, 600))


@pytest.mark.parametrize("handle,dx,dy,expected", [
    ("se", 50, 20, (100, 100, 250, 120)), ("nw", -30, -40, (70, 60, 230, 140)),
    ("e", -500, 0, (100, 100, 16, 100)), ("w", 500, 0, (284, 100, 16, 100)),
    ("n", 0, -999, (100, 0, 200, 200)), ("s", 0, 999, (100, 100, 200, 500)),
])
def test_resize_moves_only_that_edge(handle, dx, dy, expected):
    assert sr.resize_rect((100, 100, 200, 100), handle, dx, dy, SCREEN) == expected


def test_resize_stops_at_screen_edge():
    assert sr.resize_rect((1700, 500, 50, 50), "se", 999, 999, RIGHT) == (1700, 500, 100, 100)


def test_resize_rejects_unknown_handle():
    with pytest.raises(ValueError):
        sr.resize_rect((0, 0, 20, 20), "x", 1, 1, SCREEN)


def test_catch_rects_cover_exactly_the_points_hit_test_picks():
    rect = (100, 100, 200, 100)
    rects = sr.catch_rects(rect)
    assert rects[0] == rect and len(rects) == 9

    def inside(p):
        return any(x <= p[0] < x + w and y <= p[1] < y + h for x, y, w, h in rects)
    for px in range(80, 330):
        for py in range(80, 230):
            assert inside((px, py)) == (sr.hit_test(rect, (px, py)) is not None), (px, py)


def test_hit_test_order():
    r = (100, 100, 200, 100)
    assert sr.hit_test(r, (100, 100)) == "nw" and sr.hit_test(r, (305, 199)) == "se"
    assert sr.hit_test(r, (200, 96)) == "n" and sr.hit_test(r, (200, 150)) == "move"
    assert sr.hit_test(r, (50, 50)) is None
    assert sr.hit_test((0, 0, 16, 16), (2, 2)) == "nw"   # 작은 틀도 손잡이가 먼저
    assert sr.hit_test((0, 0, 16, 16), (8, 8)) == "move"  # 가운데는 모든 손잡이에서 8 > HANDLE_HIT


def test_screen_of_and_default_rect():
    screens = [sr.ScreenSpec("A", SCREEN, 1.0), sr.ScreenSpec("B", RIGHT, 2.0)]
    assert sr.screen_of((900, 0), screens).name == "B" and sr.screen_of((5000, 0), screens) is None
    spec, rect = sr.default_rect((700, 100, 300, 200), screens)   # 가운데 (850, 200) → B
    assert spec.name == "B" and rect == (800, 100, 200, 200)
    spec, rect = sr.default_rect((-500, -500, 100, 100), screens)  # 어느 화면에도 없음 → 첫 화면
    assert spec.name == "A" and rect == (0, 0, 100, 100)


def test_pixel_size_and_text():
    assert sr.pixel_size((0, 0, 991, 689), 2.0) == (1982, 1378)
    assert sr.pixel_size((0, 0, 101, 81), 1.25) == (126, 101)
    assert sr.size_text((1982, 1378)) == "1982×1378"


def test_grab_origin_mac_global_windows_screen_relative():
    assert sr.grab_origin((900, -50, 10, 10), RIGHT, "darwin") == (900, -50)
    assert sr.grab_origin((900, -50, 10, 10), RIGHT, "win32") == (100, 50)


def test_contains():
    assert sr.contains((0, 0, 100, 100), (10, 10, 90, 90)) and not sr.contains((0, 0, 100, 100), (10, 10, 91, 90))


def test_module_imports_no_qt():
    code = "import sys, yesoncheck.screenshot_rules; print(any(m.startswith('PyQt5') for m in sys.modules))"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True,
                         cwd=str(__import__("pathlib").Path(__file__).resolve().parent.parent))
    assert out.stdout.strip() == "False"


def test_pixel_size_rounds_half_up_like_qt():
    """F17 (c) — Qt의 qRound처럼 .5는 올림 (파이썬 round는 짝수로: 2.5 → 2)."""
    assert sr.pixel_size((0, 0, 2, 6), 1.25) == (3, 8)


def test_picture_area_fits_the_visible_picture_rounded_inward():
    viewport = (100, 50, 1322, 994)
    assert sr.picture_area(viewport, (100.0, 175.2, 1422.0, 918.8)) == (100, 176, 1322, 742)   # 위아래 여백 빠짐
    assert sr.picture_area(viewport, None) == viewport                                           # 그림 없음
    assert sr.picture_area(viewport, (-300.0, -200.0, 2000.0, 1500.0)) == viewport               # 확대 — 그림이 뷰포트를 덮음
    assert sr.picture_area((0, 0, 800, 600), (-200.5, 100.25, 400.75, 700.0)) == (0, 101, 400, 499)  # 옮겨 본 그림 — 겹침만
    assert sr.picture_area((0, 0, 800, 600), (10.0000001, 20.0, 309.9999999, 220.0)) == (10, 20, 300, 200)  # 실수 오차는 정수로
    assert sr.picture_area((0, 0, 800, 600), (790.0, 0.0, 1600.0, 600.0)) == (0, 0, 800, 600)    # 보이는 폭 10 < MIN_SIZE
    assert sr.picture_area((0, 0, 800, 600), (900.0, 0.0, 1700.0, 600.0)) == (0, 0, 800, 600)    # 뷰포트 밖


def test_in_window_needs_full_containment_and_same_dpr():
    """Mac 창 안 그림(screenshot_inwindow)의 판정 — 창 안쪽(geometry)에 다 들고 창 배율 = 틀 화면 배율일 때만."""
    client, a = (100, 50, 800, 600), sr.ScreenSpec("A", (0, 0, 1920, 1080), 2.0)
    assert sr.in_window(client, 2.0, a, (100, 50, 800, 600))
    assert not sr.in_window(client, 2.0, a, (99, 50, 10, 10))        # 1px 밖
    assert not sr.in_window(client, 2.0, a, (100, 40, 10, 20))       # 제목 막대(창 안쪽 위)로 걸침
    assert not sr.in_window(client, 1.0, a, (200, 100, 10, 10))      # 창 배율 ≠ 틀 화면 배율


def test_local_pixel_rect_rounds_like_qt():
    assert sr.local_pixel_rect((100, 50, 800, 600), (150, 70, 101, 81), 2.0) == (100, 40, 202, 162)
    assert sr.local_pixel_rect((100, 50, 800, 600), (101, 51, 3, 3), 1.5) == (2, 2, 5, 5)   # 1.5→2(qRound), 4.5→5


def test_centre_inside_uses_the_same_edges_as_the_screen_rule():
    area = (0, 0, 200, 200)
    assert sr.centre_inside((0, 0, 100, 100), area)                  # 가운데 (50, 50)
    assert sr.centre_inside((-100, -100, 200, 200), area)            # 가운데 (0, 0) — 왼쪽·위 끝은 안
    assert not sr.centre_inside((100, 0, 200, 100), area)            # 가운데 x = 200 — 오른쪽 끝은 밖
    assert not sr.centre_inside((0, 100, 100, 200), area)            # 가운데 y = 200 — 아래 끝은 밖
    assert sr.centre_inside((199, 199, 1, 1), area) and not sr.centre_inside((300, 300, 50, 50), area)
    assert sr.centre_inside((-10, 5, 21, 11), area)                  # 정수 나눗셈: x + 21//2 = 0
    assert not sr.centre_inside((-11, 5, 21, 11), area)              # 가운데 x = -1
    negative = (-1000, -100, 1000, 700)                              # 원점이 음수인 화면의 영상 그림
    assert sr.centre_inside((-900, 0, 100, 100), negative) and not sr.centre_inside((-50, 0, 100, 100), negative)


# 영상 그림을 따라가는 사상 (map_point·map_rect) -----------------------------------------

@pytest.mark.parametrize("point, old, new, expected", [
    ((50, 50), (0, 0, 100, 100), (30, -20, 130, 80), (80, 30)),          # 옮김만
    ((50, 40), (0, 0, 100, 100), (0, 0, 200, 200), (100, 80)),           # 2배
    ((50, 40), (0, 0, 100, 100), (0, 0, 50, 50), (25, 20)),              # 반
    ((50, 40), (0, 0, 100, 100), (0, 0, 200, 50), (100, 20)),            # 가로·세로 비율 다름
    ((-40, -30), (-100, -50, 100, 150), (10, 10, 110, 110), (40, 20)),   # 음수 원점
    ((1, 1), (0, 0, 3, 3), (0, 0, 5, 5), (2, 2)),                        # 반올림 (1.67)
])
def test_map_point_table(point, old, new, expected):
    assert sr.map_point(point, old, new) == expected


def test_map_rect_maps_both_corners():
    assert sr.map_rect((10, 20, 30, 40), (0, 0, 100, 100), (0, 0, 200, 200)) == (20, 40, 60, 80)
    assert sr.map_rect((10, 20, 30, 40), (0, 0, 100, 100), (5, 5, 105, 105)) == (15, 25, 30, 40)


@pytest.mark.parametrize("old", [(0, 0, 0, 100), (0, 0, 100, 0), (5, 5, 5, 5)])
def test_map_with_an_empty_old_picture_raises(old):
    with pytest.raises(ValueError):
        sr.map_point((1, 1), old, (0, 0, 10, 10))
    with pytest.raises(ValueError):
        sr.map_rect((1, 1, 2, 2), old, (0, 0, 10, 10))


def test_same_size_ignores_a_move_and_float_noise_but_not_a_resize():
    """따라가기가 '그림 크기가 바뀜'을 가르는 규칙(설계 §7.10) — 옮김만이면 같음(가장자리를 더하고 빼며 생긴 실수 오차도), 폭·높이가 바뀌면 다름."""
    w = 1000.7
    assert sr.same_size((13.37, 0.0, 13.37 + w, 500.0), (113.37, 40.0, 113.37 + w, 540.0))     # 폭이 1000.7 대 1000.7000000000002
    assert sr.same_size((0.0, 0.0, 400.0, 300.0), (30.0, -20.0, 430.0, 280.0))
    assert not sr.same_size((0.0, 0.0, 400.0, 300.0), (0.0, 0.0, 401.0, 300.0))
    assert not sr.same_size((0.0, 0.0, 400.0, 300.0), (0.0, 0.0, 400.0, 299.5))
    assert not sr.same_size((0.0, 0.0, 400.0, 300.0), (0.0, 0.0, 400.0 + 10 * sr.EDGE_EPS, 300.0))


S = sr.ScreenSpec("S", (0, 0, 800, 600), 1.0)
M = sr.HostMaterials(video=(100, 100, 400, 300), client=(50, 50, 600, 500),
                     window_screen=("S", (0, 0, 800, 600)), minimized=False)
RECT = (150, 150, 200, 150)                      # 기존 모듈 전역 R(ScreenSpec)을 덮지 않게 다른 이름


def test_catch_bounds_is_the_box_around_the_handles():
    rect = (10, 20, 100, 80)
    assert sr.catch_bounds(rect) == (4, 14, 113, 93)
    boxes = sr.catch_rects(rect)
    left, top = min(b[0] for b in boxes), min(b[1] for b in boxes)
    right, bottom = max(b[0] + b[2] for b in boxes), max(b[1] + b[3] for b in boxes)
    assert sr.catch_bounds(rect) == (left, top, right - left, bottom - top)


@pytest.mark.parametrize("rect, following, materials, mode, reason", [
    (RECT, False, M, "auto", None),
    (RECT, False, M, "overlay", sr.HOST_ESCAPE),
    (RECT, False, M._replace(window_screen=None), "auto", sr.HOST_OTHER_SCREEN),
    (RECT, False, M._replace(window_screen=("T", (0, 0, 800, 600))), "auto", sr.HOST_OTHER_SCREEN),
    (RECT, False, M._replace(window_screen=("S", (0, 0, 1024, 768))), "auto", sr.HOST_OTHER_SCREEN),
    ((450, 150, 200, 150), True, M, "auto", None),                  # 틀 오른쪽 650 = 창 안쪽 끝 (손잡이 잡는 칸은 넘쳐도 창 안)
    ((451, 150, 200, 150), True, M, "auto", sr.HOST_OUT_OF_WINDOW), # 틀 자체가 창 밖으로 걸침 → 따로 된 창 (Q1 그대로)
    ((50, 56, 100, 80), True, M, "auto", None),                     # 틀 왼쪽 = 창 안쪽 왼쪽 50
    ((49, 56, 100, 80), True, M, "auto", sr.HOST_OUT_OF_WINDOW),
    ((400, 300, 200, 150), False, M, "auto", sr.HOST_OUTSIDE_VIDEO),  # 가운데 (500, 375) — 영상 오른쪽 끝 500은 밖
    ((400, 300, 200, 150), True, M, "auto", None),                  # 따라가는 중이면 가운데가 밖이어도 (② 히스테리시스)
    ((451, 150, 200, 150), False, M._replace(window_screen=None), "auto", sr.HOST_OTHER_SCREEN),   # 차례: 다른 화면 > 창 밖
    ((451, 400, 200, 150), False, M, "auto", sr.HOST_OUT_OF_WINDOW),                               # 차례: 창 밖 > 영상 밖
    ((451, 150, 200, 150), False, M._replace(window_screen=None), "overlay", sr.HOST_ESCAPE),       # 탈출구가 맨 앞
])
def test_host_reason_table(rect, following, materials, mode, reason):
    assert sr.host_reason(rect, S, following, materials, mode) == reason


def test_host_bounds_clips_the_handle_box_to_the_window():
    client = M.client                                                # (50, 50, 600, 500)
    assert sr.host_bounds(RECT, client) == sr.catch_bounds(RECT)           # 안쪽이면 그대로
    assert sr.host_bounds((450, 150, 200, 150), client) == (444, 144, 206, 163)   # 오른쪽 657 → 650
    assert sr.host_bounds((50, 56, 100, 80), client) == (50, 50, 107, 93)         # 왼쪽 44 → 50, 위 50은 그대로
    with pytest.raises(ValueError):
        sr.host_bounds((700, 150, 20, 20), client)


def test_host_reason_rejects_an_unknown_mode():
    with pytest.raises(ValueError, match="fast"):
        sr.host_reason(RECT, S, False, M, "fast")


@pytest.mark.parametrize("current, reason, pressing, want", [
    (None, None, False, True), (None, sr.HOST_OUTSIDE_VIDEO, False, False), (None, None, True, True),
    (True, sr.HOST_OUT_OF_WINDOW, True, False), (True, sr.HOST_OTHER_SCREEN, True, False),
    (True, sr.HOST_OUTSIDE_VIDEO, True, True), (True, sr.HOST_ESCAPE, True, True),
    (False, None, True, False), (False, None, False, True), (True, sr.HOST_OUTSIDE_VIDEO, False, False),
])
def test_next_in_window_table(current, reason, pressing, want):
    assert sr.next_in_window(current, reason, pressing) is want
