# -*- coding: utf-8 -*-
"""(Mac) 4K H.264 메모리 캐시를 플레이어에 잇는 얇은 믹스인 (PlayerH264CacheMixin) — Settings → 재생 디코더 (Mac) 아래 하위 메뉴
'4K H.264 메모리 ▸'(끔·10~50% — 그 Mac의 GB·4K 초)·고르면 이 창에 바로·영상을 열고 첫 그림 뒤에 보관을 붙이기.

잇기만 한다: 비율 규칙·prefs.json·환경 변수는 mac_h264_cache, 메뉴 숫자는 h264_cache_rules.menu_numbers, 몫 장부는 native_frame_store.REGISTRY,
보관을 만들고 채우고 닫는 일은 캡처(mac_native_source.NativeVTCapture의 start_memory_cache·stop_memory_cache·release)의 몫이고 이 모듈은
부르기만 한다. VideoPlayerBase의 부모 클래스로 붙음(PlayerFastSeekMixin 바로 뒤). 이름은 모두 `h264_cache`가 들어가 다른 믹스인과 겹치지
않는다. player_base를 모듈 수준에서 import하지 말 것 (순환).

붙는 자리(player_base·player_color·player_playback의 한 줄씩):
- create_menu_bar: 재생 디코더 하위 메뉴의 '빠른 탐색' 다음 _add_h264_cache_menu — macOS에서만(그 밖은 h264_cache_menu = None·
  h264_cache_actions = {}, 메뉴는 그대로).
- _sync_decoder_menu: _sync_h264_cache_menu (유효 디코더·언어가 바뀌면 다시 맞춤 — 항목 글(숫자)도 여기서 지금 언어로 다시 넣음).
- _sync_color_menu 끝: _sync_h264_cache_menu (색이 꺼지면 H.264가 예전 방식으로 열려 쓰이지 않음 — 활성·툴팁이 색을 따름).
- _native_or_pipe_capture의 네이티브 성공 길: _h264_cache_attach — 보관은 열기 길 밖(Qt 차례 — 첫 그림 뒤)에서 만듦. 바꿔 끼우기(디코더·색)와
  B 열기도 _native_or_pipe_capture를 지나므로 이 한 자리로 덮음.
- open_file 맨 앞(_hover_thumbs_pause 곁, 새 캡처를 열기 전): _h264_cache_pause — 열린 A·B에 살아 있는 보관이 있으면 프로세스 시계를 한 번
  건드려 옛 파일의 채움기를 0.3초 쉬게(끝 검토 I-5 — 채우는 도중 ↑↓로 넘길 때 ffprobe·새 캡처 열기와 채움 디코드가 겹치지 않게; 네이티브
  캡처를 여는 구간 자체는 그 생성자가 시계를 올려 둠). 보관이 없으면 아무것도 안 함.
- open_file이 바꿔 끼울 쪽의 옛 캡처를 놓는 두 자리(A·B — 새 캡처를 연 뒤): _h264_cache_release_replaced(옛, 새) — 같은 파일을 다시 연
  것이면(열쇠가 같음 — native_store_handover) 옛 보관을 닫지 않고 맡긴 뒤 놓고, 그 맡김을 닫는 일(_h264_cache_drop_parked)을 다음 Qt 차례에
  예약: 새 캡처의 붙이기(_h264_cache_attach — 새 캡처를 열 때 이미 예약)가 같은 차례 순서(QTimer.singleShot(0) — 먼저 넣은 것이 먼저)로
  먼저 돌아 넘겨받고, 아무도 안 가져갔으면(붙이기 전에 껐거나 바꿨음·대상 아님) 그 뒤에 닫음 — 맡김은 한 Qt 차례보다 오래 살지 않음.
  다른 파일·이미지 시퀀스·파이프/cv2로 연 영상(열쇠가 다르거나 없음)은 맡기지 않아 지금처럼 그 자리에서 닫힘(열기 실패는 옛 캡처를 놓지
  않음). 그 밖의 놓는 길(B 닫기·바꿔 끼우기·job 바꾸기·창 닫기)은 맡기지 않음.
- _release_resources_on_close(창 닫기 — 캡처를 놓은 뒤): _h264_cache_close_parked — 아직 남은 맡김(다시 연 직후 Qt 차례 전에 닫는 창)을 닫음.

- create_overlay_controls·_init_hover_thumbs 뒤(슬라이더가 창 안에 들어간 뒤): _init_h264_cache_bar — macOS에서만 메인 슬라이더 위의 얇은 줄
  (cache_bar.CacheBar — A의 보관에 올라간 구간, 2026-12-08 사용자 요청)과 그 타이머(CACHE_BAR_TICK_MS). 그 밖은 h264_cache_bar = None·타이머 None.
- set_dark_theme·set_light_theme: _h264_cache_bar_theme (줄 색이 테마를 따름), _release_resources_on_close: _h264_cache_bar_stop.

줄의 틱(_h264_cache_bar_tick)은 cap_a의 살아 있는 보관만 봄(메인 슬라이더 = A의 시간줄 — B의 보관·오버레이 슬라이더는 그리지 않음): 보관이 있으면
store.ranges() 한 번(잠금 한 번)을 줄에 넘기고(줄은 같은 값이면 다시 그리지 않음), 없으면 숨기고 타이머를 멈춤. 타이머는 살아 있는 보관이 있을 때만
돎 — 붙일 때(_h264_cache_start)·메뉴로 켤 때(set_h264_cache) _h264_cache_bar_wake가 바로 한 번 틱하고 보관이 있으면 시작, 틱에서 보관이 없으면
스스로 멈춤(파일을 바꾸거나 끄면 다음 틱에서).

보관을 닫는 것은 캡처의 몫 — 플레이어가 캡처를 놓는 길(B 닫기·파일 바꿈·바꿔 끼우기·창 닫기)은 모두 release()를 부르고, release가 보관을
닫으면 장부가 남은 보관의 몫을 다시 나눈다(그래서 플레이어 쪽에 닫는 줄이 없음). 예외는 같은 파일을 다시 열 때의 맡김(위 '붙는 자리') —
맡긴 보관은 넘겨받은 캡처의 것이 되거나 다음 Qt 차례·창 닫기에 이 믹스인이 닫음. 상태 변화(켬·끔·붙임·안전장치·넘겨받음)는 기록 줄만 —
창은 저장 실패 하나뿐.
"""

