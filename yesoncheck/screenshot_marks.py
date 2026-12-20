"""스크린샷 틀 안 표시의 순수 규칙 (Qt 없음) — 도구·색·굵기, 표시 자료, 화살촉, 둘레, 도구 줄 자리, 고르기·옮기기·크기 바꾸기,
수정 문구(글자 표시 — 종류 "text": 도구가 아니라 오른쪽 클릭의 문구 메뉴가 만드는 표시, 넣은 뒤에는 상자 모서리 손잡이로 크기를 바꿈).

좌표는 전역 논리 픽셀(틀의 `Rect`와 같은 좌표계), 굵기도 논리 픽셀 — 그림에 그릴 때 `scale_for`의
배율을 곱함. 화면 위의 틀과 그려 넣는 쪽이 이 규칙을 부름 — 여기는 계산만.
"""

import math
from typing import Dict, Iterable, List, NamedTuple, Optional, Sequence, Tuple

from yesoncheck.screenshot_rules import Rect

TOOLS = ("move", "pencil", "rect", "ellipse", "line", "arrow", "eraser")
DRAW_TOOLS = ("pencil", "rect", "ellipse", "line", "arrow")     # 표시를 만드는 도구 (옮기기·지우개는 아님)
COLORS = ("#ff3333", "#ffcc00", "#33cc66", "#33aaff", "#ffffff")   # 주석 모드의 색과 같은 값
WIDTHS = (2, 4, 8)
MIN_SHAPE = 3       # 도형의 가로·세로 중 큰 쪽이 이보다 작으면 버림 (논리 px)
PENCIL_STEP = 1     # 펜슬은 마지막 점에서 이만큼 떨어진 점만 붙임 (논리 px)
KEY_TOOLS: Dict[str, str] = {str(i + 1): t for i, t in enumerate(TOOLS)}
GRAB = 6            # 표시의 선에서 이만큼 + 굵기의 반 안이면 잡힘 (논리 px)
HANDLE_GRAB = 7     # 손잡이 점에서 가로·세로 모두 이 안이면 잡힘 (논리 px)
MIN_EDIT = 4        # 펜슬 크기 바꾸기 — 둘레 상자의 가장 작은 한 변 (논리 px)
ELLIPSE_STEPS = 72  # 타원 둘레를 이만큼의 다각형으로 보고 잡기를 셈
BOX_HANDLES = ("tl", "tr", "bl", "br")
END_HANDLES = ("start", "end")
ERASE_RADIUS: Dict[int, int] = {2: 6, 4: 10, 8: 16}    # 지우개 반지름 (논리 px) — 굵기 단추가 지우개 크기
ERASE_STEP = 2              # 지우개가 닿은 선을 이 간격 이하로 잘게 나눠 봄 (논리 px)
ELLIPSE_ERASE_STEPS = 180   # 지우개가 보는 타원 둘레의 꺾은선 변 수

# 수정 문구 — 화면 글자 표(ui_text)가 아니라 내용 자료: 화면 언어가 English여도 같은 문구 (이 차례 그대로 메뉴에)
PHRASES = ("컬러팝업", "레그수정", "DX처리", "효과빠짐", "톤 빠짐", "하이라이트 빠짐", "그림자 빠짐",
           "이지인아웃추가", "카메라팬수정", "멀티팬", "바이팩", "렌더링에러")
TEXT_SIZE: Dict[int, int] = {2: 16, 4: 22, 8: 32}     # 글자 크기 (논리 px, 굵게) — 굵기 단추가 글자 크기
TEXT_GAP = 6            # 글자 상자의 왼쪽 끝 = 오른쪽 클릭한 x + 이만큼
TEXT_PAD = 2            # 글자 표시의 둘레 = 상자 + 이만큼 (그리기의 어두운 테두리 폭 3의 반을 덮음)
TEXT_MIN_HEIGHT = 10    # 글자 크기 바꾸기 — 상자 높이의 바닥 (논리 px; 원래 이보다 낮던 상자는 원래 높이가 바닥)

Point = Tuple[float, float]


class Style(NamedTuple):
    tool: str
    color: str
    width: int


