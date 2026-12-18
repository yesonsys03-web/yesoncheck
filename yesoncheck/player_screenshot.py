# -*- coding: utf-8 -*-
"""스크린샷을 플레이어에 잇는 믹스인 (PlayerScreenshotMixin) — 틀 열기(늘 기본 자리)·도구 기억·목적별 찍기 길·클립보드·도구 줄 글·기록.

잇기만 한다: 사각형 규칙은 screenshot_rules, 화면 위의 틀은 screenshot_frame(신호만 냄), Mac 창 안의 그림은 screenshot_inwindow,
Mac 화면 기록 권한은 mac_screen_access, 파일 이름·캐시 폴더는 screenshot_files의 몫.
VideoPlayerBase의 부모 클래스로 붙고(PlayerHoverThumbsMixin 바로 뒤), 상태는 VideoPlayerBase.__init__이 부르는 _init_screenshot이 만든다.
이름은 모두 `screenshot`을 품어 다른 믹스인과 겹치지 않는다. player_base를 모듈 수준에서 import하지 말 것 (순환).

차례 (2026-12-16 — 틀은 복사 뒤에도 Esc까지 남음): start_screenshot → 틀(ScreenshotFrame) → 틀의 찍기 요청(copyRequested — 저장·끌기도
같은 길: 틀은 요청을 낸 순간 바쁨) → _screenshot_requested(목적, spec, rect): 도구·색·굵기를 기억하고 찍는 법을 한 번 가름 — Mac이고
영역이 이 창 안(배율도 같음)이면 앱이 그림(screenshot_inwindow — macOS 화면 찍기를 부르지 않아 macOS 물음이 없음, 사용자 12-16)이라 틀을
숨기지 않고 타이머 0, 아니면 화면 찍기(grab_region)라 틀 창을 숨긴 뒤 CAPTURE_DELAY_MS 뒤(같은 이벤트 차례에 찍으면 틀이 아직 화면에 남아
있음). Mac 창 밖인데 화면 기록 권한이 없으면 찍지 않고 틀을 비움(go_away("permission") — 표시 그대로, S로 되살림) 뒤 다음 차례에 안내·
시스템 물음. → 찍기 타이머 _screenshot_capture: 찍고(_screenshot_take — 표시를 그려 넣음) 목적표(_screenshot_finishers)의 마무리로 —
복사(_screenshot_finish_copy)는 그림을 장치 픽셀 그대로(배율 1) + 이번 찍기의 새 캐시 하위 폴더(screenshot_files.capture_folder)에 쓴
JPG의 URL을 클립보드에 → 기록 줄 → 도구 줄에 복사됨 글(screenshot_toolbar.COPIED_NOTE_MS) → 틀을 다시 보임(show_again — 바쁨이 풀림;
그사이 화면이 바뀌었으면 틀이 취소, 앱이 활성일 때만 틀을 활성으로 — 비활성이면 틀만 보이고 포커스는 뺏지 않음. 틀은 이 앱의 모달 창이 뜰 때만 비움). 저장(_screenshot_finish_save)은 저장 폴더에, 끌기(_screenshot_finish_drag —
끌기 단추를 누르는 순간 찍음; Mac 창 밖은 틀을 숨기지 않고 불투명도 0만)는 찍은 뒤 단추가 아직 눌려 있으면 새 하위 폴더의 JPG로 QDrag
(screenshot_drag — 이 앱의 표지를 실어 이 앱 창의 놓기 처리가 무시; Windows는 그 QDrag를 실행하지 않고 그 파일을 Windows 셸의 끌기로
끎 — screenshot_drag.run_drag) → 끄는 동안 틀 창을 숨김 → 끝나면 다시 보임; 일찍 놓았으면 끌지
않고 도구 줄 글. 끌기·저장은 클립보드를 건드리지 않음. 찍기·마무리가 실패하면 _screenshot_fail: 틀을 비운 뒤(go_away("error") —
오류 창이 틀에 가리지 않게, 표시 그대로, S로 되살림) 오류 창(트레이스백째). 앱 그림이 실패하면 화면 찍기로 넘어가지 않고 오류.
틀은 찍기 요청마다 바쁨이 되므로 이 믹스인은 그 바쁨을 반드시 show_again이나 go_away로 끝냄(아니면 틀이 Esc도 무시) — 오류 처리가 틀을
닫는 길(슬롯 오류의 정리)은 예외. cancelled면 도구·색·굵기를 기억하고 틀을 닫고 기록 줄. 틀을 열고 옮기는 동안 재생은 건드리지 않는다
(재생 중에도 그대로 돎) — 그리기 도구로 표시를 시작할 때만(markStarted) 재생을 멈춤(주석 펜슬과 같은 규칙).

표시: 찍기를 청한 순간의 표시(_screenshot_marks)를 찍은 그림에 그려 넣음(screenshot_markup.draw_marks_on_image) — 표시가 없으면
그 함수를 부르지도 않아 그림은 찍은 그대로. 찍은 뒤에는 그 사본을 놓음(틀의 표시는 그대로 — 고쳐서 다시 찍을 수 있음). 표시는 어디에도
저장하지 않고 틀을 닫으면 잊음. 도구·색·굵기(_screenshot_style)만 창이 떠 있는 동안 기억(찍기 요청·취소 어느 쪽이든).
찍을 때마다 새 하위 폴더라 앞서 클립보드가 가리키던 파일은 다음 복사가 바꾸지 않음.

틀은 주인(여기)이 닫는다: 틀의 신호 슬롯(_screenshot_cancelled·_screenshot_copy_requested는 틀 창의 이벤트 처리기 안에서 동기로 불림)과
찍기 타이머에서는 미루는 close()(틀이 deleteLater로 스스로 지워짐) — sip.delete·모달 창 금지. close(immediate=True)는 창을 닫는 길에서만
(_screenshot_close(immediate=True)) — 단 끄는 중의 출발 틀(끌기 루프 — QDrag.exec_의 중첩 루프, Windows는 셸 끌기의 OLE 모달 루프 —
안에서 창이 닫힘)은 어느 close도 아니고 shut만(숨김·신호 끊기 — 그 루프가 deleteLater를 실행해 끌기 단추·QDrag가 끌기 도중에 지워지지
않게, 결정 E: QDrag.exec_에서 확인한 것이고 Windows 셸 끌기 동안에도 Qt 이벤트가 돌므로 같은 규칙), 지우기는 끌기가 돌아온 뒤 끌기
마무리가(다시 보이지 않음). show_again·go_away는 cancelled("screens_changed")를 동기로
낼 수 있어 그 뒤 _screenshot_frame이 None일 수 있음 — 그 뒤에는 틀을 만지지 않음. 찍기는 타이머 슬롯이라 PyQt 가상 함수가 아님 —
예외는 error_window.show_unexpected(트레이스백째).
따라가기·붙이기 (설계 §7.7, 2026-12-17): 틀이 열린 동안 _ScreenshotWindowWatch(따로 된 QObject 필터 — VideoPlayerBase가 eventFilter를
이미 가짐)가 플레이어 창(옮김·크기·상태 — WINDOW_EVENTS)과 영상 뷰포트(크기)에서 틱을 기다리지 않고 바로 따라감(_screenshot_follow_check —
FOLLOW_MS 틱은 그물로 남음). 단 창 안 길(Windows — 아래 '그릇 고르기')은 뷰포트 크기에서는 확인하지 않음(2026-12-18): 그 필터는 뷰 자신의
맞춤(resizeEvent → fitInView)보다 먼저 돌아 창 안쪽은 새 크기·그림과 틀 자리는 옛것인 순간이라, 그 값으로 그릇을 고르면 창을 줄일 때마다 틀이
따로 된 창으로 갔다가 돌아옴 — 뒤이은 플레이어 창의 크기 이벤트(창 크기와 무관한 뷰포트 바뀜은 다음 틱)가 새 값으로 따라가고 고름.
따라가기마다 그림이 그대로여도 붙일지 다시 정함 — 따라가는 중이거나 틀의 가운데가 지금 보이는 영역 안이면
frame.set_attached(True)(Mac은 플레이어 창의 자식 창: 창을 끄는 동안 함께 움직임), 아니면 False(영상 밖으로 옮긴 틀은 다음 틱에 떨어짐).
플레이어 창 이벤트마다 SETTLE_MS 단발 타이머를 다시 세어 끝나면 frame.settle()(창 서버가 옮긴 틀 창을 화면 자리로 — 보이는 틀은 그대로).
틀 창의 높이(screenshot_frame 설명 '창 높이'): Mac에서 붙인 틀 창은 늘 플레이어 창의 높이 — 앱이 활성이 된 뒤에도 틀이 되돌림
(설계 §7.7 바로잡음 ③); 떨어진 틀 창은 Qt의 모델(다른 앱으로 가면 보통 높이 — 그 앱이 덮음, 돌아오면 뜨는 높이); Windows는 소유한
창이 늘 주인 위. 이 믹스인은 높이를 건드리지 않고 붙일지만 정함(set_attached).
따라가기의 첫 오류는 한 번 알리고 그 틀에서는 다시 따라가지 않음(_screenshot_follow_broken — 틀을 새로 열면 풂).
그릇 고르기 (설계 §7.11, 2026-12-18 — Windows만): 따로 된 틀 창은 플레이어 창을 옮기거나 크기를 바꿀 때 한 박자 늦게 따라와, 영상 위의 틀은
플레이어 창 안의 위젯(screenshot_window_host.WindowHost)에 그림. 이 믹스인은 재료만 줌 — start_screenshot이 틀을 보이기 전에
screenshot_window_host.uses_window_host()일 때만 frame.host_materials(_screenshot_host_materials — 보이는 영상 영역·창 안쪽·창의 화면·
최소화)와 frame.host_mode(탈출구 YESONCHECK_SHOT_HOST)를 넣고, 따라가기마다 frame.check_holder(). 고르기·바꾸기·기록 줄은 틀의 몫.
Mac·offscreen은 재료를 주지 않아 틀이 늘 따로 된 창(예전 길 그대로). 찍는 법은 바뀌지 않음.
놓은 뒤 앞 창 (설계 §7.12, 2026-12-18 — 같은 블록, Windows만): 틀을 다시 보일 때(show_again) 활성화할지 정하는 '앱이 활성인가'(frame.app_state)를
_windows_app_state로 바꿔 끼움 — Qt의 앱 상태가 아니라 OS 앞 창이 이 프로세스의 것인지(windows_foreground.foreground_is_ours)를 부를 때마다 물음.
다른 앱에 끌어 놓은 직후 Qt는 아직 활성이라고 해(Windows 러너 실측) 틀이 그 앱에서 앞 창을 되찾던 것을 막음. Mac·offscreen은 틀의 기본값(Qt 앱 상태) 그대로.
`sys`에서는 sys.platform만 부를 때 읽음(시험이 모듈의 sys를 바꿈).
"""

