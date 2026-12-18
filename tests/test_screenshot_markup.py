"""스크린샷 표시 그리기 — 화면(paint_marks)과 그림(draw_marks_on_image)이 같은 그리기 코드, 표시 묶음(MarkLayer)."""

import numpy as np
import pytest
from PyQt5.QtGui import QColor, QImage, QPainter, QTransform

from tests.shot_slot_errors import slot_errors  # noqa: F401 (autouse 픽스처 — Qt 슬롯에서 빠져나간 예외를 실패로)
from yesoncheck import screenshot_marks as sm
from yesoncheck import screenshot_markup as markup

RED = (255, 51, 51)


def solid(w, h, color="#1e78c8"):
    image = QImage(w, h, QImage.Format_RGB32)
    image.fill(QColor(color))
    assert image.devicePixelRatio() == 1.0
    return image


def rgb(image, x, y):
    c = image.pixelColor(x, y)
    return (c.red(), c.green(), c.blue())


def as_rgb_array(image):
    """(높이, 너비, 3) uint8 — R, G, B."""
    conv = image.convertToFormat(QImage.Format_ARGB32)
    bits = conv.constBits()
    bits.setsize(conv.byteCount())
    raw = np.frombuffer(bits, np.uint8).reshape(conv.height(), conv.bytesPerLine())
    data = raw[:, : conv.width() * 4].reshape(conv.height(), conv.width(), 4)
    return data[..., 2::-1].astype(int)


def painted(image, color, tolerance=40):
    diff = np.abs(as_rgb_array(image) - np.array(color))
    return diff.max(axis=2) <= tolerance


def image_bytes(image):
    bits = image.constBits()
    bits.setsize(image.byteCount())
    return bytes(bits)


def centroid(mask):
    ys, xs = np.nonzero(mask)
    assert len(xs) > 0
    return xs.mean(), ys.mean()


def hex_rgb(color):
    c = QColor(color)
    return (c.red(), c.green(), c.blue())


def test_empty_marks_leave_the_image_untouched(qapp):
    image = solid(200, 100)
    before = image_bytes(image)
    assert markup.draw_marks_on_image(image, [], (10, 10, 200, 100)) == 0
    assert image_bytes(image) == before


@pytest.mark.parametrize("scale", [1.0, 2.0, 1.5])
def test_line_lands_at_scaled_place_with_scaled_width(qapp, scale):
    rect = (100, 50, 200, 100)                      # 전역 논리
    image = solid(int(200 * scale), int(100 * scale))
    mark = sm.Mark("line", "#ff3333", 4, ((150, 60), (150, 140)))     # 영역 안 x=50의 세로 선
    assert markup.draw_marks_on_image(image, [mark], rect) == 1
    row = painted(image, RED)[int(50 * scale)]      # 선을 가로지르는 한 줄
    xs = np.flatnonzero(row)
    assert abs(xs.mean() - 50 * scale) <= 1.0       # 자리
    assert abs(len(xs) - 4 * scale) <= 2            # 굵기
    assert rgb(image, 5, 5) == (30, 120, 200)       # 표시 밖은 그대로


def test_marks_outside_the_rect_are_not_drawn_or_counted(qapp):
    image = solid(200, 100)
    inside = sm.Mark("rect", "#ff3333", 2, ((120, 60), (160, 90)))
    outside = sm.Mark("rect", "#ff3333", 2, ((900, 900), (950, 950)))
    assert markup.draw_marks_on_image(image, [inside, outside], (100, 50, 200, 100)) == 1


def test_only_outside_marks_leave_the_image_untouched(qapp):
    image = solid(200, 100)
    before = image_bytes(image)
    outside = sm.Mark("line", "#ff3333", 4, ((900, 900), (950, 950)))
    assert markup.draw_marks_on_image(image, [outside], (100, 50, 200, 100)) == 0
    assert image_bytes(image) == before


@pytest.mark.parametrize("scale", [1.0, 2.0, 1.5])
def test_mark_crossing_the_edge_is_clipped_to_the_image(qapp, scale):
    image = solid(int(200 * scale), int(100 * scale))
    # 영역(100, 50, 200, 100) 밖 왼쪽에서 시작해 안쪽 x=50까지 뻗은 가로 선
    mark = sm.Mark("line", "#ff3333", 4, ((-500, 100), (150, 100)))
    assert markup.draw_marks_on_image(image, [mark], (100, 50, 200, 100)) == 1
    mask = painted(image, RED)
    xs = np.flatnonzero(mask[int(50 * scale)])
    assert xs.min() == 0                            # 왼쪽 가장자리까지 그려짐
    assert xs.max() <= 52 * scale + 1               # 끝점(50) 너머로는 굵기의 반까지만
    assert not mask[:, int(60 * scale):].any()


def test_non_uniform_scale_puts_marks_at_the_computed_place(qapp):
    rect = (0, 0, 201, 101)
    image = solid(302, 152)                         # 가로 1.5025, 세로 1.5050
    sx, sy = 302 / 201, 152 / 101
    marks = [sm.Mark("line", "#ff3333", 2, ((100, 10), (100, 90))),
             sm.Mark("line", "#33aaff", 2, ((10, 50), (190, 50)))]
    assert markup.draw_marks_on_image(image, marks, rect) == 2
    xs = np.flatnonzero(painted(image, RED)[int(30 * sy)])
    assert abs(xs.mean() + 0.5 - 100 * sx) <= 1.0
    ys = np.flatnonzero(painted(image, hex_rgb("#33aaff"))[:, int(30 * sx)])
    assert abs(ys.mean() + 0.5 - 50 * sy) <= 1.0


def test_image_with_device_pixel_ratio_is_refused(qapp):
    image = solid(400, 200)
    image.setDevicePixelRatio(2.0)
    mark = sm.Mark("line", "#ff3333", 4, ((150, 60), (150, 140)))
    with pytest.raises(ValueError):
        markup.draw_marks_on_image(image, [mark], (100, 50, 200, 100))


@pytest.mark.parametrize("scale", [1.0, 2.0, 1.5])
def test_screen_and_picture_agree(qapp, scale):
    """화면(논리 1배)에 그린 것(paint_marks, origin = 화면 왼쪽 위, clip = 틀)과 그 배율의 그림에 그려 넣은 것의
    무게 중심이 1px 안 — 그림 좌표 ÷ 배율로 견줌."""
    origin = (40, 20)                               # 화면의 전역 왼쪽 위
    rect = (100, 50, 200, 100)                      # 틀 (전역)
    marks = [
        sm.Mark("pencil", "#ff3333", 4, ((120, 70), (140, 90), (170, 80), (190, 120))),
        sm.Mark("rect", "#ffcc00", 2, ((200, 60), (260, 110))),
        sm.Mark("ellipse", "#33cc66", 8, ((110, 100), (180, 140))),
        sm.Mark("arrow", "#33aaff", 4, ((220, 130), (290, 70))),
        sm.Mark("line", "#ffffff", 2, ((50, 30), (400, 200))),   # 틀 밖으로 뻗음
    ]
    screen = solid(500, 300)
    painter = QPainter(screen)
    try:
        markup.paint_marks(painter, marks, origin, rect)
    finally:
        painter.end()
    lx, ly = rect[0] - origin[0], rect[1] - origin[1]
    screen_part = screen.copy(lx, ly, rect[2], rect[3])

    picture = solid(int(rect[2] * scale), int(rect[3] * scale))
    assert markup.draw_marks_on_image(picture, marks, rect) == len(marks)

    for mark in marks:
        color = hex_rgb(mark.color)
        sx, sy = centroid(painted(screen_part, color))
        px, py = centroid(painted(picture, color))
        px, py = (px + 0.5) / scale - 0.5, (py + 0.5) / scale - 0.5   # 픽셀 가운데로 견줌
        assert abs(sx - px) <= 1.0 and abs(sy - py) <= 1.0, mark.tool
    # 틀 밖(화면)에는 그리지 않음
    outside = painted(screen, hex_rgb("#ffffff"))
    outside[ly:ly + rect[3], lx:lx + rect[2]] = False
    assert not outside.any()