class Mark(NamedTuple):
    """tool = 표시 종류(도구 이름, 또는 글자 표시 "text"). 글자 표시의 points = 글자 상자의 (왼쪽 위, 오른쪽 아래) — 그려지는 상자(크기를
    바꾸면 이 상자가 커지고 그리기가 그 높이에 맞춰 글자를 키움), text = 그 글."""
    tool: str
    color: str
    width: int
    points: Tuple[Point, ...]
    text: str = ""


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
    if style.tool not in DRAW_TOOLS:
        raise ValueError(f"{style.tool} 도구는 표시를 만들지 않음 (부른 쪽의 오류)")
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
    """(x, y, w, h) — 굵기의 반과 화살촉까지. 글자 표시는 상자 + TEXT_PAD (테두리까지)."""
    if mark.tool == "text":
        x0, y0, x1, y1 = _box(mark.points)
        return (x0 - TEXT_PAD, y0 - TEXT_PAD, x1 - x0 + 2 * TEXT_PAD, y1 - y0 + 2 * TEXT_PAD)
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


def place_text(point: Point, size: Tuple[float, float], frame: Rect) -> Tuple[Point, Point]:
    """글자 상자의 (왼쪽 위, 오른쪽 아래) — 왼쪽 끝 = 클릭 x + TEXT_GAP, 클릭 y가 상자 세로 가운데. 그 뒤 틀 안으로 밂: 오른쪽·아래가
    넘치면 왼쪽·위로, 왼쪽·위는 틀의 왼쪽·위보다 앞서지 않게 (상자가 틀보다 크면 왼쪽 위 = 틀의 왼쪽 위)."""
    w, h = size
    fx, fy, fw, fh = frame
    left = min(point[0] + TEXT_GAP, fx + fw - w)
    top = min(point[1] - h / 2, fy + fh - h)
    left, top = max(fx, left), max(fy, top)
    return ((left, top), (left + w, top + h))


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


class BarLayout(NamedTuple):
    """도구 줄 안의 자리 (wrap_toolbar) — rects: 항목마다 (x, y, w, h)(묶음 차례대로 펼친 차례, 내용 좌표 — 도구 줄 여백 안쪽; 높이는 그
    줄의 높이), size: 내용 크기(가장 넓은 줄의 폭, 줄 높이의 합 + 줄 사이), rows: 줄 수."""
    rects: Tuple[Rect, ...]
    size: Tuple[int, int]
    rows: int


def wrap_toolbar(groups: Sequence[Sequence[Tuple[int, int]]], width: int, gap: int, spacing: int) -> BarLayout:
    """도구 줄 항목(묶음마다 (폭, 높이) 목록 — 도구·색·굵기·동작·크기 글)을 width 안에 여러 줄로 (설계 §7.10). 묶음 사이에서 먼저 접고(같은
    줄의 묶음 사이 gap), 한 묶음이 혼자 width보다 넓을 때만 그 묶음을 새 줄에서 시작해 항목 사이(spacing)에서 접음. 줄 사이는 spacing, 줄
    높이는 그 줄에서 가장 높은 항목. 혼자 width보다 넓은 항목은 그 줄에 혼자(넘침 — 너비를 고르는 쪽이 피함). 폭은 필요한 만큼만(가장 넓은 줄)."""
    lines: List[List[Tuple[int, int]]] = [[]]      # 줄마다 [(항목 번호, x)]
    sizes = [size for group in groups for size in group]
    line_width, index = 0, 0
    for group in groups:
        if not group:
            continue
        group_width = sum(w for w, _ in group) + spacing * (len(group) - 1)
        start = line_width + gap if lines[-1] else 0
        if start + group_width > width:
            if lines[-1]:
                lines.append([])
            start = 0
        if group_width <= width:
            for w, _ in group:
                lines[-1].append((index, start))
                start += w + spacing
                index += 1
            line_width = start - spacing
            continue
        line_width = 0
        for w, _ in group:                          # 혼자 넓은 묶음 — 항목 사이에서 접음
            start = line_width + spacing if lines[-1] else 0
            if lines[-1] and start + w > width:
                lines.append([])
                start = 0
            lines[-1].append((index, start))
            line_width = start + w
            index += 1
    rects: List[Rect] = [(0, 0, 0, 0)] * len(sizes)
    top, widest = 0, 0
    for line in lines:
        height = max(sizes[i][1] for i, _ in line)
        for i, x in line:
            rects[i] = (x, top, sizes[i][0], height)
            widest = max(widest, x + sizes[i][0])
        top += height + spacing
    return BarLayout(tuple(rects), (widest, top - spacing), len(lines))


