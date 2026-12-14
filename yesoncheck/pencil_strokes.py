"""펜슬(자유 곡선) 주석 획의 순수 규칙 — Qt·cv2·numpy 없음, 표준 라이브러리만.

획은 글자 `"x,y x,y …"`로 저장 — x,y는 정규 좌표 × 65535를 반올림한 정수(`GRID`). 점마다 셋째 값(필압 자리)이
올 수 있으나 지금은 받아서 보존만 하고 쓰지 않음. `frame_annotations`가 이 모듈을 import하므로 그쪽을 import하지 않음(순환 금지).
"""

import math
import re
from typing import Optional, Sequence

GRID = 65535
PENCIL_TYPE = "pencil"
PENCIL_MAX_STROKES = 200
FLATTEN_TOLERANCE_PX = 0.1
SIMPLIFY_TOLERANCE_PX = 0.35  # 합 0.45px ≤ 0.5px
SIMPLIFY_WINDOW = 32  # 단순화는 이 점 수만큼의 창마다 따로 — 재귀 깊이·비용을 묶는다

_DIGITS = re.compile(r"[0-9]+")  # ASCII 숫자만·토큰 전체(fullmatch) — int()는 '+1'·'1_0'을, \d·$는 전각 숫자·끝 개행을 받으므로 쓰지 않음


def _parse_value(text: str) -> int:
    if not _DIGITS.fullmatch(text):
        raise ValueError(f"펜슬 획의 값이 0 이상의 정수가 아닙니다: {text!r}")
    value = int(text)
    if value > GRID:
        raise ValueError(f"펜슬 획의 값이 범위(0~{GRID})를 넘습니다: {value}")
    return value


# 빠른 길 — 흔한 모양(점은 한 칸 공백으로, 값은 ASCII 숫자 1~5자리)을 정규식 하나로 통째로 확인하고, 5자리 값이 65535를 넘는지 따로 찾는다.
# 여기에 안 맞는 글자는 모두 느린 길(_parse_stroke_slow)이 판정하므로 받고 거르는 결정·오류 글은 그대로다. [0-9]·fullmatch를 쓰는 까닭은 위 _DIGITS와 같다.
_FAST_STROKE = re.compile(r"[0-9]{1,5},[0-9]{1,5}(?:,[0-9]{1,5})?(?: [0-9]{1,5},[0-9]{1,5}(?:,[0-9]{1,5})?)*")
_FAST_OVER_GRID = re.compile(r"(?<![0-9])(?:6553[6-9]|655[4-9][0-9]|65[6-9][0-9]{2}|6[6-9][0-9]{3}|[7-9][0-9]{4})(?![0-9])")


def _is_fast_stroke(text) -> bool:
    return isinstance(text, str) and _FAST_STROKE.fullmatch(text) is not None and _FAST_OVER_GRID.search(text) is None


def parse_stroke(text: str) -> list:
    """획 글자 → 점 목록(점마다 (x, y) 또는 (x, y, p)). 어긋나면 ValueError."""
    if isinstance(text, str):
        recent = _RECENT.get(text)  # 방금 옮기기·크기 바꾸기가 만든 획 — 이미 아는 점 (끄는 동안 층이 다시 풀지 않게)
        if recent is not None:
            return list(recent)
    if _is_fast_stroke(text):
        return [tuple(map(int, token.split(","))) for token in text.split(" ")]
    return _parse_stroke_slow(text)


def _parse_stroke_slow(text: str) -> list:
    if not isinstance(text, str):
        raise ValueError(f"펜슬 획은 글자여야 합니다: {text!r}")
    tokens = text.split(" ")
    points = []
    for token in tokens:
        parts = token.split(",")
        if len(parts) not in (2, 3):
            raise ValueError(f"펜슬 획의 점이 'x,y' 또는 'x,y,p' 모양이 아닙니다: {token!r} (획 {text!r})")
        points.append(tuple(_parse_value(part) for part in parts))
    return points


