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


def test_text_moves_but_has_no_handles_and_no_resize():
    assert sm.move_mark(TEXT, 10, -5) == TEXT._replace(points=((110, 95), (170, 117)))
    assert sm.move_mark(TEXT, 10, -5).text == "컬러팝업"
    assert sm.handles(TEXT) == ()
    assert sm.hit_handle(TEXT, (100, 100)) is None
    assert sm.resize_mark(TEXT, "br", (300, 300)) is None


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
