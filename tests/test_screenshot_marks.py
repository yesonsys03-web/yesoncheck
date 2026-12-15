"""스크린샷 표시의 순수 규칙 (Qt 없음)."""

import pathlib
import subprocess
import sys

import pytest

from yesoncheck import screenshot_marks as sm


def test_values():
    assert sm.TOOLS == ("move", "pencil", "rect", "ellipse", "line", "arrow", "eraser")
    assert sm.DRAW_TOOLS == ("pencil", "rect", "ellipse", "line", "arrow")
    assert sm.COLORS == ("#ff3333", "#ffcc00", "#33cc66", "#33aaff", "#ffffff")
    assert sm.WIDTHS == (2, 4, 8)
    assert sm.MIN_SHAPE == 3 and sm.PENCIL_STEP == 1
    assert sm.DEFAULT_STYLE == sm.Style("move", "#ff3333", 4)
    assert sm.KEY_TOOLS == {str(i + 1): t for i, t in enumerate(sm.TOOLS)}


def test_check_style_rejects_unknown_values():
    assert sm.check_style(sm.DEFAULT_STYLE) == sm.DEFAULT_STYLE
    with pytest.raises(ValueError, match="laser"):
        sm.check_style(sm.Style("laser", "#ff3333", 4))
    with pytest.raises(ValueError, match="#123456"):
        sm.check_style(sm.Style("rect", "#123456", 4))
    with pytest.raises(ValueError, match="5"):
        sm.check_style(sm.Style("rect", "#ff3333", 5))


def test_extend_stroke_filters_points_closer_than_one_pixel():
    pts = [(10.0, 10.0)]
    assert sm.extend_stroke(pts, (10.4, 10.3)) is False and pts == [(10.0, 10.0)]
    assert sm.extend_stroke(pts, (11.0, 10.0)) is True and pts[-1] == (11.0, 10.0)


def test_finish_pencil_keeps_a_single_point_as_a_dot():
    m = sm.finish(sm.Style("pencil", "#ff3333", 4), [(5, 5)])
    assert m == sm.Mark("pencil", "#ff3333", 4, ((5, 5),))


def test_finish_shapes_keep_first_and_last_point_and_drop_tiny_ones():
    s = sm.Style("rect", "#33aaff", 2)
    assert sm.finish(s, [(0, 0), (1, 1), (40, 30)]).points == ((0, 0), (40, 30))
    assert sm.finish(s, [(0, 0), (2, 2)]) is None
    assert sm.finish(s, [(0, 0), (3, 0)]) is not None


def test_finish_with_move_tool_is_a_caller_bug():
    with pytest.raises(ValueError, match="move"):
        sm.finish(sm.Style("move", "#ff3333", 4), [(0, 0), (9, 9)])


def test_arrow_head_points():
    a, b = sm.arrow_head((0, 0), (100, 0), 4)
    assert abs(a[0] - (100 - 16 * 0.8660254)) < 1e-6 and abs(abs(a[1]) - 8.0) < 1e-6
    assert a[1] == -b[1] and a[0] == b[0]
    assert sm.arrow_head((0, 0), (20, 0), 8)[0][0] > 10 - 1e-6
    assert sm.arrow_head((7, 7), (7, 7), 4) == ((7, 7), (7, 7))


def test_bounds_include_half_width_and_touches_frame():
    m = sm.Mark("line", "#ff3333", 8, ((10, 10), (50, 10)))
    assert sm.bounds(m) == (6, 6, 48, 8)
    assert sm.touches(m, (0, 0, 20, 20)) and not sm.touches(m, (100, 100, 20, 20))


def test_bounds_of_arrow_include_the_head():
    m = sm.Mark("arrow", "#ff3333", 4, ((0, 0), (100, 0)))
    x, y, w, h = sm.bounds(m)
    assert y <= -8 - 2 + 1e-6 and y + h >= 8 + 2 - 1e-6
    assert x <= -2 and x + w >= 102


def test_dirty_rect_pads_by_four_widths_plus_twelve():
    assert sm.dirty_rect([(10, 20), (30, 25)], 2) == (10 - 20, 20 - 20, 20 + 40, 5 + 40)
    assert sm.dirty_rect([(10.5, 10.5)], 4) == (10 - 28, 10 - 28, 1 + 56, 1 + 56)


def test_scale_for_and_bad_rect():
    assert sm.scale_for((400, 300), (10, 10, 200, 150)) == (2.0, 2.0)
    with pytest.raises(ValueError):
        sm.scale_for((400, 300), (10, 10, 0, 150))
    with pytest.raises(ValueError):
        sm.scale_for((400, 300), (10, 10, 200, -1))


def test_toolbar_place_below_then_above_then_inside_and_clamped():
    assert sm.toolbar_place((100, 100, 300, 200), (240, 30), (800, 600), 6) == (100, 306)
    assert sm.toolbar_place((100, 380, 300, 200), (240, 30), (800, 600), 6) == (100, 344)
    assert sm.toolbar_place((0, 0, 800, 600), (240, 30), (800, 600), 6) == (6, 564)
    assert sm.toolbar_place((700, 100, 90, 50), (240, 30), (800, 600), 6)[0] == 560
    assert sm.toolbar_place((10, 10, 90, 50), (900, 30), (800, 600), 6)[0] == 0