import os
import sys
import traceback
from datetime import datetime
from typing import List, Tuple

import numpy as np

from PyQt5 import sip
from PyQt5.QtCore import QEvent, QMimeData, QObject, QPoint, QRect, Qt, QTimer, QUrl
from PyQt5.QtGui import QDrag, QGuiApplication, QImage, QPixmap
from PyQt5.QtWidgets import QAbstractSpinBox, QApplication, QComboBox, QLineEdit

from yesoncheck import error_window, mac_screen_access, screenshot_encode, screenshot_files, ui_text
from yesoncheck import screenshot_marks as sm
from yesoncheck import screenshot_drag, screenshot_frame, screenshot_inwindow, screenshot_markup, screenshot_save, screenshot_toolbar, screenshot_window_host
from yesoncheck import screenshot_rules as sr
from yesoncheck import windows_foreground
from yesoncheck.screenshot_frame import ScreenshotFrame

CAPTURE_DELAY_MS = 150  # 틀 창을 숨긴 뒤 찍기까지 — 창이 화면에서 실제로 사라질 시간
LOG_PREFIX = "[스크린샷]"
MAX_SAME_NAME = 9      # 같은 이름을 다른 프로그램이 열고 있을 때(Windows) 붙이는 _2 … _9까지
METHOD_RENDER = "앱 그림"     # 찍는 법 (기록 줄) — Mac 창 안
METHOD_GRAB = "화면 찍기"     # 그 밖
DRAG_FAILED = "스크린샷을 끌지 못했습니다 — {where}"     # 끌기 마무리 실패의 오류 창 글
DRAG_SHOW_AGAIN_FAILED = "스크린샷은 끌었지만 틀을 다시 보이다가 오류가 났습니다 — {where}"     # 끌기가 돌아온 뒤 다시 보이기(show_again) 실패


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


def write_jpg(image: QImage, folder: str, name: str) -> str:
    """같은 폴더의 임시 이름으로 JPG(품질 95·4:4:4 — screenshot_encode)를 쓴 뒤 os.replace — 이름이 이미 있으면 덮어씀. 다른 프로그램이
    그 파일을 열고 있어 PermissionError(Windows)면 `<이름>_2.jpg` … `_9.jpg`를 차례로. 실패하면 임시 파일을 지우고 예외
    (인코더·파일 쓰기 예외는 그대로 올라옴)."""
    os.makedirs(folder, exist_ok=True)
    tmp = os.path.join(folder, f".tmp_{os.getpid()}_{name}")
    try:
        data = screenshot_encode.jpeg_bytes(image)
        with open(tmp, "wb") as handle:
            handle.write(data)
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


