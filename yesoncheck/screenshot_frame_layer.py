# -*- coding: utf-8 -*-
"""스크린샷 틀의 층 믹스인 (FrameLayerMixin) — Mac에서 틀 창을 플레이어 창에 붙이고 떼기(층 함수는 mac_window_layer), 자리를 벗어난 틀 창을
제자리로 되돌리고 같은 차례에 다시 그리기(settle·_overlay_moved — 따라잡기, 설계 §7.7·§7.10).

screenshot_frame을 모듈 수준에서 import하지 말 것 (순환 — 공용 이름은 screenshot_frame_common에서). 설명은 screenshot_frame의 모듈 설명.
"""

from typing import Callable, Optional, Set, Tuple

from PyQt5 import sip
from PyQt5.QtCore import QRect

from yesoncheck import error_window
from yesoncheck import mac_window_layer
from yesoncheck import screenshot_rules as sr
from yesoncheck.screenshot_frame_common import LAYER_FAILED_TEXT, LOG_PREFIX, uses_mac_window_layer, window_screen


class FrameLayerMixin:
    """ScreenshotFrame의 부모 믹스인 — Mac 창 붙이기·떼기, 제자리 그리기·따라잡기. 상태(self._…)는 ScreenshotFrame.__init__이 만듦."""

    # 플레이어 창에 붙이기 (설계 §7.7 — Mac만, 층 함수는 mac_window_layer; 붙이는 창은 많아야 하나 — 바로잡음 ①) ----------
    def _layer_call(self, what: str, fn: Callable, *widgets) -> bool:
        """층 함수 하나 — 실패하면 그 틀에서 처음 한 번 트레이스백 + 오류 창(report_from_handler — 틀은 닫지 않음) 뒤 그 틀에서는 다시
        부르지 않음(매 틱 되풀이하지 않게). 성공이면 True."""
        if self._layer_failed:
            return False
        try:
            fn(*widgets)
            return True
        except Exception:
            self._layer_failed = True
            error_window.report_from_handler(LOG_PREFIX, f"{LAYER_FAILED_TEXT} ({what})")
            return False

    def _attach_target(self) -> Optional[int]:
        """붙일 틀 창의 번호 — 붙이려는 중이고, 틀이 든 화면의 창이 보이고, 그 창의 제 화면(screens[번호] — settle이 창을 되돌리는 자리)이
        플레이어 창의 지금 화면(window_screen — 플레이어 창을 다른 디스플레이로 끌면 바뀜; 이름·geometry로 견줌)일 때만. 틀 창의 지금
        화면(QWindow.screen())은 보지 않음 — 두 디스플레이에 걸친 플레이어 창이 붙인 틀 창을 끌고 가면 잠깐 다른 디스플레이가 됨. 다른 화면의
        틀 창은 붙이지 않음: 플레이어 창과 다른 디스플레이의 창을 붙였다 떼면 그 창은 그 뒤 화면에 합성되지 않음(이 Mac 실측 — 설계 §7.7
        바로잡음 ①). 플레이어 창의 화면을 모르면(네이티브 창이 아직 없음) 붙이지 않음. 없으면 None."""
        if not self._attach_wanted or not self._overlays:
            return None
        index = self._screen_index(self._spec)
        if self._shown(index) is None:
            return None
        player, home = window_screen(self._parent), self.screens[index]
        if player is None or (player.name(), player.geometry().getRect()) != (home.name, tuple(home.geometry)):
            return None
        return index

    def _apply_attachment(self) -> None:
        """창을 (다시) 보인 뒤 — 붙일 창(_attach_target)을 붙이고, 아직 붙어 있는 다른 창(흐리게만 해 AppKit이 떼지 않은 창)은 떼고,
        한 번이라도 붙였던 다른 보이는 창은 높이를 되돌림(숨기면 AppKit이 떼지만 붙일 때 맞춘 플레이어 창의 높이가 남고 Qt가 다시 보여도
        그대로 — mac_window_layer.restore_level). Mac(cocoa)만; 숨은 창은 건드리지 않음(숨은 창을 붙이면 AppKit이 그 창을 보이게 함 —
        mac_window_layer 설명). 붙인 창이 바뀌면 기록 한 줄(_log_attachment — 그대로 다시 붙이면 줄 없음)."""
        if not uses_mac_window_layer():
            return
        target, still = self._attach_target(), self._attached
        self._attached = None
        for index in range(len(self._overlays)):
            overlay = self._shown(index)
            if overlay is None:
                continue
            if index == target:
                ok = self._layer_call("플레이어 창에 붙이기", mac_window_layer.attach_child, self._parent, overlay)
                if ok:
                    self._attached = index
                    self._borrowed.add(index)
                    if still != index:
                        self._log_attachment(True, index)
            elif index == still:
                ok = self._layer_call("플레이어 창에서 떼기", mac_window_layer.detach_child, self._parent, overlay)
                if ok:
                    self._log_attachment(False, index)
            elif index in self._borrowed:
                ok = self._layer_call("떨어진 틀 창의 높이 되돌리기", mac_window_layer.restore_level, self._parent, overlay)
            else:
                continue
            if not ok:
                return

    def set_attached(self, value: bool) -> None:
        """플레이어 창에 붙일지(부른 쪽이 정함 — 영상 위의 틀은 붙여 창을 끌 때 함께 움직이고, 영상 밖으로 옮기면 뗌). 같은 값이어도 붙일
        창을 다시 정함(_attach_target — 틀이 다른 화면으로 갔거나 플레이어 창이 다른 디스플레이로 가면 바뀜; 따라가기 틱이 늘 부름): 바뀌었으면
        옛 창을 떼고(높이를 Qt가 줄 높이로 되돌리고 플레이어 창 바로 위에 놓음 — mac_window_layer.detach_child) 새 창을 붙임, 같으면 층
        함수를 부르지 않음. Mac(cocoa)에서 보이는 창만 — 숨은 창은 다시 보일 때(_apply_attachment). 그 밖의 OS에서는 값만 적음.
        붙이고 뗄 때마다 기록 한 줄(_log_attachment — 붙인 창이 바뀔 때만, 틱마다 아님)."""
        self._attach_wanted = bool(value)
        if not uses_mac_window_layer():
            return
        target, current = self._attach_target(), self._attached
        if target == current:
            return
        if current is not None:
            self._attached = None
            old = self._shown(current)
            if old is not None:
                if not self._layer_call("플레이어 창에서 떼기", mac_window_layer.detach_child, self._parent, old):
                    return
                self._log_attachment(False, current)
        if target is not None and self._layer_call("플레이어 창에 붙이기", mac_window_layer.attach_child, self._parent,
                                                   self._overlays[target]):
            self._attached = target
            self._borrowed.add(target)
            self._log_attachment(True, target)

    def _log_attachment(self, attached: bool, index: int) -> None:
        """붙인 틀 창이 바뀐 기록 한 줄 (설계 §7.10 — 옮길 때 시차 보고가 다시 오면 그때 붙어 있었는지 가름). 화면 번호는 1부터."""
        what = "플레이어 창에 붙임" if attached else "플레이어 창에서 뗌"
        print(f"{LOG_PREFIX} 틀 창을 {what} (화면 {index + 1})", flush=True)

    # 제자리 그리기·따라잡기 (설계 §7.10) ----------------------------------------
    def settle(self) -> None:
        """자리를 벗어난 틀 창을 자기 화면 자리로 되돌림 → 되돌린 창과, 자리에 있어도 마지막 그림의 틀 자리가 창 안 자리와 다른 창(_stale —
        창 서버가 창만 되돌린 뒤 그리지 않은 창, 모듈 설명)이 있으면 도구 줄을 다시 놓고 그 창들을 같은 차례에 바로 다시 그림(동기 repaint);
        다시 그릴 창이 없어도 도구 줄이 지금 틀 자리와 다르게 놓여 있으면 도구 줄만 놓음(_catch_up — 창 서버가 옮기지 않은 붙인 창).
        다시 그리기를 다음 차례(update)로 미루면 그사이 창 서버가 옛 그림을 새 자리에 한 프레임 보임(진짜 화면 녹화 6번 중 5번 —
        설계 §7.7 바로잡음 ②). 붙인 창은 플레이어 창을 끌면 창 서버가 함께 옮김 — 지역 좌표는 늘 창의 지금 자리라 틀은 화면의 같은 곳에
        보이지만 창이 화면을 다 덮지 않게 되므로, 부른 쪽이 창 움직임이 멎은 뒤(SETTLE_MS) 부름. 화면의 틀·표시·도구 줄 자리는 그대로."""
        moved = set()
        for index, (overlay, spec) in enumerate(zip(self._overlays, self.screens)):
            if sip.isdeleted(overlay) or overlay.geometry().getRect() == tuple(spec.geometry):
                continue
            overlay.setGeometry(QRect(*spec.geometry))
            moved.add(index)
        self._catch_up(moved | self._stale())

    def _local_frame(self, index: int) -> Optional[sr.Rect]:
        """그 번호의 창이 지금 그릴 틀의 창 안 자리(전역 틀 − 창의 지금 자리, 크기) — 틀이 다른 화면이거나 창 안 그릇이 틀을 그리면 None
        (_paint와 같은 규칙)."""
        if self._in_window or self.screens[index] != self._spec:
            return None
        place = self._overlays[index].geometry()
        x, y, w, h = self._rect
        return (x - place.x(), y - place.y(), w, h)

    def _stale(self) -> Set[int]:
        """보이는 창 중 마지막으로 그린 틀 자리(painted_frame)가 지금 창 안 자리(_local_frame)와 다른 창의 번호."""
        return {index for index in range(len(self._overlays))
                if self._shown(index) is not None and self._overlays[index].painted_frame != self._local_frame(index)}

    def _repaint_now(self, indexes) -> None:
        """그 번호의 창들을 같은 차례에 바로 다시 그림 — 먼저 도구 줄을 다시 놓음(따로 된 창에서는 그 틀 창의 자식이라 같은 그림에 제자리로;
        창 안 그릇에서는 플레이어 창의 자식이라 틀 창의 그림과 따로 제자리로만). 없으면 아무것도 안 함."""
        if not indexes:
            return
        self._place_toolbar()
        for index in sorted(indexes):
            if not sip.isdeleted(self._overlays[index]):
                self._overlays[index].repaint()

    def _overlay_moved(self) -> None:
        """(틀 창이 옮겨지거나 크기가 바뀐 다음 차례 — _FrameOverlay._moved) 창 안의 틀 자리가 마지막 그림과 다른 창을 바로 다시 그리고, 그런 창이
        없어도 도구 줄을 놓은 틀 자리가 지금과 다르면 도구 줄을 놓음(_catch_up, 모듈 설명). 붙인 창이 플레이어 창과 함께 옮겨지기만 했으면
        창 안 자리가 그대로라 아무것도 안 함. 닫힌·끝난·바쁜 틀은 아무것도 안 함.
        타이머 슬롯이라 예외는 _handler_failed."""
        if sip.isdeleted(self) or not self._open or self._finished or self._busy:
            return
        try:
            self._catch_up(self._stale())
        except Exception:
            self._handler_failed("틀 창이 옮겨진 뒤 다시 그리다가 오류가 났습니다")

    def _catch_up(self, indexes) -> None:
        """그 번호의 창들을 바로 다시 그림(_repaint_now — 도구 줄도 놓음). 다시 그릴 창이 없어도 도구 줄이 지금 틀 자리와 다르게 놓여 있으면
        (_bar_stale — 창 서버가 옮기기 전에 놓였거나 함께 옮김을 기다리며 그대로 둔 도구 줄) 도구 줄만 다시 놓음."""
        if indexes:
            self._repaint_now(indexes)
        elif self._bar_stale():
            self._place_toolbar()

    def _bar_stale(self) -> bool:
        """도구 줄을 마지막으로 놓은 (그릇 이름, 도구 줄 부모 기준 틀 자리)가 지금 놓을 곳(_bar_target — _place_toolbar와 같은 계산)과 다른지
        — 도구 줄이 없거나 놓을 그릇이 이미 지워졌으면 False."""
        bar = self._toolbar
        if bar is None or sip.isdeleted(bar) or not self._overlays:
            return False
        target = self._bar_target()
        return target is not None and self._bar_at != target[2]

    def _parent_spot(self) -> Tuple[int, int]:
        """플레이어 창(부모)의 지금 왼쪽 위 — 따라가기가 창을 옮긴 것인지(창 서버가 붙인 틀 창을 함께 옮김) 가름."""
        place = self._parent.geometry()
        return (place.x(), place.y())
