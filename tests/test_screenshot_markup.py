"""스크린샷 표시 그리기 — 화면(paint_marks)과 그림(draw_marks_on_image)이 같은 그리기 코드, 표시 묶음(MarkLayer)."""

import numpy as np
import pytest
from PyQt5.QtGui import QColor, QImage, QPainter, QTransform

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
        bad = sm.Mark("text", "#ff3333", 4, ((10, 10), (50, 50)))   # 모르는 도구 — 직접 만듦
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
