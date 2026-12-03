# -*- coding: utf-8 -*-
"""Settings → 'QuickTime과 같은 색 (Mac)'을 플레이어에 잇는 얇은 믹스인 (PlayerColorMixin) — 메뉴 항목·고르기·색 실패 받기·열 때 기록.

잇기만 한다: 켬/끔 규칙·prefs.json 읽기·쓰기·환경 변수·이 창의 실패 상태는 mac_color, 색 기준·LUT는 mac_colorsync, 그리기는 gl_video_item(VideoFrameItem)의
몫이고 이 모듈은 부르기만 한다. VideoPlayerBase의 부모 클래스로 붙음(PlayerHoverThumbsMixin 바로 뒤). 이름은 모두 `color`·`quicktime_color`가 들어가
다른 믹스인과 겹치지 않는다. player_base를 모듈 수준에서 import하지 말 것 (순환).

붙는 자리(player_base·video_widget·player_playback의 한 줄씩):
- create_menu_bar: 재생 디코더 블록 바로 뒤 _add_quicktime_color_menu — Mac에서는 '재생 디코더 (Mac)' 바로 아래. macOS가 아니면 항목이 없음
  (quicktime_color_action = None — Windows·Linux의 메뉴는 그대로). 메뉴는 initUI보다 먼저 만들어지므로 그때는 체크만 맞춤.
- initUI: streamPaintFailed 연결 바로 뒤 _color_widget_ready — 위젯의 colorConversionFailed(스트림 아이템의 색 실패 — Qt 루프에서)를 받고 메뉴를 다시 맞춤.
  macOS의 스트림 아이템 창이면 창에 Move 필터(_ColorMoveFilter)를 검: 색이 켜져 있고 뷰포트 가운데의 모니터가 바뀌면 아이템을 다시 그림(멈춘 화면을
  다른 모니터로 옮겨도 옛 모니터의 색이 남지 않게 — 같은 모니터 안에서는 다시 그리지 않음).
- retranslate_settings_menus 끝: _sync_color_menu (툴팁은 상태에 따라 바뀌어 여기서 다시 넣음).
- open_file(성공 길 — show_file_names 바로 앞)·swap_movie_captures_for_decoder(바꿔 끼운 쪽마다): _color_note_opened — 켜져 있는데 변환이 안 걸리는
  영상(이미지 시퀀스·네이티브가 아닌 영상)을 기록으로 드러내고, 걸리는 영상은 그 기준을 기록. 꺼진 길은 검사 하나뿐(그 밖의 호출 0).

색 실패는 큰 소리 폴백: 아이템이 이미 기록·오류 창 1회·변환 없는 다시 그리기를 했으므로 여기서는 이 창(프로세스)을 실패로 표시(mac_color.fail_session —
그래야 mac_color.active()가 거짓이 되어 이 창의 다른 면·다음 파일도 변환하지 않음)하고 기록 한 줄 + 메뉴(체크 해제·툴팁에 사유). prefs.json은 쓰지 않음
(다음 창은 다시 시도). 메뉴에서 다시 켜면 실패를 지우고 아이템의 색 걸쇠를 풀어 다시 해 본다.
"""

import os
import sys
import traceback

from PyQt5.QtCore import QEvent, QObject, QPoint
from PyQt5.QtWidgets import QMessageBox

from yesoncheck import error_window, mac_color, ui_text, user_files
from yesoncheck.mac_color import LOG_PREFIX
from yesoncheck.sequence_source import ImageSequenceCapture


