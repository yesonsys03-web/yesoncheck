# -*- coding: utf-8 -*-
"""스크린샷 틀의 공용 잎 모듈 — 틀 파일들(screenshot_frame과 그 믹스인 다섯)이 함께 쓰는 상수(색·크기·키·LOG_PREFIX·AWAY_REASONS …)와
모듈 수준 도우미(uses_mac_window_layer·window_screen·_modal_open·_hide_overlay·_handle_points), 화면 하나를 덮는 따로 된 틀 창 _FrameOverlay.

screenshot_frame과 그 믹스인 모듈(screenshot_frame_*)을 import하지 않음 — 그쪽이 이 모듈을 부름(반대로 부르면 순환). 설명은 screenshot_frame의
모듈 설명. 바깥 코드·시험은 이 이름들을 예전처럼 screenshot_frame에서 읽어도 됨(다시 내보냄).
"""

import sys
from typing import Optional, Tuple

from PyQt5.QtCore import QRect, Qt, QTimer
from PyQt5.QtGui import QColor, QGuiApplication, QPainter
from PyQt5.QtWidgets import QApplication, QWidget

from yesoncheck import screenshot_marks as sm
from yesoncheck import screenshot_rules as sr
from yesoncheck.screenshot_holder_input import HolderInput

EDGE_DARK = QColor(0, 0, 0, 180)    # 흰 테두리 안쪽·손잡이 둘레의 어두운 줄 — 밝은 바탕에서도 틀이 보이게 (틀 밖을 어둡게 하지 않음)
INSIDE = QColor(0, 0, 0, 1)         # 틀 안·손잡이 자리 — 눈에 안 보이되 알파가 0이 아님: 알파 0인 픽셀의 마우스는 (Windows 층 창·Mac 모두) 밑의 창으로 감
HANDLE_SIZE = 8                     # 그리는 손잡이 한 변
HINT_GAP = 6                        # 틀과 도구 줄(안내 글이 든) 사이
LOG_PREFIX = "[스크린샷]"
COPY_KEYS = (Qt.Key_Return, Qt.Key_Enter, Qt.Key_S)
COPY_TEXTS = ("ㄴ",)
RESET_KEYS = (Qt.Key_R,)
RESET_TEXTS = ("ㄱ",)
PENCIL_KEYS = (Qt.Key_D,)
PENCIL_TEXTS = ("ㅇ",)
ERASER_KEYS = (Qt.Key_E,)
ERASER_TEXTS = ("ㄷ",)
DELETE_KEYS = (Qt.Key_Delete, Qt.Key_Backspace)
TOOL_KEYS = {Qt.Key_1 + i: tool for i, tool in enumerate(sm.TOOLS)}     # 1~7 — sm.KEY_TOOLS와 같은 차례
CUSTOM_PHRASE = "shotPhraseCustom"      # 문구 메뉴의 '직접 입력…' 항목 objectName
AWAY_REASONS = ("modal", "error", "permission")    # 비움의 사유 — 저절로 되살리는 것은 modal뿐
DRAG_BUTTON = "shotDrag"                # 도구 줄의 끌기 단추 objectName — 끌기의 출발 위젯
LAYER_FAILED_TEXT = ("스크린샷 틀을 플레이어 창에 붙이거나 떼지 못했습니다(Mac) — 틀은 그대로 쓸 수 있지만, 이 틀은 YesonCheck 창을 "
                     "끌 때 함께 움직이지 않거나, 영상 밖으로 옮긴 뒤에도 창을 따라 움직이거나 플레이어 창 뒤에 가려질 수 있습니다")


def uses_mac_window_layer(platform: Optional[str] = None, qpa: Optional[str] = None) -> bool:
    """틀 창의 높이·자식 창을 mac_window_layer로 다룰지 — macOS의 진짜 화면(cocoa)에서만 (offscreen 시험에는 NSWindow가 없음).
    인자를 주지 않으면 지금 값(sys.platform·QGuiApplication.platformName())."""
    platform = sys.platform if platform is None else platform
    if platform != "darwin":
        return False
    qpa = QGuiApplication.platformName() if qpa is None else qpa
    return qpa == "cocoa"


def window_screen(widget: QWidget):
    """위젯의 네이티브 창이 지금 있는 화면(QWindow.screen() — 창을 다른 디스플레이로 끌면 바뀜), 네이티브 창이 아직 없으면 None."""
    handle = widget.windowHandle()
    return None if handle is None else handle.screen()


