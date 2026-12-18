# -*- coding: utf-8 -*-
"""스크린샷 끌기의 Qt 도우미 — 주 단추가 아직 눌려 있는지, 끌기 내용(그림 + JPG 파일 URL + 이 앱의 표지)·끌리는 모양, 끌기 실행.

플레이어 상태는 모른다 (부르는 쪽은 player_screenshot의 끌기 마무리). 진짜 끌기(놓일 때까지 돌아오지 않는 루프)는 화면에서만 —
플레이어 시험은 믹스인의 인스턴스 속성 대역, run_drag 시험은 가짜 QDrag·가짜 셸 끌기 함수.
끌기 실행(run_drag)은 플랫폼마다 다름:
- Mac·그 밖: QDrag.exec_(Qt.CopyAction) — 그림 + 파일 URL + 표지, 끌리는 모양은 drag_pixmap.
- Windows(2026-12-18, 설계 §7.12): QDrag를 실행하지 않고 그 내용의 JPG 파일 하나를 Windows 셸의 끌기(windows_shell_drag.drag_file —
  탐색기가 파일을 끌 때와 같은 셸 데이터 객체·셸의 끌기 루프)로 끎. Qt의 OLE 끌기로 끈 것은 Chromium 기반 채팅 창에 들어가지 않았음
  (끌기 내용을 다섯 갈래로 바꿔도 같음 — 탐색기에서 끈 같은 파일은 들어감). 그래서 Windows에서는 가는 것이 파일뿐(그림 데이터·표지
  없음)이고 끌리는 모양도 Windows 기본 파일 모양 — 부르는 쪽이 만든 QDrag의 그림·끌리는 모양은 쓰이지 않음(받아들인 대가).
  셸 객체에는 이 앱의 표지가 없으므로 끄는 동안 screenshot_files.own_drag_in_progress()로 이 앱 창이 그 놓기를 받지 않게 함.
  셸 끌기의 실패는 그대로 예외(Qt 끌기로 바꾸지 않음).
단추 상태: Mac·그 밖은 Qt(QApplication.mouseButtons — 스파이크 2026-12-16), Windows는 OS에 직접(GetAsyncKeyState) — 찍기 전에 누른 틀 창을
숨기므로 놓음이 다른 창으로 가 Qt가 모를 수 있음. GetAsyncKeyState는 물리 단추를 보므로 단추를 바꾼 설정(SM_SWAPBUTTON — 왼손잡이)이면
주 단추는 물리적인 오른쪽(VK_RBUTTON). 값의 0x8000 비트(지금 눌림)만 봄 — 아랫 비트는 '지난번 뒤 눌린 적 있음'.
"""

import sys
from typing import Optional

from PyQt5.QtCore import QByteArray, QDir, QMimeData, Qt, QUrl
from PyQt5.QtGui import QDrag, QImage, QPixmap
from PyQt5.QtWidgets import QApplication

from yesoncheck import screenshot_files
from yesoncheck import windows_shell_drag      # 맨 위에서 불러옴(함수 안이 아님) — 빌드한 Windows 앱에 들어가게; Windows 밖에서도 import됨

DRAG_THUMB_WIDTH = 200      # 끌리는 모양(그림 축소)의 최대 폭
SM_SWAPBUTTON = 23
VK_LBUTTON = 0x01
VK_RBUTTON = 0x02
KEY_DOWN_BIT = 0x8000
SHELL_DRAG_LOG = "[스크린샷] Windows 셸 끌기: {result} 효과 {effect}"     # result: 놓음·취소, effect: 받는 쪽이 알린 DROPEFFECT(복사 1)


def _windows_user32():
    """user32 (Windows에만 있는 ctypes.windll — 부를 때 불러옴; 시험이 바꿈)."""
    import ctypes
    return ctypes.windll.user32


