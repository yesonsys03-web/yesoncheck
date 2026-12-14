# -*- coding: utf-8 -*-
"""스크린샷 틀 (ScreenshotFrame) — 화면마다 테두리 없는 반투명 창 하나를 띄워 찍을 사각형을 고르게 한다.

틀은 플레이어를 모른다: 처음 자리·되돌릴 자리(default)를 받아 사각형을 옮기고·크기를 바꾸고·새로 만들게 하고, 사용자가 고르면
신호만 낸다 — copyRequested(spec, rect)·cancelled(사유). 화면을 찍는 일과 틀을 닫는 일은 부른 쪽(플레이어 믹스인)의 몫.
계산(자르기·옮기기·크기·집기 판정)은 screenshot_rules — 여기는 창·이벤트·그리기만.

지킬 것:
- 창(_FrameOverlay)은 최상위 창이지만 Qt 부모는 넘겨받은 parent(플레이어 창) — 창과 함께 지워진다(부모 없는 파이썬 소유 창이 끝날 때의
  세그폴트를 부른 적이 있음). close(immediate=True)는 sip.delete로 바로 지움(창을 닫는 길은 이벤트 루프가 다시 돌지 않을 수 있음).
- 지역 좌표 → 전역 = 지역 + 그 화면 geometry의 (x, y) (mapToGlobal에 기대지 않음 — 창 자리를 우리가 정함).
- 끌기는 누름~놓음 사이만: 움직임 이벤트의 buttons()를 보지 않음(펜·타블렛은 버튼 상태 없이 움직임이 올 수 있음).
- 키는 모두 받아 삼킴(메인 창으로 새지 않게), 자동 반복은 아무것도 안 함. 한글 자판은 key()가 0이거나 다른 값이고 text()가 ㄴ·ㄱ.
- copyRequested·cancelled를 낸 뒤에는 입력을 무시(닫는 것은 부른 쪽). cancelled는 틀마다 한 번. hide_overlays() 뒤(찍기를 기다리는 동안)의
  화면 바뀜·앱 비활성은 취소가 아님 — 신호를 끊음.
- QGuiApplication 신호는 바운드 메서드로 잇고 close·hide_overlays에서 끊음.
- PyQt5 가상 함수에서 예외를 내보내지 않음(qFatal) — error_window.report_from_handler("[스크린샷]", …).
"""

from typing import Callable, List, Optional, Sequence, Tuple

from PyQt5 import sip
from PyQt5.QtCore import QObject, QRect, Qt, pyqtSignal
from PyQt5.QtGui import QColor, QFontMetrics, QGuiApplication, QPainter, QPen
from PyQt5.QtWidgets import QWidget

from yesoncheck import error_window
from yesoncheck import screenshot_rules as sr
from yesoncheck import ui_text

DIM = QColor(0, 0, 0, 110)          # 틀 밖을 덮는 어둠
HANDLE_SIZE = 8                     # 그리는 손잡이 한 변
HINT_GAP = 6                        # 틀과 안내 상자 사이
HINT_PAD = 4                        # 안내 상자 안쪽 여백
HINT_BACKGROUND = QColor(0, 0, 0, 200)
LOG_PREFIX = "[스크린샷]"
COPY_KEYS = (Qt.Key_Return, Qt.Key_Enter, Qt.Key_S)
COPY_TEXTS = ("ㄴ",)
RESET_KEYS = (Qt.Key_R,)
RESET_TEXTS = ("ㄱ",)


def _handle_points(rect: sr.Rect):
    """손잡이 여덟의 중심 (screenshot_rules.hit_test가 집는 자리와 같은 식)."""
    x, y, w, h = rect
    mx, my = x + w // 2, y + h // 2
    return ((x, y), (mx, y), (x + w, y), (x + w, my), (x + w, y + h), (mx, y + h), (x, y + h), (x, my))


