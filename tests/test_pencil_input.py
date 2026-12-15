"""펜슬 입력 — 영상 위젯(CustomVideoWidget)이 펜·마우스 끌기를 자유 곡선 획으로 받고, 긋는 동안 가벼운 미리보기를 보이고, RGB 프레임에서도
펜슬 주석은 주석 층(벡터)이 그림.

긋는 동안 위젯은 미리보기만 늘림(굽기·저장소·디스크 없음); 펜을 떼면 들어온 점(정규 좌표)을 annotationPencilFinished로 내고, 플레이어(Task 6)가
획으로 저장한 뒤 refresh_annotation_layer로 층을 다시 그림. 미리보기는 PENCIL_PREVIEW_CHUNK 점마다 아이템을 나눠 이벤트마다 바뀌는 경로가 작게.
이벤트는 QApplication.sendEvent(viewport, QMouseEvent(...))로 보내 버튼 상태를 정확히 줌.
"""

import math
from types import SimpleNamespace

import numpy as np
import pytest
from PyQt5.QtCore import QEvent, QPoint, QPointF, Qt
from PyQt5.QtGui import QMouseEvent, QPixmap
from PyQt5.QtWidgets import QApplication, QGraphicsPathItem, QGraphicsRectItem

from tests.native_fakes import (  # noqa: F401 (픽스처 — new_player는 native_fakes의 픽스처가 요청함)
    FAKE_HEIGHT,
    FAKE_WIDTH,
    fake_native_player,
    new_player,
    player_with_fake_native,
)
from tests.test_annotation_overlay import assert_untouched
from yesoncheck import video_widget
from yesoncheck.annotation_burn import burned_stroke_extent
from yesoncheck.annotation_overlay import PENCIL_DOT_HALF, PENCIL_THIN_DOT_HALF
from yesoncheck.pencil_strokes import new_pencil_item
from yesoncheck.video_widget import PENCIL_PREVIEW_CHUNK, CustomVideoWidget

RECT = {"type": "rect", "norm_x1": 0.25, "norm_y1": 0.25, "norm_x2": 0.75, "norm_y2": 0.75, "color": "#ff3333", "stroke_width": 3}


@pytest.fixture
def widget(qapp):
    w = CustomVideoWidget()
    w.resize(400, 300)
    w.video_item.setPixmap(QPixmap(320, 240))
    w.show()
    qapp.processEvents()
    yield w
    w.close()


def pencil(strokes, note_id="p1", color="#ff3333", stroke_width=3):
    item = new_pencil_item(strokes[0], color, stroke_width, note_id)
    item["strokes"] = list(strokes)
    return item


def center(widget):
    return widget.mapFromScene(widget.video_item.sceneBoundingRect().center())


def collect(signal):
    seen = []
    signal.connect(lambda *args: seen.append(args))
    return seen


def send(widget, kind, pos, button, buttons):
    event = QMouseEvent(kind, QPointF(pos), button, buttons, Qt.NoModifier)
    QApplication.sendEvent(widget.viewport(), event)


def press(widget, pos, button=Qt.LeftButton):
    send(widget, QEvent.MouseButtonPress, pos, button, button)


def move(widget, pos, buttons=Qt.LeftButton):
    send(widget, QEvent.MouseMove, pos, Qt.NoButton, buttons)


def release(widget, pos, button=Qt.LeftButton):
    send(widget, QEvent.MouseButtonRelease, pos, button, Qt.NoButton)


def stroke(widget, points):
    press(widget, points[0])
    for point in points[1:-1]:
        move(widget, point)
    release(widget, points[-1])


def pencil_mode(widget, stroke_width=3):
    widget.annotation_stroke_width = stroke_width
    widget.enable_annotation_mode(True, tool="pencil", color="#ff3333")


def chunk_items(widget):
    root = widget.annotation_preview_item
    return [root] + [child for child in root.childItems() if isinstance(child, QGraphicsPathItem)]


# ---------------------------------------------------------------- 입력