def encode_stroke(points: Sequence[Sequence[int]]) -> str:
    """점 목록 → 획 글자. 빈 목록·범위 밖·값 개수 오류는 ValueError."""
    if len(points) == 0:
        raise ValueError("펜슬 획에 점이 하나도 없습니다")
    tokens = []
    for point in points:
        if len(point) not in (2, 3):
            raise ValueError(f"펜슬 획의 점은 값이 2개 또는 3개여야 합니다: {tuple(point)!r}")
        for value in point:
            if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= GRID:
                raise ValueError(f"펜슬 획의 값이 0~{GRID}의 정수가 아닙니다: {value!r}")
        tokens.append(",".join(str(value) for value in point))
    return " ".join(tokens)


def check_strokes(strokes: object) -> None:
    """획 글자의 목록인지 확인 (빈 목록은 통과). 아니면 ValueError."""
    if not isinstance(strokes, list):
        raise ValueError(f"펜슬 strokes는 글자 목록이어야 합니다: {strokes!r}")
    for stroke in strokes:
        if not _is_fast_stroke(stroke):
            _parse_stroke_slow(stroke)


def to_grid(norm_x: float, norm_y: float) -> tuple:
    """정규 좌표 → 격자 정수 (0~1로 자른 뒤 반올림)."""
    return (round(min(1.0, max(0.0, norm_x)) * GRID), round(min(1.0, max(0.0, norm_y)) * GRID))


def grid_to_pixels(points: Sequence[Sequence[int]], width: int, height: int) -> list:
    """격자 점 → 연속 픽셀 좌표 (픽셀 0의 왼쪽 위 모서리가 0). 셋째 값은 버림."""
    return [(p[0] / GRID * width, p[1] / GRID * height) for p in points]


def smooth_points(points_px: Sequence[tuple], tolerance_px: float = FLATTEN_TOLERANCE_PX) -> list:
    """중점 2차 곡선으로 부드럽게 펴고 편평도 tolerance_px 안의 꺾은선으로 돌려줌. 끝점은 그대로, 점 2개 이하는 그대로."""
    pts = [(float(x), float(y)) for x, y in points_px]
    n = len(pts)
    if n <= 2:
        return pts
    out = [pts[0]]
    start = pts[0]
    for i in range(1, n - 1):
        control = pts[i]
        end = ((pts[i][0] + pts[i + 1][0]) / 2, (pts[i][1] + pts[i + 1][1]) / 2)
        chord_mid = ((start[0] + end[0]) / 2, (start[1] + end[1]) / 2)
        d = math.hypot(control[0] - chord_mid[0], control[1] - chord_mid[1])
        steps = max(1, math.ceil(math.sqrt(d / tolerance_px)))
        for k in range(1, steps + 1):
            t = k / steps
            a = (1 - t) * (1 - t)
            b = 2 * (1 - t) * t
            c = t * t
            out.append((a * start[0] + b * control[0] + c * end[0], a * start[1] + b * control[1] + c * end[1]))
        start = end
    out.append(pts[-1])
    return out


def _rdp_window(pts, lo, hi, tolerance_sq, keep) -> None:
    """한 창 [lo, hi] 안의 Ramer–Douglas–Peucker (스택 사용) — 남길 점은 keep에 표시.

    거리는 제곱으로 견주고, 선분까지의 거리(끝을 벗어나면 끝점까지)를 풀어 계산한다.
    """
    stack = [(lo, hi)]
    while stack:
        lo_i, hi_i = stack.pop()
        ax, ay = pts[lo_i]
        bx, by = pts[hi_i]
        dx = bx - ax
        dy = by - ay
        length2 = dx * dx + dy * dy
        far_index, far_dist2 = -1, tolerance_sq
        for i in range(lo_i + 1, hi_i):
            px, py = pts[i]
            ex = px - ax
            ey = py - ay
            if length2 == 0:
                d2 = ex * ex + ey * ey
            else:
                t = (ex * dx + ey * dy) / length2
                if t <= 0.0:
                    d2 = ex * ex + ey * ey
                elif t >= 1.0:
                    fx = px - bx
                    fy = py - by
                    d2 = fx * fx + fy * fy
                else:
                    fx = ex - t * dx
                    fy = ey - t * dy
                    d2 = fx * fx + fy * fy
            if d2 > far_dist2:
                far_index, far_dist2 = i, d2
        if far_index >= 0:
            keep[far_index] = True
            stack.append((lo_i, far_index))
            stack.append((far_index, hi_i))