TOOL_MARKS = {
    "pencil": sm.Mark("pencil", "#ffcc00", 4, ((30, 30), (60, 50), (90, 40), (120, 70))),
    "rect": sm.Mark("rect", "#33cc66", 4, ((30, 20), (150, 80))),
    "ellipse": sm.Mark("ellipse", "#33aaff", 4, ((30, 20), (150, 80))),
    "line": sm.Mark("line", "#ff3333", 4, ((20, 20), (170, 80))),
    "arrow": sm.Mark("arrow", "#ffffff", 4, ((20, 80), (170, 20))),
}


@pytest.mark.parametrize("tool", ["pencil", "rect", "ellipse", "line", "arrow"])
def test_every_tool_paints_in_its_colour(qapp, tool):
    mark = TOOL_MARKS[tool]
    image = solid(200, 100)
    assert markup.draw_marks_on_image(image, [mark], (0, 0, 200, 100)) == 1
    color = hex_rgb(mark.color)
    exact = painted(image, color, tolerance=0)
    assert exact.sum() > 20                         # 그 색 그대로인 픽셀이 생김
    # 바탕이 아닌 픽셀 중 가장 많은 색이 표시 색 (나머지는 안티앨리어싱 가장자리)
    data = as_rgb_array(image)
    changed = data[~painted(image, (30, 120, 200), tolerance=0)]
    colours, counts = np.unique(changed, axis=0, return_counts=True)
    assert tuple(colours[counts.argmax()]) == color


@pytest.mark.parametrize("scale", [1.0, 2.0, 1.5])
def test_pencil_single_point_is_a_filled_dot_of_the_width(qapp, scale):
    image = solid(int(100 * scale), int(100 * scale))
    mark = sm.Mark("pencil", "#ff3333", 8, ((50, 50),))
    assert markup.draw_marks_on_image(image, [mark], (0, 0, 100, 100)) == 1
    mask = painted(image, RED)
    c = int(50 * scale)
    assert abs(np.flatnonzero(mask[c]).size - 8 * scale) <= 2
    assert abs(np.flatnonzero(mask[:, c]).size - 8 * scale) <= 2
    assert mask[c, c]                               # 가운데까지 채움
    cx, cy = centroid(mask)
    assert abs(cx + 0.5 - 50 * scale) <= 1 and abs(cy + 0.5 - 50 * scale) <= 1


def test_pencil_repeated_single_point_is_a_dot_too(qapp):
    image = solid(100, 100)
    mark = sm.Mark("pencil", "#ff3333", 8, ((50, 50), (50, 50)))
    markup.draw_marks_on_image(image, [mark], (0, 0, 100, 100))
    assert 6 <= np.flatnonzero(painted(image, RED)[50]).size <= 10


def test_arrow_has_a_head(qapp):
    def count_near_end(tool):
        image = solid(200, 100)
        mark = sm.Mark(tool, "#ff3333", 4, ((20, 50), (150, 50)))
        markup.draw_marks_on_image(image, [mark], (0, 0, 200, 100))
        return painted(image, RED)[30:71, 120:161].sum()

    assert count_near_end("arrow") > count_near_end("line") + 20


def test_paint_marks_restores_the_painter(qapp):
    image = solid(200, 100)
    painter = QPainter(image)
    try:
        painter.translate(3, 4)
        before = QTransform(painter.transform())
        assert not painter.hasClipping()
        hints = painter.renderHints()
        pen = painter.pen()
        marks = [TOOL_MARKS["rect"], TOOL_MARKS["arrow"]]
        markup.paint_marks(painter, marks, (5, 5), (0, 0, 120, 80))
        assert painter.transform() == before
        assert not painter.hasClipping()
        assert painter.renderHints() == hints
        assert painter.pen() == pen
    finally:
        painter.end()


def test_paint_marks_restores_the_painter_when_drawing_fails(qapp):
    image = solid(200, 100)
    painter = QPainter(image)
    try:
        painter.translate(3, 4)
        before = QTransform(painter.transform())
        bad = sm.Mark("nope", "#ff3333", 4, ((10, 10), (50, 50)))   # 모르는 도구 — 직접 만듦 ("text"는 이제 글자 표시)
        with pytest.raises(ValueError):
            markup.paint_marks(painter, [TOOL_MARKS["rect"], bad], (0, 0), (0, 0, 120, 80))
        assert painter.transform() == before
        assert not painter.hasClipping()
    finally:
        painter.end()


def test_paint_marks_draws_nothing_outside_clip(qapp):
    image = solid(200, 100)
    painter = QPainter(image)
    try:
        markup.paint_marks(painter, [TOOL_MARKS["line"]], (0, 0), (0, 0, 60, 100))
    finally:
        painter.end()
    mask = painted(image, RED)
    assert mask[:, :60].any()
    assert not mask[:, 60:].any()


# MarkLayer

def test_layer_draws_a_pencil_stroke_and_reports_dirty_rects(qapp):
    layer = markup.MarkLayer(sm.Style("pencil", "#ff3333", 4))
    layer.press((10, 10)); assert layer.drawing
    d = layer.move((30, 10)); assert d is not None and d[0] <= 10 and d[0] + d[2] >= 30
    layer.release((30, 10))
    assert not layer.drawing and len(layer.marks) == 1 and layer.marks[0].tool == "pencil"


def test_restore_mapped_moves_each_shared_mark_once():
    """되돌리기 기록의 단계들은 같은 Mark 객체를 함께 씀 — restore_mapped는 한 번 부를 때 객체마다 한 번만 옮김(fn은 서로 다른 점마다
    한 번 — 단계 수 × 점이 아님: 획이 많을 때 따라가기 한 번이 표시 수의 제곱으로 느려지지 않게). 옮긴 표시·기록은 그대로이고 함께 쓰던
    객체는 옮긴 뒤에도 함께 씀."""
    layer = markup.MarkLayer(sm.Style("pencil", "#ff3333", 4))
    for i in range(6):
        layer.press((10, 10 + 20 * i))
        for j in range(1, 5):
            layer.move((10 + 10 * j, 10 + 20 * i))
        layer.release((60, 10 + 20 * i))
    marks, history = layer.snapshot()
    assert len(history) == 6 and history[-1][0] is marks[0]         # 기록 단계가 표시 객체를 함께 씀
    calls = []

    def fn(x, y):
        calls.append((x, y))
        return (x + 3, y + 4)

    def shifted(mark):
        return mark._replace(points=tuple((x + 3, y + 4) for x, y in mark.points))

    layer.restore_mapped((marks, history), fn)
    assert len(calls) == sum(len(m.points) for m in marks)
    moved_marks, moved_history = layer.snapshot()
    assert list(moved_marks) == [shifted(m) for m in marks]
    assert moved_history == tuple(tuple(shifted(m) for m in step) for step in history)
    assert all(a is b for a, b in zip(moved_history[-1], moved_marks))


def test_layer_pencil_move_below_step_reports_nothing():
    layer = markup.MarkLayer(sm.Style("pencil", "#ff3333", 4))
    layer.press((10, 10))
    assert layer.move((10.3, 10.2)) is None


def test_layer_shape_move_covers_old_and_new_shape():
    layer = markup.MarkLayer(sm.Style("rect", "#ff3333", 4))
    layer.press((10, 10))
    layer.move((200, 150))
    d = layer.move((50, 40))
    x, y, w, h = d
    assert x <= 10 and y <= 10 and x + w >= 200 and y + h >= 150   # 앞 모양까지
    r = layer.release((60, 50))
    assert r is not None and r[0] + r[2] >= 60 and r[1] + r[3] >= 50
    assert layer.marks == [sm.Mark("rect", "#ff3333", 4, ((10, 10), (60, 50)))]


def test_layer_release_covers_the_last_moved_shape_when_dropping_it():
    layer = markup.MarkLayer(sm.Style("rect", "#ff3333", 4))
    layer.press((10, 10))
    layer.move((200, 150))
    x, y, w, h = layer.release((12, 11))            # 너무 작아 버림 — 화면의 큰 옛 모양은 지워야 함
    assert layer.marks == []
    assert x <= 10 and y <= 10 and x + w >= 200 and y + h >= 150


def test_layer_release_elsewhere_covers_old_and_new_end():
    layer = markup.MarkLayer(sm.Style("ellipse", "#ff3333", 4))
    layer.press((10, 10))
    layer.move((200, 150))
    x, y, w, h = layer.release((60, 40))
    assert layer.marks == [sm.Mark("ellipse", "#ff3333", 4, ((10, 10), (60, 40)))]
    assert x <= 10 and y <= 10 and x + w >= 200 and y + h >= 150