def test_pencil_press_does_not_probe_existing_annotations(widget):
    """펜슬 누름은 annotationMovePressed(플레이어가 기존 주석을 편집 대상으로 찾는 신호)를 내지 않고 annotationPencilStarted를 한 번."""
    moves = collect(widget.annotationMovePressed)
    started = collect(widget.annotationPencilStarted)
    pencil_mode(widget)
    press(widget, center(widget))
    release(widget, center(widget))
    assert moves == [] and len(started) == 1


def test_stroke_points_and_one_pixel_filter(widget):
    """뷰에서 1px보다 가까운 점은 버림(겹친 점) — 1px 떨어진 점은 받음. 점은 정규 좌표 [0, 1]."""
    pencil_mode(widget)
    finished = collect(widget.annotationPencilFinished)
    p = center(widget)
    stroke(widget, [p, p + QPoint(0, 0), p + QPoint(1, 0), p + QPoint(5, 0)])
    ((points,),) = finished
    assert len(points) == 3 and all(0 <= x <= 1 and 0 <= y <= 1 for x, y in points)
    assert points[0] == pytest.approx((0.5, 0.5), abs=0.01)
    assert points[1][0] > points[0][0] and points[2][0] > points[1][0]


def test_click_without_move_is_one_point_stroke(widget):
    """누름·놓음 같은 자리 → 점 1개의 획."""
    pencil_mode(widget)
    finished = collect(widget.annotationPencilFinished)
    p = center(widget)
    press(widget, p)
    release(widget, p)
    ((points,),) = finished
    assert len(points) == 1


def test_move_without_buttons_keeps_drawing(widget):
    """움직임 이벤트의 buttons()가 비어도 누름~놓음 사이면 이어 그림 (펜 입력이 버튼 상태를 빠뜨리는 경우)."""
    pencil_mode(widget)
    finished = collect(widget.annotationPencilFinished)
    a = center(widget)
    press(widget, a)
    move(widget, a + QPoint(10, 0), buttons=Qt.NoButton)
    release(widget, a + QPoint(20, 0))
    assert len(finished) == 1 and len(finished[0][0]) == 3


def test_points_outside_video_are_clamped(widget):
    """영상 밖(뷰 가장자리 여백)에서 시작·끝 → 첫 점·끝 점이 0 또는 1로 잘림."""
    rect = widget.video_item.sceneBoundingRect()
    top_left, bottom_right = widget.mapFromScene(rect.topLeft()), widget.mapFromScene(rect.bottomRight())
    assert top_left.x() > 3 and top_left.y() > 3, "시험 전제: 영상 둘레에 여백이 있어야 함"
    pencil_mode(widget)
    finished = collect(widget.annotationPencilFinished)
    press(widget, QPoint(1, 1))
    move(widget, center(widget))
    release(widget, bottom_right + QPoint(2, 2))
    ((points,),) = finished
    assert points[0] == (0.0, 0.0) and points[-1] == (1.0, 1.0)


def test_press_without_release_finishes_previous_stroke(widget):
    """놓음 없이 다시 누르면 앞 획을 먼저 끝내고(신호) 새 획을 시작."""
    pencil_mode(widget)
    finished = collect(widget.annotationPencilFinished)
    started = collect(widget.annotationPencilStarted)
    a = center(widget)
    press(widget, a)
    move(widget, a + QPoint(10, 0))
    press(widget, a + QPoint(0, 20))
    assert len(finished) == 1 and len(finished[0][0]) == 2
    release(widget, a + QPoint(0, 20))
    assert len(finished) == 2 and len(finished[1][0]) == 1 and len(started) == 2


def test_release_without_press_does_nothing(widget):
    pencil_mode(widget)
    finished = collect(widget.annotationPencilFinished)
    release(widget, center(widget))
    move(widget, center(widget) + QPoint(5, 0))
    assert finished == [] and widget.annotation_preview_item is None and not widget.pencil_stroke_active


