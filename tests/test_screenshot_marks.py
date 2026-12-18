"""스크린샷 표시의 순수 규칙 (Qt 없음)."""

import pathlib
import subprocess
import sys

import pytest

from tests.shot_slot_errors import slot_errors  # noqa: F401 (autouse 픽스처 — Qt 슬롯에서 빠져나간 예외를 실패로)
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


# 도구 줄을 틀 너비에 맞춰 여러 줄로 (설계 §7.10) ----------------------------------------------------------------

B22 = (25, 22)
BAR_GROUPS = ([B22] * 7, [B22] * 5, [B22] * 3, [B22] * 7, [(60, 16)])     # 도구·색·굵기·동작·크기 글 — 지금 도구 줄과 같은 모양
GAP = 5


def row_of(layout):
    """항목마다 그 줄의 번호 (y로 가름)."""
    tops = sorted({r[1] for r in layout.rects})
    return [tops.index(r[1]) for r in layout.rects]


def assert_well_formed(groups, layout, width=None):
    """항목은 크기 그대로(높이는 그 줄 높이), 겹치지 않고, 차례대로(줄 안에서 왼쪽→오른쪽, 줄은 위→아래), 내용 크기 안."""
    sizes = [s for g in groups for s in g]
    assert len(layout.rects) == len(sizes)
    rows = row_of(layout)
    assert layout.rows == len(set(rows)) and rows == sorted(rows)
    for (x, y, w, h), (sw, sh) in zip(layout.rects, sizes):
        assert w == sw and h >= sh and x >= 0 and y >= 0
        assert x + w <= layout.size[0] and y + h <= layout.size[1]
    for a, b in zip(layout.rects, layout.rects[1:]):
        if a[1] == b[1]:
            assert a[0] + a[2] <= b[0]
        else:
            assert b[1] >= a[1] + a[3]
    if width is not None and all(w <= width for w, _ in sizes):
        assert layout.size[0] <= width


def test_wrap_toolbar_is_one_row_when_it_fits():
    natural = 22 * 25 + 60 + 4 * GAP
    layout = sm.wrap_toolbar(BAR_GROUPS, natural, GAP, 0)
    assert layout.rows == 1 and layout.size == (natural, 22)
    xs = [r[0] for r in layout.rects]
    assert xs[:8] == [0, 25, 50, 75, 100, 125, 150, 175 + GAP]               # 묶음 사이만 GAP
    assert layout.rects[-1] == (natural - 60, 0, 60, 22)                     # 크기 글은 끝, 줄 높이
    assert sm.wrap_toolbar(BAR_GROUPS, 10 ** 6, GAP, 0) == layout            # 넓어도 필요한 만큼만
    assert_well_formed(BAR_GROUPS, layout)


def test_wrap_toolbar_breaks_between_groups_first():
    natural = 22 * 25 + 60 + 4 * GAP
    layout = sm.wrap_toolbar(BAR_GROUPS, natural - 1, GAP, 0)
    assert row_of(layout) == [0] * 22 + [1]                                  # 크기 글만 다음 줄
    assert layout.size == (natural - 60 - GAP, 38) and layout.rects[-1] == (0, 22, 60, 16)     # 그 줄의 높이 = 크기 글
    layout = sm.wrap_toolbar(BAR_GROUPS, 7 * 25 + GAP + 5 * 25, GAP, 0)      # 도구+색이 딱 들어감
    assert row_of(layout) == [0] * 12 + [1] * 10 + [2]                       # 굵기+동작 255, 크기 글까지면 320 > 305
    assert_well_formed(BAR_GROUPS, layout, 7 * 25 + GAP + 5 * 25)
    layout = sm.wrap_toolbar(BAR_GROUPS, 7 * 25, GAP, 0)                      # 가장 긴 묶음(7)이 딱 — 묶음 안에서는 접지 않음
    assert row_of(layout) == [0] * 7 + [1] * 5 + [2] * 3 + [3] * 7 + [4]     # 색(125)+굵기(75)는 205 > 175
    assert_well_formed(BAR_GROUPS, layout, 7 * 25)