def test_setting_the_same_style_value_keeps_the_stroke():
    layer = markup.MarkLayer(sm.Style("pencil", "#ff3333", 4))
    layer.press((10, 10)); layer.move((40, 40))
    assert layer.set_tool("pencil") is None
    assert layer.set_color("#ff3333") is None
    assert layer.set_width(4) is None
    assert layer.drawing
    layer.release((50, 50))
    assert len(layer.marks) == 1 and layer.marks[0].points[0] == (10, 10)


def test_layer_drops_tiny_shapes_and_keeps_dots():
    layer = markup.MarkLayer(sm.Style("rect", "#ff3333", 4))
    layer.press((10, 10))
    layer.release((12, 11))
    assert layer.marks == [] and not layer.drawing
    layer.set_tool("pencil")
    layer.press((40, 40))
    layer.release((40, 40))
    assert layer.marks == [sm.Mark("pencil", "#ff3333", 4, ((40, 40),))]


def test_layer_discard_and_undo():
    layer = markup.MarkLayer(sm.Style("line", "#ff3333", 2))
    assert layer.discard() is None
    assert layer.undo() is None
    layer.press((0, 0)); layer.release((50, 50))
    layer.press((100, 100)); layer.release((150, 100))
    layer.press((10, 200)); layer.move((40, 220))
    d = layer.discard()
    assert d is not None and not layer.drawing
    assert len(layer.marks) == 2                   # 끝난 표시는 그대로
    assert layer.release((60, 60)) is None         # 버린 뒤의 뗌은 아무것도 안 함
    u = layer.undo()
    assert u is not None and u[0] <= 100 and u[0] + u[2] >= 150
    assert layer.marks == [sm.Mark("line", "#ff3333", 2, ((0, 0), (50, 50)))]
    layer.undo()
    assert layer.marks == [] and layer.undo() is None


def test_layer_press_with_move_tool_is_a_caller_bug():
    layer = markup.MarkLayer()
    assert layer.style == sm.DEFAULT_STYLE and layer.marks == [] and not layer.drawing
    with pytest.raises(ValueError):
        layer.press((10, 10))
    assert not layer.drawing


def test_changing_tool_mid_stroke_discards_the_stroke():
    for change in (lambda l: l.set_tool("rect"), lambda l: l.set_color("#ffcc00"), lambda l: l.set_width(8)):
        layer = markup.MarkLayer(sm.Style("pencil", "#ff3333", 4))
        layer.press((10, 10)); layer.move((40, 40))
        change(layer)
        assert not layer.drawing
        assert layer.release((50, 50)) is None
        assert layer.marks == []


def test_layer_rejects_unknown_style_values():
    layer = markup.MarkLayer(sm.Style("pencil", "#ff3333", 4))
    for change in (lambda: layer.set_tool("text"), lambda: layer.set_color("#000000"), lambda: layer.set_width(3)):
        with pytest.raises(ValueError):
            change()
        assert layer.style == sm.Style("pencil", "#ff3333", 4)
    layer.set_color("#33aaff"); layer.set_width(8); layer.set_tool("arrow")
    assert layer.style == sm.Style("arrow", "#33aaff", 8)


def test_layer_paint_includes_the_stroke_in_progress(qapp):
    layer = markup.MarkLayer(sm.Style("line", "#ff3333", 4))
    layer.press((10, 50)); layer.release((90, 50))
    layer.set_color("#33aaff")
    layer.press((10, 80)); layer.move((90, 80))
    image = solid(100, 100)
    painter = QPainter(image)
    try:
        layer.paint(painter, (0, 0), None)
    finally:
        painter.end()
    assert painted(image, RED)[50].any()
    assert painted(image, hex_rgb("#33aaff"))[80].any()


# 고르기·옮기기·크기 바꾸기 -------------------------------------------------------------------

WHITE = (255, 255, 255)
BOX = sm.Mark("rect", "#ff3333", 4, ((100, 100), (300, 200)))
LINE = sm.Mark("line", "#ff3333", 2, ((100, 100), (200, 100)))


def layer_with(*marks, tool="rect"):
    layer = markup.MarkLayer(sm.Style(tool, "#ff3333", 4))
    for mark in marks:
        layer.set_tool(mark.tool)
        layer.set_width(mark.width)
        layer.press(mark.points[0])
        layer.release(mark.points[-1])
    layer.set_tool(tool)
    layer.set_width(4)
    assert layer.marks == list(marks)
    return layer


def covers(rect, mark):
    """rect가 mark의 굵기·손잡이까지 덮는지."""
    x, y, w, h = sm.bounds(mark)
    pad = markup.HANDLE_SIZE / 2
    return (rect[0] <= x - pad and rect[1] <= y - pad
            and rect[0] + rect[2] >= x + w + pad and rect[1] + rect[3] >= y + h + pad)


def paint_layer(layer, w=400, h=300):
    image = solid(w, h)
    painter = QPainter(image)
    try:
        layer.paint(painter, (0, 0), None)
    finally:
        painter.end()
    return image


def test_select_draws_handles_on_screen_but_not_in_the_picture(qapp):
    layer = layer_with(BOX)
    assert layer.selected is None and not layer.editing
    r = layer.select(0)
    assert layer.selected == 0 and r is not None and covers(r, BOX)
    assert layer.select(0) is None                      # 같은 값
    screen = paint_layer(layer)
    for cx, cy in ((100, 100), (300, 100), (100, 200), (300, 200)):
        assert rgb(screen, cx - 3, cy - 3) == WHITE and rgb(screen, cx + 2, cy + 2) == WHITE
    picture = solid(400, 300)
    markup.draw_marks_on_image(picture, layer.marks, (0, 0, 400, 300))
    assert not painted(picture, WHITE, tolerance=10).any()
    plain = solid(400, 300)
    painter = QPainter(plain)
    try:
        markup.paint_marks(painter, layer.marks, (0, 0), None)
    finally:
        painter.end()
    assert not painted(plain, WHITE, tolerance=10).any()
    assert layer.select(None) is not None and layer.selected is None
    assert not painted(paint_layer(layer), WHITE, tolerance=10).any()


def test_paint_handles_restores_the_painter(qapp):
    image = solid(100, 100)
    painter = QPainter(image)
    try:
        before = (painter.pen().color().name(), painter.brush().style(), painter.transform(), painter.hasClipping())
        markup.paint_handles(painter, sm.Mark("line", "#ff3333", 2, ((20, 20), (80, 20))), (10, 10))
        after = (painter.pen().color().name(), painter.brush().style(), painter.transform(), painter.hasClipping())
    finally:
        painter.end()
    assert before == after
    assert rgb(image, 10, 10) == WHITE and rgb(image, 70, 10) == WHITE     # origin을 뺀 자리
    dark = image.pixelColor(10 - 4, 10)                                     # 1px 어두운 테두리
    assert (dark.red(), dark.green(), dark.blue()) == (0x20, 0x20, 0x20)


def test_move_edit_recomputes_from_the_original_and_undoes_in_one_step():
    layer = layer_with(BOX)
    r = layer.begin_edit(0, None, (200, 100))
    assert layer.editing and layer.selected == 0 and r is not None
    layer.edit_to((210, 110))
    layer.edit_to((230, 90))                            # 원본에서 (30, -10) — 첫 결과에 쌓이지 않음
    assert layer.marks == [BOX]                         # 끝나기 전엔 끝난 표시 그대로
    layer.end_edit()
    assert not layer.editing and layer.selected == 0
    assert layer.marks == [sm.move_mark(BOX, 30, -10)]
    u = layer.undo()
    assert layer.marks == [BOX] and layer.selected is None
    assert covers(u, BOX) and covers(u, sm.move_mark(BOX, 30, -10))
    layer.undo()
    assert layer.marks == [] and layer.undo() is None


def test_edit_without_change_leaves_no_undo_step():
    layer = layer_with(BOX)
    layer.begin_edit(0, None, (200, 100))
    layer.end_edit()
    assert layer.marks == [BOX]
    layer.undo()
    assert layer.marks == []


def test_resize_edit_follows_the_handle_and_keeps_shape_when_too_small():
    layer = layer_with(LINE)
    layer.begin_edit(0, "end", (200, 100))
    d = layer.edit_to((250, 150))
    moved = sm.Mark("line", "#ff3333", 2, ((100, 100), (250, 150)))
    assert covers(d, LINE) and covers(d, moved)
    assert layer.edit_to((101, 100)) is None            # resize_mark가 None — 화면의 모양 그대로
    layer.end_edit()
    assert layer.marks == [moved]