def test_mode_off_discards_stroke_in_progress(widget):
    """긋는 중에 모드를 끄면(또는 도구를 바꾸면) 획을 버림 — 신호 없음, 미리보기 지움."""
    pencil_mode(widget)
    finished = collect(widget.annotationPencilFinished)
    a, b = center(widget), center(widget) + QPoint(10, 0)
    press(widget, a)
    move(widget, b)
    assert widget.pencil_stroke_active
    widget.enable_annotation_mode(False)
    release(widget, b)
    assert finished == [] and widget.annotation_preview_item is None and not widget.pencil_stroke_active


def test_tool_switch_discards_stroke_in_progress(widget):
    pencil_mode(widget)
    finished = collect(widget.annotationPencilFinished)
    a = center(widget)
    press(widget, a)
    move(widget, a + QPoint(10, 0))
    widget.enable_annotation_mode(True, tool="rect")
    assert finished == [] and widget.annotation_preview_item is None and not widget.pencil_stroke_active


def test_right_button_during_stroke_does_not_end_it(widget):
    pencil_mode(widget)
    finished = collect(widget.annotationPencilFinished)
    a = center(widget)
    press(widget, a)
    press(widget, a, button=Qt.RightButton)
    release(widget, a, button=Qt.RightButton)
    assert finished == [] and widget.pencil_stroke_active
    release(widget, a + QPoint(10, 0))
    assert len(finished) == 1 and len(finished[0][0]) == 2


def double_click(widget, pos, button=Qt.LeftButton):
    send(widget, QEvent.MouseButtonDblClick, pos, button, button)


def test_double_click_press_starts_a_stroke(widget):
    """빠른 톡-긋기: 누름·놓음 뒤 둘째 누름이 더블클릭으로 와도(QGraphicsView는 mousePressEvent를 부르지 않음) 그 누름이 획을 시작 —
    점 하나 + 끌기 획, 둘째 획이 움직임 자리들을 담음 (최종 리뷰 F1)."""
    pencil_mode(widget)
    started = collect(widget.annotationPencilStarted)
    finished = collect(widget.annotationPencilFinished)
    a = center(widget)
    press(widget, a)
    release(widget, a)
    double_click(widget, a)
    assert widget.pencil_stroke_active
    move(widget, a + QPoint(10, 0))
    move(widget, a + QPoint(20, 0))
    release(widget, a + QPoint(30, 0))
    assert len(started) == 2 and len(finished) == 2
    assert len(finished[0][0]) == 1 and len(finished[1][0]) == 4
    xs = [x for x, _y in finished[1][0]]
    assert xs == sorted(xs) and xs[-1] > xs[0]


@pytest.mark.parametrize("state", ["rect", "mode_off", "right_button"])
def test_double_click_outside_pencil_does_not_draw(widget, state):
    if state == "rect":
        widget.enable_annotation_mode(True, tool="rect", color="#ff3333")
    elif state == "mode_off":
        pencil_mode(widget)
        widget.enable_annotation_mode(False)
    else:
        pencil_mode(widget)
    started = collect(widget.annotationPencilStarted)
    finished = collect(widget.annotationPencilFinished)
    a = center(widget)
    button = Qt.RightButton if state == "right_button" else Qt.LeftButton
    double_click(widget, a, button)
    release(widget, a, button)
    assert started == [] and finished == [] and not widget.pencil_stroke_active


def test_double_click_exception_is_reported_not_raised(widget, monkeypatch):
    reports = []
    monkeypatch.setattr(video_widget, "error_window", SimpleNamespace(report_from_handler=lambda *args: reports.append(args)))
    pencil_mode(widget)

    def boom(_pos):
        raise RuntimeError("시험 오류")

    monkeypatch.setattr(widget, "_view_pos_to_normalized", boom)
    double_click(widget, center(widget))
    assert len(reports) == 1 and reports[0][0] == "[펜슬]" and not widget.pencil_stroke_active


def test_press_without_video_starts_nothing(qapp):
    w = CustomVideoWidget()
    w.resize(400, 300)
    w.show()
    qapp.processEvents()
    try:
        pencil_mode(w)
        started = collect(w.annotationPencilStarted)
        finished = collect(w.annotationPencilFinished)
        press(w, QPoint(200, 150))
        move(w, QPoint(210, 150))
        release(w, QPoint(220, 150))
        assert started == [] and finished == [] and w.annotation_preview_item is None and not w.pencil_stroke_active
    finally:
        w.close()


