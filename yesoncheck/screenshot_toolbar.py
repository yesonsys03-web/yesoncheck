"""스크린샷 틀 안의 도구 줄 (MarkToolbar) — 도구·색 다섯·굵기 셋·되돌리기·지우기·영상에 맞춤·복사·취소 + 오른쪽 끝의 그림 크기.

단추를 누르면 신호만 냄(틀이 잇음 — screenshot_frame). 테마를 따르지 않음(임의의 화면 위에 뜸): 어두운 반투명 바탕, 밝은 고정색 아이콘.
"""

from PyQt5.QtCore import QPointF, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PyQt5.QtWidgets import QButtonGroup, QHBoxLayout, QLabel, QToolButton, QWidget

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
GROUP_GAP = 5                           # 도구·색·굵기·동작 묶음 사이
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


class MarkToolbar(QWidget):
    """틀 창 안의 도구 줄 — 도구·색 다섯·굵기 셋·되돌리기·지우기(고른 표시)·영상에 맞춤·복사·취소 + 오른쪽 끝의 그림 크기 글.

    단추는 포커스를 가져가지 않음(키는 늘 틀 창으로). 도구 줄 위의 마우스(빈 곳·라벨·단추의 오른쪽 클릭)는 여기서 삼킴
    — 부모인 틀 창으로 넘어가 표시·틀 끌기·취소를 일으키지 않게. set_style은 신호를 내지 않음."""

    toolChosen = pyqtSignal(str)
    colorChosen = pyqtSignal(str)
    widthChosen = pyqtSignal(int)
    undoRequested = pyqtSignal()
    deleteRequested = pyqtSignal()
    resetRequested = pyqtSignal()
    dragPressed = pyqtSignal()          # 끌기 단추를 '누를 때' — 끌기는 마우스 단추가 눌린 채 시작해야 함
    saveRequested = pyqtSignal()
    noteChanged = pyqtSignal()          # 오른쪽 글이 바뀌어 폭이 달라질 수 있음
    copyRequested = pyqtSignal()
    cancelRequested = pyqtSignal()
    pointerEntered = pyqtSignal()       # 포인터가 도구 줄 위로 들어옴 — 틀이 지우개 동그라미를 거둠 (도구 줄이 움직임을 삼키므로)

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setFocusPolicy(Qt.NoFocus)
        self.setObjectName("shotToolbar")
        self.setAttribute(Qt.WA_StyledBackground, True)     # 시트의 바탕을 이 위젯에도 칠함
        self.setStyleSheet(BAR_STYLE)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(3, 2, 3, 2)
        layout.setSpacing(0)
        self._tools = QButtonGroup(self)
        self._colors = QButtonGroup(self)
        self._widths = QButtonGroup(self)
        for tool in sm.TOOLS:
            b = self._button(f"shotTool_{tool}", transport_icons.icon(TOOL_ICONS[tool], QColor(BAR_ICON_COLOR), BAR_ICON_SIZE),
                             ui_text.text(f"shot.tool.{tool}"), checkable=True)
            b.setProperty("shotValue", tool)
            self._tools.addButton(b)
            layout.addWidget(b)
        layout.addSpacing(GROUP_GAP)
        for i, color in enumerate(sm.COLORS):
            b = self._button(f"shotColor_{i}", _swatch_icon(color), ui_text.text(COLOR_TIPS[i]), checkable=True)
            b.setProperty("shotValue", color)
            self._colors.addButton(b)
            layout.addWidget(b)
        layout.addSpacing(GROUP_GAP)
        for width in sm.WIDTHS:
            b = self._button(f"shotWidth_{width}", _width_icon(width), ui_text.text("shot.width", width=width), checkable=True)
            b.setProperty("shotValue", width)
            self._widths.addButton(b)
            layout.addWidget(b)
        layout.addSpacing(GROUP_GAP)
        self._undo = self._button("shotUndo", self._icon("undo"), ui_text.text("shot.undo"))
        self._undo.setEnabled(False)
        self._undo.clicked.connect(self.undoRequested)
        layout.addWidget(self._undo)
        self._delete = self._button("shotDelete", self._icon("trash"), ui_text.text("shot.delete"))
        self._delete.setEnabled(False)
        self._delete.clicked.connect(self.deleteRequested)
        layout.addWidget(self._delete)
        reset = self._button("shotReset", self._icon("frame"), ui_text.text("shot.reset"))
        reset.clicked.connect(self.resetRequested)
        layout.addWidget(reset)
        self._drag = self._button("shotDrag", self._icon("drag"), ui_text.text("shot.drag"))
        self._drag.pressed.connect(self.dragPressed)
        layout.addWidget(self._drag)
        self._save = self._button("shotSave", self._icon("save"), "")
        self._save.clicked.connect(self.saveRequested)
        layout.addWidget(self._save)
        self.set_save_folder("")
        copy = self._button("shotCopy", self._icon("check"), ui_text.text("shot.copy"))
        copy.clicked.connect(self.copyRequested)
        layout.addWidget(copy)
        cancel = self._button("shotCancel", self._icon("close"), ui_text.text("shot.cancel"))
        cancel.clicked.connect(self.cancelRequested)
        layout.addWidget(cancel)
        self._hint = QLabel(self)
        self._hint.setObjectName("shotHint")
        self._hint.setFocusPolicy(Qt.NoFocus)
        layout.addWidget(self._hint)
        self._base_hint = ""
        self._note_timer = QTimer(self)
        self._note_timer.setSingleShot(True)
        self._note_timer.timeout.connect(self._note_ended)
        self._tools.buttonClicked.connect(self._tool_clicked)
        self._colors.buttonClicked.connect(self._color_clicked)
        self._widths.buttonClicked.connect(self._width_clicked)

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
        """기본 글 — 잠깐 글이 떠 있으면 그 글이 끝난 뒤에 보임."""
        self._base_hint = text
        if not self._note_timer.isActive():
            self._hint.setText(text)

    def set_save_folder(self, folder: str) -> None:
        """저장 단추의 툴팁에 저장 폴더를 보임 (틀을 열 때마다 새로 지어지므로 언어가 바뀌어도 다시 부름)."""
        self._save.setToolTip(ui_text.text("shot.save", folder=folder))

    def show_note(self, text: str, ms: int) -> None:
        """오른쪽 글을 ms 동안 text로 바꿈 — 다시 부르면 시간을 새로 잼. 끝나면 기본 글."""
        self._hint.setText(text)
        self._note_timer.start(ms)
        self.noteChanged.emit()

    def _note_ended(self) -> None:
        self._hint.setText(self._base_hint)
        self.noteChanged.emit()

    def release_drag_button(self) -> None:
        """끌기가 끝난 뒤 눌린 채로 남은 끌기 단추를 놓음."""
        self._drag.setDown(False)

    def enterEvent(self, event):
        self.pointerEntered.emit()

    # 마우스 — 받아서 끝냄 (Qt는 받지 않은 마우스 이벤트를 부모인 틀 창으로 넘김)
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