def test_cancel_edit_restores_the_original_without_undo_step():
    layer = layer_with(BOX)
    layer.begin_edit(0, "br", (300, 200))
    layer.edit_to((400, 280))
    big = sm.resize_mark(BOX, "br", (400, 280))
    c = layer.cancel_edit()
    assert covers(c, big) and covers(c, BOX)
    assert not layer.editing and layer.selected == 0 and layer.marks == [BOX]
    assert layer.cancel_edit() is None
    layer.undo()
    assert layer.marks == []


def test_edit_contract_while_drawing_or_editing():
    layer = layer_with(BOX)
    layer.press((10, 10))
    with pytest.raises(ValueError):
        layer.begin_edit(0, None, (200, 100))
    layer.discard()
    layer.begin_edit(0, None, (200, 100))
    with pytest.raises(ValueError):
        layer.press((10, 10))
    layer.edit_to((220, 100))
    assert layer.undo() is not None                     # 편집 중의 되돌리기 = 그 끌기만 버림
    assert not layer.editing and layer.marks == [BOX]
    assert layer.edit_to((0, 0)) is None and layer.end_edit() is None   # 편집 중이 아니면 아무것도 안 함


def test_edit_paints_the_dragged_shape(qapp):
    layer = layer_with(LINE)
    layer.begin_edit(0, None, (150, 100))
    layer.edit_to((150, 200))
    image = paint_layer(layer)
    assert painted(image, RED)[200].any() and not painted(image, RED)[100].any()


def test_tool_change_press_and_undo_release_the_selection():
    layer = layer_with(BOX)
    layer.select(0)
    layer.set_tool("ellipse")
    assert layer.selected == 0                          # 펜슬이 아닌 도구는 그대로
    layer.set_tool("pencil")
    assert layer.selected is None
    layer.set_tool("rect")
    layer.select(0)
    layer.press((10, 10))
    assert layer.selected is None
    layer.discard()
    layer.select(0)
    layer.undo()
    assert layer.selected is None


def test_style_change_mid_edit_drops_the_drag():
    layer = layer_with(BOX)
    layer.begin_edit(0, None, (200, 100))
    layer.edit_to((250, 150))
    d = layer.set_tool("ellipse")
    assert covers(d, sm.move_mark(BOX, 50, 50)) and not layer.editing and layer.marks == [BOX]
    layer.begin_edit(0, None, (200, 100))
    layer.edit_to((250, 150))
    d = layer.set_width(8)                             # 굵기도 끌기를 버림 — 그 뒤 고른 도형에 굵기 (Task 17)
    assert covers(d, sm.move_mark(BOX, 50, 50)) and not layer.editing and layer.marks == [BOX._replace(width=8)]
    layer.undo()
    layer.select(0)
    layer.begin_edit(0, None, (200, 100))
    layer.edit_to((250, 150))
    d = layer.set_color("#ffcc00")                     # 색도 끌기를 버림 — 그 뒤 고른 표시가 남아 있으면 그 표시에 색 (Task 16)
    assert covers(d, sm.move_mark(BOX, 50, 50)) and not layer.editing and layer.marks == [BOX._replace(color="#ffcc00")]


def test_undo_after_adding_and_editing_marks_goes_step_by_step():
    layer = layer_with(BOX, LINE)
    layer.begin_edit(0, "br", (300, 200))
    layer.edit_to((350, 250))
    layer.end_edit()
    resized = sm.resize_mark(BOX, "br", (350, 250))
    assert layer.marks == [resized, LINE]
    layer.undo()
    assert layer.marks == [BOX, LINE]
    layer.undo()
    assert layer.marks == [BOX]
    layer.undo()
    assert layer.marks == []


def test_edit_ignores_a_small_wobble_until_it_passes_click_slop():
    layer = layer_with(BOX)
    layer.begin_edit(0, None, (200, 100))
    assert layer.edit_to((202, 101)) is None             # 2px — 허용 거리 안
    layer.end_edit()
    assert layer.marks == [BOX] and layer.selected == 0
    layer.undo()
    assert layer.marks == []


def test_edit_follows_full_offset_after_passing_click_slop():
    layer = layer_with(BOX)
    layer.begin_edit(0, None, (200, 100))
    layer.edit_to((210, 100))
    assert layer.end_edit() is not None
    assert layer.marks == [sm.move_mark(BOX, 10, 0)]
    layer = layer_with(BOX)
    layer.begin_edit(0, None, (200, 100))
    layer.edit_to((210, 100))
    layer.edit_to((201, 100))                            # 한 번 넘었으면 안으로 돌아와도 따라감
    layer.end_edit()
    assert layer.marks == [sm.move_mark(BOX, 1, 0)]
    layer.undo()
    assert layer.marks == [BOX]


def test_handle_edit_also_waits_for_click_slop():
    layer = layer_with(BOX)
    layer.begin_edit(0, "br", (300, 200))
    assert layer.edit_to((303, 197)) is None
    layer.edit_to((340, 230))
    layer.end_edit()
    assert layer.marks == [sm.resize_mark(BOX, "br", (340, 230))]


# 고른 표시 지우기 (Task 10 B) ----------------------------------------------------------------

def test_delete_selected_removes_it_and_undo_puts_it_back_at_the_same_place():
    layer = layer_with(BOX, LINE)
    assert layer.can_undo
    assert layer.delete_selected() is None             # 고른 것 없음 — 아무것도 안 함
    layer.select(0)
    d = layer.delete_selected()
    assert covers(d, BOX)
    assert layer.marks == [LINE] and layer.selected is None and layer.can_undo
    layer.undo()
    assert layer.marks == [BOX, LINE] and layer.selected is None    # 같은 번호로
    layer.undo(); layer.undo()
    assert layer.marks == [] and not layer.can_undo


def test_delete_selected_of_the_only_mark_leaves_something_to_undo():
    layer = layer_with(BOX)
    layer.select(0)
    layer.delete_selected()
    assert layer.marks == [] and layer.can_undo
    layer.undo()
    assert layer.marks == [BOX]


def test_delete_selected_does_nothing_while_drawing_or_editing():
    layer = layer_with(BOX)
    layer.begin_edit(0, None, (200, 100))
    assert layer.delete_selected() is None and layer.marks == [BOX]
    layer.cancel_edit()
    layer.select(0)
    layer.press((10, 10))                               # 그리기 — 고른 것도 풀림
    assert layer.delete_selected() is None and layer.marks == [BOX]


# 지우개 (Task 10 C → Task 11 B: 지나간 부분만) -----------------------------------------------------

FAR = sm.Mark("line", "#ff3333", 2, ((100, 250), (200, 250)))


def test_eraser_drag_cuts_marks_and_undoes_in_one_step_back_to_shapes():
    layer = layer_with(BOX, LINE, FAR, tool="eraser")
    assert not layer.erasing
    far = layer.marks[2]
    d0 = layer.begin_erase((200, 50))                    # 아무것도 안 닿음
    assert layer.erasing and d0 is None and layer.marks == [BOX, LINE, FAR]
    d1 = layer.erase_to((200, 150))                       # 사각형 위 변과 선을 가로지름 — 지나간 부분만
    assert covers(d1, BOX) and covers(d1, LINE)
    assert layer.marks[-1] is far and len(layer.marks) == 3  # 안 닿은 표시는 같은 객체, 사각형·선은 남은 조각 하나씩
    assert all(m.tool == "pencil" for m in layer.marks[:-1])
    layer.end_erase()
    assert not layer.erasing and layer.can_undo
    layer.undo()
    assert layer.marks == [BOX, LINE, FAR] and layer.marks[0].tool == "rect"   # 한 단계 — 도형이 도형으로
    layer.undo()
    assert layer.marks == [BOX, LINE]


def test_eraser_radius_follows_the_width_button():
    erased = {}
    for width in (2, 8):
        line = sm.Mark("line", "#ff3333", 2, ((0, 100), (300, 100)))
        layer = layer_with(line, tool="eraser")
        layer.set_width(width)
        layer.begin_erase((150, 100)); layer.end_erase()
        left, right = layer.marks
        erased[width] = right.points[0][0] - left.points[-1][0]
    assert erased[8] > erased[2] + 10