# ---------------------------------------------------------------- 미리보기


def test_preview_follows_and_is_removed(widget):
    pencil_mode(widget)
    a = center(widget)
    press(widget, a)
    move(widget, a + QPoint(10, 0))
    item = widget.annotation_preview_item
    assert item is not None and item.zValue() == 14 and item.pen().capStyle() == Qt.RoundCap
    assert item.pen().joinStyle() == Qt.RoundJoin and not item.pen().isCosmetic()
    assert item.pen().widthF() == burned_stroke_extent(widget.annotation_stroke_width)
    assert item.pen().color().name() == "#ff3333"
    release(widget, a + QPoint(10, 0))
    assert widget.annotation_preview_item is None


def test_preview_is_in_frame_pixels(widget):
    """미리보기 경로는 장면 좌표 = 프레임 픽셀 — 가운데 누름은 (160, 120)에서 시작."""
    pencil_mode(widget)
    a = center(widget)
    press(widget, a)
    move(widget, a + QPoint(20, 0))
    path = widget.annotation_preview_item.path()
    start = path.elementAt(0)
    assert (start.x, start.y) == pytest.approx((160, 120), abs=1)
    assert path.boundingRect().right() > 165


@pytest.mark.parametrize("stroke_width, half", [(3, PENCIL_DOT_HALF), (1, PENCIL_THIN_DOT_HALF)])
def test_one_point_preview_is_visible_dot(widget, stroke_width, half):
    """점 하나(누르고 아직 안 움직임) → 길이 0인 선은 Qt가 그리지 않으므로 가로 선분 x ± h (펜 폭 1이면 반 픽셀)."""
    pencil_mode(widget, stroke_width)
    press(widget, center(widget))
    rect = widget.annotation_preview_item.path().boundingRect()
    assert rect.width() == pytest.approx(2 * half) and rect.height() == 0
    assert rect.center().x() == pytest.approx(160, abs=1)


def test_finished_signal_comes_before_preview_removal(widget):
    """놓을 때: 신호를 내는 동안 미리보기는 아직 있고(플레이어가 층을 먼저 고침 — 깜빡임 없음) 획은 이미 끝난 상태."""
    pencil_mode(widget)
    seen = []
    widget.annotationPencilFinished.connect(
        lambda points: seen.append((widget.annotation_preview_item is not None, widget.pencil_stroke_active))
    )
    a = center(widget)
    press(widget, a)
    move(widget, a + QPoint(10, 0))
    release(widget, a + QPoint(10, 0))
    assert seen == [(True, False)] and widget.annotation_preview_item is None


def test_preview_is_chunked_and_only_last_chunk_changes(widget):
    """긴 획: PENCIL_PREVIEW_CHUNK 마디마다 아이템이 나뉘고(루트 + 자식), 움직임 한 번에는 마지막 아이템의 경로만 바뀜 — 다시 그릴 영역이 작게."""
    pencil_mode(widget)
    start = widget.mapFromScene(widget.video_item.sceneBoundingRect().topLeft()) + QPoint(10, 20)
    points = [start + QPoint(3 * i, i % 7) for i in range(100)]
    press(widget, points[0])
    for point in points[1:]:
        move(widget, point)
    items = chunk_items(widget)
    assert len(items) == math.ceil((len(points) - 2) / PENCIL_PREVIEW_CHUNK)  # 굳은 마디 = 점 수 − 2 (첫 마디는 꼬리)
    before = [item.path() for item in items]

    move(widget, points[-1] + QPoint(3, 0))

    after_items = chunk_items(widget)
    assert after_items == items  # 99 → 100 마디: 마디 수가 같음(5개)
    for old, item in zip(before[:-1], items[:-1]):
        assert item.path() == old
    assert after_items[-1].path() != before[-1]
    whole = after_items[0].path().boundingRect()
    for item in after_items[1:]:
        whole = whole.united(item.path().boundingRect())
    last = after_items[-1].path().boundingRect()
    assert last.width() < whole.width() / 3


