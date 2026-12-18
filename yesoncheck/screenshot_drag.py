# -*- coding: utf-8 -*-
"""스크린샷 끌기의 Qt 도우미 — 주 단추가 아직 눌려 있는지, 끌기 내용(그림 + JPG 파일 URL + 이 앱의 표지)·끌리는 모양, 끌기 실행.

플레이어 상태는 모른다 (부르는 쪽은 player_screenshot의 끌기 마무리). 진짜 끌기(놓일 때까지 돌아오지 않는 루프)는 화면에서만 —
플레이어 시험은 믹스인의 인스턴스 속성 대역, run_drag 시험은 가짜 QDrag·가짜 셸 끌기 함수.
끌기 실행(run_drag)은 플랫폼마다 다름:
- Mac·그 밖: QDrag.exec_(Qt.CopyAction) — 그림 + 파일 URL + 표지, 끌리는 모양은 drag_pixmap.
- Windows(2026-12-18, 설계 §7.12): QDrag를 실행하지 않고 그 내용의 JPG 파일 하나를 Windows 셸의 끌기(windows_shell_drag.drag_file —
  탐색기가 파일을 끌 때와 같은 셸 데이터 객체·셸의 끌기 루프)로 끎. Qt의 OLE 끌기로 끈 것은 Chromium 기반 채팅 창에 들어가지 않았음
  (끌기 내용을 다섯 갈래로 바꿔도 같음 — 탐색기에서 끈 같은 파일은 들어감). 그래서 Windows에서는 가는 것이 파일뿐 — QDrag에 실은
  그림 데이터·이 앱의 표지는 가지 않음(받아들인 대가). 끌리는 모양은 감: QDrag의 pixmap을 Qt 없는 값(폭·높이·BGRA 바이트)으로 바꿔
  넘기면 셸의 끌기 도우미가 데이터 객체에 실음(미리보기 + 받는 쪽의 글 — 없으면 셸의 기본 흰 타일).
  셸 객체에는 이 앱의 표지가 없으므로 끄는 동안 screenshot_files.own_drag_in_progress()로 이 앱 창이 그 놓기를 받지 않게 함.
  셸 끌기가 돌아오면 Qt에 놓음을 알림(_tell_qt_the_button_is_up — 셸의 끌기 루프가 진짜 놓음을 가져가 Qt는 끌기 단추가 눌린 줄 앎).
  셸 끌기의 실패는 그대로 예외(Qt 끌기로도, 끌리는 모양 없는 끌기로도 바꾸지 않음).
단추 상태: Mac·그 밖은 Qt(QApplication.mouseButtons — 스파이크 2026-12-16), Windows는 OS에 직접(GetAsyncKeyState) — 찍기 전에 누른 틀 창을
숨기므로 놓음이 다른 창으로 가 Qt가 모를 수 있음. GetAsyncKeyState는 물리 단추를 보므로 단추를 바꾼 설정(SM_SWAPBUTTON — 왼손잡이)이면
주 단추는 물리적인 오른쪽(VK_RBUTTON). 값의 0x8000 비트(지금 눌림)만 봄 — 아랫 비트는 '지난번 뒤 눌린 적 있음'.
"""

import sys
from typing import Optional

from PyQt5.QtCore import QByteArray, QDir, QEvent, QMimeData, QPointF, Qt, QUrl
from PyQt5.QtGui import QCursor, QDrag, QImage, QMouseEvent, QPixmap
from PyQt5.QtWidgets import QApplication, QWidget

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


def _drag_look(drag: QDrag) -> windows_shell_drag.DragImage:
    """QDrag의 끌리는 모양(pixmap)을 Qt 없는 값으로 — 장치 픽셀 그대로의 폭·높이와 위에서 아래로 놓인 BGRA 바이트(QImage의
    Format_ARGB32는 메모리에 B·G·R·A 차례, 행은 폭×4바이트라 채움 없음). pixmap이 없으면 ValueError — 셸의 기본 모양으로 끌지 않음."""
    pixmap = drag.pixmap()
    if pixmap.isNull():
        raise ValueError("Windows 셸 끌기에 넘길 끌리는 모양이 없음 — QDrag에 pixmap을 넣지 않음")
    image = pixmap.toImage().convertToFormat(QImage.Format_ARGB32)
    return windows_shell_drag.DragImage(image.width(), image.height(), image.constBits().asstring(image.sizeInBytes()))


