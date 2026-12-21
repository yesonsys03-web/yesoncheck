# -*- coding: utf-8 -*-
"""스크린샷 틀의 살피기 믹스인 (FrameWatchMixin) — 앱 신호(화면 생김·빠짐, 창·위젯 포커스, 앱 활성 상태)를 받아 취소·비움·되살림,
모달 다시 보기, 처리기 실패 알림(_handler_failed — 모든 처리기 가드가 거침), 창 관리자가 틀 창을 닫음.

screenshot_frame을 모듈 수준에서 import하지 말 것 (순환 — 공용 이름은 screenshot_frame_common에서). 설명은 screenshot_frame의 모듈 설명.
"""

import sys
from typing import Optional

from PyQt5 import sip
from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtWidgets import QWidget

from yesoncheck import error_window
from yesoncheck import mac_window_layer
from yesoncheck.screenshot_frame_common import LOG_PREFIX, uses_mac_window_layer


class FrameWatchMixin:
    """ScreenshotFrame의 부모 믹스인 — 앱 신호 살피기·처리기 실패 알림. 상태(self._…)는 ScreenshotFrame.__init__이 만듦."""

    # 앱 신호 (신호 슬롯 — 예외는 _handler_failed) ----------------------------------------
    def _on_screens_changed(self, _screen) -> None:
        """화면이 생기거나 빠짐 — 바쁘면 표지만(바쁨이 끝날 때 취소), 아니면(비움 포함) 바로 취소."""
        try:
            if self._busy:
                self._screens_dirty = True
                return
            self._cancel("screens_changed")
        except BaseException:
            self._handler_failed("화면이 바뀐 것을 처리하다가 오류가 났습니다")

    def _on_focus_window(self, window) -> None:
        """포커스가 바뀜 — 틀의 창(문구 메뉴·입력 창 포함)이면 무시. 그 밖에서 이 앱의 모달 창이 떠 있으면 비움("modal"), 모달이 없고
        비움이 "modal"이면 포커스를 뺏지 않고 되살림. 다른 창으로 간 것만으로는 아무것도 안 함. 바쁜 동안·취소 뒤·틀 자신의 직접 입력 창을 묻는 동안(`_asking_phrase`)은 무시."""
        try:
            if self._finished:
                return
            mine = {sip.unwrapinstance(o.windowHandle()) for o in self._overlays
                    if not sip.isdeleted(o) and o.windowHandle() is not None}
            for popup in (self._phrase_menu, self._phrase_dialog):      # 떠 있는 문구 메뉴·입력 창은 그 객체로 — 창 안 그릇이 부모면 transientParent가 플레이어 창이라 아래 사슬로는 못 가름
                if popup is not None and not sip.isdeleted(popup) and popup.windowHandle() is not None:
                    mine.add(sip.unwrapinstance(popup.windowHandle()))
            seen = window
            for _ in range(8):      # 따로 된 창에서 띄운 문구 메뉴·입력 창(틀 창의 자식 창 — transientParent가 틀 창)도 틀의 것(창 안 그릇에서 띄운 것은 위에서 객체로 넣음); None은 사슬 없음
                if seen is None:
                    break
                if sip.unwrapinstance(seen) in mine:
                    return
                seen = seen.transientParent()
            player = self._parent.windowHandle() if self._in_window else None     # 창 안 그릇은 플레이어 창 안 — 그 창이 포커스를 받는 것은 틀 밖이 아님
            if player is None or window is None or sip.unwrapinstance(window) != sip.unwrapinstance(player):
                self._awake = False     # 포커스가 틀 밖으로 — 다음 누름은 틀을 깨우기만 (바쁜 동안·묻는 동안에도 알아 둠)
            if self._busy or self._asking_phrase:
                return
            if self.modal_open():
                if self._away is None:
                    self.go_away("modal")
            elif self._away == "modal":
                self._revive()
            self._schedule_modal_recheck()
        except BaseException:
            self._handler_failed("포커스가 옮긴 것을 처리하다가 오류가 났습니다")

    def _on_focus_widget(self, old: Optional[QWidget], new: Optional[QWidget]) -> None:
        """(창 안 그릇을 만든 틀만 이음 — QApplication.focusChanged) 키 포커스가 플레이어 창 안의 다른 위젯으로 가면 깨우기를 끔 — 다음 누름은
        틀을 깨우기만(설계 §7.2). 창 안 그릇은 플레이어 창과 한 창이라 창 수준 신호(_on_focus_window)에는 이 옮김이 보이지 않음(설계 §7.11.5).
        아무것도 안 하는 때: 끝난 틀·창 안이 아닌 틀, new가 None(앱 밖·창 없음 — 창 수준 신호의 몫), 틀의 것(창 안 위젯·도구 줄·잠깐 글·문구
        메뉴·직접 입력 창과 그 자식)으로 감, 다른 창의 위젯으로 감(그것도 창 수준 신호의 몫)."""
        try:
            if self._finished or not self._in_window or new is None or self._is_mine(new):
                return
            if new.window() is self._parent:
                self._awake = False
        except BaseException:
            self._handler_failed("키 포커스가 다른 위젯으로 옮긴 것을 처리하다가 오류가 났습니다")

    def _is_mine(self, widget: QWidget) -> bool:
        """widget이 틀의 것인가 — 창 안 위젯·도구 줄·잠깐 글·문구 메뉴·직접 입력 창이거나 그 자식 (목록은 여기 하나 — _on_focus_widget과
        holds_key_focus가 함께 씀)."""
        for mine in (self._live_host(), *self._host_widgets(), self._phrase_menu, self._phrase_dialog):
            if mine is not None and not sip.isdeleted(mine) and (widget is mine or mine.isAncestorOf(widget)):
                return True
        return False

    def _on_app_state(self, state) -> None:
        """앱이 활성이 됨 — 붙인 틀 창의 높이를 플레이어 창의 높이로(mac_window_layer.match_parent_level). Qt cocoa는 앱이 활성이 될 때
        붙인 창까지 Tool 창의 뜨는 높이(3)로 올려, 그 뒤 다른 앱으로 갈 때 앞에 오는 그 앱의 창이 플레이어 창 위로 올라와도 틀은 Qt가 비활성
        처리에서 내릴 때까지 그 창 위에 한 프레임 넘게 남음(깜빡임) — 설계 §7.7 바로잡음 ③.
        이 신호는 Qt의 그 처리 뒤에 옴(진짜 활성화 프로브 4번 모두 이 슬롯에서 읽은 높이가 이미 3 — 미루지 않음). 떨어진 창·숨은 틀·
        비활성·숨김 신호는 아무것도 안 함(Qt의 높이 모델 그대로). Mac(cocoa)만, 층 함수가 실패한 틀은 부르지 않음(_layer_call)."""
        try:
            if state != Qt.ApplicationActive or not uses_mac_window_layer():
                return
            overlay = self._shown(self._attached)
            if overlay is not None:
                self._layer_call("붙인 틀 창의 높이를 플레이어 창에 맞추기", mac_window_layer.match_parent_level, self._parent, overlay)
        except BaseException:
            self._handler_failed("앱 활성 상태가 바뀐 것을 처리하다가 오류가 났습니다")

    def _schedule_modal_recheck(self) -> None:
        """모달 비움 중이면 0ms 뒤 한 번 더 봄 — 닫히는 대화 상자의 마지막 포커스 신호가 모달이 아직 있다고 볼 때(그 뒤 신호가 안 올 수 있음) 되살리려고."""
        if self._away == "modal":
            QTimer.singleShot(0, self._recheck_modal)

    def _recheck_modal(self) -> None:
        """0ms 뒤 한 번 더: 모달 비움이고 모달이 하나도 없으면 되살림 (활성·포커스는 뺏지 않음). 그 사이 틀이 닫히거나 바빠졌으면 아무것도 안 함."""
        try:
            if (sip.isdeleted(self) or not self._open or self._finished or self._busy or self._asking_phrase
                    or self._away != "modal"):
                return
            if not self.modal_open():
                self._revive()
        except BaseException:
            self._handler_failed("모달 비움을 다시 확인하다가 오류가 났습니다")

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