def test_module_does_not_import_qt():
    code = "import sys, yesoncheck.screenshot_marks; print(any(m.startswith('PyQt5') for m in sys.modules))"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True,
                         cwd=str(pathlib.Path(__file__).resolve().parent.parent)).stdout.strip()
    assert out == "False"


def test_colors_are_the_annotation_colors():
    # 이 시험만 Qt가 불려도 됨 (player_annotations를 import)
    from yesoncheck import player_annotations
    assert sm.COLORS == tuple(value for value, _key in player_annotations.ANNOTATION_COLORS)


# 표시 고르기·옮기기·크기 바꾸기 ---------------------------------------------------------------

M = sm.Mark
RECT = M("rect", "#ff3333", 4, ((100, 100), (300, 200)))
LINE = M("line", "#ff3333", 2, ((100, 100), (200, 100)))
PEN = M("pencil", "#ff3333", 4, ((100, 100), (150, 120), (200, 100)))


def test_edit_values():
    assert sm.GRAB == 6 and sm.HANDLE_GRAB == 7 and sm.MIN_EDIT == 4 and sm.ELLIPSE_STEPS == 72
    assert sm.BOX_HANDLES == ("tl", "tr", "bl", "br") and sm.END_HANDLES == ("start", "end")


def test_hit_mark_takes_the_line_not_the_inside():
    assert sm.hit_mark([RECT], (200, 100)) == 0          # 위 변
    assert sm.hit_mark([RECT], (200, 108)) == 0          # GRAB 6 + 굵기의 반 2 = 8 안
    assert sm.hit_mark([RECT], (200, 110)) is None       # 10 > 8
    assert sm.hit_mark([RECT], (200, 150)) is None       # 안쪽 빈 곳
    assert sm.hit_mark([RECT], (100, 150)) == 0          # 왼쪽 변
    ell = RECT._replace(tool="ellipse")
    assert sm.hit_mark([ell], (200, 100)) == 0           # 타원의 위 끝
    assert sm.hit_mark([ell], (100, 100)) is None        # 둘레 상자의 모서리는 둘레에서 멂
    assert sm.hit_mark([ell], (200, 150)) is None        # 가운데
    assert sm.hit_mark([LINE], (150, 105)) == 0          # 5 <= 6 + 1
    assert sm.hit_mark([LINE], (150, 108)) is None       # 8 > 7
    assert sm.hit_mark([LINE], (210, 100)) is None       # 끝에서 10
    assert sm.hit_mark([PEN], (125, 110)) == 0           # 꺾은선 위
    assert sm.hit_mark([PEN], (150, 150)) is None
    assert sm.hit_mark([M("pencil", "#ff3333", 4, ((50, 50),))], (53, 53)) == 0   # 점 하나


def test_hit_mark_takes_the_arrow_head_lines():
    arrow = M("arrow", "#ff3333", 8, ((0, 100), (200, 100)))
    a, _b = sm.arrow_head(arrow.points[0], arrow.points[-1], arrow.width)
    mid = (200 + 0.9 * (a[0] - 200), 100 + 0.9 * (a[1] - 100))   # 촉 한 선의 바깥쪽 — 몸통에서는 GRAB 밖
    assert abs(mid[1] - 100) > sm.GRAB + arrow.width / 2
    assert sm.hit_mark([arrow], mid) == 0
    assert sm.hit_mark([arrow._replace(tool="line")], mid) is None
    assert sm.hit_mark([], (0, 0)) is None


def test_hit_mark_prefers_the_one_drawn_last():
    assert sm.hit_mark([RECT, RECT._replace(color="#ffcc00")], (200, 100)) == 1


def test_handles_and_hit_handle():
    assert sm.handles(RECT) == (("tl", (100, 100)), ("tr", (300, 100)), ("bl", (100, 200)), ("br", (300, 200)))
    assert sm.handles(RECT._replace(points=((300, 200), (100, 100)))) == sm.handles(RECT)      # 저장된 차례와 무관
    assert sm.handles(LINE) == (("start", (100, 100)), ("end", (200, 100)))
    assert sm.handles(PEN) == (("tl", (100, 100)), ("tr", (200, 100)), ("bl", (100, 120)), ("br", (200, 120)))
    assert sm.handles(M("pencil", "#ff3333", 4, ((50, 50),))) == ()
    assert sm.hit_handle(RECT, (303, 204)) == "br"
    assert sm.hit_handle(RECT, (310, 200)) is None


def test_move_mark_shifts_every_point():
    assert sm.move_mark(RECT, 10, -5).points == ((110, 95), (310, 195))
    assert sm.move_mark(PEN, -100, 0).points == ((0, 100), (50, 120), (100, 100))
    assert sm.move_mark(RECT, 10, -5)[:3] == RECT[:3]


