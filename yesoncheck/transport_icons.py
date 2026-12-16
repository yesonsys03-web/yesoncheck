"""재생 줄의 아이콘 — QPainter로 직접 그린 한 색 그림 (글꼴·이모지에 기대지 않음: 플랫폼마다 글리프가 다르거나 없음).

`pixmap(종류, 색, 크기, dpr)`은 투명 바탕에 그 색 하나로 그린다. 테마가 바뀌면 부르는 쪽이 새 색으로 다시 만든다.
종류: first(|◀ 처음) · prev(◀| 한 장 뒤) · play(▶) · pause(❙❙) · next(|▶ 한 장 앞) · last(▶| 끝) · loop(둥근 화살표) · volume(스피커)
· wipe(세로로 나뉜 사각형 — A|B 와이프) · annotate(연필 — 주석) · ocr(모서리 표시 안의 글자 줄) · close(✕ — 도구 패널 닫기)
· screenshot(카메라 — 둥근 몸통·렌즈의 테두리 + 위 가운데 셔터 돌기).
스크린샷 틀의 도구 줄: move(네 방향 화살표 — 옮기기) · rect(사각형 테두리) · ellipse(타원 테두리) · line(양 끝 점이 있는 대각선)
· arrow(대각선 + 채운 화살촉) · undo(왼쪽으로 꺾여 돌아가는 화살표) · check(✓ — 복사)
· frame(굵은 네 모서리 꺾쇠 + 가운데 점 — 영상에 맞춤; OCR의 꺾쇠보다 굵고 가운데가 점 하나) · trash(휴지통 — 고른 표시 지우기)
· eraser(비스듬한 지우개 덩어리 + 바닥 줄). 펜슬은 annotate, 취소는 close.
"""

from PyQt5.QtCore import QPointF, QRectF, Qt
from PyQt5.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap, QPolygonF

KINDS = ("first", "prev", "play", "pause", "next", "last", "loop", "volume", "wipe", "annotate", "ocr", "close", "screenshot",
         "move", "rect", "ellipse", "line", "arrow", "undo", "check", "frame", "trash", "eraser", "drag", "save")
ICON_DPR = 2.0  # 아이콘은 Retina에서도 또렷하게 2배로 그려 둠 (보이는 크기는 size)


def _triangle(painter, s, base_x, tip_x):
    painter.drawPolygon(QPolygonF([QPointF(base_x, s * 0.2), QPointF(base_x, s * 0.8), QPointF(tip_x, s * 0.5)]))


def _bar(painter, s, x, width=None):
    painter.drawRect(QRectF(x, s * 0.2, s * 0.13 if width is None else width, s * 0.6))