def test_wrap_toolbar_splits_a_group_only_when_it_alone_is_wider():
    layout = sm.wrap_toolbar(BAR_GROUPS, 150, GAP, 0)                         # 도구·동작(175)만 혼자 150보다 넓음
    assert row_of(layout) == [0] * 6 + [1] + [2] * 5 + [3] * 3 + [4] * 6 + [5] + [5]
    assert layout.rects[7][0] == 0                                           # 색 묶음은 새 줄 처음에서 (도구의 남은 하나 뒤가 아님)
    assert layout.rects[15][0] == 0                                          # 넓은 묶음은 새 줄에서 시작
    assert layout.rects[-1][0] == 25 + GAP                                   # 크기 글은 동작의 남은 하나 뒤
    assert_well_formed(BAR_GROUPS, layout, 150)


def test_wrap_toolbar_puts_an_item_wider_than_the_width_alone_on_its_row():
    groups = ([B22] * 2, [(90, 20)])
    layout = sm.wrap_toolbar(groups, 40, GAP, 0)
    assert row_of(layout) == [0, 1, 2] and layout.size == (90, 64)
    assert_well_formed(groups, layout)


def test_wrap_toolbar_rows_take_the_tallest_item_and_the_spacing():
    groups = ([(25, 22), (25, 30)], [(40, 16)])
    layout = sm.wrap_toolbar(groups, 70, GAP, 2)                             # 25 + 2 + 25 = 52, 크기 글까지면 97 > 70
    assert layout.rects == ((0, 0, 25, 30), (27, 0, 25, 30), (0, 32, 40, 16))
    assert layout.size == (52, 48)


def brute_min_width(groups, gap, spacing, max_rows):
    natural = sm.wrap_toolbar(groups, 10 ** 6, gap, spacing).size[0]
    return next(w for w in range(1, natural + 1) if sm.wrap_toolbar(groups, w, gap, spacing).rows <= max_rows)


@pytest.mark.parametrize("groups", [
    BAR_GROUPS,
    ([B22] * 7, [B22] * 5, [B22] * 3, [B22] * 7, [(140, 16)]),               # 넓은 크기 글
    ([(30, 22)] * 7, [(26, 22)] * 5, [(26, 22)] * 3, [(30, 22)] * 7, [(55, 18)]),
    ([(17, 10), (3, 10)], [(40, 10)], [(9, 10)] * 4, [(33, 10), (2, 10)]),
])
@pytest.mark.parametrize("max_rows", [1, 2, 3])
def test_toolbar_min_width_is_the_narrowest_width_within_max_rows(groups, max_rows):
    width = sm.toolbar_min_width(groups, GAP, 1, max_rows)
    assert width == brute_min_width(groups, GAP, 1, max_rows)
    assert sm.wrap_toolbar(groups, width, GAP, 1).rows <= max_rows


def test_toolbar_layout_uses_the_frame_width_or_else_the_min_width():
    natural = 22 * 25 + 60 + 4 * GAP
    assert sm.toolbar_layout(BAR_GROUPS, 2000, GAP, 0, 3) == sm.wrap_toolbar(BAR_GROUPS, natural, GAP, 0)    # 한 줄 — 지금처럼
    narrow = sm.toolbar_layout(BAR_GROUPS, 400, GAP, 0, 3)
    assert narrow == sm.wrap_toolbar(BAR_GROUPS, 400, GAP, 0) and narrow.rows <= 3 and narrow.size[0] <= 400
    least = sm.toolbar_min_width(BAR_GROUPS, GAP, 0, 3)
    for width in (least - 1, 200, 100, 1):                                   # 3줄에 안 드는 틀 — 최소 너비로 (틀보다 넓음)
        layout = sm.toolbar_layout(BAR_GROUPS, width, GAP, 0, 3)
        assert layout == sm.wrap_toolbar(BAR_GROUPS, least, GAP, 0) and layout.rows <= 3
    assert sm.toolbar_layout(BAR_GROUPS, least, GAP, 0, 3).rows <= 3