def test_eraser_that_erases_nothing_leaves_no_undo_step():
    layer = layer_with(BOX, tool="eraser")
    layer.begin_erase((10, 10)); layer.erase_to((20, 20)); layer.end_erase()
    layer.undo()
    assert layer.marks == []


def test_cancel_erase_brings_marks_back_and_covers_them():
    layer = layer_with(BOX, LINE, tool="eraser")
    layer.begin_erase((150, 90)); layer.erase_to((150, 110))
    assert layer.marks != [BOX, LINE]
    c = layer.cancel_erase()
    assert layer.marks == [BOX, LINE] and not layer.erasing and covers(c, BOX) and covers(c, LINE)
    assert layer.cancel_erase() is None
    layer.undo()
    assert layer.marks == [BOX]                           # 지우개 끌기는 기록을 남기지 않았음


def test_eraser_contract():
    layer = layer_with(BOX)
    with pytest.raises(ValueError):
        layer.begin_erase((0, 0))                         # 지우개 도구가 아님
    layer.select(0)
    layer.set_tool("eraser")
    assert layer.selected is None                         # 지우개로 바꾸면 고른 것이 풀림
    layer.begin_erase((10, 10))
    with pytest.raises(ValueError):
        layer.begin_erase((10, 10))
    layer.erase_to((200, 110))
    assert layer.undo() is not None and layer.marks == [BOX] and not layer.erasing   # 끄는 중의 되돌리기 = 끌기만 버림
    layer.begin_erase((200, 100))
    assert layer.marks != [BOX]
    layer.set_color("#ffcc00")                            # 값이 바뀌면 끌기를 버림
    assert layer.marks == [BOX] and not layer.erasing
    layer.begin_erase((200, 100))
    layer.set_width(8)                                    # 굵기(= 지우개 크기)가 바뀌어도
    assert layer.marks == [BOX] and not layer.erasing


def test_eraser_ring_is_drawn_by_its_own_function_only(qapp):
    image = solid(100, 100, "#000000")
    painter = QPainter(image)
    try:
        markup.paint_eraser_ring(painter, (60, 60), 10, (10, 10))
    finally:
        painter.end()
    assert min(rgb(image, 60, 50)) > 150 and min(rgb(image, 50, 60)) > 150   # 원 위(중심 (50, 50) 지역, 반지름 10) — 흰 선(안티앨리어싱)
    assert max(rgb(image, 61, 50)) < 120                                     # 바깥의 어두운 선
    assert rgb(image, 50, 50) == (0, 0, 0)                                  # 채우지 않음


# 부분 다시 그리기는 닿는 표시만 (최종 리뷰 F2)

THREE = (sm.Mark("line", "#ff3333", 2, ((10, 10), (60, 10))),
         sm.Mark("line", "#ffcc00", 2, ((200, 200), (260, 200))),
         sm.Mark("line", "#33cc66", 2, ((10, 300), (60, 300))))


def test_paint_marks_only_draws_marks_touching_the_area(qapp, monkeypatch):
    drawn = []
    real = markup._paint_one
    monkeypatch.setattr(markup, "_paint_one", lambda painter, mark: (drawn.append(mark), real(painter, mark)))
    image = solid(400, 400)
    painter = QPainter(image)
    try:
        markup.paint_marks(painter, THREE, (0, 0), None, only=(190, 190, 20, 20))
        assert drawn == [THREE[1]]
        drawn.clear()
        markup.paint_marks(painter, THREE, (0, 0), None)
        assert drawn == list(THREE)
        drawn.clear()
        x, y, w, h = sm.bounds(THREE[0])                    # 상자의 오른쪽 끝에서 1px 떨어진 사각형 — 넓힌 2px 안(안티앨리어싱 가장자리)
        markup.paint_marks(painter, THREE, (0, 0), None, only=(x + w + 1, y, 10, h))
        assert drawn == [THREE[0]]
        drawn.clear()
        markup.paint_marks(painter, THREE, (0, 0), None, only=(x + w + 3, y, 10, h))
        assert drawn == []
    finally:
        painter.end()


# 글자 표시 (Task 14) ---------------------------------------------------------------------------

def text_mark(at=(120, 70), phrase="컬러팝업", color="#ff3333", width=4):
    size = markup.text_box_size(phrase, width)
    return sm.Mark("text", color, width, sm.place_text(at, size, (100, 50, 200, 100)), text=phrase)


def glyphs_draw(qapp):
    """이 환경이 글리프를 그리는지 — 흰 바탕에 검게 글자를 그려 잉크가 있는지 잼 (글꼴 없는 Windows CI는 잉크가 없음)."""
    image = solid(200, 60, "#ffffff")
    painter = QPainter(image)
    try:
        painter.setPen(QColor("#000000"))
        painter.setFont(markup.text_font(4))
        painter.drawText(5, 40, "컬러팝업 DX")
    finally:
        painter.end()
    return bool(painted(image, (0, 0, 0), tolerance=80).any())


def test_text_constants_and_font():
    assert markup.TEXT_OUTLINE == "#202020" and markup.TEXT_OUTLINE_WIDTH == 3
    for width, size in sm.TEXT_SIZE.items():
        font = markup.text_font(width)
        assert font.pixelSize() == size and font.bold()


def test_text_box_size_is_measured_and_grows_with_the_width(qapp):
    small = markup.text_box_size("컬러팝업", 2)
    large = markup.text_box_size("컬러팝업", 8)
    assert small[0] > 0 and small[1] > 0
    assert large[0] > small[0] and large[1] > small[1]
    assert markup.text_box_size("컬러팝업 컬러팝업", 4)[0] > markup.text_box_size("컬러팝업", 4)[0]


@pytest.mark.parametrize("scale", [1.0, 2.0, 1.5])
def test_text_lands_at_the_same_place_on_screen_and_in_the_picture(qapp, scale):
    origin = (40, 20)
    rect = (100, 50, 200, 100)
    mark = text_mark()
    picture = solid(int(rect[2] * scale), int(rect[3] * scale))
    assert markup.draw_marks_on_image(picture, [mark], rect) == 1      # 그림에 들어가 셈
    if not glyphs_draw(qapp):
        pytest.skip("이 환경은 글리프를 그리지 않음(글꼴 없음 — Windows CI의 offscreen) — 잉크 대조를 건너뜀, 상자·수만 봄")
    screen = solid(500, 300)
    painter = QPainter(screen)
    try:
        markup.paint_marks(painter, [mark], origin, rect)
    finally:
        painter.end()
    lx, ly = rect[0] - origin[0], rect[1] - origin[1]
    screen_part = screen.copy(lx, ly, rect[2], rect[3])
    background = (30, 120, 200)                                       # 글자 잉크 = 바탕과 다른 픽셀 (채움 + 어두운 테두리)
    s_mask = ~painted(screen_part, background, tolerance=20)
    p_mask = ~painted(picture, background, tolerance=20)
    assert painted(screen_part, hex_rgb(mark.color)).any()            # 표시 색으로 채움
    sx, sy = centroid(s_mask)
    px, py = centroid(p_mask)
    px, py = (px + 0.5) / scale - 0.5, (py + 0.5) / scale - 0.5
    assert abs(sx - px) <= 1.0 and abs(sy - py) <= 1.0
    (x0, y0), (x1, y1) = mark.points
    ys, xs = np.nonzero(s_mask)                                       # 글자 잉크는 상자 안(테두리 여유)
    assert xs.min() >= x0 - rect[0] - 3 and xs.max() <= x1 - rect[0] + 3
    assert ys.min() >= y0 - rect[1] - 3 and ys.max() <= y1 - rect[1] + 3
    outline = painted(screen_part, hex_rgb(markup.TEXT_OUTLINE), tolerance=25)
    assert outline.any()                                               # 어두운 테두리도


def test_layer_add_text_is_one_undo_step():
    layer = markup.MarkLayer(sm.Style("pencil", "#ff3333", 4))
    mark = sm.Mark("text", "#ff3333", 4, ((100, 100), (160, 122)), text="멀티팬")
    assert not layer.can_undo
    dirty = layer.add_text(mark)
    assert layer.marks == [mark] and layer.can_undo
    x, y, w, h = sm.bounds(mark)
    assert dirty[0] <= x and dirty[1] <= y and dirty[0] + dirty[2] >= x + w and dirty[1] + dirty[3] >= y + h
    assert layer.undo() is not None and layer.marks == [] and not layer.can_undo


