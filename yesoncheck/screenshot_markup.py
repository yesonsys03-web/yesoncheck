"""스크린샷 틀 안 표시 그리기 — 화면(`paint_marks`)과 찍은 그림(`draw_marks_on_image`)이 같은 그리기 코드, 틀이 쥐는 표시 묶음(`MarkLayer`).

표시의 좌표·굵기는 전역 논리 픽셀(`screenshot_marks` 참고). 화면은 `origin`(그리는 장치의 전역 왼쪽 위)을 빼서,
그림은 `scale_for`의 배율로 늘린 뒤 영역의 왼쪽 위를 빼서 같은 `_paint_one`으로 그림 — 화면에서 본 표시 = 그림의 표시.
"""

from typing import Iterable, List, Optional, Sequence, Tuple

from PyQt5.QtCore import QPointF, QRectF, Qt
from PyQt5.QtGui import QBrush, QColor, QImage, QPainter, QPainterPath, QPen

from yesoncheck import screenshot_marks as sm
from yesoncheck import screenshot_rules as sr


def _paint_one(painter: QPainter, mark: sm.Mark) -> None:
    """표시 하나를 painter의 지금 좌표계(전역 논리 좌표)로 그림. 펜·붓은 부른 쪽이 되돌림."""
    color = QColor(mark.color)
    pts = [QPointF(float(x), float(y)) for x, y in mark.points]
    if mark.tool == "pencil" and all(p == pts[0] for p in pts):
        radius = mark.width / 2
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(color))
        painter.drawEllipse(pts[0], radius, radius)
        return
    pen = QPen(color)
    pen.setWidthF(float(mark.width))
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.NoBrush)
    if mark.tool == "pencil":
        path = QPainterPath(pts[0])
        for p in pts[1:]:
            path.lineTo(p)
        painter.drawPath(path)
        return
    first, last = pts[0], pts[-1]
    if mark.tool == "rect":
        painter.drawRect(QRectF(first, last).normalized())
    elif mark.tool == "ellipse":
        painter.drawEllipse(QRectF(first, last).normalized())
    elif mark.tool == "line":
        painter.drawLine(first, last)
    elif mark.tool == "arrow":
        painter.drawLine(first, last)
        a, b = sm.arrow_head(mark.points[0], mark.points[-1], mark.width)
        path = QPainterPath(QPointF(*a))
        path.lineTo(last)
        path.lineTo(QPointF(*b))
        painter.drawPath(path)
    else:
        raise ValueError(f"그릴 수 없는 표시 도구: {mark.tool!r}")


def paint_marks(painter: QPainter, marks: Iterable[sm.Mark], origin: Tuple[float, float],
                clip: Optional[sr.Rect]) -> None:
    """전역 좌표의 표시를 `origin`을 뺀 자리에 그림. `clip`(전역)이 있으면 그 안만. painter 상태는 되돌림."""
    painter.save()
    try:
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.translate(-float(origin[0]), -float(origin[1]))
        if clip is not None:
            painter.setClipRect(QRectF(*clip), Qt.IntersectClip)
        for mark in marks:
            if clip is not None and not sm.touches(mark, clip):
                continue
            _paint_one(painter, mark)
    finally:
        painter.restore()


def draw_marks_on_image(image: QImage, marks: Sequence[sm.Mark], rect: sr.Rect) -> int:
    """`rect` 영역을 찍은 그림(배율 1.0)에 표시를 그려 넣음. 돌려주는 값 = 영역과 겹쳐 그린 표시 수.

    그 수는 표시의 경계 사각형(굵기·화살촉 포함 — `sm.bounds`)이 영역과 겹치는지로 세는 근사다.
    """
    if image.devicePixelRatio() != 1.0:
        raise ValueError(f"그림의 배율이 1.0이 아님: {image.devicePixelRatio()}")
    inside = [m for m in marks if sm.touches(m, rect)]
    if not inside:
        return 0
    sx, sy = sm.scale_for((image.width(), image.height()), rect)
    painter = QPainter(image)
    if not painter.isActive():
        raise RuntimeError(f"그림에 그릴 수 없음 (형식 {image.format()}, 크기 {image.width()}×{image.height()})")
    try:
        painter.scale(sx, sy)
        paint_marks(painter, inside, (rect[0], rect[1]), rect)
    finally:
        painter.end()
    return len(inside)


