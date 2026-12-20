# -*- coding: utf-8 -*-
"""스크린샷 틀의 입력 믹스인 (FrameInputMixin) — 그릇(틀 창·창 안 위젯)이 넘긴 누름·움직임·놓음·더블클릭·키를 가름(틀 옮기기·크기, 표시 그리기·
고치기·지우개 동그라미), 오른쪽 놓음과 수정 문구 메뉴·직접 입력 창.

screenshot_frame을 모듈 수준에서 import하지 말 것 (순환 — 공용 이름은 screenshot_frame_common에서). 설명은 screenshot_frame의 모듈 설명.
"""

from typing import Optional, Tuple

from PyQt5 import sip
from PyQt5.QtCore import QPoint, Qt, QTimer
from PyQt5.QtWidgets import QDialog, QInputDialog, QMenu, QWidget

from yesoncheck import ui_text
from yesoncheck import screenshot_marks as sm
from yesoncheck import screenshot_markup as markup
from yesoncheck import screenshot_rules as sr
from yesoncheck.screenshot_frame_common import (
    COPY_KEYS,
    COPY_TEXTS,
    CUSTOM_PHRASE,
    DELETE_KEYS,
    ERASER_KEYS,
    ERASER_TEXTS,
    PENCIL_KEYS,
    PENCIL_TEXTS,
    RESET_KEYS,
    RESET_TEXTS,
    TOOL_KEYS,
)


