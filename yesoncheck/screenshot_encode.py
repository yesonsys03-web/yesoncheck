"""스크린샷 파일 만들기 — Qt 그림을 JPG 바이트로 (Pillow, 품질 95, 색 샘플링 4:4:4).

Qt 5.15의 JPEG 작성기는 품질과 상관없이 색을 4:2:0으로 줄여 얇은 빨간 표시의 가장자리가 번진다(가장 큰 화소 차이 104 대 24).
그래서 Pillow로 `subsampling=0`(4:4:4)을 쓴다. 그림에 유효한 색공간(QColorSpace)이 있으면 그 ICC를 JPG에 넣는다(Qt의 PNG 작성기가
iCCP로 넣는 것과 같게). 알파는 버린다(찍은 그림은 불투명). Pillow 예외는 삼키지 않고 그대로 올린다.
"""

import io

from PIL import Image
from PyQt5.QtGui import QImage

from yesoncheck import screenshot_files

JPEG_QUALITY = 95
EXTENSION = screenshot_files.EXTENSION      # 파일 이름의 확장자와 한 곳 (screenshot_files — Qt 없는 쪽이 쥠)


def jpeg_bytes(image: QImage) -> bytes:
    """image를 JPG 바이트로. 빈 그림이면 ValueError."""
    if image.isNull() or image.width() <= 0 or image.height() <= 0:
        raise ValueError("빈 그림은 JPG로 만들 수 없습니다")
    rgb = image.convertToFormat(QImage.Format_RGB888)
    width, height, stride = rgb.width(), rgb.height(), rgb.bytesPerLine()
    pixels = rgb.constBits()
    pixels.setsize(stride * height)              # 줄 끝 채움(bytesPerLine)까지 포함한 전체 바이트
    pil = Image.frombuffer("RGB", (width, height), bytes(pixels), "raw", "RGB", stride, 1)
    options = {"quality": JPEG_QUALITY, "subsampling": 0}
    color_space = image.colorSpace()
    if color_space.isValid():
        options["icc_profile"] = bytes(color_space.iccProfile())
    out = io.BytesIO()
    pil.save(out, "JPEG", **options)
    return out.getvalue()
