"""스크린샷 틀 안 표시 그리기 — 화면(`paint_marks`)과 찍은 그림(`draw_marks_on_image`)이 같은 그리기 코드, 틀이 쥐는 표시 묶음(`MarkLayer`).

고른 표시의 손잡이(`paint_handles`)는 화면의 틀(`MarkLayer.paint`)에만 — `paint_marks`·`draw_marks_on_image`는 그리지 않음(찍은 그림에 안 들어감).
고른 글자 표시는 상자 둘레의 두 겹 사각형(`paint_text_selection`) + 상자 네 모서리의 손잡이 — 둘 다 화면에만.
표시를 고른 채 `MarkLayer.set_color`면 그 표시의 색도, 도형·펜슬을 고른 채 `set_width`면 그 표시의 굵기도 바뀜(Task 16·17 — 되돌리기 한 단계,
같은 그리기 코드라 찍은 그림에도 새 값; 고른 글자의 크기는 굵기로 바뀌지 않음 — 모서리 손잡이로만).

글자 표시(종류 "text" — 오른쪽 클릭의 문구 메뉴): 글꼴은 앱 기본 글꼴을 굵게·`sm.TEXT_SIZE[굵기]` 픽셀(`text_font`), 넣을 때의 상자 크기는
`text_box_size`가 그 글꼴로 잼. 그리기는 글자의 윤곽 경로를 어두운 테두리(TEXT_OUTLINE, 폭 TEXT_OUTLINE_WIDTH)로 먼저 긋고 표시 색으로 채움.
크기를 바꾼 글자(Task 15 — 모서리 손잡이)는 points의 상자가 그대로 그려지는 상자: 배율 = 상자 높이 ÷ `text_box_size(글, 굵기)`의 높이,
경로를 상자 왼쪽 위를 중심으로 그 배율만큼 키워 그림(경로에 변환을 걸어서 — 테두리 펜은 키우지 않아 늘 3px). 넣은 그대로(배율 1)면 변환이
항등이라 크기 바꾸기 전과 같은 그림.

표시의 좌표·굵기는 전역 논리 픽셀(`screenshot_marks` 참고). 화면은 `origin`(그리는 장치의 전역 왼쪽 위)을 빼서,
그림은 `scale_for`의 배율로 늘린 뒤 영역의 왼쪽 위를 빼서 같은 `_paint_one`으로 그림 — 화면에서 본 표시 = 그림의 표시.
"""

from typing import Iterable, List, Optional, Sequence, Tuple

from PyQt5.QtCore import QPointF, QRect, QRectF, Qt
from PyQt5.QtGui import QBrush, QColor, QFont, QFontMetricsF, QGuiApplication, QImage, QPainter, QPainterPath, QPen, QTransform

from yesoncheck import screenshot_marks as sm
from yesoncheck import screenshot_rules as sr

HANDLE_SIZE = 8                 # 고른 표시의 손잡이 한 변 (논리 px)
HANDLE_BORDER = "#202020"
TEXT_OUTLINE = "#202020"        # 글자 표시의 어두운 테두리 (밝은·어두운 그림 위에서 모두 읽히게)
TEXT_OUTLINE_WIDTH = 3
SELECTION_BORDER = "#202020"    # 고른 글자 표시의 둘레 — 1px 흰 선 + 바깥 1px 이 색


def text_font(width: int) -> QFont:
    """글자 표시의 글꼴 — 앱 기본 글꼴을 굵게, 픽셀 크기 sm.TEXT_SIZE[width] (모르는 굵기는 KeyError)."""
    font = QFont(QGuiApplication.font())
    font.setPixelSize(sm.TEXT_SIZE[width])
    font.setBold(True)
    return font


def text_box_size(text: str, width: int) -> Tuple[float, float]:
    """그 글을 text_font(width)로 쓴 상자 (가로 = 글 폭, 세로 = ascent + descent) — 논리 px."""
    metrics = QFontMetricsF(text_font(width))
    return (metrics.horizontalAdvance(text), metrics.ascent() + metrics.descent())