class _FrameOverlay(QWidget):
    """한 화면을 덮는 창 — 이벤트를 틀에 넘기고 그리기를 틀에 맡길 뿐."""

    def __init__(self, frame: "ScreenshotFrame", index: int, parent: QWidget):
        super().__init__(parent, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self._frame = frame
        self._index = index
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setGeometry(QRect(*frame.screens[index].geometry))

    def _global(self, event) -> Tuple[int, int]:
        gx, gy = self._frame.screens[self._index].geometry[:2]
        return (event.x() + gx, event.y() + gy)

    def mousePressEvent(self, event):
        try:
            event.accept()
            self._frame._press(self._index, self._global(event), event.button())
        except BaseException:
            error_window.report_from_handler(LOG_PREFIX, "틀의 마우스 누름을 처리하다가 오류가 났습니다")

    def mouseMoveEvent(self, event):
        try:
            event.accept()
            self._frame._move(self._global(event))
        except BaseException:
            error_window.report_from_handler(LOG_PREFIX, "틀의 마우스 움직임을 처리하다가 오류가 났습니다")

    def mouseReleaseEvent(self, event):
        try:
            event.accept()
            self._frame._release(self._global(event), event.button())
        except BaseException:
            error_window.report_from_handler(LOG_PREFIX, "틀의 마우스 놓음을 처리하다가 오류가 났습니다")

    def mouseDoubleClickEvent(self, event):
        try:
            event.accept()
            self._frame._double_click(self._index, self._global(event), event.button())
        except BaseException:
            error_window.report_from_handler(LOG_PREFIX, "틀의 더블클릭을 처리하다가 오류가 났습니다")

    def keyPressEvent(self, event):
        try:
            event.accept()
            self._frame._key(event)
        except BaseException:
            error_window.report_from_handler(LOG_PREFIX, "틀의 키 누름을 처리하다가 오류가 났습니다")

    def closeEvent(self, event):
        """창 관리자의 닫기(Alt+F4·앱 끝내기·로그아웃)는 받아들이고(기본 — 무시하면 끝내기·로그아웃이 이 창에서 막힘) 틀이 취소를 알림
        — 부른 쪽이 cancelled에서 틀을 닫음(immediate 아님 — 이 처리기가 스택에 있음)."""
        try:
            self._frame._window_closed()
        except BaseException:
            error_window.report_from_handler(LOG_PREFIX, "틀의 창 닫기를 처리하다가 오류가 났습니다")

    def paintEvent(self, event):
        try:
            painter = QPainter(self)
            try:
                self._frame._paint(self._index, painter, self.width(), self.height())
            finally:
                painter.end()
        except BaseException:
            error_window.report_from_handler(LOG_PREFIX, "틀의 그리기를 처리하다가 오류가 났습니다")


class ScreenshotFrame(QObject):
    """찍을 사각형을 고르는 틀 — 화면마다 창 하나. 고르면 copyRequested(spec, rect), 그만두면 cancelled(사유).

    사유: "esc"(Esc 키)·"right_click"(오른쪽 누름)·"screens_changed"(화면이 생기거나 빠짐)·"app_inactive"(앱이 비활성)·
    "window_closed"(창 관리자가 틀의 창을 닫음 — 닫기는 받아들이고 알림: 앱 끝내기·로그아웃을 막지 않게)."""

    copyRequested = pyqtSignal(object, object)
    cancelled = pyqtSignal(str)

    def __init__(self, screens: Sequence[sr.ScreenSpec], start: Tuple[sr.ScreenSpec, sr.Rect],
                 default: Callable[[], Tuple[sr.ScreenSpec, sr.Rect]], parent: QWidget):
        super().__init__(parent)
        self.screens: Tuple[sr.ScreenSpec, ...] = tuple(screens)
        self._spec, self._rect = start
        self._default = default
        self._parent = parent
        self._adjusted = False
        self._overlays: List[_FrameOverlay] = []
        self._open = False
        self._connected = False
        self._finished = False      # copyRequested·cancelled를 냈음 — 그 뒤 입력 무시
        self._drag: Optional[dict] = None

    # 읽기 속성 ------------------------------------------------------------
    @property
    def spec(self) -> sr.ScreenSpec:
        return self._spec

    @property
    def rect(self) -> sr.Rect:
        return self._rect

    @property
    def user_adjusted(self) -> bool:
        return self._adjusted

    @property
    def overlays(self) -> List[QWidget]:
        return list(self._overlays)

    @property
    def is_open(self) -> bool:
        return self._open

    def hint_text(self) -> str:
        """틀 아래 안내 줄 — 찍을 픽셀 크기(그 화면의 배율로) + 키 안내."""
        size = sr.size_text(sr.pixel_size(self._rect, self._spec.dpr))
        return f"{size} · {ui_text.text('shot.hint')}"

    # 열고 닫기 ------------------------------------------------------------
    def show(self) -> None:
        for index in range(len(self.screens)):
            overlay = _FrameOverlay(self, index, self._parent)
            self._overlays.append(overlay)
            overlay.show()
        active = self._overlays[self._screen_index(self._spec)]
        active.activateWindow()
        active.setFocus()
        app = QGuiApplication.instance()
        app.screenAdded.connect(self._on_screens_changed)
        app.screenRemoved.connect(self._on_screens_changed)
        app.applicationStateChanged.connect(self._on_application_state)
        self._connected = True
        self._open = True

    def hide_overlays(self) -> None:
        """찍기 전에 창을 숨기기만 — 이제부터 화면 바뀜·앱 비활성은 취소가 아님 (사용자가 이미 복사를 청함)."""
        self._disconnect()
        for overlay in self._overlays:
            if not sip.isdeleted(overlay):
                overlay.hide()

    def close(self, immediate: bool = False) -> None:
        """신호 끊기 → 창 숨김 → 지움(immediate면 바로, 아니면 deleteLater), 틀 객체 자신도 deleteLater. 여러 번 불러도 됨
        (C++ 객체가 이미 지워진 뒤에도 — is_open 같은 파이썬 쪽 속성은 그대로 읽힘).

        immediate=True는 틀 자신의 신호 슬롯·이벤트 처리기 안에서 부르지 말 것 — 처리기가 아직 스택에 있는 창을 sip.delete함.
        창을 닫는 길(이벤트 루프가 다시 돌지 않을 수 있음)에서만 쓰고, 그 슬롯·처리기에서는 immediate=False가 안전."""
        self._open = False
        if sip.isdeleted(self):
            self._overlays = []
            return
        self._disconnect()
        overlays, self._overlays = self._overlays, []
        for overlay in overlays:
            if sip.isdeleted(overlay):
                continue
            overlay.hide()
            if immediate:
                sip.delete(overlay)
            else:
                overlay.deleteLater()
        self._drag = None
        self.deleteLater()

    def _disconnect(self) -> None:
        if not self._connected:
            return
        self._connected = False
        app = QGuiApplication.instance()
        if app is None or sip.isdeleted(app):
            return
        app.screenAdded.disconnect(self._on_screens_changed)
        app.screenRemoved.disconnect(self._on_screens_changed)
        app.applicationStateChanged.disconnect(self._on_application_state)

    # 앱 신호 --------------------------------------------------------------
    def _on_screens_changed(self, _screen) -> None:
        self._cancel("screens_changed")

    def _on_application_state(self, state) -> None:
        if state != Qt.ApplicationActive:
            self._cancel("app_inactive")

    def _window_closed(self) -> None:
        if self._open:
            self._cancel("window_closed")

    def _cancel(self, reason: str) -> None:
        if self._finished:
            return
        self._finished = True
        self._drag = None
        self.cancelled.emit(reason)

    def _copy(self) -> None:
        if self._finished:
            return
        self._finished = True
        self._drag = None
        self.copyRequested.emit(self._spec, self._rect)

    # 마우스 ---------------------------------------------------------------
    def _screen_index(self, spec: sr.ScreenSpec) -> int:
        return self.screens.index(spec)

    def _press(self, index: int, point: Tuple[int, int], button) -> None:
        if self._finished:
            return
        if button == Qt.RightButton:
            self._cancel("right_click")
            return
        if button != Qt.LeftButton:
            return
        spec = self.screens[index]
        hit = sr.hit_test(self._rect, point) if spec == self._spec else None
        if hit == "move":
            kind = "move"
        elif hit in sr.HANDLES:
            kind = hit
        else:
            kind = "new"
        self._drag = {"kind": kind, "spec": spec, "start": point, "rect": self._rect, "last": point, "moved": False}

    def _move(self, point: Tuple[int, int]) -> None:
        drag = self._drag
        if self._finished or drag is None or point == drag["last"]:
            return
        drag["last"] = point
        dx, dy = point[0] - drag["start"][0], point[1] - drag["start"][1]
        kind = drag["kind"]
        if kind == "new":
            if not drag["moved"] and max(abs(dx), abs(dy)) <= sr.CLICK_SLOP:
                return
            drag["moved"] = True
            self._spec = drag["spec"]
            self._rect = sr.new_rect(drag["start"], point, self._spec.geometry)
        elif kind == "move":
            self._rect = sr.move_rect(drag["rect"], dx, dy, self._spec.geometry)
        else:
            self._rect = sr.resize_rect(drag["rect"], kind, dx, dy, self._spec.geometry)
        self._adjusted = True
        self._repaint()

    def _release(self, point: Tuple[int, int], button) -> None:
        if button != Qt.LeftButton or self._drag is None:
            return
        try:
            self._move(point)
        finally:
            self._drag = None

    def _double_click(self, index: int, point: Tuple[int, int], button) -> None:
        """틀 안 왼쪽 더블클릭 → 복사. 그 밖은 누름과 같음 (둘째 누름이 이 이벤트로만 오므로)."""
        if self._finished:
            return
        if (button == Qt.LeftButton and self.screens[index] == self._spec
                and sr.hit_test(self._rect, point) == "move"):
            self._copy()
            return
        self._press(index, point, button)

    # 키 --------------------------------------------------------------------
    def _key(self, event) -> None:
        if self._finished or event.isAutoRepeat():
            return
        if event.modifiers() & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier):
            return      # Ctrl·Alt·Meta와 함께면 아무것도 안 함 (메인 창의 단축키 규칙과 같음) — Shift·키패드는 됨
        k, text = event.key(), event.text()
        if k in COPY_KEYS or text in COPY_TEXTS:
            self._copy()
        elif k == Qt.Key_Escape:
            self._cancel("esc")
        elif k in RESET_KEYS or text in RESET_TEXTS:
            self._spec, self._rect = self._default()
            self._adjusted = False
            self._drag = None
            self._repaint()

    # 그리기 ----------------------------------------------------------------
    def _repaint(self) -> None:
        for overlay in self._overlays:
            if not sip.isdeleted(overlay):
                overlay.update()

    def _paint(self, index: int, painter: QPainter, width: int, height: int) -> None:
        painter.setCompositionMode(QPainter.CompositionMode_Source)
        painter.fillRect(0, 0, width, height, DIM)
        if self.screens[index] != self._spec:
            return
        gx, gy = self._spec.geometry[:2]
        x, y, w, h = self._rect
        lx, ly = x - gx, y - gy
        painter.fillRect(lx, ly, w, h, Qt.transparent)
        painter.setCompositionMode(QPainter.CompositionMode_SourceOver)
        painter.setPen(QPen(QColor(255, 255, 255), 1))
        painter.setBrush(Qt.NoBrush)
        painter.drawRect(lx, ly, w - 1, h - 1)
        half = HANDLE_SIZE // 2
        for cx, cy in _handle_points((lx, ly, w, h)):
            painter.fillRect(cx - half, cy - half, HANDLE_SIZE, HANDLE_SIZE, QColor(255, 255, 255))
        self._paint_hint(painter, (lx, ly, w, h), width, height)

    def _paint_hint(self, painter: QPainter, local: sr.Rect, width: int, height: int) -> None:
        """안내 줄 — 틀 아래(자리가 없으면 위, 그래도 없으면 틀 안 왼쪽 위)의 어두운 상자."""
        text = self.hint_text()
        metrics = QFontMetrics(painter.font())
        box_w = metrics.horizontalAdvance(text) + 2 * HINT_PAD
        box_h = metrics.height() + 2 * HINT_PAD
        lx, ly, w, h = local
        bx, by = lx, ly + h + HINT_GAP
        if by + box_h > height:
            by = ly - HINT_GAP - box_h
            if by < 0:
                bx, by = lx + HINT_GAP, ly + HINT_GAP
        bx = max(0, min(bx, width - box_w))
        painter.fillRect(bx, by, box_w, box_h, HINT_BACKGROUND)
        painter.setPen(QColor(255, 255, 255))
        painter.drawText(QRect(bx, by, box_w, box_h), Qt.AlignCenter, text)
