# -*- coding: utf-8 -*-
"""스크린샷 복사를 플레이어에 잇는 믹스인 (PlayerScreenshotMixin) — 틀 열기·고른 사각형 기억·틀을 숨긴 뒤 찍기·클립보드·복사됨 글·기록.

잇기만 한다: 사각형 규칙은 screenshot_rules, 화면 위의 틀은 screenshot_frame(신호만 냄), Mac 화면 기록 권한은 mac_screen_access의 몫.
VideoPlayerBase의 부모 클래스로 붙고(PlayerHoverThumbsMixin 바로 뒤), 상태는 VideoPlayerBase.__init__이 부르는 _init_screenshot이 만든다.
이름은 모두 `screenshot`을 품어 다른 믹스인과 겹치지 않는다. player_base를 모듈 수준에서 import하지 말 것 (순환).

차례: start_screenshot → 틀(ScreenshotFrame) → copyRequested면 사각형을 기억하고 틀 창을 숨긴 뒤 CAPTURE_DELAY_MS 뒤 찍음(틀이 찍히지 않게 —
같은 이벤트 차례에 찍으면 아직 화면에 남아 있음) → 그림을 장치 픽셀 그대로(배율 1) 클립보드에 → 영상 영역에 복사됨 글(video_widget.SCREENSHOT_NOTE_MS)
+ 기록 줄. cancelled면 기억하고 틀을 닫고 기록 줄. 재생은 건드리지 않는다(재생 중에도 그대로 돎).

틀은 주인(여기)이 닫는다: 틀의 신호 슬롯(_screenshot_cancelled·_screenshot_copy_requested는 틀 창의 이벤트 처리기 안에서 동기로 불림)과
찍기 타이머에서는 미루는 close()(틀이 deleteLater로 스스로 지워짐) — sip.delete·모달 창 금지. close(immediate=True)는 창을 닫는 길에서만
(_screenshot_close(immediate=True)). 찍기는 타이머 슬롯이라 PyQt 가상 함수가 아님 — 예외는 error_window.show_unexpected(트레이스백째).
`sys`에서는 sys.platform만 부를 때 읽음(시험이 모듈의 sys를 바꿈).
"""

import sys
from typing import List

from PyQt5.QtCore import QPoint, QRect, QTimer
from PyQt5.QtGui import QGuiApplication, QPixmap
from PyQt5.QtWidgets import QApplication

from yesoncheck import error_window, mac_screen_access, ui_text
from yesoncheck import screenshot_rules as sr
from yesoncheck.screenshot_frame import ScreenshotFrame

CAPTURE_DELAY_MS = 150  # 틀 창을 숨긴 뒤 찍기까지 — 창이 화면에서 실제로 사라질 시간
LOG_PREFIX = "[스크린샷]"


class ScreenshotError(RuntimeError):
    """찍을 화면을 찾지 못했거나 찍은 그림이 비어 있음."""


def screen_specs() -> List[sr.ScreenSpec]:
    """지금 화면들 (QGuiApplication.screens() 차례) — 이름·전역 geometry·배율."""
    return [sr.ScreenSpec(s.name(), s.geometry().getRect(), s.devicePixelRatio()) for s in QGuiApplication.screens()]


def grab_region(spec: sr.ScreenSpec, rect: sr.Rect) -> QPixmap:
    """그 화면(이름·geometry가 같은 QScreen)에서 rect(전역 화면 좌표)를 찍음 — 그림은 장치 픽셀(배율은 그 화면의 것)."""
    for screen in QGuiApplication.screens():
        if screen.name() == spec.name and screen.geometry().getRect() == tuple(spec.geometry):
            x, y = sr.grab_origin(rect, spec.geometry, sys.platform)
            return screen.grabWindow(0, x, y, rect[2], rect[3])
    raise ScreenshotError(f"찍을 화면을 찾지 못했습니다 — 화면 {spec.name} {spec.geometry}")


def _where(spec: sr.ScreenSpec, rect: sr.Rect) -> str:
    return f"화면 {spec.name!r} {spec.geometry} 배율 {spec.dpr}, 영역 {rect}"


