"""펜슬 주석 — 주석 층의 전용 길 (주석 하나에 경로 하나, 늘어난 획만 덧붙임).

굽기(cv2)와의 비교(test_pencil_item_matches_burn_within_half_pixel) 실측 (320×180, 이 기계의 Qt 5.15 offscreen + OpenCV):
- 꺾은선 둘: 열별 잉크 무게 중심(행)의 평균 차 ≤ 0.31px, 잉크 비(층/굽기) 굵기 3·8은 0.88~0.97, 굵기 1은 0.64~0.72
  (전체 무게 중심은 cv2의 안티앨리어싱 선이 기울기마다 잉크 무게가 달라 0.53~1.8px 어긋남 — 위치 오차가 아님)
- 점 하나: 무게 중심 거리 ≤ 0.14px, 잉크 비 굵기 3·8은 0.92~1.21, 굵기 1은 0.43~0.48(굽기는 약 4픽셀 분, 층은 약 2픽셀 분)
"""
import numpy as np
import pytest
from PyQt5.QtWidgets import QGraphicsPathItem, QGraphicsRectItem

from tests.test_annotation_overlay import H, W, ann, burned, new_layer, render_layer
from yesoncheck import annotation_overlay
from yesoncheck.pencil_strokes import grid_to_pixels, new_pencil_item, parse_stroke


def pencil(strokes, width=3, color="#ff3333", id="p1"):
    item = new_pencil_item("0,0", color, width, id)
    item["strokes"] = list(strokes)
    return item


def count_calls(monkeypatch, module, name):
    """module.name을 부른 인자를 모으는 목록 — 진짜 함수를 그대로 부름."""
    calls = []
    real = getattr(module, name)

    def wrapper(arg, *rest, **kw):
        calls.append(arg)
        return real(arg, *rest, **kw)

    monkeypatch.setattr(module, name, wrapper)
    return calls


def ink(image):
    return float(image[..., 0].astype(float).sum())


def centroid(image):
    red = image[..., 0].astype(float)
    ys, xs = np.mgrid[0 : red.shape[0], 0 : red.shape[1]]
    return (float((red * xs).sum() / red.sum()), float((red * ys).sum() / red.sum()))


def column_centres(image):
    """열마다 (잉크 가중 평균 행, 열의 잉크 합)."""
    red = image[..., 0].astype(float)
    rows = np.arange(red.shape[0])[:, None]
    sums = red.sum(axis=0)
    centres = (red * rows).sum(axis=0) / np.where(sums > 0, sums, 1)
    return centres, sums


def path_items(layer):
    return [c for c in layer.childItems() if isinstance(c, QGraphicsPathItem)]


def path_points(item):
    path = item.path()
    return [(path.elementAt(i).x, path.elementAt(i).y) for i in range(path.elementCount())]


@pytest.mark.parametrize("strokes", [["0,32768 65535,32768"], ["6553,6553 30000,40000 60000,10000"], ["32768,32768"]])
@pytest.mark.parametrize("width", [1, 3, 8])
def test_pencil_item_matches_burn_within_half_pixel(qapp, strokes, width):
    """층과 굽기가 같은 자리에 같은 잉크 — 실측값은 모듈 설명."""
    annotation = pencil(strokes, width=width)
    layer = new_layer([annotation])
    drawn_img = render_layer(layer)
    burned_img = burned([annotation])
    ratio = ink(drawn_img) / ink(burned_img)
    if strokes == ["32768,32768"]:
        cx, cy = centroid(drawn_img)
        bx, by = centroid(burned_img)
        assert np.hypot(cx - bx, cy - by) <= 0.3
        if width == 1:
            assert ink(drawn_img) >= 255
            assert 0.35 <= ratio <= 1.0
        else:
            assert 0.75 <= ratio <= 1.35
        return
    d_centres, d_sums = column_centres(drawn_img)
    b_centres, b_sums = column_centres(burned_img)
    both = (d_sums > 200) & (b_sums > 200)
    assert both.sum() > 100
    assert np.abs(d_centres[both] - b_centres[both]).mean() <= 0.35
    low, high = (0.55, 1.0) if width == 1 else (0.85, 1.15)
    assert low <= ratio <= high


def test_path_points_are_grid_to_pixels_without_half_pixel_shift(qapp):
    stroke = "6553,6553 30000,40000 60000,10000"
    layer = new_layer([pencil([stroke])])
    (item,) = path_items(layer)
    expected = grid_to_pixels(parse_stroke(stroke), W, H)
    got = path_points(item)
    assert len(got) == len(expected)
    for (gx, gy), (ex, ey) in zip(got, expected):
        assert abs(gx - ex) < 1e-6 and abs(gy - ey) < 1e-6


