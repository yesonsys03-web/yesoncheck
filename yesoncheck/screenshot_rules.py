"""스크린샷 틀의 순수 규칙 (Qt 없음) — 사각형 자르기·옮기기·크기 바꾸기·집기 판정·처음 자리·찍을 좌표.

사각형 `Rect` = (x, y, w, h), 전역 화면 좌표(정수). 오른쪽·아래는 x + w·y + h 미포함.
화면 위의 틀(screenshot_frame)과 플레이어 믹스인(player_screenshot)이 이 규칙을 부름 — 여기는 계산만.
"""

import math
from typing import NamedTuple, Optional, Sequence, Tuple

Rect = Tuple[int, int, int, int]
Edges = Tuple[float, float, float, float]     # 영상 그림의 가장자리 (left, top, right, bottom), 전역 실수 — player_screenshot의 _screenshot_picture_edges

MIN_SIZE = 16      # 틀의 가장 작은 한 변 (화면 좌표)
HANDLE_HIT = 6     # 손잡이 중심에서 가로·세로 이 거리 안이면 손잡이를 집은 것
CLICK_SLOP = 3     # 표시 편집에서 이보다 덜 움직이면 모양을 바꾸지 않음 (고르려다 떨린 것 — screenshot_markup이 씀)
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


def move_across(start: Rect, dx: int, dy: int, spec: "ScreenSpec", screens: Sequence["ScreenSpec"]) -> Tuple["ScreenSpec", Rect]:
    """옮기기 — 옮긴 사각형의 가운데가 든 화면(없으면 지금 화면 spec)으로 넘어가고, 그 화면 안으로 밈. 두 화면에 걸치지 않음."""
    x, y, w, h = start
    moved = (x + dx, y + dy, w, h)
    target = screen_of((moved[0] + w // 2, moved[1] + h // 2), screens) or spec
    return target, clamp_rect(moved, target.geometry)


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


def catch_rects(rect: Rect) -> Tuple[Rect, ...]:
    """마우스를 받아야 하는 자리 — 틀 사각형 하나 + 손잡이 여덟의 잡는 사각형(그 차례). 합집합 = hit_test가 None이 아닌 점.
    창은 이 자리만 알파 ≥ 1로 칠하고 나머지는 알파 0이라 클릭이 밑의 창으로 감."""
    side = 2 * HANDLE_HIT + 1
    return (rect,) + tuple((cx - HANDLE_HIT, cy - HANDLE_HIT, side, side) for _, cx, cy in _handle_centers(rect))


def _inside(geometry: Rect, point: Tuple[int, int]) -> bool:
    x, y, w, h = geometry
    return x <= point[0] < x + w and y <= point[1] < y + h


def centre_inside(rect: Rect, area: Rect) -> bool:
    """틀의 가운데 (x + w//2, y + h//2)가 area 안인가 — 왼쪽·위 끝은 안, 오른쪽·아래 끝은 밖(화면 판정 _inside와 같은 규칙)."""
    x, y, w, h = rect
    return _inside(area, (x + w // 2, y + h // 2))


def map_point(point: Tuple[float, float], old: Edges, new: Edges) -> Tuple[int, int]:
    """old 그림 위의 점을 new 그림 위의 같은 상대 자리로 (가로·세로 따로 늘리고 옮김), 가까운 정수로 반올림. old의 폭·높이가 0이면 ValueError."""
    ol, ot, orr, ob = old
    nl, nt, nr, nb = new
    ow, oh = orr - ol, ob - ot
    if ow <= 0 or oh <= 0:
        raise ValueError(f"그림 크기가 0 이하임: {old!r} (부른 쪽의 오류)")
    x = nl + (point[0] - ol) * (nr - nl) / ow
    y = nt + (point[1] - ot) * (nb - nt) / oh
    return (math.floor(x + 0.5), math.floor(y + 0.5))


def map_rect(rect: Rect, old: Edges, new: Edges) -> Rect:
    """사각형의 네 모서리(왼쪽 위·오른쪽 아래)를 map_point로 보낸 사각형."""
    x, y, w, h = rect
    x0, y0 = map_point((x, y), old, new)
    x1, y1 = map_point((x + w, y + h), old, new)
    return (x0, y0, x1 - x0, y1 - y0)


def same_size(old: Edges, new: Edges) -> bool:
    """두 그림의 폭·높이가 같은가 — 옮기기만 한 그림(가장자리를 더하고 빼며 생긴 실수 오차는 EDGE_EPS까지 같다고 봄)."""
    return (abs((new[2] - new[0]) - (old[2] - old[0])) <= EDGE_EPS
            and abs((new[3] - new[1]) - (old[3] - old[1])) <= EDGE_EPS)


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


# ---- 틀을 그릴 그릇 고르기 (Windows: 플레이어 창 안 위젯 ↔ 따로 된 창) ----

HOST_OUTSIDE_VIDEO = "영상 밖"
HOST_OUT_OF_WINDOW = "창 밖으로 나감"
HOST_OTHER_SCREEN = "다른 화면"
HOST_ESCAPE = "탈출구"
HOST_REASONS = (HOST_OUTSIDE_VIDEO, HOST_OUT_OF_WINDOW, HOST_OTHER_SCREEN, HOST_ESCAPE)
PRESS_BREAKS = (HOST_OUT_OF_WINDOW, HOST_OTHER_SCREEN)     # 누르는 중에도 창 안을 깨는 사유
HOST_MODES = ("auto", "overlay")


class HostMaterials(NamedTuple):
    """그릇 고르기의 재료 — video: 보이는 영상 영역(전역), client: 창 안쪽(전역), window_screen: 플레이어 창이 지금 있는 화면 (이름, geometry) 또는 None."""
    video: Rect
    client: Rect
    window_screen: Optional[Tuple[str, Rect]]
    minimized: bool


def catch_bounds(rect: Rect) -> Rect:
    """catch_rects(rect)의 바깥 사각형."""
    return (rect[0] - HANDLE_HIT, rect[1] - HANDLE_HIT, rect[2] + 2 * HANDLE_HIT + 1, rect[3] + 2 * HANDLE_HIT + 1)


def host_bounds(rect: Rect, client: Rect) -> Rect:
    """창 안 위젯의 전역 자리 — catch_bounds(rect)를 창 안쪽(client)에 자른 것. 겹침이 없으면 ValueError(창 안일 때만 부름)."""
    bx, by, bw, bh = catch_bounds(rect)
    cx, cy, cw, ch = client
    left, top = max(bx, cx), max(by, cy)
    right, bottom = min(bx + bw, cx + cw), min(by + bh, cy + ch)
    if right <= left or bottom <= top:
        raise ValueError(f"잡는 자리가 창 안쪽과 겹치지 않습니다: 틀 {rect}, 창 안쪽 {client}")
    return (left, top, right - left, bottom - top)


def host_reason(rect: Rect, spec: ScreenSpec, following: bool, materials: HostMaterials, mode: str) -> Optional[str]:
    """틀을 따로 된 창에 그려야 하는 사유 — 창 안에 그려도 되면 None. 사유는 하나뿐이라 가장 근본인 것부터."""
    if mode not in HOST_MODES:
        raise ValueError(f"모르는 그릇 모드: {mode!r} (가능: auto, overlay)")
    if mode == "overlay":
        return HOST_ESCAPE
    if materials.window_screen is None or materials.window_screen != (spec.name, tuple(spec.geometry)):
        return HOST_OTHER_SCREEN
    if not contains(materials.client, rect):
        return HOST_OUT_OF_WINDOW
    if not (following or centre_inside(rect, materials.video)):
        return HOST_OUTSIDE_VIDEO
    return None


def next_in_window(current: Optional[bool], reason: Optional[str], pressing: bool) -> bool:
    """다음에 창 안에 그릴지 — current: 지금 그릇(None = 처음). 누르는 중에는 창 안이 깨지는 사유(PRESS_BREAKS)만 그릇을 바꿈."""
    if current is None:
        return reason is None
    if pressing:
        return reason not in PRESS_BREAKS if current else False
    return reason is None
