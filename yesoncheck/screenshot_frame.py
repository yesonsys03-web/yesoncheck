# -*- coding: utf-8 -*-
"""스크린샷 틀 (ScreenshotFrame) — 화면마다 테두리 없는 반투명 창 하나를 띄워 찍을 사각형을 고르게 한다.

틀은 플레이어를 모른다: 처음 자리·되돌릴 자리(default)를 받아 사각형을 옮기고·크기를 바꾸고·새로 만들게 하고, 사용자가 고르면
신호만 낸다 — copyRequested(spec, rect)·cancelled(사유). 화면을 찍는 일과 틀을 닫는 일은 부른 쪽(플레이어 믹스인)의 몫.
계산(자르기·옮기기·크기·집기 판정)은 screenshot_rules — 여기는 창·이벤트·그리기만.

지킬 것:
- 창(_FrameOverlay)은 최상위 창이지만 Qt 부모는 넘겨받은 parent(플레이어 창) — 창과 함께 지워진다(부모 없는 파이썬 소유 창이 끝날 때의
  세그폴트를 부른 적이 있음). close(immediate=True)는 sip.delete로 바로 지움(창을 닫는 길은 이벤트 루프가 다시 돌지 않을 수 있음).
- 지역 좌표 → 전역 = 지역 + 그 화면 geometry의 (x, y) (mapToGlobal에 기대지 않음 — 창 자리를 우리가 정함).
- 끌기는 누름~놓음 사이만: 마우스 추적이 꺼진 창(지우개가 아닌 도구)에서는 움직임 이벤트의 buttons()를 보지 않음(펜·타블렛은 버튼 상태 없이
  움직임이 올 수 있음). 지우개 도구는 추적을 켜고, 그때 왼쪽 단추 없는 움직임은 동그라미만 옮김(_hover — 끌기를 잇지 않음, Ruling 15).
- 키는 모두 받아 삼킴(메인 창으로 새지 않게), 자동 반복은 아무것도 안 함. 한글 자판은 key()가 0이거나 다른 값이고 text()가 ㄴ·ㄱ.
- copyRequested·cancelled를 낸 뒤에는 입력을 무시(닫는 것은 부른 쪽). cancelled는 틀마다 한 번. hide_overlays() 뒤(찍기를 기다리는 동안)의
  화면 바뀜·앱 비활성은 취소가 아님 — 신호를 끊음.
- QGuiApplication 신호는 바운드 메서드로 잇고 close·hide_overlays에서 끊음.
- PyQt5 가상 함수에서 예외를 내보내지 않음(qFatal) — 모든 처리기 가드가 ScreenshotFrame._handler_failed를 거침: 그 틀에서 처음이면
  error_window.report_from_handler("[스크린샷]", …) 뒤 cancelled("error")(어두운 틀이 오류 창을 가리지 않게), 그 뒤는 stderr 한 줄씩.
- 부모 창(플레이어)의 단축키(QShortcut·메뉴 단축키·니모닉)는 틀 창에서 돌지 않음 — 틀 창이 ShortcutOverride를 받아들여 그 키가
  보통 키 누름으로 틀에 옴(삼켜짐).
- 포커스가 틀 창이 아닌 이 앱의 창으로 가면 cancelled("focus_left") — 어두운 틀이 남은 채 S·Esc가 안 먹고 Space가 재생을 토글하지 않게.
- 오른쪽 클릭은 놓을 때 처리(수정 문구 메뉴 — 아래) — 누를 때 숨기면 놓음이 밑의 영상으로 가서 Windows의 우클릭 메뉴가 뜰 수 있음.
- 창을 숨길 때는 불투명도 0 뒤 hide(_hide_overlay) + 그림자 없음 — 사라지는 애니메이션이 찍기에 섞이지 않게(진짜 화면에서 확인 전).
- 표시(그리기 도구로 틀 안에 그린 것)는 screenshot_markup.MarkLayer가 쥐고 그림 — 여기는 입력을 가르기만. 처음 도구는 옮기기(move)라
  표시를 쓰지 않으면 예전 틀 그대로. 그리기 도구면 틀 안 누름이 표시(손잡이·틀 밖은 그대로). 오른쪽 놓음(Task 14 — 되돌리기가 아님,
  틀을 닫지도 않음): 진행 중인 것(그리던 획·끄던 편집·지우개 끌기·틀 끌기)이 있으면 그것만 버림 → 아니면 틀 안이면 그 자리에 수정 문구
  메뉴(sm.PHRASES + 직접 입력…) → 고른 문구가 그 자리 옆에 글자 표시(종류 "text", sm.place_text, 색·굵기 = 메뉴를 띄운 때의 것) → 틀 밖이면
  아무 일도 없음. 메뉴는 인스턴스 속성 show_phrase_menu(menu, 전역 점)가, 직접 입력 창은 ask_phrase_text(전역 점) → 글|None이 띄움(시험이
  바꿔 끼움). 메뉴·입력 창으로 간 포커스는 focus_left가 아님(그 창의 transientParent가 틀 창), 틀이 닫히는 모든 길(취소·복사·hide_overlays·
  close)은 떠 있는 메뉴·입력 창도 닫음. 표시는 전역 좌표로 남고(틀을 옮기거나 R을 눌러도) 그릴 때 틀로 자름.
  펜슬이 아닌 도구에서 틀 안을 누를 때: 고른 표시의 손잡이 → 크기 바꾸기 끌기, 표시의 선 → 고르고 옮기기 끌기, 그 밖 → 고른 것을 풀고
  예전 갈래(그리기·틀 옮기기). 펜슬 도구는 늘 그리기. 편집·지우개 끌기는 그리던 획과 같은 자리에서 버려짐(Esc·오른쪽 놓음·되돌리기·R·
  취소·도구/색/굵기 바뀜), 복사와 놓음을 놓친 누름은 마지막으로 받은 자리에서 끝냄(Ruling 11·16), 끝난 편집은 되돌리기 한 단계.
  표시를 고른 채 색 단추(set_color)를 누르면 그 표시의 색도 바뀜(Task 16 — 되돌리기 한 단계, 이미 눌린 색 단추를 다시 눌러도), 도형·펜슬을
  고른 채 굵기 단추(set_width)를 누르면 그 표시의 굵기도 바뀜(Task 17 — 같은 규칙; 고른 글자는 그대로 — 크기는 모서리 손잡이로만). 도구
  단추는 고른 표시를 바꾸지 않음.
- 도구 줄(screenshot_toolbar.MarkToolbar)은 틀이 있는 화면의 창의 자식 위젯 하나 — 틀이 바뀔 때마다 틀 아래(자리가 없으면 위, 그래도
  없으면 틀 안)로 다시 놓고 다른 화면으로 가면 그 화면의 창으로 옮김. 그림 크기 글은 그 오른쪽 끝의 라벨. 단추는 포커스를 가져가지 않아
  키는 늘 틀 창으로 오고, 도구 줄 위의 마우스는 도구 줄이 삼킴. 도구 줄의 신호는 바운드 메서드(_bar_*)로 받아 예외는 _handler_failed로.
"""