@pytest.mark.parametrize("width", [1, 3])
def test_single_point_stroke_is_visible_and_centred(qapp, width):
    layer = new_layer([pencil(["32768,32768"], width=width)])
    assert ink(render_layer(layer)) >= 255
    (item,) = path_items(layer)
    centre = item.path().boundingRect().center()
    ex, ey = grid_to_pixels([(32768, 32768)], W, H)[0]
    assert abs(centre.x() - ex) < 1e-6 and abs(centre.y() - ey) < 1e-6


def test_native_path_draws_pencils_with_shapes(qapp):
    layer = new_layer([ann("rect", stroke_width=3), pencil(["0,0 65535,65535"])])
    kinds = sorted(type(c).__name__ for c in layer.childItems())
    assert kinds == ["QGraphicsPathItem", "QGraphicsRectItem"]
    path_item = next(c for c in layer.childItems() if isinstance(c, QGraphicsPathItem))
    assert path_item.zValue() > max(c.zValue() for c in layer.childItems() if c is not path_item)


def test_pencils_only_removes_shape_items(qapp):
    layer = new_layer([ann("rect"), pencil(["1,1 2,2"])])
    layer.set_pencils_only([ann("rect"), pencil(["1,1 2,2"])], W, H)
    assert [type(c).__name__ for c in layer.childItems()] == ["QGraphicsPathItem"] and layer.isVisible()
    layer.set_pencils_only([ann("rect")], W, H)
    assert layer.childItems() == [] and not layer.isVisible()


def test_pencils_only_keeps_layer_rect_at_frame(qapp):
    from yesoncheck.annotation_overlay import AnnotationOverlay

    layer = AnnotationOverlay()
    layer.set_pencils_only([pencil(["1,1 2,2"])], 640, 360)
    assert (layer.rect().width(), layer.rect().height()) == (640, 360)


def test_unchanged_note_is_not_touched(qapp, monkeypatch):
    calls = count_calls(monkeypatch, annotation_overlay, "parse_stroke")
    layer = new_layer([pencil(["1,1 2,2"], id="p")])
    calls.clear()
    (before,) = path_items(layer)
    layer.set_annotations([pencil(["1,1 2,2"], id="p")], W, H)
    assert calls == []
    assert path_items(layer) == [before]


def stroke_items(layer):
    """(루트, 자식 아이템들) — 주석 하나의 획 아이템을 획 차례로: 루트가 0번 획, 자식이 1번 획부터."""
    (root,) = path_items(layer)
    return [root] + [c for c in root.childItems() if isinstance(c, QGraphicsPathItem)]


def test_each_stroke_is_its_own_item(qapp):
    from yesoncheck.annotation_overlay import PENCIL_Z

    strokes = ["100,100 20000,30000", "40000,100 50000,60000 60000,1000", "5,5", "9000,9000 9100,9500", "30000,30000 40000,50000"]
    layer = new_layer([pencil(strokes)])
    (root,) = layer.childItems()
    assert isinstance(root, QGraphicsPathItem) and root.zValue() == PENCIL_Z
    items = stroke_items(layer)
    assert len(root.childItems()) == 4 and len(items) == 5
    for item, stroke in zip(items, strokes):
        points = grid_to_pixels(parse_stroke(stroke), W, H)
        got = path_points(item)
        if len(points) == 1:  # 점 하나는 짧은 선분 — 가운데가 그 점
            assert len(got) == 2
            assert abs((got[0][0] + got[1][0]) / 2 - points[0][0]) < 1e-6 and got[0][1] == points[0][1]
        else:
            assert got == pytest.approx(points)


def test_appending_a_stroke_parses_only_the_new_stroke(qapp, monkeypatch):
    """150획 묶음에 한 획 → parse_stroke 1번, 기존 150개 아이템은 같은 객체·같은 경로. 획을 빼면(되돌리기) 0번 —
    예전 규칙(주석 하나에 경로 하나)에서는 149번이었음."""
    strokes = [f"{i},{i} {i + 100},{i}" for i in range(150)]
    layer = new_layer([pencil(strokes, id="p")])
    calls = count_calls(monkeypatch, annotation_overlay, "parse_stroke")
    before = stroke_items(layer)
    ids = [id(i) for i in before]
    paths = [path_points(i) for i in before]
    layer.set_annotations([pencil(strokes + ["5,5 9,9"], id="p")], W, H)
    assert calls == ["5,5 9,9"]
    after = stroke_items(layer)
    assert len(after) == 151
    assert [id(i) for i in after[:150]] == ids and [path_points(i) for i in after[:150]] == paths
    assert path_points(after[-1]) == pytest.approx(grid_to_pixels([(5, 5), (9, 9)], W, H))
    calls.clear()
    layer.set_annotations([pencil(strokes, id="p")], W, H)
    assert calls == []
    final = stroke_items(layer)
    assert len(final) == 150 and [id(i) for i in final] == ids and [path_points(i) for i in final] == paths