import sys
import traceback

from PyQt5.QtCore import QTimer
from PyQt5.QtWidgets import QAction, QActionGroup, QMessageBox

from yesoncheck import (error_window, frame_cache_budget, h264_cache_rules, mac_h264_cache, mac_native_gate, native_store_handover, ui_text,
                        user_files)
from yesoncheck.mac_h264_cache import LOG_PREFIX
from yesoncheck.movie_pipe_source import movie_source_mode
from yesoncheck.native_frame_store import REGISTRY

CACHE_BAR_TICK_MS = 250  # 줄을 맞추는 간격 — 채움 45장/초면 한 번에 약 11장씩 자람(보기에 충분하고 GUI 일은 잠금 한 번)


class PlayerH264CacheMixin:
    """VideoPlayer의 4K H.264 메모리 — 하위 메뉴·고르기·열면 붙이기 (모듈 설명)."""

    def _add_h264_cache_menu(self, decoder_menu) -> None:
        """(macOS — 재생 디코더 하위 메뉴) 하위 메뉴 '4K H.264 메모리'(h264_cache_menu) + 한 번에 하나인 항목 여섯(h264_cache_actions —
        비율 → 항목, mac_h264_cache.PERCENTS 차례; 0 = 끔). 고르면 set_h264_cache. 그 밖은 h264_cache_menu = None·h264_cache_actions = {}만.
        숫자 항목의 글은 _sync_h264_cache_menu가 넣음(그 Mac의 물리 RAM — 부를 때 읽음)."""
        self.h264_cache_menu = None
        self.h264_cache_actions = {}
        if sys.platform != "darwin" or decoder_menu is None:
            return
        menu = decoder_menu.addMenu("")
        self._menu_text(menu.menuAction(), mac_h264_cache.MENU_KEY)
        menu.setToolTipsVisible(True)  # 비활성 사유·설명을 툴팁으로
        group = QActionGroup(menu)
        group.setExclusive(True)
        actions = {}
        for percent in mac_h264_cache.PERCENTS:
            action = menu.addAction("")
            if percent == 0:
                self._menu_text(action, mac_h264_cache.OFF_KEY)
            else:
                action.setMenuRole(QAction.NoRole)  # _menu_text와 같은 까닭 — 글은 맞춤 함수가 숫자와 함께 넣음
            action.setCheckable(True)
            group.addAction(action)
            action.triggered.connect(lambda checked, value=percent: self.set_h264_cache(value))
            actions[percent] = action
        self.h264_cache_menu = menu
        self.h264_cache_actions = actions

    def _sync_h264_cache_menu(self) -> None:
        """항목 글·체크·활성·툴팁을 지금 상태에 맞춤. 글: 끔, 그 밖 ITEM_KEY(비율·GB·4K 초 — menu_numbers(비율, 물리 RAM)) + 기본 비율이면
        그 Mac의 기본 비율(Apple Silicon은 끔 항목)이면 DEFAULT_SUFFIX_KEY. 체크 = mac_h264_cache.effective()[0]과 같은 항목(환경 변수의 소수 비율이면 체크 없음). 쓰이지 않는 설정이면 하위
        메뉴 줄과 안의 항목 모두 비활성(Mac 메뉴 막대는 하위 메뉴 줄만 끄면 다시 켜짐 — 안의 항목이 회색) + 사유(첫째 맞는 것): YESONCHECK_MOVIE_SOURCE=cv2(settings.decoder.cv2_tip) · 유효 디코더 ffmpeg(NOT_NATIVE) · 색이 이
        창에 걸리지 않음(COLOR_OFF — H.264가 예전 방식으로 열림) · 환경 변수가 덮음(ENV_TIP). 그 밖은 활성 + TIP. 하위 메뉴가 없으면(macOS
        아님) 할 일 없음, videoWidget이 아직 없으면(메뉴가 initUI보다 먼저) 글·체크만 — 활성·툴팁은 _color_widget_ready 끝의 _sync_color_menu가
        부를 때."""
        menu = getattr(self, "h264_cache_menu", None)
        if menu is None:
            return
        percent, source = mac_h264_cache.effective()
        ram_total = frame_cache_budget.memory_snapshot()[0]
        default = mac_h264_cache.default_percent()
        for value, action in self.h264_cache_actions.items():
            if value != 0:
                gb, seconds = h264_cache_rules.menu_numbers(value, ram_total)
                text = ui_text.text(mac_h264_cache.ITEM_KEY, percent=value, gb=gb, seconds=seconds)
                if value == default:
                    text += ui_text.text(mac_h264_cache.DEFAULT_SUFFIX_KEY)
                action.setText(text)
            elif default == 0:  # Apple Silicon — '(기본)'이 끔 항목에 (Intel은 이 항목의 글을 건드리지 않음)
                action.setText(ui_text.text(mac_h264_cache.OFF_KEY) + ui_text.text(mac_h264_cache.DEFAULT_SUFFIX_KEY))
            action.setChecked(value == percent)
        if getattr(self, "videoWidget", None) is None:
            return
        if movie_source_mode() == "cv2":
            active, tip = False, ui_text.text("settings.decoder.cv2_tip")
        elif mac_native_gate.effective_decoder()[0] != "videotoolbox":
            active, tip = False, ui_text.text(mac_h264_cache.NOT_NATIVE_TIP_KEY)
        elif not self._color_applies():
            active, tip = False, ui_text.text(mac_h264_cache.COLOR_OFF_TIP_KEY)
        elif source.startswith(mac_h264_cache.ENV_SOURCE_PREFIX):
            active, tip = False, ui_text.text(mac_h264_cache.ENV_TIP_KEY, source=source)
        else:
            active, tip = True, ui_text.text(mac_h264_cache.TIP_KEY)
        menu.menuAction().setEnabled(active)  # Qt가 그리는 메뉴(영상 영역 우클릭 등)에서 하위 메뉴 줄을 회색으로
        menu.menuAction().setToolTip(tip)
        for action in self.h264_cache_actions.values():
            action.setEnabled(active)  # Mac 메뉴 막대는 하위 메뉴 줄만 끄면 메뉴 막대를 다시 맞출 때 다시 켜짐 — 안의 항목마다 꺼야 꺼진 채
            action.setToolTip(tip)

    def set_h264_cache(self, percent: int) -> None:
        """(메뉴 슬롯) 고른 비율을 prefs.json에 저장하고 이 창에 바로 (이미 열린 다른 창은 다음에 켤 때부터).
        ① 저장 — 실패(깨진 파일·쓰기·잠금 시간 초과)면 트레이스백 + 창(SETTINGS_TITLE) + 체크 되돌림, 캐시·보관 그대로(저장하지 못한 설정을
        몰래 적용하지 않음) ② 캐시(출처 prefs.json) ③ 기록 `[H.264 메모리] 설정: <끔|n%> (Settings 메뉴)` ④ 열린 A·B 중 start_memory_cache가
        있는 캡처에: 끔 → stop_memory_cache, 켬 → 장부 refresh(줄임·늘림을 살아 있는 보관에 바로 — 창 밖은 놓음) 뒤 보관이 있으면 rearm()
        (안전장치로 멈춘 보관도 다시 채움 — 메모리가 여전히 모자라면 채움기가 곧 다시 멈추고 기록), 없으면 start_memory_cache ⑤ 메뉴를 맞춤.
        위치·재생·frame_cache는 건드리지 않음. 본문의 예외는 슬롯 밖으로 내보내지 않음(PyQt5가 프로세스를 끝냄) — 기록 + 오류 창(report_from_handler)."""
        try:
            try:
                mac_h264_cache.save_percent(percent)
            except (user_files.UserFileError, OSError) as exc:  # 잠금 시간 초과(TimeoutError)도 OSError
                traceback.print_exc()
                QMessageBox.critical(self, mac_h264_cache.SETTINGS_TITLE, f"설정을 저장하지 못해 바꾸지 않았습니다.\n{exc}")
                self._sync_h264_cache_menu()
                return
            mac_h264_cache.set_preferred(percent, mac_h264_cache.SOURCE_PREFS)
            print(f"{LOG_PREFIX} 설정: {'끔' if percent == 0 else f'{percent}%'} (Settings 메뉴)", flush=True)
            caps = [cap for cap in (self.cap_a, self.cap_b) if cap is not None and hasattr(cap, "start_memory_cache")]
            if mac_h264_cache.active():
                REGISTRY.refresh()
                for cap in caps:
                    store = cap.memory_cache
                    if store is not None:
                        store.rearm()
                    else:
                        cap.start_memory_cache()
            else:
                for cap in caps:
                    cap.stop_memory_cache()
            self._sync_h264_cache_menu()
            self._h264_cache_bar_wake()
        except BaseException:
            error_window.report_from_handler(LOG_PREFIX, "4K H.264 메모리 설정을 바꾸다 오류가 났습니다")

    def _h264_cache_pause(self) -> None:
        """(open_file 맨 앞 — 새 캡처를 열기 전) 열린 cap_a·cap_b 중 살아 있는(닫히지 않은) 보관이 있으면 프로세스의 네이티브 read 시계
        (mac_native_source.NATIVE_READS — 채움기의 '쉬는 때')를 한 번 건드림(enter + leave): 그때부터 0.3초 동안 옛 파일의 채움기가 꺼내지
        않아, 넘기는 파일의 ffprobe·열기 앞부분(다음 파일이 네이티브가 아닐 때의 열기 포함)과 4K 채움 디코드가 겹치지 않음(슬라이더 썸네일의
        _hover_thumbs_pause와 같은 까닭). 보관이 없으면 아무것도 안 함 — 그 모듈을 새로 불러오지 않음(보관이 있다는 것은 이미 불러왔다는 뜻이라
        sys.modules에서만 찾음: Windows·네이티브를 쓰지 않는 창은 그대로). 알림 없음. 예외는 열기를 막지 않게 밖으로 내지 않음 — 기록 + 오류 창
        (report_from_handler)."""
        try:
            for cap in (self.cap_a, self.cap_b):
                store = getattr(cap, "memory_cache", None)
                if store is not None and not store.closed:
                    module = sys.modules.get("yesoncheck.mac_native_source")
                    if module is not None:
                        module.NATIVE_READS.enter()
                        module.NATIVE_READS.leave()
                    return
        except BaseException:
            error_window.report_from_handler(LOG_PREFIX, "파일을 열기 전에 4K H.264 채움기를 쉬게 하다 오류가 났습니다")

    def _h264_cache_attach(self, cap) -> None:
        """(_native_or_pipe_capture의 네이티브 성공 길) 설정이 켜져 있고(macOS·mac_h264_cache.active()) 보관을 아는 캡처면 Qt 차례에 붙이기를
        예약 — 열기 길 안에서 보관을 만들지 않음(첫 그림을 늦추지 않게: open_file은 첫 그림까지 그린 뒤 돌아옴). 그 밖은 아무것도 안 함."""
        if sys.platform == "darwin" and mac_h264_cache.active() and hasattr(cap, "start_memory_cache"):
            QTimer.singleShot(0, lambda: self._h264_cache_start(cap))

    def _h264_cache_release_replaced(self, old, new) -> None:
        """(open_file — 바꿔 끼울 쪽의 옛 캡처 old를 새 캡처 new를 연 뒤 놓는 자리) old가 보관을 맡길 줄 알면(park_memory_cache — 네이티브
        캡처) 먼저 맡겨 보고(같은 파일·살아 있는 보관일 때만 표를 줌 — 그 밖은 None이라 지금 그대로) old.release()(맡기다 예외여도 놓음 —
        예외는 그대로 올림: open_file을 부른 쪽의 길). 표가 있으면 _h264_cache_drop_parked를 다음 Qt 차례에 예약 — 새 캡처의 붙이기 예약
        (새 캡처를 열 때 이미 넣음) 뒤라 넘겨받기가 먼저(모듈 설명의 '붙는 자리'). 그 예약은 release가 예외여도 함(안쪽 finally — 맡긴 보관은
        채움기가 멈춰 지켜보는 스레드가 없는 wired 메모리라 창을 닫을 때까지 남기지 않게; release의 예외는 그대로 올라감).
        Windows·cv2·파이프·시퀀스 캡처는 release만."""
        park = getattr(old, "park_memory_cache", None)
        ticket = None
        try:
            if park is not None:
                ticket = park(new)
        finally:
            try:
                old.release()
            finally:
                if ticket is not None:
                    QTimer.singleShot(0, lambda: self._h264_cache_drop_parked(ticket))

    def _h264_cache_drop_parked(self, ticket) -> None:
        """(Qt 차례 — 맡긴 open_file 다음, 새 캡처의 붙이기 뒤) 그 맡김을 아무도 넘겨받지 않았으면 닫음(native_store_handover.SLOT.discard —
        기록 한 줄, 장부에서 빠지고 쥔 프레임은 놓기 스레드로). 넘겨받았으면 아무것도 안 함. 예외는 Qt 루프로 내보내지 않음 — 기록 + 오류 창
        (report_from_handler)."""
        try:
            native_store_handover.SLOT.discard(ticket)
        except BaseException:
            error_window.report_from_handler(LOG_PREFIX, "넘겨받지 않은 4K H.264 보관을 닫다 오류가 났습니다")

    def _h264_cache_close_parked(self) -> None:
        """(창을 닫을 때 — 캡처를 놓은 뒤) 남은 맡김을 모두 닫음(다시 연 직후 Qt 차례가 오기 전에 닫는 창 — 예약한 닫기는 돌지 않을 수 있음).
        맡김이 없으면 아무것도 안 함. 예외는 창 닫기를 막지 않게 여기서 기록(stderr) + 트레이스백 — 창은 띄우지 않음(닫히는 창)."""
        try:
            native_store_handover.SLOT.close_all(native_store_handover.WHY_WINDOW_CLOSED)
        except Exception:
            print(f"{LOG_PREFIX} 창을 닫으며 맡긴 보관을 닫지 못했습니다", file=sys.stderr, flush=True)
            traceback.print_exc()

    def _h264_cache_start(self, cap) -> None:
        """(Qt 차례 — _h264_cache_attach) 그 캡처가 아직 cap_a나 cap_b이고 설정이 아직 켜져 있으면 start_memory_cache (그사이 놓았거나 껐으면
        아무것도 안 함). 예외는 Qt 루프로 내보내지 않음 — 기록 + 오류 창(report_from_handler)."""
        try:
            if (cap is self.cap_a or cap is self.cap_b) and mac_h264_cache.active():
                cap.start_memory_cache()
                self._h264_cache_bar_wake()
        except BaseException:
            error_window.report_from_handler(LOG_PREFIX, "4K H.264 보관을 붙이다 오류가 났습니다")

    # --- 메모리에 올라간 구간을 보이는 얇은 줄 (Mac — 모듈 설명) ---

    def _init_h264_cache_bar(self) -> None:
        """(창을 만들 때 — positionScroll이 창 안에 들어간 뒤) macOS면 줄(h264_cache_bar — 메인 슬라이더의 자식, 숨김)과 타이머
        (_h264_cache_bar_timer — 간격 CACHE_BAR_TICK_MS, 멈춘 채). 그 밖(Windows·Linux)은 둘 다 None — 위젯도 타이머도 없음."""
        self.h264_cache_bar = None
        self._h264_cache_bar_timer = None
        if sys.platform != "darwin":
            return
        from yesoncheck.cache_bar import CacheBar

        self.h264_cache_bar = CacheBar(self.positionScroll)
        self.h264_cache_bar.set_dark(getattr(self, "current_theme", "dark") == "dark")
        timer = QTimer(self)
        timer.setInterval(CACHE_BAR_TICK_MS)
        timer.timeout.connect(self._h264_cache_bar_tick)
        self._h264_cache_bar_timer = timer

    def _h264_cache_bar_store(self):
        """cap_a의 보관(닫혔어도) 또는 None — B의 보관은 보지 않음."""
        return getattr(self.cap_a, "memory_cache", None)

    def _h264_cache_bar_tick(self) -> None:
        """(타이머 슬롯) cap_a에 보관이 있으면 줄에 그 구간(store.ranges() — 잠금 한 번)과 장수를 넘김. 구간이 비었는데 보관이 닫혔거나 보관이
        없으면 숨기고 타이머를 멈춤(살아 있는 빈 보관이면 숨긴 채 계속 — 곧 채움). 줄이 없으면(macOS 아님) 할 일 없음. 본문의 예외는 슬롯 밖으로
        내보내지 않음 — 타이머를 멈추고 기록 + 오류 창(report_from_handler; 멈추지 않으면 250ms마다 창이 쌓임)."""
        bar = getattr(self, "h264_cache_bar", None)
        if bar is None:
            return
        try:
            store = self._h264_cache_bar_store()
            ranges = [] if store is None else store.ranges()
            if store is None or (not ranges and store.closed):
                bar.set_ranges([], 0)
                self._h264_cache_bar_timer.stop()
                return
            bar.set_ranges(ranges, store.count)
        except BaseException:
            self._h264_cache_bar_timer.stop()
            error_window.report_from_handler(LOG_PREFIX, "메모리 구간 줄을 맞추다 오류가 났습니다")

    def _h264_cache_bar_wake(self) -> None:
        """(보관을 붙인 뒤·메뉴로 바꾼 뒤) 바로 한 번 틱하고, cap_a에 살아 있는 보관이 있으면 타이머를 시작(이미 돌면 그대로).
        줄이 없으면(macOS 아님) 할 일 없음. 예외는 부른 쪽(이미 막힌 슬롯 안)이 받음."""
        if getattr(self, "h264_cache_bar", None) is None:
            return
        self._h264_cache_bar_tick()
        store = self._h264_cache_bar_store()
        if store is not None and not store.closed and not self._h264_cache_bar_timer.isActive():
            self._h264_cache_bar_timer.start()

    def _h264_cache_bar_theme(self, dark: bool) -> None:
        """(set_dark_theme·set_light_theme) 줄 색을 테마에 — 줄이 없으면 할 일 없음."""
        bar = getattr(self, "h264_cache_bar", None)
        if bar is not None:
            bar.set_dark(dark)

    def _h264_cache_bar_stop(self) -> None:
        """(창을 닫을 때) 타이머를 멈춤 — 없으면 할 일 없음."""
        timer = getattr(self, "_h264_cache_bar_timer", None)
        if timer is not None:
            timer.stop()
