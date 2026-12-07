# -*- coding: utf-8 -*-
"""(Mac) 4K H.264 메모리에 올라간 구간을 보이는 얇은 줄 (CacheBar) — 메인 시간 슬라이더(positionScroll)의 위쪽 가장자리에 겹친 높이 BAR_HEIGHT
(3)px 자식 위젯. DJV의 캐시 줄처럼 채우는 동안 자라고, 일부만 올리는 방식이면 구간이 재생을 따라 움직인다(사용자 요청 2026-12-08 —
"채우는 상황을 보여줄 수 있어? 보통 DJV에서는 작은 진행바로 메모리에 채우는 게 보이는데").

알림이 아니라 가만히 있는 표시: 글·툴팁·창·소리 없음, 그림만. 무엇을 칠할지(구간·장수)는 부른 쪽(player_h264_cache의 틱 — A의 보관
ranges())이 넘기고, 이 모듈은 그리기만 한다(보관·캡처·플랫폼을 모름).

지킬 것:
- 마우스를 가로채지 않음(WA_TransparentForMouseEvents) — 클릭·끌기·호버 썸네일은 아래 슬라이더가 그대로 받음. 포커스도 받지 않음.
- 레이아웃을 바꾸지 않음 — 슬라이더의 자식으로 위에 겹칠 뿐(창 크기·다른 위젯 자리 그대로). 슬라이더 크기가 바뀌면 이벤트 필터로 따라감.
- 프레임 → x는 손잡이가 그 프레임에서 실제로 서는 자리와 같은 식: 프레임 → 슬라이더 값은 메인 슬라이더 규칙(update_position_info의
  round(f / (N − 1) × 최대값) — player_hover_thumbs._hover_main_frame의 반대 방향), 값 → x는 Qt가 손잡이를 세우는 식(QStyle.sliderPositionFromValue와
  그 슬라이더의 홈·손잡이 사각형 — slider_preview.slider_value_at이 쓰는 기하의 반대 방향). 이 앱 시트는 손잡이 폭이 subControlRect에서 −1이라
  단순 비율(f / N × 폭)이면 끝에서 어긋난다. 구간의 왼쪽 끝 = 첫 번호의 손잡이 가운데, 오른쪽 끝 = 마지막 번호의 손잡이 가운데(한 장이면 1px).
- 같은 (구간, 장수)면 다시 그리지 않음 — 틱마다 부르는 set_ranges가 화면을 건드리지 않게. 그리기는 구간마다 한 번(번호마다 돌지 않음).
- 색은 상수 둘(어두운·밝은 테마 — set_dark). 앱 시트(main_window_styles)는 건드리지 않음(해시로 고정됨).
- PyQt5 가상 함수(paintEvent·eventFilter)에서 예외를 내보내지 않음(qFatal) — 처음 한 번은 error_window.report_from_handler(기록 + 오류 창),
  그 뒤로는 기록(stderr) 한 줄씩(그리기마다 창이 쌓이지 않게, 조용하지도 않게).
"""

import sys
from typing import NamedTuple

from PyQt5.QtCore import QEvent, QObject, Qt
from PyQt5.QtGui import QColor, QPainter
from PyQt5.QtWidgets import QSlider, QStyle, QStyleOptionSlider, QWidget

from yesoncheck import error_window
from yesoncheck.mac_h264_cache import LOG_PREFIX

BAR_HEIGHT = 3
DARK_THEME_COLOR = "#2ecc71"  # 어두운 테마(창 바탕 #232323 언저리) 위의 밝은 초록
LIGHT_THEME_COLOR = "#1e8449"  # 밝은 테마(창 바탕 흰색 언저리) 위의 짙은 초록
ERROR_CONTEXT = "메모리 구간 줄을 그리다 오류가 났습니다"


class SliderGeometry(NamedTuple):
    """한 번 그릴 때 쓰는 슬라이더 기하 — 값 → x 식의 재료 (slider_geometry)."""
    minimum: int
    maximum: int
    groove_x: int
    span: int
    center_x: int
    upside_down: bool
    width: int


def slider_geometry(slider: QSlider) -> SliderGeometry:
    """Qt QSliderPrivate·QStyle이 손잡이를 세우는 재료 — slider_preview.slider_value_at과 같은 사각형(initStyleOption + subControlRect)."""
    opt = QStyleOptionSlider()
    slider.initStyleOption(opt)
    style = slider.style()
    groove = style.subControlRect(QStyle.CC_Slider, opt, QStyle.SC_SliderGroove, slider)
    handle = style.subControlRect(QStyle.CC_Slider, opt, QStyle.SC_SliderHandle, slider)
    center = handle.center() - handle.topLeft()
    span = groove.right() - handle.width() + 1 - groove.x()
    return SliderGeometry(slider.minimum(), slider.maximum(), groove.x(), span, center.x(), bool(opt.upsideDown), slider.width())