def test_changed_middle_stroke_rebuilds_from_that_stroke(qapp, monkeypatch):
    strokes = [f"{i * 1000},100 {i * 1000 + 500},900" for i in range(6)]
    layer = new_layer([pencil(strokes, id="p")])
    before = stroke_items(layer)
    calls = count_calls(monkeypatch, annotation_overlay, "parse_stroke")
    changed = list(strokes)
    changed[3] = "7,7 8,8"
    layer.set_annotations([pencil(changed, id="p")], W, H)
    assert calls == changed[3:]
    after = stroke_items(layer)
    assert len(after) == 6
    assert [a is b for a, b in zip(after[:3], before[:3])] == [True] * 3
    assert path_points(after[3]) == pytest.approx(grid_to_pixels([(7, 7), (8, 8)], W, H))


def test_changed_first_stroke_rebuilds_the_note(qapp, monkeypatch):
    strokes = ["1,1 100,100", "200,200 300,300", "400,400 500,500"]
    layer = new_layer([pencil(strokes, id="p")])
    root = path_items(layer)[0]
    calls = count_calls(monkeypatch, annotation_overlay, "parse_stroke")
    layer.set_annotations([pencil(["9,9 90,90"] + strokes[1:], id="p")], W, H)
    assert calls == ["9,9 90,90"] + strokes[1:]
    items = stroke_items(layer)
    assert len(items) == 3 and items[0] is not root
    assert path_points(items[0]) == pytest.approx(grid_to_pixels([(9, 9), (90, 90)], W, H))


def test_duplicate_ids_raise(qapp):
    with pytest.raises(ValueError, match="dup"):
        new_layer([pencil(["1,1 2,2"], id="dup"), pencil(["3,3 4,4"], id="dup")])


def test_shrink_and_removal_leave_no_dangling_items(qapp):
    strokes = ["1,1 100,100", "200,200 300,300", "400,400 500,500"]
    layer = new_layer([pencil(strokes, id="p")])
    layer.set_annotations([pencil(strokes[:1], id="p")], W, H)
    assert len(stroke_items(layer)) == 1 and path_items(layer)[0].childItems() == []
    layer.set_annotations([pencil(strokes, id="p")], W, H)
    layer.set_annotations([pencil([], id="p")], W, H)
    assert layer.childItems() == [] and layer._pencils == {} and not layer.isVisible()
    layer.set_pencils_only([pencil(strokes, id="p")], W, H)
    layer.clear()
    assert layer.childItems() == [] and layer._pencils == {}


def test_many_strokes_render_like_before(qapp):
    """획 20개 — 굽기와 같은 잉크(열별 무게 중심 평균 차 ≤ 0.35px, 잉크 비 0.85~1.15), 한 번에 준 것과 한 획씩 붙인 것은 그림이 같음."""
    rng = np.random.default_rng(7)
    strokes = []
    for index in range(20):  # 획마다 겹치지 않는 가로 띠·완만한 기울기 — 열별 무게 중심 비교가 한 획만 보게
        left = 1000 + index * 3100
        base = int(rng.integers(3000, 62000))
        points = [(left + k * 600, base + int(rng.integers(-400, 400))) for k in range(4)]  # 완만한 기울기 — 열 무게 중심이 안정
        strokes.append(" ".join(f"{px},{py}" for px, py in points))
    annotation = pencil(strokes, width=3)
    layer = new_layer([annotation])
    drawn_img = render_layer(layer)
    burned_img = burned([annotation])
    d_centres, d_sums = column_centres(drawn_img)
    b_centres, b_sums = column_centres(burned_img)
    both = (d_sums > 200) & (b_sums > 200)
    assert both.sum() > 30
    assert np.abs(d_centres[both] - b_centres[both]).mean() <= 0.35
    assert 0.85 <= ink(drawn_img) / ink(burned_img) <= 1.15
    grown = new_layer([pencil(strokes[:1], id="p1")])
    for count in range(2, 21):
        grown.set_annotations([pencil(strokes[:count], id="p1")], W, H)
    assert np.array_equal(render_layer(grown), drawn_img)