def test_note_place_beside_the_toolbar_never_on_it_and_inside_the_screen():
    bar = (100, 306, 240, 30)                                                   # (x, y, w, h) — 도구 줄은 이미 놓였음
    assert sm.note_place(bar, (120, 30), (800, 600), 0) == (340, 306)         # 같은 줄 오른쪽
    clamped = (560, 306, 240, 30)                                             # 화면 오른쪽 끝에 맞춰 놓인 도구 줄
    assert sm.note_place(clamped, (120, 30), (800, 600), 0) == (440, 306)     # 오른쪽 자리가 없으면 같은 줄 왼쪽
    assert sm.note_place(clamped, (120, 30), (800, 600), 2) == (438, 306)
    wide = (100, 306, 600, 30)
    assert sm.note_place(wide, (300, 30), (800, 600), 0) == (100, 336)        # 양옆 모두 안 되면 아래 (x는 도구 줄 왼쪽)
    assert sm.note_place((400, 306, 400, 30), (500, 30), (800, 600), 0) == (300, 336)   # 아래 — 화면 안으로 밂
    bottom = (100, 570, 600, 30)
    assert sm.note_place(bottom, (300, 30), (800, 600), 0) == (100, 540)      # 아래도 안 되면 위
    tall = (0, 100, 300, 30)
    assert sm.note_place(tall, (400, 60), (800, 600), 0) == (300, 100)        # 같은 줄이어도 높이가 화면 안이면 됨
    assert sm.note_place((0, 560, 300, 30), (400, 60), (800, 600), 0) == (0, 500)     # 같은 줄이면 아래로 넘침 → 위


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


# 지우개 (Task 10 C → Task 11 B: 지나간 부분만) -----------------------------------------------------

def test_eraser_values_and_keys():
    assert sm.ERASE_RADIUS == {2: 6, 4: 10, 8: 16} and sm.ERASE_STEP == 2 and sm.ELLIPSE_ERASE_STEPS == 180
    assert set(sm.ERASE_RADIUS) == set(sm.WIDTHS)
    assert not hasattr(sm, "ERASE_REACH") and not hasattr(sm, "marks_touched")
    assert sm.KEY_TOOLS["7"] == "eraser" and len(sm.KEY_TOOLS) == 7
    assert sm.check_style(sm.Style("eraser", "#ff3333", 4)).tool == "eraser"
    with pytest.raises(ValueError, match="eraser"):
        sm.finish(sm.Style("eraser", "#ff3333", 4), [(0, 0), (9, 9)])


def test_erase_cuts_a_line_in_two():
    line = M("line", "#ff3333", 2, ((0, 0), (100, 0)))
    out = sm.erase_marks([line], (50, -20), (50, 20), 6)          # 세로로 가로지름 — 닿음 = 6 + 1 = 7
    assert out is not None and len(out) == 2 and all(m.tool == "pencil" and m[1:3] == line[1:3] for m in out)
    left, right = out
    assert left.points[0] == (0, 0) and left.points[-1][0] < 43 and left.points[-1][0] >= 41      # x <= 43 - 간격 안
    assert right.points[-1] == (100, 0) and right.points[0][0] > 57 and right.points[0][0] <= 59
    assert all(y == 0 for _, y in left.points + right.points)


def test_erase_leaves_untouched_marks_as_they_are():
    line = M("line", "#ff3333", 2, ((0, 0), (100, 0)))
    rect = M("rect", "#ffcc00", 4, ((200, 200), (300, 260)))
    assert sm.erase_marks([line, rect], (50, 40), (60, 40), 6) is None          # 아무것도 안 닿음
    out = sm.erase_marks([line, rect], (50, -20), (50, 20), 6)
    assert out[-1] is rect                                                      # 안 닿은 표시는 같은 객체
    assert sm.erase_marks([rect], (250, 230), (251, 231), 6) is None            # 사각형 안쪽 빈 곳


