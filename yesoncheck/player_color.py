# -*- coding: utf-8 -*-
"""Settings → 'QuickTime과 같은 색 (Mac)'을 플레이어에 잇는 얇은 믹스인 (PlayerColorMixin) — 메뉴 항목·고르기·색 실패 받기·열 때 기록.

잇기만 한다: 켬/끔 규칙·prefs.json 읽기·쓰기·환경 변수·이 창의 실패 상태는 mac_color, 색 기준·LUT는 mac_colorsync, 그리기는 gl_video_item(VideoFrameItem)의
몫이고 이 모듈은 부르기만 한다. VideoPlayerBase의 부모 클래스로 붙음(PlayerHoverThumbsMixin 바로 뒤). 이름은 모두 `color`·`quicktime_color`가 들어가
다른 믹스인과 겹치지 않는다. player_base를 모듈 수준에서 import하지 말 것 (순환).

붙는 자리(player_base·video_widget·player_playback의 한 줄씩):
- create_menu_bar: 재생 디코더 블록 바로 뒤 _add_quicktime_color_menu — Mac에서는 '재생 디코더 (Mac)' 바로 아래. macOS가 아니면 항목이 없음
  (quicktime_color_action = None — Windows·Linux의 메뉴는 그대로). 메뉴는 initUI보다 먼저 만들어지므로 그때는 체크만 맞춤.
- initUI: streamPaintFailed 연결 바로 뒤 _color_widget_ready — 위젯의 colorConversionFailed(스트림 아이템의 색 실패 — Qt 루프에서)를 받고 메뉴를 다시 맞춤.
  macOS의 스트림 아이템 창이면 창에 Move 필터(_ColorMoveFilter — 창 핸들의 screenChanged도 이음)를 검: 색이 켜져 있고 창이 속한 화면의 모니터가 바뀌면
  아이템을 바로 다시 그리고, 옮기기가 멎고 0.25초 뒤 창 폭을 1픽셀 바꿨다 다음 차례에 되돌려 창의 GL 표면을 새로 만들게 함(_color_refresh_surface —
  표면이 옛 모니터의 색공간 표지를 단 채 남으면 macOS가 변환을 한 번 더 걺; NSWindow.setColorSpace_는 쓰지 않음). 멈춘 화면을
  다른 모니터로 옮겨도 옛 모니터의 색이 남지 않게 — 같은 모니터 안에서는 다시 그리지 않음).
- retranslate_settings_menus 끝: _sync_color_menu (툴팁은 상태에 따라 바뀌어 여기서 다시 넣음).
- open_file(성공 길 — show_file_names 바로 앞)·_swap_movie_captures(디코더·색 전환에서 바꿔 끼운 쪽마다): _color_note_opened — 켜져 있는데 변환이 안 걸리는
  영상(이미지 시퀀스·네이티브가 아닌 영상)을 기록으로 드러내고, 걸리는 영상은 그 기준을 기록. 꺼진 길은 검사 하나뿐(그 밖의 호출 0).

색 실패는 큰 소리 폴백: 아이템이 이미 기록·오류 창 1회·변환 없는 다시 그리기를 했으므로 여기서는 이 창(프로세스)을 실패로 표시(mac_color.fail_session —
그래야 mac_color.active()가 거짓이 되어 이 창의 다른 면·다음 파일도 변환하지 않음)하고 기록 한 줄 + 메뉴(체크 해제·툴팁에 사유). prefs.json은 쓰지 않음
(다음 창은 다시 시도). 메뉴에서 다시 켜면 실패를 지우고 아이템의 색 걸쇠를 풀어 다시 해 본다.
"""

import os
import sys
import traceback

from PyQt5.QtCore import QEvent, QObject, QPoint, Qt, QTimer
from PyQt5.QtWidgets import QMessageBox

from yesoncheck import error_window, mac_color, mac_colorsync, mac_prefs, ui_text, user_files
from yesoncheck.gl_video_item import window_screen_center
from yesoncheck.mac_color import LOG_PREFIX
from yesoncheck.mac_native_gate import COLOR_CODECS
from yesoncheck.sequence_source import ImageSequenceCapture

SURFACE_REFRESH_DELAY_MS = 250  # 모니터가 바뀐 뒤 옮기기가 멎고 이만큼 지나면 창 표면을 새로 만들게 함 (Move가 오면 다시 셈)
SURFACE_REFRESH_LOG = f"{LOG_PREFIX} 모니터가 바뀌어 창 표면을 새로 만듦"