def test_layer_add_text_refuses_non_text_and_work_in_progress():
    layer = markup.MarkLayer(sm.Style("pencil", "#ff3333", 4))
    with pytest.raises(ValueError):
        layer.add_text(sm.Mark("pencil", "#ff3333", 4, ((1, 1), (2, 2))))
    layer.press((10, 10))
    with pytest.raises(ValueError):
        layer.add_text(sm.Mark("text", "#ff3333", 4, ((1, 1), (2, 2)), text="x"))


def test_layer_selects_moves_deletes_and_erases_a_text():
    mark = sm.Mark("text", "#ff3333", 4, ((100, 100), (160, 122)), text="바이팩")
    layer = markup.MarkLayer(sm.Style("rect", "#ff3333", 4))
    layer.add_text(mark)
    assert sm.hit_mark(layer.marks, (130, 111)) == 0
    layer.begin_edit(0, None, (130, 111))
    layer.edit_to((150, 131))
    layer.end_edit()
    assert layer.marks == [sm.move_mark(mark, 20, 20)] and layer.selected == 0
    assert layer.delete_selected() is not None and layer.marks == []
    layer.undo()
    assert layer.marks == [sm.move_mark(mark, 20, 20)]
    layer.set_tool("eraser")
    layer.begin_erase((10, 10))
    layer.erase_to((300, 300))                                         # 상자를 가로지름
    layer.end_erase()
    assert layer.marks == []
    assert layer.undo() is not None and layer.marks == [sm.move_mark(mark, 20, 20)]


def test_selected_text_gets_a_box_on_screen_only(qapp):
    mark = sm.Mark("text", "#33cc66", 4, ((100, 100), (180, 126)), text="톤 빠짐")
    layer = markup.MarkLayer(sm.Style("rect", "#ff3333", 4))
    layer.add_text(mark)
    plain = paint_layer(layer)
    assert not painted(plain, WHITE, tolerance=10).any()
    layer.select(0)
    screen = paint_layer(layer)
    white = painted(screen, WHITE, tolerance=10)
    assert white.any()
    ys, xs = np.nonzero(white)
    assert xs.min() <= 100 and xs.max() >= 179 and ys.min() <= 100 and ys.max() >= 125     # 상자 둘레
    assert painted(screen, hex_rgb(markup.SELECTION_BORDER), tolerance=10).any()      # 바깥 어두운 선
    picture = solid(400, 300)
    markup.draw_marks_on_image(picture, layer.marks, (0, 0, 400, 300))
    assert not painted(picture, WHITE, tolerance=10).any()


def test_paint_marks_only_does_not_skip_a_text(qapp, monkeypatch):
    drawn = []
    real = markup._paint_one
    monkeypatch.setattr(markup, "_paint_one", lambda painter, mark: (drawn.append(mark), real(painter, mark)))
    mark = sm.Mark("text", "#ff3333", 4, ((100, 100), (160, 122)), text="DX처리")
    image = solid(300, 300)
    painter = QPainter(image)
    try:
        markup.paint_marks(painter, [mark], (0, 0), None, only=(130, 110, 4, 4))    # 상자 안쪽만
        assert drawn == [mark]
        drawn.clear()
        markup.paint_marks(painter, [mark], (0, 0), None, only=(200, 200, 4, 4))
        assert drawn == []
    finally:
        painter.end()


# 글자 크기 바꾸기 — 모서리 손잡이 (Task 15) --------------------------------------------------------------

from PyQt5.QtCore import QPointF, Qt  # noqa: E402
from PyQt5.QtGui import QBrush, QFontMetricsF, QPainterPath, QPen  # noqa: E402


def task14_paint_text(painter, mark):
    """Task 14의 _paint_text 그대로 (크기 바꾸기 전 코드) — 크기를 안 바꾼 글자의 그림이 바뀌지 않았는지 대조용."""
    (x0, y0), _ = mark.points
    font = markup.text_font(mark.width)
    path = QPainterPath()
    path.addText(QPointF(float(x0), float(y0) + QFontMetricsF(font).ascent()), font, mark.text)
    outline = QPen(QColor(markup.TEXT_OUTLINE))
    outline.setWidthF(float(markup.TEXT_OUTLINE_WIDTH))
    outline.setJoinStyle(Qt.RoundJoin)
    outline.setCapStyle(Qt.RoundCap)
    painter.setPen(outline)
    painter.setBrush(Qt.NoBrush)
    painter.drawPath(path)
    painter.fillPath(path, QBrush(QColor(mark.color)))


def scaled_text(mark, factor):
    """그 글자 표시의 상자를 왼쪽 위 고정으로 factor배 — resize_mark를 거치지 않고 직접 (그리기 규칙만 보려고)."""
    (x0, y0), (x1, y1) = mark.points
    return mark._replace(points=((x0, y0), (x0 + (x1 - x0) * factor, y0 + (y1 - y0) * factor)))


def draw_screen_and_picture(marks, origin, rect, scale, size=(500, 300)):
    screen = solid(*size)
    painter = QPainter(screen)
    try:
        markup.paint_marks(painter, marks, origin, rect)
    finally:
        painter.end()
    picture = solid(int(rect[2] * scale), int(rect[3] * scale))
    markup.draw_marks_on_image(picture, marks, rect)
    return screen, picture


@pytest.mark.parametrize("width", sm.WIDTHS)
def test_text_at_its_own_size_draws_exactly_as_before(qapp, monkeypatch, width):
    """넣은 그대로의 글자(배율 1)는 Task 14 코드로 그린 그림과 바이트까지 같음 — 화면과 찍은 그림(배율 1.5) 모두.
    (글리프가 없는 환경에서는 둘 다 빈 그림이라 같음 — 대조할 잉크가 없을 뿐 단언은 그대로 맞음.)"""
    rect = (100, 50, 220, 100)
    marks = [text_mark(at=(117, 83), phrase=phrase, width=width) for phrase in ("컬러팝업", "DX처리", "하이라이트 빠짐")]
    marks = [m for m in marks if sm.touches(m, rect)]
    new_screen, new_picture = draw_screen_and_picture(marks, (37, 21), rect, 1.5)
    monkeypatch.setattr(markup, "_paint_text", task14_paint_text)
    old_screen, old_picture = draw_screen_and_picture(marks, (37, 21), rect, 1.5)
    assert image_bytes(new_screen) == image_bytes(old_screen)
    assert image_bytes(new_picture) == image_bytes(old_picture)


@pytest.mark.parametrize("scale", [1.0, 2.0, 1.5])
def test_doubled_text_lands_at_the_same_place_and_size_on_screen_and_in_the_picture(qapp, scale):
    origin = (40, 20)
    rect = (100, 50, 260, 120)
    mark = scaled_text(text_mark(at=(120, 70)), 2.0)
    screen, picture = draw_screen_and_picture([mark], origin, rect, scale)
    assert markup.draw_marks_on_image(solid(10, 10), [mark], rect) == 1     # 그림에 들어가 셈
    if not glyphs_draw(qapp):
        pytest.skip("이 환경은 글리프를 그리지 않음(글꼴 없음 — Windows CI의 offscreen) — 잉크 대조를 건너뜀, 상자·수만 봄")
    lx, ly = rect[0] - origin[0], rect[1] - origin[1]
    screen_part = screen.copy(lx, ly, rect[2], rect[3])
    background = (30, 120, 200)
    s_mask = ~painted(screen_part, background, tolerance=20)
    p_mask = ~painted(picture, background, tolerance=20)
    sx, sy = centroid(s_mask)
    px, py = centroid(p_mask)
    px, py = (px + 0.5) / scale - 0.5, (py + 0.5) / scale - 0.5
    assert abs(sx - px) <= 1.0 and abs(sy - py) <= 1.0
    s_fill = painted(screen_part, hex_rgb(mark.color), tolerance=40)
    p_fill = painted(picture, hex_rgb(mark.color), tolerance=40)
    for mask, k in ((s_fill, 1.0), (p_fill, scale)):                    # 같은 크기 — 채운 잉크의 높이·폭이 배율만큼
        ys, xs = np.nonzero(mask)
        assert abs((ys.max() - ys.min() + 1) / k - (np.nonzero(s_fill)[0].max() - np.nonzero(s_fill)[0].min() + 1)) <= 2
        assert abs((xs.max() - xs.min() + 1) / k - (np.nonzero(s_fill)[1].max() - np.nonzero(s_fill)[1].min() + 1)) <= 2
    (x0, y0), (x1, y1) = mark.points
    ys, xs = np.nonzero(s_mask)                                         # 잉크는 키운 상자 안(테두리 여유)
    assert xs.min() >= x0 - rect[0] - 3 and xs.max() <= x1 - rect[0] + 3
    assert ys.min() >= y0 - rect[1] - 3 and ys.max() <= y1 - rect[1] + 3