class MarkLayer:
    """틀이 쥐는 표시 상태 — 끝난 표시와 그리는 중인 획·도형 (위젯 아님)."""

    def __init__(self, style: sm.Style = sm.DEFAULT_STYLE):
        self.style: sm.Style = sm.check_style(style)
        self.marks: List[sm.Mark] = []
        self.drawing: bool = False
        self._points: List[sm.Point] = []

    # 모양 고르기 — 값이 바뀌고 그리는 중이면 그 획은 버림(같은 값이면 아무것도 안 함).
    # 돌려주는 값 = 버린 획을 지울 사각형(없으면 None)

    def set_tool(self, tool: str) -> Optional[sr.Rect]:
        return self._set_style(self.style._replace(tool=tool))

    def set_color(self, color: str) -> Optional[sr.Rect]:
        return self._set_style(self.style._replace(color=color))

    def set_width(self, width: int) -> Optional[sr.Rect]:
        return self._set_style(self.style._replace(width=width))

    def _set_style(self, style: sm.Style) -> Optional[sr.Rect]:
        sm.check_style(style)
        if style == self.style:
            return None
        dirty = self.discard()
        self.style = style
        return dirty

    # 그리기

    def press(self, point: sm.Point) -> None:
        if self.style.tool not in sm.DRAW_TOOLS:
            raise ValueError(f"그리기 도구가 아님: {self.style.tool!r} (부른 쪽의 오류)")
        self._points = [point] if self.style.tool == "pencil" else [point, point]
        self.drawing = True

    def move(self, point: sm.Point) -> Optional[sr.Rect]:
        """다시 그릴 전역 사각형. 그리는 중이 아니거나 바뀐 것이 없으면 None."""
        if not self.drawing:
            return None
        if self.style.tool == "pencil":
            last = self._points[-1]
            if not sm.extend_stroke(self._points, point):
                return None
            return sm.dirty_rect((last, point), self.style.width)
        old_end = self._points[-1]
        self._points[-1] = point
        return sm.dirty_rect((self._points[0], old_end, point), self.style.width)

    def release(self, point: sm.Point) -> Optional[sr.Rect]:
        """끝내 `marks`에 붙임(너무 작으면 버림). 다시 그릴 사각형, 그리는 중이 아니었으면 None."""
        if not self.drawing:
            return None
        if self.style.tool == "pencil":
            sm.extend_stroke(self._points, point)
            dirty = sm.dirty_rect(self._points, self.style.width)
        else:
            old_end = self._points[-1]
            self._points[-1] = point
            # 화면에 있던 옛 모양(시작~옛 끝)도 함께 — 뗀 자리가 다르거나 버리는 경우 잔상이 남지 않게
            dirty = sm.dirty_rect((self._points[0], old_end, point), self.style.width)
        points = self._points
        mark = sm.finish(self.style, points)
        self._points = []
        self.drawing = False
        if mark is not None:
            self.marks.append(mark)
        return dirty

    def discard(self) -> Optional[sr.Rect]:
        """그리던 것만 버림. 지울 사각형, 그리는 중이 아니었으면 None."""
        if not self.drawing:
            return None
        dirty = sm.dirty_rect(self._points, self.style.width)
        self._points = []
        self.drawing = False
        return dirty

    def undo(self) -> Optional[sr.Rect]:
        """마지막 표시를 뺌. 지울 사각형, 표시가 없으면 None."""
        if not self.marks:
            return None
        mark = self.marks.pop()
        return sm.dirty_rect(mark.points, mark.width)

    def current(self) -> Optional[sm.Mark]:
        """그리는 중인 획·도형(크기와 상관없이), 없으면 None."""
        if not self.drawing:
            return None
        return sm.Mark(self.style.tool, self.style.color, self.style.width, tuple(self._points))

    def paint(self, painter: QPainter, origin: Tuple[float, float], clip: Optional[sr.Rect]) -> None:
        """끝난 표시 + 그리는 중인 것."""
        marks = list(self.marks)
        live = self.current()
        if live is not None:
            marks.append(live)
        paint_marks(painter, marks, origin, clip)
