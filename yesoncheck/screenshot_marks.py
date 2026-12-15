"""스크린샷 틀 안 표시의 순수 규칙 (Qt 없음) — 도구·색·굵기, 표시 자료, 화살촉, 둘레, 도구 줄 자리.

좌표는 전역 논리 픽셀(틀의 `Rect`와 같은 좌표계), 굵기도 논리 픽셀 — 그림에 그릴 때 `scale_for`의
배율을 곱함. 화면 위의 틀과 그려 넣는 쪽이 이 규칙을 부름 — 여기는 계산만.
"""

import math
from typing import Dict, Iterable, List, NamedTuple, Optional, Sequence, Tuple

from yesoncheck.screenshot_rules import Rect

TOOLS = ("move", "pencil", "rect", "ellipse", "line", "arrow")
DRAW_TOOLS = TOOLS[1:]
COLORS = ("#ff3333", "#ffcc00", "#33cc66", "#33aaff", "#ffffff")   # 주석 모드의 색과 같은 값
WIDTHS = (2, 4, 8)
MIN_SHAPE = 3       # 도형의 가로·세로 중 큰 쪽이 이보다 작으면 버림 (논리 px)
PENCIL_STEP = 1     # 펜슬은 마지막 점에서 이만큼 떨어진 점만 붙임 (논리 px)
KEY_TOOLS: Dict[str, str] = {str(i + 1): t for i, t in enumerate(TOOLS)}

Point = Tuple[float, float]


class Style(NamedTuple):
    tool: str
    color: str
    width: int


class Mark(NamedTuple):
    tool: str
    color: str
    width: int
    points: Tuple[Point, ...]


DEFAULT_STYLE = Style("move", "#ff3333", 4)


def check_style(style: Style) -> Style:
    if style.tool not in TOOLS:
        raise ValueError(f"모르는 표시 도구: {style.tool!r}")
    if style.color not in COLORS:
        raise ValueError(f"모르는 표시 색: {style.color!r}")
    if style.width not in WIDTHS:
        raise ValueError(f"모르는 표시 굵기: {style.width!r}")
    return style


def extend_stroke(points: List[Point], point: Point) -> bool:
    """마지막 점에서 PENCIL_STEP 이상 떨어졌으면 붙이고 True."""
    lx, ly = points[-1]
    if math.hypot(point[0] - lx, point[1] - ly) < PENCIL_STEP:
        return False
    points.append(point)
    return True


def finish(style: Style, points: Sequence[Point]) -> Optional[Mark]:
    """끝난 획·도형을 표시로. 펜슬은 점 하나여도 표시, 그 밖은 첫·끝 점만 담고 너무 작으면 None."""
    check_style(style)
    if style.tool == "move":
        raise ValueError("move 도구는 표시를 만들지 않음 (부른 쪽의 오류)")
    if not points:
        raise ValueError("점이 없음")
    if style.tool == "pencil":
        return Mark(style.tool, style.color, style.width, tuple(points))
    first, last = points[0], points[-1]
    if max(abs(last[0] - first[0]), abs(last[1] - first[1])) < MIN_SHAPE:
        return None
    return Mark(style.tool, style.color, style.width, (first, last))


def arrow_head(start: Point, end: Point, width: int) -> Tuple[Point, Point]:
    """화살촉의 두 바깥 끝 — 끝점에서 시작점 쪽으로 ±30°, 길이 min(max(12, 4·굵기), 선 길이의 절반)."""
    dx, dy = start[0] - end[0], start[1] - end[1]
    length = math.hypot(dx, dy)
    if length == 0:
        return (end, end)
    head = min(max(12.0, 4.0 * width), length * 0.5)
    ux, uy = dx / length, dy / length
    c, s = math.cos(math.radians(30)), math.sin(math.radians(30))
    a = (end[0] + head * (ux * c - uy * s), end[1] + head * (ux * s + uy * c))
    b = (end[0] + head * (ux * c + uy * s), end[1] + head * (-ux * s + uy * c))
    return (a, b)


def bounds(mark: Mark) -> Tuple[float, float, float, float]:
    """(x, y, w, h) — 굵기의 반과 화살촉까지."""
    pts = list(mark.points)
    if mark.tool == "arrow":
        pts.extend(arrow_head(mark.points[0], mark.points[-1], mark.width))
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    half = mark.width / 2
    x0, y0 = min(xs) - half, min(ys) - half
    return (x0, y0, max(xs) + half - x0, max(ys) + half - y0)


def touches(mark: Mark, rect: Rect) -> bool:
    x, y, w, h = bounds(mark)
    rx, ry, rw, rh = rect
    return x < rx + rw and x + w > rx and y < ry + rh and y + h > ry


def dirty_rect(points: Iterable[Point], width: int) -> Rect:
    """그 점들을 감싸는 정수 사각형 — 사방으로 4·굵기 + 12px 여유."""
    pts = list(points)
    pad = 4 * width + 12
    x0 = math.floor(min(p[0] for p in pts)) - pad
    y0 = math.floor(min(p[1] for p in pts)) - pad
    x1 = math.ceil(max(p[0] for p in pts)) + pad
    y1 = math.ceil(max(p[1] for p in pts)) + pad
    return (x0, y0, x1 - x0, y1 - y0)


def scale_for(image_size: Tuple[int, int], rect: Rect) -> Tuple[float, float]:
    """그림 크기 ÷ 영역 크기."""
    if rect[2] <= 0 or rect[3] <= 0:
        raise ValueError(f"영역 크기가 0 이하: {rect}")
    return (image_size[0] / rect[2], image_size[1] / rect[3])


def toolbar_place(frame: Rect, bar: Tuple[int, int], screen: Tuple[int, int], gap: int) -> Tuple[int, int]:
    """도구 줄의 왼쪽 위 (화면 지역 좌표) — 틀 아래, 넘치면 위, 그것도 안 되면 틀 안."""
    x, y, w, h = frame
    bw, bh = bar
    if y + h + gap + bh <= screen[1]:
        ty = y + h + gap
    elif y - gap - bh >= 0:
        ty = y - gap - bh
    else:
        x, ty = x + gap, y + h - gap - bh
    return (max(0, min(x, screen[0] - bw)), ty)
