"""스크린샷 틀 안의 도구 줄 (MarkToolbar) — 도구 일곱·색 다섯·굵기 셋·되돌리기·지우기·영상에 맞춤·끌기·저장·복사·닫기 (Esc) + 끝의
그림 크기, 그리고 도구 줄 옆에 잠깐 뜨는 글(복사됨·저장됨·끌기 안내 — 따로 된 라벨).

틀 너비에 맞춰 여러 줄(설계 §7.10 — 사용자 결정 '틀 너비에 맞춰 여러 줄'): 단추 크기는 그대로, 묶음(도구·색·굵기·동작·크기 글) 사이에서
먼저 접고 한 묶음이 혼자 더 넓을 때만 그 안에서 접음, 많아야 세 줄(sm.toolbar_layout). 자리는 레이아웃 없이 직접(_relayout — setGeometry),
너비 한도는 틀이 놓을 때마다 fit_width(틀 너비)로 줌. 넉넉한 틀이면 예전처럼 한 줄이고, 틀보다 넓지 않음(세 줄에도 안 드는 좁은 틀만 예외).

단추를 누르면 신호만 냄(틀이 잇음 — screenshot_frame). 테마를 따르지 않음(임의의 화면 위에 뜸): 어두운 반투명 바탕, 밝은 고정색 아이콘.
잠깐 글은 도구 줄의 자식이 아니라 도구 줄과 같은 부모의 자식(_NoteLabel — 그 부모는 따로 된 틀 창에서는 그 틀 창, Windows 창 안 그릇에서는
플레이어 창: 설계 §7.11.3) — 도구 줄의 폭·자리에 끼지 않아 글이 뜨고 지는 동안 단추가 화면 위
그 자리 그대로다(최종 리뷰 M-2: 예전에는 글이 크기 글 자리를 넓혀 화면 오른쪽 끝에 맞춘 도구 줄이 왼쪽으로 밀렸음). 놓는 자리는
place_note(sm.note_place — 같은 줄 오른쪽·왼쪽, 아래, 위), 화면보다 넓은 글은 여러 줄로.
"""

import sys
from typing import Optional, Tuple

from PyQt5.QtCore import QPointF, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QColor, QFontMetrics, QIcon, QPainter, QPen, QPixmap
from PyQt5.QtWidgets import QButtonGroup, QLabel, QToolButton, QWidget

from yesoncheck import screenshot_marks as sm
from yesoncheck import transport_icons
from yesoncheck import ui_text

BAR_BACKGROUND = QColor(0, 0, 0, 200)   # 도구 줄 바탕 — 예전 안내 상자와 같은 어두운 반투명
BAR_ICON_COLOR = "#f0f0f0"              # 아이콘·글자 — 밝은 고정색 (테마 무관)
BAR_ICON_SIZE = 18
DISABLED_OPACITY = 0.35                 # 꺼진 단추 그림의 불투명도
COPIED_NOTE_MS = 1500                   # 잠깐 글(복사됨·저장됨·끌기 안내)이 떠 있는 시간
SAVED_NOTE_MS = 3000
DRAG_NOTE_MS = 1500
GROUP_GAP = 5                           # 도구·색·굵기·동작·크기 글 묶음 사이 (같은 줄에서)
ROW_SPACING = 0                         # 묶음 안 항목 사이·줄 사이
BAR_MARGINS = (3, 2)                    # 도구 줄 안쪽 여백 (좌우, 위아래)
NOTE_GAP = 0                            # 도구 줄과 잠깐 글 사이 — 같은 바탕이라 붙여 두면 한 줄처럼 보임
TOOL_ICONS = {"move": "move", "pencil": "annotate", "rect": "rect", "ellipse": "ellipse", "line": "line", "arrow": "arrow",
              "eraser": "eraser"}
