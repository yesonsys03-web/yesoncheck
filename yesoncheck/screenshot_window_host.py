"""스크린샷 틀을 플레이어 창 안에 그리는 그릇 (Windows) — 토글·상수와 그릇 위젯 WindowHost. 고르기 규칙은 screenshot_rules.

WindowHost는 플레이어 창의 평범한 자식 위젯(네이티브 창이 아님) — 창과 같은 그림에 그려짐: 따로 된 틀 창은 창을 옮기거나 크기를 바꿀 때
뒤따라오느라 시차가 보였고(Windows), 그것을 없애려는 그릇.
자리는 틀의 잡는 자리 바깥 사각형을 창 안쪽으로 자른 것이고, 마우스는 마스크(잡는 자리 = sr.catch_rects)만 받음 — 그 밖의 클릭은 밑의 위젯으로.
배경을 칠하지 않아 틀 안은 밑의 영상 그대로이고, 틀(표시·테두리·손잡이)은 틀의 _paint_frame이 그림.

틀은 오리 타이핑으로만 부름(_press·_move·_hover·_release·_double_click·_pointer_left·_key·_paint_frame·_handler_failed) —
이 모듈은 screenshot_frame을 import하지 않음(틀이 이 그릇을 만들어 쓰는 쪽 — 반대로 부르면 순환). 입력 처리기는 따로 된 틀 창과 한 벌
(screenshot_holder_input.HolderInput).
"""

import sys
from typing import List, Mapping, Optional, Sequence, Tuple

from PyQt5.QtCore import QPoint, Qt
from PyQt5.QtGui import QGuiApplication, QPainter, QRegion
from PyQt5.QtWidgets import QWidget

from . import screenshot_rules as sr
from .screenshot_holder_input import HolderInput

ENV = "YESONCHECK_SHOT_HOST"
FAR_MASK = (-10, -10, 1, 1)                 # 비운 그릇의 마스크 — 위젯 밖의 한 점(빈 영역 QRegion()은 마스크를 없애 위젯 전체가 마우스를 받음)
OBJECT_NAME = "screenshotWindowHost"


def shot_host_mode(env: Mapping[str, str]) -> str:
    """YESONCHECK_SHOT_HOST — 없거나 비면 auto, 대소문자 무시, auto|overlay 밖의 값은 ValueError (조용한 폴백 없음)."""
    value = env.get(ENV, "")
    if value == "":
        return "auto"
    if value.lower() in sr.HOST_MODES:
        return value.lower()
    raise ValueError(f"{ENV}는 auto 또는 overlay여야 합니다: {value!r}")


def uses_window_host(platform: Optional[str] = None, qpa: Optional[str] = None) -> bool:
    """틀을 창 안 위젯으로 그릴 길을 쓸지 — Windows의 진짜 화면(windows)에서만. 인자를 주지 않으면 지금 값."""
    platform = sys.platform if platform is None else platform
    if platform != "win32":
        return False
    qpa = QGuiApplication.platformName() if qpa is None else qpa
    return qpa == "windows"


def client_rect(window: QWidget) -> sr.Rect:
    """창 안쪽 사각형(전역) — 창 (0, 0)의 전역 자리 + 창 크기. 창 안 위젯이 잘리는 사각형(WindowHost.fit — 부모 창)이자 틀이 그릇을 고르는
    재료의 client(player_screenshot._screenshot_host_materials — 규칙이 '틀이 창 안인가'를 보는 사각형): 둘이 늘 같은 사각형이게 한 곳에서 셈."""
    o = window.mapToGlobal(QPoint(0, 0))
    return (o.x(), o.y(), window.width(), window.height())