def _paint_text(painter: QPainter, mark: sm.Mark) -> None:
    """글자 표시 — 원래 글꼴(text_font(굵기))로 상자 왼쪽 위에 만든 경로를, 상자 높이 ÷ 원래 상자 높이만큼 상자 왼쪽 위를 중심으로 키워 그림.
    잰 원래 높이가 0 이하이면 ValueError (나누지 않음)."""
    x0 = min(p[0] for p in mark.points)
    y0 = min(p[1] for p in mark.points)
    y1 = max(p[1] for p in mark.points)
    base_height = text_box_size(mark.text, mark.width)[1]
    if base_height <= 0:
        raise ValueError(f"글자 상자의 잰 높이가 0 이하: {base_height!r} (글 {mark.text!r}, 굵기 {mark.width})")
    s = (y1 - y0) / base_height
    font = text_font(mark.width)
    path = QPainterPath()
    path.addText(QPointF(float(x0), float(y0) + QFontMetricsF(font).ascent()), font, mark.text)
    # 왼쪽 위 (x0, y0)를 중심으로 s배 — s == 1이면 항등 변환이라 map이 경로를 그대로 돌려줌(크기 바꾸기 전과 같은 그림)
    path = QTransform(s, 0.0, 0.0, s, float(x0) - s * float(x0), float(y0) - s * float(y0)).map(path)
    outline = QPen(QColor(TEXT_OUTLINE))
    outline.setWidthF(float(TEXT_OUTLINE_WIDTH))
    outline.setJoinStyle(Qt.RoundJoin)
    outline.setCapStyle(Qt.RoundCap)
    painter.setPen(outline)
    painter.setBrush(Qt.NoBrush)
    painter.drawPath(path)
    painter.fillPath(path, QBrush(QColor(mark.color)))


def _paint_one(painter: QPainter, mark: sm.Mark) -> None:
    """표시 하나를 painter의 지금 좌표계(전역 논리 좌표)로 그림. 펜·붓은 부른 쪽이 되돌림."""
    if mark.tool == "text":
        _paint_text(painter, mark)
        return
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


ONLY_PAD = 2        # 부분 다시 그리기 — 다시 그릴 사각형을 이만큼 넓혀 닿는 표시를 고름 (안티앨리어싱 가장자리)


def paint_marks(painter: QPainter, marks: Iterable[sm.Mark], origin: Tuple[float, float],
                clip: Optional[sr.Rect], only: Optional[sr.Rect] = None) -> None:
    """전역 좌표의 표시를 `origin`을 뺀 자리에 그림. `clip`(전역)이 있으면 그 안만. `only`(전역 — 다시 그릴 사각형)가 있으면 그것을
    사방 ONLY_PAD 넓힌 사각형에 닿는 표시만 그림(그 밖의 픽셀은 그리지 않는 부분 다시 그리기용 — 경로를 다시 만들지 않게).
    painter 상태는 되돌림."""
    near = None if only is None else (only[0] - ONLY_PAD, only[1] - ONLY_PAD, only[2] + 2 * ONLY_PAD, only[3] + 2 * ONLY_PAD)
    painter.save()
    try:
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.translate(-float(origin[0]), -float(origin[1]))
        if clip is not None:
            painter.setClipRect(QRectF(*clip), Qt.IntersectClip)
        for mark in marks:
            if clip is not None and not sm.touches(mark, clip):
                continue
            if near is not None and not sm.touches(mark, near):
                continue
            _paint_one(painter, mark)
    finally:
        painter.restore()


def paint_handles(painter: QPainter, mark: sm.Mark, origin: Tuple[float, float]) -> None:
    """`sm.handles(mark)`의 점마다 한 변 HANDLE_SIZE의 흰 사각형 + 1px 어두운 테두리 (전역에서 origin을 뺀 자리). painter 상태는 되돌림."""
    painter.save()
    try:
        painter.setRenderHint(QPainter.Antialiasing, False)
        painter.setPen(QPen(QColor(HANDLE_BORDER), 1))
        painter.setBrush(Qt.NoBrush)
        half = HANDLE_SIZE // 2
        for _name, (x, y) in sm.handles(mark):
            left = int(round(x - origin[0])) - half
            top = int(round(y - origin[1])) - half
            painter.fillRect(left, top, HANDLE_SIZE, HANDLE_SIZE, QColor(255, 255, 255))
            painter.drawRect(QRect(left, top, HANDLE_SIZE - 1, HANDLE_SIZE - 1))
    finally:
        painter.restore()