def _draw(painter, kind, colour, s):
    if kind == "play":
        _triangle(painter, s, s * 0.28, s * 0.84)
    elif kind == "pause":
        _bar(painter, s, s * 0.26, s * 0.18)
        _bar(painter, s, s * 0.56, s * 0.18)
    elif kind == "first":  # |◀
        _bar(painter, s, s * 0.16)
        _triangle(painter, s, s * 0.84, s * 0.34)
    elif kind == "prev":  # ◀|
        _triangle(painter, s, s * 0.66, s * 0.16)
        _bar(painter, s, s * 0.72)
    elif kind == "next":  # |▶
        _bar(painter, s, s * 0.15)
        _triangle(painter, s, s * 0.34, s * 0.84)
    elif kind == "last":  # ▶|
        _triangle(painter, s, s * 0.16, s * 0.66)
        _bar(painter, s, s * 0.71)
    elif kind == "loop":
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(colour, s * 0.11, Qt.SolidLine, Qt.RoundCap))
        path = QPainterPath()
        rect = QRectF(s * 0.18, s * 0.26, s * 0.64, s * 0.48)
        path.arcMoveTo(rect, 35)
        path.arcTo(rect, 35, 290)
        painter.drawPath(path)
        painter.setPen(Qt.NoPen)
        painter.setBrush(colour)
        painter.drawPolygon(QPolygonF([QPointF(s * 0.66, s * 0.14), QPointF(s * 0.9, s * 0.3), QPointF(s * 0.64, s * 0.44)]))
    elif kind == "volume":
        painter.drawPolygon(QPolygonF([QPointF(s * 0.12, s * 0.38), QPointF(s * 0.3, s * 0.38), QPointF(s * 0.52, s * 0.18),
                                       QPointF(s * 0.52, s * 0.82), QPointF(s * 0.3, s * 0.62), QPointF(s * 0.12, s * 0.62)]))
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(colour, s * 0.09, Qt.SolidLine, Qt.RoundCap))
        painter.drawArc(QRectF(s * 0.46, s * 0.3, s * 0.3, s * 0.4), -60 * 16, 120 * 16)
        painter.drawArc(QRectF(s * 0.44, s * 0.16, s * 0.48, s * 0.68), -60 * 16, 120 * 16)
    elif kind == "wipe":  # 왼쪽 반은 채움(A), 오른쪽 반은 테두리만(B), 가운데에 나누는 선
        u = s / 18.0  # 18px에서 픽셀에 맞는 눈금
        painter.drawRect(QRectF(2 * u, 4 * u, 7 * u, 10 * u))
        painter.drawRect(QRectF(8.5 * u, 2 * u, 1 * u, 14 * u))
        painter.setBrush(Qt.NoBrush)
        pen = QPen(colour, 1.4 * u)
        pen.setJoinStyle(Qt.MiterJoin)
        painter.setPen(pen)
        painter.drawRect(QRectF(9 * u, 4.7 * u, 6.3 * u, 8.6 * u))
    elif kind == "annotate":  # 연필 — 오른쪽 위에서 왼쪽 아래(촉)로
        u = s / 18.0
        painter.drawPolygon(QPolygonF([QPointF(12 * u, 2 * u), QPointF(16 * u, 6 * u), QPointF(8 * u, 14 * u),
                                       QPointF(2 * u, 16 * u), QPointF(4 * u, 10 * u)]))
    elif kind == "ocr":  # 읽을 영역의 네 모서리 표시 + 그 안의 글자 두 줄
        u = s / 18.0
        low, high, arm, thick = 2 * u, 16 * u, 5 * u, 2 * u
        for x, y in ((low, low), (high - arm, low), (low, high - thick), (high - arm, high - thick)):
            painter.drawRect(QRectF(x, y, arm, thick))  # 가로 획
        for x, y in ((low, low), (high - thick, low), (low, high - arm), (high - thick, high - arm)):
            painter.drawRect(QRectF(x, y, thick, arm))  # 세로 획
        painter.drawRect(QRectF(6 * u, 7 * u, 6 * u, 2 * u))
        painter.drawRect(QRectF(6 * u, 10 * u, 4 * u, 1.5 * u))
    elif kind == "screenshot":  # 카메라 — 위 가운데 셔터 돌기(채움) + 둥근 몸통·렌즈(테두리만). 좌우 대칭
        u = s / 18.0
        painter.drawRect(QRectF(6.5 * u, 3 * u, 5 * u, 2.4 * u))
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(colour, 1.4 * u))
        painter.drawRoundedRect(QRectF(1.7 * u, 5.2 * u, 14.6 * u, 10 * u), 2 * u, 2 * u)
        painter.drawEllipse(QPointF(9 * u, 10.2 * u), 3 * u, 3 * u)
    elif kind == "move":  # 네 방향 화살표 — 가운데 십자 + 끝마다 채운 촉
        u = s / 18.0
        painter.drawRect(QRectF(8.2 * u, 4 * u, 1.6 * u, 10 * u))
        painter.drawRect(QRectF(4 * u, 8.2 * u, 10 * u, 1.6 * u))
        for tip, a, b in (((9, 1), (6, 4.5), (12, 4.5)), ((9, 17), (6, 13.5), (12, 13.5)),
                          ((1, 9), (4.5, 6), (4.5, 12)), ((17, 9), (13.5, 6), (13.5, 12))):
            painter.drawPolygon(QPolygonF([QPointF(tip[0] * u, tip[1] * u), QPointF(a[0] * u, a[1] * u),
                                           QPointF(b[0] * u, b[1] * u)]))
    elif kind == "rect":  # 사각형 테두리
        u = s / 18.0
        painter.setBrush(Qt.NoBrush)
        pen = QPen(colour, 1.4 * u)
        pen.setJoinStyle(Qt.MiterJoin)
        painter.setPen(pen)
        painter.drawRect(QRectF(2.5 * u, 4.5 * u, 13 * u, 9 * u))
    elif kind == "ellipse":  # 타원 테두리 (가로로 긴)
        u = s / 18.0
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(colour, 1.4 * u))
        painter.drawEllipse(QPointF(9 * u, 9 * u), 6.5 * u, 4.5 * u)
        painter.setPen(Qt.NoPen)
        painter.setBrush(colour)
        painter.drawRect(QRectF(1.8 * u, 8.2 * u, 1.4 * u, 1.6 * u))     # 양 끝(가장 넓은 자리)을 또렷하게
        painter.drawRect(QRectF(14.8 * u, 8.2 * u, 1.4 * u, 1.6 * u))
    elif kind == "line":  # 왼쪽 아래 → 오른쪽 위 대각선 + 양 끝의 점
        u = s / 18.0
        painter.drawRect(QRectF(2 * u, 13 * u, 3 * u, 3 * u))
        painter.drawRect(QRectF(13 * u, 2 * u, 3 * u, 3 * u))
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(colour, 1.4 * u, Qt.SolidLine, Qt.RoundCap))
        painter.drawLine(QPointF(3.5 * u, 14.5 * u), QPointF(14.5 * u, 3.5 * u))
    elif kind == "arrow":  # 왼쪽 아래 → 오른쪽 위 대각선 + 오른쪽 위의 채운 화살촉
        u = s / 18.0
        painter.drawPolygon(QPolygonF([QPointF(16 * u, 2 * u), QPointF(15 * u, 9.5 * u), QPointF(8.5 * u, 3 * u)]))
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(colour, 1.4 * u, Qt.SolidLine, Qt.RoundCap))
        painter.drawLine(QPointF(2.5 * u, 15.5 * u), QPointF(12.5 * u, 5.5 * u))
    elif kind == "undo":  # 오른쪽 위에서 아래로 돌아 왼쪽을 가리키는 화살표 — 위 왼쪽에 채운 촉
        u = s / 18.0
        painter.drawPolygon(QPolygonF([QPointF(1.5 * u, 6 * u), QPointF(7 * u, 1.5 * u), QPointF(7 * u, 10.5 * u)]))
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(colour, 2 * u, Qt.SolidLine, Qt.FlatCap))
        path = QPainterPath(QPointF(6 * u, 6 * u))
        path.lineTo(QPointF(10 * u, 6 * u))
        path.arcTo(QRectF(6 * u, 6 * u, 10 * u, 10 * u), 90, -180)
        path.lineTo(QPointF(7 * u, 16 * u))
        painter.drawPath(path)
    elif kind == "check":  # ✓ — 복사
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(colour, s * 0.12, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        path = QPainterPath(QPointF(s * 0.18, s * 0.52))
        path.lineTo(QPointF(s * 0.4, s * 0.74))
        path.lineTo(QPointF(s * 0.82, s * 0.28))
        painter.drawPath(path)
    elif kind == "frame":  # 굵은 네 모서리 꺾쇠(ㄱ자) + 가운데 점 — 영상에 맞춤 (OCR은 가는 꺾쇠 + 가운데 글자 줄)
        u = s / 18.0
        low, high, arm, thick = 1 * u, 17 * u, 6 * u, 3 * u
        for x, y in ((low, low), (high - arm, low), (low, high - thick), (high - arm, high - thick)):
            painter.drawRect(QRectF(x, y, arm, thick))
        for x, y in ((low, low), (high - thick, low), (low, high - arm), (high - thick, high - arm)):
            painter.drawRect(QRectF(x, y, thick, arm))
        painter.drawEllipse(QPointF(9 * u, 9 * u), 2 * u, 2 * u)
    elif kind == "trash":  # 휴지통 — 위에 채운 뚜껑과 손잡이, 아래로 좁아지는 통(테두리) + 안의 세로 줄 둘
        u = s / 18.0
        painter.drawRect(QRectF(2.5 * u, 3.5 * u, 13 * u, 2 * u))
        painter.drawRect(QRectF(7 * u, 1.5 * u, 4 * u, 2 * u))
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(colour, 1.6 * u, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.drawPolygon(QPolygonF([QPointF(4 * u, 7 * u), QPointF(14 * u, 7 * u),
                                       QPointF(13 * u, 16.5 * u), QPointF(5 * u, 16.5 * u)]))
        painter.drawLine(QPointF(7.5 * u, 9.5 * u), QPointF(7.5 * u, 14 * u))
        painter.drawLine(QPointF(10.5 * u, 9.5 * u), QPointF(10.5 * u, 14 * u))
    elif kind == "eraser":  # 지우개 — 비스듬한 덩어리(아래 왼쪽 반은 채움, 위 오른쪽 반은 테두리) + 아래의 바닥 줄
        u = s / 18.0
        a, b, c, d = QPointF(2.5 * u, 11.5 * u), QPointF(9.5 * u, 4.5 * u), QPointF(15.5 * u, 10.5 * u), QPointF(8.5 * u, 17.5 * u)
        m1, m2 = QPointF(6 * u, 8 * u), QPointF(12 * u, 14 * u)
        painter.drawPolygon(QPolygonF([a, m1, m2, d]))
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(colour, 1.5 * u, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.drawPolygon(QPolygonF([a, b, c, d]))
        painter.drawLine(QPointF(10 * u, 17 * u), QPointF(16.5 * u, 17 * u))
    elif kind == "drag":  # 채운 점 2열×3행 — 잡는 손잡이
        u = s / 18.0
        for x in (6 * u, 12 * u):
            for y in (3.5 * u, 9 * u, 14.5 * u):
                painter.drawEllipse(QPointF(x, y), 1.8 * u, 1.8 * u)
    elif kind == "save":  # 아래로 향한 채운 화살촉 + 바닥 받침 줄
        u = s / 18.0
        painter.drawPolygon(QPolygonF([QPointF(4 * u, 6 * u), QPointF(14 * u, 6 * u), QPointF(9 * u, 12.5 * u)]))
        painter.drawRect(QRectF(3 * u, 14.5 * u, 12 * u, 2 * u))
    elif kind == "close":  # ✕ — 도구 패널의 닫기
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(colour, s * 0.11, Qt.SolidLine, Qt.RoundCap))
        painter.drawLine(QPointF(s * 0.28, s * 0.28), QPointF(s * 0.72, s * 0.72))
        painter.drawLine(QPointF(s * 0.72, s * 0.28), QPointF(s * 0.28, s * 0.72))


def pixmap(kind, color, size=18, dpr=1.0):
    """종류의 그림 — 보이는 크기 size×size, 픽셀은 그 dpr배. 모르는 종류는 ValueError(그리기 전에)."""
    if kind not in KINDS:
        raise ValueError(f"모르는 아이콘 종류: {kind!r} (쓸 수 있는 값: {', '.join(KINDS)})")
    colour = QColor(color)
    result = QPixmap(round(size * dpr), round(size * dpr))
    result.setDevicePixelRatio(dpr)
    result.fill(Qt.transparent)
    painter = QPainter(result)
    try:
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(colour)
        _draw(painter, kind, colour, float(size))
    finally:
        painter.end()
    return result


def icon(kind, color, size=18):
    """단추에 넣을 QIcon (2배로 그려 둠)."""
    return QIcon(pixmap(kind, color, size, ICON_DPR))