class WindowHost(HolderInput, QWidget):
    """틀을 든 창 안 그릇 — parent(플레이어 창)의 자식 위젯. 숨긴 채 만들어지고, 부른 쪽(틀)이 fit 뒤 show.

    마우스·키는 HolderInput이 틀에 넘김(전역 점 = origin() + 이벤트 자리), 휠·오른쪽 클릭 메뉴·Tab은 삼켜 밑의 영상·플레이어로 가지 않게.
    도구 줄·잠깐 글은 이 위젯의 자식이 아니라 같은 창의 형제(마스크 밖이라 자식이면 안 보임) — stack_ok·raise_stack·hide_with가 함께 다룸."""

    def __init__(self, frame, parent: QWidget):
        super().__init__(parent)
        self._frame = frame
        self._pressed = False
        self._empty = False
        self._fitted: Optional[Tuple[sr.Rect, QRegion]] = None     # 마지막으로 적용한 (부모 기준 자리, 마스크)
        self.setObjectName(OBJECT_NAME)
        self.setFocusPolicy(Qt.ClickFocus)
        self.setAcceptDrops(False)
        self.setAutoFillBackground(False)
        self.setAttribute(Qt.WA_NoSystemBackground)     # 배경을 칠하지 않음 — 틀 안은 밑의 영상 그대로 (WA_StyledBackground도 켜지 않음: 테마 시트의 배경이 덮지 않게)
        self.hide()                                     # 아직 안 보이는 창의 자식이어도 창과 함께 저절로 보이지 않게

    @property
    def pressed(self) -> bool:
        """왼쪽 누름을 받아 아직 놓음을 받지 않음."""
        return self._pressed

    @property
    def is_empty(self) -> bool:
        """비움(empty) 뒤 다음 fit 전."""
        return self._empty

    def origin(self) -> Tuple[int, int]:
        """이 위젯 (0, 0)의 전역 자리 — 입력과 그리기가 같은 원점을 씀."""
        point = self.mapToGlobal(QPoint(0, 0))
        return (point.x(), point.y())

    def fit(self, rect: sr.Rect) -> bool:
        """자리·마스크를 틀(전역 rect)에 맞춤 — 자리는 잡는 자리 바깥 사각형을 창 안쪽으로 자른 것(sr.host_bounds), 마스크는 잡는 자리(sr.catch_rects)의
        그 안쪽 몫(창 가장자리의 손잡이는 안쪽 몫만). 바뀐 것이 있거나 비운 뒤면 적용하고 다시 그리게 한 뒤 True, 같으면 아무것도 안 하고 False.
        틀이 창 안쪽과 안 만나면 sr.host_bounds의 ValueError가 그대로, 바깥 사각형만 만나고 잡는 자리는 창 안에 하나도 없어도(손잡이 사이의 빈 곳)
        ValueError — 빈 마스크는 Qt가 '마스크 없음'으로 읽어 위젯 전체가 클릭을 잡게 됨. 어느 쪽이든 아무것도 바꾸지 않음(창 안일 때만 부름)."""
        client = client_rect(self.parentWidget())
        bx, by, bw, bh = sr.host_bounds(rect, client)
        place = (bx - client[0], by - client[1], bw, bh)
        mask = QRegion()
        for x, y, w, h in sr.catch_rects(rect):
            mask = mask.united(QRegion(x - bx, y - by, w, h))
        mask = mask.intersected(QRegion(0, 0, bw, bh))
        if mask.isEmpty():
            raise ValueError(f"잡는 자리가 창 안쪽에 하나도 없습니다: 틀 {rect}, 창 안쪽 {client}")
        if not self._empty and self._fitted == (place, mask):
            return False
        self.setGeometry(*place)
        self.setMask(mask)
        self._fitted = (place, mask)
        self._empty = False
        self.update()
        return True

    def empty(self) -> None:
        """마우스를 받는 자리를 없앰(자리는 그대로) — 누르는 중이던 누름은 놓을 때까지 이 위젯이 받고, 그 뒤 클릭은 밑으로. 다음 fit이 되돌림."""
        self.setMask(QRegion(*FAR_MASK))
        self._empty = True

    def forget_press(self) -> None:
        """놓음을 잃은 누름을 잊음(펜 드라이버 등 — 틀이 다음 누름에서 부름)."""
        self._pressed = False

    def _stack(self) -> List[QWidget]:
        """부모의 창 아닌 QWidget 자식들(이 위젯 포함) — 쌓인 차례(뒤가 위)."""
        return [child for child in self.parentWidget().children() if isinstance(child, QWidget) and not child.isWindow()]

    def stack_ok(self, widgets: Sequence[QWidget]) -> bool:
        """이 위젯과 widgets가 그 차례로 부모의 자식 위젯들 맨 위에 쌓여 있는가."""
        want = [self, *widgets]
        top = self._stack()[-len(want):]
        return len(top) == len(want) and all(have is wanted for have, wanted in zip(top, want))

    def raise_stack(self, widgets: Sequence[QWidget]) -> None:
        """이 위젯을 맨 위로, 그 위에 widgets를 차례로."""
        self.raise_()
        for widget in widgets:
            widget.raise_()

    def hide_with(self, widgets: Sequence[QWidget], repaint: bool) -> None:
        """이 위젯과 widgets(같은 부모의 형제 — 도구 줄·잠깐 글)를 숨김. 포커스가 그 안에 있으면 먼저 부모 창으로 옮김 — 그대로 숨기면 포커스가
        숨은 이 위젯에 남거나(Tab을 막아 두어 Qt가 옮기지 못함) 형제의 것은 Qt가 창의 다음 칸으로 넘김. 포커스는 재생 창이 기억하는 칸
        (window().focusWidget())으로 봄 — 다른 창(물음 창·다른 앱)이 앞에 있으면 앱의 포커스 위젯은 None이거나 그 창의 것이지만, 재생 창이 다시 앞에
        오면 키는 이 칸으로 감. repaint면 보이던 것들의 옛 자리(부모 기준 geometry)를 부모가 바로 다시 그림(찍기 전에 틀이 그림에서 사라지게)."""
        parent = self.parentWidget()
        group = [self, *widgets]
        focus = parent.window().focusWidget()
        if focus is not None and any(focus is widget or widget.isAncestorOf(focus) for widget in group):
            parent.setFocus()
        old = QRegion()
        for widget in group:
            if widget.isVisible():
                old = old.united(QRegion(widget.geometry()))
        for widget in group:
            widget.hide()
        if repaint:
            parent.repaint(old)

    def _global(self, event) -> Tuple[int, int]:
        ox, oy = self.origin()
        return (ox + event.x(), oy + event.y())

    def _input_pressed(self, button) -> None:
        """HolderInput이 틀의 _press·_double_click이 돌아온 뒤 부름 — 놓음을 잃은 뒤의 새 누름에서 틀이 옛 누름을 정리(forget_press)해도
        지금 누름은 지워지지 않음. 그 정리가 이 위젯을 숨겼으면(따로 된 창으로 바뀜) 이 누름은 적지 않음 — 숨은 위젯의 누름이 남으면 창 안으로
        돌아올 때 포커스를 옮기지 않고 다음에 나갈 때 숨지 않고 비우기만 함."""
        if button == Qt.LeftButton and self.isVisible():
            self._pressed = True

    def _input_releasing(self, button) -> None:
        """HolderInput이 틀의 _release 전에 부름 — 틀이 놓음을 처리할 때는 이미 누르는 중이 아님."""
        if button == Qt.LeftButton:
            self._pressed = False

    def focusNextPrevChild(self, next_child: bool) -> bool:
        """Tab·Shift+Tab으로 포커스가 플레이어의 다른 칸으로 가지 않음 — 그 키도 보통 키 누름으로 틀에."""
        return False

    def wheelEvent(self, event):
        event.accept()      # 삼킴 — 틀 위의 휠이 밑의 영상(프레임 이동·줌)으로 가지 않게

    def contextMenuEvent(self, event):
        event.accept()      # 삼킴 — 오른쪽 클릭은 틀이 놓을 때 처리(수정 문구 메뉴); 플레이어의 우클릭 메뉴가 뜨지 않게

    def paintEvent(self, event):
        try:
            painter = QPainter(self)
            try:
                r = event.rect()
                ox, oy = self.origin()
                area = (r.x() + ox, r.y() + oy, r.width(), r.height())      # 다시 그릴 사각형(전역) — 닿는 표시만 그림
                self._frame._paint_frame(painter, (ox, oy), area)
            finally:
                painter.end()
        except BaseException:
            self._frame._handler_failed("틀의 그리기를 처리하다가 오류가 났습니다")