def _drag_source(drag: QDrag) -> QWidget:
    """끌기의 출발 위젯 — 셸 끌기가 돌아온 뒤 놓음을 알릴 곳(_tell_qt_the_button_is_up). QWidget이 아니면 셸 끌기를 시작하기 전에
    TypeError(끈 뒤에야 알릴 곳이 없음을 알게 되지 않게)."""
    source = drag.source()
    if not isinstance(source, QWidget):
        raise TypeError(f"셸 끌기를 시작하지 않음 — 끌기의 출발(source)이 QWidget이 아니라 끈 뒤 Qt에 놓음을 알릴 수 없음: {source!r}")
    return source


def _tell_qt_the_button_is_up(source: QWidget) -> None:
    """셸 끌기가 돌아온 뒤 — 끌기의 출발 위젯(끌기 단추)이 든 창의 창 핸들에 왼쪽 단추 놓음을 지금 포인터 자리로 보냄(sendEvent).
    셸 끌기(OLE의 모달 루프)가 진짜 놓음을 가져가 Qt는 그 단추가 아직 눌린 줄 알고, 다음 누름까지 그 창의 마우스 움직임을 그 단추로
    보냄(다른 단추의 hover가 틀림 — 2026-12-18 Windows 러너 실측, 이 놓음으로 풀림). 놓음이 단추 안이면 Qt는 그 단추의 clicked도 냄
    (끌기 단추는 pressed만 씀). 그 창에 창 핸들이 없으면 건너뛰지 않고 예외."""
    top = source.window()
    handle = top.windowHandle()
    if handle is None:
        raise RuntimeError(f"끌기가 끝난 것을 Qt에 알릴 수 없음 — 출발 위젯이 든 창에 창 핸들이 없음(보인 적 없는 창?): {top!r}")
    where = QCursor.pos()
    local = QPointF(top.mapFromGlobal(where))
    QApplication.sendEvent(handle, QMouseEvent(QEvent.MouseButtonRelease, local, local, QPointF(where), Qt.LeftButton, Qt.NoButton,
                                               Qt.NoModifier))


def run_drag(drag: QDrag, platform: Optional[str] = None, shell_drag=None) -> int:
    """끌기 실행 — 놓일 때까지 돌아오지 않음. 결과(Qt.DropAction)는 참고용(채팅 앱에 놓여도 IgnoreAction일 수 있음).
    win32가 아니면 drag.exec_(Qt.CopyAction)(중첩 이벤트 루프) 그대로.
    win32면 QDrag는 실행하지 않고(그림 데이터·표지는 가지 않음 — 모듈 설명) 그 내용의 로컬 파일 하나(아니면 ValueError)를 QDrag의
    끌리는 모양(pixmap — 없으면 ValueError)과 함께 shell_drag(path, image) → (hr, effect)로 끎(기본 windows_shell_drag.drag_file —
    OLE의 모달 루프; 출발 위젯이 QWidget이 아니면 그 전에 TypeError — _drag_source). 끄는 동안 이 앱 창은 놓기를 받지 않음
    (own_drag_in_progress — 예외로 끝나도 풀림). 셸 끌기가 돌아오면(예외로 끝나도) 출발 위젯의 창에 놓음을 알림
    (_tell_qt_the_button_is_up — 알릴 수 없으면 예외; 셸 끌기에 들어가지 않았으면 알리지 않음).
    기록 한 줄(SHELL_DRAG_LOG) 뒤 놓음 + 복사 효과면 Qt.CopyAction, 아니면 Qt.IgnoreAction. 셸 끌기의 예외는 그대로 올림.
    실행하지 않은 QDrag는 Qt가 지우지 않으므로 어떻게 끝나든 deleteLater(쥔 그림이 끌기 단추에 쌓이지 않게 — 실행한 QDrag를 Qt가
    지우는 방식과 같음).
    platform·shell_drag는 시험이 넣는 자리(없으면 sys.platform·진짜 셸 끌기)."""
    platform = sys.platform if platform is None else platform
    if platform != "win32":
        return drag.exec_(Qt.CopyAction)
    shell_drag = windows_shell_drag.drag_file if shell_drag is None else shell_drag
    try:
        source = _drag_source(drag)
        path = _dragged_file(drag)
        look = _drag_look(drag)
        try:
            with screenshot_files.own_drag_in_progress():
                hr, effect = shell_drag(path, look)
        finally:
            _tell_qt_the_button_is_up(source)   # 셸 끌기가 예외로 끝나도 — 여기서도 실패하면 그 예외가 __context__로 함께 보임
    finally:
        drag.deleteLater()
    dropped = hr == windows_shell_drag.DRAGDROP_S_DROP
    print(SHELL_DRAG_LOG.format(result="놓음" if dropped else "취소", effect=effect), flush=True)
    return Qt.CopyAction if dropped and effect & windows_shell_drag.DROPEFFECT_COPY else Qt.IgnoreAction