def left_button_down(platform: Optional[str] = None) -> bool:
    """주(왼쪽) 단추가 지금 눌려 있는가 — win32는 OS(단추 바꿈 설정 포함), 그 밖은 Qt."""
    platform = sys.platform if platform is None else platform
    if platform == "win32":
        user32 = _windows_user32()
        vk = VK_RBUTTON if user32.GetSystemMetrics(SM_SWAPBUTTON) else VK_LBUTTON
        return bool(user32.GetAsyncKeyState(vk) & KEY_DOWN_BIT)
    return bool(QApplication.mouseButtons() & Qt.LeftButton)


def drag_mime(image: QImage, path: str) -> QMimeData:
    """끌기 내용 — 그림 + JPG 파일의 URL(채팅 창은 이름 있는 파일로 올림) + 이 앱의 표지(이 앱 창에 놓으면 무시)."""
    mime = QMimeData()
    mime.setImageData(image)
    mime.setUrls([QUrl.fromLocalFile(path)])
    mime.setData(screenshot_files.OWN_DRAG_FORMAT, QByteArray(b"1"))
    return mime


def drag_pixmap(image: QImage) -> QPixmap:
    """끌리는 모양 — 폭 min(DRAG_THUMB_WIDTH, 그림 폭)으로 부드럽게 줄인 그림 (좁은 그림은 키우지 않음)."""
    return QPixmap.fromImage(image.scaledToWidth(min(DRAG_THUMB_WIDTH, image.width()), Qt.SmoothTransformation))


def _dragged_file(drag: QDrag) -> str:
    """끌기 내용의 URL이 로컬 파일 꼭 하나일 때 그 경로(그 OS의 구분자 — Windows 셸은 역슬래시 경로를 받음). 아니면 ValueError —
    어느 파일인지 어림하지 않음."""
    urls = drag.mimeData().urls()
    if len(urls) != 1 or not urls[0].isLocalFile():
        raise ValueError(f"Windows 셸 끌기는 로컬 파일 URL 하나만 끎 — 받은 URL {len(urls)}개: {[url.toString() for url in urls]}")
    return QDir.toNativeSeparators(urls[0].toLocalFile())


def run_drag(drag: QDrag, platform: Optional[str] = None, shell_drag=None) -> int:
    """끌기 실행 — 놓일 때까지 돌아오지 않음. 결과(Qt.DropAction)는 참고용(채팅 앱에 놓여도 IgnoreAction일 수 있음).
    win32가 아니면 drag.exec_(Qt.CopyAction)(중첩 이벤트 루프) 그대로.
    win32면 QDrag는 실행하지 않고(그림·끌리는 모양은 쓰이지 않음 — 모듈 설명) 그 내용의 로컬 파일 하나(아니면 ValueError)를
    shell_drag(path) → (hr, effect)로 끎(기본 windows_shell_drag.drag_file — OLE의 모달 루프). 끄는 동안 이 앱 창은 놓기를 받지 않음
    (own_drag_in_progress — 예외로 끝나도 풀림). 기록 한 줄(SHELL_DRAG_LOG) 뒤 놓음 + 복사 효과면 Qt.CopyAction, 아니면
    Qt.IgnoreAction. 셸 끌기의 예외는 그대로 올림. 실행하지 않은 QDrag는 Qt가 지우지 않으므로 어떻게 끝나든 deleteLater(쥔 그림이
    끌기 단추에 쌓이지 않게 — 실행한 QDrag를 Qt가 지우는 방식과 같음).
    platform·shell_drag는 시험이 넣는 자리(없으면 sys.platform·진짜 셸 끌기)."""
    platform = sys.platform if platform is None else platform
    if platform != "win32":
        return drag.exec_(Qt.CopyAction)
    shell_drag = windows_shell_drag.drag_file if shell_drag is None else shell_drag
    try:
        path = _dragged_file(drag)
        with screenshot_files.own_drag_in_progress():
            hr, effect = shell_drag(path)
    finally:
        drag.deleteLater()
    dropped = hr == windows_shell_drag.DRAGDROP_S_DROP
    print(SHELL_DRAG_LOG.format(result="놓음" if dropped else "취소", effect=effect), flush=True)
    return Qt.CopyAction if dropped and effect & windows_shell_drag.DROPEFFECT_COPY else Qt.IgnoreAction