def fill_extent(image, color):
    ys, xs = np.nonzero(painted(image, hex_rgb(color), tolerance=40))
    return xs.max() - xs.min() + 1, ys.max() - ys.min() + 1


def test_doubled_text_ink_is_twice_as_tall_and_wide_but_the_outline_stays_3px(qapp):
    if not glyphs_draw(qapp):
        pytest.skip("이 환경은 글리프를 그리지 않음(글꼴 없음 — Windows CI의 offscreen) — 잉크 대조를 건너뜀")
    base = text_mark(at=(120, 70), phrase="렌더링에러")
    images = {}
    for factor in (1.0, 2.0):
        image = solid(500, 300)
        painter = QPainter(image)
        try:
            markup.paint_marks(painter, [scaled_text(base, factor)], (100, 50), None)
        finally:
            painter.end()
        images[factor] = image
    w1, h1 = fill_extent(images[1.0], base.color)
    w2, h2 = fill_extent(images[2.0], base.color)
    assert abs(h2 - 2 * h1) <= 3 and abs(w2 - 2 * w1) <= 3
    outline = hex_rgb(markup.TEXT_OUTLINE)
    ratio = {f: painted(img, outline, tolerance=25).sum() / painted(img, hex_rgb(base.color), tolerance=40).sum()
             for f, img in images.items()}
    assert ratio[2.0] < 0.75 * ratio[1.0]           # 테두리를 함께 키우면(펜도 2배) 이 비율이 그대로 — 3px 그대로면 약 절반


@pytest.mark.parametrize("width", sm.WIDTHS)
def test_text_blown_up_four_times_keeps_its_ink_inside_its_bounds(qapp, width):
    """부분 다시 그리기의 잔상 방지 — 4배 글자의 잉크(테두리 포함)가 sm.bounds(그리고 mark_rect) 안에 다 들어감 (문구 12개)."""
    if not glyphs_draw(qapp):
        pytest.skip("이 환경은 글리프를 그리지 않음(글꼴 없음 — Windows CI의 offscreen) — 잉크 대조를 건너뜀")
    for phrase in sm.PHRASES:
        w, h = markup.text_box_size(phrase, width)
        mark = sm.Mark("text", "#ffcc00", width, ((20.25, 30.5), (20.25 + 4 * w, 30.5 + 4 * h)), text=phrase)
        bx, by, bw, bh = sm.bounds(mark)
        image = solid(int(bx + bw) + 40, int(by + bh) + 40)
        painter = QPainter(image)
        try:
            markup.paint_marks(painter, [mark], (0, 0), None)
        finally:
            painter.end()
        ys, xs = np.nonzero(~painted(image, (30, 120, 200), tolerance=0))
        assert len(xs) > 0, phrase
        assert xs.min() >= np.floor(bx) and xs.max() + 1 <= np.ceil(bx + bw), phrase
        assert ys.min() >= np.floor(by) and ys.max() + 1 <= np.ceil(by + bh), phrase
        rx, ry, rw, rh = sm.mark_rect(mark)
        assert rx <= bx and ry <= by and rx + rw >= bx + bw and ry + rh >= by + bh


def test_text_drawing_refuses_a_non_positive_measured_height(qapp, monkeypatch):
    monkeypatch.setattr(markup, "text_box_size", lambda text, width: (40.0, 0.0))
    image = solid(200, 100)
    painter = QPainter(image)
    try:
        with pytest.raises(ValueError, match="높이"):
            markup.paint_marks(painter, [sm.Mark("text", "#ff3333", 4, ((10, 10), (50, 30)), text="멀티팬")], (0, 0), None)
    finally:
        painter.end()


def test_selected_text_gets_corner_handles_on_screen_only(qapp):
    mark = sm.Mark("text", "#33cc66", 4, ((100, 100), (180, 126)), text="톤 빠짐")
    layer = markup.MarkLayer(sm.Style("rect", "#ff3333", 4))
    layer.add_text(mark)
    layer.select(0)
    screen = paint_layer(layer)
    for cx, cy in ((100, 100), (180, 100), (100, 126), (180, 126)):          # 흰 손잡이 — 상자 둘레 선보다 바깥·안쪽까지
        assert rgb(screen, cx - 3, cy - 3) == WHITE and rgb(screen, cx + 2, cy + 2) == WHITE, (cx, cy)
    assert painted(screen, hex_rgb(markup.SELECTION_BORDER), tolerance=10).any()     # 둘레 선도 그대로
    picture = solid(400, 300)
    markup.draw_marks_on_image(picture, layer.marks, (0, 0, 400, 300))
    assert not painted(picture, WHITE, tolerance=10).any()


def test_layer_resizes_a_text_by_its_handle_in_one_undo_step():
    mark = sm.Mark("text", "#ff3333", 4, ((100, 100), (160, 122)), text="바이팩")
    layer = markup.MarkLayer(sm.Style("move", "#ff3333", 4))
    layer.add_text(mark)
    layer.begin_edit(0, "br", (160, 122))
    assert layer.edit_to((162, 123)) is None                    # CLICK_SLOP 안의 떨림은 안 바뀜
    r = layer.edit_to((220, 144))
    grown = sm.resize_mark(mark, "br", (220, 144))
    assert r is not None and covers(r, grown) and covers(r, mark)
    assert layer.marks == [mark]                                # 끄는 동안 저장된 표시는 그대로
    assert covers(layer.end_edit(), grown)
    assert layer.marks == [grown] and layer.selected == 0
    assert layer.undo() is not None and layer.marks == [mark]  # 원래 상자로
    assert layer.undo() is not None and layer.marks == [] and not layer.can_undo


# 고른 표시의 색 바꾸기 — 색 단추 (Task 16, Ruling 24) ------------------------------------------------------

RECOLOR_MARKS = {
    "text": sm.Mark("text", "#ff3333", 4, ((100, 100), (160, 122)), text="컬러팝업"),
    "rect": BOX,
    "ellipse": sm.Mark("ellipse", "#ff3333", 4, ((100, 100), (220, 180))),
    "line": LINE,
    "arrow": sm.Mark("arrow", "#ff3333", 8, ((100, 100), (220, 160))),
    "pencil": sm.Mark("pencil", "#ff3333", 4, ((100, 100), (140, 130), (180, 110))),
}


def layer_holding(mark, color="#ff3333"):
    """그 표시 하나만 든 층 — 되돌리기 기록 없음(색 바꾸기의 단계만 보려고), 옮기기 도구·굵기 4·그 색."""
    layer = markup.MarkLayer(sm.Style("move", color, 4))
    layer.marks = [mark]
    return layer


@pytest.mark.parametrize("kind", list(RECOLOR_MARKS))
def test_set_color_recolors_the_selected_mark_and_the_next_style(kind):
    mark = RECOLOR_MARKS[kind]
    layer = layer_holding(mark)
    layer.select(0)
    d = layer.set_color("#33aaff")
    recolored = mark._replace(color="#33aaff")
    assert layer.marks == [recolored] and layer.selected == 0
    assert layer.style == sm.Style("move", "#33aaff", 4)          # 다음에 그릴 표시의 색도
    assert covers(d, recolored)                                   # 그 표시(손잡이까지)를 다시 그림
    assert layer.can_undo
    u = layer.undo()
    assert layer.marks == [mark] and covers(u, mark)              # 되돌리면 옛 색 (표시 수 그대로)
    assert not layer.can_undo                                     # 한 단계뿐


def test_each_recolor_is_its_own_undo_step():
    layer = layer_holding(BOX)
    layer.select(0)
    layer.set_color("#33aaff")
    layer.select(0)
    layer.set_color("#ffcc00")
    assert layer.marks == [BOX._replace(color="#ffcc00")]
    layer.undo()
    assert layer.marks == [BOX._replace(color="#33aaff")]
    layer.undo()
    assert layer.marks == [BOX] and not layer.can_undo