def frame_value(frame: int, count: int, minimum: int, maximum: int) -> int:
    """프레임(0-based) → 메인 슬라이더 값 — update_position_info와 같은 식(장수 1 이하면 0), 범위 안으로 자름."""
    value = 0 if count <= 1 else round(frame / (count - 1) * maximum)
    return max(minimum, min(value, maximum))


def frame_x(geometry: SliderGeometry, frame: int, count: int) -> int:
    """프레임 → 슬라이더 좌표의 x — 그 값에서 손잡이 가운데가 서는 자리(slider_value_at의 반대 방향), 위젯 안으로 자름."""
    value = frame_value(frame, count, geometry.minimum, geometry.maximum)
    pos = QStyle.sliderPositionFromValue(geometry.minimum, geometry.maximum, value, max(geometry.span, 0), geometry.upside_down)
    x = geometry.groove_x + pos + geometry.center_x
    return max(0, min(x, geometry.width - 1))


class CacheBar(QWidget):
    """메인 슬라이더 위쪽 가장자리의 얇은 줄 — 넘겨받은 구간만 칠함 (모듈 설명)."""

    def __init__(self, slider: QSlider, parent=None):
        super().__init__(parent if parent is not None else slider)
        self._slider = slider
        self._ranges = []
        self._count = 0
        self._dark = True
        self._reported = False  # 그리기·필터 예외를 창으로 알렸음 (처음 한 번만 — 모듈 설명)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setFocusPolicy(Qt.NoFocus)
        self.setGeometry(0, 0, slider.width(), BAR_HEIGHT)
        slider.installEventFilter(self)
        slider.rangeChanged.connect(self._slider_range_changed)
        self.hide()

    @property
    def ranges(self) -> list:
        return list(self._ranges)

    @property
    def count(self) -> int:
        return self._count

    @property
    def dark(self) -> bool:
        return self._dark

    def set_ranges(self, ranges, count: int) -> None:
        """칠할 구간 [(start, end — 미포함)]과 영상 장수. 같은 값이면 아무것도 안 함, count ≤ 0이거나 빈 목록이면 숨김."""
        ranges = [(int(start), int(end)) for start, end in ranges]
        if ranges == self._ranges and count == self._count:
            return
        self._ranges, self._count = ranges, count
        if count <= 0 or not ranges:
            self.hide()
            return
        if self.isHidden():
            self.raise_()
            self.show()
        self.update()

    def set_dark(self, dark: bool) -> None:
        """테마 색 — 어두운 테마면 True. 바뀔 때만 다시 그림."""
        dark = bool(dark)
        if dark == self._dark:
            return
        self._dark = dark
        self.update()

    def _slider_range_changed(self, *args) -> None:
        """(슬롯) 슬라이더 범위가 바뀌면(새 영상) 같은 구간이어도 x가 달라지므로 다시 그림 — 숨어 있으면 할 일 없음."""
        if not self.isHidden():
            self.update()

    def _report(self) -> None:
        if not self._reported:
            self._reported = True
            error_window.report_from_handler(LOG_PREFIX, ERROR_CONTEXT)
        else:
            exc = sys.exc_info()[1]
            print(f"{LOG_PREFIX} {ERROR_CONTEXT}: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        """슬라이더의 Resize를 따라 폭을 맞춤. 늘 False(슬라이더의 처리를 막지 않음)."""
        try:
            if obj is self._slider and event.type() == QEvent.Resize:
                self.setGeometry(0, 0, self._slider.width(), BAR_HEIGHT)
        except BaseException:
            self._report()
        return False

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        try:
            if self._count <= 0 or not self._ranges:
                return
            geometry = slider_geometry(self._slider)
            color = QColor(DARK_THEME_COLOR if self._dark else LIGHT_THEME_COLOR)
            for start, end in self._ranges:
                left = frame_x(geometry, start, self._count)
                right = frame_x(geometry, end - 1, self._count)
                painter.fillRect(left, 0, max(right - left + 1, 1), BAR_HEIGHT, color)
        except BaseException:
            self._report()
        finally:
            painter.end()