def toolbar_min_width(groups: Sequence[Sequence[Tuple[int, int]]], gap: int, spacing: int, max_rows: int) -> int:
    """wrap_toolbar가 max_rows 줄 안에 드는 가장 좁은 너비. 줄 수가 바뀌는 너비는 이어진 항목들(사이에 gap·spacing)의 폭뿐이라 그 값만
    작은 차례로 봄 — 너비가 넓어질수록 줄이 줄어든다고 기대지 않음(혼자 넓은 묶음을 접는 규칙은 그렇지 않을 수 있음)."""
    items = [(w, first) for group in groups if group for first, (w, _) in zip([True] + [False] * (len(group) - 1), group)]
    candidates = set()
    for i in range(len(items)):
        run = 0
        for j in range(i, len(items)):
            w, first = items[j]
            run += w if j == i else w + (gap if first else spacing)
            candidates.add(run)
    for width in sorted(candidates):
        if wrap_toolbar(groups, width, gap, spacing).rows <= max_rows:
            return width
    raise ValueError(f"도구 줄 항목이 없음: {groups!r}")


TOOLBAR_MAX_ROWS = 3        # 도구 줄은 많아야 세 줄 (설계 §7.10 — 더 좁은 틀에서는 세 줄에 드는 가장 좁은 너비로, 틀보다 넓게)


def toolbar_layout(groups: Sequence[Sequence[Tuple[int, int]]], width: int, gap: int, spacing: int, max_rows: int) -> BarLayout:
    """틀 너비(width — 도구 줄의 내용 폭으로 쓸 수 있는 만큼)에 맞춘 도구 줄: width로 접어 max_rows 줄 안이면 그것(넉넉하면 지금처럼 한 줄,
    틀보다 넓지 않음), 아니면 max_rows 줄에 드는 가장 좁은 너비(toolbar_min_width — 틀보다 넓을 수 있음)로."""
    layout = wrap_toolbar(groups, width, gap, spacing)
    if layout.rows <= max_rows:
        return layout
    return wrap_toolbar(groups, toolbar_min_width(groups, gap, spacing, max_rows), gap, spacing)


def note_place(bar: Rect, note: Tuple[int, int], screen: Tuple[int, int], gap: int) -> Tuple[int, int]:
    """도구 줄 옆 잠깐 글(복사됨·저장됨·끌기 안내)의 왼쪽 위 (화면 지역 좌표). bar는 이미 놓인 도구 줄 (x, y, w, h).

    도구 줄과 겹치지 않고 화면 안: 같은 줄 오른쪽 → 같은 줄 왼쪽 → 도구 줄 아래 → 위(아래·위는 x를 도구 줄 왼쪽에 맞추고 화면 안으로 밂).
    도구 줄은 이 글 때문에 움직이지 않음 — 글이 뜨고 지는 동안 커서 밑의 단추가 밀려 다른 단추를 누르지 않게(최종 리뷰 M-2).
    글이 화면보다 넓지 않게 맞추는 것은 부른 쪽(도구 줄이 여러 줄로)."""
    bx, by, bw, bh = bar
    nw, nh = note
    sw, sh = screen
    if by + nh <= sh:
        if bx + bw + gap + nw <= sw:
            return (bx + bw + gap, by)
        if bx - gap - nw >= 0:
            return (bx - gap - nw, by)
    x = max(0, min(bx, sw - nw))
    if by + bh + gap + nh <= sh:
        return (x, by + bh + gap)
    return (x, max(0, by - gap - nh))


# 고르기·옮기기·크기 바꾸기 ------------------------------------------------------------------

def _segment_distance(p: Point, a: Point, b: Point) -> float:
    ax, ay = a
    dx, dy = b[0] - ax, b[1] - ay
    length2 = dx * dx + dy * dy
    if length2 == 0:
        return math.hypot(p[0] - ax, p[1] - ay)
    t = max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / length2))
    return math.hypot(p[0] - (ax + t * dx), p[1] - (ay + t * dy))


