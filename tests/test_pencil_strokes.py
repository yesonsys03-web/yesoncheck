"""펜슬 획의 순수 규칙 — 글자 ↔ 점, 곡선 펴기·단순화, 경계 상자 (Qt·cv2 없음)."""

import math
import random
import re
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


# --- 최적화 전 구현(기준) — 빠른 길과 같은 결과인지 견주는 데만 씀 ---
_REF_DIGITS = re.compile(r"[0-9]+")


def _ref_parse_value(text):
    if not _REF_DIGITS.fullmatch(text):
        raise ValueError(f"bad {text!r}")
    value = int(text)
    if value > 65535:
        raise ValueError(f"range {value}")
    return value


def _reference_parse_stroke(text):
    if not isinstance(text, str):
        raise ValueError("not str")
    points = []
    for token in text.split(" "):
        parts = token.split(",")
        if len(parts) not in (2, 3):
            raise ValueError("shape")
        points.append(tuple(_ref_parse_value(part) for part in parts))
    return points


def _reference_check_strokes(strokes):
    if not isinstance(strokes, list):
        raise ValueError("not list")
    for stroke in strokes:
        _reference_parse_stroke(stroke)


def _outcome(fn, arg):
    try:
        value = fn(arg)
    except Exception as exc:  # noqa: BLE001 — 예외 종류까지 견주려고
        return ("raise", type(exc))
    return ("ok", value, None if value is None else [tuple(type(v) for v in p) for p in value])


def _corpus():
    rng = random.Random(1234)
    edge = [0, 1, 7, 65534, 65535, 65536, 99999, 100000, 7, 12]
    pads = ["007", "000012", "065535", "00012", "0", "00000", "065536"]

    def value():
        r = rng.random()
        if r < 0.15:
            return str(rng.choice(edge))
        if r < 0.22:
            return rng.choice(pads)
        return str(rng.randint(0, 65535))

    def point():
        n = 3 if rng.random() < 0.3 else 2
        return ",".join(value() for _ in range(n))

    good = [" ".join(point() for _ in range(rng.randint(1, 200))) for _ in range(1500)]
    mutations = [
        lambda s: s.replace(" ", "  ", 1), lambda s: " " + s, lambda s: s + " ", lambda s: s + "\n",
        lambda s: s.replace(" ", "\t", 1), lambda s: "", lambda s: s.replace(",", "", 1),
        lambda s: s + " 1,2,3,4", lambda s: "+1" + s[1:], lambda s: "-1," + s, lambda s: "1_0," + s,
        lambda s: "1.0," + s, lambda s: "1e3," + s, lambda s: "\uff11" + s, lambda s: "\u0663" + s,
        lambda s: s + ",", lambda s: s.replace(" ", ";", 1), lambda s: s.replace(",", ", ", 1),
        lambda s: s[: len(s) // 2], lambda s: s + " 1", lambda s: s + " ,", lambda s: "999999," + s,
        lambda s: s.replace(",", ",65536,", 1), lambda s: s + " 70000,1", lambda s: s + " 1,100000",
    ]
    bad = [rng.choice(mutations)(rng.choice(good)) for _ in range(1500)]
    odd = [None, 5, b"1,2", ["1,2"], 1.5, (), "1,2", "0,0", "65535,65535", "65536,0", "1,2 3,4,5", "a,b", " ", ",", "1,", ",1"]
    return good + bad + odd


def test_parse_matches_reference_on_a_large_corpus():
    corpus = _corpus()
    assert len(corpus) >= 3000
    for text in corpus:
        assert _outcome(ps.parse_stroke, text) == _outcome(_reference_parse_stroke, text), repr(text)[:200]


def test_check_strokes_matches_reference_on_a_large_corpus():
    corpus = _corpus()
    rng = random.Random(77)
    lists = [[], [corpus[0]], [None], [5, "1,2"], "1,2", None, ()]
    for _ in range(1500):
        lists.append([rng.choice(corpus) for _ in range(rng.randint(0, 6))])
    for _ in range(600):
        lists.append([rng.choice(corpus[:1500]) for _ in range(rng.randint(1, 6))])
    for strokes in lists:
        assert _outcome(ps.check_strokes, strokes) == _outcome(_reference_check_strokes, strokes), repr(strokes)[:200]


def test_wellformed_strokes_take_the_fast_path(monkeypatch):
    rng = random.Random(9)
    strokes = [" ".join(",".join(str(rng.randint(0, 65535)) for _ in range(rng.choice((2, 3)))) for _ in range(30))
               for _ in range(49)] + ["0,0 65535,65535,65535"]

    def boom(text):
        raise AssertionError("느린 길로 갔습니다")

    original = ps._parse_stroke_slow
    monkeypatch.setattr(ps, "_parse_stroke_slow", boom)
    ps.check_strokes(strokes)
    for s in strokes:
        ps.parse_stroke(s)
    monkeypatch.setattr(ps, "_parse_stroke_slow", original)
    with pytest.raises(ValueError):
        ps.parse_stroke("1,2 65536,3")
