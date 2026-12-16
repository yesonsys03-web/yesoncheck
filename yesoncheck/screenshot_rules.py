"""스크린샷 틀의 순수 규칙 (Qt 없음) — 사각형 자르기·옮기기·크기 바꾸기·집기 판정·처음 자리·찍을 좌표.

사각형 `Rect` = (x, y, w, h), 전역 화면 좌표(정수). 오른쪽·아래는 x + w·y + h 미포함.
화면 위의 틀(screenshot_frame)과 플레이어 믹스인(player_screenshot)이 이 규칙을 부름 — 여기는 계산만.
"""

import math
from typing import NamedTuple, Optional, Sequence, Tuple

Rect = Tuple[int, int, int, int]

MIN_SIZE = 16      # 틀의 가장 작은 한 변 (화면 좌표)
HANDLE_HIT = 6     # 손잡이 중심에서 가로·세로 이 거리 안이면 손잡이를 집은 것
CLICK_SLOP = 3     # 틀 밖에서 이보다 덜 움직이고 놓으면 새 영역을 만들지 않음 (위젯이 씀)
HANDLES = ("nw", "n", "ne", "e", "se", "s", "sw", "w")


class ScreenSpec(NamedTuple):
    name: str
    geometry: Rect
    dpr: float


def clamp_rect(rect: Rect, screen: Rect) -> Rect:
    """크기를 MIN_SIZE~화면 크기로 맞추고 자리를 화면 안으로 밈."""
    x, y, w, h = rect
    sx, sy, sw, sh = screen
    w = min(max(w, MIN_SIZE), sw)
    h = min(max(h, MIN_SIZE), sh)
    x = min(max(x, sx), sx + sw - w)
    y = min(max(y, sy), sy + sh - h)
    return (x, y, w, h)


def move_rect(start: Rect, dx: int, dy: int, screen: Rect) -> Rect:
    x, y, w, h = start
    return clamp_rect((x + dx, y + dy, w, h), screen)


def resize_rect(start: Rect, handle: str, dx: int, dy: int, screen: Rect) -> Rect:
    """그 손잡이의 변만 움직임. 모르는 손잡이는 ValueError."""
    if handle not in HANDLES:
        raise ValueError(f"모르는 손잡이: {handle!r}")
    x, y, w, h = start
    sx, sy, sw, sh = screen
    left, top, right, bottom = x, y, x + w, y + h
    if "w" in handle:
        left = min(max(left + dx, sx), right - MIN_SIZE)
    if "e" in handle:
        right = min(max(right + dx, left + MIN_SIZE), sx + sw)
    if "n" in handle:
        top = min(max(top + dy, sy), bottom - MIN_SIZE)
    if "s" in handle:
        bottom = min(max(bottom + dy, top + MIN_SIZE), sy + sh)
    return (left, top, right - left, bottom - top)


def _grow_axis(anchor: int, point: int) -> Tuple[int, int]:
    """한 축의 (시작, 길이) — MIN_SIZE보다 짧으면 끄는 방향으로 늘림 (앵커 쪽 끝은 그대로)."""
    if abs(point - anchor) >= MIN_SIZE:
        lo = min(anchor, point)
        return lo, abs(point - anchor)
    if point >= anchor:
        return anchor, MIN_SIZE
    return anchor - MIN_SIZE, MIN_SIZE


def new_rect(anchor: Tuple[int, int], point: Tuple[int, int], screen: Rect) -> Rect:
    """끌어서 새로 만드는 사각형 — 두 점을 화면 안으로 자르고, 짧은 변은 끄는 방향으로 늘림."""
    sx, sy, sw, sh = screen

    def clip(p):
        return (min(max(p[0], sx), sx + sw), min(max(p[1], sy), sy + sh))

    ax, ay = clip(anchor)
    px, py = clip(point)
    x, w = _grow_axis(ax, px)
    y, h = _grow_axis(ay, py)
    return clamp_rect((x, y, w, h), screen)


def _handle_centers(rect: Rect):
    x, y, w, h = rect
    mx, my = x + w // 2, y + h // 2
    return (
        ("nw", x, y), ("ne", x + w, y), ("se", x + w, y + h), ("sw", x, y + h),
        ("n", mx, y), ("e", x + w, my), ("s", mx, y + h), ("w", x, my),
    )


