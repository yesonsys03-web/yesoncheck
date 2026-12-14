"""펜슬 획의 순수 규칙 — 글자 ↔ 점, 곡선 펴기·단순화, 경계 상자 (Qt·cv2 없음)."""

import math
import random
import subprocess
import sys

import pytest

from yesoncheck import pencil_strokes as ps


def _dist_to_segment(p, a, b):
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    length2 = dx * dx + dy * dy
    if length2 == 0:
        return math.hypot(p[0] - ax, p[1] - ay)
    t = max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / length2))
    return math.hypot(p[0] - (ax + t * dx), p[1] - (ay + t * dy))


def _dist_to_polyline(p, poly):
    if len(poly) == 1:
        return math.hypot(p[0] - poly[0][0], p[1] - poly[0][1])
    return min(_dist_to_segment(p, poly[i], poly[i + 1]) for i in range(len(poly) - 1))


def test_parse_two_and_three_values():
    assert ps.parse_stroke("0,0 65535,12") == [(0, 0), (65535, 12)]
    assert ps.parse_stroke("1,2,300 3,4") == [(1, 2, 300), (3, 4)]


@pytest.mark.parametrize("bad", ["", "1", "1,2,3,4", "1,x", "-1,2", "65536,0", "+1,2", "1_0,2", "1.5,2", "1,2,", "1,2\n", "\uff11,2", "\u0663,4", " 1,2", "1,2 ", "1,2  3,4"])
def test_parse_rejects(bad):
    with pytest.raises(ValueError):
        ps.parse_stroke(bad)


def test_encode_roundtrip_and_rejects():
    assert ps.encode_stroke([(1, 2), (3, 4, 5)]) == "1,2 3,4,5"
    assert ps.parse_stroke(ps.encode_stroke([(7, 8)])) == [(7, 8)]
    for bad in ([], [(70000, 0)], [(1,)], [(1, 2, 3, 4)]):
        with pytest.raises(ValueError):
            ps.encode_stroke(bad)


def test_check_strokes():
    ps.check_strokes([])
    ps.check_strokes(["1,2"])
    for bad in (None, "1,2", [1], ["1,2", ""], ["1,2,3,4"]):
        with pytest.raises(ValueError):
            ps.check_strokes(bad)


def test_to_grid_clamps_and_rounds():
    assert ps.to_grid(-0.2, 1.7) == (0, 65535)
    assert ps.to_grid(0.5, 0.25) == (round(0.5 * 65535), round(0.25 * 65535))


def test_grid_to_pixels_drops_third_value():
    assert ps.grid_to_pixels([(65535, 0, 99)], 3840, 2160) == [(3840.0, 0.0)]


def test_smooth_stays_near_input_and_keeps_ends():
    pts = [(0, 0), (10, 0), (10, 10), (20, 10)]
    out = ps.smooth_points(pts)
    assert out[0] == pts[0] and out[-1] == pts[-1]
    assert len(out) > len(pts)
    assert all(_dist_to_polyline(p, pts) <= 5 for p in out)


def test_simplify_line_and_tolerance():
    line = [(float(i), 0.0) for i in range(100)]
    # 창 경계점(0, 32, 64, 96)과 끝점만 남는다
    assert ps.simplify(line) == [line[0], line[32], line[64], line[96], line[-1]]
    zig = [(0, 0), (1, 0.3), (2, 0), (3, 2.0), (4, 0)]
    assert (3, 2.0) in ps.simplify(zig)


def test_finish_stroke_within_half_pixel():
    """저장 꺾은선은 부드럽게 편 곡선에서 0.5px 안 (4K 원본 기준) — 원 한 바퀴를 손으로 그린 듯한 점."""
    norm = [(0.5 + 0.1 * math.cos(t / 10), 0.5 + 0.1 * math.sin(t / 10)) for t in range(63)]
    text = ps.finish_stroke(norm, 3840, 2160)
    stored = ps.grid_to_pixels(ps.parse_stroke(text), 3840, 2160)
    curve = ps.smooth_points([(x * 3840, y * 2160) for x, y in norm])
    assert max(_dist_to_polyline(p, stored) for p in curve) <= 0.5
    assert len(stored) < len(curve)


def test_single_point_stroke():
    assert len(ps.parse_stroke(ps.finish_stroke([(0.25, 0.75)], 1920, 1080))) == 1


def test_bounds_and_new_item():
    item = ps.new_pencil_item("0,65535 65535,0", "#ff3333", 3, "abc")
    assert item["type"] == "pencil" and item["strokes"] == ["0,65535 65535,0"] and item["id"] == "abc"
    assert (item["norm_x1"], item["norm_y1"], item["norm_x2"], item["norm_y2"]) == (0.0, 0.0, 1.0, 1.0)
    assert ps.strokes_bounds([]) is None


def test_apply_bounds_leaves_item_without_points():
    item = {"strokes": [], "norm_x1": 0.1}
    ps.apply_bounds(item)
    assert item == {"strokes": [], "norm_x1": 0.1}