def test_color_width_or_size_change_rebuilds(qapp):
    layer = new_layer([pencil(["1,1 60000,60000"], id="p", color="#ff3333", width=3)])
    (item,) = path_items(layer)
    assert item.pen().color().name() == "#ff3333" and item.pen().widthF() == 5

    layer.set_annotations([pencil(["1,1 60000,60000"], id="p", color="#3366ff", width=3)], W, H)
    (item,) = path_items(layer)
    assert item.pen().color().name() == "#3366ff"

    layer.set_annotations([pencil(["1,1 60000,60000"], id="p", color="#3366ff", width=8)], W, H)
    (item,) = path_items(layer)
    assert item.pen().widthF() == 9

    layer.set_annotations([pencil(["1,1 60000,60000"], id="p", color="#3366ff", width=8)], 640, 360)
    (item,) = path_items(layer)
    assert path_points(item)[1] == pytest.approx(grid_to_pixels([(60000, 60000)], 640, 360)[0])


def test_pen_style_is_round_non_cosmetic_without_brush(qapp):
    from PyQt5.QtCore import Qt

    layer = new_layer([pencil(["1,1 60000,60000"])])
    (item,) = path_items(layer)
    assert item.pen().capStyle() == Qt.RoundCap and item.pen().joinStyle() == Qt.RoundJoin
    assert not item.pen().isCosmetic() and item.brush().style() == Qt.NoBrush


def test_removed_note_item_is_dropped(qapp):
    layer = new_layer([pencil(["1,1 2,2"], id="a"), pencil(["3,3 4,4"], id="b")])
    assert len(path_items(layer)) == 2
    layer.set_annotations([pencil(["3,3 4,4"], id="b")], W, H)
    assert len(path_items(layer)) == 1
    layer.set_annotations([], W, H)
    assert layer.childItems() == [] and not layer.isVisible()


def test_overlay_draws_strokes_with_third_value(qapp):
    """x,y,p 획도 그려짐 — 셋째 값이 없는 같은 획과 경로가 같음."""
    with_p = new_layer([pencil(["100,200,30 30000,40000,255 60000,10000,7"])])
    without_p = new_layer([pencil(["100,200 30000,40000 60000,10000"])])
    assert path_points(path_items(with_p)[0]) == path_points(path_items(without_p)[0])


def test_empty_strokes_note_draws_nothing(qapp):
    layer = new_layer([pencil([])])
    assert layer.childItems() == [] and not layer.isVisible()


def test_note_without_id_raises(qapp):
    item = pencil(["1,1 2,2"])
    del item["id"]
    with pytest.raises(KeyError):
        new_layer([item])


def test_clear_removes_pencils(qapp):
    layer = new_layer([pencil(["1,1 2,2"]), ann("rect")])
    layer.clear()
    assert layer.childItems() == [] and not layer.isVisible()
    layer.set_annotations([pencil(["1,1 2,2"])], W, H)
    assert layer.isVisible()


def test_pencil_does_not_make_shape_children(qapp):
    layer = new_layer([pencil(["1,1 2,2"])])
    assert not any(isinstance(c, QGraphicsRectItem) for c in layer.childItems())


def test_moved_note_rebuilds_its_paths_and_unchanged_note_keeps_items(qapp):
    """옮긴 메모(획 수는 같고 내용이 모두 바뀜 — 펜슬 메모 옮기기)는 경로를 새로, 다시 그려도 안 바뀐 메모는 같은 아이템 (2026-12-15)."""
    from yesoncheck.pencil_strokes import move_strokes

    strokes = ["1000,1000 5000,9000", "7000,7000 8000,2000,40", "3000,3000"]
    other = pencil(["20000,20000 30000,30000"], id="q")
    layer = new_layer([pencil(strokes, id="p"), other])
    q_items = [c for c in path_items(layer) if path_points(c)[0] == pytest.approx(grid_to_pixels([(20000, 20000)], W, H)[0])]
    moved = move_strokes(strokes, 0.1, 0.05)
    layer.set_annotations([pencil(moved, id="p"), other], W, H)
    p_root = [c for c in path_items(layer) if c not in q_items]
    (root,) = p_root
    items = [root] + [c for c in root.childItems() if isinstance(c, QGraphicsPathItem)]
    assert len(items) == 3
    assert path_points(items[0]) == pytest.approx(grid_to_pixels(parse_stroke(moved[0]), W, H))
    assert path_points(items[1]) == pytest.approx(grid_to_pixels(parse_stroke(moved[1]), W, H))
    assert [c for c in path_items(layer) if c in q_items] == q_items  # 안 바뀐 메모는 같은 객체
