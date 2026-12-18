"""스크린샷 JPG 바이트 — Qt 그림 → Pillow JPEG (품질 95, 색 샘플링 4:4:4, 색공간 ICC 그대로)."""
import io

import numpy as np
import pytest
from PIL import Image, JpegImagePlugin
from PyQt5.QtGui import QColorSpace, QImage

from tests.shot_slot_errors import slot_errors  # noqa: F401 (autouse 픽스처 — Qt 슬롯에서 빠져나간 예외를 실패로)
from yesoncheck import screenshot_encode


def rgb_array(width=64, height=48):
    """결정적인 합성 그림 — 가로·세로로 완만히 변하는 색."""
    ys, xs = np.mgrid[0:height, 0:width]
    return np.stack([(xs * 4) % 256, (ys * 5) % 256, ((xs + ys) * 3) % 256], axis=2).astype(np.uint8)


def qimage_from(array, fmt=QImage.Format_RGB888):
    height, width = array.shape[:2]
    image = QImage(width, height, fmt)
    for y in range(height):
        for x in range(width):
            r, g, b = (int(v) for v in array[y, x])
            image.setPixel(x, y, 0xFF000000 | (r << 16) | (g << 8) | b)
    return image


def decode(data):
    return Image.open(io.BytesIO(data))


def test_output_is_a_444_jpeg_of_the_same_size():
    data = screenshot_encode.jpeg_bytes(qimage_from(rgb_array()))
    im = decode(data)
    assert im.format == "JPEG" and im.size == (64, 48)
    assert JpegImagePlugin.get_sampling(im) == 0


def test_quantization_tables_are_quality_95():
    array = rgb_array()
    im = decode(screenshot_encode.jpeg_bytes(qimage_from(array)))
    reference = io.BytesIO()
    Image.fromarray(array, "RGB").save(reference, "JPEG", quality=95, subsampling=0)
    assert im.quantization == decode(reference.getvalue()).quantization


def test_thin_red_line_does_not_bleed():
    array = np.full((60, 80, 3), 40, np.uint8)
    array[28:32, :] = (230, 20, 20)
    out = np.asarray(decode(screenshot_encode.jpeg_bytes(qimage_from(array))).convert("RGB")).astype(int)
    assert np.abs(out - array.astype(int)).max() <= 40


def test_color_space_icc_is_embedded():
    image = qimage_from(rgb_array())
    image.setColorSpace(QColorSpace(QColorSpace.DisplayP3))
    assert image.colorSpace().isValid()
    im = decode(screenshot_encode.jpeg_bytes(image))
    assert im.info["icc_profile"] == bytes(image.colorSpace().iccProfile())


def test_no_color_space_means_no_icc():
    image = qimage_from(rgb_array())
    assert not image.colorSpace().isValid()
    assert "icc_profile" not in decode(screenshot_encode.jpeg_bytes(image)).info


def test_opaque_argb_gives_the_same_pixels_as_rgb():
    array = rgb_array()
    rgb = np.asarray(decode(screenshot_encode.jpeg_bytes(qimage_from(array))).convert("RGB"))
    argb = np.asarray(decode(screenshot_encode.jpeg_bytes(
        qimage_from(array, QImage.Format_ARGB32_Premultiplied))).convert("RGB"))
    assert np.array_equal(rgb, argb)


def test_empty_image_is_a_value_error():
    with pytest.raises(ValueError):
        screenshot_encode.jpeg_bytes(QImage())


def test_row_padding_is_respected():
    array = rgb_array(1001, 8)               # RGB888 한 줄 3003바이트 — 4의 배수가 아니라 줄 끝에 채움이 붙음
    image = qimage_from(array)
    assert image.bytesPerLine() != 1001 * 3
    out = np.asarray(decode(screenshot_encode.jpeg_bytes(image)).convert("RGB")).astype(int)
    assert out.shape == array.shape and np.abs(out - array.astype(int)).max() <= 40   # 줄이 어긋나면 수백
