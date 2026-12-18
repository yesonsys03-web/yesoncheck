# -*- coding: utf-8 -*-
"""스크린샷 틀 그릇의 입력 처리 믹스인 — 따로 된 틀 창(_FrameOverlay)과 창 안 위젯(WindowHost)이 한 벌을 함께 씀.

`class 그릇(HolderInput, QWidget)`으로 씀. 쓰는 쪽이 줄 것: `self._frame`(ScreenshotFrame), `_global(self, event) -> (x, y)`(이벤트의 전역 점).
갈고리(기본은 아무것도 안 함): `_input_pressed(button)` — 누름·두 번 누름을 틀이 받은 뒤, `_input_releasing(button)` — 놓음을 틀에 넘기기 전.

PyQt5만 import — screenshot_frame·screenshot_window_host는 부르지 않음(그 둘이 이 모듈을 부르므로 반대로 부르면 순환).
처리기의 예외는 틀의 _handler_failed로(트레이스백째 알림 — 조용히 삼키지 않음).
"""

from PyQt5.QtCore import QEvent, Qt


class HolderInput:
    def _input_pressed(self, button) -> None:
        """누름·두 번 누름을 틀이 받은 뒤 — 기본은 아무것도 안 함."""

    def _input_releasing(self, button) -> None:
        """놓음을 틀에 넘기기 전 — 기본은 아무것도 안 함."""

    def event(self, event):
        """ShortcutOverride를 받아들임 — 부모 창의 단축키(F5·F1·니모닉)가 틀 창에서 돌지 않고 그 키가 보통 키 누름으로 옴."""
        try:
            if event.type() == QEvent.ShortcutOverride:
                event.accept()
                return True
        except BaseException:
            self._frame._handler_failed("틀의 단축키 가로채기를 처리하다가 오류가 났습니다")
            return True
        return super().event(event)

    def mousePressEvent(self, event):
        try:
            event.accept()
            self._frame._press(self, self._global(event), event.button())
            self._input_pressed(event.button())
        except BaseException:
            self._frame._handler_failed("틀의 마우스 누름을 처리하다가 오류가 났습니다")

    def mouseMoveEvent(self, event):
        try:
            event.accept()
            if self.hasMouseTracking() and not (event.buttons() & Qt.LeftButton):
                self._frame._hover(self._global(event))   # 지우개 도구의 떠도는 움직임 — 동그라미만 (끌기를 잇지 않음)
                return
            self._frame._move(self._global(event))
        except BaseException:
            self._frame._handler_failed("틀의 마우스 움직임을 처리하다가 오류가 났습니다")

    def mouseReleaseEvent(self, event):
        try:
            event.accept()
            self._input_releasing(event.button())
            self._frame._release(self._global(event), event.button())
        except BaseException:
            self._frame._handler_failed("틀의 마우스 놓음을 처리하다가 오류가 났습니다")

    def leaveEvent(self, event):
        try:
            self._frame._pointer_left()
        except BaseException:
            self._frame._handler_failed("틀 창의 포인터 떠남을 처리하다가 오류가 났습니다")

    def mouseDoubleClickEvent(self, event):
        try:
            event.accept()
            self._frame._double_click(self, self._global(event), event.button())
            self._input_pressed(event.button())
        except BaseException:
            self._frame._handler_failed("틀의 더블클릭을 처리하다가 오류가 났습니다")

    def keyPressEvent(self, event):
        try:
            event.accept()
            self._frame._key(event)
        except BaseException:
            self._frame._handler_failed("틀의 키 누름을 처리하다가 오류가 났습니다")