import sys
from typing import Callable, List, Optional, Sequence, Tuple

from PyQt5 import sip
from PyQt5.QtCore import QEvent, QObject, QPoint, QRect, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QColor, QGuiApplication, QPainter, QPen
from PyQt5.QtWidgets import QDialog, QInputDialog, QMenu, QWidget

from yesoncheck import error_window
from yesoncheck import ui_text
from yesoncheck import screenshot_marks as sm
from yesoncheck import screenshot_markup as markup
from yesoncheck import screenshot_rules as sr
from yesoncheck import screenshot_toolbar

DIM = QColor(0, 0, 0, 110)          # 틀 밖을 덮는 어둠
INSIDE = QColor(0, 0, 0, 1)         # 틀 안 — 눈에 안 보이되 알파가 0이 아님: Windows의 층 창은 알파 0인 픽셀의 마우스를 밑의 창으로 보냄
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


def _hide_overlay(overlay: QWidget) -> None:
    """창을 바로 안 보이게 — 불투명도 0 뒤 숨김 (Mac Tool 창의 사라지는 애니메이션이 찍기에 섞이지 않게)."""
    overlay.setWindowOpacity(0.0)
    overlay.hide()


def _handle_points(rect: sr.Rect):
    """손잡이 여덟의 중심 (screenshot_rules.hit_test가 집는 자리와 같은 식)."""
    x, y, w, h = rect
    mx, my = x + w // 2, y + h // 2
    return ((x, y), (mx, y), (x + w, y), (x + w, my), (x + w, y + h), (mx, y + h), (x, y + h), (x, my))


class _FrameOverlay(QWidget):
    """한 화면을 덮는 창 — 이벤트를 틀에 넘기고 그리기를 틀에 맡길 뿐."""

    def __init__(self, frame: "ScreenshotFrame", index: int, parent: QWidget):
        super().__init__(parent, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.NoDropShadowWindowHint)
        self._frame = frame
        self._index = index
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setGeometry(QRect(*frame.screens[index].geometry))

    def _global(self, event) -> Tuple[int, int]:
        gx, gy = self._frame.screens[self._index].geometry[:2]
        return (event.x() + gx, event.y() + gy)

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
            self._frame._press(self._index, self._global(event), event.button())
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
            self._frame._double_click(self._index, self._global(event), event.button())
        except BaseException:
            self._frame._handler_failed("틀의 더블클릭을 처리하다가 오류가 났습니다")

    def keyPressEvent(self, event):
        try:
            event.accept()
            self._frame._key(event)
        except BaseException:
            self._frame._handler_failed("틀의 키 누름을 처리하다가 오류가 났습니다")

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
                gx, gy = self._frame.screens[self._index].geometry[:2]
                area = (r.x() + gx, r.y() + gy, r.width(), r.height())   # 다시 그릴 사각형(전역) — 닿는 표시만 그림
                self._frame._paint(self._index, painter, self.width(), self.height(), area)
            finally:
                painter.end()
        except BaseException:
            self._frame._handler_failed("틀의 그리기를 처리하다가 오류가 났습니다")