def simplify(points_px: Sequence[tuple], tolerance_px: float = SIMPLIFY_TOLERANCE_PX) -> list:
    """창(SIMPLIFY_WINDOW)마다 따로 Ramer–Douglas–Peucker — 창 경계점과 끝점은 늘 남긴다.

    버린 점은 그 창에서 그 점을 대신하는 선분에서 tolerance_px 안이다.
    """
    pts = list(points_px)
    n = len(pts)
    if n <= 2:
        return pts
    keep = [False] * n
    tolerance_sq = tolerance_px * tolerance_px
    lo = 0
    while lo < n - 1:
        hi = min(lo + SIMPLIFY_WINDOW, n - 1)
        keep[lo] = keep[hi] = True
        _rdp_window(pts, lo, hi, tolerance_sq, keep)
        lo = hi
    return [p for p, k in zip(pts, keep) if k]


def finish_stroke(norm_points: Sequence[tuple], width: int, height: int) -> str:
    """끌어 모은 정규 점 → 부드럽게 펴고 단순화해 격자로 줄인 저장 글자."""
    if len(norm_points) == 0:
        raise ValueError("펜슬 획에 점이 하나도 없습니다")
    px = [(x * width, y * height) for x, y in norm_points]
    px = simplify(smooth_points(px))
    grid = []
    for x, y in px:
        point = to_grid(x / width, y / height)
        if not grid or grid[-1] != point:
            grid.append(point)
    return encode_stroke(grid)


def strokes_bounds(strokes: Sequence[str]) -> Optional[tuple]:
    """모든 획 점의 정규 (left, top, right, bottom). 점이 없으면 None."""
    xs, ys = [], []
    for stroke in strokes:
        for point in parse_stroke(stroke):
            xs.append(point[0])
            ys.append(point[1])
    if not xs:
        return None
    return (min(xs) / GRID, min(ys) / GRID, max(xs) / GRID, max(ys) / GRID)


def apply_bounds(item: dict) -> None:
    """item["strokes"]로 norm_x1..norm_y2를 제자리에서 고침 (점이 없으면 그대로)."""
    bounds = strokes_bounds(item["strokes"])
    if bounds is None:
        return
    item["norm_x1"], item["norm_y1"], item["norm_x2"], item["norm_y2"] = bounds


def extend_bounds(item: dict, stroke: str) -> None:
    """획 하나(stroke)가 item["strokes"]에 이미 붙은 *뒤에* 불러, 그 획만 풀어 경계를 넓힘 (apply_bounds와 같은 값).

    붙인 뒤에 불러야 한다 — 경계가 아직 없거나 획이 하나뿐이면(낡은 값이 남았을 수 있음) 전체를 다시 계산하기 때문.
    """
    keys = ("norm_x1", "norm_y1", "norm_x2", "norm_y2")
    if len(item["strokes"]) <= 1 or not all(isinstance(item.get(k), (int, float)) for k in keys):
        apply_bounds(item)
        return
    points = parse_stroke(stroke)
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    item["norm_x1"] = min(item["norm_x1"], min(xs) / GRID)
    item["norm_y1"] = min(item["norm_y1"], min(ys) / GRID)
    item["norm_x2"] = max(item["norm_x2"], max(xs) / GRID)
    item["norm_y2"] = max(item["norm_y2"], max(ys) / GRID)


# 펜슬 메모 옮기기·크기 바꾸기(2026-12-15) — 끄는 동안 움직임마다 누를 때의 원본 획에서 다시 계산하므로 같은 원본을 거듭 풂.
# 원본 풀기는 한 칸짜리 기억(_SOURCE_MEMO — 같은 글자 튜플이면 다시 풀지 않음), 막 만든 획의 점은 _RECENT에 두어 바로 뒤
# 층(annotation_overlay)의 parse_stroke가 다시 풀지 않게 함 — 둘 다 마지막 한 번 분만 쥠(메모리 한도 = 한 메모).
_SOURCE_MEMO = None  # (획 글자 튜플, 풀어 둔 점 목록들, 격자 경계)
_RECENT = {}  # 마지막 옮기기·크기 바꾸기가 만든 획 글자 → 점 튜플