def _box(points: Sequence[Point]) -> Tuple[float, float, float, float]:
    """(왼, 위, 오른, 아래) — 굵기 없이."""
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    return (min(xs), min(ys), max(xs), max(ys))


def _segments(mark: Mark) -> List[Tuple[Point, Point]]:
    """그 표시가 그리는 선 조각들 (잡기 판정용)."""
    pts = mark.points
    if mark.tool == "pencil":
        if len(pts) == 1:
            return [(pts[0], pts[0])]
        return list(zip(pts[:-1], pts[1:]))
    first, last = pts[0], pts[-1]
    if mark.tool == "rect":
        x0, y0, x1, y1 = _box((first, last))
        corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        return [(corners[i], corners[(i + 1) % 4]) for i in range(4)]
    if mark.tool == "ellipse":
        x0, y0, x1, y1 = _box((first, last))
        cx, cy, rx, ry = (x0 + x1) / 2, (y0 + y1) / 2, (x1 - x0) / 2, (y1 - y0) / 2
        ring = [(cx + rx * math.cos(2 * math.pi * k / ELLIPSE_STEPS), cy + ry * math.sin(2 * math.pi * k / ELLIPSE_STEPS))
                for k in range(ELLIPSE_STEPS)]
        return [(ring[k], ring[(k + 1) % ELLIPSE_STEPS]) for k in range(ELLIPSE_STEPS)]
    if mark.tool == "line":
        return [(first, last)]
    if mark.tool == "arrow":
        a, b = arrow_head(first, last, mark.width)
        return [(first, last), (a, last), (last, b)]
    raise ValueError(f"모르는 표시 도구: {mark.tool!r}")


def hit_mark(marks: Sequence[Mark], point: Point) -> Optional[int]:
    """위에 그려진 것(뒤쪽 번호)부터 — 선까지의 거리가 GRAB + 굵기의 반 이하인 첫 표시의 번호, 없으면 None. 글자 표시는 상자 안쪽 전체
    (사방 GRAB 여유)가 잡힘.

    사각형·타원의 안쪽 빈 곳은 잡히지 않음 (큰 사각형 안에도 그릴 수 있게). 둘레 상자(굵기 포함)를 GRAB + 굵기의 반만큼 넓힌
    상자 밖의 점이면 그 표시는 선을 보지 않고 건너뜀 (결과는 같음 — 선은 그 상자 안에 있으므로)."""
    px, py = point
    for index in range(len(marks) - 1, -1, -1):
        mark = marks[index]
        if mark.tool == "text":     # 글자는 상자 안쪽 전체 (GRAB 여유)
            x0, y0, x1, y1 = _box(mark.points)
            if x0 - GRAB <= px <= x1 + GRAB and y0 - GRAB <= py <= y1 + GRAB:
                return index
            continue
        reach = GRAB + mark.width / 2
        x, y, w, h = bounds(mark)
        if px < x - reach or px > x + w + reach or py < y - reach or py > y + h + reach:
            continue
        if any(_segment_distance(point, a, b) <= reach for a, b in _segments(mark)):
            return index
    return None


def handles(mark: Mark) -> Tuple[Tuple[str, Point], ...]:
    """손잡이 (이름, 점). 사각형·타원·펜슬·글자 표시는 둘레 상자(굵기 제외 — 글자는 글자 상자)의 네 모서리, 선·화살표는 두 끝.
    점 하나인 펜슬은 ()."""
    if mark.tool in ("line", "arrow"):
        return (("start", mark.points[0]), ("end", mark.points[-1]))
    if mark.tool not in ("rect", "ellipse", "pencil", "text"):
        raise ValueError(f"모르는 표시 도구: {mark.tool!r}")
    x0, y0, x1, y1 = _box(mark.points)
    if mark.tool == "pencil" and x0 == x1 and y0 == y1:
        return ()
    return (("tl", (x0, y0)), ("tr", (x1, y0)), ("bl", (x0, y1)), ("br", (x1, y1)))


def hit_handle(mark: Mark, point: Point) -> Optional[str]:
    """handles의 차례로 — 가로·세로 거리가 모두 HANDLE_GRAB 이하인 첫 손잡이 이름, 없으면 None."""
    for name, (hx, hy) in handles(mark):
        if abs(point[0] - hx) <= HANDLE_GRAB and abs(point[1] - hy) <= HANDLE_GRAB:
            return name
    return None