def paint_text_selection(painter: QPainter, mark: sm.Mark, origin: Tuple[float, float]) -> None:
    """고른 글자 표시의 둘레 — 상자 바깥에 1px 흰 사각형 + 그 바깥 1px 어두운 사각형 (화면에만). painter 상태는 되돌림."""
    (x0, y0), (x1, y1) = mark.points
    left, top = int(round(x0 - origin[0])) - 1, int(round(y0 - origin[1])) - 1
    right, bottom = int(round(x1 - origin[0])), int(round(y1 - origin[1]))
    painter.save()
    try:
        painter.setRenderHint(QPainter.Antialiasing, False)
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QColor(SELECTION_BORDER), 1))
        painter.drawRect(QRect(left - 1, top - 1, right - left + 2, bottom - top + 2))
        painter.setPen(QPen(QColor(255, 255, 255), 1))
        painter.drawRect(QRect(left, top, right - left, bottom - top))
    finally:
        painter.restore()


ERASER_RING_BORDER = "#202020"


def paint_eraser_ring(painter: QPainter, center: sm.Point, radius: float, origin: Tuple[float, float]) -> None:
    """지우개 동그라미 — 화면의 틀에만(틀의 _paint가 부름; paint_marks·draw_marks_on_image에는 없음). 1px 흰 선 + 바깥 1px 어두운 선,
    채우지 않음. 전역 center에서 origin을 뺀 자리. painter 상태는 되돌림."""
    painter.save()
    try:
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setBrush(Qt.NoBrush)
        c = QPointF(center[0] - origin[0] + 0.5, center[1] - origin[1] + 0.5)   # 픽셀 가운데 — 1px 선이 두 픽셀에 번지지 않게
        painter.setPen(QPen(QColor(ERASER_RING_BORDER), 1))
        painter.drawEllipse(c, radius + 1, radius + 1)
        painter.setPen(QPen(QColor(255, 255, 255), 1))
        painter.drawEllipse(c, radius, radius)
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
    """틀이 쥐는 표시 상태 — 끝난 표시, 그리는 중인 획·도형, 고른 표시와 그 편집 끌기, 되돌리기 기록 (위젯 아님).

    되돌리기 기록: 표시가 더해질 때·편집이 끝나 모양이 바뀐 때·고른 표시를 지울 때·지우개 끌기가 하나라도 지우고 끝날 때·고른 표시의
    색·굵기를 바꿀 때(Task 16·17) 그 직전의 표시 묶음을 한 단계로 쌓음 — undo는 한 단계 앞의 묶음으로."""

    def __init__(self, style: sm.Style = sm.DEFAULT_STYLE):
        self.style: sm.Style = sm.check_style(style)
        self.marks: List[sm.Mark] = []
        self.drawing: bool = False
        self._points: List[sm.Point] = []
        self._selected: Optional[int] = None
        self._edit: Optional[dict] = None       # 끄는 중: index·handle·start·original·current
        self._erase: Optional[dict] = None      # 지우개 끌기 중: before(끌기 전 표시 묶음)·last(앞 자리)·dirty(이 끌기에서 바뀐 자리)·changed
        self._history: List[Tuple[sm.Mark, ...]] = []

    @property
    def selected(self) -> Optional[int]:
        """고른 표시의 번호 (없으면 None)."""
        return self._selected

    @property
    def can_undo(self) -> bool:
        """되돌릴 단계가 있는지 (표시가 있는지와 다름 — 지운 것도 되돌릴 수 있음)."""
        return bool(self._history)

    @property
    def erasing(self) -> bool:
        """지우개 끌기 중인지."""
        return self._erase is not None

    @property
    def editing(self) -> bool:
        """고른 표시를 옮기거나 크기를 바꾸는 끌기 중인지."""
        return self._edit is not None

    def _shown(self, index: int) -> sm.Mark:
        """화면에 보이는 그 표시 — 끄는 중이면 끄는 중의 모양."""
        if self._edit is not None and self._edit["index"] == index:
            return self._edit["current"]
        return self.marks[index]

    # 모양 고르기 — 값이 바뀌고 그리는 중이면 그 획은 버림(같은 값이면 아무것도 안 함 — 단 set_color·set_width는 고른 표시를 바꿈,
    # Task 16·17). 돌려주는 값 = 버린 획을 지울 사각형(없으면 None)

    def set_tool(self, tool: str) -> Optional[sr.Rect]:
        return self._set_style(self.style._replace(tool=tool))

    def set_color(self, color: str) -> Optional[sr.Rect]:
        """다음에 그릴 표시의 색 — 표시를 고른 채면 그 표시의 색도 (Task 16, Ruling 24). 모양이 같아도 고른 표시는 바뀜(이미 눌린 색 단추를
        다시 눌러도 적용). 돌려주는 값 = 버린 것과 색을 바꾼 표시(손잡이 포함)를 덮는 사각형(없으면 None)."""
        dirty = self._set_style(self.style._replace(color=color))
        return sm.union_rect(dirty, self._change_selected(color=color))

    def set_width(self, width: int) -> Optional[sr.Rect]:
        """다음에 그릴 표시의 굵기 — 도형·펜슬을 고른 채면 그 표시의 굵기도 (Task 17). 고른 것이 글자면 글자는 그대로(글자 크기는 모서리
        손잡이로만 — 다음에 넣을 글자의 크기만 바뀜). 모양이 같아도 고른 도형·펜슬은 바뀜(이미 눌린 굵기 단추를 다시 눌러도 적용).
        돌려주는 값 = 버린 것과 바뀐 표시의 옛·새 모양(손잡이 포함)을 덮는 사각형(없으면 None)."""
        dirty = self._set_style(self.style._replace(width=width))
        if self._selected is not None and self.marks[self._selected].tool == "text":
            return dirty
        return sm.union_rect(dirty, self._change_selected(width=width))

    def _change_selected(self, **change) -> Optional[sr.Rect]:
        """고른 표시의 색·굵기(change — Mark 필드)를 바꿈 (되돌리기 한 단계 — 되돌리면 옛 값). 끄는 중이면 그 끌기를 먼저 버리고 원본에
        (모양이 바뀔 때 끌기를 버리는 규칙과 같음). 고른 것이 없거나 이미 그 값이면 None. 다시 그릴 사각형은 옛·새 모양을 모두 덮음
        (굵기가 줄면 옛 둘레 자리에 잔상이 남지 않게)."""
        index = self._selected
        if index is None:
            return None
        before = self.marks[index]
        after = before._replace(**change)
        if after == before:
            return None
        dirty = self.cancel_edit()
        self._history.append(tuple(self.marks))
        self.marks[index] = after
        return sm.union_rect(dirty, sm.union_rect(sm.mark_rect(before), sm.mark_rect(after)))

    def _set_style(self, style: sm.Style) -> Optional[sr.Rect]:
        sm.check_style(style)
        if style == self.style:
            return None
        dirty = sm.union_rect(sm.union_rect(self.discard(), self.cancel_edit()), self.cancel_erase())
        self.style = style
        if style.tool in ("pencil", "eraser"):      # 펜슬은 늘 그리기, 지우개는 고르지 않음 — 고른 것을 풂
            dirty = sm.union_rect(dirty, self.select(None))
        return dirty

    # 고르기·편집 — 돌려주는 값 = 다시 그릴 전역 사각형(없으면 None)

    def select(self, index: Optional[int]) -> Optional[sr.Rect]:
        """고른 표시를 바꿈(같으면 None). 옛·새 고른 표시(손잡이 포함)를 덮는 사각형."""
        if index == self._selected:
            return None
        dirty = None
        if self._selected is not None:
            dirty = sm.mark_rect(self._shown(self._selected))
        if index is not None:
            dirty = sm.union_rect(dirty, sm.mark_rect(self.marks[index]))
        self._selected = index
        return dirty

    def begin_edit(self, index: int, handle: Optional[str], point: sm.Point) -> Optional[sr.Rect]:
        """그 표시를 고르고 편집 끌기를 시작 (handle=None = 옮기기). 그리는 중이면 ValueError."""
        if self.drawing or self._erase is not None:
            raise ValueError("그리는 중·지우는 중에 편집을 시작함 (부른 쪽의 오류)")
        if self._edit is not None:
            raise ValueError("편집 중에 편집을 또 시작함 (부른 쪽의 오류)")
        dirty = self.select(index)
        mark = self.marks[index]
        self._edit = {"index": index, "handle": handle, "start": point, "original": mark, "current": mark, "moved": False}
        return sm.union_rect(dirty, sm.mark_rect(mark))

    def edit_to(self, point: sm.Point) -> Optional[sr.Rect]:
        """끌기 시작 때의 원본에서 다시 계산(쌓아 가지 않음). 너무 작아 받지 않거나 바뀐 것이 없으면 None.

        누른 자리에서 가로·세로 중 큰 쪽이 sr.CLICK_SLOP을 넘기 전에는 모양을 바꾸지 않음(고르려다 떨린 것) — 한 번 넘으면 그 뒤로는
        안으로 돌아와도 따라감(허용 거리를 빼지 않은 전체 이동량)."""
        edit = self._edit
        if edit is None:
            return None
        if not edit["moved"]:
            if max(abs(point[0] - edit["start"][0]), abs(point[1] - edit["start"][1])) <= sr.CLICK_SLOP:
                return None
            edit["moved"] = True
        original = edit["original"]
        if edit["handle"] is None:
            shape = sm.move_mark(original, point[0] - edit["start"][0], point[1] - edit["start"][1])
        else:
            shape = sm.resize_mark(original, edit["handle"], point)
        if shape is None or shape == edit["current"]:
            return None
        dirty = sm.union_rect(sm.mark_rect(edit["current"]), sm.mark_rect(shape))
        edit["current"] = shape
        return dirty

    def delete_selected(self) -> Optional[sr.Rect]:
        """고른 표시를 지우고 고른 것을 풂 (되돌리기 한 단계 — 되돌리면 같은 번호로). 지울 사각형(손잡이 포함),
        고른 것이 없거나 그리는 중·편집 중이면 None."""
        index = self._selected
        if index is None or self.drawing or self._edit is not None or self._erase is not None:
            return None
        self._history.append(tuple(self.marks))
        mark = self.marks.pop(index)
        self._selected = None
        return sm.mark_rect(mark)

    def add_text(self, mark: sm.Mark) -> sr.Rect:
        """글자 표시를 끝에 더함 (되돌리기 한 단계, 고른 것을 풂). 다시 그릴 사각형. 글자 표시가 아니거나 그리는·편집·지우는 중이면 ValueError."""
        if mark.tool != "text":
            raise ValueError(f"글자 표시가 아님: {mark.tool!r} (부른 쪽의 오류)")
        if self.drawing or self._edit is not None or self._erase is not None:
            raise ValueError("그리는·편집·지우는 중에 글자를 넣음 (부른 쪽의 오류)")
        dirty = self.select(None)
        self._history.append(tuple(self.marks))
        self.marks.append(mark)
        return sm.union_rect(dirty, sm.mark_rect(mark))

    # 지우개 — 끌기 한 번(begin~end)이 되돌리기 한 단계

    def begin_erase(self, point: sm.Point) -> Optional[sr.Rect]:
        """지우개 끌기를 시작하고 누른 자리의 지우개 안에 든 선 부분을 곧바로 지움. 바뀐 자리의 사각형(없으면 None).
        지우개 도구가 아니거나 그리는·편집·지우는 중이면 ValueError."""
        if self.style.tool != "eraser":
            raise ValueError(f"지우개 도구가 아님: {self.style.tool!r} (부른 쪽의 오류)")
        if self.drawing or self._edit is not None or self._erase is not None:
            raise ValueError("그리는·편집·지우는 중에 지우개를 시작함 (부른 쪽의 오류)")
        self._selected = None
        self._erase = {"before": tuple(self.marks), "last": point, "dirty": None, "changed": False}
        return self._erase_between(point, point)

    def erase_to(self, point: sm.Point) -> Optional[sr.Rect]:
        """앞 자리 → point의 선분 둘레(지우개)에 든 선 부분을 지움. 바뀐 자리의 사각형(없으면 None), 지우는 중이 아니면 None."""
        erase = self._erase
        if erase is None:
            return None
        last, erase["last"] = erase["last"], point
        return self._erase_between(last, point)

    def _erase_between(self, a: sm.Point, b: sm.Point) -> Optional[sr.Rect]:
        """지우개 반지름 = sm.ERASE_RADIUS[지금 굵기]. 바뀐 표시(잘리거나 사라진 표시)의 옛 모양을 덮는 사각형."""
        after = sm.erase_marks(self.marks, a, b, sm.ERASE_RADIUS[self.style.width])
        if after is None:
            return None
        kept = {id(m) for m in after}
        dirty = None
        for mark in self.marks:
            if id(mark) not in kept:
                dirty = sm.union_rect(dirty, sm.mark_rect(mark))
        self.marks = list(after)
        erase = self._erase
        erase["changed"] = True
        erase["dirty"] = sm.union_rect(erase["dirty"], dirty)
        return dirty

    def end_erase(self) -> None:
        """지우개 끌기를 끝냄 — 조금이라도 지웠으면 끌기 전 묶음을 되돌리기 기록에 한 단계 (되돌리면 잘린 도형도 도형으로)."""
        erase = self._erase
        if erase is None:
            return
        self._erase = None
        if erase["changed"]:
            self._history.append(erase["before"])

    def cancel_erase(self) -> Optional[sr.Rect]:
        """지우개 끌기만 버림 — 끌기 전 묶음으로 되살림(기록 없음). 다시 그릴 사각형(이 끌기에서 바뀐 자리, 없으면 None)."""
        erase = self._erase
        if erase is None:
            return None
        self._erase = None
        self.marks = list(erase["before"])
        return erase["dirty"]

    def end_edit(self) -> Optional[sr.Rect]:
        """끌기를 끝냄 — 모양이 원본과 다르면 되돌리기 기록에 한 단계. 편집 중이 아니거나 그대로면 None."""
        edit = self._edit
        if edit is None:
            return None
        self._edit = None
        if edit["current"] == edit["original"]:
            return None
        self._history.append(tuple(self.marks))
        self.marks[edit["index"]] = edit["current"]
        return sm.mark_rect(edit["current"])

    def cancel_edit(self) -> Optional[sr.Rect]:
        """끌기만 버림 — 원본으로 (고른 것은 그대로). 편집 중이 아니면 None."""
        edit = self._edit
        if edit is None:
            return None
        self._edit = None
        return sm.union_rect(sm.mark_rect(edit["current"]), sm.mark_rect(edit["original"]))

    # 그리기

    def press(self, point: sm.Point) -> None:
        """그리기를 시작 — 고른 것을 풂(손잡이를 지울 사각형은 부른 쪽이 select(None)으로 먼저 받음). 편집 중이면 ValueError."""
        if self.style.tool not in sm.DRAW_TOOLS:
            raise ValueError(f"그리기 도구가 아님: {self.style.tool!r} (부른 쪽의 오류)")
        if self._edit is not None or self._erase is not None:
            raise ValueError("편집·지우는 중에 그리기를 시작함 (부른 쪽의 오류)")
        self._selected = None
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
            self._history.append(tuple(self.marks))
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
        """한 단계 뒤로 — 편집 끌기 중이면 그 끌기만 버림, 아니면 한 단계 앞의 표시 묶음으로 (더한 표시를 빼거나 편집 전 모양으로).
        고른 것을 풂. 바뀐 표시의 옛·새 자리(와 손잡이)를 모두 덮는 사각형, 되돌릴 것이 없으면 None."""
        if self._edit is not None:
            return self.cancel_edit()
        if self._erase is not None:
            return self.cancel_erase()
        if not self._history:
            return None
        before = self._history.pop()
        dirty = self.select(None)
        for i in range(max(len(before), len(self.marks))):
            old = self.marks[i] if i < len(self.marks) else None
            new = before[i] if i < len(before) else None
            if old == new:
                continue
            for mark in (old, new):
                if mark is not None:
                    dirty = sm.union_rect(dirty, sm.mark_rect(mark))
        self.marks = list(before)
        return dirty

    def snapshot(self) -> Tuple[Tuple[sm.Mark, ...], Tuple[Tuple[sm.Mark, ...], ...]]:
        """끝난 표시와 되돌리기 기록 (닻 — restore_mapped가 이 값에서 다시 계산)."""
        return tuple(self.marks), tuple(self._history)

    def restore_mapped(self, snapshot, fn) -> None:
        """snapshot의 모든 표시 점(되돌리기 기록 안의 것까지)을 fn(x, y) -> (x, y)로 옮겨 놓음 — 굵기·글자 크기·글은 그대로(영상 위 표시가
        그림을 따라갈 때, 늘 닻에서 계산해 반올림이 쌓이지 않음 — 글자 표시는 왼쪽 위만 옮기고 상자 크기는 그대로). 그리는 중·편집·지우는 중이면 ValueError (부른 쪽이 먼저 끝내야 함).
        고른 표시는 번호 그대로 고른 채. 되돌리기 기록의 단계들은 같은 Mark 객체를 함께 쓰므로 이 한 번의 부름 안에서 객체(id)마다 한 번만
        옮김(옮긴 결과도 함께 씀 — snapshot이 객체를 쥐고 있어 id가 다시 쓰이지 않음); 없으면 표시 수의 제곱만큼 옮김(15획 × 150점에서
        따라가기 한 번 10.7ms)."""
        if self.drawing or self._edit is not None or self._erase is not None:
            raise ValueError("진행 중인 획·편집·지우기가 있는데 표시를 옮김 (부른 쪽의 오류)")
        marks, history = snapshot
        done = {}

        def moved(mark: sm.Mark) -> sm.Mark:
            key = id(mark)
            if key not in done:
                done[key] = moved_once(mark)
            return done[key]

        def moved_once(mark: sm.Mark) -> sm.Mark:
            if mark.tool == "text":
                # 글자 표시의 점은 글자 상자의 두 모서리이고 그려지는 크기가 상자 높이로 정해짐 — 왼쪽 위만 옮기고 상자 크기(실수)는 그대로
                # (두 모서리를 각각 반올림하면 상자가 조금씩 바뀌어 글자가 커지거나 작아짐)
                x0, y0 = min(p[0] for p in mark.points), min(p[1] for p in mark.points)
                w, h = max(p[0] for p in mark.points) - x0, max(p[1] for p in mark.points) - y0
                nx, ny = fn(x0, y0)
                return mark._replace(points=((nx, ny), (nx + w, ny + h)))
            return mark._replace(points=tuple(fn(x, y) for x, y in mark.points))

        self.marks = [moved(m) for m in marks]
        self._history = [tuple(moved(m) for m in step) for step in history]

    def current(self) -> Optional[sm.Mark]:
        """그리는 중인 획·도형(크기와 상관없이), 없으면 None."""
        if not self.drawing:
            return None
        return sm.Mark(self.style.tool, self.style.color, self.style.width, tuple(self._points))

    def paint(self, painter: QPainter, origin: Tuple[float, float], clip: Optional[sr.Rect],
              only: Optional[sr.Rect] = None) -> None:
        """끝난 표시(끄는 중이면 끄는 중의 모양) + 그리는 중인 것 + 고른 표시의 손잡이(clip 안만). only = 다시 그릴 전역 사각형(paint_marks)."""
        marks = [self._shown(i) for i in range(len(self.marks))]
        live = self.current()
        if live is not None:
            marks.append(live)
        paint_marks(painter, marks, origin, clip, only)
        if self._selected is None:
            return
        painter.save()
        try:
            if clip is not None:
                painter.setClipRect(QRectF(clip[0] - origin[0], clip[1] - origin[1], clip[2], clip[3]), Qt.IntersectClip)
            shown = self._shown(self._selected)
            if shown.tool == "text":
                paint_text_selection(painter, shown, origin)        # 글자는 둘레 선 + 모서리 손잡이 (Task 15)
            paint_handles(painter, shown, origin)
        finally:
            painter.restore()