def test_module_imports_no_qt_or_cv2():
    code = (
        "import sys; import yesoncheck.pencil_strokes; "
        "bad = [m for m in ('PyQt5', 'cv2', 'numpy') if m in sys.modules]; "
        "sys.exit(1 if bad else 0)"
    )
    assert subprocess.run([sys.executable, "-c", code]).returncode == 0


def test_simplify_scans_at_most_one_window_at_a_time(monkeypatch):
    rng = random.Random(11)
    pts = [(float(i), rng.uniform(-3, 3)) for i in range(1000)]
    calls = []
    original = ps._rdp_window

    def recording(pts_, lo, hi, tolerance_sq, keep):
        calls.append((lo, hi))
        return original(pts_, lo, hi, tolerance_sq, keep)

    monkeypatch.setattr(ps, "_rdp_window", recording)
    out = ps.simplify(pts)
    assert calls
    assert all(hi - lo <= ps.SIMPLIFY_WINDOW for lo, hi in calls)
    calls.sort()
    assert calls[0][0] == 0 and calls[-1][1] == len(pts) - 1
    assert all(calls[i][1] == calls[i + 1][0] for i in range(len(calls) - 1))
    assert out[0] == pts[0] and out[-1] == pts[-1]


def _is_subsequence(sub, full):
    it = iter(full)
    return all(any(s == f for f in it) for s in sub)


def _noisy_curve():
    rng = random.Random(5)
    return [(i * 0.5, 20 * math.sin(i / 40) + rng.uniform(-0.6, 0.6)) for i in range(1000)]


def _zigzag():
    tol = ps.SIMPLIFY_TOLERANCE_PX
    return [(float(i), (10 * tol if i % 2 else 0.0)) for i in range(300)]


@pytest.mark.parametrize("make", [_noisy_curve, lambda: [(float(i), 2.0 * i) for i in range(500)], _zigzag])
def test_simplify_keeps_every_dropped_point_within_tolerance(make):
    pts = make()
    out = ps.simplify(pts)
    assert out[0] == pts[0] and out[-1] == pts[-1]
    assert _is_subsequence(out, pts)
    assert all(_dist_to_polyline(p, out) <= ps.SIMPLIFY_TOLERANCE_PX + 1e-9 for p in pts)


def test_simplify_straight_line_keeps_only_window_boundaries():
    line = [(float(i), 2.0 * i) for i in range(500)]
    out = ps.simplify(line)
    assert len(out) <= math.ceil(499 / ps.SIMPLIFY_WINDOW) + 1


def test_simplify_zigzag_keeps_every_extreme_point():
    pts = _zigzag()
    out = ps.simplify(pts)
    assert all(p in out for p in pts)


def _rand_stroke(rng, kind):
    if kind == "single":
        return f"{rng.randint(0, 65535)},{rng.randint(0, 65535)}"
    if kind == "pressure":
        return " ".join(f"{rng.randint(0, 65535)},{rng.randint(0, 65535)},{rng.randint(0, 65535)}" for _ in range(4))
    if kind == "inside":
        return " ".join(f"{rng.randint(30000, 35000)},{rng.randint(30000, 35000)}" for _ in range(5))
    lo, hi = {"left": (0, 100), "right": (65400, 65535), "top": (0, 100), "bottom": (65400, 65535)}[kind]
    pts = []
    for _ in range(5):
        a = rng.randint(lo, hi) if kind in ("left", "right") else rng.randint(0, 65535)
        b = rng.randint(lo, hi) if kind in ("top", "bottom") else rng.randint(0, 65535)
        pts.append(f"{a},{b}")
    return " ".join(pts)


def test_extend_bounds_equals_full_recompute():
    rng = random.Random(11)
    item = ps.new_pencil_item("30000,30000 33000,33000", "#ff3333", 3, "p")
    kinds = ["inside", "left", "right", "top", "bottom", "single", "pressure"]
    for n in range(60):
        stroke = _rand_stroke(rng, kinds[n % len(kinds)])
        item["strokes"].append(stroke)
        ps.extend_bounds(item, stroke)
        expected = {"strokes": list(item["strokes"])}
        ps.apply_bounds(expected)
        for key in ("norm_x1", "norm_y1", "norm_x2", "norm_y2"):
            assert item[key] == expected[key]


def test_extend_bounds_on_item_without_bounds_recomputes():
    item = {"type": "pencil", "id": "p", "strokes": []}
    item["strokes"].append("100,200 300,400")
    ps.extend_bounds(item, "100,200 300,400")
    expected = {"strokes": list(item["strokes"])}
    ps.apply_bounds(expected)
    assert (item["norm_x1"], item["norm_y1"], item["norm_x2"], item["norm_y2"]) == (
        expected["norm_x1"], expected["norm_y1"], expected["norm_x2"], expected["norm_y2"])
    # 획이 하나뿐이면 낡은 경계 값이 남아 있어도 전체를 다시 계산
    stale = {"strokes": ["10,10"], "norm_x1": 0.0, "norm_y1": 0.0, "norm_x2": 1.0, "norm_y2": 1.0}
    ps.extend_bounds(stale, "10,10")
    assert stale["norm_x2"] == 10 / ps.GRID
