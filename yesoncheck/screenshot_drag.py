# -*- coding: utf-8 -*-
"""스크린샷 끌기의 Qt 도우미 — 주 단추가 아직 눌려 있는지, 끌기 내용(그림 + JPG 파일 URL + 이 앱의 표지)·끌리는 모양, QDrag 실행.

플레이어 상태는 모른다 (부르는 쪽은 player_screenshot의 끌기 마무리). 시험은 run_drag를 부르지 않음 — 진짜 끌기(QDrag.exec_ — 중첩
이벤트 루프)는 화면에서만, 시험은 믹스인의 인스턴스 속성 대역.
단추 상태: Mac·그 밖은 Qt(QApplication.mouseButtons — 스파이크 2026-12-16), Windows는 OS에 직접(GetAsyncKeyState) — 찍기 전에 누른 틀 창을
숨기므로 놓음이 다른 창으로 가 Qt가 모를 수 있음. GetAsyncKeyState는 물리 단추를 보므로 단추를 바꾼 설정(SM_SWAPBUTTON — 왼손잡이)이면
주 단추는 물리적인 오른쪽(VK_RBUTTON). 값의 0x8000 비트(지금 눌림)만 봄 — 아랫 비트는 '지난번 뒤 눌린 적 있음'.
"""

import sys
from typing import Optional

from PyQt5.QtCore import QByteArray, QMimeData, Qt, QUrl
from PyQt5.QtGui import QDrag, QImage, QPixmap
from PyQt5.QtWidgets import QApplication

from yesoncheck import screenshot_files

DRAG_THUMB_WIDTH = 200      # 끌리는 모양(그림 축소)의 최대 폭
SM_SWAPBUTTON = 23
VK_LBUTTON = 0x01
VK_RBUTTON = 0x02
KEY_DOWN_BIT = 0x8000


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


# --- 진단(이 브랜치만, merge 안 함): Windows 빌드 앱에서 끌 때마다 다른 형식 조합을 돌려 가며 채팅 앱이 받는 것을 찾음 ---
DIAG_COUNT = 5
DIAG_LABELS = ("지금 그대로", "그림 없음", "표지 없음", "파일 이름만", "그림만")
FILENAMEW_FORMAT = 'application/x-qt-windows-mime;value="FileNameW"'     # Windows Qt가 등록 형식 "FileNameW"(CFSTR_FILENAMEW)로 옮김
_diag_next = [1]


def diag_active() -> bool:
    """진단 끌기를 쓰는가 — 빌드한 Windows 앱에서만 (소스 실행·시험은 늘 drag_mime)."""
    return sys.platform == "win32" and bool(getattr(sys, "frozen", False))


def diag_take_next() -> int:
    """이번 끌기의 변형 번호(1~5)를 돌려주고 다음으로 — 5 다음은 1."""
    n = _diag_next[0]
    _diag_next[0] = n % DIAG_COUNT + 1
    return n


def diag_variant_mime(n: int, image: QImage, path: str):
    """진단 변형 n(1~5)의 끌기 내용과 이름 (QMimeData, label)."""
    if not 1 <= n <= DIAG_COUNT:
        raise ValueError(f"진단 변형 번호는 1~{DIAG_COUNT}: {n}")
    mime = QMimeData()
    marker = n != 3
    if n in (1, 3, 5):
        mime.setImageData(image)
    if n in (1, 2, 3):
        mime.setUrls([QUrl.fromLocalFile(path)])
    if n == 4:
        mime.setData(FILENAMEW_FORMAT, QByteArray((path + "\0").encode("utf-16-le")))
    if marker:
        mime.setData(screenshot_files.OWN_DRAG_FORMAT, QByteArray(b"1"))
    return mime, DIAG_LABELS[n - 1]


def drag_pixmap(image: QImage) -> QPixmap:
    """끌리는 모양 — 폭 min(DRAG_THUMB_WIDTH, 그림 폭)으로 부드럽게 줄인 그림 (좁은 그림은 키우지 않음)."""
    return QPixmap.fromImage(image.scaledToWidth(min(DRAG_THUMB_WIDTH, image.width()), Qt.SmoothTransformation))


def run_drag(drag: QDrag) -> int:
    """끌기 실행 — 놓일 때까지 돌아오지 않음(중첩 이벤트 루프). 결과는 참고용(채팅 앱에 놓여도 IgnoreAction일 수 있음)."""
    return drag.exec_(Qt.CopyAction)