COLOR_TIPS = ("annot.color.red", "annot.color.yellow", "annot.color.green", "annot.color.sky", "annot.color.white")
BAR_STYLE = f"""
QWidget#shotToolbar {{ background-color: rgba({BAR_BACKGROUND.red()}, {BAR_BACKGROUND.green()}, {BAR_BACKGROUND.blue()}, {BAR_BACKGROUND.alpha()}); }}
QToolButton {{ background: transparent; border: 1px solid transparent; border-radius: 3px; padding: 1px; margin: 0px; }}
QToolButton:hover {{ background: rgba(255, 255, 255, 40); }}
QToolButton:checked {{ background: rgba(255, 255, 255, 70); border-color: {BAR_ICON_COLOR}; }}
QLabel#shotHint {{ color: {BAR_ICON_COLOR}; background: transparent; padding: 0px 4px; }}
"""
NOTE_STYLE = f"""
QLabel#shotNote {{ color: {BAR_ICON_COLOR}; padding: 0px 4px;
  background-color: rgba({BAR_BACKGROUND.red()}, {BAR_BACKGROUND.green()}, {BAR_BACKGROUND.blue()}, {BAR_BACKGROUND.alpha()}); }}
"""


def _swatch_icon(color: str) -> QIcon:
    """색 단추 — 그 색으로 채운 원 + 밝은 테두리 (흰색도 어두운 바탕에서 보이게)."""
    pix = QPixmap(round(BAR_ICON_SIZE * transport_icons.ICON_DPR), round(BAR_ICON_SIZE * transport_icons.ICON_DPR))
    pix.setDevicePixelRatio(transport_icons.ICON_DPR)
    pix.fill(Qt.transparent)
    painter = QPainter(pix)
    try:
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor(BAR_ICON_COLOR), 1.0))
        painter.setBrush(QColor(color))
        painter.drawEllipse(QPointF(BAR_ICON_SIZE / 2, BAR_ICON_SIZE / 2), 6.5, 6.5)
    finally:
        painter.end()
    return QIcon(pix)


def _width_icon(width: int) -> QIcon:
    """굵기 단추 — 그 굵기(논리 px)의 가로 막대."""
    pix = QPixmap(round(BAR_ICON_SIZE * transport_icons.ICON_DPR), round(BAR_ICON_SIZE * transport_icons.ICON_DPR))
    pix.setDevicePixelRatio(transport_icons.ICON_DPR)
    pix.fill(Qt.transparent)
    painter = QPainter(pix)
    try:
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(BAR_ICON_COLOR))
        painter.drawRoundedRect(QRectF(2, (BAR_ICON_SIZE - width) / 2, BAR_ICON_SIZE - 4, width), width / 2, width / 2)
    finally:
        painter.end()
    return QIcon(pix)


def _wrap_to_width(text: str, metrics: QFontMetrics, width: int) -> str:
    """text를 글자 단위로 끊어 줄마다 width(px) 안에 들게 (파일 이름에는 띄어쓰기가 없을 수 있어 낱말 단위로는 못 끊음)."""
    lines, line = [], ""
    for ch in text:
        if line and metrics.horizontalAdvance(line + ch) > width:
            lines.append(line)
            line = ch
        else:
            line += ch
    lines.append(line)
    return "\n".join(lines)


class _NoteLabel(QLabel):
    """도구 줄 옆의 잠깐 글 — 도구 줄과 같은 부모(따로 된 틀 창, 창 안 그릇에서는 플레이어 창)의 자식이지만 도구 줄처럼 그 위의 마우스를 삼킴
    (받지 않으면 Qt가 부모로 넘김 — 틀 창이면 표시·틀 끌기·취소를 시작하고, 플레이어 창이면 플레이어가 받음), 포인터가 들어오면 entered
    (도구 줄의 pointerEntered로 — 틀이 지우개 동그라미를 거둠)."""

    entered = pyqtSignal()

    def enterEvent(self, event):
        self.entered.emit()

    def mousePressEvent(self, event):
        event.accept()

    def mouseMoveEvent(self, event):
        event.accept()

    def mouseReleaseEvent(self, event):
        event.accept()

    def mouseDoubleClickEvent(self, event):
        event.accept()

    def contextMenuEvent(self, event):
        event.accept()

    def wheelEvent(self, event):
        event.accept()