def move_mark(mark: Mark, dx: float, dy: float) -> Mark:
    """모든 점을 같은 만큼 (틀 안에 가두지 않음)."""
    return mark._replace(points=tuple((x + dx, y + dy) for x, y in mark.points))


def _opposite(box: Tuple[float, float, float, float], handle: str) -> Point:
    x0, y0, x1, y1 = box
    return {"tl": (x1, y1), "tr": (x0, y1), "bl": (x1, y0), "br": (x0, y0)}[handle]


def resize_mark(mark: Mark, handle: str, point: Point) -> Optional[Mark]:
    """손잡이 handle을 point로 끈 모양. None = 너무 작아 받지 않음 (부른 쪽은 화면의 모양을 그대로 둠).

    사각형·타원은 맞은편 모서리 고정(뒤집혀도 됨), 선·화살표는 그 끝만, 펜슬은 맞은편 고정·축마다 비례·뒤집지 않음
    (축마다 바닥 = min(원래 길이, MIN_EDIT) — 원래 작던 축은 원래 길이 밑으로만 안 내려감, 원래 길이 0인 축은 그대로). 그 도구에 없는 손잡이는 ValueError.
    글자 표시는 `_resize_text` (맞은편 고정·글자 비율 유지·뒤집지 않음 — None을 돌려주지 않음)."""
    if mark.tool == "text":
        return _resize_text(mark, handle, point)
    if mark.tool in ("line", "arrow"):
        if handle not in END_HANDLES:
            raise ValueError(f"{mark.tool}에 없는 손잡이: {handle!r}")
        start, end = (point, mark.points[-1]) if handle == "start" else (mark.points[0], point)
        if max(abs(end[0] - start[0]), abs(end[1] - start[1])) < MIN_SHAPE:
            return None
        return mark._replace(points=(start, end))
    if mark.tool not in ("rect", "ellipse", "pencil"):
        raise ValueError(f"모르는 표시 도구: {mark.tool!r}")
    if handle not in BOX_HANDLES:
        raise ValueError(f"{mark.tool}에 없는 손잡이: {handle!r}")
    box = _box(mark.points)
    ox, oy = _opposite(box, handle)
    if mark.tool != "pencil":
        if max(abs(point[0] - ox), abs(point[1] - oy)) < MIN_SHAPE:
            return None
        return mark._replace(points=((ox, oy), point))
    sx = 1 if handle in ("tr", "br") else -1        # 끄는 모서리가 맞은편의 어느 쪽인지 (오른쪽 +1)
    sy = 1 if handle in ("bl", "br") else -1
    old_w, old_h = box[2] - box[0], box[3] - box[1]
    new_w = max(float(min(old_w, MIN_EDIT)), sx * (point[0] - ox))
    new_h = max(float(min(old_h, MIN_EDIT)), sy * (point[1] - oy))

    def scaled(value: float, origin: float, old: float, new: float) -> float:
        return value if old == 0 else origin + (value - origin) * new / old

    return mark._replace(points=tuple((scaled(x, ox, old_w, new_w), scaled(y, oy, old_h, new_h))
                                      for x, y in mark.points))


def _resize_text(mark: Mark, handle: str, point: Point) -> Mark:
    """글자 상자를 맞은편 모서리 고정·가로:세로 유지로 키우거나 줄임 (Task 15). 배율 = max(가로로 끈 거리 ÷ 원래 폭, 세로로 끈 거리 ÷ 원래 높이)
    — 끈 거리는 맞은편 모서리에서 그 손잡이 쪽으로 잰 값(반대쪽이면 음수). 새 높이 = max(바닥, 배율 × 원래 높이), 바닥 =
    min(원래 높이, TEXT_MIN_HEIGHT) — 맞은편을 넘어가도 뒤집지 않고 바닥에서 멈춤, 원래 낮던 상자는 커지지 않음. 새 폭 = 새 높이 × 원래 폭 ÷ 원래 높이.
    돌려주는 points = (왼쪽 위, 오른쪽 아래). 상자의 가로·세로가 0 이하이면 ValueError."""
    if handle not in BOX_HANDLES:
        raise ValueError(f"text에 없는 손잡이: {handle!r}")
    box = _box(mark.points)
    old_w, old_h = box[2] - box[0], box[3] - box[1]
    if old_w <= 0 or old_h <= 0:
        raise ValueError(f"글자 상자의 크기가 0 이하: {mark.points}")
    ox, oy = _opposite(box, handle)
    sx = 1 if handle in ("tr", "br") else -1        # 끄는 모서리가 맞은편의 어느 쪽인지 (오른쪽 +1)
    sy = 1 if handle in ("bl", "br") else -1
    factor = max(sx * (point[0] - ox) / old_w, sy * (point[1] - oy) / old_h)
    new_h = max(min(old_h, float(TEXT_MIN_HEIGHT)), factor * old_h)
    new_w = new_h * old_w / old_h
    fx, fy = ox + sx * new_w, oy + sy * new_h
    return mark._replace(points=((min(ox, fx), min(oy, fy)), (max(ox, fx), max(oy, fy))))