class PlayerScreenshotMixin:
    """S 키·주석 패널 단추·Tools 메뉴(다음 과제에서 이음)가 부르는 start_screenshot과 그 뒤의 찍기."""

    def _init_screenshot(self) -> None:
        """상태와 찍기 타이머 (VideoPlayerBase.__init__ — videoWidget을 만든 뒤)."""
        self._screenshot_frame = None     # 열린 틀 (없으면 None)
        self._screenshot_memory = None    # (화면 이름, 화면 geometry, 사각형) — 사용자가 맞춘 사각형, 다음에 열 때 그 자리
        self._screenshot_pending = None   # (spec, rect) — 틀을 숨기고 찍기를 기다리는 동안
        self._screenshot_grab = grab_region   # 인스턴스 속성 — 시험이 바꿈
        self._screenshot_timer = QTimer(self)
        self._screenshot_timer.setSingleShot(True)
        self._screenshot_timer.timeout.connect(self._screenshot_capture)
        self._screenshot_asked = False    # 이 창에서 시스템 권한 물음(request)을 이미 띄웠는지
        self._screenshot_blocked = None   # (spec, rect) — 권한이 없어 막은 뒤 안내를 기다리는 동안
        self._screenshot_notice_timer = QTimer(self)   # 안내·물음은 틀의 슬롯 밖(다음 이벤트 차례)에서
        self._screenshot_notice_timer.setSingleShot(True)
        self._screenshot_notice_timer.timeout.connect(self._screenshot_show_permission_notice)

    def start_screenshot(self, _checked=False) -> None:
        """틀을 엶 — 이미 열려 있거나 찍기를 기다리면 아무것도 안 함. 재생은 건드리지 않음."""
        if self._screenshot_frame is not None or self._screenshot_pending is not None:
            return
        screens = screen_specs()
        start = sr.restore_rect(self._screenshot_memory, screens)
        if start is None:
            start = sr.default_rect(self._screenshot_video_area(), screens)
        frame = ScreenshotFrame(screens, start, default=self._screenshot_default, parent=self)
        frame.copyRequested.connect(self._screenshot_copy_requested)
        frame.cancelled.connect(self._screenshot_cancelled)
        self._screenshot_frame = frame
        frame.show()

    def _screenshot_video_area(self) -> sr.Rect:
        """영상 영역(영상 위젯의 뷰포트)의 전역 사각형."""
        vp = self.videoWidget.viewport()
        return QRect(vp.mapToGlobal(QPoint(0, 0)), vp.size()).getRect()

    def _screenshot_default(self):
        """틀의 R 키 — 그때의 화면들과 영상 영역으로 처음 자리."""
        return sr.default_rect(self._screenshot_video_area(), screen_specs())

    def _screenshot_remember(self, frame) -> None:
        """사용자가 맞춘 사각형만 기억 — R로 처음 자리로 되돌렸으면(맞추지 않음) 잊음."""
        if frame.user_adjusted:
            self._screenshot_memory = (frame.spec.name, frame.spec.geometry, frame.rect)
        else:
            self._screenshot_memory = None

    def _screenshot_cancelled(self, reason: str) -> None:
        """틀의 cancelled (틀 창의 이벤트 처리기 안에서 불림 — 미루는 close만)."""
        frame = self._screenshot_frame
        if frame is not None:
            self._screenshot_remember(frame)
        self._screenshot_close()
        print(f"{LOG_PREFIX} 취소 ({reason})", flush=True)

    def _screenshot_copy_requested(self, spec: sr.ScreenSpec, rect: sr.Rect) -> None:
        """틀의 copyRequested — 기억 → 틀 창 숨김 → CAPTURE_DELAY_MS 뒤 찍기 (같은 차례에 찍으면 틀이 찍힘)."""
        frame = self._screenshot_frame
        if frame is None:
            return
        self._screenshot_remember(frame)
        if self._screenshot_permission_blocks(rect):
            self._screenshot_blocked = (spec, rect)
            self._screenshot_close()      # 틀의 슬롯 안 — 미루는 close (close가 blocked를 지우므로 그 뒤에 다시 적음)
            self._screenshot_blocked = (spec, rect)
            print(f"{LOG_PREFIX} 화면 기록 권한이 없어 복사하지 않음 — 영역 ({rect[0]}, {rect[1]}) {rect[2]}×{rect[3]}", flush=True)
            self._screenshot_notice_timer.start(0)
            return
        frame.hide_overlays()
        self._screenshot_pending = (spec, rect)
        self._screenshot_timer.start(CAPTURE_DELAY_MS)

    def _screenshot_permission_blocks(self, rect: sr.Rect) -> bool:
        """(임시 규칙) Mac에서 영역이 이 앱 창 밖으로 나가고 화면 기록 권한이 없으면 True. 권한을 모르면(None) 기록 뒤 False."""
        if sys.platform != "darwin" or sr.contains(self.frameGeometry().getRect(), rect):
            return False
        access = mac_screen_access.preflight()
        if access is None:
            print(f"{LOG_PREFIX} 화면 기록 권한을 알 수 없어 그대로 찍음", flush=True)
            return False
        return not access

    def _screenshot_show_permission_notice(self) -> None:
        """막은 뒤 안내 창 → 이 창에서 처음이면 시스템 권한 물음 (타이머 슬롯 — 틀의 이벤트 처리 밖)."""
        blocked = self._screenshot_blocked
        self._screenshot_blocked = None
        if blocked is None:
            return
        spec, rect = blocked
        try:
            region = f"({rect[0]}, {rect[1]}) {rect[2]}×{rect[3]}"
            screen = f"{spec.name!r} ×{spec.dpr:g}"
            error_window.show_notice(ui_text.text("shot.permission.text"),
                                     ui_text.text("shot.permission.details", rect=region, screen=screen))
            if not self._screenshot_asked:
                self._screenshot_asked = True
                mac_screen_access.request()
        except Exception:
            error_window.show_unexpected(LOG_PREFIX, "화면 기록 권한 안내를 띄우다가 오류가 났습니다")

    def _screenshot_capture(self) -> None:
        """찍기 타이머 — 찍어 클립보드에(장치 픽셀, 배율 1), 복사됨 글·기록 줄. 실패는 오류 창(트레이스백째)이고 클립보드는 그대로."""
        pending = self._screenshot_pending
        if pending is None:
            return
        spec, rect = pending
        try:
            pixmap = self._screenshot_grab(spec, rect)
            if pixmap.isNull() or pixmap.width() <= 0 or pixmap.height() <= 0:
                raise ScreenshotError(f"찍은 그림이 비어 있습니다 — {_where(spec, rect)}")
            image = pixmap.toImage()
            if image.isNull():
                raise ScreenshotError(f"찍은 그림을 이미지로 바꾸지 못했습니다 — {_where(spec, rect)}")
            image.setDevicePixelRatio(1.0)
            w, h = image.width(), image.height()
            QApplication.clipboard().setImage(image)
            print(f"{LOG_PREFIX} 복사함: {w}×{h}px — 화면 {spec.name!r} 배율 {spec.dpr}, "
                  f"영역 ({rect[0]}, {rect[1]}) {rect[2]}×{rect[3]}", flush=True)
            self.videoWidget.show_screenshot_note(ui_text.text("shot.copied", size=sr.size_text((w, h))))
            if sys.platform == "darwin":
                access = mac_screen_access.preflight()
                shown = {True: "있음", False: "없음"}.get(access, "알 수 없음")
                print(f"{LOG_PREFIX} 화면 기록 권한(Mac): {shown}", flush=True)
        except Exception:
            error_window.show_unexpected(LOG_PREFIX, f"스크린샷을 찍지 못했습니다 — {_where(spec, rect)}")
        finally:
            self._screenshot_pending = None
            self._screenshot_close()

    def _screenshot_close(self, immediate: bool = False) -> None:
        """찍기 타이머 멈춤·기다림 지움·틀 닫기 (immediate는 창을 닫는 길에서만 — 틀의 슬롯·처리기 안에서는 False)."""
        self._screenshot_timer.stop()
        self._screenshot_pending = None
        self._screenshot_notice_timer.stop()
        self._screenshot_blocked = None
        frame = self._screenshot_frame
        self._screenshot_frame = None
        if frame is not None:
            frame.close(immediate)