class MarkToolbar(QWidget):
    """틀의 도구 줄 — 도구 일곱·색 다섯·굵기 셋·되돌리기·지우기(고른 표시)·영상에 맞춤·끌기·저장·복사·닫기 + 오른쪽 끝의 그림 크기 글,
    그리고 옆의 잠깐 글(note_label — 도구 줄과 같은 부모의 자식, 모듈 설명). 부모는 틀이 정함: 따로 된 틀 창에서는 그 틀 창의 자식, Windows
    창 안 그릇에서는 플레이어 창의 자식(창 안 위젯의 형제 — 설계 §7.11.3), 그릇·화면이 바뀌면 reparent로 옮김.

    단추는 포커스를 가져가지 않음(키는 늘 틀을 든 그릇 — 틀 창이나 창 안 위젯 — 으로). 도구 줄·잠깐 글 위의 마우스(빈 곳·라벨·단추의 오른쪽
    클릭)는 여기서 삼킴 — 부모로 넘어가 틀 창의 표시·틀 끌기·취소를 일으키거나(따로 된 창) 플레이어 창에 닿지 않게(창 안 그릇).
    set_style은 신호를 내지 않음."""

    toolChosen = pyqtSignal(str)
    colorChosen = pyqtSignal(str)
    widthChosen = pyqtSignal(int)
    undoRequested = pyqtSignal()
    deleteRequested = pyqtSignal()
    resetRequested = pyqtSignal()
    dragPressed = pyqtSignal()          # 끌기 단추를 '누를 때' — 끌기는 마우스 단추가 눌린 채 시작해야 함
    saveRequested = pyqtSignal()
    noteChanged = pyqtSignal()          # 잠깐 글이 뜨거나 끝남 — 틀이 place_note로 그 자리를 정함 (도구 줄 자신은 그대로)
    copyRequested = pyqtSignal()
    cancelRequested = pyqtSignal()
    pointerEntered = pyqtSignal()       # 포인터가 도구 줄 위로 들어옴 — 틀이 지우개 동그라미를 거둠 (도구 줄이 움직임을 삼키므로)

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setFocusPolicy(Qt.NoFocus)
        self.setObjectName("shotToolbar")
        self.setAttribute(Qt.WA_StyledBackground, True)     # 시트의 바탕을 이 위젯에도 칠함
        self.setStyleSheet(BAR_STYLE)
        self._tools = QButtonGroup(self)
        self._colors = QButtonGroup(self)
        self._widths = QButtonGroup(self)
        tools, colors, widths = [], [], []
        for tool in sm.TOOLS:
            b = self._button(f"shotTool_{tool}", transport_icons.icon(TOOL_ICONS[tool], QColor(BAR_ICON_COLOR), BAR_ICON_SIZE),
                             ui_text.text(f"shot.tool.{tool}"), checkable=True)
            b.setProperty("shotValue", tool)
            self._tools.addButton(b)
            tools.append(b)
        for i, color in enumerate(sm.COLORS):
            b = self._button(f"shotColor_{i}", _swatch_icon(color), ui_text.text(COLOR_TIPS[i]), checkable=True)
            b.setProperty("shotValue", color)
            self._colors.addButton(b)
            colors.append(b)
        for width in sm.WIDTHS:
            b = self._button(f"shotWidth_{width}", _width_icon(width), ui_text.text("shot.width", width=width), checkable=True)
            b.setProperty("shotValue", width)
            self._widths.addButton(b)
            widths.append(b)
        self._undo = self._button("shotUndo", self._icon("undo"), ui_text.text("shot.undo"))
        self._undo.setEnabled(False)
        self._undo.clicked.connect(self.undoRequested)
        self._delete = self._button("shotDelete", self._icon("trash"), ui_text.text("shot.delete"))
        self._delete.setEnabled(False)
        self._delete.clicked.connect(self.deleteRequested)
        reset = self._button("shotReset", self._icon("frame"), ui_text.text("shot.reset"))
        reset.clicked.connect(self.resetRequested)
        self._drag = self._button("shotDrag", self._icon("drag"), ui_text.text("shot.drag"))
        self._drag.pressed.connect(self.dragPressed)
        self._save = self._button("shotSave", self._icon("save"), "")
        self._save.clicked.connect(self.saveRequested)
        self.set_save_folder("")
        copy = self._button("shotCopy", self._icon("check"), ui_text.text("shot.copy"))
        copy.clicked.connect(self.copyRequested)
        cancel = self._button("shotCancel", self._icon("close"), ui_text.text("shot.cancel"))
        cancel.clicked.connect(self.cancelRequested)
        self._hint = QLabel(self)
        self._hint.setObjectName("shotHint")
        self._hint.setFocusPolicy(Qt.NoFocus)
        actions = [self._undo, self._delete, reset, self._drag, self._save, copy, cancel]
        self._groups = (tools, colors, widths, actions, [self._hint])     # 접는 묶음 — 이 차례로 놓음 (sm.toolbar_layout)
        self._width_limit: Optional[int] = None     # fit_width로 받은 너비 — None이면 한 줄
        self._size = QSize()
        self._row_height = 0                        # 한 줄 도구 줄의 높이(첫 줄 + 위아래 여백) — 잠깐 글의 높이
        self._note = _NoteLabel(parent)     # 도구 줄의 자식이 아님 — 폭·자리에 끼지 않게 (모듈 설명)
        self._note.setObjectName("shotNote")
        self._note.setStyleSheet(NOTE_STYLE)
        self._note.setAttribute(Qt.WA_StyledBackground, True)
        self._note.setTextFormat(Qt.PlainText)      # 파일 이름의 < > 를 서식으로 읽지 않게
        self._note.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self._note.setFocusPolicy(Qt.NoFocus)
        self._note.entered.connect(self.pointerEntered)
        self._note.hide()
        self._note_text = ""
        self._note_timer = QTimer(self)
        self._note_timer.setSingleShot(True)
        self._note_timer.timeout.connect(self._note_ended)
        self._tools.buttonClicked.connect(self._tool_clicked)
        self._colors.buttonClicked.connect(self._color_clicked)
        self._widths.buttonClicked.connect(self._width_clicked)
        self._relayout()

    @staticmethod
    def _icon(kind: str) -> QIcon:
        """밝은 고정색 그림 + 꺼진 상태의 흐린 그림(Qt가 만드는 비활성 그림은 밝은 색 근처라 켜진 것과 구별이 안 됨)."""
        icon = transport_icons.icon(kind, QColor(BAR_ICON_COLOR), BAR_ICON_SIZE)
        solid = transport_icons.pixmap(kind, QColor(BAR_ICON_COLOR), BAR_ICON_SIZE, transport_icons.ICON_DPR)
        dim = QPixmap(solid.size())
        dim.setDevicePixelRatio(solid.devicePixelRatio())
        dim.fill(Qt.transparent)
        painter = QPainter(dim)
        try:
            painter.setOpacity(DISABLED_OPACITY)    # 다 그린 그림을 한꺼번에 흐리게 — 겹친 획이 더 진해지지 않음
            painter.drawPixmap(0, 0, solid)
        finally:
            painter.end()
        icon.addPixmap(dim, QIcon.Disabled)
        return icon

    def _button(self, name: str, icon: QIcon, tip: str, checkable: bool = False) -> QToolButton:
        b = QToolButton(self)
        b.setObjectName(name)
        b.setIcon(icon)
        b.setIconSize(QSize(BAR_ICON_SIZE, BAR_ICON_SIZE))
        b.setToolTip(tip)
        b.setFocusPolicy(Qt.NoFocus)
        b.setCheckable(checkable)
        b.setAutoRaise(True)
        return b

    # 단추 → 신호
    def _tool_clicked(self, button) -> None:
        self.toolChosen.emit(button.property("shotValue"))

    def _color_clicked(self, button) -> None:
        self.colorChosen.emit(button.property("shotValue"))

    def _width_clicked(self, button) -> None:
        self.widthChosen.emit(int(button.property("shotValue")))

    # 틀 → 모양
    def set_style(self, style: sm.Style) -> None:
        """눌린 도구·고른 색·굵기를 맞춤 — 신호를 내지 않음(buttonClicked는 누를 때만)."""
        sm.check_style(style)
        for group, value in ((self._tools, style.tool), (self._colors, style.color), (self._widths, style.width)):
            for b in group.buttons():
                if b.property("shotValue") == value:
                    b.setChecked(True)

    def set_can_undo(self, can_undo: bool) -> None:
        """되돌리기 단추 — 되돌릴 것이 있을 때만 켜짐 (표시가 0이어도 지운 것을 되돌릴 수 있음)."""
        self._undo.setEnabled(bool(can_undo))

    def set_has_selection(self, selected: bool) -> None:
        """휴지통 단추 — 고른 표시가 있을 때만 켜짐."""
        self._delete.setEnabled(bool(selected))

    def set_hint(self, text: str) -> None:
        """끝의 크기 글 — 잠깐 글이 떠 있어도 그대로 바꿈 (잠깐 글은 옆의 따로 된 라벨). 글이 바뀌면 자리를 다시 정함(글 폭이 바뀜)."""
        if text != self._hint.text():
            self._hint.setText(text)
            self._relayout()

    def fit_width(self, width: int) -> None:
        """도구 줄 너비를 width(틀 너비) 안으로 접음 (sm.toolbar_layout — 한 줄에 들면 한 줄, 많아야 세 줄; 세 줄에도 안 들면 세 줄에 드는
        가장 좁은 너비라 width보다 넓음). 틀이 도구 줄을 놓을 때마다 부름."""
        self._width_limit = width
        self._relayout()

    def _relayout(self) -> None:
        """항목을 sm.toolbar_layout 자리에(여백 BAR_MARGINS 안) 놓고 도구 줄 크기를 맞춤 — 항목 크기는 각자의 sizeHint(단추 크기 그대로)."""
        mx, my = BAR_MARGINS
        items = [w for group in self._groups for w in group]
        sizes = [[(w.sizeHint().width(), w.sizeHint().height()) for w in group] for group in self._groups]
        limit = sys.maxsize if self._width_limit is None else self._width_limit - 2 * mx
        layout = sm.toolbar_layout(sizes, limit, GROUP_GAP, ROW_SPACING, sm.TOOLBAR_MAX_ROWS)
        for widget, (x, y, w, h) in zip(items, layout.rects):
            widget.setGeometry(mx + x, my + y, w, h)
        self._size = QSize(layout.size[0] + 2 * mx, layout.size[1] + 2 * my)
        self._row_height = layout.rects[0][3] + 2 * my
        self.resize(self._size)

    def sizeHint(self) -> QSize:
        """_relayout이 정한 크기 (레이아웃이 없으므로 — adjustSize도 이 크기)."""
        return QSize(self._size)

    def minimumSizeHint(self) -> QSize:
        return QSize(self._size)

    def set_save_folder(self, folder: str) -> None:
        """저장 단추의 툴팁에 저장 폴더를 보임 (틀을 열 때마다 새로 지어지므로 언어가 바뀌어도 다시 부름)."""
        self._save.setToolTip(ui_text.text("shot.save", folder=folder))

    @property
    def note_label(self) -> QLabel:
        """잠깐 글 라벨 (도구 줄과 같은 부모의 자식 — 틀 창이나, 창 안 그릇에서는 플레이어 창; 도구 줄을 다른 부모로 옮길 때 함께: reparent)."""
        return self._note

    def show_note(self, text: str, ms: int) -> None:
        """도구 줄 옆에 text를 ms 동안 — 다시 부르면 글을 바꾸고 시간을 새로 잼. 끝나면 숨김. 자리는 틀이 noteChanged를 받아 place_note로.
        도구 줄 자신이 숨겨져 있으면(isHidden — 창 안 그릇에서 찍는 동안·틀을 비운 뒤: WindowHost.hide_with가 도구 줄·잠깐 글을 숨김) 글도 보이지 않게 둠
        — 창 안에서는 글이 플레이어 창의 자식이라 보이게 하면 도구 줄 없이 글만 그 창에 뜸(2026-12-18: 복사하다 파일 쓰기에 실패해 틀을 비운
        뒤의 '복사됨'). 시간은 그대로 재므로 그 안에 도구 줄이 다시 보이면(set_shown(True)·reparent) 글도 함께 보임. 틀 창의 자식일 때는 틀 창이
        숨어도 도구 줄 자신은 숨겨진 것이 아니라 예전 그대로(부모 창과 함께 안 보이다가 함께 보임)."""
        self._note_text = text
        self._note.setText(text)
        self._note.setVisible(not self.isHidden())
        self._note_timer.start(ms)
        self.noteChanged.emit()

    def _note_ended(self) -> None:
        self._note.hide()
        self._note_text = ""
        self.noteChanged.emit()

    def reparent(self, parent: QWidget) -> None:
        """도구 줄과 잠깐 글을 다른 부모로 옮김 — 다른 화면의 틀 창으로, 또는 그릇이 바뀔 때 틀 창 ↔ 플레이어 창(창 안 그릇)
        (setParent는 숨기므로 도구 줄은 다시 보이고, 잠깐 글은 떠 있을 때만)."""
        self.setParent(parent)
        self.show()
        self._note.setParent(parent)
        self._note.setVisible(self._note_timer.isActive())

    def set_shown(self, visible: bool) -> None:
        """도구 줄과 잠깐 글을 함께 보이거나 숨김 — 보일 때 잠깐 글은 떠 있을 때만(타이머가 도는 동안). 플레이어 창의 자식일 때(창 안 그릇)
        틀이 숨었다 다시 보일 때 씀: 틀 창의 자식이면 그 창과 함께 숨고 보이지만, 플레이어 창의 자식은 따로 보여야 함."""
        self.setVisible(visible)
        self._note.setVisible(visible and self._note_timer.isActive())

    def place_note(self, screen: Tuple[int, int]) -> None:
        """떠 있는 잠깐 글을 도구 줄 옆 sm.note_place 자리에 (도구 줄을 놓은 뒤에 부를 것 — screen은 도구 줄 부모의 크기이고 자리는 그 부모
        기준: 따로 된 틀 창이면 그 화면의 크기·틀 창 지역 좌표, 창 안 그릇이면 플레이어 창 안쪽 크기·플레이어 창 좌표).
        한 줄이 그 폭보다 넓으면 그 폭에 맞춰 글자 단위로 여러 줄. 떠 있지 않으면 아무것도 안 함."""
        if not self._note_timer.isActive():
            return
        note = self._note
        note.setText(self._note_text)
        note.setMinimumHeight(self._row_height)     # 한 줄 도구 줄의 높이 — 같은 줄 옆이면 첫 줄과 한 줄처럼 보임 (여러 줄이어도)
        note.adjustSize()
        if note.width() > screen[0]:
            metrics = note.fontMetrics()
            padding = note.width() - metrics.horizontalAdvance(self._note_text)
            note.setText(_wrap_to_width(self._note_text, metrics, screen[0] - padding - 2))
            note.adjustSize()
        bar = (self.x(), self.y(), self.width(), self.height())
        note.move(*sm.note_place(bar, (note.width(), note.height()), screen, NOTE_GAP))
        note.raise_()

    def release_drag_button(self) -> None:
        """끌기가 끝난 뒤 눌린 채로 남은 끌기 단추를 놓음."""
        self._drag.setDown(False)

    def enterEvent(self, event):
        self.pointerEntered.emit()

    # 마우스 — 받아서 끝냄 (Qt는 받지 않은 마우스 이벤트를 부모 — 틀 창이나, 창 안 그릇에서는 플레이어 창 — 로 넘김)
    def mousePressEvent(self, event):
        event.accept()

    def mouseMoveEvent(self, event):
        event.accept()

    def mouseReleaseEvent(self, event):
        event.accept()

    def mouseDoubleClickEvent(self, event):
        event.accept()

    def contextMenuEvent(self, event):
        event.accept()

    def wheelEvent(self, event):
        event.accept()