def mark_rect(mark: Mark) -> Rect:
    """그 표시(손잡이 포함)를 다시 그릴 사각형 — bounds의 네 모서리로 dirty_rect."""
    x, y, w, h = bounds(mark)
    return dirty_rect(((x, y), (x + w, y), (x, y + h), (x + w, y + h)), mark.width)


def union_rect(a: Optional[Rect], b: Optional[Rect]) -> Optional[Rect]:
    if a is None:
        return b
    if b is None:
        return a
    x0, y0 = min(a[0], b[0]), min(a[1], b[1])
    x1, y1 = max(a[0] + a[2], b[0] + b[2]), max(a[1] + a[3], b[1] + b[3])
    return (x0, y0, x1 - x0, y1 - y0)


# 지우개 — 지나간 부분만 ---------------------------------------------------------------------

def outlines(mark: Mark) -> Tuple[Tuple[Point, ...], ...]:
    """표시의 선을 꺾은선들로 — 펜슬은 점들 그대로, 사각형은 네 모서리를 돌아 처음으로 닫힌 5점, 타원은 ELLIPSE_ERASE_STEPS각형(닫힘),
    선은 2점, 화살표는 몸통(2점) + 촉(a → 끝점 → b, 3점)."""
    pts = mark.points
    if mark.tool == "pencil":
        return (tuple(pts),)
    first, last = pts[0], pts[-1]
    if mark.tool == "rect":
        x0, y0, x1, y1 = _box((first, last))
        return (((x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)),)
    if mark.tool == "ellipse":
        x0, y0, x1, y1 = _box((first, last))
        cx, cy, rx, ry = (x0 + x1) / 2, (y0 + y1) / 2, (x1 - x0) / 2, (y1 - y0) / 2
        ring = tuple((cx + rx * math.cos(2 * math.pi * k / ELLIPSE_ERASE_STEPS),
                      cy + ry * math.sin(2 * math.pi * k / ELLIPSE_ERASE_STEPS)) for k in range(ELLIPSE_ERASE_STEPS))
        return (ring + (ring[0],),)
    if mark.tool == "line":
        return ((first, last),)
    if mark.tool == "arrow":
        a, b = arrow_head(first, last, mark.width)
        return ((first, last), (a, last, b))
    raise ValueError(f"모르는 표시 도구: {mark.tool!r}")


def _crosses(p: Point, q: Point, r: Point, s: Point) -> bool:
    """선분 p–q와 r–s가 만나는지 (끝이 닿는 것 포함)."""
    def side(a: Point, b: Point, c: Point) -> float:
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
    d1, d2, d3, d4 = side(r, s, p), side(r, s, q), side(p, q, r), side(p, q, s)
    if ((d1 > 0 > d2) or (d1 < 0 < d2)) and ((d3 > 0 > d4) or (d3 < 0 < d4)):
        return True
    return (d1 == 0 and _segment_distance(p, r, s) == 0) or (d2 == 0 and _segment_distance(q, r, s) == 0) or \
        (d3 == 0 and _segment_distance(r, p, q) == 0) or (d4 == 0 and _segment_distance(s, p, q) == 0)


