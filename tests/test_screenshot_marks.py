"""스크린샷 표시의 순수 규칙 (Qt 없음)."""

import pathlib
import subprocess
import sys

import pytest

from yesoncheck import screenshot_marks as sm


def test_values():
    assert sm.TOOLS == ("move", "pencil", "rect", "ellipse", "line", "arrow")
    assert sm.DRAW_TOOLS == sm.TOOLS[1:]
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