def _modal_open() -> bool:
    """기본 modal_open — 이 앱에 모달 창(오류 창 등)이 떠 있는가."""
    return QApplication.activeModalWidget() is not None


def _hide_overlay(overlay: QWidget) -> None:
    """창을 바로 안 보이게 — 불투명도 0 뒤 숨김 (Mac Tool 창의 사라지는 애니메이션이 찍기에 섞이지 않게)."""
    overlay.setWindowOpacity(0.0)
    overlay.hide()


def _handle_points(rect: sr.Rect):
    """손잡이 여덟의 중심 (screenshot_rules.hit_test가 집는 자리와 같은 식)."""
    x, y, w, h = rect
    mx, my = x + w // 2, y + h // 2
    return ((x, y), (mx, y), (x + w, y), (x + w, my), (x + w, y + h), (mx, y + h), (x, y + h), (x, my))


class _FrameOverlay(HolderInput, QWidget):
    """한 화면을 덮는 창 — 이벤트를 틀에 넘기고 그리기를 틀에 맡길 뿐."""

    def __init__(self, frame: "ScreenshotFrame", index: int, parent: QWidget):
        super().__init__(parent, Qt.Tool | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)     # 맨 위 표지 없음 — 다른 앱으로 가면 그 앱이 덮음 (설계 §7.7)
        self._frame = frame
        self._index = index
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)      # 저절로 되살아날 때 show()가 키를 가져가지 않음 — 처음 띄우기(S)·activate()·눌림만 명시적으로 활성화
        self.setAttribute(Qt.WA_MacAlwaysShowToolWindow)    # 앱이 비활성이어도 Mac이 Tool 창을 숨기지 않음 — 다른 앱이 덮을 뿐(그때 Qt가 보통 높이로 내림), 그 앱을 옮기면 보임
        self.setFocusPolicy(Qt.StrongFocus)
        self.painted_frame: Optional[sr.Rect] = None    # 창 전체를 마지막으로 그릴 때 그린 틀의 창 안 자리 — 틀이 없는 화면의 창이면 None
        self.setGeometry(QRect(*frame.screens[index].geometry))

    def _global(self, event) -> Tuple[int, int]:
        place = self.geometry()     # 이 창의 지금 자리 — 붙인 창은 플레이어 창을 끌면 창 서버가 옮김 (화면 자리와 다를 수 있음)
        return (event.x() + place.x(), event.y() + place.y())

    def closeEvent(self, event):
        """창 관리자의 닫기(Alt+F4·앱 끝내기·로그아웃)는 받아들이고(기본 — 무시하면 끝내기·로그아웃이 이 창에서 막힘) 틀이 취소를 알림
        — 부른 쪽이 cancelled에서 틀을 닫음(immediate 아님 — 이 처리기가 스택에 있음)."""
        try:
            self._frame._window_closed()
        except BaseException:
            self._frame._handler_failed("틀의 창 닫기를 처리하다가 오류가 났습니다")

    def paintEvent(self, event):
        try:
            painter = QPainter(self)
            try:
                r = event.rect()
                place = self.geometry()
                gx, gy = place.x(), place.y()
                area = (r.x() + gx, r.y() + gy, r.width(), r.height())   # 다시 그릴 사각형(전역) — 닿는 표시만 그림
                drawn = self._frame._paint(self._index, painter, self.width(), self.height(), area)
                if r.contains(self.rect()):
                    self.painted_frame = drawn      # 일부만 그리면 적지 않음 — 그 밖에는 옛 틀이 남아 있을 수 있음
            finally:
                painter.end()
        except BaseException:
            self._frame._handler_failed("틀의 그리기를 처리하다가 오류가 났습니다")

    def moveEvent(self, event):
        self._moved()

    def resizeEvent(self, event):
        self._moved()

    def _moved(self) -> None:
        """창이 옮겨지거나 크기가 바뀜(settle·창 서버) — 다음 차례에 틀이 창 안 자리를 다시 봄(ScreenshotFrame._overlay_moved)."""
        try:
            QTimer.singleShot(0, self._frame._overlay_moved)
        except BaseException:
            self._frame._handler_failed("틀 창의 옮김을 처리하다가 오류가 났습니다")
