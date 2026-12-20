# -*- coding: utf-8 -*-
"""스크린샷 틀의 그리기 믹스인 (FramePaintMixin) — 틀·표시·지우개 동그라미 그리기와 다시 그리기, 도구 줄 만들기·놓기·도구 줄 신호 처리
(도구 줄 위의 누름으로 틀을 깨우는 eventFilter 포함).

screenshot_frame을 모듈 수준에서 import하지 말 것 (순환 — 공용 이름은 screenshot_frame_common에서). 설명은 screenshot_frame의 모듈 설명.
"""

from typing import Optional, Tuple

from PyQt5 import sip
from PyQt5.QtCore import QEvent, QRect, Qt
from PyQt5.QtGui import QColor, QPainter, QPen, QRegion
from PyQt5.QtWidgets import QWidget

from yesoncheck import screenshot_marks as sm
from yesoncheck import screenshot_markup as markup
from yesoncheck import screenshot_rules as sr
from yesoncheck import screenshot_toolbar
from yesoncheck.screenshot_frame_common import EDGE_DARK, HANDLE_SIZE, HINT_GAP, INSIDE, _handle_points


class FramePaintMixin:
    """ScreenshotFrame의 부모 믹스인 — 그리기와 도구 줄. 상태(self._…)는 ScreenshotFrame.__init__이 만듦. eventFilter는 QObject의 가상
    함수를 가림(ScreenshotFrame의 MRO에서 QObject보다 앞)."""

    # 그리기 ----------------------------------------------------------------
    def _repaint(self, rect: Optional[sr.Rect] = None) -> None:
        """rect(전역)가 있으면 틀을 든 그릇(틀이 있는 화면의 창, 창 안이면 창 안 위젯)에서 그 부분만, 없으면 모든 창과 창 안 위젯 전부.
        창 안 위젯의 원점은 origin() — 그리기·입력과 같은 원점."""
        if rect is not None:
            if not self._overlays:
                return
            holder = self._holder()
            if not sip.isdeleted(holder):
                if self._in_window:
                    ox, oy = holder.origin()
                else:
                    place = holder.geometry()
                    ox, oy = place.x(), place.y()
                x, y, w, h = rect
                holder.update(QRect(x - ox, y - oy, w, h))
            return
        for overlay in self._overlays:
            if not sip.isdeleted(overlay):
                overlay.update()
        host = self._live_host()
        if host is not None:
            host.update()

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

    def _paint(self, index: int, painter: QPainter, width: int, height: int, area: Optional[sr.Rect] = None) -> Optional[sr.Rect]:
        """area = 다시 그릴 전역 사각형(없으면 전부) — 표시는 거기 닿는 것만 그림(덮개·틀·손잡이·동그라미는 그대로). 그린 틀의 창 안 자리를
        돌려줌(_local_frame — 틀이 다른 화면이거나 창 안 그릇이 틀을 그리면 지우기만 하고 None: 틀 창은 보인 채 아무것도 그리지 않음)."""
        painter.setCompositionMode(QPainter.CompositionMode_Source)
        painter.fillRect(0, 0, width, height, Qt.transparent)
        if self._in_window or self.screens[index] != self._spec:
            return None
        place = self._overlays[index].geometry()     # 지역 → 전역은 이 창의 지금 자리 (모듈 설명)
        gx, gy = place.x(), place.y()
        for cx, cy, cw, ch in sr.catch_rects(self._rect):          # 마우스를 받는 자리만 알파 1 — 나머지는 투명해 클릭이 밑의 창으로
            painter.fillRect(cx - gx, cy - gy, cw, ch, INSIDE)
        return self._paint_frame(painter, (gx, gy), area)

    def _paint_frame(self, painter: QPainter, origin: Tuple[int, int], area: Optional[sr.Rect]) -> sr.Rect:
        """표시층·지우개 동그라미·두 겹 테두리·손잡이를 SourceOver로 그리고 origin(그릇 (0,0)의 전역 자리) 기준 틀 자리를 돌려줌.
        지우기·INSIDE 칠은 하지 않음(그릇마다 다름)."""
        gx, gy = origin
        x, y, w, h = self._rect
        lx, ly = x - gx, y - gy
        painter.setCompositionMode(QPainter.CompositionMode_SourceOver)
        self._layer.paint(painter, origin, self._rect, area)
        if self._ring is not None:
            painter.save()
            try:
                catch = QRegion()
                for cx, cy, cw, ch in sr.catch_rects(self._rect):      # 동그라미는 잡는 자리 밖으로 칠하지 않음 (칠한 화소가 클릭을 가로채지 않게)
                    catch = catch.united(QRegion(cx - gx, cy - gy, cw, ch))
                painter.setClipRegion(catch)
                markup.paint_eraser_ring(painter, self._ring, sm.ERASE_RADIUS[self._layer.style.width], (gx, gy))
            finally:
                painter.restore()
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QColor(255, 255, 255), 1))               # 두 겹 테두리: 가장자리 흰 줄 + 그 바로 안쪽 어두운 줄 (칠한 화소는 모두 잡는 자리 안)
        painter.drawRect(lx, ly, w - 1, h - 1)
        painter.setPen(QPen(EDGE_DARK, 1))
        painter.drawRect(lx + 1, ly + 1, w - 3, h - 3)
        half = HANDLE_SIZE // 2
        dark_half = half + 1
        for cx, cy in _handle_points((lx, ly, w, h)):
            painter.fillRect(cx - dark_half, cy - dark_half, HANDLE_SIZE + 2, HANDLE_SIZE + 2, EDGE_DARK)
            painter.fillRect(cx - half, cy - half, HANDLE_SIZE, HANDLE_SIZE, QColor(255, 255, 255))
        return (lx, ly, w, h)

    # 도구 줄 ---------------------------------------------------------------
    def _make_toolbar(self) -> None:
        bar = screenshot_toolbar.MarkToolbar(self._bar_space()[0])     # 따로 된 창이면 그 창, 창 안이면 플레이어 창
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
        bar.dragPressed.connect(self._bar_drag)
        bar.saveRequested.connect(self._bar_save)
        bar.noteChanged.connect(self._bar_note_changed)
        bar.copyRequested.connect(self._bar_copy)
        bar.cancelRequested.connect(self._bar_cancel)
        if self._save_folder is not None:
            bar.set_save_folder(self._save_folder)
        self.styleChanged.connect(bar.set_style)
        self.undoChanged.connect(self._bar_can_undo)
        self.selectionChanged.connect(self._bar_selection)
        self._toolbar = bar
        for widget in [bar] + bar.findChildren(QWidget):      # 도구 줄 위의 누름도 틀을 깨움 — 단추는 누름을 자기가 받으므로 단추마다 (eventFilter)
            widget.installEventFilter(self)
        self._place_toolbar()
        bar.show()
        if self._in_window:
            self._raise_stack()     # 창 안 위젯 → 도구 줄 → 잠깐 글 차례로 플레이어 창의 자식들 맨 위

    def eventFilter(self, watched, event):
        """도구 줄(과 그 안 단추)의 마우스 누름 — 틀이 깨어 있지 않으면 틀도 깨움(activate). 다른 앱에서 돌아와 도구 단추를 누르면 OS는
        창을 활성으로 만들지만 _awake는 그대로라, 그다음 그림 도구 누름을 첫 누름(깨우기만)으로 삼켰음. 이벤트는 늘 그대로 단추로 감(False)."""
        try:
            if event.type() == QEvent.MouseButtonPress and not self._awake and not self._finished and not self._busy:
                self.activate()
        except BaseException:
            self._handler_failed("도구 줄을 누르다가 오류가 났습니다")
        return False

    def _place_toolbar(self) -> None:
        """크기 글을 맞추고 틀 너비에 맞춰 접은 뒤(fit_width — 여러 줄, 설계 §7.10) 도구 줄의 부모(_bar_target — 따로 된 창이면 틀이 있는 화면의
        틀 창, 창 안 그릇이면 플레이어 창) 안의 sm.toolbar_place 자리로 놓음(부모가 지금 것과 다르면 — 다른 화면·그릇 바뀜 — 잠깐 글과 함께 그
        부모로 옮김: reparent) → 떠 있는 잠깐 글을 그 옆에(place_note — 도구 줄은 글 때문에 움직이지 않음)."""
        bar = self._toolbar
        if bar is None or sip.isdeleted(bar) or not self._overlays:
            return
        target = self._bar_target()
        if target is None:              # 그릇이 이미 지워짐 — 놓지 않음
            return
        parent, (sw, sh), at = target
        if bar.parent() is not parent:
            bar.reparent(parent)        # setParent는 숨기므로 다시 보임 (잠깐 글도 함께)
        bar.set_hint(self.hint_text())
        bar.fit_width(self._rect[2])
        bar.move(*sm.toolbar_place(at[1], (bar.width(), bar.height()), (sw, sh), HINT_GAP))
        bar.place_note((sw, sh))
        self._bar_at = at
        self._bar_room = (sw, sh)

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

    def _bar_drag(self) -> None:
        """끌기 단추를 누름 — 누르는 순간 끌기를 청함 (끌기는 단추가 눌린 채 시작해야 함)."""
        try:
            self.request_drag()
        except BaseException:
            self._handler_failed("도구 줄의 끌기 단추를 처리하다가 오류가 났습니다")

    def _bar_save(self) -> None:
        try:
            self.request_save()
        except BaseException:
            self._handler_failed("도구 줄의 저장 단추를 처리하다가 오류가 났습니다")

    def _bar_note_changed(self) -> None:
        """잠깐 글이 뜨거나 끝남 — 그 글을 도구 줄 옆에 놓음 (_place_toolbar — 도구 줄 자신의 폭·자리는 그대로)."""
        try:
            self._place_toolbar()
        except BaseException:
            self._handler_failed("도구 줄의 글이 바뀐 뒤 도구 줄을 다시 놓다가 오류가 났습니다")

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
