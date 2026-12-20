# -*- coding: utf-8 -*-
"""스크린샷 틀의 그릇 믹스인 (FrameHolderMixin) — 창 안 위젯(Windows, screenshot_window_host)과 따로 된 틀 창 사이 고르기·옮기기,
그릇 이름·도구 줄을 놓을 자리 공간, 영상 그림 따라가기(follow_picture)와 틀이 바뀐 뒤의 다시 놓기·다시 그리기.

screenshot_frame을 모듈 수준에서 import하지 말 것 (순환 — 공용 이름은 screenshot_frame_common에서). 설명은 screenshot_frame의 모듈 설명.
"""

from typing import List, Optional, Tuple, Union

from PyQt5 import sip
from PyQt5.QtCore import QPoint
from PyQt5.QtWidgets import QApplication, QWidget

from yesoncheck import screenshot_rules as sr
from yesoncheck.screenshot_frame_common import LOG_PREFIX, _FrameOverlay
from yesoncheck.screenshot_window_host import WindowHost


class FrameHolderMixin:
    """ScreenshotFrame의 부모 믹스인 — 그릇 고르기·그릇 이름·영상 따라가기. 상태(self._…)는 ScreenshotFrame.__init__이 만듦."""

    # 그릇 고르기 (설계 §7.11 — Windows 창 안 틀; 규칙은 screenshot_rules, 위젯은 screenshot_window_host) ----------
    def check_holder(self) -> None:
        """규칙으로 그릇을 다시 고르고(_choose_holder), 창 안이면 ① 창 안 위젯을 지금 틀에 맞추고(_fit_host — 바뀌었으면 도구 줄도 다시 놓음)
        ② 창 안 위젯·도구 줄·잠깐 글이 플레이어 창의 자식들 맨 위에 그 차례로 있는지 보고 아니면 다시 올림(다른 코드가 나중에 올린 자식 — 영상
        위 컨트롤 등 — 이 틀을 덮지 않게). ①의 까닭(설계 §7.11.4 — 그리기와 입력이 늘 같은 변환): 창 안 위젯은 플레이어 창의 자식이라 창과
        함께 옮겨지는데 따라가지 않는 틀(영상이 없을 때 등)은 화면의 제자리 — 맞추지 않으면 그린 틀이 찍을 자리에서 창이 옮겨진 만큼 벗어남;
        최소화된 동안 되살아나 맞추기를 건너뛴 위젯도 여기서 맞춤. 고르기가 먼저: 틀이 창 안쪽을 벗어났으면 맞추기(안 만나면 ValueError)에
        닿기 전에 따로 된 창으로 바뀜. 맞추기가 바뀐 것이 없어도 플레이어 창 안쪽 크기가 도구 줄을 놓을 때와 달라졌으면(_bar_room_changed —
        따라가기 없이 창 크기만 바뀜) 도구 줄을 다시 놓음: 창 안에서는 그 크기 안으로 밀어 놓으므로(설계 §7.11.3) 그대로 두면 창 가장자리에
        걸려 잘림. 고르지 않은 틀(끝남·바쁨·비움·최소화 — 창 안 규칙을 지키는지 모름)은 맞추지도 다시 놓지도 않음.
        부른 쪽: 플레이어의 따라가기 확인(틱마다·창 이벤트) — 바뀐 것이 없으면 보기만 함(도구 줄을 다시 놓지도 다시 그리게 하지도 않음).
        재료는 한 번만 읽음(고르기가 읽은 것을 맞추기에 넘김). 예외는 그대로 올림."""
        materials = self._choose_holder()
        host = self._live_host()
        if not self._in_window or host is None:
            return
        chose = materials is not None and not materials.minimized
        if chose and (self._fit_host(materials) or self._bar_room_changed()):
            self._place_toolbar()
        if not host.stack_ok(self._host_widgets()):
            self._raise_stack()

    def _bar_room_changed(self) -> bool:
        """(창 안) 도구 줄을 놓을 부모 크기(_bar_space — 플레이어 창 안쪽 크기)가 마지막으로 놓을 때(_bar_room)와 다른가 — 도구 줄이 없으면
        False. 틱마다 불려도 되는 싼 비교(자리 계산·옮기기는 하지 않음). 따로 된 창에서는 쓰지 않음(그 크기는 화면 크기라 바뀌지 않음)."""
        bar = self._toolbar
        if bar is None or sip.isdeleted(bar):
            return False
        return self._bar_room != self._bar_space()[2]

    def _live_host(self) -> Optional[WindowHost]:
        """창 안 그릇 위젯 — 만든 적이 없거나 C++ 객체가 이미 지워졌으면(플레이어 창의 자식 — 창과 함께 지워짐) None."""
        host = self._host
        return None if host is None or sip.isdeleted(host) else host

    def _choose_holder(self) -> Optional[sr.HostMaterials]:
        """규칙(sr.host_reason → sr.next_in_window)으로 그릇을 고르고, 처음이거나 바뀌면 바꿈(_switch_holder). 재료가 없으면(host_materials
        None) 늘 따로 된 창 — 아무것도 안 함. 끝난·바쁜·비운 틀과 닫힌 틀(한 번 고른 뒤 열려 있지 않음), 플레이어 창이 최소화된 동안도 고르지
        않음(숨은 틀·최소화된 창의 재료로 그릇을 바꾸지 않음 — 다시 보일 때 _show_overlays가, 최소화가 풀리면 다음 확인이 고름).
        '누르는 중'은 틀 끌기·손잡이(_drag)만: 펜 획·지우개·표시 편집은 틀을 옮기지 않음. 따로 된 창으로 바뀐 뒤 비운 채 남은 창 안 위젯은
        누름이 끝났으면 여기서 숨김(_retire_host).
        읽은 재료를 돌려줌(한 결정에 한 번만 읽게 — 부른 쪽이 _fit_host에 넘김): 읽지 않고 돌아갔으면 None, 최소화면 그 재료(규칙은 보지 않음).
        None이거나 최소화면 지금 그릇이 규칙에 맞는지 모름(창 안이어도 틀이 창 안쪽에 있다는 보장 없음)."""
        if self.host_materials is None or self._finished or self._busy or self._away is not None:
            return None
        if self._holder_chosen and not self._open:
            return None
        materials = self.host_materials()
        if materials.minimized:
            return materials
        reason = sr.host_reason(self._rect, self._spec, self.following, materials, self.host_mode)
        want = sr.next_in_window(self._in_window if self._holder_chosen else None, reason, pressing=self._drag is not None)
        if not self._holder_chosen or want != self._in_window:
            self._switch_holder(want, reason)
        host = self._live_host()
        if not self._in_window and host is not None and host.isVisible() and not host.pressed:
            self._retire_host()
        return materials

    def _switch_holder(self, to_window: bool, reason: Optional[str]) -> None:
        """그릇을 바꿈(처음 고르기 포함) — 새 그릇을 먼저 보이고·그리게 한 뒤 옛 그릇을 비움(설계 §7.11.4 — 틀이 한 순간도 사라지지 않게).
        창 안으로: 창 안 위젯을 맞추고 보임 → 도구 줄을 플레이어 창으로(_place_toolbar) → 맨 위로 → 창 안 위젯을 그리게 한(update) 뒤에야
        옛 틀 창을 다음 그림에서 지움(update — 같은 차례에 바로(repaint) 지우면 창 안 위젯이 그리기 전 한 프레임 틀이 사라짐: 한 프레임 둘이
        겹쳐 보이는 쪽이 덜 눈에 띔). 틀을 그려 둔 다른 화면의 창(다른 모니터에서 R로 돌아옴)은 _frame_changed가 같은 방식으로 지움.
        따로 된 창으로: 도구 줄을 그 창으로 먼저 놓고(한 그림에 함께) 그 창이 보이면 바로 그림(동기 repaint — 아직 안 보이면, show 중의 처음
        고르기, 아무것도) → 창 안 위젯은 누르는 중이면 비우기만(empty — 그 누름의 움직임·놓음을 끝까지 받음), 아니면 숨김.
        기록 한 줄(바뀔 때만 — 처음 고르기도: 어느 그릇에서 열렸는지, 탈출구도 한 번). 키 포커스는 옛 그릇(이나 그 자식)에 있었을 때만 새
        그릇으로 옮김(activate) — 창 안으로 올 때 옛 그릇은 틀의 어느 틀 창이든(R로 다른 화면에서 오면 틀의 화면이 이미 바뀌어 지금 화면의 창이
        옛 그릇이 아님). 처음 고르기는 show가 활성화하고, 창 안 위젯이 눌린 동안은 놓은 뒤(_retire_host)로 미룸: 마우스를 잡은
        창이 있는 동안 다른 창을 활성으로 만들지 않게."""
        first = not self._holder_chosen
        old = self._holder()
        focus = QApplication.focusWidget()
        host = self._ensure_host() if to_window else self._live_host()
        if to_window:
            host.fit(self._rect)    # 상태를 적기 전에 — 맞추기가 실패하면(예외는 그대로) 틀은 옛 그릇 그대로, 기록 줄도 없음
        self._in_window, self._holder_chosen = to_window, True
        refocused = False
        if to_window:
            host.show()
            self._place_toolbar()
            self._raise_stack()
            host.update()
            if old is not None and not sip.isdeleted(old):
                old.update()
        else:
            self._place_toolbar()
            overlay = self._shown(self._screen_index(self._spec))
            if overlay is not None:
                overlay.repaint()
            if host is not None:
                if host.pressed:
                    host.empty()
                else:
                    refocused = self._retire_host()
        n = self._screen_index(self._spec) + 1
        if to_window:
            print(f"{LOG_PREFIX} 틀을 플레이어 창 안에 그림 (화면 {n})", flush=True)
        else:
            print(f"{LOG_PREFIX} 틀을 따로 된 창에 그림 (화면 {n} — {reason})", flush=True)
        if first or refocused or focus is None or old is None or sip.isdeleted(old):
            return
        olds = [old]
        if to_window:       # 옛 그릇은 틀 창 — 다른 화면에서 R로 오면 old는 이미 처음 자리 화면의 창이고 포커스는 떠나온 화면의 창에 있음
            olds = [overlay for overlay in self._overlays if not sip.isdeleted(overlay)]
        if any(focus is w or w.isAncestorOf(focus) for w in olds) and not (host is not None and host.pressed):
            self.activate()

    def _ensure_host(self) -> WindowHost:
        """창 안 그릇 위젯 — 없으면 플레이어 창의 자식으로 만듦(숨긴 채; 마우스 추적은 틀 창처럼 지우개 도구일 때만). 처음 만들 때 위젯 수준
        포커스 신호(QApplication.focusChanged → _on_focus_widget)를 이음 — 창 안 그릇이 없는 틀(Mac·탈출구)은 잇지 않음(설계 §7.11.5)."""
        host = self._live_host()
        if host is None:
            host = self._host = WindowHost(self, self._parent)
            host.setMouseTracking(self._layer.style.tool == "eraser")
            if not self._focus_connected:
                QApplication.instance().focusChanged.connect(self._on_focus_widget)
                self._focus_connected = True
        return host

    def _retire_host(self) -> bool:
        """창 안 그릇 위젯을 숨김(따로 된 창으로 바뀐 뒤 — 누르는 중이었으면 놓은 뒤). 키 포커스가 그 위젯에 있었으면 숨긴 뒤 지금 그릇으로
        옮기고(activate) True. 숨기기는 hide_with로만(그냥 hide하면 포커스가 숨은 위젯에 남음)."""
        host = self._live_host()
        if host is None:
            return False
        had_focus = QApplication.focusWidget() is host
        host.hide_with([], repaint=False)
        if had_focus:
            self.activate()
        return had_focus

    def _fit_host(self, materials: Optional[sr.HostMaterials] = None) -> bool:
        """창 안 그릇 위젯의 자리·마스크를 지금 틀에 맞춤 — 바뀌었으면 True(그 안에서 다시 그리게 함). 창 안이고 그 위젯이 보이고 플레이어
        창이 최소화되지 않았을 때만 맞춤(아니면 False): 고르기를 건너뛴 때(최소화·비움)는 틀이 창 안쪽과 안 만날 수 있음 — 앞조건이지 오류를
        삼키는 것이 아님(그 밖의 잘못 부름은 WindowHost.fit의 ValueError 그대로). materials는 같은 결정에서 _choose_holder가 읽은 재료 —
        None이면(고르지 않고 돌아감) 여기서 읽음."""
        host = self._live_host()
        if not self._in_window or host is None or not host.isVisible():
            return False
        if materials is None:
            materials = self.host_materials()
        if materials.minimized:
            return False
        return host.fit(self._rect)

    def _host_widgets(self) -> List[QWidget]:
        """창 안 위젯과 함께 다룰 플레이어 창의 자식(쌓는 차례·숨기기) — 도구 줄의 부모가 플레이어 창이면 [도구 줄, 잠깐 글], 아니면 []."""
        bar = self._toolbar
        if bar is None or sip.isdeleted(bar) or bar.parent() is not self._parent:
            return []
        return [bar, bar.note_label]

    def _raise_stack(self) -> None:
        """창 안 위젯 → 도구 줄 → 잠깐 글을 그 차례로 플레이어 창의 자식들 맨 위에."""
        host = self._live_host()
        if host is not None:
            host.raise_stack(self._host_widgets())

    def _hide_host(self, repaint: bool = False) -> None:
        """창 안 위젯이 보이면 도구 줄·잠깐 글(플레이어 창의 자식일 때)과 함께 숨김 — 틀 창을 숨겨도 플레이어 창의 자식은 함께 숨지 않음.
        repaint면 그 자리를 플레이어 창이 같은 차례에 다시 그림(찍기 전 — hide_overlays), 아니면 다음 그림에서(비움·닫기)."""
        host = self._live_host()
        if host is not None and host.isVisible():
            host.hide_with(self._host_widgets(), repaint=repaint)

    def _shown(self, index: Optional[int]) -> Optional[_FrameOverlay]:
        """그 번호의 틀 창이 살아 있고 보이면 그 창, 아니면 None."""
        if index is None:
            return None
        overlay = self._overlays[index]
        return overlay if not sip.isdeleted(overlay) and overlay.isVisible() else None

    # 그릇 이름·도구 줄 자리 ----------------------------------------------------
    def _screen_index(self, spec: sr.ScreenSpec) -> int:
        return self.screens.index(spec)

    def _holder(self) -> Optional[QWidget]:
        """지금 틀을 든 그릇 — 창 안이면 창 안 위젯(WindowHost), 아니면 틀이 든 화면의 틀 창. 보이기 전·닫은 뒤(틀 창이 없음)는 None."""
        if not self._overlays:
            return None
        if self._in_window:
            return self._host
        return self._overlays[self._screen_index(self._spec)]

    def _holder_key(self) -> Union[int, str]:
        """그릇의 이름 — 화면 번호(따로 된 창) 또는 "window"(창 안)."""
        return "window" if self._in_window else self._screen_index(self._spec)

    def _holder_active(self) -> bool:
        """그릇이 활성인가 — 따로 된 창은 그 창이 활성 창인가, 창 안 위젯은 플레이어 창이 활성이고 그 위젯에 키 포커스가 있는가.
        그릇이 없거나 C++ 객체가 이미 지워졌으면 거짓."""
        holder = self._holder()
        if holder is None or sip.isdeleted(holder):
            return False
        if self._in_window:
            return self._parent.isActiveWindow() and holder.hasFocus()
        return holder.isActiveWindow()

    def _require_holder(self) -> QWidget:
        """지금 틀을 든 그릇 — 없으면 RuntimeError. 그릇이 꼭 있어야 하는 곳(그릇을 부모로 위젯을 만드는 곳·도구 줄 자리)이 씀: None을 그대로
        넘기면 QMenu(None)·QInputDialog(None)·MarkToolbar(None)이 오류 없이 만들어져 부모 없는 최상위 창이 조용히 생김."""
        holder = self._holder()
        if holder is None:
            raise RuntimeError("틀을 든 그릇이 없습니다 — 보이기 전(show)이거나 닫은 뒤(close)의 틀에서 그릇이 있어야 하는 일을 불렀습니다")
        return holder

    def _bar_space(self) -> Tuple[QWidget, Tuple[int, int], Tuple[int, int]]:
        """(도구 줄의 부모, 그 부모 (0,0)의 전역 자리, 부모 크기) — 따로 된 창은 (그 창, 창 geometry 왼쪽 위, spec 크기), 창 안은
        (플레이어 창, 그 안쪽 (0,0)의 전역 자리, 창 안쪽 크기): 도구 줄은 창 안 위젯의 자식이 아니라 형제(마스크 밖이라 자식이면 안 보임)."""
        holder = self._require_holder()
        if self._in_window:
            o = self._parent.mapToGlobal(QPoint(0, 0))
            return self._parent, (o.x(), o.y()), (self._parent.width(), self._parent.height())
        place = holder.geometry()
        return holder, (place.x(), place.y()), tuple(self._spec.geometry[2:])

    def _bar_target(self) -> Optional[Tuple[QWidget, Tuple[int, int], Tuple[Union[int, str], sr.Rect]]]:
        """도구 줄을 놓을 곳 (도구 줄의 부모, 부모 크기, (그릇 이름, 부모 기준 틀 자리)) — 끝의 것이 _bar_at에 적는 값. _place_toolbar가 놓는
        계산과 _bar_stale이 견주는 계산이 이 하나(_bar_space 기준). 그릇의 C++ 객체가 이미 지워졌으면 None — geometry를 읽기 전에 봄."""
        if sip.isdeleted(self._require_holder()):
            return None
        parent, (gx, gy), size = self._bar_space()
        x, y, w, h = self._rect
        return parent, size, (self._holder_key(), (x - gx, y - gy, w, h))

    # 영상 그림 따라가기 -----------------------------------------------------
    @property
    def following(self) -> bool:
        """영상 그림을 따라가는 중인지 — 닻이 있고 그 뒤 사용자가 틀이나 표시를 바꾸지 않았음(바꿨다면 닻은 낡음)."""
        anchor = self._follow
        return anchor is not None and self._follow_still_valid(anchor)

    def _follow_still_valid(self, anchor: dict) -> bool:
        """닻을 잡은 뒤 따라가기가 놓은 그대로인가 — 틀·화면·표시·되돌리기 기록이 다르면 사용자가 바꾼 것(그리기·지우기·고치기·옮기기·크기·R·되돌리기 …)."""
        return (self._spec, self._rect) == anchor["result"] and self._layer.snapshot() == anchor["result_snapshot"]

    def follow_picture(self, old: sr.Edges, new: sr.Edges) -> None:
        """보이는 영상 그림이 old → new로 바뀜 — 틀(map_rect 뒤 move_across)과 모든 표시 점을 같은 사상으로 따라가게 함(굵기·글자 크기 그대로).
        닻: 따라가기를 시작할 때(또는 사용자가 틀·표시를 바꾼 뒤)의 그림 old·틀·표시를 잡고, 이어지는 바뀜은 늘 닻에서 계산. 진행 중인 획·편집·끌기는
        마지막 자리에서 먼저 끝내고 떠 있는 문구 메뉴는 닫음. 끝난 틀·바쁜 틀은 아무것도 안 함. 숨은(away) 틀도 자리는 바뀜.
        다시 그리기(설계 §7.10 — 모듈 설명): 창 안의 틀 자리가 마지막 그림과 다른 창(틀이 든 창, 화면이 바뀌었으면 틀이 떠난 창도)은 같은
        차례에 바로 그림(동기 repaint), 나머지는 다음 차례(update). Mac은 창 크기를 바꾸는 동안 틀 창에 그리기를 주지 않아(따라가기 33·66번에
        그리기 1번) 다음 차례로 미루면 틀이 13~20pt 넘게 늦음. 단 플레이어 창의 왼쪽 위가 지난 따라가기(처음은 틀을 보일 때)와 달라졌고 붙인
        창(attached_overlay)에 든 틀이 그 창에 머문 채 옮겨지기만 하면(그림 크기 그대로 — sr.same_size) 다음 차례이고 도구 줄도 그대로: 플레이어
        창의 옮김(→ 여기)이 먼저 오고 창 서버가 붙인 창을 그 뒤에 함께 옮기므로 지금 그리거나 놓으면 옮긴 만큼 밀려 보임(진짜 빠른 끌기 실측 —
        아래로 87pt 세 프레임; 끄는 동안 6~11pt 엇갈림; 도구 줄은 검토 I-1). 플레이어 창이 그대로면(그림만 같은 크기로 옮겨짐 — 오른쪽 가장자리
        끌기) 창 서버가 옮기지 않으므로 바로 그림(검토 I-2). 창 서버가 창을 옮기지 않거나(화면 위로) 되돌리면 창의 옮김 다음 차례 확인
        (_overlay_moved)·settle이 바로 그리고 도구 줄을 놓음. 붙었는지는 그리는 때의 상태 — 부른 쪽(player_screenshot)은
        이 뒤에 set_attached를 부르므로 이번에 플레이어 화면으로 넘어온 틀은 아직 안 붙은 창이라 바로 그림.
        이벤트 처리기(타이머)에서 불리므로 예외는 _handler_failed."""
        if self._finished or self._busy:
            return
        try:
            self._finish_missed_release()
            self._close_phrase_ui()
            anchor = self._follow
            if anchor is None or not self._follow_still_valid(anchor):
                marks, history = self._layer.snapshot()
                anchor = self._follow = {"old": old, "rect": self._rect, "snapshot": (marks, history)}
            left = self._screen_index(self._spec)
            spot = self._parent_spot()
            window_moved, self._parent_at = spot != self._parent_at, spot
            self._layer.restore_mapped(anchor["snapshot"], lambda x, y: sr.map_point((x, y), anchor["old"], new))
            self._spec, self._rect = sr.move_across(sr.map_rect(anchor["rect"], anchor["old"], new), 0, 0, self._spec, self.screens)
            anchor["result"] = (self._spec, self._rect)
            anchor["result_snapshot"] = self._layer.snapshot()
            self._emit_layer_state()
            holder = self._screen_index(self._spec)
            carried = (window_moved and holder == left and sr.same_size(old, new)
                       and self.attached_overlay is self._overlays[holder])
            self._frame_changed(now=not carried, keep_bar=carried)
        except Exception:
            self._handler_failed("영상 그림을 따라 틀을 옮기다가 오류가 났습니다")

    def _frame_changed(self, now: bool = False, keep_bar: bool = False) -> None:
        """틀의 자리·크기·화면이 바뀜 — 도구 줄을 다시 놓고, 새 틀 밖이 된 지우개 동그라미는 거두고, 모든 창을 다시 그림: now면 창 안의 틀
        자리가 마지막 그림과 다른 창(_stale)은 같은 차례에 바로(동기 repaint — 도구 줄도 같은 그림에), 나머지는 다음 차례(update).
        keep_bar면 도구 줄을 그대로 둠 — 창 서버가 붙인 틀 창을 플레이어 창과 함께 옮길 따라가기(follow_picture의 carried): 아직 옮기기 전의
        창 자리로 놓으면 옮긴 뒤 옮긴 만큼 틀에서 떨어짐. 창 안의 틀 자리가 달라졌으면 창이 옮겨진 다음 차례 확인(_catch_up)·settle이 놓음.
        맨 앞에서 그릇을 다시 고름(_choose_holder — 누르는 중이면 틀이 창 밖·다른 화면으로 나간 그 순간에 따로 된 창으로). 창 안이면
        (설계 §7.11.4): 도구 줄 → 동그라미 → 창 안 위젯의 자리·마스크(_fit_host — 바뀌었으면 그 안에서 update; 플레이어 창이 옮겨지기만 하면
        창 안 자리가 그대로라 아무것도 안 함), 틀 창은 틀을 그려 둔 것(_stale — 막 창 안으로 바뀐 뒤; 틀이 떠나온 다른 화면의 창도)만 다음
        그림에서 지움(update — 창 안 위젯의 update 뒤에 청함: 새 그릇이 먼저 그리고 옛 그릇은 그 뒤에 비움. 같은 차례에 바로(repaint) 지우면
        창 안 위젯이 그리기 전 한 프레임 틀이 사라짐). now와 상관없이 창 안에서는 모두 다음 그림(창 안 위젯은 영상과 한 그림), 따라가기마다
        화면 크기의 투명 창을 다시 그리지 않음."""
        materials = self._choose_holder()
        if not keep_bar:
            self._place_toolbar()
        ring = self._ring       # 거두기 전 값 — 창 안이면 동그라미가 있었는지로 다시 그릴지 정함
        if ring is not None and self._ring_at(ring) is None:
            self._ring = None   # 새 틀 밖이 된 지우개 동그라미는 거둠 (두 그릇 모두)
        if self._in_window:
            host = self._live_host()
            if not self._fit_host(materials) and ring is not None and host is not None:
                host.update()       # 동그라미는 포인터의 전역 자리 — 창과 함께 옮겨진 틀(자리·마스크 그대로)에서도 위젯 안 자리가 달라졌거나 방금 거뒀음
            for index in sorted(self._stale()):
                self._overlays[index].update()
            return
        stale = self._stale() if now else set()
        for index, overlay in enumerate(self._overlays):
            if not sip.isdeleted(overlay):
                if index in stale:
                    overlay.repaint()
                else:
                    overlay.update()