def test_set_color_to_the_selected_marks_own_color_leaves_no_undo_step():
    layer = layer_holding(BOX, color="#33aaff")
    layer.select(0)
    assert layer.set_color("#ff3333") is None                     # 표시는 이미 그 색 — 모양(색)만 바뀜
    assert layer.marks == [BOX] and layer.style.color == "#ff3333" and not layer.can_undo


def test_set_color_already_in_the_style_still_recolors_the_selected_mark():
    blue = BOX._replace(color="#33aaff")
    layer = layer_holding(blue, color="#ff3333")                  # 도구 줄은 빨강, 고른 표시는 파랑
    layer.select(0)
    d = layer.set_color("#ff3333")                                # 이미 눌려 있는 색 단추를 다시 누름
    assert layer.marks == [BOX] and layer.style.color == "#ff3333"
    assert covers(d, BOX) and layer.can_undo
    layer.undo()
    assert layer.marks == [blue]


def test_set_color_without_a_selection_changes_no_mark():
    layer = layer_holding(BOX)
    assert layer.set_color("#33aaff") is None
    assert layer.marks == [BOX] and layer.style.color == "#33aaff" and not layer.can_undo


def test_tool_does_not_change_the_selected_mark():
    layer = layer_holding(BOX)
    layer.select(0)
    layer.set_tool("ellipse")
    assert layer.marks == [BOX] and layer.selected == 0 and not layer.can_undo


def test_unknown_color_with_a_selection_changes_nothing():
    layer = layer_holding(BOX)
    layer.select(0)
    with pytest.raises(ValueError):
        layer.set_color("#000000")
    assert layer.marks == [BOX] and layer.style.color == "#ff3333" and not layer.can_undo


def test_same_style_color_mid_edit_drops_the_drag_and_recolors_the_selected_mark():
    blue = BOX._replace(color="#33aaff")
    layer = layer_holding(blue, color="#ff3333")
    layer.begin_edit(0, None, (200, 100))
    layer.edit_to((250, 150))
    d = layer.set_color("#ff3333")                                # 모양은 그대로인데 고른 표시는 바뀜 — 끌기를 버린 뒤 색
    assert not layer.editing and layer.marks == [BOX]
    assert covers(d, sm.move_mark(blue, 50, 50)) and covers(d, BOX)
    layer.undo()
    assert layer.marks == [blue]


def test_recolored_mark_paints_in_its_new_color(qapp):
    layer = layer_holding(BOX)
    layer.select(0)
    layer.set_color("#33aaff")
    layer.select(None)
    image = solid(400, 300, "#000000")
    painter = QPainter(image)
    try:
        layer.paint(painter, (0, 0), None)
    finally:
        painter.end()
    assert painted(image, hex_rgb("#33aaff"))[100].any() and not painted(image, RED).any()


# 고른 도형·펜슬의 굵기 바꾸기 — 굵기 단추 (Task 17) ---------------------------------------------------------

REWIDTH_MARKS = dict({k: v for k, v in RECOLOR_MARKS.items() if k != "text"},
                     dot=sm.Mark("pencil", "#ff3333", 4, ((150, 150),)))     # 점 하나짜리 펜슬(채운 원)


def holds(rect, inner):
    """rect가 inner 사각형을 다 덮는지."""
    return (rect[0] <= inner[0] and rect[1] <= inner[1]
            and rect[0] + rect[2] >= inner[0] + inner[2] and rect[1] + rect[3] >= inner[1] + inner[3])


def layer_holding_width(mark, width):
    layer = layer_holding(mark)
    layer.set_width(width)
    return layer


@pytest.mark.parametrize("kind", list(REWIDTH_MARKS))
def test_set_width_changes_the_selected_shape_and_the_next_style(kind):
    mark = REWIDTH_MARKS[kind]
    for target in [w for w in sm.WIDTHS if w != mark.width]:          # 굵게도·가늘게도
        layer = layer_holding(mark)
        layer.select(0)
        d = layer.set_width(target)
        changed = mark._replace(width=target)
        assert layer.marks == [changed] and layer.selected == 0, target
        assert layer.style == sm.Style("move", "#ff3333", target)     # 다음에 그릴 표시의 굵기도
        assert holds(d, sm.mark_rect(mark)) and holds(d, sm.mark_rect(changed)), target   # 옛·새 모양 모두 다시 그림
        assert layer.can_undo
        u = layer.undo()
        assert layer.marks == [mark] and holds(u, sm.mark_rect(changed)) and not layer.can_undo, target


def test_each_rewidth_is_its_own_undo_step_and_mixes_with_recolor():
    layer = layer_holding(BOX)
    layer.select(0)
    layer.set_width(8)
    layer.select(0)
    layer.set_color("#33aaff")
    layer.select(0)
    layer.set_width(2)
    assert layer.marks == [BOX._replace(width=2, color="#33aaff")]
    layer.undo()
    assert layer.marks == [BOX._replace(width=8, color="#33aaff")]
    layer.undo()
    assert layer.marks == [BOX._replace(width=8)]
    layer.undo()
    assert layer.marks == [BOX] and not layer.can_undo


def test_set_width_to_the_selected_marks_own_width_leaves_no_undo_step():
    layer = layer_holding_width(BOX, 8)
    layer.select(0)
    assert layer.set_width(4) is None                             # 표시는 이미 그 굵기 — 모양(굵기)만 바뀜
    assert layer.marks == [BOX] and layer.style.width == 4 and not layer.can_undo


def test_set_width_already_in_the_style_still_changes_the_selected_shape():
    thick = BOX._replace(width=8)
    layer = layer_holding(thick)                                  # 도구 줄은 4, 고른 표시는 8
    layer.select(0)
    d = layer.set_width(4)                                        # 이미 눌려 있는 굵기 단추를 다시 누름
    assert layer.marks == [BOX] and layer.style.width == 4
    assert holds(d, sm.mark_rect(thick)) and layer.can_undo       # 가늘어져도 옛(굵은) 둘레까지 다시 그림
    layer.undo()
    assert layer.marks == [thick]


def test_set_width_on_a_selected_text_changes_only_the_next_text_size():
    text = RECOLOR_MARKS["text"]
    layer = layer_holding(text)
    layer.select(0)
    assert layer.set_width(8) is None                             # 글자는 그대로 — 다시 그릴 것 없음
    assert layer.marks == [text] and layer.selected == 0 and not layer.can_undo
    assert layer.style.width == 8                                 # 다음에 넣을 글자의 크기만
    layer.set_width(4)                                            # 모양이 같은 값이어도 글자는 그대로
    layer.set_width(4)
    assert layer.marks == [text] and not layer.can_undo


def test_set_width_without_a_selection_changes_no_mark():
    layer = layer_holding(BOX)
    assert layer.set_width(8) is None
    assert layer.marks == [BOX] and layer.style.width == 8 and not layer.can_undo


def test_unknown_width_with_a_selection_changes_nothing():
    layer = layer_holding(BOX)
    layer.select(0)
    with pytest.raises(ValueError):
        layer.set_width(5)
    assert layer.marks == [BOX] and layer.style.width == 4 and not layer.can_undo


def test_same_style_width_mid_edit_drops_the_drag_and_changes_the_selected_shape():
    thick = BOX._replace(width=8)
    layer = layer_holding(thick)
    layer.begin_edit(0, None, (200, 100))
    layer.edit_to((250, 150))
    d = layer.set_width(4)                                        # 모양은 그대로인데 고른 표시는 바뀜 — 끌기를 버린 뒤 굵기
    assert not layer.editing and layer.marks == [BOX]
    assert holds(d, sm.mark_rect(sm.move_mark(thick, 50, 50))) and holds(d, sm.mark_rect(thick))
    layer.undo()
    assert layer.marks == [thick]


def stroke_rows(image, x, color, rows):
    """x 열에서 그 색으로 칠해진 줄의 수."""
    mask = painted(image, color)
    return int(mask[rows[0]:rows[1], x].sum())


def test_rewidthed_shape_paints_with_its_new_width(qapp):
    thin = BOX._replace(width=2)
    layer = layer_holding(thin)
    layer.select(0)
    layer.set_width(8)
    layer.select(None)
    image = solid(400, 300, "#000000")
    painter = QPainter(image)
    try:
        layer.paint(painter, (0, 0), None)
    finally:
        painter.end()
    assert 7 <= stroke_rows(image, 200, RED, (85, 115)) <= 9       # 윗변(y 100)이 8픽셀 두께