def _parsed_with_grid_bounds(strokes: Sequence[str]):
    """획들을 풀어 (점 목록들, (min x, min y, max x, max y) 격자 정수) — 바로 앞과 같은 획이면 다시 풀지 않음. 점이 없으면 ValueError.
    돌려준 점 목록은 고치지 말 것(기억과 함께 씀)."""
    global _SOURCE_MEMO
    key = tuple(strokes)
    memo = _SOURCE_MEMO
    if memo is not None and memo[0] == key:
        return memo[1], memo[2]
    parsed = [parse_stroke(stroke) for stroke in key]
    xs = [p[0] for points in parsed for p in points]
    ys = [p[1] for points in parsed for p in points]
    if not xs:
        raise ValueError("펜슬 획에 점이 하나도 없습니다")
    bounds = (min(xs), min(ys), max(xs), max(ys))
    _SOURCE_MEMO = (key, parsed, bounds)
    return parsed, bounds


def _encode_new(parsed, x_axis, y_axis) -> list:
    """점마다 축 사상을 거친 새 획 글자 목록 — encode_stroke와 같은 글자, 셋째 값 그대로. 축 사상은 (lo, base, scale, clamp):
    새 값 = round(base + (값 − lo) × scale)(clamp면 [0, GRID]로 자름), None이면 그 축은 그대로. 만든 글자의 점은 _RECENT에 둠
    (바로 뒤의 parse_stroke가 다시 풀지 않게)."""
    global _RECENT

    def mapper(axis):
        if axis is None:
            return None
        lo, base, scale, clamp = axis
        if lo == 0 and scale == 1 and isinstance(base, int) and not clamp:  # 정수 이동(옮기기) — 덧셈만
            return lambda values: [v + base for v in values]
        if clamp:
            return lambda values: [max(0, min(GRID, round(base + (v - lo) * scale))) for v in values]
        return lambda values: [round(base + (v - lo) * scale) for v in values]

    map_x, map_y = mapper(x_axis), mapper(y_axis)
    recent = {}
    out = []
    for points in parsed:
        xs = [p[0] for p in points]
        ys = [p[1] for p in points]
        if map_x is not None:
            xs = map_x(xs)
        if map_y is not None:
            ys = map_y(ys)
        new_points = tuple((x, y) + tuple(p[2:]) if len(p) > 2 else (x, y) for x, y, p in zip(xs, ys, points))
        text = " ".join(f"{p[0]},{p[1]}" if len(p) == 2 else f"{p[0]},{p[1]},{p[2]}" for p in new_points)
        recent[text] = new_points
        out.append(text)
    _RECENT = recent
    return out


def _move(strokes, delta_x, delta_y):
    """(옮긴 획 글자 목록, 격자 경계) — move_strokes의 규칙."""
    parsed, (min_x, min_y, max_x, max_y) = _parsed_with_grid_bounds(strokes)
    dx = max(-min_x, min(GRID - max_x, round(delta_x * GRID)))
    dy = max(-min_y, min(GRID - max_y, round(delta_y * GRID)))
    # 정수 이동이라 자를 일이 없음(이동량을 이미 잘랐음) — round(값 + dx)는 정확한 정수
    moved = _encode_new(parsed, (0, dx, 1, False), (0, dy, 1, False))
    return moved, (min_x + dx, min_y + dy, max_x + dx, max_y + dy)