def test_erase_keeps_the_stacking_place_of_the_pieces():
    a = M("line", "#ff3333", 2, ((0, 100), (100, 100)))
    b = M("line", "#33cc66", 2, ((0, 0), (100, 0)))
    c = M("line", "#33aaff", 2, ((0, 200), (100, 200)))
    out = sm.erase_marks([a, b, c], (50, -20), (50, 20), 6)
    assert out[0] is a and out[-1] is c and [m.color for m in out] == ["#ff3333", "#33cc66", "#33cc66", "#33aaff"]


def test_erase_a_rectangle_side_keeps_one_open_piece():
    rect = M("rect", "#ffcc00", 2, ((0, 0), (100, 60)))
    out = sm.erase_marks([rect], (50, -20), (50, 20), 6)          # 위 변의 가운데만
    assert len(out) == 1 and out[0].tool == "pencil"              # 닫힌 둘레는 시작점에서 끊기지 않음 → 조각 하나
    xs = [p[0] for p in out[0].points if p[1] == 0]
    assert min(xs) == 0 and max(xs) == 100 and not any(43 < x < 57 for x in xs)


def test_erase_removes_what_is_wholly_inside_and_dots():
    small = M("line", "#ff3333", 2, ((48, 0), (52, 0)))
    dot = M("pencil", "#ff3333", 4, ((50, 3),))
    far = M("pencil", "#ff3333", 4, ((200, 200),))
    assert sm.erase_marks([small, dot, far], (50, 0), (50, 0), 6) == (far,)     # a == b — 원 하나
    assert sm.erase_marks([far], (50, 0), (50, 0), 6) is None


def test_erase_follows_a_fast_long_move():
    pen = M("pencil", "#ff3333", 2, tuple((x, 50) for x in range(0, 201, 40)))   # 점이 40px씩 — 성긴 획
    out = sm.erase_marks([pen], (100, 0), (100, 100), 6)                         # 점 사이를 가로지름
    assert out is not None and len(out) == 2
    assert out[0].points[-1][0] < 93 + 2 and out[1].points[0][0] > 107 - 2       # 잘린 끝이 지우개 가장자리에서 간격 안


def test_erase_keeps_the_original_points_of_a_stroke():
    pen = M("pencil", "#ff3333", 2, ((0, 0), (13, 7), (31, 2), (200, 0)))
    out = sm.erase_marks([pen], (150, -20), (150, 20), 6)
    assert out[0].points[:3] == pen.points[:3]                                   # 원래 점은 그대로 남음


def test_erase_shape_pieces_become_pencil_and_untouched_shape_stays_a_shape():
    ell = M("ellipse", "#33aaff", 4, ((0, 0), (100, 60)))
    arrow = M("arrow", "#ff3333", 4, ((300, 0), (400, 0)))
    out = sm.erase_marks([ell, arrow], (50, -20), (50, 20), 6)                   # 타원의 위쪽만
    assert out[-1] is arrow and out[-1].tool == "arrow"
    assert all(m.tool == "pencil" and m.color == "#33aaff" and m.width == 4 for m in out[:-1])


def test_outlines_shapes():
    assert sm.outlines(M("line", "#ff3333", 2, ((0, 0), (10, 0)))) == (((0, 0), (10, 0)),)
    r = sm.outlines(M("rect", "#ff3333", 2, ((0, 0), (10, 6))))
    assert len(r) == 1 and r[0][0] == r[0][-1] and len(r[0]) == 5
    e = sm.outlines(M("ellipse", "#ff3333", 2, ((0, 0), (100, 60))))
    assert len(e) == 1 and len(e[0]) == sm.ELLIPSE_ERASE_STEPS + 1 and e[0][0] == e[0][-1]
    assert len(sm.outlines(M("arrow", "#ff3333", 4, ((0, 0), (100, 0))))) == 2
    assert sm.outlines(PEN) == (PEN.points,)