def test_chunks_join_without_gap(widget):
    """다음 마디의 경로는 앞 마디가 끝난 자리에서 시작 — 선이 끊기지 않음."""
    pencil_mode(widget)
    start = widget.mapFromScene(widget.video_item.sceneBoundingRect().topLeft()) + QPoint(10, 20)
    press(widget, start)
    for i in range(1, 60):
        move(widget, start + QPoint(4 * i, i % 5))
    items = chunk_items(widget)
    assert len(items) >= 3
    for previous, item in zip(items, items[1:]):
        assert item.path().elementAt(0).x == pytest.approx(previous.path().currentPosition().x())
        assert item.path().elementAt(0).y == pytest.approx(previous.path().currentPosition().y())
    for item in items:
        assert item.zValue() in (14, 0) and item.pen() == items[0].pen()
    release(widget, start + QPoint(250, 0))
    assert widget.annotation_preview_item is None


def scene_of(widget, view_pos):
    """위젯이 그 뷰 좌표의 점을 두는 장면 좌표(정규 좌표를 거침)."""
    return widget._normalized_point_to_scene(*widget._view_pos_to_normalized(QPointF(view_pos)))


def test_preview_reaches_pen_tip_after_every_move(widget):
    """긋는 동안 미리보기의 끝(마지막 묶음 경로의 currentPosition)은 늘 마지막 점 — 중점이 아니라 펜 끝 (Ruling 13)."""
    pencil_mode(widget)
    a = center(widget)
    press(widget, a)
    for i in range(1, 40):
        point = a + QPoint(7 * i - 100, (i * 13) % 23 - 11)
        move(widget, point)
        tip = chunk_items(widget)[-1].path().currentPosition()
        expected = scene_of(widget, point)
        assert tip.x() == pytest.approx(expected.x(), abs=1e-6) and tip.y() == pytest.approx(expected.y(), abs=1e-6), i


def test_two_points_preview_is_one_straight_segment(widget):
    pencil_mode(widget)
    a, b = center(widget), center(widget) + QPoint(15, 6)
    press(widget, a)
    move(widget, b)
    path = widget.annotation_preview_item.path()
    assert path.elementCount() == 2
    first, second = path.elementAt(0), path.elementAt(1)
    assert first.isMoveTo() and second.isLineTo()
    pa, pb = scene_of(widget, a), scene_of(widget, b)
    assert (first.x, first.y) == pytest.approx((pa.x(), pa.y())) and (second.x, second.y) == pytest.approx((pb.x(), pb.y()))


def test_preview_tail_does_not_accumulate(widget):
    """꼬리 선분은 하나뿐: 점 n개(첫 묶음)의 경로 원소 수 = moveTo 1 + 굳은 2차 곡선 (n − 2)개 × 3(Qt는 3차 곡선 원소 3개로 둠) + 꼬리 lineTo 1.
    앞 점(꼬리 끝이었다가 제어점이 된 점)은 가운데 lineTo로 남지 않음."""
    pencil_mode(widget)
    a = center(widget) + QPoint(-80, 0)
    press(widget, a)
    tails = []
    for n in range(2, PENCIL_PREVIEW_CHUNK):  # 점 n개 — 모두 첫 묶음 안
        point = a + QPoint(6 * (n - 1), (n * 5) % 9)
        move(widget, point)
        path = widget.annotation_preview_item.path()
        assert path.elementCount() == 1 + 3 * (n - 2) + 1, n
        line_tos = [i for i in range(path.elementCount()) if path.elementAt(i).isLineTo()]
        assert line_tos == [path.elementCount() - 1], n
        for old in tails:
            assert all(
                not (path.elementAt(i).isLineTo() and (path.elementAt(i).x, path.elementAt(i).y) == pytest.approx((old.x(), old.y())))
                for i in range(path.elementCount() - 1)
            )
        tails.append(scene_of(widget, point))


