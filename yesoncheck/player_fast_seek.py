# -*- coding: utf-8 -*-
"""(Mac) 빠른 탐색을 플레이어에 잇는 얇은 믹스인 (PlayerFastSeekMixin) — Settings → 재생 디코더 (Mac) 아래 체크 항목 '빠른 탐색'·고르기·
영상을 열고 첫 그림 뒤에 부품을 붙이기.

잇기만 한다: 켬/끔 규칙·prefs.json·환경 변수는 mac_fast_seek, 부품을 만들고 쓰고 닫는 일은 캡처(mac_native_source.NativeVTCapture의
start_fast_seek·stop_fast_seek·release)의 몫이고 이 모듈은 부르기만 한다. VideoPlayerBase의 부모 클래스로 붙음(PlayerColorMixin 바로 뒤).
이름은 모두 `fast_seek`가 들어가 다른 믹스인과 겹치지 않는다. player_base를 모듈 수준에서 import하지 말 것 (순환).

붙는 자리(player_base·player_playback의 한 줄씩):
- create_menu_bar: 재생 디코더 하위 메뉴의 첫 항목으로 _add_fast_seek_item — macOS에서만(그 밖은 fast_seek_action = None, 메뉴는 그대로).
- _sync_decoder_menu: _sync_fast_seek_item (유효 디코더·언어가 바뀌면 다시 맞춤).
- _open_movie_capture의 성공 길(네이티브·파이프 캡처): _fast_seek_attach — 부품은 열기 길 밖(Qt 차례 — 첫 그림 뒤)에서 만듦. 바꿔 끼우기(디코더·색)와
  B 열기도 _open_movie_capture를 지나므로 이 한 자리로 덮음.

부품을 닫는 것은 캡처의 release·stop_fast_seek — 플레이어가 캡처를 놓는 길(파일 바꿈·B 열기·바꿔 끼우기·A 놓기·job 바꾸기·창 닫기)은 모두 GUI
스레드에서 release()를 부르므로 부품은 그것을 만든 스레드(GUI)에서 닫힌다(Task 2의 규칙 '(가)').
"""

import sys
import traceback

from PyQt5.QtCore import QTimer
from PyQt5.QtWidgets import QMessageBox

from yesoncheck import error_window, mac_fast_seek, mac_native_gate, ui_text, user_files
from yesoncheck.mac_fast_seek import LOG_PREFIX
from yesoncheck.movie_pipe_source import movie_source_mode