def _resize(strokes, new_bounds):
    """(크기를 바꾼 획 글자 목록, 격자 경계) — resize_strokes의 규칙. 축마다 단조 증가 사상이라 경계는 옛 경계를 사상한 값과 같음."""
    left, top, right, bottom = new_bounds
    if left > right or top > bottom:
        raise ValueError(f"펜슬 크기 바꾸기의 새 상자가 뒤집혔습니다: {tuple(new_bounds)!r}")
    parsed, (min_x, min_y, max_x, max_y) = _parsed_with_grid_bounds(strokes)

    def axis(lo, hi, new_lo, new_hi):
        if hi == lo:  # 한 축 길이 0 — 비례 없이 그대로 (0으로 나누지 않음)
            return None
        # 새 상자가 [0, 1] 안이면 사상한 값도 [0, GRID] 안(반올림 오차는 끝에서 GRID·0으로 떨어짐) — 그때는 자르지 않아 빠름
        return lo, new_lo * GRID, (new_hi - new_lo) * GRID / (hi - lo), not (0.0 <= new_lo and new_hi <= 1.0)

    x_axis = axis(min_x, max_x, left, right)
    y_axis = axis(min_y, max_y, top, bottom)
    resized = _encode_new(parsed, x_axis, y_axis)

    def edge(value, axis_):
        if axis_ is None:
            return value
        lo, base, scale, _clamp = axis_
        return max(0, min(GRID, round(base + (value - lo) * scale)))

    return resized, (edge(min_x, x_axis), edge(min_y, y_axis), edge(max_x, x_axis), edge(max_y, y_axis))


def note_bounds(strokes: Sequence[str]) -> tuple:
    """strokes_bounds와 같은 값(정규 left, top, right, bottom) — 바로 앞 옮기기·크기 바꾸기와 같은 획이면 다시 풀지 않음(끄는 동안 움직임마다).
    점이 없으면 ValueError."""
    _parsed, (min_x, min_y, max_x, max_y) = _parsed_with_grid_bounds(strokes)
    return (min_x / GRID, min_y / GRID, max_x / GRID, max_y / GRID)


def move_strokes(strokes: Sequence[str], delta_x: float, delta_y: float) -> list:
    """모든 획의 모든 점을 같은 만큼 옮긴 새 획 글자 목록 (정규 이동량 → 격자 정수로 반올림). 셋째 값은 그대로.

    경계 상자가 [0, 1] 밖으로 나가지 않게 점마다가 아니라 **이동량**을 자름 — 모양(점 사이의 차)이 그대로.
    """
    return _move(strokes, delta_x, delta_y)[0]


def resize_strokes(strokes: Sequence[str], new_bounds: Sequence[float]) -> list:
    """경계 상자가 new_bounds(정규 left, top, right, bottom)가 되도록 모든 점을 축마다 비례로 옮긴 새 획 글자 목록.

    원래 상자의 한 축 길이가 0(격자 한 칸 미만)이면 그 축은 비례 없이 그대로(0으로 나누지 않음). 셋째 값은 그대로, 결과는 격자 안으로
    반올림·자름. 뒤집힌 상자(left > right 또는 top > bottom)는 부른 쪽 버그 — ValueError.
    """
    return _resize(strokes, new_bounds)[0]


def _with_strokes(item: dict, strokes: list, grid_bounds) -> dict:
    updated = dict(item)
    updated["strokes"] = strokes
    left, top, right, bottom = grid_bounds
    updated["norm_x1"], updated["norm_y1"] = left / GRID, top / GRID
    updated["norm_x2"], updated["norm_y2"] = right / GRID, bottom / GRID
    return updated


def move_note(item: dict, delta_x: float, delta_y: float) -> dict:
    """펜슬 항목을 옮긴 새 항목 (move_strokes + 경계 상자 — apply_bounds와 같은 값). 받은 항목은 고치지 않음."""
    return _with_strokes(item, *_move(item["strokes"], delta_x, delta_y))


def resize_note(item: dict, new_bounds: Sequence[float]) -> dict:
    """펜슬 항목의 크기를 바꾼 새 항목 (resize_strokes + 경계 상자 — apply_bounds와 같은 값). 받은 항목은 고치지 않음."""
    return _with_strokes(item, *_resize(item["strokes"], new_bounds))


def new_pencil_item(stroke: str, color: str, stroke_width: int, annotation_id: str) -> dict:
    """획 하나를 든 새 펜슬 주석 항목."""
    item = {
        "type": PENCIL_TYPE,
        "id": annotation_id,
        "color": color,
        "stroke_width": stroke_width,
        "strokes": [stroke],
        "norm_x1": 0.0,
        "norm_y1": 0.0,
        "norm_x2": 0.0,
        "norm_y2": 0.0,
    }
    apply_bounds(item)
    return item