def hit_test(rect: Rect, point: Tuple[int, int]) -> Optional[str]:
    """모서리 손잡이 → 변 손잡이 → "move"(사각형 안) → None 차례."""
    px, py = point
    for name, cx, cy in _handle_centers(rect):
        if abs(px - cx) <= HANDLE_HIT and abs(py - cy) <= HANDLE_HIT:
            return name
    x, y, w, h = rect
    if x <= px < x + w and y <= py < y + h:
        return "move"
    return None


def _inside(geometry: Rect, point: Tuple[int, int]) -> bool:
    x, y, w, h = geometry
    return x <= point[0] < x + w and y <= point[1] < y + h


def screen_of(point: Tuple[int, int], screens: Sequence[ScreenSpec]) -> Optional[ScreenSpec]:
    for spec in screens:
        if _inside(spec.geometry, point):
            return spec
    return None


def default_rect(viewport: Rect, screens: Sequence[ScreenSpec]) -> Tuple[ScreenSpec, Rect]:
    """처음 자리 — 영상 영역 가운데가 든 화면(없으면 첫 화면)에서 영상 영역과 화면의 겹침."""
    vx, vy, vw, vh = viewport
    spec = screen_of((vx + vw // 2, vy + vh // 2), screens) or screens[0]
    sx, sy, sw, sh = spec.geometry
    left, top = max(vx, sx), max(vy, sy)
    right, bottom = min(vx + vw, sx + sw), min(vy + vh, sy + sh)
    overlap = (left, top, right - left, bottom - top) if right > left and bottom > top else viewport
    return spec, clamp_rect(overlap, spec.geometry)


EDGE_EPS = 1e-3    # 가장자리 실수 오차 — 정수로 맞출 때 이만큼은 같은 줄로 봄


def picture_area(viewport: Rect, picture: Optional[Tuple[float, float, float, float]]) -> Rect:
    """처음 자리 — 보이는 영상 그림(가장자리 left·top·right·bottom, viewport와 같은 전역 좌표)과 뷰포트의 겹침을
    안쪽 정수 픽셀로 맞춤(어두운 여백이 한 줄도 안 들어가게). 그림이 없거나 겹침이 MIN_SIZE보다 작으면 뷰포트."""
    if picture is None:
        return viewport
    vx, vy, vw, vh = viewport
    left = math.ceil(max(picture[0], vx) - EDGE_EPS)
    top = math.ceil(max(picture[1], vy) - EDGE_EPS)
    right = math.floor(min(picture[2], vx + vw) + EDGE_EPS)
    bottom = math.floor(min(picture[3], vy + vh) + EDGE_EPS)
    if right - left < MIN_SIZE or bottom - top < MIN_SIZE:
        return viewport
    return (left, top, right - left, bottom - top)


def pixel_size(rect: Rect, dpr: float) -> Tuple[int, int]:
    return (int(rect[2] * dpr + 0.5), int(rect[3] * dpr + 0.5))   # Qt의 qRound와 같게 (파이썬 round는 .5에서 짝수로)


def grab_origin(rect: Rect, screen: Rect, platform: str) -> Tuple[int, int]:
    """화면을 찍을 때 넘길 왼쪽 위 — macOS는 전역 좌표, 그 밖은 그 화면 기준 좌표."""
    if platform == "darwin":
        return (rect[0], rect[1])
    return (rect[0] - screen[0], rect[1] - screen[1])


def contains(outer: Rect, inner: Rect) -> bool:
    ox, oy, ow, oh = outer
    ix, iy, iw, ih = inner
    return ix >= ox and iy >= oy and ix + iw <= ox + ow and iy + ih <= oy + oh


def size_text(size: Tuple[int, int]) -> str:
    return f"{size[0]}×{size[1]}"


def in_window(client: Rect, client_dpr: float, spec: ScreenSpec, rect: Rect) -> bool:
    """(Mac) 앱이 직접 그릴 영역인가 — 창 안쪽(client: geometry — 제목 막대 뺌, 전역 좌표)에 다 들고 창 배율 = 틀 화면 배율일 때만
    (배율이 다르면 앱 그림의 픽셀 수가 화면 찍기와 달라짐 — 그런 영역은 화면 찍기)."""
    return contains(client, rect) and client_dpr == spec.dpr


def local_pixel_rect(client: Rect, rect: Rect, dpr: float) -> Rect:
    """전역 rect를 창 안쪽(client) 기준 장치 픽셀 사각형으로 — 자리·크기 모두 qRound (pixel_size와 같은 규칙)."""
    return (int((rect[0] - client[0]) * dpr + 0.5), int((rect[1] - client[1]) * dpr + 0.5)) + pixel_size(rect, dpr)