class PlayerFastSeekMixin:
    """VideoPlayer의 빠른 탐색 — 메뉴 항목·고르기·열면 붙이기 (모듈 설명)."""

    def _add_fast_seek_item(self, decoder_menu) -> None:
        """(macOS — 재생 디코더 하위 메뉴의 첫 항목) 체크 항목 '빠른 탐색'(fast_seek_action) — 구분선 없음(2026-12-08에 그 위의 디코더 두 항목을 뺌).
        그 밖은 fast_seek_action = None만."""
        self.fast_seek_action = None
        if sys.platform != "darwin" or decoder_menu is None:
            return
        action = self._menu_text(decoder_menu.addAction(""), mac_fast_seek.MENU_KEY)
        action.setCheckable(True)
        action.triggered.connect(lambda checked: self.set_fast_seek(checked))
        self.fast_seek_action = action

    def _sync_fast_seek_item(self) -> None:
        """항목의 체크·활성·툴팁을 지금 상태에 맞춤 — 체크는 mac_fast_seek.effective()[0]. 쓰이지 않는 설정이면 비활성 + 사유(첫째 맞는 것):
        YESONCHECK_MOVIE_SOURCE=cv2(settings.decoder.cv2_tip) · 유효 디코더 ffmpeg(NOT_VT) · 환경 변수가 덮음(ENV_TIP on|off). 그 밖은 활성 + TIP.
        항목이 없으면(macOS 아님) 할 일 없음."""
        action = getattr(self, "fast_seek_action", None)
        if action is None:
            return
        enabled, source = mac_fast_seek.effective()
        if movie_source_mode() == "cv2":
            active, tip = False, ui_text.text("settings.decoder.cv2_tip")
        elif mac_native_gate.effective_decoder()[0] != "videotoolbox":
            active, tip = False, ui_text.text(mac_fast_seek.NOT_VT_TIP_KEY)
        elif source.startswith(mac_fast_seek.ENV_SOURCE_PREFIX):
            active, tip = False, ui_text.text(mac_fast_seek.ENV_TIP_KEYS["on" if enabled else "off"])
        else:
            active, tip = True, ui_text.text(mac_fast_seek.TIP_KEY)
        action.setChecked(enabled)
        action.setEnabled(active)
        action.setToolTip(tip)

    def set_fast_seek(self, enabled: bool) -> None:
        """(메뉴 슬롯) 고른 켬/끔을 prefs.json에 저장하고 이 창에 바로 (이미 열린 다른 창은 다음에 켤 때부터).
        ① 저장 — 실패(깨진 파일·쓰기·잠금 시간 초과)면 트레이스백 + 창(SETTINGS_TITLE) + 체크 되돌림, 캐시 그대로(저장하지 못한 설정을 몰래 적용하지 않음)
        ② 캐시(출처 prefs.json) ③ 기록 `[탐색] 빠른 탐색 설정: 켬|끔 (Settings 메뉴)` ④ 열린 A·B 중 start_fast_seek가 있는 캡처에 켬 → start_fast_seek
        (지금 바로 — 이미 그림이 떠 있음)·끔 → stop_fast_seek ⑤ 메뉴를 맞춤. 위치·재생·주석·OCR·드래그 캐시는 건드리지 않음.
        본문의 예외는 슬롯 밖으로 내보내지 않음(PyQt5가 프로세스를 끝냄) — 기록 + 오류 창(report_from_handler)."""
        try:
            try:
                mac_fast_seek.save_enabled(enabled)
            except (user_files.UserFileError, OSError) as exc:  # 잠금 시간 초과(TimeoutError)도 OSError
                traceback.print_exc()
                QMessageBox.critical(self, mac_fast_seek.SETTINGS_TITLE, f"설정을 저장하지 못해 바꾸지 않았습니다.\n{exc}")
                self._sync_fast_seek_item()
                return
            mac_fast_seek.set_preferred(enabled, mac_fast_seek.SOURCE_PREFS)
            print(f"{LOG_PREFIX} 빠른 탐색 설정: {'켬' if enabled else '끔'} (Settings 메뉴)", flush=True)
            on = mac_fast_seek.active()
            for cap in (self.cap_a, self.cap_b):
                if cap is not None and hasattr(cap, "start_fast_seek"):
                    if on:
                        cap.start_fast_seek()
                    else:
                        cap.stop_fast_seek()
            self._sync_fast_seek_item()
        except BaseException:
            error_window.report_from_handler(LOG_PREFIX, "빠른 탐색 설정을 바꾸다 오류가 났습니다")

    def _fast_seek_attach(self, cap) -> None:
        """(_open_movie_capture의 성공 길) 빠른 탐색이 켜져 있고(macOS·mac_fast_seek.active()) 부품을 아는 캡처면 Qt 차례에 붙이기를 예약 —
        열기 길 안에서 부품을 만들지 않음(첫 그림을 늦추지 않게: open_file은 첫 그림까지 그린 뒤 돌아옴). 그 밖은 아무것도 안 함."""
        if sys.platform == "darwin" and mac_fast_seek.active() and hasattr(cap, "start_fast_seek"):
            QTimer.singleShot(0, lambda: self._fast_seek_start(cap))

    def _drag_limits(self) -> tuple:
        """메인 슬라이더 드래그의 (간격 ms, 건너뛰기 문턱) — on_slider_moved·_quick_preview_seek가 씀. 빠른 탐색이 켜져 있고(mac_fast_seek.active())
        cap_a가 네이티브 캡처(fast_seek_state를 가짐 — 부품 상태 무엇이든)이고, 끄는 동안 B도 읽으면(_drag_reads_b) cap_b도 네이티브일 때
        (FAST_DRAG_INTERVAL_MS, FAST_DRAG_SKIP), 그 밖(cv2·파이프·시퀀스·설정 끔·Windows)은 예전 (drag_update_interval, frame_skip_threshold)."""
        if mac_fast_seek.active() and hasattr(self.cap_a, "fast_seek_state"):
            if not self._drag_reads_b() or hasattr(self.cap_b, "fast_seek_state"):
                return mac_fast_seek.FAST_DRAG_INTERVAL_MS, mac_fast_seek.FAST_DRAG_SKIP
        return self.drag_update_interval, self.frame_skip_threshold

    def _fast_seek_start(self, cap) -> None:
        """(Qt 차례 — _fast_seek_attach) 그 캡처가 아직 cap_a나 cap_b이고 빠른 탐색이 아직 켜져 있으면 start_fast_seek (그사이 놓았거나 껐으면
        아무것도 안 함). 예외는 Qt 루프로 내보내지 않음 — 기록 + 오류 창(report_from_handler)."""
        try:
            if (cap is self.cap_a or cap is self.cap_b) and mac_fast_seek.active():
                cap.start_fast_seek()
        except BaseException:
            error_window.report_from_handler(LOG_PREFIX, "빠른 탐색 부품을 붙이다 오류가 났습니다")