def test_hit_mark_box_prefilter_keeps_the_edge_values():
    """둘레 상자(굵기 포함)를 GRAB + 굵기/2만큼 넓힌 밖이면 건너뜀 — 선 끝 바깥의 경계는 지금과 같음."""
    line = M("line", "#ff3333", 2, ((100, 100), (200, 100)))                     # 닿음 7, 굵기 포함 상자 x 99..201 → 넓힌 상자 92..208
    assert sm.hit_mark([line], (207, 100)) == 0                                  # 끝에서 7 (넓힌 상자 안)
    assert sm.hit_mark([line], (100, 93)) == 0                                   # 위로 7
    assert sm.hit_mark([line], (100, 92)) is None
    assert sm.hit_mark([line], (208, 100)) is None


# 수정 문구 — 글자 표시 (Task 14) ---------------------------------------------------------------

TEXT = sm.Mark("text", "#ff3333", 4, ((100, 100), (160, 122)), text="컬러팝업")


def test_phrases_are_the_twelve_in_order():
    assert sm.PHRASES == ("컬러팝업", "레그수정", "DX처리", "효과빠짐", "톤 빠짐", "하이라이트 빠짐", "그림자 빠짐",
                          "이지인아웃추가", "카메라팬수정", "멀티팬", "바이팩", "렌더링에러")
    assert isinstance(sm.PHRASES, tuple)


def test_text_values_and_text_is_not_a_tool():
    assert sm.TEXT_SIZE == {2: 16, 4: 22, 8: 32} and sm.TEXT_GAP == 6
    assert "text" not in sm.TOOLS and "text" not in sm.DRAW_TOOLS and "text" not in sm.KEY_TOOLS.values()


def test_mark_text_defaults_to_empty():
    assert sm.Mark("pencil", "#ff3333", 4, ((1, 1),)).text == ""
    assert TEXT.text == "컬러팝업"


def test_place_text_normal_place():
    assert sm.place_text((200, 150), (60, 20), (100, 100, 300, 200)) == ((206, 140), (266, 160))


def test_place_text_pushes_left_when_the_right_overflows():
    assert sm.place_text((380, 150), (60, 20), (100, 100, 300, 200)) == ((340, 140), (400, 160))


def test_place_text_pushes_up_when_the_bottom_overflows():
    assert sm.place_text((200, 295), (60, 20), (100, 100, 300, 200)) == ((206, 280), (266, 300))


def test_place_text_never_goes_above_or_left_of_the_frame():
    assert sm.place_text((200, 101), (60, 20), (100, 100, 300, 200)) == ((206, 100), (266, 120))
    assert sm.place_text((200, 150), (400, 300), (100, 100, 300, 200)) == ((100, 100), (500, 400))


def test_text_bounds_touches_and_dirty_rect_cover_the_box():
    x, y, w, h = sm.bounds(TEXT)
    assert x <= 100 and y <= 100 and x + w >= 160 and y + h >= 122
    assert x >= 100 - 3 and x + w <= 160 + 3                 # 테두리 폭만큼만 넓음
    assert sm.touches(TEXT, (150, 110, 5, 5))
    assert not sm.touches(TEXT, (200, 200, 10, 10))
    rx, ry, rw, rh = sm.mark_rect(TEXT)
    assert rx <= x and ry <= y and rx + rw >= x + w and ry + rh >= y + h


def test_text_hit_inside_the_box_and_near_it_but_not_far():
    assert sm.hit_mark([TEXT], (130, 111)) == 0                # 상자 한가운데
    assert sm.hit_mark([TEXT], (100 - sm.GRAB, 111)) == 0
    assert sm.hit_mark([TEXT], (130, 122 + sm.GRAB + 4)) is None
    assert sm.hit_mark([TEXT], (300, 300)) is None


