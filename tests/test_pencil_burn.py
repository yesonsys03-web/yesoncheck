"""펜슬 주석 굽기 — 내보내기용 (RGB uint8 프레임, 색은 RGB)."""
import numpy as np
import pytest

from yesoncheck.annotation_burn import (
    burn_annotations_on_frame,
    burned_stroke_extent,
    pencil_cv2_points,
)
from yesoncheck.pencil_strokes import new_pencil_item

W, H = 320, 180


def black(w=W, h=H):
    return np.zeros((h, w, 3), np.uint8)


def pencil(strokes, width=3, color="#ff3333"):
    item = new_pencil_item("0,0", color, width, "p1")
    item["strokes"] = list(strokes)
    return item


def burn(annotations, w=W, h=H):
    return burn_annotations_on_frame(black(w, h), annotations)


def center_grid(index, size):
    """픽셀 index의 가운데에 놓이는 격자 값."""
    return round((index + 0.5) / size * 65535)


def test_horizontal_stroke_covers_its_path():
    out = burn([pencil(["0,32768 65535,32768"], width=3)])
    row = int(round(32768 / 65535 * H - 0.5))
    assert (out[row, 10:W - 10, 0] >= 128).all()
    assert (out[: row - 4, :, :] == 0).all() and (out[row + 4:, :, :] == 0).all()


@pytest.mark.parametrize("size", [(320, 180), (1920, 1080)])
def test_width_follows_burned_stroke_extent(size):
    w_, h_ = size
    gy = center_grid(h_ // 2, h_)  # 선 가운데를 픽셀 가운데에
    for w in (1, 2, 3, 4, 5, 8):
        col = burn([pencil([f"0,{gy} 65535,{gy}"], width=w)], w_, h_)[:, w_ // 2, 0]
        assert (col >= 128).sum() == burned_stroke_extent(w)


def test_single_point_is_a_filled_dot():
    out = burn([pencil(["32768,32768"], width=3)])
    assert 9 <= (out[..., 0] >= 128).sum() <= 25 and out[H // 2, W // 2, 0] >= 128


@pytest.mark.parametrize("w", [3, 8])
def test_single_point_dot_span_equals_extent(w):
    col_i, row_i = W // 2, H // 2
    out = burn([pencil([f"{center_grid(col_i, W)},{center_grid(row_i, H)}"], width=w)])
    assert (out[row_i, :, 0] >= 128).sum() == burned_stroke_extent(w)
    assert (out[:, col_i, 0] >= 128).sum() == burned_stroke_extent(w)


def test_single_point_with_thin_pen_is_still_visible():
    out = burn([pencil(["32768,32768"], width=1)])
    assert (out[..., 0] >= 128).any()


def test_burn_ignores_third_value():
    a = burn([pencil(["0,32768 65535,32768"])])
    b = burn([pencil(["0,32768,999 65535,32768,5"])])
    assert a.any()  # 아무것도 그리지 않아도 통과하지 않게
    assert np.array_equal(a, b)


def test_empty_strokes_draw_nothing_and_input_untouched():
    frame = black()
    out = burn_annotations_on_frame(frame, [pencil([])])
    assert not out.any() and not frame.any()


def test_list_order_is_kept():
    """펜슬 뒤의 흰 사각형 테두리가 같은 자리의 펜슬 픽셀을 덮음 (목록 차례)."""
    stroke = pencil(["0,32768 65535,32768"], width=3, color="#ff0000")
    rect = {"type": "rect", "color": "#ffffff", "stroke_width": 3,
            "norm_x1": 0.25, "norm_y1": 0.25, "norm_x2": 0.75, "norm_y2": 0.75}
    after = burn([stroke, rect])
    before = burn([rect, stroke])
    x = int(0.25 * W)
    assert tuple(after[H // 2, x]) == (255, 255, 255)   # 사각형이 위
    assert tuple(before[H // 2, x]) == (255, 0, 0)      # 펜슬이 위


def test_non_pencil_burn_unchanged():
    """펜슬 없는 목록의 결과는 빈 펜슬 항목이 끼어도 같고, 입력 프레임은 바뀌지 않음.
    바이트 단위 보증은 test_annotation_overlay.py::test_burn_output_unchanged_after_refactor가 함."""
    rect = {"type": "rect", "color": "#00ff00", "stroke_width": 2,
            "norm_x1": 0.1, "norm_y1": 0.1, "norm_x2": 0.6, "norm_y2": 0.6}
    line = {"type": "line", "color": "#0000ff", "stroke_width": 3,
            "norm_x1": 0.0, "norm_y1": 0.0, "norm_x2": 1.0, "norm_y2": 1.0}
    frame = black()
    plain = burn_annotations_on_frame(frame, [rect, line])
    with_empty = burn_annotations_on_frame(frame, [rect, pencil([]), line])
    assert plain.any() and np.array_equal(plain, with_empty)
    assert not frame.any()


def test_malformed_stroke_raises():
    with pytest.raises(ValueError):
        burn([pencil(["abc"])])


def test_cv2_points_are_pixel_centre_fixed_point():
    pts = pencil_cv2_points("0,0 65535,65535", W, H)
    assert pts.dtype == np.int32 and pts.shape == (2, 2)
    assert pts[0].tolist() == [round(-0.5 * 16)] * 2
    assert pts[1].tolist() == [round((W - 0.5) * 16), round((H - 0.5) * 16)]