class ScreenshotFrame(QObject):
    """찍을 사각형을 고르는 틀 — 화면마다 창 하나. 고르면 copyRequested(spec, rect), 그만두면 cancelled(사유).

    사유: "esc"(Esc 키)·"button"(request_cancel — 도구 줄의 취소)·"screens_changed"(화면이 생기거나 빠짐, R이 틀이 모르는 화면을 줌)·
    "app_inactive"(앱이 비활성)·"focus_left"(포커스가 틀 창이 아닌 이 앱의 창으로)·"error"(처리기 실패 — 알림 뒤)·
    "window_closed"(창 관리자가 틀의 창을 닫음 — 닫기는 받아들이고 알림: 앱 끝내기·로그아웃을 막지 않게).

    adjusted: user_adjusted의 처음 값 — 기억한 자리에서 연 틀은 True(조정 없이 복사해도 기억이 남음 — R로 되돌리거나 취소하면 플레이어가 지움).
    style: 처음 도구·색·굵기 (sm.Style). 표시는 copyRequested를 받은 쪽이 frame.marks로 읽음(그리던 획은 그 전에 버림).

    show_phrase_menu(menu, 전역 점) — 문구 메뉴를 띄움(기본 menu.popup), ask_phrase_text(전역 점) → 글|None — 직접 입력 창(기본 QInputDialog).
    둘 다 인스턴스 속성이라 시험이 진짜 창을 띄우지 않게 바꿔 끼움."""

    copyRequested = pyqtSignal(object, object)
    cancelled = pyqtSignal(str)
    markStarted = pyqtSignal()          # 그리기 도구로 표시를 시작할 때마다
    styleChanged = pyqtSignal(object)   # sm.Style — 도구·색·굵기가 바뀔 때
    marksChanged = pyqtSignal(int)      # 끝난 표시의 수가 바뀔 때
    undoChanged = pyqtSignal(bool)      # 되돌릴 것이 있는지가 바뀔 때
    selectionChanged = pyqtSignal(object)   # 고른 표시의 번호(없으면 None)가 바뀔 때

    def __init__(self, screens: Sequence[sr.ScreenSpec], start: Tuple[sr.ScreenSpec, sr.Rect],
                 default: Callable[[], Tuple[sr.ScreenSpec, sr.Rect]], parent: QWidget, adjusted: bool = False,
                 style: sm.Style = sm.DEFAULT_STYLE):
        super().__init__(parent)
        self._layer = markup.MarkLayer(style)
        self._last_drawing_tool = style.tool if style.tool != "eraser" else sm.DEFAULT_STYLE.tool   # 지우개가 아닌 마지막 도구
        self.screens: Tuple[sr.ScreenSpec, ...] = tuple(screens)
        self._spec, self._rect = start
        self._default = default
        self._parent = parent
        self._adjusted = adjusted
        self._overlays: List[_FrameOverlay] = []
        self._open = False
        self._connected = False
        self._finished = False      # copyRequested·cancelled를 냈음 — 그 뒤 입력 무시
        self._drag: Optional[dict] = None
        self._last: Optional[Tuple[int, int]] = None     # 마지막으로 받은 누름·움직임 자리 (놓음을 놓친 뒤의 누름)
        self._ring: Optional[Tuple[int, int]] = None     # 지우개 동그라미의 전역 자리 (지우개 도구 + 포인터가 틀 안일 때만)
        self._failed = False        # 처리기 실패를 이미 알렸음 (틀마다 한 번)
        self._toolbar: Optional[screenshot_toolbar.MarkToolbar] = None
        self._seen_can_undo = self._layer.can_undo     # undoChanged·selectionChanged를 바뀔 때만 내려고
        self._seen_selected = self._layer.selected
        self._phrase_menu: Optional[QMenu] = None
        self._phrase_dialog: Optional[QDialog] = None
        self._phrase_at: Optional[Tuple[Tuple[int, int], str, int]] = None     # 메뉴를 띄운 (전역 점, 색, 굵기)
        self._phrase_pending: Optional[Tuple[Tuple[int, int], str, int]] = None  # 직접 입력을 물을 (전역 점, 색, 굵기)
        self.show_phrase_menu: Callable[[QMenu, Tuple[int, int]], None] = self._popup_phrase_menu
        self.ask_phrase_text: Callable[[Tuple[int, int]], Optional[str]] = self._dialog_phrase_text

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

    @property
    def style(self) -> sm.Style:
        return self._layer.style

    @property
    def eraser_ring(self) -> Optional[Tuple[int, int]]:
        """지우개 동그라미의 전역 자리 (없으면 None) — 화면의 틀에만 그림."""
        return self._ring

    @property
    def remembered_style(self) -> sm.Style:
        """다음 틀에 넘길 도구·색·굵기 — 지금 색·굵기 + (도구가 지우개면 이 틀에서 지우개 직전에 쓴 도구, 아니면 지금 도구)."""
        style = self._layer.style
        if style.tool == "eraser":
            return style._replace(tool=self._last_drawing_tool)
        return style

    @property
    def selected_mark(self) -> Optional[int]:
        """고른 표시의 번호 (없으면 None)."""
        return self._layer.selected

    @property
    def phrase_menu(self) -> Optional[QMenu]:
        """떠 있는 문구 메뉴 (없으면 None)."""
        return self._phrase_menu

    @property
    def marks(self) -> Tuple[sm.Mark, ...]:
        """끝난 표시 (그리는 중인 획은 들지 않음)."""
        return tuple(self._layer.marks)

    def hint_text(self) -> str:
        """도구 줄 오른쪽 끝의 글 — 찍을 그림의 픽셀 크기(그 화면의 배율로). 키 안내는 도구 줄의 단추·툴팁이 대신."""
        return sr.size_text(sr.pixel_size(self._rect, self._spec.dpr))

    # 열고 닫기 ------------------------------------------------------------
    def show(self) -> None:
        for index in range(len(self.screens)):
            overlay = _FrameOverlay(self, index, self._parent)
            overlay.setMouseTracking(self._layer.style.tool == "eraser")   # 누르지 않은 움직임은 지우개 동그라미에만 필요
            self._overlays.append(overlay)
            overlay.show()
        self._make_toolbar()
        self.activate()
        app = QGuiApplication.instance()
        app.screenAdded.connect(self._on_screens_changed)
        app.screenRemoved.connect(self._on_screens_changed)
        app.applicationStateChanged.connect(self._on_application_state)
        app.focusWindowChanged.connect(self._on_focus_window)
        self._connected = True
        self._open = True

    def activate(self) -> None:
        """틀이 있는 화면의 창을 앞으로·활성·포커스 (show와, 틀이 열린 채 S를 또 누를 때)."""
        active = self._overlays[self._screen_index(self._spec)]
        if sip.isdeleted(active):
            return
        active.raise_()
        active.activateWindow()
        active.setFocus()

    def hide_overlays(self) -> None:
        """찍기 전에 창을 숨기기만 — 이제부터 화면 바뀜·앱 비활성은 취소가 아님 (사용자가 이미 복사를 청함)."""
        self._disconnect()
        self._close_phrase_ui()
        self._ring = None
        for overlay in self._overlays:
            if not sip.isdeleted(overlay):
                _hide_overlay(overlay)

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
        self._close_phrase_ui()
        overlays, self._overlays = self._overlays, []
        for overlay in overlays:
            if sip.isdeleted(overlay):
                continue
            _hide_overlay(overlay)
            if immediate:
                sip.delete(overlay)
            else:
                overlay.deleteLater()
        self._drag = None
        self._toolbar = None        # 틀 창의 자식 — 창과 함께 지워짐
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
        app.focusWindowChanged.disconnect(self._on_focus_window)

    # 앱 신호 --------------------------------------------------------------
    def _on_screens_changed(self, _screen) -> None:
        self._cancel("screens_changed")

    def _on_application_state(self, state) -> None:
        if state != Qt.ApplicationActive:
            self._cancel("app_inactive")

    def _on_focus_window(self, window) -> None:
        """포커스 창이 틀 창이 아닌 이 앱의 창이면 취소. None(앱이 비활성)은 app_inactive의 몫, 틀 창 사이의 이동은 그대로."""
        if window is None:
            return
        mine = {sip.unwrapinstance(o.windowHandle()) for o in self._overlays
                if not sip.isdeleted(o) and o.windowHandle() is not None}
        seen = window
        for _ in range(8):      # 문구 메뉴·입력 창(틀 창의 자식 창 — transientParent가 틀 창)도 틀의 것
            if sip.unwrapinstance(seen) in mine:
                return
            seen = seen.transientParent()
            if seen is None:
                break
        self._cancel("focus_left")

    def _handler_failed(self, context: str) -> None:
        """(틀 창 처리기의 except 블록 안에서) 그 틀에서 처음이면 알림 + cancelled("error"), 그 뒤는 stderr 한 줄. 예외를 내지 않음."""
        try:
            if not self._failed:
                self._failed = True
                error_window.report_from_handler(LOG_PREFIX, context)
                if self._open:
                    self._cancel("error")
            else:
                kind, value, _tb = sys.exc_info()
                name = kind.__name__ if kind is not None else "?"
                print(f"{LOG_PREFIX} {context} (같은 틀에서 다시) — {name}: {value}", file=sys.stderr, flush=True)
        except BaseException:
            error_window._last_resort(LOG_PREFIX, context)

    def _window_closed(self) -> None:
        if self._open:
            self._cancel("window_closed")

    def _cancel(self, reason: str) -> None:
        if self._finished:
            return
        self._discard_stroke()
        self._close_phrase_ui()
        self._finished = True
        self._drag = None
        self.cancelled.emit(reason)

    def _copy(self) -> None:
        """복사(Enter·S·ㄴ·복사 단추·request_copy·더블클릭) — 진행 중인 것(그리던 획·끄던 편집·지우개 끌기·틀 끌기)을 마지막으로 받은
        자리에서 놓은 것으로 끝낸 뒤 copyRequested (화면에 보이던 것이 그림에 — Ruling 16). 취소·Esc·오른쪽 클릭·R·모양 바뀜은 버림.
        떠 있는 문구 메뉴·입력 창은 닫음."""
        if self._finished:
            return
        self._finish_missed_release()
        self._close_phrase_ui()
        self._check_overlay_place()
        self._finished = True
        self._drag = None
        self.copyRequested.emit(self._spec, self._rect)

    def _check_overlay_place(self) -> None:
        """지역 → 전역은 '틀 창이 그 화면 geometry에 정확히 놓였다'는 가정 — 어긋났으면 기록 한 줄 (복사는 그대로)."""
        overlay = self._overlays[self._screen_index(self._spec)] if self._overlays else None
        if overlay is None or sip.isdeleted(overlay):
            return
        window = overlay.geometry().getRect()
        if window != tuple(self._spec.geometry):
            print(f"{LOG_PREFIX} 틀 창의 자리가 화면과 다름 — 창 {window} · 화면 {tuple(self._spec.geometry)}: "
                  f"찍히는 영역이 보이는 틀과 어긋날 수 있음", file=sys.stderr, flush=True)

    # 표시 ----------------------------------------------------------------
    def set_tool(self, tool: str) -> None:
        self._set_style(self._layer.set_tool, tool)

    def set_color(self, color: str) -> None:
        """다음에 그릴 표시의 색 — 표시를 고른 채면 그 표시의 색도(되돌리기 한 단계, Task 16). 모양이 같아도 고른 표시가 바뀌면 다시 그리고
        undoChanged(바뀔 때만), styleChanged는 모양이 바뀐 때만 — 차례는 _set_style 그대로."""
        self._set_style(self._layer.set_color, color)

    def set_width(self, width: int) -> None:
        """다음에 그릴 표시의 굵기 — 도형·펜슬을 고른 채면 그 표시의 굵기도(되돌리기 한 단계, Task 17; 고른 글자는 그대로). 신호·차례는
        set_color와 같음."""
        self._set_style(self._layer.set_width, width)

    def _set_style(self, setter, value) -> None:
        """모르는 값은 ValueError(모양 그대로). 값이 바뀌면 그리던 획은 버리고 styleChanged (같은 값이면 아무것도 안 함 — 획도 그대로;
        단 색·굵기는 고른 표시가 다른 값이면 그 표시를 바꿈 — set_color·set_width)."""
        if self._finished:
            return
        before = self._layer.style
        count = len(self._layer.marks)
        self._repaint_marks(setter(value))
        self._marks_counted(count)      # 지우개 끌기를 버리면 표시 수가 되돌아옴
        if self._layer.style.tool != "eraser":
            self._last_drawing_tool = self._layer.style.tool
        if self._layer.style != before:
            eraser = self._layer.style.tool == "eraser"
            for overlay in self._overlays:
                if not sip.isdeleted(overlay):
                    overlay.setMouseTracking(eraser)
            if not eraser:
                self._set_ring(None)
            elif self._ring is not None and before.width != self._layer.style.width:
                self._repaint_ring(self._ring, before.width)      # 지우개 크기가 바뀜 — 옛 동그라미를 지우고
                self._repaint_ring(self._ring, self._layer.style.width)
            self.styleChanged.emit(self._layer.style)

    def undo(self) -> bool:
        """한 단계 뒤로 — 그리는 중이면 그 획을, 편집 끌기 중이면 그 끌기를 버림, 아니면 마지막 단계(더한 표시·끝난 편집)를 되돌림.
        무언가 되돌렸으면 True (표시 수가 그대로인 모양 되돌리기도). 표시 수가 바뀌었을 때만 marksChanged."""
        if self._finished:
            return False
        if self._layer.drawing or self._layer.editing or self._layer.erasing:
            self._discard_stroke()
            return True
        count = len(self._layer.marks)
        dirty = self._layer.undo()
        if dirty is None:
            return False
        self._repaint_marks(dirty)
        self._marks_counted(count)
        return True

    def delete_selected(self) -> bool:
        """고른 표시를 지움 (Delete·Backspace·휴지통 단추). 지웠으면 True — 고른 것이 없거나 그리는 중·끄는 중이면 False."""
        if self._finished:
            return False
        count = len(self._layer.marks)
        dirty = self._layer.delete_selected()
        if dirty is None:
            return False
        self._repaint_marks(dirty)
        self._marks_counted(count)
        return True

    def request_copy(self) -> None:
        """Enter와 같음."""
        self._copy()

    def request_reset(self) -> None:
        """R과 같음 — 처음 자리(default)로, 조정 표시를 지움. 그 화면을 그릴 창이 없으면 취소("screens_changed")."""
        if self._finished:
            return
        spec, rect = self._default()
        known = [s for s in self.screens if (s.name, tuple(s.geometry)) == (spec.name, tuple(spec.geometry))]
        if not known:
            self._cancel("screens_changed")      # 그 화면을 그릴 창이 없음
            return
        self._discard_stroke()      # 틀이 다른 자리(다른 화면일 수도)로 가면 그리던 획이 어긋남 — 끝난 표시는 그대로
        self._spec, self._rect = known[0], rect
        self._adjusted = False
        self._drag = None
        self._frame_changed()

    def request_cancel(self) -> None:
        self._cancel("button")

    def _discard_stroke(self) -> None:
        """그리던 획·편집 끌기·지우개 끌기를 버림 (끝난 표시는 그대로 — 지우개 끌기에서 지운 것은 되살림)."""
        count = len(self._layer.marks)
        self._repaint_marks(self._layer.discard())
        self._repaint_marks(self._layer.cancel_edit())
        self._repaint_marks(self._layer.cancel_erase())
        self._marks_counted(count)

    def _marks_counted(self, before: int) -> bool:
        """표시 수가 before에서 바뀌었으면 marksChanged를 내고 True."""
        count = len(self._layer.marks)
        if count == before:
            return False
        self.marksChanged.emit(count)
        return True

    def _right_release(self, point: Tuple[int, int]) -> None:
        """오른쪽 놓음 (Task 14) — 진행 중인 것(그리던 획·편집·지우개 끌기·틀 끌기)이 있으면 그것만 버리고 끝, 아니면 틀 안이면 그 자리에
        문구 메뉴, 틀 밖이면 아무 일도 없음. 되돌리지 않고 틀을 닫지도 않음 (Ruling 19: 닫는 것은 Esc·취소 단추만)."""
        if self._finished:
            return
        if self._in_progress():
            self._discard_stroke()
            self._drag = None
            return
        x, y, w, h = self._rect
        if x <= point[0] < x + w and y <= point[1] < y + h:
            self._open_phrase_menu(point)

    # 수정 문구 ------------------------------------------------------------
    def _open_phrase_menu(self, point: Tuple[int, int]) -> None:
        self._close_phrase_ui()
        overlay = self._overlays[self._screen_index(self._spec)]
        menu = QMenu(overlay)
        for phrase in sm.PHRASES:
            menu.addAction(phrase).setData(phrase)
        menu.addSeparator()
        menu.addAction(ui_text.text("shot.phrase.custom")).setObjectName(CUSTOM_PHRASE)
        menu.triggered.connect(self._phrase_triggered)
        menu.aboutToHide.connect(self._phrase_menu_hidden)
        style = self._layer.style
        self._phrase_menu = menu
        self._phrase_at = (point, style.color, style.width)
        self.show_phrase_menu(menu, point)

    def _popup_phrase_menu(self, menu: QMenu, point: Tuple[int, int]) -> None:
        """기본 show_phrase_menu — 그 전역 점에 띄움 (막지 않음)."""
        menu.popup(QPoint(int(point[0]), int(point[1])))

    def _dialog_phrase_text(self, point: Tuple[int, int]) -> Optional[str]:
        """기본 ask_phrase_text — 그 자리 근처에 한 줄 입력 창(틀 창의 자식). 확인이면 글, 취소·틀이 닫혀 거절됐으면 None."""
        overlay = self._overlays[self._screen_index(self._spec)]
        dialog = QInputDialog(overlay)
        dialog.setInputMode(QInputDialog.TextInput)
        dialog.setWindowTitle(ui_text.text("shot.phrase.ask.title"))
        dialog.setLabelText(ui_text.text("shot.phrase.ask.label"))
        dialog.adjustSize()
        dialog.move(int(point[0]) + sm.TEXT_GAP, int(point[1]))
        self._phrase_dialog = dialog
        try:
            accepted = dialog.exec_() == QDialog.Accepted
            if sip.isdeleted(dialog) or not accepted:
                return None
            return dialog.textValue()
        finally:
            self._phrase_dialog = None
            if not sip.isdeleted(dialog):
                dialog.deleteLater()

    def _phrase_triggered(self, action) -> None:
        """메뉴 항목을 고름 — 문구면 바로 글자 표시, '직접 입력…'이면 메뉴가 닫힌 뒤(다음 이벤트 차례) 입력 창. 신호 슬롯이라 예외는 _handler_failed."""
        try:
            at = self._phrase_at
            self._phrase_at = None
            self._close_phrase_menu()
            if at is None or self._finished:
                return
            if action.objectName() == CUSTOM_PHRASE:
                self._phrase_pending = at
                QTimer.singleShot(0, self._ask_custom_phrase)
                return
            self._place_text(action.data(), at)
        except BaseException:
            self._handler_failed("수정 문구를 넣다가 오류가 났습니다")

    def _phrase_menu_hidden(self) -> None:
        """메뉴가 닫힘(고르지 않고 닫은 것 포함) — 메뉴만 놓음 (고른 항목은 이 뒤의 triggered가 _phrase_at으로 받음)."""
        try:
            self._close_phrase_menu()
        except BaseException:
            self._handler_failed("수정 문구 메뉴를 닫다가 오류가 났습니다")

    def _ask_custom_phrase(self) -> None:
        """'직접 입력…' — 입력 창의 글(앞뒤 공백을 뺌)이 비지 않으면 그 자리에 글자 표시. 그사이 틀이 닫혔으면 아무것도 안 함."""
        try:
            if sip.isdeleted(self):
                return
            pending, self._phrase_pending = self._phrase_pending, None
            if pending is None or self._finished or not self._open:
                return
            text = self.ask_phrase_text(pending[0])
            if sip.isdeleted(self) or self._finished or not self._open or text is None:
                return
            text = text.strip()
            if text:
                self._place_text(text, pending)
        except BaseException:
            self._handler_failed("수정 문구 입력을 처리하다가 오류가 났습니다")

    def _place_text(self, text: str, at: Tuple[Tuple[int, int], str, int]) -> None:
        point, color, width = at
        self._discard_stroke()
        size = markup.text_box_size(text, width)
        mark = sm.Mark("text", color, width, sm.place_text(point, size, self._rect), text=text)
        count = len(self._layer.marks)
        self._repaint_marks(self._layer.add_text(mark))
        self._marks_counted(count)

    def _close_phrase_menu(self) -> None:
        menu, self._phrase_menu = self._phrase_menu, None
        if menu is None or sip.isdeleted(menu):
            return
        menu.aboutToHide.disconnect(self._phrase_menu_hidden)
        menu.hide()
        menu.deleteLater()

    def _close_phrase_ui(self) -> None:
        """떠 있는 문구 메뉴·입력 창을 닫고 기다리던 직접 입력을 버림 (틀이 닫히는 모든 길)."""
        self._phrase_at = None
        self._phrase_pending = None
        self._close_phrase_menu()
        dialog = self._phrase_dialog
        if dialog is not None and not sip.isdeleted(dialog):
            dialog.reject()

    # 마우스 ---------------------------------------------------------------
    def _screen_index(self, spec: sr.ScreenSpec) -> int:
        return self.screens.index(spec)

    def _press(self, index: int, point: Tuple[int, int], button) -> None:
        if self._finished:
            return
        if button != Qt.LeftButton:       # 오른쪽은 놓을 때 처리 (_release → _right_release) — 누름은 삼키기만, 끌기도 건드리지 않음
            return
        self._finish_missed_release()
        self._last = point
        spec = self.screens[index]
        hit = sr.hit_test(self._rect, point) if spec == self._spec else None
        tool = self._layer.style.tool
        if hit == "move" and tool not in ("pencil", "eraser") and self._begin_mark_edit(point):
            return
        self._repaint_marks(self._layer.select(None))
        if hit == "move" and tool == "eraser":
            self._drag = None
            count = len(self._layer.marks)
            self._repaint_marks(self._layer.begin_erase(point))
            self._marks_counted(count)
            return
        if hit == "move" and self._layer.style.tool != "move":
            self._drag = None
            self._layer.press(point)
            self.markStarted.emit()
            self._repaint_marks(sm.dirty_rect((point,), self._layer.style.width))
            return
        if hit == "move":
            kind = "move"
        elif hit in sr.HANDLES:
            kind = hit
        else:
            kind = "new"
        self._drag = {"kind": kind, "spec": spec, "start": point, "rect": self._rect, "last": point, "moved": False}

    def _in_progress(self) -> bool:
        return self._layer.drawing or self._layer.editing or self._layer.erasing or self._drag is not None

    def _finish_missed_release(self) -> None:
        """놓음을 놓친 채 새 왼쪽 누름이 옴(펜 드라이버가 놓음을 잃음 등) — 진행 중인 것을 마지막 자리에서 놓은 것으로 침
        (획은 표시가 되고, 편집·틀 끌기는 그 자리에서 끝남)."""
        if self._last is not None and self._in_progress():
            self._release(self._last, Qt.LeftButton)

    def _begin_mark_edit(self, point: Tuple[int, int]) -> bool:
        """고른 표시의 손잡이 → 크기 바꾸기, 표시의 선 → 고르고 옮기기 끌기를 시작하고 True. 둘 다 아니면 False."""
        marks = self._layer.marks
        selected = self._layer.selected
        if selected is not None:
            handle = sm.hit_handle(marks[selected], point)
            if handle is not None:
                self._drag = None
                self._repaint_marks(self._layer.begin_edit(selected, handle, point))
                return True
        index = sm.hit_mark(marks, point)
        if index is None:
            return False
        self._drag = None
        self._repaint_marks(self._layer.begin_edit(index, None, point))
        return True

    def _ring_at(self, point: Tuple[int, int]) -> Optional[Tuple[int, int]]:
        """지우개 동그라미가 그 자리에 있어야 하는지 — 지우개 도구이고 점이 틀 안이면 그 점, 아니면 None."""
        if self._layer.style.tool != "eraser":
            return None
        x, y, w, h = self._rect
        return point if x <= point[0] < x + w and y <= point[1] < y + h else None

    def _ring_rect(self, center: Tuple[int, int], width: int) -> sr.Rect:
        r = sm.ERASE_RADIUS[width] + 3
        return (int(center[0]) - r, int(center[1]) - r, 2 * r + 1, 2 * r + 1)

    def _repaint_ring(self, center: Tuple[int, int], width: int) -> None:
        self._repaint(self._ring_rect(center, width))

    def _set_ring(self, center: Optional[Tuple[int, int]]) -> None:
        """동그라미 자리를 바꿈 — 바뀌었으면 옛·새 자리만 다시 그림."""
        if center == self._ring:
            return
        old, self._ring = self._ring, center
        width = self._layer.style.width
        if old is not None:
            self._repaint_ring(old, width)
        if center is not None:
            self._repaint_ring(center, width)

    def _hover(self, point: Tuple[int, int]) -> None:
        """마우스 추적(지우개 도구)으로 온 왼쪽 단추 없는 움직임 — 동그라미만 옮김. 진행 중인 끌기·_last는 건드리지 않음
        (놓음을 놓친 뒤 떠도는 움직임이 지우거나 틀을 옮기지 않게 — 그 끌기는 다음 왼쪽 누름이 끝냄, Ruling 15)."""
        if self._finished:
            return
        self._set_ring(self._ring_at(point))

    def _pointer_left(self) -> None:
        """틀 창이 포인터가 떠남(Leave)을 받음 — 동그라미를 거둠."""
        self._set_ring(None)

    def _move(self, point: Tuple[int, int]) -> None:
        if self._finished:
            return
        self._set_ring(self._ring_at(point))
        if self._in_progress():
            self._last = point
        if self._layer.editing:
            self._repaint_marks(self._layer.edit_to(point))
            return
        if self._layer.erasing:
            count = len(self._layer.marks)
            self._repaint_marks(self._layer.erase_to(point))
            self._marks_counted(count)
            return
        if self._layer.drawing:
            self._repaint_marks(self._layer.move(point))
            return
        drag = self._drag
        if drag is None or point == drag["last"]:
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
        self._frame_changed()

    def _release(self, point: Tuple[int, int], button) -> None:
        if button == Qt.RightButton:
            self._right_release(point)
            return
        if button != Qt.LeftButton or self._finished:
            return
        if self._layer.editing:
            self._repaint_marks(self._layer.edit_to(point))
            self._repaint_marks(self._layer.end_edit())
            return
        if self._layer.erasing:
            count = len(self._layer.marks)
            self._repaint_marks(self._layer.erase_to(point))
            self._layer.end_erase()
            self._repaint_marks(None)       # 되돌릴 것이 생겼으면 알림
            self._marks_counted(count)
            return
        if self._layer.drawing:
            count = len(self._layer.marks)
            self._repaint_marks(self._layer.release(point))
            self._marks_counted(count)
            return
        if self._drag is None:
            return
        try:
            self._move(point)
        finally:
            self._drag = None

    def _double_click(self, index: int, point: Tuple[int, int], button) -> None:
        """옮기기 도구면 틀 안 왼쪽 더블클릭 → 복사. 그 밖(그리기 도구 포함)은 누름과 같음 (둘째 누름이 이 이벤트로만 오므로)."""
        if self._finished:
            return
        if button == Qt.LeftButton:
            self._finish_missed_release()     # 놓음을 잃고 둘째 누름이 더블클릭으로만 온 경우 — 끌기를 끝낸 뒤 복사·누름
        if (button == Qt.LeftButton and self._layer.style.tool == "move" and self.screens[index] == self._spec
                and sr.hit_test(self._rect, point) == "move"):
            self._copy()
            return
        self._press(index, point, button)

    # 키 --------------------------------------------------------------------
    def _key(self, event) -> None:
        if self._finished or event.isAutoRepeat():
            return
        k, text = event.key(), event.text()
        modifiers = event.modifiers()
        if int(modifiers) == int(Qt.ControlModifier) and k == Qt.Key_Z:
            self.undo()     # Ctrl+Z (Mac은 ⌘Z — Qt의 ControlModifier)
            return
        if modifiers & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier):
            return      # Ctrl·Alt·Meta와 함께면 아무것도 안 함 (메인 창의 단축키 규칙과 같음) — Shift·키패드는 됨
        if k in DELETE_KEYS:
            if not int(modifiers) & ~int(Qt.KeypadModifier):     # 수식 키 없이만 (Shift+Delete도 아님)
                self.delete_selected()
            return
        if k in COPY_KEYS or text in COPY_TEXTS:
            self._copy()
        elif k == Qt.Key_Escape:
            if self._layer.drawing or self._layer.editing or self._layer.erasing:
                self._discard_stroke()
            else:
                self._cancel("esc")
        elif k in TOOL_KEYS or text in sm.KEY_TOOLS:
            self.set_tool(TOOL_KEYS[k] if k in TOOL_KEYS else sm.KEY_TOOLS[text])
        elif k in PENCIL_KEYS or text in PENCIL_TEXTS:
            self.set_tool("pencil")
        elif k in ERASER_KEYS or text in ERASER_TEXTS:
            self.set_tool("eraser")
        elif k in RESET_KEYS or text in RESET_TEXTS:
            self.request_reset()

    # 그리기 ----------------------------------------------------------------
    def _repaint(self, rect: Optional[sr.Rect] = None) -> None:
        """rect(전역)가 있으면 틀이 있는 화면의 창에서 그 부분만, 없으면 모든 창 전부."""
        if rect is not None:
            if not self._overlays:
                return
            overlay = self._overlays[self._screen_index(self._spec)]
            if not sip.isdeleted(overlay):
                gx, gy = self._spec.geometry[:2]
                x, y, w, h = rect
                overlay.update(QRect(x - gx, y - gy, w, h))
            return
        for overlay in self._overlays:
            if not sip.isdeleted(overlay):
                overlay.update()

    def _repaint_marks(self, rect: Optional[sr.Rect]) -> None:
        """MarkLayer가 돌려준 다시 그릴 사각형 — None(바뀐 것 없음)이면 그리지 않음. 그 뒤 되돌릴 것·고른 것이 바뀌었으면 알림
        (표시 층을 바꾸는 길은 모두 이 함수를 지남)."""
        if rect is not None:
            self._repaint(rect)
        self._emit_layer_state()

    def _emit_layer_state(self) -> None:
        can_undo, selected = self._layer.can_undo, self._layer.selected
        if can_undo != self._seen_can_undo:
            self._seen_can_undo = can_undo
            self.undoChanged.emit(can_undo)
        if selected != self._seen_selected:
            self._seen_selected = selected
            self.selectionChanged.emit(selected)

    def _paint(self, index: int, painter: QPainter, width: int, height: int, area: Optional[sr.Rect] = None) -> None:
        """area = 다시 그릴 전역 사각형(없으면 전부) — 표시는 거기 닿는 것만 그림(덮개·틀·손잡이·동그라미는 그대로)."""
        painter.setCompositionMode(QPainter.CompositionMode_Source)
        painter.fillRect(0, 0, width, height, DIM)
        if self.screens[index] != self._spec:
            return
        gx, gy = self._spec.geometry[:2]
        x, y, w, h = self._rect
        lx, ly = x - gx, y - gy
        painter.fillRect(lx, ly, w, h, INSIDE)
        painter.setCompositionMode(QPainter.CompositionMode_SourceOver)
        self._layer.paint(painter, (gx, gy), self._rect, area)
        if self._ring is not None:
            markup.paint_eraser_ring(painter, self._ring, sm.ERASE_RADIUS[self._layer.style.width], (gx, gy))
        painter.setPen(QPen(QColor(255, 255, 255), 1))
        painter.setBrush(Qt.NoBrush)
        painter.drawRect(lx, ly, w - 1, h - 1)
        half = HANDLE_SIZE // 2
        for cx, cy in _handle_points((lx, ly, w, h)):
            painter.fillRect(cx - half, cy - half, HANDLE_SIZE, HANDLE_SIZE, QColor(255, 255, 255))

    # 도구 줄 ---------------------------------------------------------------
    def _make_toolbar(self) -> None:
        bar = screenshot_toolbar.MarkToolbar(self._overlays[self._screen_index(self._spec)])
        bar.set_style(self._layer.style)
        bar.set_can_undo(self._layer.can_undo)
        bar.set_has_selection(self._layer.selected is not None)
        bar.toolChosen.connect(self._bar_tool)
        bar.colorChosen.connect(self._bar_color)
        bar.widthChosen.connect(self._bar_width)
        bar.undoRequested.connect(self._bar_undo)
        bar.deleteRequested.connect(self._bar_delete)
        bar.pointerEntered.connect(self._bar_pointer_entered)
        bar.resetRequested.connect(self._bar_reset)
        bar.copyRequested.connect(self._bar_copy)
        bar.cancelRequested.connect(self._bar_cancel)
        self.styleChanged.connect(bar.set_style)
        self.undoChanged.connect(self._bar_can_undo)
        self.selectionChanged.connect(self._bar_selection)
        self._toolbar = bar
        self._place_toolbar()
        bar.show()

    def _place_toolbar(self) -> None:
        """안내 글을 맞추고 틀이 있는 화면의 창에 sm.toolbar_place 자리로 놓음 (다른 화면이면 그 창으로 옮김)."""
        bar = self._toolbar
        if bar is None or sip.isdeleted(bar) or not self._overlays:
            return
        overlay = self._overlays[self._screen_index(self._spec)]
        if sip.isdeleted(overlay):
            return
        if bar.parent() is not overlay:
            bar.setParent(overlay)      # setParent는 숨기므로 다시 보임
            bar.show()
        bar.set_hint(self.hint_text())
        bar.adjustSize()
        gx, gy, sw, sh = self._spec.geometry
        x, y, w, h = self._rect
        bar.move(*sm.toolbar_place((x - gx, y - gy, w, h), (bar.width(), bar.height()), (sw, sh), HINT_GAP))

    def _frame_changed(self) -> None:
        """틀의 자리·크기·화면이 바뀜 — 도구 줄을 다시 놓고, 새 틀 밖이 된 지우개 동그라미는 거두고, 모든 창을 다시 그림."""
        self._place_toolbar()
        if self._ring is not None and self._ring_at(self._ring) is None:
            self._ring = None
        self._repaint()

    # 도구 줄의 신호 — 신호 슬롯이라 예외를 내보내지 않음(_handler_failed: 알리고 취소)
    def _bar_tool(self, tool: str) -> None:
        try:
            self.set_tool(tool)
        except BaseException:
            self._handler_failed("도구 줄의 도구 단추를 처리하다가 오류가 났습니다")

    def _bar_color(self, color: str) -> None:
        try:
            self.set_color(color)
        except BaseException:
            self._handler_failed("도구 줄의 색 단추를 처리하다가 오류가 났습니다")

    def _bar_width(self, width: int) -> None:
        try:
            self.set_width(width)
        except BaseException:
            self._handler_failed("도구 줄의 굵기 단추를 처리하다가 오류가 났습니다")

    def _bar_undo(self) -> None:
        try:
            self.undo()
        except BaseException:
            self._handler_failed("도구 줄의 되돌리기 단추를 처리하다가 오류가 났습니다")

    def _bar_delete(self) -> None:
        try:
            self.delete_selected()
        except BaseException:
            self._handler_failed("도구 줄의 지우기 단추를 처리하다가 오류가 났습니다")

    def _bar_pointer_entered(self) -> None:
        """포인터가 도구 줄 위로 — 지우개 동그라미를 거둠 (도구 줄이 움직임을 삼켜 틀 창은 그 뒤 움직임을 못 받음)."""
        try:
            self._set_ring(None)
        except BaseException:
            self._handler_failed("도구 줄에 들어온 포인터를 처리하다가 오류가 났습니다")

    def _bar_can_undo(self, can_undo: bool) -> None:
        """undoChanged → 되돌리기 단추의 켜짐."""
        try:
            bar = self._toolbar
            if bar is not None and not sip.isdeleted(bar):
                bar.set_can_undo(can_undo)
        except BaseException:
            self._handler_failed("도구 줄의 되돌리기 단추를 맞추다가 오류가 났습니다")

    def _bar_selection(self, selected) -> None:
        """selectionChanged → 휴지통 단추의 켜짐."""
        try:
            bar = self._toolbar
            if bar is not None and not sip.isdeleted(bar):
                bar.set_has_selection(selected is not None)
        except BaseException:
            self._handler_failed("도구 줄의 지우기 단추를 맞추다가 오류가 났습니다")

    def _bar_reset(self) -> None:
        try:
            self.request_reset()
        except BaseException:
            self._handler_failed("도구 줄의 영상에 맞춤 단추를 처리하다가 오류가 났습니다")

    def _bar_copy(self) -> None:
        try:
            self.request_copy()
        except BaseException:
            self._handler_failed("도구 줄의 복사 단추를 처리하다가 오류가 났습니다")

    def _bar_cancel(self) -> None:
        try:
            self.request_cancel()
        except BaseException:
            self._handler_failed("도구 줄의 취소 단추를 처리하다가 오류가 났습니다")