def test_text_moves_and_has_four_corner_handles():
    """Task 15 — 글자 표시에도 손잡이 넷(상자의 네 모서리). Task 14의 '손잡이·크기 바꾸기 없음'을 바꿈."""
    assert sm.move_mark(TEXT, 10, -5) == TEXT._replace(points=((110, 95), (170, 117)))
    assert sm.move_mark(TEXT, 10, -5).text == "컬러팝업"
    corners = (("tl", (100, 100)), ("tr", (160, 100)), ("bl", (100, 122)), ("br", (160, 122)))
    assert sm.handles(TEXT) == corners
    assert sm.handles(TEXT._replace(points=((160, 122), (100, 100)))) == corners       # 저장된 차례와 무관
    assert sm.hit_handle(TEXT, (100, 100)) == "tl"
    assert sm.hit_handle(TEXT, (160 + sm.HANDLE_GRAB, 122 - sm.HANDLE_GRAB)) == "br"
    assert sm.hit_handle(TEXT, (130, 111)) is None                                    # 상자 한가운데는 손잡이가 아님
    assert sm.hit_handle(TEXT, (160 + sm.HANDLE_GRAB + 1, 122)) is None


# 글자 크기 바꾸기 (Task 15) — 맞은편 고정·비율 유지·뒤집지 않음·바닥 TEXT_MIN_HEIGHT ----------------------------

def box_of(mark):
    (x0, y0), (x1, y1) = mark.points
    return (x0, y0, x1, y1)


def test_text_min_height_value():
    assert sm.TEXT_MIN_HEIGHT == 10


@pytest.mark.parametrize("handle, point, expected", [
    ("br", (220, 144), (100, 100, 220, 144)),       # 맞은편 tl (100, 100)
    ("tl", (40, 78), (40, 78, 160, 122)),           # 맞은편 br (160, 122)
    ("tr", (220, 78), (100, 78, 220, 122)),         # 맞은편 bl (100, 122)
    ("bl", (40, 144), (40, 100, 160, 144)),         # 맞은편 tr (160, 100)
])
def test_text_resize_keeps_the_opposite_corner_and_doubles(handle, point, expected):
    resized = sm.resize_mark(TEXT, handle, point)
    assert box_of(resized) == pytest.approx(expected, abs=1e-9)
    assert resized._replace(points=TEXT.points) == TEXT                     # 글·색·굵기는 그대로
    ox, oy = dict(sm.handles(TEXT))[{"tl": "br", "tr": "bl", "bl": "tr", "br": "tl"}[handle]]
    assert dict(sm.handles(resized))[{"tl": "br", "tr": "bl", "bl": "tr", "br": "tl"}[handle]] == (ox, oy)   # 맞은편 고정(정확히)


@pytest.mark.parametrize("handle", sm.BOX_HANDLES)
@pytest.mark.parametrize("point", [(0, 0), (37, 151), (290, 101), (131, 400), (161, 123), (99, 99), (500, 20)])
def test_text_resize_keeps_the_ratio_and_the_opposite_corner(handle, point):
    resized = sm.resize_mark(TEXT, handle, point)
    x0, y0, x1, y1 = box_of(resized)
    assert x1 > x0 and y1 > y0                                                  # 뒤집지 않음 (왼쪽 위, 오른쪽 아래)
    assert abs((x1 - x0) / (y1 - y0) - 60 / 22) <= 1e-9                         # 가로:세로가 원래와 같음
    assert y1 - y0 >= sm.TEXT_MIN_HEIGHT - 1e-9
    opposite = {"tl": "br", "tr": "bl", "bl": "tr", "br": "tl"}[handle]
    assert dict(sm.handles(resized))[opposite] == dict(sm.handles(TEXT))[opposite]


def test_text_resize_takes_the_larger_of_the_two_drags():
    assert box_of(sm.resize_mark(TEXT, "br", (190, 122))) == pytest.approx((100, 100, 190, 133), abs=1e-9)   # 가로로만 1.5배
    assert box_of(sm.resize_mark(TEXT, "br", (160, 166))) == pytest.approx((100, 100, 280, 166), abs=1e-9)   # 세로로만 3배
    assert box_of(sm.resize_mark(TEXT, "br", (250, 130))) == pytest.approx((100, 100, 250, 155), abs=1e-9)   # 가로 2.5 > 세로 1.36
    assert box_of(sm.resize_mark(TEXT, "tl", (130, 34))) == pytest.approx((-80, 34, 160, 122), abs=1e-9)     # 세로 4배 > 가로 0.5