def test_finished_chunks_have_no_tail_and_stay_put(widget):
    """묶음이 셋 이상: 앞 묶음들은 꼬리 없이(lineTo 없음) 굳은 자리에서 끝나고 움직임 한 번에 바뀌지 않음, 각 묶음은 앞 묶음의 끝에서 시작."""
    pencil_mode(widget)
    start = widget.mapFromScene(widget.video_item.sceneBoundingRect().topLeft()) + QPoint(10, 20)
    press(widget, start)
    for i in range(1, 3 * PENCIL_PREVIEW_CHUNK + 5):
        move(widget, start + QPoint(3 * i, i % 6))
    items = chunk_items(widget)
    assert len(items) >= 3
    before = [item.path() for item in items]
    move(widget, start + QPoint(3 * (3 * PENCIL_PREVIEW_CHUNK + 5), 2))
    after = chunk_items(widget)
    assert after[: len(items) - 1] == items[:-1]
    for item, old in zip(items[:-1], before[:-1]):
        path = item.path()
        assert path == old
        assert not any(path.elementAt(i).isLineTo() for i in range(path.elementCount()))
    for previous, item in zip(after, after[1:]):
        end, first = previous.path().currentPosition(), item.path().elementAt(0)
        assert (first.x, first.y) == pytest.approx((end.x(), end.y()))


# ---------------------------------------------------------------- 다른 도구·오류


def test_other_tools_unchanged(widget):
    """rect 도구는 지금처럼 annotationMovePressed를 내고 annotationShapeFinished로 끝남 — 펜슬 신호 없음."""
    widget.enable_annotation_mode(True, tool="rect", color="#ff3333")
    moves = collect(widget.annotationMovePressed)
    shapes = collect(widget.annotationShapeFinished)
    started = collect(widget.annotationPencilStarted)
    finished = collect(widget.annotationPencilFinished)
    a = center(widget)
    press(widget, a)
    move(widget, a + QPoint(40, 30))
    assert isinstance(widget.annotation_preview_item, QGraphicsRectItem)
    release(widget, a + QPoint(40, 30))
    assert len(moves) == 1 and len(shapes) == 1 and shapes[0][0]["type"] == "rect"
    assert started == [] and finished == [] and not widget.pencil_stroke_active


def test_handler_exception_is_reported_not_raised(widget, monkeypatch):
    """신호를 내기 전 위젯 코드에서 예외 → report_from_handler 한 번, 이벤트 함수 밖으로 새지 않음, 획은 버림."""
    reports = []
    monkeypatch.setattr(video_widget, "error_window", SimpleNamespace(report_from_handler=lambda *args: reports.append(args)))
    pencil_mode(widget)
    started = collect(widget.annotationPencilStarted)

    def boom(_pos):
        raise RuntimeError("시험 오류")

    monkeypatch.setattr(widget, "_view_pos_to_normalized", boom)
    press(widget, center(widget))
    assert len(reports) == 1 and reports[0][0] == "[펜슬]"
    assert started == [] and not widget.pencil_stroke_active and widget.annotation_preview_item is None


def test_move_exception_discards_stroke(widget, monkeypatch):
    reports = []
    monkeypatch.setattr(video_widget, "error_window", SimpleNamespace(report_from_handler=lambda *args: reports.append(args)))
    pencil_mode(widget)
    finished = collect(widget.annotationPencilFinished)
    a = center(widget)
    press(widget, a)

    def boom(_pos):
        raise RuntimeError("시험 오류")

    monkeypatch.setattr(widget, "_view_pos_to_normalized", boom)
    move(widget, a + QPoint(10, 0))
    release(widget, a + QPoint(10, 0))
    assert len(reports) == 1 and finished == []
    assert not widget.pencil_stroke_active and widget.annotation_preview_item is None


# ---------------------------------------------------------------- 층 (RGB 프레임)


def test_rgb_frame_shows_only_provider_pencils(widget):
    widget.set_pencil_provider(lambda: [pencil(["1,1 60000,60000"])])
    widget.updateFrame(np.zeros((180, 320, 3), np.uint8), None)
    layer = widget.annotation_overlay
    assert layer.isVisible()
    assert [type(c).__name__ for c in layer.childItems()] == ["QGraphicsPathItem"]