def test_resize_shapes_by_the_dragged_corner_or_end():
    assert sm.resize_mark(RECT, "br", (350, 260)).points == ((100, 100), (350, 260))
    assert sm.resize_mark(RECT, "tl", (50, 60)).points == ((300, 200), (50, 60))
    assert sm.resize_mark(RECT, "br", (60, 40)).points == ((100, 100), (60, 40))       # 뒤집혀도 됨
    assert sm.resize_mark(RECT, "br", (101, 101)) is None                              # MIN_SHAPE 미만
    assert sm.resize_mark(LINE, "end", (250, 150)).points == ((100, 100), (250, 150))
    assert sm.resize_mark(LINE, "start", (199, 100)) is None
    with pytest.raises(ValueError):
        sm.resize_mark(LINE, "br", (0, 0))
    with pytest.raises(ValueError):
        sm.resize_mark(RECT, "start", (0, 0))
    with pytest.raises(ValueError):
        sm.resize_mark(RECT, "middle", (0, 0))


def test_resize_pencil_scales_about_the_opposite_corner_without_flipping():
    assert sm.resize_mark(PEN, "br", (300, 140)).points == ((100, 100), (200, 140), (300, 100))
    small = sm.resize_mark(PEN, "br", (50, 50)).points                                 # 맞은편을 넘어가면 MIN_EDIT에서 멈춤
    assert small == ((100, 100), (102, 104), (104, 100))
    flat = M("pencil", "#ff3333", 4, ((100, 100), (200, 100)))
    assert sm.resize_mark(flat, "br", (300, 180)).points == ((100, 100), (300, 100))   # 길이 0인 축은 그대로
    tl = sm.resize_mark(PEN, "tl", (0, 80)).points                                     # 맞은편 br (200, 120) 고정
    assert tl == ((0, 80), (100, 120), (200, 80))
    with pytest.raises(ValueError):
        sm.resize_mark(PEN, "end", (0, 0))


def test_mark_rect_and_union_rect():
    r = sm.mark_rect(RECT)
    x, y, w, h = sm.bounds(RECT)
    assert r == sm.dirty_rect(((x, y), (x + w, y), (x, y + h), (x + w, y + h)), RECT.width)
    assert sm.union_rect(None, None) is None
    assert sm.union_rect((0, 0, 10, 10), None) == (0, 0, 10, 10)
    assert sm.union_rect(None, (5, 5, 1, 1)) == (5, 5, 1, 1)
    assert sm.union_rect((0, 0, 10, 10), (20, 5, 10, 20)) == (0, 0, 30, 25)


def test_resize_small_pencil_does_not_grow_a_short_axis():
    thin = M("pencil", "#ff3333", 4, ((100, 100), (102, 150)))
    assert sm.resize_mark(thin, "br", (101, 150)).points == ((100, 100), (102, 150))     # 가로 2 그대로
    assert sm.resize_mark(thin, "br", (110, 200)).points == ((100, 100), (110, 200))     # 늘리기는 됨


# 지우개 (Task 10 C) ---------------------------------------------------------------------------

def test_eraser_values_and_keys():
    assert sm.ERASE_REACH == 8
    assert sm.KEY_TOOLS["7"] == "eraser" and len(sm.KEY_TOOLS) == 7
    assert sm.check_style(sm.Style("eraser", "#ff3333", 4)).tool == "eraser"
    with pytest.raises(ValueError, match="eraser"):
        sm.finish(sm.Style("eraser", "#ff3333", 4), [(0, 0), (9, 9)])


def test_marks_touched_by_a_point():
    assert sm.marks_touched([RECT], (200, 110), (200, 110)) == (0,)     # 10 <= 8 + 2
    assert sm.marks_touched([RECT], (200, 111), (200, 111)) == ()       # 11 > 10
    assert sm.marks_touched([RECT], (200, 150), (200, 150)) == ()       # 안쪽 빈 곳
    assert sm.marks_touched([], (0, 0), (0, 0)) == ()


def test_marks_touched_inside_a_rect_only_when_crossing_an_edge():
    assert sm.marks_touched([RECT], (150, 130), (250, 170)) == ()       # 안에서만 움직임
    assert sm.marks_touched([RECT], (150, 150), (150, 250)) == (0,)     # 아래 변을 가로지름


def test_marks_touched_by_a_fast_long_segment_does_not_skip_a_thin_line():
    thin = M("line", "#ff3333", 2, ((500, 0), (500, 400)))
    assert sm.marks_touched([thin], (0, 200), (1000, 210)) == (0,)      # 두 끝은 선에서 멂 — 가로지름
    assert sm.marks_touched([thin], (0, 200), (480, 200)) == ()         # 20 > 8 + 1
    assert sm.marks_touched([thin], (0, 200), (491, 200)) == (0,)       # 9 <= 9 (경계)


def test_marks_touched_returns_every_touched_index_ascending():
    a = M("line", "#ff3333", 2, ((0, 100), (100, 100)))
    b = M("line", "#ff3333", 2, ((0, 300), (100, 300)))
    c = M("line", "#ff3333", 2, ((300, 0), (300, 50)))
    assert sm.marks_touched([a, b, c], (50, 0), (50, 400)) == (0, 1)