class PlayerColorMixin:
    """VideoPlayer의 'QuickTime과 같은 색 (Mac)' — 메뉴·고르기·색 실패 받기·열 때 기록 (모듈 설명)."""

    def _add_quicktime_color_menu(self, settings_menu) -> None:
        """Settings → QuickTime과 같은 색 (Mac) — 체크 가능한 항목 하나 (macOS만). 그 밖은 quicktime_color_action = None만."""
        self.quicktime_color_action = None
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
        if sys.platform == "darwin" and self.videoWidget.video_item_stream:
            self._color_move_filter = _ColorMoveFilter(self)  # 창이 parent — 창과 함께 지워지고 참조도 쥠
            self.installEventFilter(self._color_move_filter)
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

    def set_quicktime_color(self, enabled: bool) -> None:
        """메뉴에서 고른 켬/끔을 prefs.json에 저장하고 이 창에 바로 적용 (이미 열린 다른 창은 다음에 켤 때부터). macOS 밖은 RuntimeError.
        ① 저장 — 파일이 이미 그 값이면 쓰지 않음, 파일 값이 불리언이 아니면 트레이스백 뒤 고른 값으로 고침; 실패(깨진 파일·쓰기·잠금 시간 초과)면
           트레이스백 + 창 1회 + 메뉴를 되돌리고 끝(캐시 그대로 — 저장하지 못한 설정을 이 창에만 몰래 적용하지 않음)
        ② 캐시(출처 prefs.json), 켬이면 이 창의 실패를 지우고 아이템의 색 걸쇠를 풂(다시 시도) ③ 기록 한 줄 ④ 켬이면 열린 A·B마다 열 때 기록
        ⑤ 스트림 아이템을 다시 그림 ⑥ 메뉴를 맞춤."""
        if sys.platform != "darwin":
            raise RuntimeError(f"QuickTime과 같은 색 설정은 macOS 전용입니다 (이 시스템: {sys.platform})")
        try:
            try:
                saved = mac_color.read_enabled()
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
        if enabled:
            for side, cap, path in (("A", self.cap_a, self.filename_a), ("B", self.cap_b, self.filename_b)):
                if cap is not None and path:
                    self._color_note_opened(side, path, cap)
        if stream:
            self.videoWidget.video_item.update()
        self._sync_color_menu()

    def _color_check_display(self) -> None:
        """(창이 움직임 — _ColorMoveFilter, 색이 켜져 있을 때만) 뷰포트 가운데가 놓인 모니터가 마지막으로 그린 모니터와 다르면 영상 아이템을 다시
        그리게 예약 — 같은 모니터 안에서 움직이는 동안은 다시 그리지 않음(끄는 내내 4K를 다시 그리지 않게; 조회는 한 번 약 0.005ms)."""
        viewport = self.videoWidget.viewport()
        center = viewport.mapToGlobal(QPoint(viewport.width() // 2, viewport.height() // 2))  # 아이템의 _color_center와 같은 점
        item = self.videoWidget.video_item
        if item.display_changed_at((center.x(), center.y())):
            item.update()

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

    def _color_note_opened(self, side: str, path: str, cap) -> None:
        """(열 때·디코더 바꿔 끼운 뒤) 색 변환이 걸려 있으면 이 쪽이 어떻게 그려지는지 기록 한 줄 — 걸리지 않는 영상(이미지 시퀀스·네이티브가
        아닌 영상)도 드러냄. 기준을 정하지 못하면(color_basis 예외) 트레이스백 + 오류 창 1회 + 이 창을 색 실패로. 꺼진 길은 이 검사 하나뿐."""
        if not (sys.platform == "darwin" and mac_color.active() and self.videoWidget.video_item_stream):
            return
        name = os.path.basename(path)
        if not hasattr(cap, "color_basis"):
            if isinstance(cap, ImageSequenceCapture):
                print(f"{LOG_PREFIX} 변환 없음 — 이미지 시퀀스: {name}", flush=True)
            else:
                print(f"{LOG_PREFIX} 변환 없음 — 네이티브가 아닌 영상(H.264·ffmpeg 방식·HDR — 이번 판은 ProRes 네이티브만): {name}", flush=True)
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
    """(macOS의 스트림 아이템 창) 창의 Move를 보고, 색 변환이 켜져 있을 때만(mac_color.active() — 꺼져 있으면 모니터 조회도 다시 그리기도 없음)
    플레이어의 _color_check_display를 부름. 늘 False(이벤트는 그대로 감). 본문의 예외는 필터 밖으로 내보내지 않음(PyQt5가 프로세스를 끝냄):
    처음 한 번은 기록 + 오류 창(error_window.report_from_handler), 그 뒤로는 창 없이 기록(stderr) 한 줄씩 — 끄는 동안 창이 쌓이지 않게, 조용하지도 않게.
    믹스인에 moveEvent를 정의하지 않는 까닭: 다른 믹스인·QMainWindow의 같은 이름을 가림(모듈 설명의 믹스인 규칙)."""

    def __init__(self, player):
        super().__init__(player)
        self._player = player
        self._reported = False

    def eventFilter(self, obj, event):  # noqa: N802 (Qt 이름)
        try:
            if event.type() == QEvent.Move and mac_color.active():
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