def _windows_app_state() -> Qt.ApplicationState:
    """'이 앱이 활성인가'를 Qt의 앱 상태가 아니라 OS 앞 창의 프로세스로 (Windows의 창 안 틀 길만 — start_screenshot이 틀의 app_state에 끼움).
    틀을 다른 앱에 끌어 놓으면 그 앱이 앞 창이 되지만 끌기가 돌아온 순간 QGuiApplication.applicationState()는 아직 Active라(Windows 러너 실측 —
    약 0.1초 뒤에야 Inactive) 그 값으로 다시 보이는 틀(show_again)이 활성화하면 이 앱이 앞 창을 되찾음. 값을 쥐지 않고 부를 때마다 OS에 물음.
    물음이 실패하면(user32를 열지 못함 등) 예외 그대로 — 틀을 다시 보이던 마무리가 오류 창으로 알림(활성·비활성을 지어내지 않음)."""
    return Qt.ApplicationActive if windows_foreground.foreground_is_ours() else Qt.ApplicationInactive


FOLLOW_MS = 30      # 틀이 열린 동안 보이는 영상 그림이 바뀌었는지 보는 간격 (창 옮기기·크기·전체 화면·확대·이동을 한 길로 받음) — 창 이벤트는 바로(_ScreenshotWindowWatch), 이것은 그물
SETTLE_MS = 200     # 플레이어 창의 마지막 옮김·크기·상태 바뀜 뒤 틀 창을 화면 자리로 되돌리기까지 (ScreenshotFrame.settle — 붙인 창은 창 서버가 함께 옮김)
WINDOW_EVENTS = (QEvent.Move, QEvent.Resize, QEvent.WindowStateChange)     # 플레이어 창의 이 이벤트 — 바로 따라감 + settle 다시 셈


class _ScreenshotWindowWatch(QObject):
    """틀이 열린 동안 플레이어 창과 영상 뷰포트에 거는 이벤트 필터 (설계 §7.7) — 플레이어 창의 옮김·크기·상태(WINDOW_EVENTS)는 바로
    따라가고 settle을 다시 셈, 뷰포트 크기는 바로 따라가기만(settle 없음) — 단 창 안 길(Windows)의 뷰포트 크기에서는 아무것도 안 함:
    뷰포트에 건 이 필터는 뷰 자신의 resizeEvent(그림 맞춤)보다 먼저 불려(나중에 건 필터가 먼저) 그림·틀 자리가 아직 옛것이라 그 값으로
    그릇을 고르면 안 됨(_screenshot_window_event). VideoPlayerBase가
    eventFilter를 이미 가지므로(같은 이름을 믹스인에 두지 않음 — CLAUDE.md) 따로 된 작은 객체. 이벤트는 늘 그대로 보냄(False).
    PyQt5 가상 함수라 예외를 내보내지 않음 — 처음 한 번 report_from_handler 뒤 스스로 떨어짐(같은 오류로 창이 쌓이지 않게)."""

    def __init__(self, player, viewport):
        super().__init__(player)
        self._player = player
        self._targets = [player, viewport]
        self._failed = False
        for target in self._targets:
            target.installEventFilter(self)

    def detach(self) -> None:
        """두 필터를 뗌 — 여러 번 불러도 됨 (그 뒤 eventFilter는 아무것도 안 함)."""
        targets, self._targets = self._targets, []
        for target in targets:
            if not sip.isdeleted(target):
                target.removeEventFilter(self)

    def eventFilter(self, watched, event):  # noqa: N802 (Qt 가상 함수 이름)
        try:
            if not self._targets:
                return False
            kind = event.type()
            if watched is self._player:
                if kind in WINDOW_EVENTS:
                    self._player._screenshot_window_event(settle=True)
            elif kind == QEvent.Resize:
                self._player._screenshot_window_event(settle=False)
        except BaseException:
            if not self._failed:
                self._failed = True
                error_window.report_from_handler(LOG_PREFIX, "플레이어 창을 따라 스크린샷 틀을 옮기다가 오류가 났습니다")
            self.detach()
        return False


