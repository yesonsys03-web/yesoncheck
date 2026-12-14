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


# ---------------------------------------------------------------- 옮기기·크기 바꾸기 (펜슬 메모 편집 — 2026-12-15)


def _points(strokes):
    return [ps.parse_stroke(s) for s in strokes]


def test_move_strokes_shifts_every_point_by_the_same_amount():
    strokes = ["1000,2000 3000,4000", "5000,6000,321", "7000,8000 9000,10000,77 11000,12000"]
    moved = ps.move_strokes(strokes, 0.1, -0.02)
    dx, dy = round(0.1 * ps.GRID), round(-0.02 * ps.GRID)
    assert _points(moved) == [[tuple([p[0] + dx, p[1] + dy] + list(p[2:])) for p in pts] for pts in _points(strokes)]
    ps.check_strokes(moved)
    assert strokes == ["1000,2000 3000,4000", "5000,6000,321", "7000,8000 9000,10000,77 11000,12000"]  # 원본 그대로


def test_move_strokes_clamps_the_shift_not_each_point():
    strokes = ["60000,100 64000,5000", "62000,3000"]
    moved = ps.move_strokes(strokes, 0.5, -0.5)
    before, after = _points(strokes), _points(moved)
    # 오른쪽 끝(64000)이 65535에, 위 끝(100)이 0에 닿을 만큼만 — 점 사이의 차는 그대로
    assert max(p[0] for pts in after for p in pts) == ps.GRID
    assert min(p[1] for pts in after for p in pts) == 0
    shift = (after[0][0][0] - before[0][0][0], after[0][0][1] - before[0][0][1])
    assert shift == (ps.GRID - 64000, -100)
    assert all(a[0] - b[0] == shift[0] and a[1] - b[1] == shift[1] for pa, pb in zip(after, before) for a, b in zip(pa, pb))


def test_move_strokes_single_point_stroke():
    assert ps.move_strokes(["100,200,9"], 0.0, 0.01) == [f"100,{200 + round(0.01 * ps.GRID)},9"]


def test_resize_strokes_maps_box_to_box_proportionally():
    strokes = ["10000,20000 30000,40000", "20000,30000,55"]
    new = (0.1, 0.2, 0.9, 0.5)
    resized = ps.resize_strokes(strokes, new)
    ps.check_strokes(resized)
    pts = _points(resized)
    assert pts[0][0][:2] == (round(0.1 * ps.GRID), round(0.2 * ps.GRID))
    assert pts[0][1][:2] == (round(0.9 * ps.GRID), round(0.5 * ps.GRID))
    # 가운데 점은 가운데로, 셋째 값은 그대로
    mid = ((0.1 + 0.9) / 2 * ps.GRID, (0.2 + 0.5) / 2 * ps.GRID)
    assert abs(pts[1][0][0] - mid[0]) <= 1 and abs(pts[1][0][1] - mid[1]) <= 1
    assert pts[1][0][2] == 55
    left, top, right, bottom = ps.strokes_bounds(resized)
    assert (left, top, right, bottom) == pytest.approx(new, abs=1 / ps.GRID)


def test_resize_strokes_keeps_a_zero_length_axis():
    strokes = ["10000,30000 50000,30000", "20000,30000"]  # 높이 0 (가로선)
    resized = ps.resize_strokes(strokes, (0.0, 0.7, 0.5, 0.9))
    assert all(p[1] == 30000 for pts in _points(resized) for p in pts)
    assert ps.strokes_bounds(resized)[0] == 0.0 and ps.strokes_bounds(resized)[2] == pytest.approx(0.5, abs=1 / ps.GRID)


def test_resize_strokes_single_point_note_stays_put():
    assert ps.resize_strokes(["1234,5678,9"], (0.0, 0.0, 1.0, 1.0)) == ["1234,5678,9"]


def test_resize_strokes_stays_on_the_grid():
    strokes = ["0,0 65535,65535", "30000,40000"]
    resized = ps.resize_strokes(strokes, (0.0, 0.0, 1.0, 1.0))
    ps.check_strokes(resized)
    assert ps.strokes_bounds(resized) == (0.0, 0.0, 1.0, 1.0)
    with pytest.raises(ValueError):
        ps.resize_strokes(strokes, (0.2, 0.0, 0.1, 1.0))  # 뒤집힌 상자는 부른 쪽 버그


def test_move_and_resize_note_bounds_match_the_strokes():
    """move_note·resize_note가 셈한 경계 = 획에서 다시 구한 경계(apply_bounds), 받은 항목은 그대로; 방금 만든 획의 점(기억)은 다시 푼 것과 같음."""
    rng = random.Random(4)
    strokes = [" ".join(f"{rng.randint(1000, 60000)},{rng.randint(1000, 60000)}" + (",7" if i % 3 == 0 else "")
                        for i in range(rng.randint(1, 30))) for _ in range(25)]
    item = ps.new_pencil_item(strokes[0], "#ff3333", 3, "n")
    item["strokes"] = list(strokes)
    ps.apply_bounds(item)
    original = dict(item)
    for updated in (ps.move_note(item, 0.3, -0.2), ps.resize_note(item, (0.05, 0.3, 0.33, 0.95)),
                    ps.move_note(item, -2.0, 2.0)):
        check = dict(updated)
        ps.apply_bounds(check)
        assert [updated[k] for k in ("norm_x1", "norm_y1", "norm_x2", "norm_y2")] == \
            [check[k] for k in ("norm_x1", "norm_y1", "norm_x2", "norm_y2")]
        assert [ps.parse_stroke(s) for s in updated["strokes"]] == [ps._parse_stroke_slow(s) for s in updated["strokes"]]
        ps.check_strokes(updated["strokes"])
    assert item == original and item["strokes"] == strokes