class PlayerColorMixin:
    """VideoPlayer의 'QuickTime과 같은 색 (Mac)' — 메뉴·고르기·색 실패 받기·열 때 기록 (모듈 설명)."""

    def _add_quicktime_color_menu(self, settings_menu) -> None:
        """Settings → QuickTime과 같은 색 (Mac) — 체크 가능한 항목 하나 (macOS만). 그 밖은 quicktime_color_action = None만."""
        self.quicktime_color_action = None
        self._color_surface_resizing = False  # 표면 새로 만들기의 1픽셀 크기 변화 ~ 되돌리기 사이만 참 — player_base.resizeEvent가 V 모드 컨트롤러를 옮기지 않게
        self._color_wipe_mixed = False  # 스트림 아이템이 '한쪽만 변환할 수 있는 와이프라 양쪽 모두 변환 없이' 그리는 중 (_on_color_wipe_mixed)
        if sys.platform != "darwin":
            return
        settings_menu.setToolTipsVisible(True)  # 비활성 사유·실패 사유를 툴팁으로 알림
        action = self._menu_text(settings_menu.addAction(""), mac_color.MENU_KEY)
        action.setCheckable(True)
        action.triggered.connect(lambda checked: self.set_quicktime_color(checked))
        self.quicktime_color_action = action
        self._sync_color_menu()

    def _color_widget_ready(self) -> None:
        """(initUI — videoWidget을 만든 뒤) 위젯의 색 실패 신호를 받고, GL이 아닌 창이면 켜져 있을 때 기록 한 줄, 메뉴를 맞춤.
        macOS의 스트림 아이템 창이면 창의 Move를 보는 작은 필터(_ColorMoveFilter)를 창에 검 — 멈춘 화면을 다른 모니터로 옮기면 paint가 오지 않을 수
        있어(배율이 같은 두 모니터) 옛 모니터의 색이 남으므로. 그 밖(Windows·Linux·GL이 아닌 창)은 걸지 않음(_color_move_filter = None)."""
        self.videoWidget.colorConversionFailed.connect(self._on_color_failed)
        self.videoWidget.colorWipeMixed.connect(self._on_color_wipe_mixed)
        self._color_move_filter = None
        self._color_surface_timer = None
        self._color_screen_handle = None  # screenChanged를 이은 창 핸들 (창을 보인 뒤에야 생김 — 필터가 처음 볼 때 한 번 잇음)
        self._color_surface_display = None  # 창 표면이 맞다고 아는 모니터 — 그린 모니터(아이템)와 따로 기억 (처음 판정 때 지금 모니터로)
        self._color_last_display = None  # 앞 판정의 모니터 — 바로 다시 그리기를 넘을 때만 (변환 안 하는 그림이면 Move마다 4K를 다시 그리지 않게)
        # 마지막 새로 만들기 뒤 모니터가 한 번이라도 바뀌었음(넘었다 되돌아온 것 포함)·메뉴로 켰음 — 다음 타이머가 어디서 멎든 한 번 새로 만듦.
        # 멎은 때의 조건(최소화·숨김·전체화면·끔)으로 건너뛰면 그대로 남아 다음 판정(창 상태가 돌아옴 등)이 타이머를 다시 검
        self._color_surface_dirty = False
        if sys.platform == "darwin" and self.videoWidget.video_item_stream:
            self._color_move_filter = _ColorMoveFilter(self)  # 창이 parent — 창과 함께 지워지고 참조도 쥠
            self.installEventFilter(self._color_move_filter)
            timer = QTimer(self)  # 창의 자식 — 창을 닫으면 울리지 않음. 걸지 않은 채 둠(색이 켜져 있고 모니터가 바뀔 때만 start)
            timer.setSingleShot(True)
            timer.setInterval(SURFACE_REFRESH_DELAY_MS)
            timer.timeout.connect(self._color_refresh_surface)
            self._color_surface_timer = timer
        if sys.platform == "darwin" and not self.videoWidget.video_item_stream and mac_color.effective()[0]:
            print(f"{LOG_PREFIX} 이 창은 GL 화면이 아니어서 색 변환을 쓸 수 없음 (표시={self.videoWidget.display_path()})", flush=True)
        self._sync_color_menu()

    def _sync_color_menu(self) -> None:
        """항목의 체크·활성·툴팁을 지금 상태에 맞춤 — 첫째 맞는 것: ① 스트림 아이템 아님 → 해제·비활성·NOT_GL ② 환경 변수가 덮음 → 그 값·비활성·ENV_TIP
        ③ 이 창이 실패함 → 해제·활성·FAILED_TIP(사유) ④ 그 밖 → 캐시 값·활성·TIP + SCOPE_TIP (켜져 있고 한쪽만 변환할 수 있는 와이프를 그리는 중이면
        끝에 줄 바꿈 + WIPE_MIXED_TIP). 항목이 없으면(macOS 아님) 할 일 없음,
        videoWidget이 아직 없으면(메뉴가 initUI보다 먼저) 체크만."""
        action = self.quicktime_color_action
        if action is None:
            return
        enabled, source = mac_color.effective()
        if getattr(self, "videoWidget", None) is None:
            action.setChecked(enabled)
            return
        if not self.videoWidget.video_item_stream:
            checked, active, tip = False, False, ui_text.text(mac_color.NOT_GL_TIP_KEY)
        elif source.startswith(mac_color.ENV_SOURCE_PREFIX):
            checked, active, tip = enabled, False, ui_text.text(mac_color.ENV_TIP_KEYS["on" if enabled else "off"])
        elif mac_color.failed_reason() is not None:
            checked, active, tip = False, True, ui_text.text(mac_color.FAILED_TIP_KEY).format(reason=mac_color.failed_reason())
        else:
            checked, active, tip = enabled, True, ui_text.text(mac_color.TIP_KEY) + ui_text.text(mac_color.SCOPE_TIP_KEY)
            if enabled and self._color_wipe_mixed:  # 변환이 걸려 있는데 지금 와이프는 양쪽 모두 변환 없이 그리는 중
                tip += "\n" + ui_text.text(mac_color.WIPE_MIXED_TIP_KEY)
        action.setChecked(checked)
        action.setEnabled(active)
        action.setToolTip(tip)
        self._sync_h264_cache_menu()  # (Mac) '4K H.264 메모리'는 색이 걸릴 때만 쓰임 — 활성·툴팁이 색을 따름 (PlayerH264CacheMixin)

    def set_quicktime_color(self, enabled: bool) -> None:
        """메뉴에서 고른 켬/끔을 prefs.json에 저장하고 이 창에 바로 적용 (이미 열린 다른 창은 다음에 켤 때부터). macOS 밖은 RuntimeError.
        ① 저장 — 파일에 이미 그 값이 적혀 있으면 쓰지 않음(키가 없으면 기본값과 같아도 적음 — 고른 값이 남게), 파일 값이 불리언이 아니면 트레이스백 뒤
           고른 값으로 고침; 실패(깨진 파일·쓰기·잠금 시간 초과)면
           트레이스백 + 창 1회 + 메뉴를 되돌리고 끝(캐시 그대로 — 저장하지 못한 설정을 이 창에만 몰래 적용하지 않음)
        ② 캐시(출처 prefs.json), 켬이면 이 창의 실패를 지우고 아이템의 색 걸쇠를 풂(다시 시도) ③ 기록 한 줄
        ④ 열린 H.264를 그 자리에서 바꿔 끼움(swap_movie_captures_for_color — 켜면 네이티브로, 끄면 cv2로; 번호·재생·와이프 B 자리 유지). 예상 못 한
           예외는 메뉴 슬롯 밖으로 내보내지 않고 기록 + 오류 창(report_from_handler) — 설정은 이미 저장·적용됨. 못 바꾼 쪽이 있으면(창은 그 길이 띄웠음)
           기록 한 줄 ⑤ 켬이면 열린 A·B마다 열 때 기록 — ④에서 바꾼 쪽은 바꿔 끼움이 이미 적었으므로 뺌(④가 예외를 냈으면 ⑤ 전체를 건너뜀)
        ⑥ 스트림 아이템을 다시 그림 ⑦ 메뉴를 맞춤."""
        if sys.platform != "darwin":
            raise RuntimeError(f"QuickTime과 같은 색 설정은 macOS 전용입니다 (이 시스템: {sys.platform})")
        try:
            try:
                saved = mac_color.read_enabled() if mac_color.PREF_KEY in mac_prefs.read_prefs() else None
            except ValueError:
                traceback.print_exc()
                saved = None
            if saved != enabled:
                mac_color.save_enabled(enabled)
        except (user_files.UserFileError, OSError, TimeoutError) as exc:
            traceback.print_exc()
            QMessageBox.critical(self, mac_color.SETTINGS_TITLE, f"설정을 저장하지 못해 바꾸지 않았습니다.\n{exc}")
            self._sync_color_menu()
            return
        mac_color.set_preferred(enabled, mac_color.SOURCE_PREFS)
        stream = self.videoWidget.video_item_stream
        if enabled:
            mac_color.clear_failure()
            if stream:
                self.videoWidget.video_item.reset_color_failure()
        print(f"{LOG_PREFIX} 설정: {'켬' if enabled else '끔'} (Settings 메뉴)", flush=True)
        try:
            ok, swapped = self.swap_movie_captures_for_color()
            if not ok:
                print(f"{LOG_PREFIX} 바꿔 끼우지 못한 쪽이 있음 — 그 쪽은 다음에 열 때부터", flush=True)
        except BaseException:  # 메뉴 슬롯 안 — 내보내면 PyQt5가 프로세스를 끝냄
            swapped = None  # 어느 쪽을 바꿨는지 모름 — ⑤를 건너뜀(이미 바꾼 쪽의 기준 줄이 두 번 남지 않게)
            error_window.report_from_handler(LOG_PREFIX, "열린 H.264를 바꿔 끼우다 오류가 났습니다")
        if enabled and swapped is not None:
            for side, cap, path in (("A", self.cap_a, self.filename_a), ("B", self.cap_b, self.filename_b)):
                if cap is not None and path and side not in swapped:
                    self._color_note_opened(side, path, cap)
        if stream:
            self.videoWidget.video_item.update()
        if enabled:
            self._color_schedule_forced_refresh()
        self._sync_color_menu()

    def _color_schedule_forced_refresh(self) -> None:
        """(메뉴로 켬 — 보이는 macOS 스트림 창만) 창 표면을 한 번 새로 만들게 타이머를 검: 끈 동안 모니터를 넘은 창의 표면은 이미 옛 모니터의 표지일 수
        있음(끈 길에서도 드물게 생기는 Qt/macOS 쪽 현상 — 끈 길은 손대지 않음). 지금 모니터를 '표면이 맞는 모니터'로 기억. 시작 때는 하지 않음(새 창의 표면은 맞음)."""
        try:
            timer = self._color_surface_timer
            if timer is None or not self.isVisible():
                return
            self._color_surface_display = self._color_lookup_display()
            self._color_last_display = self._color_surface_display
            self._color_surface_dirty = True
            timer.start(SURFACE_REFRESH_DELAY_MS)
        except BaseException:  # 메뉴 슬롯 안 — 내보내지 않음
            error_window.report_from_handler(LOG_PREFIX, "켠 뒤 창 표면 새로 만들기를 예약하다 오류가 났습니다")

    def _color_check_display(self, screen_changed: bool = False) -> None:
        """(창이 움직임·창 핸들의 screenChanged — 색이 켜져 있을 때만) 지금 모니터를 한 번 조회(창이 속한 화면, 없으면 뷰포트 가운데)해 두 가지를 따로 가름:
        ① 아이템이 마지막으로 그린 모니터(painted_display)와 다르고 앞 판정과도 다르면 바로 다시 그림(LUT를 곧 바꿈 — 넘을 때 한 번)
        ② 앞 판정과 모니터가 다르면(넘기 — 넘었다 되돌아오는 것도) '새로 만들 것 있음'(_color_surface_dirty)을 세우고, 그것이 서 있거나 '표면이 맞다고 아는
        모니터'(_color_surface_display — 그린 것과 따로 기억)와 다르거나 타이머가 걸려 있으면(옮기는 중) 표면 새로 만들기 타이머를 (다시) 검 — 멎은 뒤 한 번.
        처음 판정(기억 없음)은 Move·창 상태에서 오면 지금 모니터를 기억만(새 창의 표면은 맞음), screenChanged(screen_changed=True)에서 오면 넘기로 침.
        ②를 그린 모니터로 가르면 안 됨: 창이 넘을 때 Qt가 배율 변화로 먼저 그려 이미 새 모니터라 판정을 놓쳤음(2026-12-03 실측 — 도착 220번에 새로 만들기 85번)."""
        display = self._color_lookup_display()
        if display is None:  # 어느 모니터 위도 아님 — 그리기도 앞 모니터를 그대로 씀
            return
        item = self.videoWidget.video_item
        painted = item.painted_display
        if painted is not None and display != painted and display != self._color_last_display:
            item.update()  # 그린 모니터와 다름 — LUT를 곧 바꿈 (넘을 때 한 번 — 변환 안 하는 그림이면 그린 모니터가 옛 것에 머물러 Move마다가 되지 않게)
        crossed = self._color_last_display is not None and display != self._color_last_display
        self._color_last_display = display
        if self._color_surface_display is None:
            self._color_surface_display = display
            if not screen_changed:  # 처음 판정 — 새 창의 표면은 맞음: 기억만
                return
            crossed = True  # screenChanged는 정의상 넘기 — 기억한 모니터가 이미 넘어온 곳일 수 있음
        if crossed:
            self._color_surface_dirty = True
        timer = self._color_surface_timer
        if timer is not None and (self._color_surface_dirty or display != self._color_surface_display or timer.isActive()):
            timer.start(SURFACE_REFRESH_DELAY_MS)  # 옮기는 동안 Move마다 다시 걺 — 멎은 뒤 한 번

    def _color_lookup_display(self):
        """지금 모니터(CGDirectDisplayID, 어느 모니터 위도 아니면 None) — 창이 속한 화면의 가운데 점(아이템의 _color_center와 같은 점, 창 핸들·화면이
        없으면 뷰포트 가운데)으로 mac_colorsync.display_at 한 번. 색이 켜져 있을 때만 부를 것."""
        viewport = self.videoWidget.viewport()
        point = window_screen_center(viewport)
        if point is None:
            center = viewport.mapToGlobal(QPoint(viewport.width() // 2, viewport.height() // 2))
            point = (center.x(), center.y())
        return mac_colorsync.display_at(*point)

    def _color_hook_screen_changed(self) -> None:
        """(필터 — 창을 보인 뒤) 창 핸들의 screenChanged를 _on_color_screen_changed에 한 번 이음(핸들이 바뀌면 새 핸들에). 핸들이 없으면 아무것도."""
        handle = self.windowHandle()
        if handle is None or handle is self._color_screen_handle:
            return
        handle.screenChanged.connect(self._on_color_screen_changed)
        self._color_screen_handle = handle

    def _on_color_screen_changed(self, screen) -> None:
        """(슬롯 — 창 핸들의 screenChanged) 색이 켜져 있을 때만 창 Move와 같은 판정(_color_check_display). 예외는 슬롯 밖으로 내보내지 않음."""
        try:
            if mac_color.active():
                self._color_check_display(screen_changed=True)
        except BaseException:
            error_window.report_from_handler(LOG_PREFIX, "창의 화면이 바뀐 뒤 모니터를 다시 보다 오류가 났습니다")

    def _color_refresh_surface(self) -> None:
        """(타이머 — 모니터가 바뀌고 옮기기가 멎은 뒤) 창의 GL 표면을 새로 만들게 함: 최상위 창 폭을 1픽셀 바꾸고(minimumWidth보다 넓으면 줄이고 아니면
        늘림) **다음 이벤트 차례에** 정확히 원래 크기로 되돌린 뒤 다시 그림(같은 차례에 되돌리면 Qt가 합쳐 진짜 크기 변화가 없을 수 있음).
        왜: 표면이 옛 모니터의 색공간 표지를 단 채 남으면 macOS가 '옛 모니터 → 지금 모니터' 변환을 LUT 결과 위에 한 번 더 걺(2026-12-03 실측 — 도착의
        약 3~8%). 1픽셀 바꿨다 되돌리면 표면을 다시 만들어 풀림. NSWindow.setColorSpace_는 쓰지 않음(그 값이 고정돼 모니터를 따라가지 않게 됨) — Qt만.
        색이 꺼졌거나 창이 안 보이거나 전체화면(크기 변화가 듣지 않음)·최소화면 아무것도 안 함. 예외는 타이머 슬롯 밖으로 내보내지 않음."""
        try:
            # 전체화면·최소화는 창 상태로 봄 — 이 창은 isFullScreen이라는 이름의 bool 속성(player_base)이 QWidget 메서드를 가림.
            # 건너뛰면 '새로 만들 것 있음'은 그대로 — 다음 판정(창 상태가 돌아옴·Move)이 타이머를 다시 검
            if not mac_color.active() or not self.isVisible() or self.windowState() & (Qt.WindowFullScreen | Qt.WindowMinimized):
                return
            display = self._color_lookup_display()
            if display is None or (not self._color_surface_dirty and display == self._color_surface_display):
                return  # 마지막 새로 만들기 뒤 넘기가 없었음 — 표면은 그대로 맞음
            size = self.size()
            width = size.width() - 1 if size.width() > self.minimumWidth() else size.width() + 1  # 최소 폭에서는 늘림(줄이면 Qt가 막아 그대로)
            self._color_surface_resizing = True  # 되돌린 뒤 내림 — 그사이 resizeEvent가 V 모드 컨트롤러를 옮기지 않게
            QTimer.singleShot(0, lambda: self._color_restore_size(size))  # 바꾸기보다 먼저 — 그 뒤 무엇이 실패해도 정확히 원래 크기로 돌아옴
            self.resize(width, size.height())
            self._color_surface_display = display
            self._color_surface_dirty = False
            print(SURFACE_REFRESH_LOG, flush=True)
        except BaseException:
            self._color_surface_resizing = False
            error_window.report_from_handler(LOG_PREFIX, "모니터가 바뀐 뒤 창 표면을 새로 만들다 오류가 났습니다")

    def _color_restore_size(self, size) -> None:
        """(Qt 루프 — _color_refresh_surface의 다음 차례) 정확히 원래 크기로 되돌리고 영상 아이템을 다시 그림. 예외는 Qt 루프로 내보내지 않음."""
        try:
            self.resize(size)
            self._color_surface_resizing = False
            self.videoWidget.video_item.update()
        except BaseException:
            self._color_surface_resizing = False
            error_window.report_from_handler(LOG_PREFIX, "창 표면을 새로 만든 뒤 크기를 되돌리다 오류가 났습니다")

    def _on_color_wipe_mixed(self, mixed: bool) -> None:
        """(슬롯 — CustomVideoWidget.colorWipeMixed, Qt 루프) 아이템이 와이프를 양쪽 모두 변환 없이 그리기 시작(True)·끝냄(False) — 메뉴 ④의 툴팁에
        한 줄을 붙이거나 뗌(기록은 아이템이 이미 함). 실패가 아님. 본문의 예외는 슬롯 밖으로 내보내지 않고 기록 + 오류 창(report_from_handler)."""
        try:
            self._color_wipe_mixed = mixed
            self._sync_color_menu()
        except BaseException:
            error_window.report_from_handler(LOG_PREFIX, "와이프 섞임 상태를 메뉴에 맞추다 오류가 났습니다")

    def _on_color_failed(self, reason: str) -> None:
        """(슬롯 — CustomVideoWidget.colorConversionFailed, Qt 루프 — 그리고 _color_note_opened) 이 창을 색 실패로 표시(prefs.json은 그대로), 기록 한 줄,
        스트림 아이템을 다시 그림(변환 없는 그림으로), 메뉴를 맞춤.
        창은 띄우지 않음(아이템이 이미 띄움). 본문의 예외는 슬롯 밖으로 내보내지 않고 기록 + 오류 창(report_from_handler)."""
        try:
            mac_color.fail_session(reason)
            print(f"{LOG_PREFIX} 이 창은 색 변환 없이 그립니다 — {reason} (설정 파일은 그대로)", flush=True)
            if self.videoWidget.video_item_stream:  # 어느 길로 실패가 오든(아이템·열 때 기준) 화면을 변환 없는 그림으로 맞춤 — 아이템의 예약에만 기대지 않음
                self.videoWidget.video_item.update()
            self._sync_color_menu()
        except BaseException:
            error_window.report_from_handler(LOG_PREFIX, "색 변환 실패를 받아 이 창을 변환 없이 그리도록 바꾸다 오류가 났습니다")

    def _color_applies(self) -> bool:
        """이 창에서 색 변환이 지금 걸리는가 — macOS이고 mac_color.active()(이 창이 색에 실패했으면 거짓)이고 GL 스트림 아이템 창."""
        return sys.platform == "darwin" and mac_color.active() and self.videoWidget.video_item_stream

    def _color_native_codecs(self) -> tuple[str, ...]:
        """(열 때 — player_playback._native_or_pipe_capture, 바꿔 끼움의 후보) 이 창에서 색 때문에 네이티브로 더 여는 코덱(mac_native_gate ⑦′):
        색 변환이 지금 걸리면(_color_applies) COLOR_CODECS, 아니면 () — 꺼진 창의 H.264는 지금 그대로 cv2."""
        return COLOR_CODECS if self._color_applies() else ()

    def _color_note_opened(self, side: str, path: str, cap) -> None:
        """(열 때·디코더 전환이나 색 전환으로 바꿔 끼운 뒤·메뉴로 켠 뒤) 색 변환이 걸려 있으면 이 쪽이 어떻게 그려지는지 기록 한 줄 — 걸리지 않는 영상(이미지 시퀀스·네이티브가
        아닌 영상)도 드러냄. 기준을 정하지 못하면(color_basis 예외) 트레이스백 + 오류 창 1회 + 이 창을 색 실패로. 꺼진 길은 이 검사 하나뿐."""
        if not self._color_applies():
            return
        name = os.path.basename(path)
        if not hasattr(cap, "color_basis"):
            if isinstance(cap, ImageSequenceCapture):
                print(f"{LOG_PREFIX} 변환 없음 — 이미지 시퀀스: {name}", flush=True)
            else:
                print(mac_color.UNCONVERTED_MOVIE_LOG.format(name=name), flush=True)
            return
        try:
            basis = cap.color_basis()
        except Exception as exc:
            reason = f"{type(exc).__name__}: {exc}"
            print(f"{LOG_PREFIX} 색 기준을 정하지 못함 — {name} ({side})", file=sys.stderr, flush=True)
            traceback.print_exc()
            self._on_color_failed(reason)  # 창(모달)보다 먼저 — 모달이 떠 있는 동안 그린 그림이 변환을 다시 걸지 않게(active()가 이미 거짓)
            error_window.show_window(f"{mac_color.FAILURE_LINE}\n\n{reason}")
            return
        print(f"{LOG_PREFIX} 기준: {basis.label} — {name} ({side})", flush=True)


class _ColorMoveFilter(QObject):
    """(macOS의 스트림 아이템 창) 창의 Show·WinIdChange에서 창 핸들의 screenChanged를 잇고(_color_hook_screen_changed), 창의 Move를 보고, 색 변환이 켜져 있을 때만(mac_color.active() — 꺼져 있으면 모니터 조회도 다시 그리기도 없음)
    플레이어의 _color_check_display를 부름. 늘 False(이벤트는 그대로 감). 본문의 예외는 필터 밖으로 내보내지 않음(PyQt5가 프로세스를 끝냄):
    처음 한 번은 기록 + 오류 창(error_window.report_from_handler), 그 뒤로는 창 없이 기록(stderr) 한 줄씩 — 끄는 동안 창이 쌓이지 않게, 조용하지도 않게.
    믹스인에 moveEvent를 정의하지 않는 까닭: 다른 믹스인·QMainWindow의 같은 이름을 가림(모듈 설명의 믹스인 규칙)."""

    def __init__(self, player):
        super().__init__(player)
        self._player = player
        self._reported = False

    def eventFilter(self, obj, event):  # noqa: N802 (Qt 이름)
        try:
            kind = event.type()
            if kind in (QEvent.Show, QEvent.WinIdChange):  # 창 핸들이 생기거나 바뀜 — screenChanged를 이음(신호만 이음; 슬롯이 켜짐을 봄)
                self._player._color_hook_screen_changed()
            elif kind in (QEvent.Move, QEvent.WindowStateChange) and mac_color.active():  # 창 상태가 돌아오면 Move 없이도 — 건너뛴 새로 만들기를 다시 검
                self._player._color_check_display()
        except BaseException:
            if not self._reported:
                self._reported = True
                error_window.report_from_handler(LOG_PREFIX, "창을 옮긴 뒤 모니터를 다시 보다 오류가 났습니다")
            else:
                try:
                    print(f"{LOG_PREFIX} 창을 옮긴 뒤 모니터를 다시 보다 또 오류: {traceback.format_exc().rstrip().splitlines()[-1]}",
                          file=sys.stderr, flush=True)
                except BaseException:
                    pass  # 기록조차 못 함 — 필터 밖으로 내보내면 qFatal (첫 오류는 이미 창으로 알림)
        return False