class PlayerScreenshotMixin:
    """S 키·재생 줄의 스크린샷 단추·Tools 메뉴가 부르는 start_screenshot과 그 뒤의 찍기."""

    def _init_screenshot(self) -> None:
        """상태와 찍기 타이머 (VideoPlayerBase.__init__ — videoWidget을 만든 뒤)."""
        self._screenshot_frame = None     # 열린 틀 (없으면 None)
        self._screenshot_pending = None   # (spec, rect) — 찍기 타이머를 기다리는 동안 (틀은 바쁨)
        self._screenshot_pending_purpose = None   # 기다리는 찍기의 목적 — "copy"·"save"·"drag" (_screenshot_finishers의 열쇠)
        self._screenshot_drawn = 0        # 마무리에 넘기는 찍은 그림에 그려 넣은 표시 수 (복사 기록 줄)
        self._screenshot_style: sm.Style = sm.DEFAULT_STYLE   # 표시 도구·색·굵기 — 다음 틀이 이것으로 열림
        self._screenshot_marks: Tuple[sm.Mark, ...] = ()       # 찍기를 청한 순간의 표시 — 찍은 그림에 그려 넣음, 찍은 뒤·닫으면 비움
        self._screenshot_grab = grab_region   # 인스턴스 속성 — 시험이 바꿈
        self._screenshot_render = screenshot_inwindow.window_picture   # Mac 창 안 — 인스턴스 속성, 시험이 바꿈
        self._screenshot_button_down = screenshot_drag.left_button_down   # 찍은 뒤 끌기 단추가 아직 눌려 있는지 — 인스턴스 속성, 시험이 바꿈
        # 끌기 실행 — 놓일 때까지 돌아오지 않고 그동안 Qt 이벤트가 돎: Mac·그 밖은 QDrag.exec_(중첩 이벤트 루프), Windows는 셸의 끌기
        # (OLE의 모달 루프 — QDrag는 실행하지 않음). 인스턴스 속성, 시험이 바꿈
        self._screenshot_exec_drag = screenshot_drag.run_drag
        self._screenshot_drag_frame = None    # 끄는 중(끌기 루프 안)의 출발 틀 — 그동안 닫으면 shut만, 지우기는 끌기가 돌아온 뒤(결정 E)
        self._screenshot_pending_in_window = False   # 기다리는 찍기가 앱 그림인지 (Enter를 누른 때 가름)
        self._screenshot_timer = QTimer(self)
        self._screenshot_timer.setSingleShot(True)
        self._screenshot_timer.timeout.connect(self._screenshot_capture)
        self._screenshot_old_removed = False   # 이 창에서 옛 스크린샷 파일을 이미 지웠는지(첫 스크린샷 때 한 번)
        self._screenshot_asked = False    # 이 창에서 시스템 권한 물음(request)을 이미 띄웠는지
        self._screenshot_follow_timer = QTimer(self)     # 열린 틀이 영상 그림을 따라가게 보는 타이머 (틀을 열 때 시작·닫을 때 멈춤)
        self._screenshot_follow_timer.setInterval(FOLLOW_MS)
        self._screenshot_follow_timer.timeout.connect(self._screenshot_follow_tick)
        self._screenshot_follow_last = None      # (그림 가장자리, 보이는 영역) — 지난 틱의 값, 그림이 없으면 None
        self._screenshot_follow_broken = False   # 따라가기가 오류를 냄 — 알렸고 이 틀에서는 다시 따라가지 않음 (틀을 새로 열면 풂)
        self._screenshot_watch = None     # _ScreenshotWindowWatch — 틀이 열린 동안만
        self._screenshot_settle_timer = QTimer(self)     # 플레이어 창의 마지막 창 이벤트 뒤 SETTLE_MS — 틀 창을 화면 자리로 (frame.settle)
        self._screenshot_settle_timer.setSingleShot(True)
        self._screenshot_settle_timer.setInterval(SETTLE_MS)
        self._screenshot_settle_timer.timeout.connect(self._screenshot_settle)
        self._screenshot_blocked = None   # (spec, rect) — 권한이 없어 막은 뒤 안내를 기다리는 동안
        self._screenshot_notice_timer = QTimer(self)   # 안내·물음은 틀의 슬롯 밖(다음 이벤트 차례)에서
        self._screenshot_notice_timer.setSingleShot(True)
        self._screenshot_notice_timer.timeout.connect(self._screenshot_show_permission_notice)

    def start_screenshot(self, _checked=False) -> None:
        """틀을 엶 — 이미 열려 있으면 그 틀을 다시 활성화(새 틀 없음 — 비운 틀이면 되살림), 찍기를 기다리면 아무것도 안 함.
        재생은 건드리지 않음.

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
            frame.saveRequested.connect(self._screenshot_save_requested)
            frame.dragRequested.connect(self._screenshot_drag_requested)
            frame.cancelled.connect(self._screenshot_cancelled)
            frame.markStarted.connect(self._screenshot_mark_started)
            self._screenshot_frame = frame
            self._screenshot_refresh_save_folder()
            if screenshot_window_host.uses_window_host():     # Windows의 진짜 화면만 — 그 밖(Mac·offscreen)은 재료를 주지 않아 예전 길 그대로
                frame.host_materials = self._screenshot_host_materials
                frame.host_mode = screenshot_window_host.shot_host_mode(os.environ)     # 탈출구 값은 S마다 읽음(시작 때 이미 검증 — 상태를 하나 더 두지 않음)
                frame.app_state = _windows_app_state     # 다시 보일 때 활성화할지는 OS 앞 창의 프로세스로 — 다른 앱에 놓은 뒤 앞 창을 되찾지 않게 (탈출구의 따로 된 틀 창도 같음)
            frame.show()
            self._screenshot_follow_last = self._screenshot_follow_now()
            self._screenshot_follow_broken = False
            self._screenshot_watch = _ScreenshotWindowWatch(self, self.videoWidget.viewport())
            self._screenshot_follow_check()     # 처음 붙이기 — 영상 위에서 열리므로 Mac은 플레이어 창에 붙임
            self._screenshot_follow_timer.start()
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

    def _screenshot_follow_now(self):
        """(그림 가장자리, 보이는 영역) — 보이는 그림이 없으면 None."""
        edges = self._screenshot_picture_edges()
        return None if edges is None else (edges, self._screenshot_video_area())

    def _screenshot_host_materials(self) -> sr.HostMaterials:
        """틀이 그릇(플레이어 창 안의 위젯 ↔ 따로 된 창)을 고를 재료 — 지금 값 (설계 §7.11; 틀의 host_materials로 줌 — Windows만).
        video: 보이는 영상 영역, client: 창 안쪽(창 안 위젯이 잘리는 사각형 — WindowHost.fit과 같은 셈 screenshot_window_host.client_rect),
        window_screen: 이 창이 지금 있는 화면의 (이름, geometry) — 네이티브 창이 아직 없으면 None, minimized: 최소화됐는지."""
        screen = screenshot_frame.window_screen(self)
        return sr.HostMaterials(
            video=self._screenshot_video_area(),
            client=screenshot_window_host.client_rect(self),
            window_screen=None if screen is None else (screen.name(), screen.geometry().getRect()),
            minimized=self.isMinimized())

    def _screenshot_follow_check(self) -> None:
        """따라가기 한 번 (틱·창 이벤트가 함께 씀) — 틀이 바쁘면(찍는 중 — 바쁜 틀의 follow_picture는 아무것도 안 함) 지난 값을 그대로 두고
        끝냄(찍기가 끝난 뒤 그사이의 움직임을 따라가게). 보이는 영상 그림의 가장자리가 바뀌었으면, 따라가는 중이거나 틀의 가운데가 (바뀌기 전)
        보이는 영역 안이었을 때 틀과 표시가 그 그림을 따라감(frame.follow_picture — 보이는 영역만 바뀐 것은 지난 값만 갱신: 같은 사상이어도
        부르면 떠 있는 문구 메뉴를 닫음). 그다음 그림이 그대로여도 늘 붙일지 다시 정함(설계 §7.7): 따라가는 중이거나 틀의 가운데가 지금 보이는
        영역 안이면 붙임 — 영상 밖으로 옮긴 틀은 다음 틱에 떨어짐(frame.set_attached — 붙일 창이 그대로면 층 함수를 부르지 않음, 층 함수는
        Mac에서만). 끝으로 틀이 그릇을 다시 봄(frame.check_holder — Windows 창 안 틀, 설계 §7.11: 지금 재료로 다시 고르고, 창 안이면 창 안
        위젯의 자리와 쌓인 차례를 맞춤; 재료를 주지 않은 틀 — Mac·offscreen — 은 아무것도 안 함). 예외는 그대로 올림(부른 쪽이
        _screenshot_follow_guarded — 틱·창 이벤트, start_screenshot은 자기 try 안에서 부름)."""
        frame = self._screenshot_frame
        if frame is None or frame.is_busy:
            return
        now, last = self._screenshot_follow_now(), self._screenshot_follow_last
        if now != last:
            self._screenshot_follow_last = now
            if (now is not None and last is not None and now[0] != last[0]
                    and (frame.following or sr.centre_inside(frame.rect, last[1]))):
                frame.follow_picture(last[0], now[0])
        if self._screenshot_frame is not frame:       # 따라가다 틀이 취소·닫힘
            return
        area = now[1] if now is not None else self._screenshot_video_area()
        frame.set_attached(frame.following or sr.centre_inside(frame.rect, area))
        frame.check_holder()

    def _screenshot_follow_guarded(self, context: str) -> None:
        """(타이머·이벤트 필터에서) 따라가기 한 번 — 처음 오류면 틱 타이머를 멈추고 report_from_handler(context) 뒤 이 틀에서는 다시 따라가지
        않음(같은 오류로 창이 쌓이지 않게 — 틀은 그대로)."""
        if self._screenshot_follow_broken:
            return
        try:
            self._screenshot_follow_check()
        except Exception:
            self._screenshot_follow_broken = True
            self._screenshot_follow_timer.stop()
            error_window.report_from_handler(LOG_PREFIX, context)

    def _screenshot_follow_tick(self) -> None:
        """FOLLOW_MS마다 (창 이벤트를 놓친 바뀜 — 확대·이동·영상 바뀜, 창 안 길은 창 크기와 무관한 뷰포트 크기 바뀜(사이드바·패널 여닫기)도 — 의
        그물) — 따라가기 한 번. 타이머 슬롯이라 예외는 report_from_handler 뒤 타이머를 멈춤."""
        if self._screenshot_frame is None:
            self._screenshot_follow_timer.stop()
            return
        self._screenshot_follow_guarded("영상 그림을 따라가는 타이머가 오류를 냈습니다")

    def _screenshot_window_event(self, settle: bool) -> None:
        """(_ScreenshotWindowWatch) 플레이어 창의 옮김·크기·상태 바뀜(settle=True)·영상 뷰포트 크기(settle=False) — 틱을 기다리지 않고 바로
        따라감, 창 이벤트면 settle 타이머를 다시 셈(마지막 이벤트 뒤 SETTLE_MS).
        단 창 안 길(틀에 host_materials를 준 때 — Windows)의 뷰포트 크기 이벤트는 따라가기 확인 없이 돌아감(2026-12-18): 뷰포트에 건 필터는 뷰
        자신의 resizeEvent(CustomVideoWidget.resizeEvent — 그림을 창에 다시 맞춤, fitInView)보다 먼저 돌아, 창이 줄어드는 그 순간은 창 안쪽
        (materials.client)은 이미 새 크기·영상 그림과 틀 자리는 아직 옛것. 그림 가장자리가 그대로라 따라갈 수도 없고, 그 반쯤 바뀐 값으로 그릇을
        고르면(frame.check_holder) 옛 틀 자리가 새 창 안쪽을 벗어나 따로 된 창으로 갔다가(창 밖으로 나감) 곧이어 돌아옴(Windows 러너 실측 —
        창을 줄이는 동안 두 기록 줄이 번갈아(한 묶음 7·8줄), 그사이 틀이 안 보이는 화면; 걸음마다 한 쌍인 것은 이 Mac의 offscreen 재현). 같은 창 크기 이벤트면 뒤이은 플레이어 창의 Resize(settle=True — 그때는 레이아웃·
        맞춤이 끝남)가, 창 크기와 무관한 뷰포트 바뀜(사이드바·패널 여닫기)은 다음 틱(FOLLOW_MS)이 새 값으로 따라가고 고름.
        Mac 길(재료를 주지 않은 틀)은 예전 그대로 뷰포트 크기에서도 바로 확인."""
        if self._screenshot_frame is None:
            return
        if not settle and self._screenshot_frame.host_materials is not None:
            return
        self._screenshot_follow_guarded("플레이어 창을 따라 스크린샷 틀을 옮기다가 오류가 났습니다")
        if settle:
            self._screenshot_settle_timer.start()

    def _screenshot_settle(self) -> None:
        """settle 타이머 — 자리를 벗어난 틀 창을 화면 자리로 (frame.settle). 타이머 슬롯이라 예외는 report_from_handler."""
        try:
            frame = self._screenshot_frame
            if frame is not None:
                frame.settle()
        except Exception:
            error_window.report_from_handler(LOG_PREFIX, "스크린샷 틀 창을 화면 자리로 되돌리다가 오류가 났습니다")

    def _screenshot_name(self, rect: sr.Rect, now: datetime) -> str:
        """저장·복사·끌기 파일의 이름 — 틀의 가운데가 보이는 영상 그림 위일 때만 '<영상>_f<번호>.jpg', 아니면(다른 화면·다른 앱 위·
        창이 최소화됐거나 안 보임·A 없음) 'YesonCheck_<날짜_시각>.jpg'."""
        on_video = bool(self.filename_a) and self.isVisible() and not self.isMinimized() \
            and sr.centre_inside(rect, self._screenshot_video_area())
        return screenshot_files.file_name(self.filename_a if on_video else None, self.get_current_frame_index() + 1, now)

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

    def screenshot_holds_key_focus(self) -> bool:
        """열린 창 안 스크린샷 틀이 키 포커스를 가졌는가 (frame.holds_key_focus) — force_focus가 물어 참이면 포커스를 가져가지 않음. 틀이 없거나
        그 C++ 객체가 이미 지워졌으면(플레이어 창의 자식 — 창을 지우는 중 등) 거짓."""
        frame = self._screenshot_frame
        return frame is not None and not sip.isdeleted(frame) and frame.holds_key_focus()

    def handle_screenshot_escape_key(self, event) -> bool:
        """플레이어 창의 Esc (설계 §7.8) — 틀이 열려 있으면 받고 True, 아니면(또는 Esc가 아니거나 Ctrl·Alt·Meta와 함께면) 받지 않고 False.
        틀 창이 아니라 플레이어 창이 키보드를 가졌을 때(제목 막대를 끌거나 플레이어를 누른 뒤)도 틀이 한 번에 닫히게 틀의 키 처리와 같은 길
        (frame.handle_key — 긋는 중인 획이면 그 획만 버림, 아니면 취소 'esc'; 바쁜 틀은 무시). 차례: 글자를 치는 칸·콤보(그 칸의 Esc) → 틀 →
        주석 모드(player_annotations). 누르고 있을 때의 자동 반복은 삼킴. 플레이어의 키 처리 두 곳(eventFilter·keyPressEvent)이 부름 —
        가상 함수 안이라 예외를 내보내지 않고 알림."""
        try:
            frame = self._screenshot_frame
            if frame is None or event.key() != Qt.Key_Escape:
                return False
            if event.modifiers() & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier):
                return False
            if isinstance(QApplication.focusWidget(), (QLineEdit, QAbstractSpinBox, QComboBox)):
                return False
            if event.isAutoRepeat():
                return True
            frame.handle_key(event)
            return True
        except BaseException:
            error_window.report_from_handler(LOG_PREFIX, "플레이어 창의 Esc로 스크린샷 틀을 닫다가 오류가 났습니다")
            return True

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
        """틀의 copyRequested (Enter·S·ㄴ·복사 단추·더블클릭) — 복사 목적의 찍기 길."""
        self._screenshot_requested("copy", spec, rect)

    def _screenshot_finishers(self) -> dict:
        """목적표 — 찍기의 목적 → 찍은 그림의 마무리 (image, spec, rect, method)."""
        return {"copy": self._screenshot_finish_copy, "save": self._screenshot_finish_save, "drag": self._screenshot_finish_drag}

    def _screenshot_save_requested(self, spec: sr.ScreenSpec, rect: sr.Rect) -> None:
        """틀의 saveRequested (Ctrl+S·⌘S·저장 단추) — 저장 목적의 찍기 길."""
        self._screenshot_requested("save", spec, rect)

    def _screenshot_drag_requested(self, spec: sr.ScreenSpec, rect: sr.Rect) -> None:
        """틀의 dragRequested (끌기 단추를 누름) — 끌기 목적의 찍기 길."""
        self._screenshot_requested("drag", spec, rect)

    def _screenshot_save_folder_text(self) -> str:
        """저장 단추 툴팁에 보일 지금 저장 폴더. 설정을 읽지 못하면 트레이스백을 stderr에 남기고 안내 글 — 틀은 그대로 열림(저장할 때 오류 창)."""
        try:
            return screenshot_save.current_folder()[0]
        except Exception:
            print(f"{LOG_PREFIX} 저장 폴더 설정을 읽지 못했습니다:\n{traceback.format_exc()}", file=sys.stderr, flush=True)
            return ui_text.text("shot.save.unreadable")

    def _screenshot_refresh_save_folder(self) -> None:
        """열린 틀이 있으면 저장 단추 툴팁의 폴더를 지금 값으로 (틀을 만들 때·저장 폴더를 바꾼 뒤)."""
        frame = self._screenshot_frame
        if frame is not None:
            frame.set_save_folder(self._screenshot_save_folder_text())

    def _screenshot_requested(self, purpose: str, spec: sr.ScreenSpec, rect: sr.Rect) -> None:
        """틀의 찍기 요청 (purpose "copy"·"save"·"drag" — 아니면 ValueError, 틀은 이미 바쁨). 도구·색·굵기 기억 → 찍는 법을 한 번 가름
        (찍기 타이머 전에 창이 옮겨져도 다시 가르지 않음) → Mac 화면 찍기인데 권한이 없으면 틀을 비우고(permission — 표시 그대로) 안내는
        다음 차례로 → 아니면 그 순간의 표시를 쥐고, 앱 그림(창 안)이면 틀을 숨기지 않고 타이머 0, 화면 찍기면 틀 창을 숨긴 뒤(Mac 끌기는
        불투명도 0만) CAPTURE_DELAY_MS (같은 차례에 찍으면 틀이 찍힘). 틀 창의 이벤트 처리기 안에서 불림 — 예외는 report_from_handler(모달
        없음) 뒤 틀 정리."""
        try:
            if purpose not in self._screenshot_finishers():
                raise ValueError(f"모르는 찍기 목적: {purpose!r} (가능: {', '.join(self._screenshot_finishers())})")
            frame = self._screenshot_frame
            if frame is None:
                return
            self._screenshot_remember_style(frame)
            in_window = self._screenshot_in_window(spec, rect)
            if self._screenshot_permission_blocks(in_window):
                print(f"{LOG_PREFIX} 화면 기록 권한이 없어 복사하지 않음 — 영역 ({rect[0]}, {rect[1]}) {rect[2]}×{rect[3]}", flush=True)
                frame.go_away("permission")     # 안내·시스템 물음이 틀에 가리지 않게 — 표시 그대로, S로 되살림
                if self._screenshot_frame is not frame:
                    return      # go_away가 틀을 취소함(바쁜 동안 화면이 바뀜) — 그 틀의 안내는 띄우지 않음
                self._screenshot_blocked = (spec, rect)
                self._screenshot_notice_timer.start(0)
                return
            self._screenshot_marks = tuple(frame.marks)
            self._screenshot_pending = (spec, rect)
            self._screenshot_pending_purpose = purpose
            self._screenshot_pending_in_window = in_window
            if in_window:
                self._screenshot_timer.start(0)      # 앱이 그림 — 틀 창이 그림에 들지 않으니 숨기지 않음
            else:
                if purpose == "drag" and sys.platform == "darwin":
                    frame.fade_overlays()       # Mac 끌기 — 숨기지 않고 불투명도 0만(끌기의 출발 창이 살아 있게; 숨기면 끌기가 안 됨)
                else:
                    frame.hide_overlays()       # 복사·저장, Windows 끌기
                self._screenshot_timer.start(CAPTURE_DELAY_MS)
        except Exception:
            error_window.report_from_handler(LOG_PREFIX, "스크린샷 찍기를 시작하다가 오류가 났습니다")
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
        """찍기 타이머 — 기다림을 비우고 찍어(_screenshot_take) 목적표의 마무리에 넘김(마무리가 틀을 다시 보이거나 비움). 찍기가
        실패하면 _screenshot_fail(틀을 비운 뒤 오류 창 — 트레이스백째, 클립보드 그대로). 기다림이 없으면(틀을 닫음) 아무것도 안 함."""
        pending = self._screenshot_pending
        if pending is None:
            return
        spec, rect = pending
        purpose = self._screenshot_pending_purpose
        in_window = self._screenshot_pending_in_window
        marks = self._screenshot_marks
        self._screenshot_pending = None
        self._screenshot_pending_purpose = None
        self._screenshot_pending_in_window = False
        self._screenshot_marks = ()
        try:
            finish = self._screenshot_finishers()[purpose]
            self._screenshot_remove_old_once()
            image, method, drawn = self._screenshot_take(spec, rect, in_window, marks)
        except Exception:
            self._screenshot_fail(f"스크린샷을 찍지 못했습니다 — {_where(spec, rect)}")
            return
        self._screenshot_drawn = drawn
        finish(image, spec, rect, method)

    def _screenshot_take(self, spec: sr.ScreenSpec, rect: sr.Rect, in_window: bool, marks) -> Tuple[QImage, str, int]:
        """찍음 → (그림(장치 픽셀, 배율 1), 찍는 법, 그려 넣은 표시 수). 앱 그림(in_window)·화면 찍기 — 비었거나 전부 투명이면
        ScreenshotError. 표시가 있으면 그려 넣음(없으면 draw_marks_on_image를 부르지 않음 — 그림은 찍은 그대로)."""
        if in_window:
            method = METHOD_RENDER
            image = self._screenshot_render(self, self.videoWidget.viewport(), rect)
            if image.isNull() or image.width() <= 0 or image.height() <= 0:
                raise ScreenshotError(f"앱이 그린 그림이 비어 있습니다 — {_where(spec, rect)}")
        else:
            method = METHOD_GRAB
            pixmap = self._screenshot_grab(spec, rect)
            if pixmap.isNull() or pixmap.width() <= 0 or pixmap.height() <= 0:
                raise ScreenshotError(f"찍은 그림이 비어 있습니다 — {_where(spec, rect)}")
            image = pixmap.toImage()
            if image.isNull():
                raise ScreenshotError(f"찍은 그림을 이미지로 바꾸지 못했습니다 — {_where(spec, rect)}")
        if _fully_transparent(image):
            raise ScreenshotError(f"찍은 그림이 비어 있습니다(전부 투명) — {_where(spec, rect)}")
        image.setDevicePixelRatio(1.0)
        drawn = 0
        if marks:
            drawn = screenshot_markup.draw_marks_on_image(image, marks, rect)
        return image, method, drawn

    def _screenshot_finish_copy(self, image: QImage, spec: sr.ScreenSpec, rect: sr.Rect, method: str) -> None:
        """복사의 마무리 — 그림 + 이번 찍기의 새 하위 폴더에 쓴 JPG의 URL을 클립보드에 → 기록 줄 → 도구 줄에 복사됨 글 → 틀을 다시
        보임(글을 먼저 — 틀이 다시 보일 때 글이 있게). 클립보드에 넣지 못하면 찍기 실패(클립보드 그대로), 넣은 뒤의 일이 실패하면
        '복사했지만' — 둘 다 _screenshot_fail. 파일만 못 쓰면 그림만 복사(_screenshot_to_clipboard가 틀을 비우고 알림)."""
        w, h = image.width(), image.height()
        drawn = self._screenshot_drawn
        try:
            file_name = self._screenshot_to_clipboard(image, rect)
        except Exception:
            self._screenshot_fail(f"스크린샷을 찍지 못했습니다 — {_where(spec, rect)}")
            return
        try:      # 클립보드에 넣은 뒤의 일 — 실패해도 그림은 클립보드에 있음
            print(f"{LOG_PREFIX} 복사함: {w}×{h}px ({method}) — 화면 {spec.name!r} 배율 {spec.dpr}, "
                  f"영역 ({rect[0]}, {rect[1]}) {rect[2]}×{rect[3]} — 파일 {file_name or '없음(그림만)'}"
                  f"{f' · 표시 {drawn}개' if drawn else ''}", flush=True)
            if sys.platform == "darwin" and method == METHOD_GRAB:      # 앱 그림은 권한과 상관없음 — 묻지도 적지도 않음
                access = mac_screen_access.preflight()
                shown = {True: "있음", False: "없음"}.get(access, "알 수 없음")
                print(f"{LOG_PREFIX} 화면 기록 권한(Mac): {shown}", flush=True)
            frame = self._screenshot_frame
            if frame is not None:
                frame.show_note(ui_text.text("shot.copied", size=sr.size_text((w, h))), screenshot_toolbar.COPIED_NOTE_MS)
                frame.show_again()      # 이 뒤 틀이 취소됐을 수 있음(screens_changed) — 더 만지지 않음
        except Exception:
            self._screenshot_fail("스크린샷은 복사했지만 표시·기록하다가 오류가 났습니다")

    def _screenshot_finish_save(self, image: QImage, spec: sr.ScreenSpec, rect: sr.Rect, method: str) -> None:
        """저장의 마무리 — 저장 폴더(기본이면 만듦)에 이름 붙은 JPG(덮지 않음, 같은 이름은 _2…) → 기록 줄 → 도구 줄에 저장됨 글 → 틀을
        다시 보임. 클립보드는 건드리지 않음. 폴더 설정을 읽지 못함·폴더 없음·권한·디스크 실패는 다른 폴더에 쓰지 않고 _screenshot_fail
        (Mac이고 PermissionError면 개인정보 안내를 덧붙임). 어떤 예외도 밖으로 내지 않음 — 틀의 바쁨은 show_again이나 go_away로 끝남."""
        w, h = image.width(), image.height()
        written = None
        context = screenshot_save.SAVE_FAILED.format(path=_where(spec, rect))
        try:
            name = self._screenshot_name(rect, datetime.now())
            try:
                folder, is_default = screenshot_save.current_folder()
            except Exception:
                context = screenshot_save.SAVE_FAILED.format(path=f"저장 폴더 설정을 읽지 못함: {screenshot_save.prefs_path()}")
                raise
            context = screenshot_save.SAVE_FAILED.format(path=os.path.join(folder, name))
            written = screenshot_save.save_jpg(image, folder, name, create=is_default)
            print(f"{LOG_PREFIX} 저장함: {w}×{h}px — {written}", flush=True)
            frame = self._screenshot_frame
            if frame is not None:
                frame.show_note(ui_text.text("shot.saved", name=os.path.basename(written)), screenshot_toolbar.SAVED_NOTE_MS)
                frame.show_again()      # 이 뒤 틀이 취소됐을 수 있음(screens_changed) — 더 만지지 않음
        except Exception as exc:
            if written is not None:
                context = f"스크린샷은 저장했지만 표시·기록하다가 오류가 났습니다 — {written}"
            elif sys.platform == "darwin" and isinstance(exc, PermissionError):
                context += "\n" + screenshot_save.MAC_DENIED_HINT
            self._screenshot_fail(context)

    def _screenshot_finish_drag(self, image: QImage, spec: sr.ScreenSpec, rect: sr.Rect, method: str) -> None:
        """끌기의 마무리 — 끌기 단추가 아직 눌려 있으면 이번 찍기의 새 하위 폴더에 쓴 JPG + 그림 + 이 앱의 표지로 QDrag를 만들어 끌기를
        시작(_screenshot_exec_drag = screenshot_drag.run_drag — Mac·그 밖은 QDrag.exec_의 중첩 이벤트 루프, Windows는 QDrag를 실행하지 않고
        그 파일과 끌리는 모양을 Windows 셸의 끌기(OLE의 모달 루프)로 끌고 돌아오면 끌기 단추의 창에 놓음을 알림; 어느 쪽이든 놓일 때까지
        돌아오지 않고 그동안 Qt 이벤트·타이머가 돎. 그 직후 틀 창을 숨김 — _screenshot_hide_for_drag) → 끝나면 기록 줄(결과는 참고용 —
        놓였어도 IgnoreAction일 수 있어 알림 없음) → 틀이 아직 그것이면 다시 보임(여기서 실패하면 오류 창의 머리글은 DRAG_SHOW_AGAIN_FAILED —
        끌기는 끝났음). 일찍 놓았으면 끌지 않고 도구 줄 글 + 기록 줄 뒤 다시
        보임(오류 아님). 클립보드는 건드리지 않음. 어떤 예외도 밖으로 내지 않음 — 틀의 바쁨은 show_again이나 go_away로 끝남. 끄는 동안
        (끌기 루프 안) 틀이 닫혔으면(_screenshot_close가 shut만 — 결정 E) 다시 보이지 않고 끌기가 돌아온 뒤 여기서 지움(바깥 루프라
        미루는 close가 안전)."""
        frame = self._screenshot_frame
        if frame is None:
            return      # 틀을 닫았음 — 끌 출발 위젯도, 끝낼 바쁨도 없음
        w, h = image.width(), image.height()
        failed = DRAG_FAILED        # 오류 창의 머리글 — 끌기가 돌아온 뒤의 실패는 다시 보이기의 것
        try:
            if not self._screenshot_button_down():
                print(f"{LOG_PREFIX} 끌지 않음 — 찍기 전에 단추를 놓음", flush=True)
                frame.show_note(ui_text.text("shot.drag.released"), screenshot_toolbar.DRAG_NOTE_MS)
                frame.show_again()      # 이 뒤 틀이 취소됐을 수 있음(screens_changed) — 더 만지지 않음
                return
            now = datetime.now()
            name = self._screenshot_name(rect, now)
            path = write_jpg(image, screenshot_files.capture_folder(now), name)
            drag = QDrag(frame.drag_source())
            drag.setMimeData(screenshot_drag.drag_mime(image, path))
            drag.setPixmap(screenshot_drag.drag_pixmap(image))
            QTimer.singleShot(0, self._screenshot_hide_for_drag)
            self._screenshot_drag_frame = frame
            try:
                result = self._screenshot_exec_drag(drag)
            finally:
                self._screenshot_drag_frame = None
                if self._screenshot_frame is not frame:
                    frame.close()       # 끄는 동안 닫힌 틀(shut만 됨) — 이제 끌기 루프 밖이라 지움
            print(f"{LOG_PREFIX} 끌기: {w}×{h}px — 파일 {os.path.basename(path)} (결과 {int(result)} — 참고용)", flush=True)
            if self._screenshot_frame is frame:
                failed = DRAG_SHOW_AGAIN_FAILED
                frame.show_again()      # 이 뒤 틀이 취소됐을 수 있음(screens_changed) — 더 만지지 않음
        except Exception:
            if self._screenshot_frame is frame:
                self._screenshot_fail(failed.format(where=_where(spec, rect)))
            else:       # 끄는 동안 틀이 닫힘(위 finally가 지움) — 알리기만
                error_window.show_unexpected(LOG_PREFIX, failed.format(where=_where(spec, rect)))

    def _screenshot_hide_for_drag(self) -> None:
        """끌기를 시작한 직후(끌기 루프 안 — 0ms 타이머: Mac은 QDrag.exec_의 중첩 루프, Windows는 셸 끌기의 OLE 모달 루프가 돌리는 Qt
        이벤트) 틀 창을 숨김: Mac은 흐리게 둔 틀 밑의 창이 놓기를 받게(Windows는 찍을 때 이미 숨김). 끌기가 이미 끝났으면(끌기가 이벤트를
        돌리지 않고 돌아옴)·그 틀이 이미 닫혔으면 아무것도 안 함 — 다시 보인 틀을 숨기지 않게. 타이머 슬롯."""
        try:
            frame = self._screenshot_drag_frame
            if frame is not None and frame is self._screenshot_frame:
                frame.hide_overlays()
        except Exception:
            error_window.show_unexpected(LOG_PREFIX, "끌기를 시작한 뒤 스크린샷 틀을 숨기다가 오류가 났습니다")

    def _screenshot_fail(self, context: str) -> None:
        """(except 블록 안에서) 찍기·마무리 실패 — 열린 틀을 비운 뒤(go_away("error"): 창을 숨기고 바쁨을 풂, 표시 그대로, S로 되살림 —
        오류 창이 틀에 가리지 않게) 오류 창(error_window.show_unexpected — 지금 처리 중인 예외의 트레이스백째). 틀을 비우는 것까지
        실패하면 틀을 닫고(바쁜 틀이 남아 Esc도 안 먹지 않게) 그 오류도 알림."""
        frame = self._screenshot_frame
        if frame is not None:
            try:
                frame.go_away("error")
            except Exception:
                try:
                    self._screenshot_close()
                finally:
                    error_window.show_unexpected(LOG_PREFIX, "오류 뒤 스크린샷 틀을 비우다가 또 오류가 나 틀을 닫았습니다")
        error_window.show_unexpected(LOG_PREFIX, context)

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

    def _screenshot_to_clipboard(self, image: QImage, rect: sr.Rect):
        """그림 + 이름 있는 JPG 파일의 URL을 클립보드에(붙여 넣으면 영상 이름 파일로 올라감). 파일은 이번 찍기의 새 캐시 하위 폴더
        (screenshot_files.capture_folder)에 — 앞서 클립보드가 가리키던 파일을 덮지 않게. 파일을 쓰지 못하면 그림만 올리고
        _screenshot_fail(틀을 비운 뒤 오류 창, 트레이스백째) — 그 파일 이름 대신 None을 돌려줌."""
        try:
            now = datetime.now()
            name = self._screenshot_name(rect, now)
            path = write_jpg(image, screenshot_files.capture_folder(now), name)
        except Exception:
            QApplication.clipboard().setImage(image)
            self._screenshot_fail(ui_text.korean("shot.file.failed"))
            return None
        mime = QMimeData()
        mime.setImageData(image)
        mime.setUrls([QUrl.fromLocalFile(path)])
        QApplication.clipboard().setMimeData(mime)
        return os.path.basename(path)

    def _screenshot_close(self, immediate: bool = False) -> None:
        """찍기 타이머 멈춤·기다림 지움·틀 닫기 (immediate는 창을 닫는 길에서만 — 틀의 슬롯·처리기 안에서는 False). 끄는 중의 출발 틀
        (_screenshot_drag_frame — 끌기 루프(QDrag.exec_의 중첩 루프, Windows는 셸 끌기의 OLE 모달 루프) 안에서 창이 닫힘)이면 지우지 않고
        shut만(숨김·신호 끊기·잊기): 그 루프 안에서 낸 deleteLater는 그 루프가 실행해 끌기 단추와 QDrag(그 자식)가 끌기 도중에 지워짐
        (QDrag.exec_에서 확인 — Windows 셸 끌기 동안에도 Qt 이벤트가 돌므로 같은 규칙) — 지우기는 끌기 마무리가 끌기가 돌아온 뒤에(결정 E).
        참조를 먼저 비움 — 틀의 close가 실패해도 죽은 틀이 남지 않게."""
        self._screenshot_follow_timer.stop()
        self._screenshot_follow_last = None
        self._screenshot_settle_timer.stop()
        watch, self._screenshot_watch = self._screenshot_watch, None
        if watch is not None:       # 이 필터 안에서 불릴 수 있음(따라가다 취소) — 떼기만 하고 지우기는 미룸
            watch.detach()
            watch.deleteLater()
        frame = self._screenshot_frame
        self._screenshot_frame = None
        self._screenshot_pending = None
        self._screenshot_pending_purpose = None
        self._screenshot_pending_in_window = False
        self._screenshot_drawn = 0
        self._screenshot_blocked = None
        self._screenshot_marks = ()
        self._screenshot_timer.stop()
        self._screenshot_notice_timer.stop()
        if frame is None:
            return
        if frame is self._screenshot_drag_frame:
            frame.shut()
        else:
            frame.close(immediate)