def test_text_resize_can_grow_large():
    assert box_of(sm.resize_mark(TEXT, "br", (700, 320))) == pytest.approx((100, 100, 700, 320), abs=1e-9)   # 10배


def test_text_resize_past_the_opposite_corner_stops_at_the_minimum_height_without_flipping():
    floor_w = sm.TEXT_MIN_HEIGHT * 60 / 22
    assert box_of(sm.resize_mark(TEXT, "br", (50, 50))) == pytest.approx((100, 100, 100 + floor_w, 110), abs=1e-9)
    assert box_of(sm.resize_mark(TEXT, "br", (100, 100))) == pytest.approx((100, 100, 100 + floor_w, 110), abs=1e-9)
    assert box_of(sm.resize_mark(TEXT, "tl", (300, 300))) == pytest.approx((160 - floor_w, 112, 160, 122), abs=1e-9)
    assert box_of(sm.resize_mark(TEXT, "tr", (0, 400))) == pytest.approx((100, 112, 100 + floor_w, 122), abs=1e-9)
    assert box_of(sm.resize_mark(TEXT, "bl", (400, 0))) == pytest.approx((160 - floor_w, 100, 160, 110), abs=1e-9)


def test_text_smaller_than_the_minimum_stops_at_its_own_height():
    small = sm.Mark("text", "#ff3333", 2, ((100, 100), (124, 108)), text="DX")      # 높이 8 < TEXT_MIN_HEIGHT
    assert box_of(sm.resize_mark(small, "br", (90, 90))) == pytest.approx((100, 100, 124, 108), abs=1e-9)    # 커지지 않음
    assert box_of(sm.resize_mark(small, "br", (112, 104))) == pytest.approx((100, 100, 124, 108), abs=1e-9)
    assert box_of(sm.resize_mark(small, "br", (148, 116))) == pytest.approx((100, 100, 148, 116), abs=1e-9)  # 키우기는 됨


def test_text_resize_never_returns_none_and_refuses_unknown_handles():
    for point in ((0, 0), (100, 100), (160, 122), (10000, 10000)):
        assert sm.resize_mark(TEXT, "br", point) is not None
    for handle in ("start", "end", "middle"):
        with pytest.raises(ValueError, match=handle):
            sm.resize_mark(TEXT, handle, (200, 200))


def test_text_resize_ignores_the_stored_order_of_the_corners():
    flipped = TEXT._replace(points=((160, 122), (100, 100)))
    assert sm.resize_mark(flipped, "br", (220, 144)) == sm.resize_mark(TEXT, "br", (220, 144))


def test_eraser_takes_a_touched_text_whole():
    assert sm.erase_marks([TEXT], (130, 140), (130, 140), 18) == ()       # 상자 아래 18 — 닿음
    assert sm.erase_marks([TEXT], (80, 90), (200, 90), 10) == ()           # 선분이 상자 위 10 — 닿음
    assert sm.erase_marks([TEXT], (40, 0), (240, 250), 1) == ()            # 상자를 가로지름 (끝점은 밖)


def test_eraser_leaves_an_untouched_text_as_the_same_object():
    assert sm.erase_marks([TEXT], (130, 140), (130, 140), 17) is None     # 상자 아래 18 — 안 닿음
    stroke = sm.Mark("pencil", "#ff3333", 4, ((0, 300), (100, 300)))
    after = sm.erase_marks([TEXT, stroke], (50, 300), (50, 300), 6)
    assert after[0] is TEXT
    assert len(after) == 3 and all(m.tool == "pencil" for m in after[1:])   # 다른 표시는 지금처럼 조각