class FrameInputMixin:
    """ScreenshotFrame의 부모 믹스인 — 마우스·키 입력과 수정 문구. 상태(self._…)는 ScreenshotFrame.__init__이 만듦."""

    # 오른쪽 놓음 (Task 14) --------------------------------------------------
    def _right_release(self, point: Tuple[int, int]) -> None:
        """오른쪽 놓음 (Task 14) — 진행 중인 것(그리던 획·편집·지우개 끌기·틀 끌기)이 있으면 그것만 버리고 그릇을 다시 고른 뒤 끝(틀 끌기가
        끝났으므로 누르는 동안 미룬 그릇 바꿈을 지금 — _release의 끝과 같음), 아니면 틀 안이면 그 자리에 문구 메뉴, 틀 밖이면 아무 일도 없음.
        되돌리지 않고 틀을 닫지도 않음 (Ruling 19: 닫는 것은 Esc·취소 단추만)."""
        if self._finished or self._busy:
            return
        if self._in_progress():
            self._discard_stroke()
            self._drag = None
            self._choose_holder()
            return
        x, y, w, h = self._rect
        if x <= point[0] < x + w and y <= point[1] < y + h:
            self._open_phrase_menu(point)

    # 수정 문구 ------------------------------------------------------------
    def _open_phrase_menu(self, point: Tuple[int, int]) -> None:
        self._close_phrase_ui()
        overlay = self._require_holder()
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
        """기본 ask_phrase_text — 그 자리 근처에 한 줄 입력 창(지금 틀을 든 그릇의 자식 — 따로 된 창이면 틀 창, 창 안 그릇이면 창 안 위젯이라
        그 창의 transientParent는 플레이어 창). 확인이면 글, 취소·틀이 닫혀 거절됐으면 None."""
        overlay = self._require_holder()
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
            if at is None or self._finished or self._busy:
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
        """'직접 입력…' — 입력 창의 글(앞뒤 공백을 뺌)이 비지 않으면 그 자리에 글자 표시. 그사이 틀이 닫혔거나·취소됐거나·바빠졌거나·
        비었으면(입력 창은 그때 닫힘 — 늦게 온 글도) 아무것도 안 함."""
        try:
            if sip.isdeleted(self):
                return
            pending, self._phrase_pending = self._phrase_pending, None
            if pending is None or self._finished or self._busy or self._away is not None or not self._open:
                return
            self._asking_phrase = True      # 그 창은 틀의 것 — 다른 앱으로 가도(포커스 None) 틀을 비워 입력한 글을 잃지 않게
            try:
                text = self.ask_phrase_text(pending[0])
            finally:
                self._asking_phrase = False
                self._schedule_modal_recheck()     # 묻는 동안 놓친 포커스 신호 — 모달이 그사이 사라졌을 수 있음
            if (sip.isdeleted(self) or self._finished or self._busy or self._away is not None or not self._open
                    or text is None):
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
    def _press(self, source: QWidget, point: Tuple[int, int], button) -> None:
        if self._finished or self._busy:
            return
        holding = source is self._holder()      # 누른 그릇이 틀을 든 그릇인가
        woke = False        # 이 누름이 틀을 깨움(틀이 키를 받는 중이 아니었음)
        if holding and sr.hit_test(self._rect, point) is not None:     # 틀을 누르면 그 창이 활성 — Esc·Enter·⌘S가 틀로 옴
            if not sip.isdeleted(source):
                woke = not self._awake
                if woke or not self._holder_active():
                    self.activate()
        if button != Qt.LeftButton:       # 오른쪽은 놓을 때 처리 (_release → _right_release) — 누름은 삼키기만, 끌기도 건드리지 않음
            return
        self._finish_missed_release()
        self._last = point
        hit = sr.hit_test(self._rect, point) if source is self._holder() else None     # 다시 읽음 — 놓음 정리 안에서 그릇이 바뀔 수 있음
        if hit is None:                   # 틀 밖 — 새 영역을 만들지 않음 (보통은 창이 투명이라 여기까지 안 옴)
            return
        tool = self._layer.style.tool
        if woke and hit == "move" and tool != "move":     # 첫 누름은 깨우기만 — 그림 도구면 점·지움·편집 없이 버림 (그 누름의 끌기·놓기도 아무 일 없음)
            self._drag = None
            return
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
        else:
            kind = hit
        self._drag = {"kind": kind, "start": point, "rect": self._rect, "last": point}

    def _in_progress(self) -> bool:
        return self._layer.drawing or self._layer.editing or self._layer.erasing or self._drag is not None

    def _finish_missed_release(self) -> None:
        """놓음을 놓친 채 새 왼쪽 누름이 옴(펜 드라이버가 놓음을 잃음 등) — 진행 중인 것을 마지막 자리에서 놓은 것으로 침
        (획은 표시가 되고, 편집·틀 끌기는 그 자리에서 끝남)."""
        if self._last is not None and self._in_progress():
            self._release(self._last, Qt.LeftButton)
        host = self._live_host()
        if host is not None and host.pressed:       # 창 안 위젯이 받던 누름의 놓음을 잃음 — 누름을 잊고, 비운 채 남아 있었으면(따로 된 창으로 바뀐 뒤) 숨김
            host.forget_press()
            if not self._in_window:
                self._retire_host()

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
        if self._finished or self._busy:
            return
        self._set_ring(self._ring_at(point))

    def _pointer_left(self) -> None:
        """틀 창이 포인터가 떠남(Leave)을 받음 — 동그라미를 거둠."""
        self._set_ring(None)

    def _move(self, point: Tuple[int, int]) -> None:
        if self._finished or self._busy:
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
        if kind == "move":
            self._spec, self._rect = sr.move_across(drag["rect"], dx, dy, self._spec, self.screens)
        else:
            self._rect = sr.resize_rect(drag["rect"], kind, dx, dy, self._spec.geometry)
        self._frame_changed()

    def _release(self, point: Tuple[int, int], button) -> None:
        if button == Qt.RightButton:
            self._right_release(point)
            return
        if button != Qt.LeftButton or self._finished or self._busy:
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
            self._choose_holder()       # 진행 중인 것(획·편집·지우개·틀 끌기)이 없던 왼쪽 놓음(오른쪽 클릭으로 버린 끌기의 놓음 포함) — 비운 채 남은 창 안 위젯을 그 차례에 숨김
            return
        try:
            self._move(point)
        finally:
            self._drag = None
            self._choose_holder()       # 놓은 뒤 — 누르는 동안 미룬 그릇 바꿈(영상 밖·영상 위로 돌아옴)과 비운 창 안 위젯 숨기기를 지금

    def _double_click(self, source: QWidget, point: Tuple[int, int], button) -> None:
        """옮기기 도구면 틀 안 왼쪽 더블클릭 → 복사. 그 밖(그리기 도구 포함)은 누름과 같음 (둘째 누름이 이 이벤트로만 오므로)."""
        if self._finished or self._busy:
            return
        if button == Qt.LeftButton:
            self._finish_missed_release()     # 놓음을 잃고 둘째 누름이 더블클릭으로만 온 경우 — 끌기를 끝낸 뒤 복사·누름
        if (button == Qt.LeftButton and self._layer.style.tool == "move" and source is self._holder()
                and sr.hit_test(self._rect, point) == "move"):
            self._request("copy")
            return
        self._press(source, point, button)

    # 키 --------------------------------------------------------------------
    def handle_key(self, event) -> None:
        """플레이어 창이 받은 키(Esc)를 틀의 키 처리로 보냄 — 틀 창이 받은 키와 같은 길(_key: 끝난·바쁜 틀·자동 반복은 무시)."""
        self._key(event)

    def _key(self, event) -> None:
        if self._finished or self._busy or event.isAutoRepeat():
            return
        k, text = event.key(), event.text()
        modifiers = event.modifiers()
        if int(modifiers) == int(Qt.ControlModifier) and k == Qt.Key_Z:
            self.undo()     # Ctrl+Z (Mac은 ⌘Z — Qt의 ControlModifier)
            return
        if int(modifiers) == int(Qt.ControlModifier) and k == Qt.Key_S:
            self.request_save()     # Ctrl+S (Mac은 ⌘S) — 맨 S는 복사
            return
        if modifiers & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier):
            return      # Ctrl·Alt·Meta와 함께면 아무것도 안 함 (메인 창의 단축키 규칙과 같음) — Shift·키패드는 됨
        if k in DELETE_KEYS:
            if not int(modifiers) & ~int(Qt.KeypadModifier):     # 수식 키 없이만 (Shift+Delete도 아님)
                self.delete_selected()
            return
        if k in COPY_KEYS or text in COPY_TEXTS:
            self._request("copy")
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
