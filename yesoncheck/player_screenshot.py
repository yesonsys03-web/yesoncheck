# -*- coding: utf-8 -*-
"""스크린샷 복사를 플레이어에 잇는 믹스인 (PlayerScreenshotMixin) — 틀 열기(늘 기본 자리)·도구 기억·틀을 숨긴 뒤 찍기·클립보드·복사됨 글·기록.

잇기만 한다: 사각형 규칙은 screenshot_rules, 화면 위의 틀은 screenshot_frame(신호만 냄), Mac 창 안의 그림은 screenshot_inwindow,
Mac 화면 기록 권한은 mac_screen_access의 몫.
VideoPlayerBase의 부모 클래스로 붙고(PlayerHoverThumbsMixin 바로 뒤), 상태는 VideoPlayerBase.__init__이 부르는 _init_screenshot이 만든다.
이름은 모두 `screenshot`을 품어 다른 믹스인과 겹치지 않는다. player_base를 모듈 수준에서 import하지 말 것 (순환).

차례: start_screenshot → 틀(ScreenshotFrame) → copyRequested면 도구·색·굵기를 기억하고 틀 창을 숨긴 뒤 CAPTURE_DELAY_MS 뒤 찍음(틀이 찍히지 않게 —
같은 이벤트 차례에 찍으면 아직 화면에 남아 있음) → 그림을 장치 픽셀 그대로(배율 1) 클립보드에 → 영상 영역에 복사됨 글(video_widget.SCREENSHOT_NOTE_MS)
+ 기록 줄. 찍는 법은 Enter를 누른 때 한 번 가름: Mac이고 영역이 이 창 안(배율도 같음)이면 앱이 그림(screenshot_inwindow —
macOS 화면 찍기를 부르지 않아 macOS 물음이 없음, 사용자 12-16), 아니면 화면 찍기(grab_region — Mac 창 밖은 권한이 없으면 막음).
앱 그림이 실패하면 화면 찍기로 넘어가지 않고 오류 창. cancelled면 도구·색·굵기를 기억하고 틀을 닫고 기록 줄. 틀을 열고 옮기는 동안 재생은 건드리지 않는다(재생 중에도 그대로 돎) —
그리기 도구로 표시를 시작할 때만(markStarted) 재생을 멈춤(주석 펜슬과 같은 규칙).

표시: 복사를 청한 순간의 표시(_screenshot_marks)를 찍은 그림에 그려 넣음(screenshot_markup.draw_marks_on_image) — 표시가 없으면
그 함수를 부르지도 않아 그림은 찍은 그대로. 표시는 어디에도 저장하지 않고 틀을 닫으면 잊음. 도구·색·굵기(_screenshot_style)만
창이 떠 있는 동안 기억(복사·취소 어느 쪽이든).

틀은 주인(여기)이 닫는다: 틀의 신호 슬롯(_screenshot_cancelled·_screenshot_copy_requested는 틀 창의 이벤트 처리기 안에서 동기로 불림)과
찍기 타이머에서는 미루는 close()(틀이 deleteLater로 스스로 지워짐) — sip.delete·모달 창 금지. close(immediate=True)는 창을 닫는 길에서만
(_screenshot_close(immediate=True)). 찍기는 타이머 슬롯이라 PyQt 가상 함수가 아님 — 예외는 error_window.show_unexpected(트레이스백째).
`sys`에서는 sys.platform만 부를 때 읽음(시험이 모듈의 sys를 바꿈).
"""

import os
import sys
import traceback
from datetime import datetime
from typing import List, Tuple

import numpy as np

from PyQt5.QtCore import QMimeData, QPoint, QRect, QTimer, QUrl
from PyQt5.QtGui import QGuiApplication, QImage, QPixmap
from PyQt5.QtWidgets import QApplication

from yesoncheck import error_window, mac_screen_access, screenshot_files, ui_text
from yesoncheck import screenshot_marks as sm
from yesoncheck import screenshot_inwindow, screenshot_markup
from yesoncheck import screenshot_rules as sr
from yesoncheck.screenshot_frame import ScreenshotFrame