def test_rgb_frame_without_pencils_clears_layer(widget):
    widget.set_pencil_provider(lambda: [pencil(["1,1 60000,60000"])])
    widget.updateFrame(np.zeros((180, 320, 3), np.uint8), None)
    assert widget.annotation_overlay.isVisible()
    widget.set_pencil_provider(lambda: ())
    widget.updateFrame(np.zeros((180, 320, 3), np.uint8), None)
    assert not widget.annotation_overlay.isVisible() and widget.annotation_overlay.childItems() == []


def test_rgb_frame_without_provider_clears_layer(widget):
    widget.updateFrame(np.zeros((180, 320, 3), np.uint8), None)
    assert not widget.annotation_overlay.isVisible() and widget.annotation_overlay.childItems() == []


def test_refresh_annotation_layer_uses_last_frame_kind(widget):
    """rgb → 펜슬 공급자로 층만 다시; 빈 화면(None) 뒤에는 아무것도 하지 않음."""
    notes = []
    widget.set_pencil_provider(lambda: list(notes))
    widget.refresh_annotation_layer()  # 아직 프레임이 없음 — 아무것도
    assert not widget.annotation_overlay.isVisible()

    widget.updateFrame(np.zeros((180, 320, 3), np.uint8), None)
    assert not widget.annotation_overlay.isVisible()
    notes.append(pencil(["1,1 60000,60000"]))
    widget.refresh_annotation_layer()
    assert widget.annotation_overlay.isVisible()
    assert widget.annotation_overlay.rect().width() == 320 and widget.annotation_overlay.rect().height() == 180

    widget.updateFrame(None, None)
    assert not widget.annotation_overlay.isVisible()
    widget.refresh_annotation_layer()
    assert not widget.annotation_overlay.isVisible() and widget.annotation_overlay.childItems() == []


def test_set_pencil_provider_requires_callable(widget):
    with pytest.raises(TypeError):
        widget.set_pencil_provider([pencil(["1,1 2,2"])])


# ---------------------------------------------------------------- 플레이어 수준 (네이티브 대역 — 공급자는 위젯에 직접)


def test_native_frame_layer_includes_pencils(player_with_fake_native):
    """네이티브 A → 층에 도형 + 펜슬 (주석 공급자가 둘 다 줌); refresh_annotation_layer도 같은 층."""
    rig = player_with_fake_native
    widget = rig.player.videoWidget
    notes = [RECT, pencil(["1,1 60000,60000"])]
    widget.set_annotation_provider(lambda: list(notes))
    rig.player.update_frame()
    kinds = sorted(type(c).__name__ for c in widget.annotation_overlay.childItems())
    assert widget.annotation_overlay.isVisible() and kinds == ["QGraphicsPathItem", "QGraphicsRectItem"]

    notes.pop(0)
    widget.refresh_annotation_layer()
    assert [type(c).__name__ for c in widget.annotation_overlay.childItems()] == ["QGraphicsPathItem"]
    assert widget.annotation_overlay.rect().width() == FAKE_WIDTH and widget.annotation_overlay.rect().height() == FAKE_HEIGHT
    assert_untouched(rig)


def test_rgb_a_with_native_b_shows_pencils(fake_native_player):
    """섞인 프레임(A = RGB, B = 네이티브) → 층에 펜슬만 (도형은 A에 구움)."""
    rig = fake_native_player(ab=True, native="B", size=(32, 16), count=24)
    player, widget = rig.player, rig.player.videoWidget
    player.wipeXButton.setChecked(True)
    widget.set_pencil_provider(lambda: [pencil(["1,1 60000,60000"])])
    widget.set_annotation_provider(lambda: [RECT])
    player.update_frame()
    layer = widget.annotation_overlay
    assert layer.isVisible() and [type(c).__name__ for c in layer.childItems()] == ["QGraphicsPathItem"]
    assert layer.rect().width() == 32 and layer.rect().height() == 16
    assert_untouched(rig)