def _segment_box_distance(a: Point, b: Point, points: Sequence[Point]) -> float:
    """선분 a–b와 사각형(points의 둘레 상자)의 거리 — 선분이 상자 안에 있거나 가로지르면 0."""
    x0, y0, x1, y1 = _box(points)
    if any(x0 <= p[0] <= x1 and y0 <= p[1] <= y1 for p in (a, b)):
        return 0.0
    corners = ((x0, y0), (x1, y0), (x1, y1), (x0, y1))
    edges = [(corners[i], corners[(i + 1) % 4]) for i in range(4)]
    if any(_crosses(a, b, c, d) for c, d in edges):
        return 0.0
    return min([_segment_distance(c, a, b) for c in corners] +
               [_segment_distance(p, c, d) for p in (a, b) for c, d in edges])


def _erase_one(mark: Mark, a: Point, b: Point, radius: float) -> Optional[Tuple[Mark, ...]]:
    """한 표시를 지운 뒤의 조각들 (지운 것이 없으면 None). 조각은 2점 이상의 펜슬 표시. 글자 표시는 조각내지 않음 — 지우개(선분과
    상자의 거리 ≤ radius)가 닿으면 통째로 빠짐(())."""
    if mark.tool == "text":
        return () if _segment_box_distance(a, b, mark.points) <= radius else None
    reach = radius + mark.width / 2
    ex0, ey0 = min(a[0], b[0]) - reach, min(a[1], b[1]) - reach
    ex1, ey1 = max(a[0], b[0]) + reach, max(a[1], b[1]) + reach
    x, y, w, h = bounds(mark)
    if x > ex1 or x + w < ex0 or y > ey1 or y + h < ey0:
        return None         # 둘레 상자로 먼저 거름

    def inside(p: Point) -> bool:
        return _segment_distance(p, a, b) <= reach

    pts = mark.points
    if mark.tool == "pencil" and all(p == pts[0] for p in pts):
        return () if inside(pts[0]) else None       # 점 — 안이면 통째로, 밖이면 그대로
    closed = mark.tool in ("rect", "ellipse")
    changed = False
    pieces: List[List[Point]] = []
    for line in outlines(mark):
        runs: List[List[Point]] = []
        start_erased = inside(line[0])
        line_changed = start_erased
        current: List[Point] = [] if start_erased else [line[0]]
        for p, q in zip(line[:-1], line[1:]):
            if min(p[0], q[0]) > ex1 or max(p[0], q[0]) < ex0 or min(p[1], q[1]) > ey1 or max(p[1], q[1]) < ey0:
                current.append(q)       # 이 선분은 지우개에서 멂 — 원래 점만
                continue
            n = max(1, math.ceil(math.hypot(q[0] - p[0], q[1] - p[1]) / ERASE_STEP))
            for k in range(1, n + 1):
                point = q if k == n else (p[0] + (q[0] - p[0]) * k / n, p[1] + (q[1] - p[1]) * k / n)
                if inside(point):
                    line_changed = True
                    if current:
                        runs.append(current)
                        current = []
                else:
                    current.append(point)
        if current:
            runs.append(current)
        if line_changed:
            changed = True
            if closed and not start_erased and len(runs) >= 2:
                runs = [runs[-1] + runs[0][1:]] + runs[1:-1]    # 시작점에서 끊기지 않게 끝 조각과 첫 조각을 이음
        pieces.extend(runs)
    if not changed:
        return None
    return tuple(Mark("pencil", mark.color, mark.width, tuple(run)) for run in pieces if len(run) >= 2)


def erase_marks(marks: Sequence[Mark], a: Point, b: Point, radius: float) -> Optional[Tuple[Mark, ...]]:
    """선분 a–b(같으면 점) 둘레의 지우개(반지름 radius)가 지운 뒤의 묶음 — 바뀐 것이 없으면 None.

    닿음 = 선의 가운데까지의 거리가 radius + 굵기의 반 이하. 닿지 않은 표시는 같은 객체 그대로, 닿은 표시는 남은 조각들(펜슬 표시)이
    그 쌓임 자리에 차례대로. 점 하나만 남은 조각은 버림. 글자 표시는 상자에 닿으면 통째로 빠짐."""
    out: List[Mark] = []
    changed = False
    for mark in marks:
        pieces = _erase_one(mark, a, b, radius)
        if pieces is None:
            out.append(mark)
        else:
            changed = True
            out.extend(pieces)
    return tuple(out) if changed else None