CAPTURE_DELAY_MS = 150  # 틀 창을 숨긴 뒤 찍기까지 — 창이 화면에서 실제로 사라질 시간
LOG_PREFIX = "[스크린샷]"
# Qt의 PNG 품질 90은 압축이 없어(zlib 단계 0) 파일이 원본 크기 — 75는 평평한 그림에서 더 빠르고 수십 분의 1 크기(2560×1440 73~75ms·0.2MB 대 90 88~120ms·11MB; 잡음 많은 그림은 75도 241ms·6.3MB)
PNG_QUALITY = 75
MAX_SAME_NAME = 9      # 같은 이름을 다른 프로그램이 열고 있을 때(Windows) 붙이는 _2 … _9까지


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


def write_png(image: QImage, folder: str, name: str) -> str:
    """같은 폴더의 임시 이름으로 PNG를 쓴 뒤 os.replace — 이름이 이미 있으면 덮어씀. 다른 프로그램이 그 파일을 열고 있어
    PermissionError(Windows)면 `<이름>_2.png` … `_9.png`를 차례로. 실패하면 임시 파일을 지우고 예외(save가 False면 ScreenshotError)."""
    os.makedirs(folder, exist_ok=True)
    tmp = os.path.join(folder, f".tmp_{os.getpid()}_{name}")
    try:
        if not image.save(tmp, "PNG", PNG_QUALITY):
            raise ScreenshotError(f"PNG 파일을 쓰지 못했습니다 — {tmp}")
        stem, ext = os.path.splitext(name)
        candidates = [name] + [f"{stem}_{n}{ext}" for n in range(2, MAX_SAME_NAME + 1)]
        for i, candidate in enumerate(candidates):
            final = os.path.join(folder, candidate)
            try:
                os.replace(tmp, final)
                return final
            except PermissionError:
                if i == len(candidates) - 1:
                    raise
        raise AssertionError("도달하지 않음")
    finally:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError as exc:      # 지우기 실패가 원래 예외를 가리지 않게 — 기록만
            print(f"{LOG_PREFIX} 임시 파일을 지우지 못함: {tmp}: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)


def _fully_transparent(image: QImage) -> bool:
    """알파 채널이 있고 모든 픽셀의 알파가 0인가 (표본이 아니라 전체 픽셀 — 줄 끝 채움 바이트는 빼고)."""
    if not image.hasAlphaChannel():
        return False
    alpha = image.convertToFormat(QImage.Format_Alpha8)
    w, h, stride = alpha.width(), alpha.height(), alpha.bytesPerLine()
    data = np.frombuffer(alpha.constBits().asstring(stride * h), dtype=np.uint8).reshape(h, stride)[:, :w]
    return not data.any()


def _where(spec: sr.ScreenSpec, rect: sr.Rect) -> str:
    return f"화면 {spec.name!r} {spec.geometry} 배율 {spec.dpr}, 영역 {rect}"


class PlayerScreenshotMixin:
    """S 키·재생 줄의 스크린샷 단추·Tools 메뉴가 부르는 start_screenshot과 그 뒤의 찍기."""

    def _init_screenshot(self) -> None:
        """상태와 찍기 타이머 (VideoPlayerBase.__init__ — videoWidget을 만든 뒤)."""
        self._screenshot_frame = None     # 열린 틀 (없으면 None)
        self._screenshot_pending = None   # (spec, rect) — 틀을 숨기고 찍기를 기다리는 동안
        self._screenshot_style: sm.Style = sm.DEFAULT_STYLE   # 표시 도구·색·굵기 — 다음 틀이 이것으로 열림
        self._screenshot_marks: Tuple[sm.Mark, ...] = ()       # 복사를 청한 순간의 표시 — 찍은 그림에 그려 넣음, 닫으면 비움
        self._screenshot_grab = grab_region   # 인스턴스 속성 — 시험이 바꿈
        self._screenshot_render = screenshot_inwindow.window_picture   # Mac 창 안 — 인스턴스 속성, 시험이 바꿈
        self._screenshot_pending_in_window = False   # 기다리는 찍기가 앱 그림인지 (Enter를 누른 때 가름)
        self._screenshot_timer = QTimer(self)
        self._screenshot_timer.setSingleShot(True)
        self._screenshot_timer.timeout.connect(self._screenshot_capture)
        self._screenshot_old_removed = False   # 이 창에서 옛 스크린샷 파일을 이미 지웠는지(첫 스크린샷 때 한 번)
        self._screenshot_asked = False    # 이 창에서 시스템 권한 물음(request)을 이미 띄웠는지
        self._screenshot_blocked = None   # (spec, rect) — 권한이 없어 막은 뒤 안내를 기다리는 동안
        self._screenshot_notice_timer = QTimer(self)   # 안내·물음은 틀의 슬롯 밖(다음 이벤트 차례)에서
        self._screenshot_notice_timer.setSingleShot(True)
        self._screenshot_notice_timer.timeout.connect(self._screenshot_show_permission_notice)

    def start_screenshot(self, _checked=False) -> None:
        """틀을 엶 — 이미 열려 있으면 그 틀을 다시 활성화(새 틀 없음), 찍기를 기다리면 아무것도 안 함. 재생은 건드리지 않음.

        틀은 늘 기본 자리(보이는 영상 그림)에서 열림 — 앞 틀에서 옮기거나 크기를 바꾼 자리는 복사·취소와 상관없이 기억하지 않음(사용자 12-16).
        틀을 만들거나 보이다가 예외면 정리(죽은 틀 참조가 남아 S가 막히지 않게)한 뒤 그 예외를 그대로 올림 — 부른 쪽이 알림."""
        if self._screenshot_pending is not None:
            return
        if self._screenshot_frame is not None:
            self._screenshot_frame.activate()
            return
        try:
            screens = screen_specs()
            start = sr.default_rect(self._screenshot_video_area(), screens)
            frame = ScreenshotFrame(screens, start, default=self._screenshot_default, parent=self,
                                    style=self._screenshot_style)
            frame.copyRequested.connect(self._screenshot_copy_requested)
            frame.cancelled.connect(self._screenshot_cancelled)
            frame.markStarted.connect(self._screenshot_mark_started)
            self._screenshot_frame = frame
            frame.show()
        except Exception:
            try:
                self._screenshot_close()
            finally:
                self._screenshot_frame = None
                self._screenshot_pending = None
            raise

    def _screenshot_picture_edges(self):
        """화면에 보이는 영상 그림의 가장자리 (left, top, right, bottom) — 뷰포트와 같은 전역 좌표(실수). 그림이 없으면 None."""
        view = self.videoWidget
        item = view.video_item
        if item.pixmap().isNull():
            return None
        rect = view.viewportTransform().mapRect(item.sceneBoundingRect())   # 정수로 반올림하는 mapFromScene은 쓰지 않음
        origin = view.viewport().mapToGlobal(QPoint(0, 0))
        left, top = origin.x() + rect.left(), origin.y() + rect.top()
        return (left, top, left + rect.width(), top + rect.height())

    def _screenshot_video_area(self) -> sr.Rect:
        """틀의 처음 자리 — 보이는 영상 그림(없거나 뷰포트를 덮으면 영상 위젯의 뷰포트)의 전역 사각형."""
        vp = self.videoWidget.viewport()
        viewport = QRect(vp.mapToGlobal(QPoint(0, 0)), vp.size()).getRect()
        return sr.picture_area(viewport, self._screenshot_picture_edges())

    def _screenshot_default(self):
        """틀의 R 키 — 그때의 화면들과 보이는 영상 그림으로 처음 자리."""
        return sr.default_rect(self._screenshot_video_area(), screen_specs())

    def _screenshot_remember_style(self, frame) -> None:
        """끝난 틀(복사·취소 모두)의 도구·색·굵기를 기억 — 다음 틀이 그것으로 열림(표시·자리는 아님). 지우개 도구는 기억하지 않음
        (틀의 remembered_style — 그 틀에서 지우개 직전에 쓴 도구, 색·굵기는 새 값)."""
        self._screenshot_style = frame.remembered_style

    def _screenshot_mark_started(self) -> None:
        """틀의 markStarted — 재생 중이면 멈춤(주석 펜슬의 on_pencil_started와 같은 규칙). 틀 창의 이벤트 처리기 안에서 불림 —
        예외는 report_from_handler(모달 없음)."""
        try:
            if self.timer.isActive():
                self.pause_video()
        except Exception:
            error_window.report_from_handler(LOG_PREFIX, "표시를 시작할 때 재생을 멈추다가 오류가 났습니다")

    def _screenshot_cancelled(self, reason: str) -> None:
        """틀의 cancelled (틀 창의 이벤트 처리기 안에서 불림 — 미루는 close만, 예외는 report_from_handler 뒤 틀 정리)."""
        try:
            frame = self._screenshot_frame
            if frame is not None:
                self._screenshot_remember_style(frame)
            self._screenshot_close()
            print(f"{LOG_PREFIX} 취소 ({reason})", flush=True)
        except Exception:
            error_window.report_from_handler(LOG_PREFIX, f"스크린샷 틀의 취소({reason})를 처리하다가 오류가 났습니다")
            self._screenshot_cleanup_after_error()

    def _screenshot_copy_requested(self, spec: sr.ScreenSpec, rect: sr.Rect) -> None:
        """틀의 copyRequested — 기억 → 복사됨 글 숨김 → 틀 창 숨김 → CAPTURE_DELAY_MS 뒤 찍기 (같은 차례에 찍으면 틀이 찍힘).
        틀 창의 이벤트 처리기 안에서 불림 — 예외는 report_from_handler(모달 없음) 뒤 틀 정리."""
        try:
            frame = self._screenshot_frame
            if frame is None:
                return
            self._screenshot_remember_style(frame)
            self.videoWidget.hide_screenshot_note()      # 앞 복사의 글이 이번 그림에 들어가지 않게
            in_window = self._screenshot_in_window(spec, rect)   # 한 번만 — 찍기 타이머 전에 창이 옮겨져도 다시 가르지 않음
            if self._screenshot_permission_blocks(in_window):
                self._screenshot_close()      # 틀의 슬롯 안 — 미루는 close (close가 blocked를 지우므로 그 뒤에 적음)
                self._screenshot_blocked = (spec, rect)
                print(f"{LOG_PREFIX} 화면 기록 권한이 없어 복사하지 않음 — 영역 ({rect[0]}, {rect[1]}) {rect[2]}×{rect[3]}", flush=True)
                self._screenshot_notice_timer.start(0)
                return
            self._screenshot_marks = tuple(frame.marks)
            frame.hide_overlays()
            self._screenshot_pending = (spec, rect)
            self._screenshot_pending_in_window = in_window
            self._screenshot_timer.start(CAPTURE_DELAY_MS)
        except Exception:
            error_window.report_from_handler(LOG_PREFIX, "스크린샷 복사를 시작하다가 오류가 났습니다")
            self._screenshot_cleanup_after_error()

    def _screenshot_cleanup_after_error(self) -> None:
        """(슬롯의 except 안에서) 틀 정리 — 그것도 실패하면 한 번 더 알리고, 틀·기다림 참조는 반드시 비움 (S가 다시 열리게)."""
        try:
            self._screenshot_close()
        except Exception:
            error_window.report_from_handler(LOG_PREFIX, "오류 뒤 스크린샷 틀을 닫다가 또 오류가 났습니다")
        finally:
            self._screenshot_frame = None
            self._screenshot_pending = None

    def _screenshot_in_window(self, spec: sr.ScreenSpec, rect: sr.Rect) -> bool:
        """Mac이고 영역이 이 창 안(제목 막대 빼고 — geometry)이며 그 화면의 배율이 창의 배율과 같은가 — 그러면 앱이 그림."""
        return sys.platform == "darwin" and sr.in_window(self.geometry().getRect(), self.devicePixelRatioF(), spec, rect)

    def _screenshot_permission_blocks(self, in_window: bool) -> bool:
        """Mac에서 화면 찍기(창 안이 아님)인데 화면 기록 권한이 없으면 True. 권한을 모르면(None) 기록 뒤 False."""
        if sys.platform != "darwin" or in_window:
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
            if getattr(self, "_closing_for_update", False) or not self.isVisible():
                return      # 안내를 보는 동안 창이 닫히는 중이거나 숨음 — 시스템 물음은 띄우지 않음(다음에 다시)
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
        in_window = self._screenshot_pending_in_window
        try:
            self._screenshot_remove_old_once()
            try:
                if in_window:
                    method = "앱 그림"
                    image = self._screenshot_render(self, self.videoWidget.viewport(), rect)
                    if image.isNull() or image.width() <= 0 or image.height() <= 0:
                        raise ScreenshotError(f"앱이 그린 그림이 비어 있습니다 — {_where(spec, rect)}")
                else:
                    method = "화면 찍기"
                    pixmap = self._screenshot_grab(spec, rect)
                    if pixmap.isNull() or pixmap.width() <= 0 or pixmap.height() <= 0:
                        raise ScreenshotError(f"찍은 그림이 비어 있습니다 — {_where(spec, rect)}")
                    image = pixmap.toImage()
                    if image.isNull():
                        raise ScreenshotError(f"찍은 그림을 이미지로 바꾸지 못했습니다 — {_where(spec, rect)}")
                if _fully_transparent(image):
                    raise ScreenshotError(f"찍은 그림이 비어 있습니다(전부 투명) — {_where(spec, rect)}")
                image.setDevicePixelRatio(1.0)
                w, h = image.width(), image.height()
                drawn = 0
                if self._screenshot_marks:     # 표시가 없으면 부르지 않음 — 그림은 찍은 그대로
                    drawn = screenshot_markup.draw_marks_on_image(image, self._screenshot_marks, rect)
                file_name = self._screenshot_to_clipboard(image)
            except Exception:
                error_window.show_unexpected(LOG_PREFIX, f"스크린샷을 찍지 못했습니다 — {_where(spec, rect)}")
                return
            try:      # 클립보드에 넣은 뒤의 일 — 실패해도 그림은 클립보드에 있음
                print(f"{LOG_PREFIX} 복사함: {w}×{h}px ({method}) — 화면 {spec.name!r} 배율 {spec.dpr}, "
                      f"영역 ({rect[0]}, {rect[1]}) {rect[2]}×{rect[3]} — 파일 {file_name or '없음(그림만)'}"
                      f"{f' · 표시 {drawn}개' if drawn else ''}", flush=True)
                self.videoWidget.show_screenshot_note(ui_text.text("shot.copied", size=sr.size_text((w, h))))
                if sys.platform == "darwin" and not in_window:      # 앱 그림은 권한과 상관없음 — 묻지도 적지도 않음
                    access = mac_screen_access.preflight()
                    shown = {True: "있음", False: "없음"}.get(access, "알 수 없음")
                    print(f"{LOG_PREFIX} 화면 기록 권한(Mac): {shown}", flush=True)
            except Exception:
                error_window.show_unexpected(LOG_PREFIX, "스크린샷은 복사했지만 표시·기록하다가 오류가 났습니다")
        finally:
            self._screenshot_pending = None
            self._screenshot_close()

    def _screenshot_remove_old_once(self) -> None:
        """이 창의 첫 스크린샷 때 한 번 옛 파일 지우기 — 지우지 못한 것은 stderr 한 줄씩, 폴더를 읽는 것 자체가 실패하면 트레이스백만(찍기는 계속)."""
        if self._screenshot_old_removed:
            return
        self._screenshot_old_removed = True
        try:
            for failure in screenshot_files.remove_old(screenshot_files.folder(), datetime.now()):
                print(f"{LOG_PREFIX} 옛 스크린샷 파일을 지우지 못함: {failure}", file=sys.stderr, flush=True)
        except Exception:
            print(f"{LOG_PREFIX} 옛 스크린샷 파일을 지우다가 오류가 났습니다\n\n{traceback.format_exc()}", file=sys.stderr, flush=True)

    def _screenshot_to_clipboard(self, image: QImage):
        """그림 + 이름 있는 PNG 파일의 URL을 클립보드에(붙여 넣으면 영상 이름 파일로 올라감). 파일을 쓰지 못하면 그림만 올리고
        오류 창(트레이스백째) — 그 파일 이름 대신 None을 돌려줌."""
        try:
            name = screenshot_files.file_name(self.filename_a, self.get_current_frame_index() + 1, datetime.now())
            path = write_png(image, screenshot_files.folder(), name)
        except Exception:
            QApplication.clipboard().setImage(image)
            error_window.show_unexpected(LOG_PREFIX, ui_text.korean("shot.file.failed"))
            return None
        mime = QMimeData()
        mime.setImageData(image)
        mime.setUrls([QUrl.fromLocalFile(path)])
        QApplication.clipboard().setMimeData(mime)
        return os.path.basename(path)

    def _screenshot_close(self, immediate: bool = False) -> None:
        """찍기 타이머 멈춤·기다림 지움·틀 닫기 (immediate는 창을 닫는 길에서만 — 틀의 슬롯·처리기 안에서는 False).
        참조를 먼저 비움 — 틀의 close가 실패해도 죽은 틀이 남지 않게."""
        frame = self._screenshot_frame
        self._screenshot_frame = None
        self._screenshot_pending = None
        self._screenshot_pending_in_window = False
        self._screenshot_blocked = None
        self._screenshot_marks = ()
        self._screenshot_timer.stop()
        self._screenshot_notice_timer.stop()
        if frame is not None:
            frame.close(immediate)
