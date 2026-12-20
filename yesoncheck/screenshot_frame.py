# -*- coding: utf-8 -*-
"""스크린샷 틀 (ScreenshotFrame) — 화면마다 테두리 없는 투명 창 하나를 띄워 찍을 사각형을 고르게 한다.

틀은 플레이어를 모른다: 처음 자리·되돌릴 자리(default)를 받아 사각형을 옮기고·크기를 바꾸게 하고, 사용자가 고르면
신호만 낸다 — copyRequested·saveRequested·dragRequested(spec, rect)·cancelled(사유). 화면을 찍는 일과 틀을 닫는 일은 부른 쪽(플레이어
믹스인)의 몫. 계산(자르기·옮기기·크기·집기 판정)은 screenshot_rules — 여기는 창·이벤트·그리기만.

그리기·입력 (2026-12-17 — 틀 밖을 어둡게 하지 않음): 창은 전체가 투명(알파 0)이고 틀 안·손잡이 잡는 자리(sr.catch_rects)만 알파 1이라
마우스를 받음 — 알파 0인 픽셀의 클릭은 Mac·Windows 모두 밑의 창으로 감. 틀 테두리는 가장자리의 흰 줄 + 그 바로 안쪽의 어두운 줄(EDGE_DARK)의 두 겹,
손잡이는 어두운 사각형 위의 흰 사각형. 틀 밖을 끌어 새 영역을 만드는 동작은 없음 — 틀은 옮기기·손잡이·R로만 바뀜.
옮기기(2026-12-17): 옮긴 사각형의 가운데가 든 화면으로 틀이 넘어가고(sr.move_across — 두 화면에 걸치지 않음, 틀은 늘 한 화면 안), 크기 바꾸기는 그 화면 안.

틀의 상태 (2026-12-16 — 복사·저장·끌기 뒤에도 Esc까지 남음):
- 열림: 입력을 받음. 복사(Enter·S·ㄴ·복사 단추·더블클릭)·저장(Ctrl+S, Mac ⌘S·저장 단추)·끌기(끌기 단추를 누름)는 진행 중인 것을
  놓은 것으로 끝낸 뒤 바쁨이 되고 신호를 냄(_request — 셋이 한 길).
- 바쁨(is_busy — 찍는 동안): 입력(마우스·키·도구 줄)·포커스 신호(비움 판단)를 모두 무시, 화면 바뀜은 표지만(_screens_dirty). 부른 쪽이
  찍는 동안 hide_overlays()(숨김)·fade_overlays()(Mac 끌기 — 불투명도 0, 끌기의 출발 창이 살아 있게)로 틀을 안 보이게 하고, 끝나면
  show_again() — 바쁨을 풀고 화면이 바뀌었으면 취소("screens_changed"), 아니면 다시 보이고(앱이 활성일 때만 활성 — 다른 앱을 쓰는 중이면
  틀만 보이고 포커스를 뺏지 않음). 찍기가 실패하면 부른 쪽이 go_away("error").
- 비움(is_away·away_reason — 창을 숨기기만, 표시·되돌리기 이력·도구·자리 그대로): go_away(사유)가 진행 중인 것을 놓은 것으로 끝내고
  문구 창을 닫고 숨김(기록 `[스크린샷] 틀 비움 (<사유>)`). 사유 셋: "modal"(이 앱의 모달 창 — 오류 창·물음 창 — 이 떠 있는 동안)·
  "error"(찍기 실패 — 오류 창이 틀에 가리지 않게)·"permission"(Mac 화면 기록 권한 안내). 다른 앱이나 이 앱의 다른 창(플레이어 창)을 써도
  틀은 Esc까지 그대로 남음(2026-12-17 — 다른 앱으로 가면 그 앱의 창이 틀을 덮음: 아래 '창 높이'). 저절로 되살아나는 것은 "modal"뿐 — 포커스 신호가 올 때 모달이 없으면 _revive()(창만 다시 보임, 활성·
  포커스는 뺏지 않음). 그 밖의 비움은 activate()(S)로만. 비움에서 되살아날 때마다 기록 `[스크린샷] 틀 되살림`. 모달이 닫힐 때 마지막 포커스 신호가 모달이
  아직 있다고 보이면 0ms 뒤 한 번 더 봄(_recheck_modal). 틀을 누르면 그 창이 활성이 되어 Esc·Enter·⌘S가 틀로 옴 — 틀이 키를 받는 중이 아니었으면
  (포커스가 틀 밖으로 갔다 옴) 그 누름은 그림 도구면 깨우기만 하고 버림(첫 누름은 깨우기만 — 점·지움·편집 없음), 손잡이·옮기기 도구는 깨우며 바로 동작.
  비운 동안 찍기 요청은 무시, 화면 바뀜은 바로 취소.
- 취소(_finished — cancelled를 냈음, 틀마다 한 번): 그 뒤 입력 무시. 닫는 것은 부른 쪽.

지킬 것:
- 창(_FrameOverlay)은 최상위 창이지만 Qt 부모는 넘겨받은 parent(플레이어 창) — 창과 함께 지워진다(부모 없는 파이썬 소유 창이 끝날 때의
  세그폴트를 부른 적이 있음). close(immediate=True)는 sip.delete로 바로 지움(창을 닫는 길은 이벤트 루프가 다시 돌지 않을 수 있음).
  끌기(QDrag.exec_의 중첩 루프) 동안에는 shut만(지우지 않음) — 그 루프 안에서 낸 deleteLater는 그 루프가 실행해 끌기 단추·QDrag가 지워짐.
  창 안 그릇(Windows — 창 안 위젯과, 그때 플레이어 창의 자식인 도구 줄·잠깐 글)은 틀 창과 함께 숨지도 지워지지도 않음 — hide_overlays·
  go_away·shut이 따로 숨기고(_hide_host — 찍기 전의 hide_overlays는 그 자리를 바로 다시 그림, 설계 §7.11.6) close가 틀 창과 같은 길로 지움.
- 지역 좌표 → 전역 = 지역 + 그 창의 지금 자리(geometry()의 x, y — 2026-12-17부터; mapToGlobal에 기대지 않음). 창은 그 화면 geometry에
  놓지만, Mac에서 플레이어 창에 붙인 창은 창을 끌면 창 서버가 함께 옮겨 화면 자리와 달라짐 — 그래도 좌표는 창의 지금 자리라 보이는 틀 = 찍을
  사각형이고, 부른 쪽이 창 움직임이 멎은 뒤 settle()로 제자리에 되돌림(옛 F13 '자리가 다름' 경보는 지움).
- 창 안의 틀 자리(전역 틀 − 창의 지금 자리, 크기)가 그 창이 마지막으로 그린 자리(painted_frame — 창 전체를 그릴 때 적음)와 다르면 같은
  차례에 바로 다시 그림(동기 repaint, 설계 §7.10 — 바로잡음): 영상 그림 따라가기(follow_picture) 끝, 창이 저절로 옮겨지거나 크기가 바뀐
  다음 차례(_overlay_moved — 같은 차례의 플레이어 창 옮김 → 따라가기가 먼저 반영되게 QTimer.singleShot(0)), settle. Mac은 창 크기를 바꾸는
  동안 틀 창에 그리기를 주지 않고, 빠르게 위로 끈 붙인 창은 창 서버가 창만 화면 자리로 되돌린 뒤 아무것도 그리지 않음(진짜 끌기 실측 — 틀이
  100pt 아래에 남았음). 플레이어 창이 옮겨져(왼쪽 위가 바뀜) 붙인 창이 함께 옮겨지기만 하면 창 안 자리는 그대로라 다음 차례(update)이고
  도구 줄도 그대로 둠 — 그때 바로 그리거나 놓으면 창 서버가 옮기기 전의 창 자리로 그려·놓여 옮긴 만큼 밀림(실측; 검토 I-1). 플레이어 창은
  그대로인데 그림만 옮겨지면(높이에 맞춘 그림의 오른쪽 가장자리 끌기) 창 서버가 아무것도 옮기지 않으므로 바로 그림(검토 I-2). 도구 줄을
  놓은 틀 자리가 지금과 다르면 _overlay_moved·settle이 도구 줄만이라도 다시 놓음. 사용자가 틀을 끌 때 등 다른 바뀜은 다음 차례(update) 그대로.
- 창 높이 (설계 §7.7, 2026-12-17): 틀 창은 맨 위 표지(WindowStaysOnTopHint) 없이 — 떨어진 창의 높이는 Qt에 맡김(mac_window_layer 설명).
  Mac: 다른 앱으로 가면 Qt가 보통 높이(0)로 내려 그 앱이 덮고, 앱이 다시 앞에 오면 Tool 창의 뜨는 높이(3)로 되돌리고 앞으로 놓음(Qt cocoa의
  applicationActivationChanged:). 붙인 창은 늘 플레이어 창의 높이 — Qt가 활성 때 붙인 창도 3으로 올리므로 그 뒤에 오는
  applicationStateChanged(Active)에서 플레이어 창의 높이로 되돌림(_on_app_state → mac_window_layer.match_parent_level, 바로잡음 ③ —
  Qt의 처리가 먼저임은 진짜 활성화 프로브로 확인). 붙이면 AppKit이 자식 창의 높이를 플레이어 창(0)에 맞추고 떼도 되돌리지 않으므로(이 Mac 실측), 떼기
  (mac_window_layer.detach_child)가 Qt가 줄 높이(앱이 앞이면 3, 아니면 0)로 되돌리고 플레이어 창 바로 위에 놓음 — 붙인 채 숨겼다가
  붙이지 않은 채 다시 보이면(AppKit이 이미 뗌) restore_level로 같은 일(한 번이라도 붙였던 창만 — 창마다 _borrowed).
  Windows: Qt 부모(플레이어 창)가 소유한 창이라 늘 그 창 위, 다른 앱의 창은 덮음. Mac은 부른 쪽이 set_attached(True)면 틀이 든 화면의
  창 **하나만** 플레이어 창의 자식 창으로 붙임(영상 위의 틀 — 창을 끌 때 함께 움직임) — 그 창의 제 화면(screens — settle이 되돌리는 자리)이
  플레이어 창의 지금 화면(window_screen)일 때만(설계 §7.7 바로잡음 ①: 플레이어 창과 다른 디스플레이의 창을 붙였다 떼면 그 창은 그 뒤 화면에
  합성되지 않음 — 이 Mac 실측). 붙일 창은 set_attached마다(같은 값이어도) 다시 정해 바뀌었으면 옛 창을 떼고 새 창을 붙임(붙인 창이 바뀔 때마다
  기록 한 줄 `[스크린샷] 틀 창을 플레이어 창에 붙임 (화면 n)`·`… 플레이어 창에서 뗌 (화면 n)` — 설계 §7.10). 숨기면 AppKit이 떼므로 보일 때마다(show·되살림·
  show_again) 다시 붙이고, 숨은 창은 붙이지 않음(붙이면 AppKit이 보이게 함). 층 함수는 Mac의 진짜 화면(uses_mac_window_layer — cocoa)에서만
  부르고, 실패하면 그 틀에서 한 번 알린 뒤(report_from_handler — 틀은 닫지 않음) 다시 부르지 않음(그 뒤로는 붙이지도 높이를 되돌리지도 않음).
- 끌기는 누름~놓음 사이만: 마우스 추적이 꺼진 창(지우개가 아닌 도구)에서는 움직임 이벤트의 buttons()를 보지 않음(펜·타블렛은 버튼 상태 없이
  움직임이 올 수 있음). 지우개 도구는 추적을 켜고, 그때 왼쪽 단추 없는 움직임은 동그라미만 옮김(_hover — 끌기를 잇지 않음, Ruling 15).
- 키는 모두 받아 삼킴(메인 창으로 새지 않게), 자동 반복은 아무것도 안 함. 한글 자판은 key()가 0이거나 다른 값이고 text()가 ㄴ·ㄱ.
  Ctrl과 함께인 키는 Ctrl+Z(되돌리기)·Ctrl+S(저장)만 — 그 밖의 Ctrl·Alt·Meta 키는 아무것도 안 함.
- cancelled를 낸 뒤·바쁜 동안은 입력을 무시(닫는 것은 부른 쪽). cancelled는 틀마다 한 번.
- QGuiApplication 신호(screenAdded·screenRemoved·focusWindowChanged·applicationStateChanged)는 바운드 메서드로 잇고 shut(close가 먼저
  부름 — 끌기 중에 창이 닫히면 shut만)에서만 끊음(숨기기는 끊지 않음 — 바쁨·비움이 막음). 그 슬롯도 _handler_failed 가드.
  창 안 그릇을 만든 틀(Windows)은 위젯 수준 포커스 신호(QApplication.focusChanged → _on_focus_widget — 키 포커스가 플레이어 창 안의 다른
  위젯으로 가면 깨우기를 끔: 창 수준 신호에는 안 보이는 옮김, 설계 §7.11.5)도 이음(_ensure_host) — 같은 곳(shut → _disconnect)에서 끊음.
  플레이어의 force_focus(창이 다시 활성이 된 100ms 뒤 등에 포커스를 플레이어 창으로 가져감)는 holds_key_focus()가 참이면(열린 창 안 틀의
  것이 키 포커스를 가짐) 가져가지 않음 — '틀의 것'의 판단은 _is_mine 하나(위 신호와 함께 씀).
- PyQt5 가상 함수에서 예외를 내보내지 않음(qFatal) — 모든 처리기 가드가 ScreenshotFrame._handler_failed를 거침: 그 틀에서 처음이면
  error_window.report_from_handler("[스크린샷]", …) 뒤 cancelled("error")(틀이 오류 창을 가리지 않게), 그 뒤는 stderr 한 줄씩.
- 부모 창(플레이어)의 단축키(QShortcut·메뉴 단축키·니모닉)는 틀 창에서 돌지 않음 — 틀 창이 ShortcutOverride를 받아들여 그 키가
  보통 키 누름으로 틀에 옴(삼켜짐).
- 포커스가 다른 앱이나 이 앱의 다른 창으로 가도 틀은 그대로 있음(앱이 비활성이 돼도 WA_MacAlwaysShowToolWindow로 Mac이 숨기지 않음 — 다른 앱으로 가면 위 '창 높이'대로 그 앱이 틀을 덮음).
  모달 창이 떠 있을 때만 비우고("modal" — 틀이 모달을 가리지 않게), 모달이 없어지면 포커스를 뺏지 않고 되살림. 틀을 누르면 활성.
- 오른쪽 클릭은 놓을 때 처리(수정 문구 메뉴 — 아래) — 누를 때 숨기면 놓음이 밑의 영상으로 가서 Windows의 우클릭 메뉴가 뜰 수 있음.
- 창을 숨길 때는 불투명도 0 뒤 hide(_hide_overlay) + 그림자 없음 — 사라지는 애니메이션이 찍기에 섞이지 않게(진짜 화면에서 확인 전).
- 표시(그리기 도구로 틀 안에 그린 것)는 screenshot_markup.MarkLayer가 쥐고 그림 — 여기는 입력을 가르기만. 처음 도구는 옮기기(move)라
  표시를 쓰지 않으면 예전 틀 그대로. 그리기 도구면 틀 안 누름이 표시(손잡이는 크기 바꾸기 그대로, 틀 밖 누름은 아무 일도 안 함). 오른쪽 놓음(Task 14 — 되돌리기가 아님,
  틀을 닫지도 않음): 진행 중인 것(그리던 획·끄던 편집·지우개 끌기·틀 끌기)이 있으면 그것만 버림 → 아니면 틀 안이면 그 자리에 수정 문구
  메뉴(sm.PHRASES + 직접 입력…) → 고른 문구가 그 자리 옆에 글자 표시(종류 "text", sm.place_text, 색·굵기 = 메뉴를 띄운 때의 것) → 틀 밖이면
  아무 일도 없음. 메뉴는 인스턴스 속성 show_phrase_menu(menu, 전역 점)가, 직접 입력 창은 ask_phrase_text(전역 점) → 글|None이 띄움(시험이
  바꿔 끼움). 메뉴·입력 창으로 간 포커스는 모달이 있어도 "modal" 비움이 아님(그 창의 transientParent가 틀 창 — 창 안 그릇에서 띄운 것은 플레이어 창이라 그 객체로 가름: _on_focus_window), 틀이 닫히거나 안 보이게 되는 모든 길
  (취소·복사·저장·끌기·비움·hide_overlays·fade_overlays·close)은 떠 있는 메뉴·입력 창도 닫음. 표시는 전역 좌표로 남고(틀을 옮기거나 R을 눌러도) 그릴 때 틀로 자름.
  펜슬이 아닌 도구에서 틀 안을 누를 때: 고른 표시의 손잡이 → 크기 바꾸기 끌기, 표시의 선 → 고르고 옮기기 끌기, 그 밖 → 고른 것을 풀고
  예전 갈래(그리기·틀 옮기기). 펜슬 도구는 늘 그리기. 편집·지우개 끌기는 그리던 획과 같은 자리에서 버려짐(Esc·오른쪽 놓음·되돌리기·R·
  취소·도구/색/굵기 바뀜), 복사·저장·끌기·비움과 놓음을 놓친 누름은 마지막으로 받은 자리에서 끝냄(Ruling 11·16), 끝난 편집은 되돌리기 한 단계.
  표시를 고른 채 색 단추(set_color)를 누르면 그 표시의 색도 바뀜(Task 16 — 되돌리기 한 단계, 이미 눌린 색 단추를 다시 눌러도), 도형·펜슬을
  고른 채 굵기 단추(set_width)를 누르면 그 표시의 굵기도 바뀜(Task 17 — 같은 규칙; 고른 글자는 그대로 — 크기는 모서리 손잡이로만). 도구
  단추는 고른 표시를 바꾸지 않음.
- 도구 줄(screenshot_toolbar.MarkToolbar)은 위젯 하나 — 따로 된 창에서는 틀이 있는 화면의 틀 창의 자식, 창 안 그릇(Windows)에서는 플레이어
  창의 자식(창 안 위젯의 형제 — _bar_space, 설계 §7.11.3). 틀이 바뀔 때마다 틀 아래(자리가 없으면 위, 그래도 없으면 틀 안)로 다시 놓고,
  다른 화면으로 가거나 그릇이 바뀌면 그 부모로 옮김(_place_toolbar → reparent). 그림 크기 글은 그 오른쪽 끝의 라벨. 단추는 포커스를 가져가지
  않아 키는 늘 틀을 든 그릇(틀 창·창 안 위젯)으로 오고, 도구 줄 위의 마우스는 도구 줄이 삼킴. 도구 줄의 신호는 바운드 메서드(_bar_*)로 받아
  예외는 _handler_failed로.
  끌기 단추는 누르는 순간 request_drag(끌기는 단추가 눌린 채 시작해야 함 — 그 단추가 drag_source()). 잠깐 글(show_note — 복사됨·저장됨·
  끌기 안내)은 도구 줄 밖의 따로 된 라벨(도구 줄과 같은 부모의 자식)이라 뜨고 지는 동안 단추가 움직이지 않음(최종 리뷰 M-2) — 도구 줄을 놓을 때마다
  그 옆(sm.note_place)에 놓음. 저장 폴더(set_save_folder)는 틀이 기억해 도구 줄을 만들 때도 넘김.
"""

import sys
from typing import Callable, List, Optional, Sequence, Set, Tuple, Union

from PyQt5 import sip
from PyQt5.QtCore import QEvent, QObject, QPoint, QRect, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QColor, QGuiApplication, QPainter, QPen, QRegion
from PyQt5.QtWidgets import QApplication, QDialog, QInputDialog, QMenu, QToolButton, QWidget

from yesoncheck import error_window
from yesoncheck import mac_window_layer
from yesoncheck import ui_text
from yesoncheck import screenshot_marks as sm
from yesoncheck import screenshot_markup as markup
from yesoncheck import screenshot_rules as sr
from yesoncheck import screenshot_toolbar
from yesoncheck.screenshot_holder_input import HolderInput
from yesoncheck.screenshot_window_host import WindowHost

EDGE_DARK = QColor(0, 0, 0, 180)    # 흰 테두리 안쪽·손잡이 둘레의 어두운 줄 — 밝은 바탕에서도 틀이 보이게 (틀 밖을 어둡게 하지 않음)
INSIDE = QColor(0, 0, 0, 1)         # 틀 안·손잡이 자리 — 눈에 안 보이되 알파가 0이 아님: 알파 0인 픽셀의 마우스는 (Windows 층 창·Mac 모두) 밑의 창으로 감
HANDLE_SIZE = 8                     # 그리는 손잡이 한 변
HINT_GAP = 6                        # 틀과 도구 줄(안내 글이 든) 사이
LOG_PREFIX = "[스크린샷]"
COPY_KEYS = (Qt.Key_Return, Qt.Key_Enter, Qt.Key_S)
COPY_TEXTS = ("ㄴ",)
RESET_KEYS = (Qt.Key_R,)
RESET_TEXTS = ("ㄱ",)
PENCIL_KEYS = (Qt.Key_D,)
PENCIL_TEXTS = ("ㅇ",)
ERASER_KEYS = (Qt.Key_E,)
ERASER_TEXTS = ("ㄷ",)
DELETE_KEYS = (Qt.Key_Delete, Qt.Key_Backspace)
TOOL_KEYS = {Qt.Key_1 + i: tool for i, tool in enumerate(sm.TOOLS)}     # 1~7 — sm.KEY_TOOLS와 같은 차례
CUSTOM_PHRASE = "shotPhraseCustom"      # 문구 메뉴의 '직접 입력…' 항목 objectName
AWAY_REASONS = ("modal", "error", "permission")    # 비움의 사유 — 저절로 되살리는 것은 modal뿐
DRAG_BUTTON = "shotDrag"                # 도구 줄의 끌기 단추 objectName — 끌기의 출발 위젯
LAYER_FAILED_TEXT = ("스크린샷 틀을 플레이어 창에 붙이거나 떼지 못했습니다(Mac) — 틀은 그대로 쓸 수 있지만, 이 틀은 YesonCheck 창을 "
                     "끌 때 함께 움직이지 않거나, 영상 밖으로 옮긴 뒤에도 창을 따라 움직이거나 플레이어 창 뒤에 가려질 수 있습니다")


def uses_mac_window_layer(platform: Optional[str] = None, qpa: Optional[str] = None) -> bool:
    """틀 창의 높이·자식 창을 mac_window_layer로 다룰지 — macOS의 진짜 화면(cocoa)에서만 (offscreen 시험에는 NSWindow가 없음).
    인자를 주지 않으면 지금 값(sys.platform·QGuiApplication.platformName())."""
    platform = sys.platform if platform is None else platform
    if platform != "darwin":
        return False
    qpa = QGuiApplication.platformName() if qpa is None else qpa
    return qpa == "cocoa"


def window_screen(widget: QWidget):
    """위젯의 네이티브 창이 지금 있는 화면(QWindow.screen() — 창을 다른 디스플레이로 끌면 바뀜), 네이티브 창이 아직 없으면 None."""
    handle = widget.windowHandle()
    return None if handle is None else handle.screen()


def _modal_open() -> bool:
    """기본 modal_open — 이 앱에 모달 창(오류 창 등)이 떠 있는가."""
    return QApplication.activeModalWidget() is not None


def _hide_overlay(overlay: QWidget) -> None:
    """창을 바로 안 보이게 — 불투명도 0 뒤 숨김 (Mac Tool 창의 사라지는 애니메이션이 찍기에 섞이지 않게)."""
    overlay.setWindowOpacity(0.0)
    overlay.hide()


def _handle_points(rect: sr.Rect):
    """손잡이 여덟의 중심 (screenshot_rules.hit_test가 집는 자리와 같은 식)."""
    x, y, w, h = rect
    mx, my = x + w // 2, y + h // 2
    return ((x, y), (mx, y), (x + w, y), (x + w, my), (x + w, y + h), (mx, y + h), (x, y + h), (x, my))


class _FrameOverlay(HolderInput, QWidget):
    """한 화면을 덮는 창 — 이벤트를 틀에 넘기고 그리기를 틀에 맡길 뿐."""

    def __init__(self, frame: "ScreenshotFrame", index: int, parent: QWidget):
        super().__init__(parent, Qt.Tool | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)     # 맨 위 표지 없음 — 다른 앱으로 가면 그 앱이 덮음 (설계 §7.7)
        self._frame = frame
        self._index = index
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)      # 저절로 되살아날 때 show()가 키를 가져가지 않음 — 처음 띄우기(S)·activate()·눌림만 명시적으로 활성화
        self.setAttribute(Qt.WA_MacAlwaysShowToolWindow)    # 앱이 비활성이어도 Mac이 Tool 창을 숨기지 않음 — 다른 앱이 덮을 뿐(그때 Qt가 보통 높이로 내림), 그 앱을 옮기면 보임
        self.setFocusPolicy(Qt.StrongFocus)
        self.painted_frame: Optional[sr.Rect] = None    # 창 전체를 마지막으로 그릴 때 그린 틀의 창 안 자리 — 틀이 없는 화면의 창이면 None
        self.setGeometry(QRect(*frame.screens[index].geometry))

    def _global(self, event) -> Tuple[int, int]:
        place = self.geometry()     # 이 창의 지금 자리 — 붙인 창은 플레이어 창을 끌면 창 서버가 옮김 (화면 자리와 다를 수 있음)
        return (event.x() + place.x(), event.y() + place.y())

    def closeEvent(self, event):
        """창 관리자의 닫기(Alt+F4·앱 끝내기·로그아웃)는 받아들이고(기본 — 무시하면 끝내기·로그아웃이 이 창에서 막힘) 틀이 취소를 알림
        — 부른 쪽이 cancelled에서 틀을 닫음(immediate 아님 — 이 처리기가 스택에 있음)."""
        try:
            self._frame._window_closed()
        except BaseException:
            self._frame._handler_failed("틀의 창 닫기를 처리하다가 오류가 났습니다")

    def paintEvent(self, event):
        try:
            painter = QPainter(self)
            try:
                r = event.rect()
                place = self.geometry()
                gx, gy = place.x(), place.y()
                area = (r.x() + gx, r.y() + gy, r.width(), r.height())   # 다시 그릴 사각형(전역) — 닿는 표시만 그림
                drawn = self._frame._paint(self._index, painter, self.width(), self.height(), area)
                if r.contains(self.rect()):
                    self.painted_frame = drawn      # 일부만 그리면 적지 않음 — 그 밖에는 옛 틀이 남아 있을 수 있음
            finally:
                painter.end()
        except BaseException:
            self._frame._handler_failed("틀의 그리기를 처리하다가 오류가 났습니다")

    def moveEvent(self, event):
        self._moved()

    def resizeEvent(self, event):
        self._moved()

    def _moved(self) -> None:
        """창이 옮겨지거나 크기가 바뀜(settle·창 서버) — 다음 차례에 틀이 창 안 자리를 다시 봄(ScreenshotFrame._overlay_moved)."""
        try:
            QTimer.singleShot(0, self._frame._overlay_moved)
        except BaseException:
            self._frame._handler_failed("틀 창의 옮김을 처리하다가 오류가 났습니다")


class ScreenshotFrame(QObject):
    """찍을 사각형을 고르는 틀 — 화면마다 창 하나. 고르면 copyRequested·saveRequested·dragRequested(spec, rect)를 내고 바쁨이 됨
    (부른 쪽이 찍은 뒤 show_again — 틀은 Esc까지 남음), 그만두면 cancelled(사유).

    cancelled의 사유: "esc"(Esc 키)·"button"(request_cancel — 도구 줄의 취소)·"screens_changed"(화면이 생기거나 빠짐, R이 틀이 모르는
    화면을 줌)·"error"(처리기 실패 — 알림 뒤)·"window_closed"(창 관리자가 틀의 창을 닫음 — 닫기는 받아들이고 알림: 앱 끝내기·로그아웃을
    막지 않게). 다른 창으로 간 포커스는 취소도 비움도 아님(틀은 그대로 보임) — 이 앱의 모달 창이 뜰 때만 비움(go_away — 사유는 AWAY_REASONS, 모듈 설명의 '틀의 상태').

    style: 처음 도구·색·굵기 (sm.Style). 표시는 신호를 받은 쪽이 frame.marks로 읽음(진행 중이던 것은 그 전에 놓은 것으로 끝냄).

    show_phrase_menu(menu, 전역 점) — 문구 메뉴를 띄움(기본 menu.popup), ask_phrase_text(전역 점) → 글|None — 직접 입력 창(기본 QInputDialog),
    app_state() → Qt.ApplicationState(기본 QGuiApplication.applicationState — show_again이 활성화할지 가름), modal_open() → bool(기본: 이 앱에 모달
    창이 떠 있는가 — 포커스 신호가 올 때 있으면 비움("modal"), 없어지면 되살림). 모두 인스턴스 속성이라 시험이 바꿔 끼움."""

    copyRequested = pyqtSignal(object, object)
    saveRequested = pyqtSignal(object, object)
    dragRequested = pyqtSignal(object, object)
    cancelled = pyqtSignal(str)
    markStarted = pyqtSignal()          # 그리기 도구로 표시를 시작할 때마다
    styleChanged = pyqtSignal(object)   # sm.Style — 도구·색·굵기가 바뀔 때
    marksChanged = pyqtSignal(int)      # 끝난 표시의 수가 바뀔 때
    undoChanged = pyqtSignal(bool)      # 되돌릴 것이 있는지가 바뀔 때
    selectionChanged = pyqtSignal(object)   # 고른 표시의 번호(없으면 None)가 바뀔 때

    def __init__(self, screens: Sequence[sr.ScreenSpec], start: Tuple[sr.ScreenSpec, sr.Rect],
                 default: Callable[[], Tuple[sr.ScreenSpec, sr.Rect]], parent: QWidget,
                 style: sm.Style = sm.DEFAULT_STYLE):
        super().__init__(parent)
        self._layer = markup.MarkLayer(style)
        self._last_drawing_tool = style.tool if style.tool != "eraser" else sm.DEFAULT_STYLE.tool   # 지우개가 아닌 마지막 도구
        self.screens: Tuple[sr.ScreenSpec, ...] = tuple(screens)
        self._spec, self._rect = start
        self._default = default
        self._parent = parent
        self._overlays: List[_FrameOverlay] = []
        self._open = False
        self._connected = False
        self._finished = False      # cancelled를 냈음 — 그 뒤 입력 무시
        self._follow: Optional[dict] = None     # 영상 그림을 따라가는 닻 (follow_picture)
        self._busy = False          # 복사·저장·끌기를 청한 뒤 show_again·go_away까지 (찍는 동안) — 입력·포커스(비움 판단) 무시
        self._away: Optional[str] = None     # 비움의 사유 (비우지 않았으면 None)
        self._screens_dirty = False     # 바쁜 동안 화면이 바뀜 — 바쁨이 끝날 때 취소
        self._attach_wanted = False     # 플레이어 창에 붙일지 (부른 쪽이 set_attached로 정함 — Mac에서만 실제로 붙임)
        self._layer_failed = False      # 층 함수(mac_window_layer)가 실패했음 — 알렸고 그 뒤로 부르지 않음 (붙이지 않은 채 남음)
        self._attached: Optional[int] = None    # 지금 플레이어 창에 붙인 틀 창의 번호 (많아야 하나 — 숨기면 AppKit이 떼므로 None)
        self._borrowed = set()          # 한 번이라도 붙였던 틀 창의 번호 — AppKit이 그 창의 높이를 플레이어 창에 맞췄으므로 떨어진 채 보일 때 되돌림
        self._save_folder: Optional[str] = None     # 도구 줄의 저장 단추 툴팁에 보일 폴더 (도구 줄을 만들 때도 넘김)
        self._drag: Optional[dict] = None
        self._last: Optional[Tuple[int, int]] = None     # 마지막으로 받은 누름·움직임 자리 (놓음을 놓친 뒤의 누름)
        self._ring: Optional[Tuple[int, int]] = None     # 지우개 동그라미의 전역 자리 (지우개 도구 + 포인터가 틀 안일 때만)
        self._failed = False        # 처리기 실패를 이미 알렸음 (틀마다 한 번)
        self._awake = False         # 틀이 키를 받는 중 — activate()가 켜고, 포커스가 틀 밖(다른 창·앱 밖)으로 가면 꺼짐. 누름이 오는 때는 OS가 이미 창을 활성으로
                                    # 만든 뒤일 수 있어 isActiveWindow()로는 '깨우는 누름'을 못 가름
        self._toolbar: Optional[screenshot_toolbar.MarkToolbar] = None
        self._bar_at: Optional[Tuple[Union[int, str], sr.Rect]] = None     # 도구 줄을 마지막으로 놓을 때의 (그릇 이름 — _holder_key, 도구 줄 부모 기준 틀 자리 — 따로 된 창이면 그 틀 창, 창 안이면 플레이어 창: _bar_target)
        self._bar_room: Optional[Tuple[int, int]] = None       # 도구 줄을 마지막으로 놓을 때의 부모 크기 — 창 안이면 플레이어 창 안쪽 크기(바뀌면 check_holder가 다시 놓음)
        self._parent_at: Optional[Tuple[int, int]] = None      # 틀을 보일 때·지난 따라가기의 플레이어 창 왼쪽 위 — 창 서버가 붙인 창을 옮길지 가름
        self._seen_can_undo = self._layer.can_undo     # undoChanged·selectionChanged를 바뀔 때만 내려고
        self._seen_selected = self._layer.selected
        self._phrase_menu: Optional[QMenu] = None
        self._phrase_dialog: Optional[QDialog] = None
        self._asking_phrase = False     # 틀 자신의 직접 입력 창(모달)을 묻는 중 — 그동안 포커스 신호는 '모달' 비움을 일으키지 않음
        self._phrase_at: Optional[Tuple[Tuple[int, int], str, int]] = None     # 메뉴를 띄운 (전역 점, 색, 굵기)
        self._phrase_pending: Optional[Tuple[Tuple[int, int], str, int]] = None  # 직접 입력을 물을 (전역 점, 색, 굵기)
        self.show_phrase_menu: Callable[[QMenu, Tuple[int, int]], None] = self._popup_phrase_menu
        self.ask_phrase_text: Callable[[Tuple[int, int]], Optional[str]] = self._dialog_phrase_text
        self.app_state: Callable[[], int] = QGuiApplication.applicationState
        self.modal_open: Callable[[], bool] = _modal_open
        # 그릇 고르기 (Windows 창 안 틀 — 설계 §7.11): 부른 쪽이 show() 전에 재료 함수를 넣으면 규칙(sr.host_reason·next_in_window)으로 플레이어 창 안의
        # 위젯(WindowHost)과 따로 된 창 사이를 고르고 바꿈. 재료가 없으면(None — Mac·시험) 늘 따로 된 창: 예전 길 그대로.
        self.host_materials: Optional[Callable[[], sr.HostMaterials]] = None
        self.host_mode: str = "auto"        # sr.host_reason의 mode — "overlay"는 탈출구(늘 따로 된 창)
        self._in_window = False             # 지금 그릇이 플레이어 창 안의 위젯인가
        self._holder_chosen = False         # 그릇을 한 번이라도 골랐는가 (처음 고르기는 규칙의 '지금'이 없음 — 기록도 한 줄)
        self._host: Optional[WindowHost] = None     # 창 안 그릇 — 처음 창 안으로 갈 때 만듦 (탈출구·재료 없음이면 끝까지 None)
        self._focus_connected = False       # QApplication.focusChanged를 이었는가 — 창 안 그릇을 처음 만들 때만 잇고(_ensure_host) _disconnect가 끊음

    # 읽기 속성 ------------------------------------------------------------
    @property
    def spec(self) -> sr.ScreenSpec:
        return self._spec

    @property
    def rect(self) -> sr.Rect:
        return self._rect

    @property
    def overlays(self) -> List[QWidget]:
        return list(self._overlays)

    @property
    def is_open(self) -> bool:
        return self._open

    @property
    def in_window(self) -> bool:
        """지금 틀을 플레이어 창 안의 위젯(window_host)에 그리는가 — 아니면 따로 된 창(overlays)."""
        return self._in_window

    @property
    def window_host(self) -> Optional[WindowHost]:
        """창 안 그릇 위젯 (한 번도 창 안으로 간 적이 없으면 None) — 따로 된 창으로 바꾼 뒤에도 숨긴 채 남음. 닫은 뒤(close)는 None."""
        return self._host

    @property
    def attached(self) -> bool:
        """붙이려는 상태(_attach_wanted — 부른 쪽의 set_attached 값)인가 — Mac(cocoa)에서 set_attached(True)였고 층 함수가 실패하지 않았을
        때만. 실제로 붙어 있는 창이 아님: 틀의 화면이 플레이어 창의 화면이 아니거나 숨은 동안에는 붙인 창이 없어도 True — 실제로 붙인 창은
        attached_overlay."""
        return self._attach_wanted and not self._layer_failed and uses_mac_window_layer()

    @property
    def attached_overlay(self) -> Optional[QWidget]:
        """지금 플레이어 창의 자식 창으로 붙인 틀 창(많아야 하나 — 틀이 든 화면의 창, 그 화면이 플레이어 창의 화면일 때만), 없으면 None."""
        if self._attached is None or self._layer_failed:
            return None
        return self._overlays[self._attached]

    @property
    def is_busy(self) -> bool:
        """복사·저장·끌기를 청한 뒤 show_again·go_away까지 (찍는 동안 — 입력 무시)."""
        return self._busy

    @property
    def is_away(self) -> bool:
        """비움 — 창을 숨긴 채 표시·도구·자리를 그대로 둠 (되살리기는 activate, 또는 "modal"이면 모달이 없어질 때 저절로)."""
        return self._away is not None

    @property
    def away_reason(self) -> Optional[str]:
        """비움의 사유 (AWAY_REASONS — 비우지 않았으면 None)."""
        return self._away

    @property
    def style(self) -> sm.Style:
        return self._layer.style

    @property
    def eraser_ring(self) -> Optional[Tuple[int, int]]:
        """지우개 동그라미의 전역 자리 (없으면 None) — 화면의 틀에만 그림."""
        return self._ring

    @property
    def remembered_style(self) -> sm.Style:
        """다음 틀에 넘길 도구·색·굵기 — 지금 색·굵기 + (도구가 지우개면 이 틀에서 지우개 직전에 쓴 도구, 아니면 지금 도구)."""
        style = self._layer.style
        if style.tool == "eraser":
            return style._replace(tool=self._last_drawing_tool)
        return style

    @property
    def selected_mark(self) -> Optional[int]:
        """고른 표시의 번호 (없으면 None)."""
        return self._layer.selected

    @property
    def phrase_menu(self) -> Optional[QMenu]:
        """떠 있는 문구 메뉴 (없으면 None)."""
        return self._phrase_menu

    @property
    def marks(self) -> Tuple[sm.Mark, ...]:
        """끝난 표시 (그리는 중인 획은 들지 않음)."""
        return tuple(self._layer.marks)

    def hint_text(self) -> str:
        """도구 줄 오른쪽 끝의 글 — 찍을 그림의 픽셀 크기(그 화면의 배율로). 키 안내는 도구 줄의 단추·툴팁이 대신."""
        return sr.size_text(sr.pixel_size(self._rect, self._spec.dpr))

    # 열고 닫기 ------------------------------------------------------------
    def show(self) -> None:
        self._parent_at = self._parent_spot()
        for index in range(len(self.screens)):
            overlay = _FrameOverlay(self, index, self._parent)
            overlay.setMouseTracking(self._layer.style.tool == "eraser")   # 누르지 않은 움직임은 지우개 동그라미에만 필요
            self._overlays.append(overlay)
        self._choose_holder()       # 틀 창을 보이기 전에 — 창 안에서 열리면 틀 창은 처음부터 틀을 그리지 않음 (설계 §7.11.1)
        for overlay in self._overlays:
            overlay.show()
        self._apply_attachment()
        self._make_toolbar()
        self.activate()
        app = QGuiApplication.instance()
        app.screenAdded.connect(self._on_screens_changed)
        app.screenRemoved.connect(self._on_screens_changed)
        app.focusWindowChanged.connect(self._on_focus_window)
        app.applicationStateChanged.connect(self._on_app_state)
        self._connected = True
        self._open = True

    def activate(self) -> None:
        """틀이 있는 화면의 창을 앞으로·활성·포커스 (show와, 틀이 열린 채 S를 또 누를 때). 비움이면 먼저 되살림(창을 다시 보임 — 기록
        한 줄). 취소된 틀·바쁜 틀(찍는 중 — 창이 숨어 있음)·닫은 틀은 아무것도 안 함."""
        if self._finished or self._busy or not self._overlays:
            return
        if self._away is not None:
            self._revive()
        active = self._holder()
        if active is None or sip.isdeleted(active):
            return
        self._awake = True
        if self._in_window:         # 창 안 그릇은 창이 아님 — 플레이어 창을 활성으로, 그 안에서 맨 위·포커스
            if not self._parent.isActiveWindow():
                self._parent.activateWindow()
            self._raise_stack()
            active.setFocus()
            self._awake = True      # 다시 — 창을 활성으로 만드는 그 자리에서 포커스가 플레이어의 다른 칸을 먼저 거치면 _on_focus_widget이 껐음 (플랫폼이 활성화를 큐에 넣는지에 기대지 않음)
            return
        active.raise_()
        active.activateWindow()
        active.setFocus()

    def holds_key_focus(self) -> bool:
        """열려 있는(끝나지 않은) 창 안 틀의 것이 지금 키 포커스를 가졌는가 — 플레이어의 force_focus가 물음: 참이면 포커스를 플레이어 창으로
        가져가지 않음(가져가면 틀의 키가 플레이어로 가고 깨우기가 꺼짐 — 설계 §7.11.5). 따로 된 창에 그리는 틀은 늘 거짓(그쪽은 force_focus의
        '이 앱의 다른 창이 활성' 검사가 지킴)."""
        if not self._open or self._finished or not self._in_window:
            return False
        focus = QApplication.focusWidget()
        return focus is not None and self._is_mine(focus)

    def _revive(self) -> None:
        """비움을 풀고 창을 다시 보임(기록 한 줄) — 활성·포커스는 뺏지 않음 (모달이 없어진 뒤 저절로 돌아올 때, 그리고 activate가 씀)."""
        self._away = None       # 창을 보이기 전에 — 보이는 동안 오는 포커스 신호가 비움 중으로 읽히지 않게
        self._show_overlays()
        print(f"{LOG_PREFIX} 틀 되살림", flush=True)

    def hide_overlays(self) -> None:
        """찍는 동안(바쁨) 창을 숨기기만 — 앱 신호는 끊지 않음(바쁜 동안 포커스 신호는 비움 판단에 쓰지 않음, 화면 바뀜은 show_again이 취소).
        창 안 위젯이 보이면 도구 줄·잠깐 글과 함께 숨기고 그 자리를 플레이어 창이 바로 다시 그림(_hide_host(repaint=True) — 설계 §7.11.6:
        포커스를 플레이어 창으로 → 숨김 → 옛 자리 다시 그리기; 부른 쪽은 이 뒤 CAPTURE_DELAY_MS를 기다려 화면을 찍음 — 다음 그림을
        기다리면 틀이 찍힌 그림에 남을 수 있음). 끌기의 출발 위젯(도구 줄의 끌기 단추)은 숨을 뿐 살아 있음. 다시 보이기는 show_again."""
        self._close_phrase_ui()
        self._ring = None
        self._attached = None       # 숨기면 AppKit이 자식 창에서 뗌
        for overlay in self._overlays:
            if not sip.isdeleted(overlay):
                _hide_overlay(overlay)
        self._hide_host(repaint=True)

    def fade_overlays(self) -> None:
        """찍는 동안(바쁨 — Mac 끌기) 창을 숨기지 않고 불투명도 0만 — 끌기의 출발 위젯(도구 줄의 끌기 단추)이 든 창이 살아 있게."""
        self._close_phrase_ui()
        self._ring = None
        for overlay in self._overlays:
            if not sip.isdeleted(overlay):
                overlay.setWindowOpacity(0.0)

    def show_again(self) -> None:
        """찍기 뒤(복사·저장·끌기) — 바쁨을 풂 → 바쁜 동안 화면이 바뀌었으면 취소("screens_changed"), 창을 다시 보이고(불투명도 1) 도구 줄을 다시
        놓고 끌기 단추를 놓고, 앱이 활성일 때만 활성(찍는 사이·끄는 사이 다른 앱으로 간 경우 — 틀만 보이고 포커스는 뺏지 않음). 바쁘지 않으면(취소·비움 뒤 포함)·닫은 틀이면 아무것도 안 함."""
        if self._finished or not self._open or not self._busy:
            return
        if self._end_busy():
            return
        self._show_overlays()
        bar = self._toolbar
        if bar is not None and not sip.isdeleted(bar):
            bar.release_drag_button()
        if self.app_state() == Qt.ApplicationActive:
            self.activate()

    def go_away(self, reason: str) -> None:
        """비움 — 진행 중인 것(그리던 획·끄던 편집·지우개 끌기·틀 끌기)을 마지막으로 받은 자리에서 놓은 것으로 끝내고, 떠 있는 문구
        메뉴·입력 창을 닫고, 창을 숨기고, 바쁨을 풂. 표시·되돌리기 이력·도구·자리는 그대로 (되살리기는 activate). 기록 한 줄.
        사유는 AWAY_REASONS(아니면 ValueError — 아무것도 바꾸지 않음). 바쁜 동안 화면이 바뀌었으면 비우지 않고 취소("screens_changed").
        취소된 틀·닫은 틀·같은 사유로 이미 비운 틀은 아무것도 안 함."""
        if reason not in AWAY_REASONS:
            raise ValueError(f"모르는 비움 사유: {reason!r} (가능: {', '.join(AWAY_REASONS)})")
        if self._finished or not self._open or self._away == reason:
            return
        if self._end_busy():
            return
        self._finish_missed_release()
        self._close_phrase_ui()
        self._drag = None
        self._away = reason         # 숨기기 전에 — 숨기는 동안 오는 포커스 신호가 비움을 다시 부르지 않게
        self._ring = None
        self._attached = None       # 숨기면 AppKit이 자식 창에서 뗌
        for overlay in self._overlays:
            if not sip.isdeleted(overlay):
                _hide_overlay(overlay)
        self._hide_host()
        print(f"{LOG_PREFIX} 틀 비움 ({reason})", flush=True)

    def _end_busy(self) -> bool:
        """바쁨을 풂 — 바쁜 동안 화면이 바뀌었으면 취소("screens_changed")하고 True (틀 자리를 믿을 수 없음)."""
        self._busy = False
        if self._screens_dirty:
            self._cancel("screens_changed")
            return True
        return False

    def _show_overlays(self) -> None:
        """숨긴·흐리게 한 창을 다시 보임 (불투명도 1) → 붙임을 다시(숨기면 AppKit이 뗌) → 도구 줄은 다시 놓음 (그사이 글·폭이 바뀌었을 수 있음)."""
        for overlay in self._overlays:
            if not sip.isdeleted(overlay):
                overlay.setWindowOpacity(1.0)
                overlay.show()
        self._apply_attachment()
        materials = self._choose_holder()       # 숨은 동안 재료(영상·창)가 바뀌었을 수 있음 — 비움·바쁨에는 고르지 않으므로 여기서 다시
        host = self._live_host()
        if self._in_window and host is not None:
            host.show()
            self._fit_host(materials)       # 숨은 동안 따라간 틀 — 숨은 위젯은 맞추지 않으므로 보인 뒤에
            bar = self._toolbar
            if bar is not None and not sip.isdeleted(bar):
                bar.set_shown(True)     # 도구 줄은 플레이어 창의 자식 — 틀 창을 보여도 함께 보이지 않음
            self._raise_stack()
        self._place_toolbar()

    # 그릇 고르기 (설계 §7.11 — Windows 창 안 틀; 규칙은 screenshot_rules, 위젯은 screenshot_window_host) ----------
    def check_holder(self) -> None:
        """규칙으로 그릇을 다시 고르고(_choose_holder), 창 안이면 ① 창 안 위젯을 지금 틀에 맞추고(_fit_host — 바뀌었으면 도구 줄도 다시 놓음)
        ② 창 안 위젯·도구 줄·잠깐 글이 플레이어 창의 자식들 맨 위에 그 차례로 있는지 보고 아니면 다시 올림(다른 코드가 나중에 올린 자식 — 영상
        위 컨트롤 등 — 이 틀을 덮지 않게). ①의 까닭(설계 §7.11.4 — 그리기와 입력이 늘 같은 변환): 창 안 위젯은 플레이어 창의 자식이라 창과
        함께 옮겨지는데 따라가지 않는 틀(영상이 없을 때 등)은 화면의 제자리 — 맞추지 않으면 그린 틀이 찍을 자리에서 창이 옮겨진 만큼 벗어남;
        최소화된 동안 되살아나 맞추기를 건너뛴 위젯도 여기서 맞춤. 고르기가 먼저: 틀이 창 안쪽을 벗어났으면 맞추기(안 만나면 ValueError)에
        닿기 전에 따로 된 창으로 바뀜. 맞추기가 바뀐 것이 없어도 플레이어 창 안쪽 크기가 도구 줄을 놓을 때와 달라졌으면(_bar_room_changed —
        따라가기 없이 창 크기만 바뀜) 도구 줄을 다시 놓음: 창 안에서는 그 크기 안으로 밀어 놓으므로(설계 §7.11.3) 그대로 두면 창 가장자리에
        걸려 잘림. 고르지 않은 틀(끝남·바쁨·비움·최소화 — 창 안 규칙을 지키는지 모름)은 맞추지도 다시 놓지도 않음.
        부른 쪽: 플레이어의 따라가기 확인(틱마다·창 이벤트) — 바뀐 것이 없으면 보기만 함(도구 줄을 다시 놓지도 다시 그리게 하지도 않음).
        재료는 한 번만 읽음(고르기가 읽은 것을 맞추기에 넘김). 예외는 그대로 올림."""
        materials = self._choose_holder()
        host = self._live_host()
        if not self._in_window or host is None:
            return
        chose = materials is not None and not materials.minimized
        if chose and (self._fit_host(materials) or self._bar_room_changed()):
            self._place_toolbar()
        if not host.stack_ok(self._host_widgets()):
            self._raise_stack()

    def _bar_room_changed(self) -> bool:
        """(창 안) 도구 줄을 놓을 부모 크기(_bar_space — 플레이어 창 안쪽 크기)가 마지막으로 놓을 때(_bar_room)와 다른가 — 도구 줄이 없으면
        False. 틱마다 불려도 되는 싼 비교(자리 계산·옮기기는 하지 않음). 따로 된 창에서는 쓰지 않음(그 크기는 화면 크기라 바뀌지 않음)."""
        bar = self._toolbar
        if bar is None or sip.isdeleted(bar):
            return False
        return self._bar_room != self._bar_space()[2]

    def _live_host(self) -> Optional[WindowHost]:
        """창 안 그릇 위젯 — 만든 적이 없거나 C++ 객체가 이미 지워졌으면(플레이어 창의 자식 — 창과 함께 지워짐) None."""
        host = self._host
        return None if host is None or sip.isdeleted(host) else host

    def _choose_holder(self) -> Optional[sr.HostMaterials]:
        """규칙(sr.host_reason → sr.next_in_window)으로 그릇을 고르고, 처음이거나 바뀌면 바꿈(_switch_holder). 재료가 없으면(host_materials
        None) 늘 따로 된 창 — 아무것도 안 함. 끝난·바쁜·비운 틀과 닫힌 틀(한 번 고른 뒤 열려 있지 않음), 플레이어 창이 최소화된 동안도 고르지
        않음(숨은 틀·최소화된 창의 재료로 그릇을 바꾸지 않음 — 다시 보일 때 _show_overlays가, 최소화가 풀리면 다음 확인이 고름).
        '누르는 중'은 틀 끌기·손잡이(_drag)만: 펜 획·지우개·표시 편집은 틀을 옮기지 않음. 따로 된 창으로 바뀐 뒤 비운 채 남은 창 안 위젯은
        누름이 끝났으면 여기서 숨김(_retire_host).
        읽은 재료를 돌려줌(한 결정에 한 번만 읽게 — 부른 쪽이 _fit_host에 넘김): 읽지 않고 돌아갔으면 None, 최소화면 그 재료(규칙은 보지 않음).
        None이거나 최소화면 지금 그릇이 규칙에 맞는지 모름(창 안이어도 틀이 창 안쪽에 있다는 보장 없음)."""
        if self.host_materials is None or self._finished or self._busy or self._away is not None:
            return None
        if self._holder_chosen and not self._open:
            return None
        materials = self.host_materials()
        if materials.minimized:
            return materials
        reason = sr.host_reason(self._rect, self._spec, self.following, materials, self.host_mode)
        want = sr.next_in_window(self._in_window if self._holder_chosen else None, reason, pressing=self._drag is not None)
        if not self._holder_chosen or want != self._in_window:
            self._switch_holder(want, reason)
        host = self._live_host()
        if not self._in_window and host is not None and host.isVisible() and not host.pressed:
            self._retire_host()
        return materials

    def _switch_holder(self, to_window: bool, reason: Optional[str]) -> None:
        """그릇을 바꿈(처음 고르기 포함) — 새 그릇을 먼저 보이고·그리게 한 뒤 옛 그릇을 비움(설계 §7.11.4 — 틀이 한 순간도 사라지지 않게).
        창 안으로: 창 안 위젯을 맞추고 보임 → 도구 줄을 플레이어 창으로(_place_toolbar) → 맨 위로 → 창 안 위젯을 그리게 한(update) 뒤에야
        옛 틀 창을 다음 그림에서 지움(update — 같은 차례에 바로(repaint) 지우면 창 안 위젯이 그리기 전 한 프레임 틀이 사라짐: 한 프레임 둘이
        겹쳐 보이는 쪽이 덜 눈에 띔). 틀을 그려 둔 다른 화면의 창(다른 모니터에서 R로 돌아옴)은 _frame_changed가 같은 방식으로 지움.
        따로 된 창으로: 도구 줄을 그 창으로 먼저 놓고(한 그림에 함께) 그 창이 보이면 바로 그림(동기 repaint — 아직 안 보이면, show 중의 처음
        고르기, 아무것도) → 창 안 위젯은 누르는 중이면 비우기만(empty — 그 누름의 움직임·놓음을 끝까지 받음), 아니면 숨김.
        기록 한 줄(바뀔 때만 — 처음 고르기도: 어느 그릇에서 열렸는지, 탈출구도 한 번). 키 포커스는 옛 그릇(이나 그 자식)에 있었을 때만 새
        그릇으로 옮김(activate) — 창 안으로 올 때 옛 그릇은 틀의 어느 틀 창이든(R로 다른 화면에서 오면 틀의 화면이 이미 바뀌어 지금 화면의 창이
        옛 그릇이 아님). 처음 고르기는 show가 활성화하고, 창 안 위젯이 눌린 동안은 놓은 뒤(_retire_host)로 미룸: 마우스를 잡은
        창이 있는 동안 다른 창을 활성으로 만들지 않게."""
        first = not self._holder_chosen
        old = self._holder()
        focus = QApplication.focusWidget()
        host = self._ensure_host() if to_window else self._live_host()
        if to_window:
            host.fit(self._rect)    # 상태를 적기 전에 — 맞추기가 실패하면(예외는 그대로) 틀은 옛 그릇 그대로, 기록 줄도 없음
        self._in_window, self._holder_chosen = to_window, True
        refocused = False
        if to_window:
            host.show()
            self._place_toolbar()
            self._raise_stack()
            host.update()
            if old is not None and not sip.isdeleted(old):
                old.update()
        else:
            self._place_toolbar()
            overlay = self._shown(self._screen_index(self._spec))
            if overlay is not None:
                overlay.repaint()
            if host is not None:
                if host.pressed:
                    host.empty()
                else:
                    refocused = self._retire_host()
        n = self._screen_index(self._spec) + 1
        if to_window:
            print(f"{LOG_PREFIX} 틀을 플레이어 창 안에 그림 (화면 {n})", flush=True)
        else:
            print(f"{LOG_PREFIX} 틀을 따로 된 창에 그림 (화면 {n} — {reason})", flush=True)
        if first or refocused or focus is None or old is None or sip.isdeleted(old):
            return
        olds = [old]
        if to_window:       # 옛 그릇은 틀 창 — 다른 화면에서 R로 오면 old는 이미 처음 자리 화면의 창이고 포커스는 떠나온 화면의 창에 있음
            olds = [overlay for overlay in self._overlays if not sip.isdeleted(overlay)]
        if any(focus is w or w.isAncestorOf(focus) for w in olds) and not (host is not None and host.pressed):
            self.activate()

    def _ensure_host(self) -> WindowHost:
        """창 안 그릇 위젯 — 없으면 플레이어 창의 자식으로 만듦(숨긴 채; 마우스 추적은 틀 창처럼 지우개 도구일 때만). 처음 만들 때 위젯 수준
        포커스 신호(QApplication.focusChanged → _on_focus_widget)를 이음 — 창 안 그릇이 없는 틀(Mac·탈출구)은 잇지 않음(설계 §7.11.5)."""
        host = self._live_host()
        if host is None:
            host = self._host = WindowHost(self, self._parent)
            host.setMouseTracking(self._layer.style.tool == "eraser")
            if not self._focus_connected:
                QApplication.instance().focusChanged.connect(self._on_focus_widget)
                self._focus_connected = True
        return host

    def _retire_host(self) -> bool:
        """창 안 그릇 위젯을 숨김(따로 된 창으로 바뀐 뒤 — 누르는 중이었으면 놓은 뒤). 키 포커스가 그 위젯에 있었으면 숨긴 뒤 지금 그릇으로
        옮기고(activate) True. 숨기기는 hide_with로만(그냥 hide하면 포커스가 숨은 위젯에 남음)."""
        host = self._live_host()
        if host is None:
            return False
        had_focus = QApplication.focusWidget() is host
        host.hide_with([], repaint=False)
        if had_focus:
            self.activate()
        return had_focus

    def _fit_host(self, materials: Optional[sr.HostMaterials] = None) -> bool:
        """창 안 그릇 위젯의 자리·마스크를 지금 틀에 맞춤 — 바뀌었으면 True(그 안에서 다시 그리게 함). 창 안이고 그 위젯이 보이고 플레이어
        창이 최소화되지 않았을 때만 맞춤(아니면 False): 고르기를 건너뛴 때(최소화·비움)는 틀이 창 안쪽과 안 만날 수 있음 — 앞조건이지 오류를
        삼키는 것이 아님(그 밖의 잘못 부름은 WindowHost.fit의 ValueError 그대로). materials는 같은 결정에서 _choose_holder가 읽은 재료 —
        None이면(고르지 않고 돌아감) 여기서 읽음."""
        host = self._live_host()
        if not self._in_window or host is None or not host.isVisible():
            return False
        if materials is None:
            materials = self.host_materials()
        if materials.minimized:
            return False
        return host.fit(self._rect)

    def _host_widgets(self) -> List[QWidget]:
        """창 안 위젯과 함께 다룰 플레이어 창의 자식(쌓는 차례·숨기기) — 도구 줄의 부모가 플레이어 창이면 [도구 줄, 잠깐 글], 아니면 []."""
        bar = self._toolbar
        if bar is None or sip.isdeleted(bar) or bar.parent() is not self._parent:
            return []
        return [bar, bar.note_label]

    def _raise_stack(self) -> None:
        """창 안 위젯 → 도구 줄 → 잠깐 글을 그 차례로 플레이어 창의 자식들 맨 위에."""
        host = self._live_host()
        if host is not None:
            host.raise_stack(self._host_widgets())

    def _hide_host(self, repaint: bool = False) -> None:
        """창 안 위젯이 보이면 도구 줄·잠깐 글(플레이어 창의 자식일 때)과 함께 숨김 — 틀 창을 숨겨도 플레이어 창의 자식은 함께 숨지 않음.
        repaint면 그 자리를 플레이어 창이 같은 차례에 다시 그림(찍기 전 — hide_overlays), 아니면 다음 그림에서(비움·닫기)."""
        host = self._live_host()
        if host is not None and host.isVisible():
            host.hide_with(self._host_widgets(), repaint=repaint)

    # 플레이어 창에 붙이기 (설계 §7.7 — Mac만, 층 함수는 mac_window_layer; 붙이는 창은 많아야 하나 — 바로잡음 ①) ----------
    def _shown(self, index: Optional[int]) -> Optional[_FrameOverlay]:
        """그 번호의 틀 창이 살아 있고 보이면 그 창, 아니면 None."""
        if index is None:
            return None
        overlay = self._overlays[index]
        return overlay if not sip.isdeleted(overlay) and overlay.isVisible() else None

    def _layer_call(self, what: str, fn: Callable, *widgets) -> bool:
        """층 함수 하나 — 실패하면 그 틀에서 처음 한 번 트레이스백 + 오류 창(report_from_handler — 틀은 닫지 않음) 뒤 그 틀에서는 다시
        부르지 않음(매 틱 되풀이하지 않게). 성공이면 True."""
        if self._layer_failed:
            return False
        try:
            fn(*widgets)
            return True
        except Exception:
            self._layer_failed = True
            error_window.report_from_handler(LOG_PREFIX, f"{LAYER_FAILED_TEXT} ({what})")
            return False

    def _attach_target(self) -> Optional[int]:
        """붙일 틀 창의 번호 — 붙이려는 중이고, 틀이 든 화면의 창이 보이고, 그 창의 제 화면(screens[번호] — settle이 창을 되돌리는 자리)이
        플레이어 창의 지금 화면(window_screen — 플레이어 창을 다른 디스플레이로 끌면 바뀜; 이름·geometry로 견줌)일 때만. 틀 창의 지금
        화면(QWindow.screen())은 보지 않음 — 두 디스플레이에 걸친 플레이어 창이 붙인 틀 창을 끌고 가면 잠깐 다른 디스플레이가 됨. 다른 화면의
        틀 창은 붙이지 않음: 플레이어 창과 다른 디스플레이의 창을 붙였다 떼면 그 창은 그 뒤 화면에 합성되지 않음(이 Mac 실측 — 설계 §7.7
        바로잡음 ①). 플레이어 창의 화면을 모르면(네이티브 창이 아직 없음) 붙이지 않음. 없으면 None."""
        if not self._attach_wanted or not self._overlays:
            return None
        index = self._screen_index(self._spec)
        if self._shown(index) is None:
            return None
        player, home = window_screen(self._parent), self.screens[index]
        if player is None or (player.name(), player.geometry().getRect()) != (home.name, tuple(home.geometry)):
            return None
        return index

    def _apply_attachment(self) -> None:
        """창을 (다시) 보인 뒤 — 붙일 창(_attach_target)을 붙이고, 아직 붙어 있는 다른 창(흐리게만 해 AppKit이 떼지 않은 창)은 떼고,
        한 번이라도 붙였던 다른 보이는 창은 높이를 되돌림(숨기면 AppKit이 떼지만 붙일 때 맞춘 플레이어 창의 높이가 남고 Qt가 다시 보여도
        그대로 — mac_window_layer.restore_level). Mac(cocoa)만; 숨은 창은 건드리지 않음(숨은 창을 붙이면 AppKit이 그 창을 보이게 함 —
        mac_window_layer 설명). 붙인 창이 바뀌면 기록 한 줄(_log_attachment — 그대로 다시 붙이면 줄 없음)."""
        if not uses_mac_window_layer():
            return
        target, still = self._attach_target(), self._attached
        self._attached = None
        for index in range(len(self._overlays)):
            overlay = self._shown(index)
            if overlay is None:
                continue
            if index == target:
                ok = self._layer_call("플레이어 창에 붙이기", mac_window_layer.attach_child, self._parent, overlay)
                if ok:
                    self._attached = index
                    self._borrowed.add(index)
                    if still != index:
                        self._log_attachment(True, index)
            elif index == still:
                ok = self._layer_call("플레이어 창에서 떼기", mac_window_layer.detach_child, self._parent, overlay)
                if ok:
                    self._log_attachment(False, index)
            elif index in self._borrowed:
                ok = self._layer_call("떨어진 틀 창의 높이 되돌리기", mac_window_layer.restore_level, self._parent, overlay)
            else:
                continue
            if not ok:
                return

    def set_attached(self, value: bool) -> None:
        """플레이어 창에 붙일지(부른 쪽이 정함 — 영상 위의 틀은 붙여 창을 끌 때 함께 움직이고, 영상 밖으로 옮기면 뗌). 같은 값이어도 붙일
        창을 다시 정함(_attach_target — 틀이 다른 화면으로 갔거나 플레이어 창이 다른 디스플레이로 가면 바뀜; 따라가기 틱이 늘 부름): 바뀌었으면
        옛 창을 떼고(높이를 Qt가 줄 높이로 되돌리고 플레이어 창 바로 위에 놓음 — mac_window_layer.detach_child) 새 창을 붙임, 같으면 층
        함수를 부르지 않음. Mac(cocoa)에서 보이는 창만 — 숨은 창은 다시 보일 때(_apply_attachment). 그 밖의 OS에서는 값만 적음.
        붙이고 뗄 때마다 기록 한 줄(_log_attachment — 붙인 창이 바뀔 때만, 틱마다 아님)."""
        self._attach_wanted = bool(value)
        if not uses_mac_window_layer():
            return
        target, current = self._attach_target(), self._attached
        if target == current:
            return
        if current is not None:
            self._attached = None
            old = self._shown(current)
            if old is not None:
                if not self._layer_call("플레이어 창에서 떼기", mac_window_layer.detach_child, self._parent, old):
                    return
                self._log_attachment(False, current)
        if target is not None and self._layer_call("플레이어 창에 붙이기", mac_window_layer.attach_child, self._parent,
                                                   self._overlays[target]):
            self._attached = target
            self._borrowed.add(target)
            self._log_attachment(True, target)

    def _log_attachment(self, attached: bool, index: int) -> None:
        """붙인 틀 창이 바뀐 기록 한 줄 (설계 §7.10 — 옮길 때 시차 보고가 다시 오면 그때 붙어 있었는지 가름). 화면 번호는 1부터."""
        what = "플레이어 창에 붙임" if attached else "플레이어 창에서 뗌"
        print(f"{LOG_PREFIX} 틀 창을 {what} (화면 {index + 1})", flush=True)

    def settle(self) -> None:
        """자리를 벗어난 틀 창을 자기 화면 자리로 되돌림 → 되돌린 창과, 자리에 있어도 마지막 그림의 틀 자리가 창 안 자리와 다른 창(_stale —
        창 서버가 창만 되돌린 뒤 그리지 않은 창, 모듈 설명)이 있으면 도구 줄을 다시 놓고 그 창들을 같은 차례에 바로 다시 그림(동기 repaint);
        다시 그릴 창이 없어도 도구 줄이 지금 틀 자리와 다르게 놓여 있으면 도구 줄만 놓음(_catch_up — 창 서버가 옮기지 않은 붙인 창).
        다시 그리기를 다음 차례(update)로 미루면 그사이 창 서버가 옛 그림을 새 자리에 한 프레임 보임(진짜 화면 녹화 6번 중 5번 —
        설계 §7.7 바로잡음 ②). 붙인 창은 플레이어 창을 끌면 창 서버가 함께 옮김 — 지역 좌표는 늘 창의 지금 자리라 틀은 화면의 같은 곳에
        보이지만 창이 화면을 다 덮지 않게 되므로, 부른 쪽이 창 움직임이 멎은 뒤(SETTLE_MS) 부름. 화면의 틀·표시·도구 줄 자리는 그대로."""
        moved = set()
        for index, (overlay, spec) in enumerate(zip(self._overlays, self.screens)):
            if sip.isdeleted(overlay) or overlay.geometry().getRect() == tuple(spec.geometry):
                continue
            overlay.setGeometry(QRect(*spec.geometry))
            moved.add(index)
        self._catch_up(moved | self._stale())

    def _local_frame(self, index: int) -> Optional[sr.Rect]:
        """그 번호의 창이 지금 그릴 틀의 창 안 자리(전역 틀 − 창의 지금 자리, 크기) — 틀이 다른 화면이거나 창 안 그릇이 틀을 그리면 None
        (_paint와 같은 규칙)."""
        if self._in_window or self.screens[index] != self._spec:
            return None
        place = self._overlays[index].geometry()
        x, y, w, h = self._rect
        return (x - place.x(), y - place.y(), w, h)

    def _stale(self) -> Set[int]:
        """보이는 창 중 마지막으로 그린 틀 자리(painted_frame)가 지금 창 안 자리(_local_frame)와 다른 창의 번호."""
        return {index for index in range(len(self._overlays))
                if self._shown(index) is not None and self._overlays[index].painted_frame != self._local_frame(index)}

    def _repaint_now(self, indexes) -> None:
        """그 번호의 창들을 같은 차례에 바로 다시 그림 — 먼저 도구 줄을 다시 놓음(따로 된 창에서는 그 틀 창의 자식이라 같은 그림에 제자리로;
        창 안 그릇에서는 플레이어 창의 자식이라 틀 창의 그림과 따로 제자리로만). 없으면 아무것도 안 함."""
        if not indexes:
            return
        self._place_toolbar()
        for index in sorted(indexes):
            if not sip.isdeleted(self._overlays[index]):
                self._overlays[index].repaint()

    def _overlay_moved(self) -> None:
        """(틀 창이 옮겨지거나 크기가 바뀐 다음 차례 — _FrameOverlay._moved) 창 안의 틀 자리가 마지막 그림과 다른 창을 바로 다시 그리고, 그런 창이
        없어도 도구 줄을 놓은 틀 자리가 지금과 다르면 도구 줄을 놓음(_catch_up, 모듈 설명). 붙인 창이 플레이어 창과 함께 옮겨지기만 했으면
        창 안 자리가 그대로라 아무것도 안 함. 닫힌·끝난·바쁜 틀은 아무것도 안 함.
        타이머 슬롯이라 예외는 _handler_failed."""
        if sip.isdeleted(self) or not self._open or self._finished or self._busy:
            return
        try:
            self._catch_up(self._stale())
        except Exception:
            self._handler_failed("틀 창이 옮겨진 뒤 다시 그리다가 오류가 났습니다")

    def _catch_up(self, indexes) -> None:
        """그 번호의 창들을 바로 다시 그림(_repaint_now — 도구 줄도 놓음). 다시 그릴 창이 없어도 도구 줄이 지금 틀 자리와 다르게 놓여 있으면
        (_bar_stale — 창 서버가 옮기기 전에 놓였거나 함께 옮김을 기다리며 그대로 둔 도구 줄) 도구 줄만 다시 놓음."""
        if indexes:
            self._repaint_now(indexes)
        elif self._bar_stale():
            self._place_toolbar()

    def _bar_stale(self) -> bool:
        """도구 줄을 마지막으로 놓은 (그릇 이름, 도구 줄 부모 기준 틀 자리)가 지금 놓을 곳(_bar_target — _place_toolbar와 같은 계산)과 다른지
        — 도구 줄이 없거나 놓을 그릇이 이미 지워졌으면 False."""
        bar = self._toolbar
        if bar is None or sip.isdeleted(bar) or not self._overlays:
            return False
        target = self._bar_target()
        return target is not None and self._bar_at != target[2]

    def _parent_spot(self) -> Tuple[int, int]:
        """플레이어 창(부모)의 지금 왼쪽 위 — 따라가기가 창을 옮긴 것인지(창 서버가 붙인 틀 창을 함께 옮김) 가름."""
        place = self._parent.geometry()
        return (place.x(), place.y())

    def shut(self) -> None:
        """닫기의 앞 절반 — 닫힘 표지·앱 신호 끊기·문구 메뉴/입력 창 닫기·창 숨김. 창은 지우지 않음(뒤의 close가 지움): 끌기
        (QDrag.exec_의 중첩 루프) 동안 닫을 때 — 그 루프 안에서 낸 deleteLater는 그 루프가 실행해 끄는 출발 위젯(끌기 단추)과 QDrag
        (그 자식)가 끌기 도중에 지워지므로(결정 E). 여러 번 불러도 됨 (C++ 객체가 이미 지워진 뒤에도)."""
        self._open = False
        if sip.isdeleted(self):
            return
        self._disconnect()
        self._close_phrase_ui()
        self._attached = None
        for overlay in self._overlays:
            if not sip.isdeleted(overlay):
                _hide_overlay(overlay)
        self._hide_host()

    def close(self, immediate: bool = False) -> None:
        """shut(신호 끊기·창 숨김) → 지움(immediate면 바로, 아니면 deleteLater), 틀 객체 자신도 deleteLater. 여러 번 불러도 됨
        (C++ 객체가 이미 지워진 뒤에도 — is_open 같은 파이썬 쪽 속성은 그대로 읽힘).
        지우는 것: 틀 창들 + 플레이어 창의 자식인 것 — 창 안 위젯(보이든 숨었든, 따로 된 창으로 바꾼 뒤 남은 것도)과, 지금 플레이어 창의
        자식이면 도구 줄·잠깐 글(_host_widgets — 틀 창의 자식인 도구 줄·잠깐 글은 그 창과 함께 지워짐). 모두 같은 길(바로·미룸)로.

        immediate=True는 틀 자신의 신호 슬롯·이벤트 처리기 안에서 부르지 말 것 — 처리기가 아직 스택에 있는 창(·창 안 위젯·도구 줄)을
        sip.delete함. 창을 닫는 길(이벤트 루프가 다시 돌지 않을 수 있음)에서만 쓰고, 그 슬롯·처리기에서는 immediate=False가 안전.
        끌기의 중첩 루프 안에서는 어느 쪽도 부르지 말고 shut만(위)."""
        self.shut()
        if sip.isdeleted(self):
            self._overlays = []
            return
        overlays, self._overlays = self._overlays, []
        host, self._host = self._live_host(), None
        inside = ([] if host is None else [host]) + self._host_widgets()    # 플레이어 창의 자식 — 지우기 전에 모음(도구 줄을 지운 뒤에는 그 잠깐 글을 못 읽음)
        for widget in overlays + inside:
            if sip.isdeleted(widget):
                continue
            if immediate:
                sip.delete(widget)
            else:
                widget.deleteLater()
        self._drag = None
        self._toolbar = None        # 틀 창의 자식이었으면 그 창과 함께, 플레이어 창의 자식이었으면 위에서 지워짐
        self.deleteLater()

    def _disconnect(self) -> None:
        """앱 신호를 끊음. 위젯 수준 포커스 신호(_focus_connected — _ensure_host가 이음)는 _connected를 보기 전에 끊음: show()가
        _connected = True에 닿기 전에 실패해도(창 안 그릇은 그 전에 만듦) 닫힌 틀에 이어진 채 남지 않게."""
        if self._focus_connected:
            self._focus_connected = False
            app = QApplication.instance()
            if app is not None and not sip.isdeleted(app):
                app.focusChanged.disconnect(self._on_focus_widget)
        if not self._connected:
            return
        self._connected = False
        app = QGuiApplication.instance()
        if app is None or sip.isdeleted(app):
            return
        app.screenAdded.disconnect(self._on_screens_changed)
        app.screenRemoved.disconnect(self._on_screens_changed)
        app.focusWindowChanged.disconnect(self._on_focus_window)
        app.applicationStateChanged.disconnect(self._on_app_state)

    # 앱 신호 (신호 슬롯 — 예외는 _handler_failed) ----------------------------------------
    def _on_screens_changed(self, _screen) -> None:
        """화면이 생기거나 빠짐 — 바쁘면 표지만(바쁨이 끝날 때 취소), 아니면(비움 포함) 바로 취소."""
        try:
            if self._busy:
                self._screens_dirty = True
                return
            self._cancel("screens_changed")
        except BaseException:
            self._handler_failed("화면이 바뀐 것을 처리하다가 오류가 났습니다")

    def _on_focus_window(self, window) -> None:
        """포커스가 바뀜 — 틀의 창(문구 메뉴·입력 창 포함)이면 무시. 그 밖에서 이 앱의 모달 창이 떠 있으면 비움("modal"), 모달이 없고
        비움이 "modal"이면 포커스를 뺏지 않고 되살림. 다른 창으로 간 것만으로는 아무것도 안 함. 바쁜 동안·취소 뒤·틀 자신의 직접 입력 창을 묻는 동안(`_asking_phrase`)은 무시."""
        try:
            if self._finished:
                return
            mine = {sip.unwrapinstance(o.windowHandle()) for o in self._overlays
                    if not sip.isdeleted(o) and o.windowHandle() is not None}
            for popup in (self._phrase_menu, self._phrase_dialog):      # 떠 있는 문구 메뉴·입력 창은 그 객체로 — 창 안 그릇이 부모면 transientParent가 플레이어 창이라 아래 사슬로는 못 가름
                if popup is not None and not sip.isdeleted(popup) and popup.windowHandle() is not None:
                    mine.add(sip.unwrapinstance(popup.windowHandle()))
            seen = window
            for _ in range(8):      # 따로 된 창에서 띄운 문구 메뉴·입력 창(틀 창의 자식 창 — transientParent가 틀 창)도 틀의 것(창 안 그릇에서 띄운 것은 위에서 객체로 넣음); None은 사슬 없음
                if seen is None:
                    break
                if sip.unwrapinstance(seen) in mine:
                    return
                seen = seen.transientParent()
            player = self._parent.windowHandle() if self._in_window else None     # 창 안 그릇은 플레이어 창 안 — 그 창이 포커스를 받는 것은 틀 밖이 아님
            if player is None or window is None or sip.unwrapinstance(window) != sip.unwrapinstance(player):
                self._awake = False     # 포커스가 틀 밖으로 — 다음 누름은 틀을 깨우기만 (바쁜 동안·묻는 동안에도 알아 둠)
            if self._busy or self._asking_phrase:
                return
            if self.modal_open():
                if self._away is None:
                    self.go_away("modal")
            elif self._away == "modal":
                self._revive()
            self._schedule_modal_recheck()
        except BaseException:
            self._handler_failed("포커스가 옮긴 것을 처리하다가 오류가 났습니다")

    def _on_focus_widget(self, old: Optional[QWidget], new: Optional[QWidget]) -> None:
        """(창 안 그릇을 만든 틀만 이음 — QApplication.focusChanged) 키 포커스가 플레이어 창 안의 다른 위젯으로 가면 깨우기를 끔 — 다음 누름은
        틀을 깨우기만(설계 §7.2). 창 안 그릇은 플레이어 창과 한 창이라 창 수준 신호(_on_focus_window)에는 이 옮김이 보이지 않음(설계 §7.11.5).
        아무것도 안 하는 때: 끝난 틀·창 안이 아닌 틀, new가 None(앱 밖·창 없음 — 창 수준 신호의 몫), 틀의 것(창 안 위젯·도구 줄·잠깐 글·문구
        메뉴·직접 입력 창과 그 자식)으로 감, 다른 창의 위젯으로 감(그것도 창 수준 신호의 몫)."""
        try:
            if self._finished or not self._in_window or new is None or self._is_mine(new):
                return
            if new.window() is self._parent:
                self._awake = False
        except BaseException:
            self._handler_failed("키 포커스가 다른 위젯으로 옮긴 것을 처리하다가 오류가 났습니다")

    def _is_mine(self, widget: QWidget) -> bool:
        """widget이 틀의 것인가 — 창 안 위젯·도구 줄·잠깐 글·문구 메뉴·직접 입력 창이거나 그 자식 (목록은 여기 하나 — _on_focus_widget과
        holds_key_focus가 함께 씀)."""
        for mine in (self._live_host(), *self._host_widgets(), self._phrase_menu, self._phrase_dialog):
            if mine is not None and not sip.isdeleted(mine) and (widget is mine or mine.isAncestorOf(widget)):
                return True
        return False

    def _on_app_state(self, state) -> None:
        """앱이 활성이 됨 — 붙인 틀 창의 높이를 플레이어 창의 높이로(mac_window_layer.match_parent_level). Qt cocoa는 앱이 활성이 될 때
        붙인 창까지 Tool 창의 뜨는 높이(3)로 올려, 그 뒤 다른 앱으로 갈 때 앞에 오는 그 앱의 창이 플레이어 창 위로 올라와도 틀은 Qt가 비활성
        처리에서 내릴 때까지 그 창 위에 한 프레임 넘게 남음(깜빡임) — 설계 §7.7 바로잡음 ③.
        이 신호는 Qt의 그 처리 뒤에 옴(진짜 활성화 프로브 4번 모두 이 슬롯에서 읽은 높이가 이미 3 — 미루지 않음). 떨어진 창·숨은 틀·
        비활성·숨김 신호는 아무것도 안 함(Qt의 높이 모델 그대로). Mac(cocoa)만, 층 함수가 실패한 틀은 부르지 않음(_layer_call)."""
        try:
            if state != Qt.ApplicationActive or not uses_mac_window_layer():
                return
            overlay = self._shown(self._attached)
            if overlay is not None:
                self._layer_call("붙인 틀 창의 높이를 플레이어 창에 맞추기", mac_window_layer.match_parent_level, self._parent, overlay)
        except BaseException:
            self._handler_failed("앱 활성 상태가 바뀐 것을 처리하다가 오류가 났습니다")

    def _schedule_modal_recheck(self) -> None:
        """모달 비움 중이면 0ms 뒤 한 번 더 봄 — 닫히는 대화 상자의 마지막 포커스 신호가 모달이 아직 있다고 볼 때(그 뒤 신호가 안 올 수 있음) 되살리려고."""
        if self._away == "modal":
            QTimer.singleShot(0, self._recheck_modal)

    def _recheck_modal(self) -> None:
        """0ms 뒤 한 번 더: 모달 비움이고 모달이 하나도 없으면 되살림 (활성·포커스는 뺏지 않음). 그 사이 틀이 닫히거나 바빠졌으면 아무것도 안 함."""
        try:
            if (sip.isdeleted(self) or not self._open or self._finished or self._busy or self._asking_phrase
                    or self._away != "modal"):
                return
            if not self.modal_open():
                self._revive()
        except BaseException:
            self._handler_failed("모달 비움을 다시 확인하다가 오류가 났습니다")

    def _handler_failed(self, context: str) -> None:
        """(틀 창 처리기의 except 블록 안에서) 그 틀에서 처음이면 알림 + cancelled("error"), 그 뒤는 stderr 한 줄. 예외를 내지 않음."""
        try:
            if not self._failed:
                self._failed = True
                error_window.report_from_handler(LOG_PREFIX, context)
                if self._open:
                    self._cancel("error")
            else:
                kind, value, _tb = sys.exc_info()
                name = kind.__name__ if kind is not None else "?"
                print(f"{LOG_PREFIX} {context} (같은 틀에서 다시) — {name}: {value}", file=sys.stderr, flush=True)
        except BaseException:
            error_window._last_resort(LOG_PREFIX, context)

    def _window_closed(self) -> None:
        if self._open:
            self._cancel("window_closed")

    def _cancel(self, reason: str) -> None:
        if self._finished:
            return
        self._discard_stroke()
        self._close_phrase_ui()
        self._finished = True
        self._drag = None
        self.cancelled.emit(reason)

    def _request(self, kind: str) -> None:
        """복사(Enter·S·ㄴ·복사 단추·더블클릭)·저장(Ctrl+S·저장 단추)·끌기(끌기 단추를 누름) — kind "copy"·"save"·"drag"(아니면
        ValueError). 진행 중인 것(그리던 획·끄던 편집·지우개 끌기·틀 끌기)을 마지막으로 받은 자리에서 놓은 것으로 끝낸 뒤 바쁨이 되고
        그 신호(spec, rect) (화면에 보이던 것이 그림에 — Ruling 16; 취소·Esc·오른쪽 클릭·R·모양 바뀜은 버림). 떠 있는 문구 메뉴·입력 창은
        닫음. 취소된 틀·바쁜 틀(찍는 중에 또 — 겹치지 않음)·비운 틀(창이 숨어 있음)은 아무것도 안 함."""
        signals = {"copy": self.copyRequested, "save": self.saveRequested, "drag": self.dragRequested}
        if kind not in signals:
            raise ValueError(f"모르는 찍기 목적: {kind!r} (가능: copy, save, drag)")
        if self._finished or self._busy or self._away is not None:
            return
        self._finish_missed_release()
        self._close_phrase_ui()
        self._busy = True
        self._drag = None
        signals[kind].emit(self._spec, self._rect)

    # 표시 ----------------------------------------------------------------
    def set_tool(self, tool: str) -> None:
        self._set_style(self._layer.set_tool, tool)

    def set_color(self, color: str) -> None:
        """다음에 그릴 표시의 색 — 표시를 고른 채면 그 표시의 색도(되돌리기 한 단계, Task 16). 모양이 같아도 고른 표시가 바뀌면 다시 그리고
        undoChanged(바뀔 때만), styleChanged는 모양이 바뀐 때만 — 차례는 _set_style 그대로."""
        self._set_style(self._layer.set_color, color)

    def set_width(self, width: int) -> None:
        """다음에 그릴 표시의 굵기 — 도형·펜슬을 고른 채면 그 표시의 굵기도(되돌리기 한 단계, Task 17; 고른 글자는 그대로). 신호·차례는
        set_color와 같음."""
        self._set_style(self._layer.set_width, width)

    def _set_style(self, setter, value) -> None:
        """모르는 값은 ValueError(모양 그대로). 값이 바뀌면 그리던 획은 버리고 styleChanged (같은 값이면 아무것도 안 함 — 획도 그대로;
        단 색·굵기는 고른 표시가 다른 값이면 그 표시를 바꿈 — set_color·set_width). 취소·바쁜 동안은 아무것도 안 함."""
        if self._finished or self._busy:
            return
        before = self._layer.style
        count = len(self._layer.marks)
        self._repaint_marks(setter(value))
        self._marks_counted(count)      # 지우개 끌기를 버리면 표시 수가 되돌아옴
        if self._layer.style.tool != "eraser":
            self._last_drawing_tool = self._layer.style.tool
        if self._layer.style != before:
            eraser = self._layer.style.tool == "eraser"
            for overlay in self._overlays:
                if not sip.isdeleted(overlay):
                    overlay.setMouseTracking(eraser)
            host = self._live_host()
            if host is not None:
                host.setMouseTracking(eraser)
            if not eraser:
                self._set_ring(None)
            elif self._ring is not None and before.width != self._layer.style.width:
                self._repaint_ring(self._ring, before.width)      # 지우개 크기가 바뀜 — 옛 동그라미를 지우고
                self._repaint_ring(self._ring, self._layer.style.width)
            self.styleChanged.emit(self._layer.style)

    def undo(self) -> bool:
        """한 단계 뒤로 — 그리는 중이면 그 획을, 편집 끌기 중이면 그 끌기를 버림, 아니면 마지막 단계(더한 표시·끝난 편집)를 되돌림.
        무언가 되돌렸으면 True (표시 수가 그대로인 모양 되돌리기도). 표시 수가 바뀌었을 때만 marksChanged."""
        if self._finished or self._busy:
            return False
        if self._layer.drawing or self._layer.editing or self._layer.erasing:
            self._discard_stroke()
            return True
        count = len(self._layer.marks)
        dirty = self._layer.undo()
        if dirty is None:
            return False
        self._repaint_marks(dirty)
        self._marks_counted(count)
        return True

    def delete_selected(self) -> bool:
        """고른 표시를 지움 (Delete·Backspace·휴지통 단추). 지웠으면 True — 고른 것이 없거나 그리는 중·끄는 중이면 False."""
        if self._finished or self._busy:
            return False
        count = len(self._layer.marks)
        dirty = self._layer.delete_selected()
        if dirty is None:
            return False
        self._repaint_marks(dirty)
        self._marks_counted(count)
        return True

    def request_copy(self) -> None:
        """Enter와 같음."""
        self._request("copy")

    def request_save(self) -> None:
        """Ctrl+S(Mac ⌘S)·저장 단추와 같음 — saveRequested(spec, rect)."""
        self._request("save")

    def request_drag(self) -> None:
        """끌기 단추를 누른 것과 같음 — dragRequested(spec, rect)."""
        self._request("drag")

    def request_reset(self) -> None:
        """R과 같음 — 처음 자리(default)로, 조정 표시를 지움. 그 화면을 그릴 창이 없으면 취소("screens_changed"). 바쁜 동안은 무시."""
        if self._finished or self._busy:
            return
        spec, rect = self._default()
        known = [s for s in self.screens if (s.name, tuple(s.geometry)) == (spec.name, tuple(spec.geometry))]
        if not known:
            self._cancel("screens_changed")      # 그 화면을 그릴 창이 없음
            return
        self._follow = None         # 사용자가 처음 자리로 — 영상 따라가기 닻을 버림
        self._discard_stroke()      # 틀이 다른 자리(다른 화면일 수도)로 가면 그리던 획이 어긋남 — 끝난 표시는 그대로
        self._spec, self._rect = known[0], rect
        self._drag = None
        self._frame_changed()

    def request_cancel(self) -> None:
        """도구 줄의 취소 단추 — cancelled("button"). 찍는 동안(바쁨)은 다른 입력처럼 무시."""
        if self._busy:
            return
        self._cancel("button")

    def _discard_stroke(self) -> None:
        """그리던 획·편집 끌기·지우개 끌기를 버림 (끝난 표시는 그대로 — 지우개 끌기에서 지운 것은 되살림)."""
        count = len(self._layer.marks)
        self._repaint_marks(self._layer.discard())
        self._repaint_marks(self._layer.cancel_edit())
        self._repaint_marks(self._layer.cancel_erase())
        self._marks_counted(count)

    def _marks_counted(self, before: int) -> bool:
        """표시 수가 before에서 바뀌었으면 marksChanged를 내고 True."""
        count = len(self._layer.marks)
        if count == before:
            return False
        self.marksChanged.emit(count)
        return True

    def _right_release(self, point: Tuple[int, int]) -> None:
        """오른쪽 놓음 (Task 14) — 진행 중인 것(그리던 획·편집·지우개 끌기·틀 끌기)이 있으면 그것만 버리고 그릇을 다시 고른 뒤 끝(틀 끌기가
        끝났으므로 누르는 동안 미룬 그릇 바꿈을 지금 — _release의 끝과 같음), 아니면 틀 안이면 그 자리에 문구 메뉴, 틀 밖이면 아무 일도 없음.
        되돌리지 않고 틀을 닫지도 않음 (Ruling 19: 닫는 것은 Esc·취소 단추만)."""
        if self._finished or self._busy:
            return
        if self._in_progress():
            self._discard_stroke()
            self._drag = None
            self._choose_holder()
            return
        x, y, w, h = self._rect
        if x <= point[0] < x + w and y <= point[1] < y + h:
            self._open_phrase_menu(point)

    # 수정 문구 ------------------------------------------------------------
    def _open_phrase_menu(self, point: Tuple[int, int]) -> None:
        self._close_phrase_ui()
        overlay = self._require_holder()
        menu = QMenu(overlay)
        for phrase in sm.PHRASES:
            menu.addAction(phrase).setData(phrase)
        menu.addSeparator()
        menu.addAction(ui_text.text("shot.phrase.custom")).setObjectName(CUSTOM_PHRASE)
        menu.triggered.connect(self._phrase_triggered)
        menu.aboutToHide.connect(self._phrase_menu_hidden)
        style = self._layer.style
        self._phrase_menu = menu
        self._phrase_at = (point, style.color, style.width)
        self.show_phrase_menu(menu, point)

    def _popup_phrase_menu(self, menu: QMenu, point: Tuple[int, int]) -> None:
        """기본 show_phrase_menu — 그 전역 점에 띄움 (막지 않음)."""
        menu.popup(QPoint(int(point[0]), int(point[1])))

    def _dialog_phrase_text(self, point: Tuple[int, int]) -> Optional[str]:
        """기본 ask_phrase_text — 그 자리 근처에 한 줄 입력 창(지금 틀을 든 그릇의 자식 — 따로 된 창이면 틀 창, 창 안 그릇이면 창 안 위젯이라
        그 창의 transientParent는 플레이어 창). 확인이면 글, 취소·틀이 닫혀 거절됐으면 None."""
        overlay = self._require_holder()
        dialog = QInputDialog(overlay)
        dialog.setInputMode(QInputDialog.TextInput)
        dialog.setWindowTitle(ui_text.text("shot.phrase.ask.title"))
        dialog.setLabelText(ui_text.text("shot.phrase.ask.label"))
        dialog.adjustSize()
        dialog.move(int(point[0]) + sm.TEXT_GAP, int(point[1]))
        self._phrase_dialog = dialog
        try:
            accepted = dialog.exec_() == QDialog.Accepted
            if sip.isdeleted(dialog) or not accepted:
                return None
            return dialog.textValue()
        finally:
            self._phrase_dialog = None
            if not sip.isdeleted(dialog):
                dialog.deleteLater()

    def _phrase_triggered(self, action) -> None:
        """메뉴 항목을 고름 — 문구면 바로 글자 표시, '직접 입력…'이면 메뉴가 닫힌 뒤(다음 이벤트 차례) 입력 창. 신호 슬롯이라 예외는 _handler_failed."""
        try:
            at = self._phrase_at
            self._phrase_at = None
            self._close_phrase_menu()
            if at is None or self._finished or self._busy:
                return
            if action.objectName() == CUSTOM_PHRASE:
                self._phrase_pending = at
                QTimer.singleShot(0, self._ask_custom_phrase)
                return
            self._place_text(action.data(), at)
        except BaseException:
            self._handler_failed("수정 문구를 넣다가 오류가 났습니다")

    def _phrase_menu_hidden(self) -> None:
        """메뉴가 닫힘(고르지 않고 닫은 것 포함) — 메뉴만 놓음 (고른 항목은 이 뒤의 triggered가 _phrase_at으로 받음)."""
        try:
            self._close_phrase_menu()
        except BaseException:
            self._handler_failed("수정 문구 메뉴를 닫다가 오류가 났습니다")

    def _ask_custom_phrase(self) -> None:
        """'직접 입력…' — 입력 창의 글(앞뒤 공백을 뺌)이 비지 않으면 그 자리에 글자 표시. 그사이 틀이 닫혔거나·취소됐거나·바빠졌거나·
        비었으면(입력 창은 그때 닫힘 — 늦게 온 글도) 아무것도 안 함."""
        try:
            if sip.isdeleted(self):
                return
            pending, self._phrase_pending = self._phrase_pending, None
            if pending is None or self._finished or self._busy or self._away is not None or not self._open:
                return
            self._asking_phrase = True      # 그 창은 틀의 것 — 다른 앱으로 가도(포커스 None) 틀을 비워 입력한 글을 잃지 않게
            try:
                text = self.ask_phrase_text(pending[0])
            finally:
                self._asking_phrase = False
                self._schedule_modal_recheck()     # 묻는 동안 놓친 포커스 신호 — 모달이 그사이 사라졌을 수 있음
            if (sip.isdeleted(self) or self._finished or self._busy or self._away is not None or not self._open
                    or text is None):
                return
            text = text.strip()
            if text:
                self._place_text(text, pending)
        except BaseException:
            self._handler_failed("수정 문구 입력을 처리하다가 오류가 났습니다")

    def _place_text(self, text: str, at: Tuple[Tuple[int, int], str, int]) -> None:
        point, color, width = at
        self._discard_stroke()
        size = markup.text_box_size(text, width)
        mark = sm.Mark("text", color, width, sm.place_text(point, size, self._rect), text=text)
        count = len(self._layer.marks)
        self._repaint_marks(self._layer.add_text(mark))
        self._marks_counted(count)

    def _close_phrase_menu(self) -> None:
        menu, self._phrase_menu = self._phrase_menu, None
        if menu is None or sip.isdeleted(menu):
            return
        menu.aboutToHide.disconnect(self._phrase_menu_hidden)
        menu.hide()
        menu.deleteLater()

    def _close_phrase_ui(self) -> None:
        """떠 있는 문구 메뉴·입력 창을 닫고 기다리던 직접 입력을 버림 (틀이 닫히는 모든 길)."""
        self._phrase_at = None
        self._phrase_pending = None
        self._close_phrase_menu()
        dialog = self._phrase_dialog
        if dialog is not None and not sip.isdeleted(dialog):
            dialog.reject()

    # 마우스 ---------------------------------------------------------------
    def _screen_index(self, spec: sr.ScreenSpec) -> int:
        return self.screens.index(spec)

    def _holder(self) -> Optional[QWidget]:
        """지금 틀을 든 그릇 — 창 안이면 창 안 위젯(WindowHost), 아니면 틀이 든 화면의 틀 창. 보이기 전·닫은 뒤(틀 창이 없음)는 None."""
        if not self._overlays:
            return None
        if self._in_window:
            return self._host
        return self._overlays[self._screen_index(self._spec)]

    def _holder_key(self) -> Union[int, str]:
        """그릇의 이름 — 화면 번호(따로 된 창) 또는 "window"(창 안)."""
        return "window" if self._in_window else self._screen_index(self._spec)

    def _holder_active(self) -> bool:
        """그릇이 활성인가 — 따로 된 창은 그 창이 활성 창인가, 창 안 위젯은 플레이어 창이 활성이고 그 위젯에 키 포커스가 있는가.
        그릇이 없거나 C++ 객체가 이미 지워졌으면 거짓."""
        holder = self._holder()
        if holder is None or sip.isdeleted(holder):
            return False
        if self._in_window:
            return self._parent.isActiveWindow() and holder.hasFocus()
        return holder.isActiveWindow()

    def _require_holder(self) -> QWidget:
        """지금 틀을 든 그릇 — 없으면 RuntimeError. 그릇이 꼭 있어야 하는 곳(그릇을 부모로 위젯을 만드는 곳·도구 줄 자리)이 씀: None을 그대로
        넘기면 QMenu(None)·QInputDialog(None)·MarkToolbar(None)이 오류 없이 만들어져 부모 없는 최상위 창이 조용히 생김."""
        holder = self._holder()
        if holder is None:
            raise RuntimeError("틀을 든 그릇이 없습니다 — 보이기 전(show)이거나 닫은 뒤(close)의 틀에서 그릇이 있어야 하는 일을 불렀습니다")
        return holder

    def _bar_space(self) -> Tuple[QWidget, Tuple[int, int], Tuple[int, int]]:
        """(도구 줄의 부모, 그 부모 (0,0)의 전역 자리, 부모 크기) — 따로 된 창은 (그 창, 창 geometry 왼쪽 위, spec 크기), 창 안은
        (플레이어 창, 그 안쪽 (0,0)의 전역 자리, 창 안쪽 크기): 도구 줄은 창 안 위젯의 자식이 아니라 형제(마스크 밖이라 자식이면 안 보임)."""
        holder = self._require_holder()
        if self._in_window:
            o = self._parent.mapToGlobal(QPoint(0, 0))
            return self._parent, (o.x(), o.y()), (self._parent.width(), self._parent.height())
        place = holder.geometry()
        return holder, (place.x(), place.y()), tuple(self._spec.geometry[2:])

    def _bar_target(self) -> Optional[Tuple[QWidget, Tuple[int, int], Tuple[Union[int, str], sr.Rect]]]:
        """도구 줄을 놓을 곳 (도구 줄의 부모, 부모 크기, (그릇 이름, 부모 기준 틀 자리)) — 끝의 것이 _bar_at에 적는 값. _place_toolbar가 놓는
        계산과 _bar_stale이 견주는 계산이 이 하나(_bar_space 기준). 그릇의 C++ 객체가 이미 지워졌으면 None — geometry를 읽기 전에 봄."""
        if sip.isdeleted(self._require_holder()):
            return None
        parent, (gx, gy), size = self._bar_space()
        x, y, w, h = self._rect
        return parent, size, (self._holder_key(), (x - gx, y - gy, w, h))

    def _press(self, source: QWidget, point: Tuple[int, int], button) -> None:
        if self._finished or self._busy:
            return
        holding = source is self._holder()      # 누른 그릇이 틀을 든 그릇인가
        woke = False        # 이 누름이 틀을 깨움(틀이 키를 받는 중이 아니었음)
        if holding and sr.hit_test(self._rect, point) is not None:     # 틀을 누르면 그 창이 활성 — Esc·Enter·⌘S가 틀로 옴
            if not sip.isdeleted(source):
                woke = not self._awake
                if woke or not self._holder_active():
                    self.activate()
        if button != Qt.LeftButton:       # 오른쪽은 놓을 때 처리 (_release → _right_release) — 누름은 삼키기만, 끌기도 건드리지 않음
            return
        self._finish_missed_release()
        self._last = point
        hit = sr.hit_test(self._rect, point) if source is self._holder() else None     # 다시 읽음 — 놓음 정리 안에서 그릇이 바뀔 수 있음
        if hit is None:                   # 틀 밖 — 새 영역을 만들지 않음 (보통은 창이 투명이라 여기까지 안 옴)
            return
        tool = self._layer.style.tool
        if woke and hit == "move" and tool != "move":     # 첫 누름은 깨우기만 — 그림 도구면 점·지움·편집 없이 버림 (그 누름의 끌기·놓기도 아무 일 없음)
            self._drag = None
            return
        if hit == "move" and tool not in ("pencil", "eraser") and self._begin_mark_edit(point):
            return
        self._repaint_marks(self._layer.select(None))
        if hit == "move" and tool == "eraser":
            self._drag = None
            count = len(self._layer.marks)
            self._repaint_marks(self._layer.begin_erase(point))
            self._marks_counted(count)
            return
        if hit == "move" and self._layer.style.tool != "move":
            self._drag = None
            self._layer.press(point)
            self.markStarted.emit()
            self._repaint_marks(sm.dirty_rect((point,), self._layer.style.width))
            return
        if hit == "move":
            kind = "move"
        else:
            kind = hit
        self._drag = {"kind": kind, "start": point, "rect": self._rect, "last": point}

    def _in_progress(self) -> bool:
        return self._layer.drawing or self._layer.editing or self._layer.erasing or self._drag is not None

    def _finish_missed_release(self) -> None:
        """놓음을 놓친 채 새 왼쪽 누름이 옴(펜 드라이버가 놓음을 잃음 등) — 진행 중인 것을 마지막 자리에서 놓은 것으로 침
        (획은 표시가 되고, 편집·틀 끌기는 그 자리에서 끝남)."""
        if self._last is not None and self._in_progress():
            self._release(self._last, Qt.LeftButton)
        host = self._live_host()
        if host is not None and host.pressed:       # 창 안 위젯이 받던 누름의 놓음을 잃음 — 누름을 잊고, 비운 채 남아 있었으면(따로 된 창으로 바뀐 뒤) 숨김
            host.forget_press()
            if not self._in_window:
                self._retire_host()

    def _begin_mark_edit(self, point: Tuple[int, int]) -> bool:
        """고른 표시의 손잡이 → 크기 바꾸기, 표시의 선 → 고르고 옮기기 끌기를 시작하고 True. 둘 다 아니면 False."""
        marks = self._layer.marks
        selected = self._layer.selected
        if selected is not None:
            handle = sm.hit_handle(marks[selected], point)
            if handle is not None:
                self._drag = None
                self._repaint_marks(self._layer.begin_edit(selected, handle, point))
                return True
        index = sm.hit_mark(marks, point)
        if index is None:
            return False
        self._drag = None
        self._repaint_marks(self._layer.begin_edit(index, None, point))
        return True

    def _ring_at(self, point: Tuple[int, int]) -> Optional[Tuple[int, int]]:
        """지우개 동그라미가 그 자리에 있어야 하는지 — 지우개 도구이고 점이 틀 안이면 그 점, 아니면 None."""
        if self._layer.style.tool != "eraser":
            return None
        x, y, w, h = self._rect
        return point if x <= point[0] < x + w and y <= point[1] < y + h else None

    def _ring_rect(self, center: Tuple[int, int], width: int) -> sr.Rect:
        r = sm.ERASE_RADIUS[width] + 3
        return (int(center[0]) - r, int(center[1]) - r, 2 * r + 1, 2 * r + 1)

    def _repaint_ring(self, center: Tuple[int, int], width: int) -> None:
        self._repaint(self._ring_rect(center, width))

    def _set_ring(self, center: Optional[Tuple[int, int]]) -> None:
        """동그라미 자리를 바꿈 — 바뀌었으면 옛·새 자리만 다시 그림."""
        if center == self._ring:
            return
        old, self._ring = self._ring, center
        width = self._layer.style.width
        if old is not None:
            self._repaint_ring(old, width)
        if center is not None:
            self._repaint_ring(center, width)

    def _hover(self, point: Tuple[int, int]) -> None:
        """마우스 추적(지우개 도구)으로 온 왼쪽 단추 없는 움직임 — 동그라미만 옮김. 진행 중인 끌기·_last는 건드리지 않음
        (놓음을 놓친 뒤 떠도는 움직임이 지우거나 틀을 옮기지 않게 — 그 끌기는 다음 왼쪽 누름이 끝냄, Ruling 15)."""
        if self._finished or self._busy:
            return
        self._set_ring(self._ring_at(point))

    def _pointer_left(self) -> None:
        """틀 창이 포인터가 떠남(Leave)을 받음 — 동그라미를 거둠."""
        self._set_ring(None)

    def _move(self, point: Tuple[int, int]) -> None:
        if self._finished or self._busy:
            return
        self._set_ring(self._ring_at(point))
        if self._in_progress():
            self._last = point
        if self._layer.editing:
            self._repaint_marks(self._layer.edit_to(point))
            return
        if self._layer.erasing:
            count = len(self._layer.marks)
            self._repaint_marks(self._layer.erase_to(point))
            self._marks_counted(count)
            return
        if self._layer.drawing:
            self._repaint_marks(self._layer.move(point))
            return
        drag = self._drag
        if drag is None or point == drag["last"]:
            return
        drag["last"] = point
        dx, dy = point[0] - drag["start"][0], point[1] - drag["start"][1]
        kind = drag["kind"]
        if kind == "move":
            self._spec, self._rect = sr.move_across(drag["rect"], dx, dy, self._spec, self.screens)
        else:
            self._rect = sr.resize_rect(drag["rect"], kind, dx, dy, self._spec.geometry)
        self._frame_changed()

    def _release(self, point: Tuple[int, int], button) -> None:
        if button == Qt.RightButton:
            self._right_release(point)
            return
        if button != Qt.LeftButton or self._finished or self._busy:
            return
        if self._layer.editing:
            self._repaint_marks(self._layer.edit_to(point))
            self._repaint_marks(self._layer.end_edit())
            return
        if self._layer.erasing:
            count = len(self._layer.marks)
            self._repaint_marks(self._layer.erase_to(point))
            self._layer.end_erase()
            self._repaint_marks(None)       # 되돌릴 것이 생겼으면 알림
            self._marks_counted(count)
            return
        if self._layer.drawing:
            count = len(self._layer.marks)
            self._repaint_marks(self._layer.release(point))
            self._marks_counted(count)
            return
        if self._drag is None:
            self._choose_holder()       # 끌기가 없던 왼쪽 놓음(오른쪽 클릭으로 버린 끌기의 놓음 포함) — 비운 채 남은 창 안 위젯을 그 차례에 숨김
            return
        try:
            self._move(point)
        finally:
            self._drag = None
            self._choose_holder()       # 놓은 뒤 — 누르는 동안 미룬 그릇 바꿈(영상 밖·영상 위로 돌아옴)과 비운 창 안 위젯 숨기기를 지금

    def _double_click(self, source: QWidget, point: Tuple[int, int], button) -> None:
        """옮기기 도구면 틀 안 왼쪽 더블클릭 → 복사. 그 밖(그리기 도구 포함)은 누름과 같음 (둘째 누름이 이 이벤트로만 오므로)."""
        if self._finished or self._busy:
            return
        if button == Qt.LeftButton:
            self._finish_missed_release()     # 놓음을 잃고 둘째 누름이 더블클릭으로만 온 경우 — 끌기를 끝낸 뒤 복사·누름
        if (button == Qt.LeftButton and self._layer.style.tool == "move" and source is self._holder()
                and sr.hit_test(self._rect, point) == "move"):
            self._request("copy")
            return
        self._press(source, point, button)

    # 키 --------------------------------------------------------------------
    def handle_key(self, event) -> None:
        """플레이어 창이 받은 키(Esc)를 틀의 키 처리로 보냄 — 틀 창이 받은 키와 같은 길(_key: 끝난·바쁜 틀·자동 반복은 무시)."""
        self._key(event)

    def _key(self, event) -> None:
        if self._finished or self._busy or event.isAutoRepeat():
            return
        k, text = event.key(), event.text()
        modifiers = event.modifiers()
        if int(modifiers) == int(Qt.ControlModifier) and k == Qt.Key_Z:
            self.undo()     # Ctrl+Z (Mac은 ⌘Z — Qt의 ControlModifier)
            return
        if int(modifiers) == int(Qt.ControlModifier) and k == Qt.Key_S:
            self.request_save()     # Ctrl+S (Mac은 ⌘S) — 맨 S는 복사
            return
        if modifiers & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier):
            return      # Ctrl·Alt·Meta와 함께면 아무것도 안 함 (메인 창의 단축키 규칙과 같음) — Shift·키패드는 됨
        if k in DELETE_KEYS:
            if not int(modifiers) & ~int(Qt.KeypadModifier):     # 수식 키 없이만 (Shift+Delete도 아님)
                self.delete_selected()
            return
        if k in COPY_KEYS or text in COPY_TEXTS:
            self._request("copy")
        elif k == Qt.Key_Escape:
            if self._layer.drawing or self._layer.editing or self._layer.erasing:
                self._discard_stroke()
            else:
                self._cancel("esc")
        elif k in TOOL_KEYS or text in sm.KEY_TOOLS:
            self.set_tool(TOOL_KEYS[k] if k in TOOL_KEYS else sm.KEY_TOOLS[text])
        elif k in PENCIL_KEYS or text in PENCIL_TEXTS:
            self.set_tool("pencil")
        elif k in ERASER_KEYS or text in ERASER_TEXTS:
            self.set_tool("eraser")
        elif k in RESET_KEYS or text in RESET_TEXTS:
            self.request_reset()

    # 그리기 ----------------------------------------------------------------
    def _repaint(self, rect: Optional[sr.Rect] = None) -> None:
        """rect(전역)가 있으면 틀을 든 그릇(틀이 있는 화면의 창, 창 안이면 창 안 위젯)에서 그 부분만, 없으면 모든 창과 창 안 위젯 전부.
        창 안 위젯의 원점은 origin() — 그리기·입력과 같은 원점."""
        if rect is not None:
            if not self._overlays:
                return
            holder = self._holder()
            if not sip.isdeleted(holder):
                if self._in_window:
                    ox, oy = holder.origin()
                else:
                    place = holder.geometry()
                    ox, oy = place.x(), place.y()
                x, y, w, h = rect
                holder.update(QRect(x - ox, y - oy, w, h))
            return
        for overlay in self._overlays:
            if not sip.isdeleted(overlay):
                overlay.update()
        host = self._live_host()
        if host is not None:
            host.update()

    def _repaint_marks(self, rect: Optional[sr.Rect]) -> None:
        """MarkLayer가 돌려준 다시 그릴 사각형 — None(바뀐 것 없음)이면 그리지 않음. 그 뒤 되돌릴 것·고른 것이 바뀌었으면 알림
        (표시 층을 바꾸는 길은 모두 이 함수를 지남)."""
        if rect is not None:
            self._repaint(rect)
        self._emit_layer_state()

    def _emit_layer_state(self) -> None:
        can_undo, selected = self._layer.can_undo, self._layer.selected
        if can_undo != self._seen_can_undo:
            self._seen_can_undo = can_undo
            self.undoChanged.emit(can_undo)
        if selected != self._seen_selected:
            self._seen_selected = selected
            self.selectionChanged.emit(selected)

    def _paint(self, index: int, painter: QPainter, width: int, height: int, area: Optional[sr.Rect] = None) -> Optional[sr.Rect]:
        """area = 다시 그릴 전역 사각형(없으면 전부) — 표시는 거기 닿는 것만 그림(덮개·틀·손잡이·동그라미는 그대로). 그린 틀의 창 안 자리를
        돌려줌(_local_frame — 틀이 다른 화면이거나 창 안 그릇이 틀을 그리면 지우기만 하고 None: 틀 창은 보인 채 아무것도 그리지 않음)."""
        painter.setCompositionMode(QPainter.CompositionMode_Source)
        painter.fillRect(0, 0, width, height, Qt.transparent)
        if self._in_window or self.screens[index] != self._spec:
            return None
        place = self._overlays[index].geometry()     # 지역 → 전역은 이 창의 지금 자리 (모듈 설명)
        gx, gy = place.x(), place.y()
        for cx, cy, cw, ch in sr.catch_rects(self._rect):          # 마우스를 받는 자리만 알파 1 — 나머지는 투명해 클릭이 밑의 창으로
            painter.fillRect(cx - gx, cy - gy, cw, ch, INSIDE)
        return self._paint_frame(painter, (gx, gy), area)

    def _paint_frame(self, painter: QPainter, origin: Tuple[int, int], area: Optional[sr.Rect]) -> sr.Rect:
        """표시층·지우개 동그라미·두 겹 테두리·손잡이를 SourceOver로 그리고 origin(그릇 (0,0)의 전역 자리) 기준 틀 자리를 돌려줌.
        지우기·INSIDE 칠은 하지 않음(그릇마다 다름)."""
        gx, gy = origin
        x, y, w, h = self._rect
        lx, ly = x - gx, y - gy
        painter.setCompositionMode(QPainter.CompositionMode_SourceOver)
        self._layer.paint(painter, origin, self._rect, area)
        if self._ring is not None:
            painter.save()
            try:
                catch = QRegion()
                for cx, cy, cw, ch in sr.catch_rects(self._rect):      # 동그라미는 잡는 자리 밖으로 칠하지 않음 (칠한 화소가 클릭을 가로채지 않게)
                    catch = catch.united(QRegion(cx - gx, cy - gy, cw, ch))
                painter.setClipRegion(catch)
                markup.paint_eraser_ring(painter, self._ring, sm.ERASE_RADIUS[self._layer.style.width], (gx, gy))
            finally:
                painter.restore()
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QColor(255, 255, 255), 1))               # 두 겹 테두리: 가장자리 흰 줄 + 그 바로 안쪽 어두운 줄 (칠한 화소는 모두 잡는 자리 안)
        painter.drawRect(lx, ly, w - 1, h - 1)
        painter.setPen(QPen(EDGE_DARK, 1))
        painter.drawRect(lx + 1, ly + 1, w - 3, h - 3)
        half = HANDLE_SIZE // 2
        dark_half = half + 1
        for cx, cy in _handle_points((lx, ly, w, h)):
            painter.fillRect(cx - dark_half, cy - dark_half, HANDLE_SIZE + 2, HANDLE_SIZE + 2, EDGE_DARK)
            painter.fillRect(cx - half, cy - half, HANDLE_SIZE, HANDLE_SIZE, QColor(255, 255, 255))
        return (lx, ly, w, h)

    # 도구 줄 ---------------------------------------------------------------
    def _make_toolbar(self) -> None:
        bar = screenshot_toolbar.MarkToolbar(self._bar_space()[0])     # 따로 된 창이면 그 창, 창 안이면 플레이어 창
        bar.set_style(self._layer.style)
        bar.set_can_undo(self._layer.can_undo)
        bar.set_has_selection(self._layer.selected is not None)
        bar.toolChosen.connect(self._bar_tool)
        bar.colorChosen.connect(self._bar_color)
        bar.widthChosen.connect(self._bar_width)
        bar.undoRequested.connect(self._bar_undo)
        bar.deleteRequested.connect(self._bar_delete)
        bar.pointerEntered.connect(self._bar_pointer_entered)
        bar.resetRequested.connect(self._bar_reset)
        bar.dragPressed.connect(self._bar_drag)
        bar.saveRequested.connect(self._bar_save)
        bar.noteChanged.connect(self._bar_note_changed)
        bar.copyRequested.connect(self._bar_copy)
        bar.cancelRequested.connect(self._bar_cancel)
        if self._save_folder is not None:
            bar.set_save_folder(self._save_folder)
        self.styleChanged.connect(bar.set_style)
        self.undoChanged.connect(self._bar_can_undo)
        self.selectionChanged.connect(self._bar_selection)
        self._toolbar = bar
        for widget in [bar] + bar.findChildren(QWidget):      # 도구 줄 위의 누름도 틀을 깨움 — 단추는 누름을 자기가 받으므로 단추마다 (eventFilter)
            widget.installEventFilter(self)
        self._place_toolbar()
        bar.show()
        if self._in_window:
            self._raise_stack()     # 창 안 위젯 → 도구 줄 → 잠깐 글 차례로 플레이어 창의 자식들 맨 위

    def eventFilter(self, watched, event):
        """도구 줄(과 그 안 단추)의 마우스 누름 — 틀이 깨어 있지 않으면 틀도 깨움(activate). 다른 앱에서 돌아와 도구 단추를 누르면 OS는
        창을 활성으로 만들지만 _awake는 그대로라, 그다음 그림 도구 누름을 첫 누름(깨우기만)으로 삼켰음. 이벤트는 늘 그대로 단추로 감(False)."""
        try:
            if event.type() == QEvent.MouseButtonPress and not self._awake and not self._finished and not self._busy:
                self.activate()
        except BaseException:
            self._handler_failed("도구 줄을 누르다가 오류가 났습니다")
        return False


    def _place_toolbar(self) -> None:
        """크기 글을 맞추고 틀 너비에 맞춰 접은 뒤(fit_width — 여러 줄, 설계 §7.10) 도구 줄의 부모(_bar_target — 따로 된 창이면 틀이 있는 화면의
        틀 창, 창 안 그릇이면 플레이어 창) 안의 sm.toolbar_place 자리로 놓음(부모가 지금 것과 다르면 — 다른 화면·그릇 바뀜 — 잠깐 글과 함께 그
        부모로 옮김: reparent) → 떠 있는 잠깐 글을 그 옆에(place_note — 도구 줄은 글 때문에 움직이지 않음)."""
        bar = self._toolbar
        if bar is None or sip.isdeleted(bar) or not self._overlays:
            return
        target = self._bar_target()
        if target is None:              # 그릇이 이미 지워짐 — 놓지 않음
            return
        parent, (sw, sh), at = target
        if bar.parent() is not parent:
            bar.reparent(parent)        # setParent는 숨기므로 다시 보임 (잠깐 글도 함께)
        bar.set_hint(self.hint_text())
        bar.fit_width(self._rect[2])
        bar.move(*sm.toolbar_place(at[1], (bar.width(), bar.height()), (sw, sh), HINT_GAP))
        bar.place_note((sw, sh))
        self._bar_at = at
        self._bar_room = (sw, sh)

    def show_note(self, text: str, ms: int) -> None:
        """도구 줄 옆에 ms 동안 text (복사됨·저장됨·끌기 안내 — 틀이 다른 화면에 있어도 보이게). 도구 줄이 없으면(보이기 전·닫은 뒤)
        아무것도 안 함. 글은 도구 줄 밖의 따로 된 라벨이라 단추는 움직이지 않음 — 도구 줄의 noteChanged로 그 라벨만 놓음."""
        bar = self._toolbar
        if bar is not None and not sip.isdeleted(bar):
            bar.show_note(text, ms)

    def set_save_folder(self, folder: str) -> None:
        """저장 단추의 툴팁에 보일 저장 폴더 — 기억해 두고 도구 줄이 있으면 바로, 없으면 만들 때 넘김."""
        self._save_folder = folder
        bar = self._toolbar
        if bar is not None and not sip.isdeleted(bar):
            bar.set_save_folder(folder)

    def drag_source(self) -> QWidget:
        """끌기의 출발 위젯 — 도구 줄의 끌기 단추(누른 채 끌기가 시작되는 곳). 도구 줄이 없으면(보이기 전·닫은 뒤) RuntimeError."""
        bar = self._toolbar
        source = bar.findChild(QToolButton, DRAG_BUTTON) if bar is not None and not sip.isdeleted(bar) else None
        if source is None:
            raise RuntimeError("스크린샷 틀에 끌기 단추가 없습니다 (도구 줄이 아직 없거나 이미 닫힘)")
        return source

    @property
    def following(self) -> bool:
        """영상 그림을 따라가는 중인지 — 닻이 있고 그 뒤 사용자가 틀이나 표시를 바꾸지 않았음(바꿨다면 닻은 낡음)."""
        anchor = self._follow
        return anchor is not None and self._follow_still_valid(anchor)

    def _follow_still_valid(self, anchor: dict) -> bool:
        """닻을 잡은 뒤 따라가기가 놓은 그대로인가 — 틀·화면·표시·되돌리기 기록이 다르면 사용자가 바꾼 것(그리기·지우기·고치기·옮기기·크기·R·되돌리기 …)."""
        return (self._spec, self._rect) == anchor["result"] and self._layer.snapshot() == anchor["result_snapshot"]

    def follow_picture(self, old: sr.Edges, new: sr.Edges) -> None:
        """보이는 영상 그림이 old → new로 바뀜 — 틀(map_rect 뒤 move_across)과 모든 표시 점을 같은 사상으로 따라가게 함(굵기·글자 크기 그대로).
        닻: 따라가기를 시작할 때(또는 사용자가 틀·표시를 바꾼 뒤)의 그림 old·틀·표시를 잡고, 이어지는 바뀜은 늘 닻에서 계산. 진행 중인 획·편집·끌기는
        마지막 자리에서 먼저 끝내고 떠 있는 문구 메뉴는 닫음. 끝난 틀·바쁜 틀은 아무것도 안 함. 숨은(away) 틀도 자리는 바뀜.
        다시 그리기(설계 §7.10 — 모듈 설명): 창 안의 틀 자리가 마지막 그림과 다른 창(틀이 든 창, 화면이 바뀌었으면 틀이 떠난 창도)은 같은
        차례에 바로 그림(동기 repaint), 나머지는 다음 차례(update). Mac은 창 크기를 바꾸는 동안 틀 창에 그리기를 주지 않아(따라가기 33·66번에
        그리기 1번) 다음 차례로 미루면 틀이 13~20pt 넘게 늦음. 단 플레이어 창의 왼쪽 위가 지난 따라가기(처음은 틀을 보일 때)와 달라졌고 붙인
        창(attached_overlay)에 든 틀이 그 창에 머문 채 옮겨지기만 하면(그림 크기 그대로 — sr.same_size) 다음 차례이고 도구 줄도 그대로: 플레이어
        창의 옮김(→ 여기)이 먼저 오고 창 서버가 붙인 창을 그 뒤에 함께 옮기므로 지금 그리거나 놓으면 옮긴 만큼 밀려 보임(진짜 빠른 끌기 실측 —
        아래로 87pt 세 프레임; 끄는 동안 6~11pt 엇갈림; 도구 줄은 검토 I-1). 플레이어 창이 그대로면(그림만 같은 크기로 옮겨짐 — 오른쪽 가장자리
        끌기) 창 서버가 옮기지 않으므로 바로 그림(검토 I-2). 창 서버가 창을 옮기지 않거나(화면 위로) 되돌리면 창의 옮김 다음 차례 확인
        (_overlay_moved)·settle이 바로 그리고 도구 줄을 놓음. 붙었는지는 그리는 때의 상태 — 부른 쪽(player_screenshot)은
        이 뒤에 set_attached를 부르므로 이번에 플레이어 화면으로 넘어온 틀은 아직 안 붙은 창이라 바로 그림.
        이벤트 처리기(타이머)에서 불리므로 예외는 _handler_failed."""
        if self._finished or self._busy:
            return
        try:
            self._finish_missed_release()
            self._close_phrase_ui()
            anchor = self._follow
            if anchor is None or not self._follow_still_valid(anchor):
                marks, history = self._layer.snapshot()
                anchor = self._follow = {"old": old, "rect": self._rect, "snapshot": (marks, history)}
            left = self._screen_index(self._spec)
            spot = self._parent_spot()
            window_moved, self._parent_at = spot != self._parent_at, spot
            self._layer.restore_mapped(anchor["snapshot"], lambda x, y: sr.map_point((x, y), anchor["old"], new))
            self._spec, self._rect = sr.move_across(sr.map_rect(anchor["rect"], anchor["old"], new), 0, 0, self._spec, self.screens)
            anchor["result"] = (self._spec, self._rect)
            anchor["result_snapshot"] = self._layer.snapshot()
            self._emit_layer_state()
            holder = self._screen_index(self._spec)
            carried = (window_moved and holder == left and sr.same_size(old, new)
                       and self.attached_overlay is self._overlays[holder])
            self._frame_changed(now=not carried, keep_bar=carried)
        except Exception:
            self._handler_failed("영상 그림을 따라 틀을 옮기다가 오류가 났습니다")

    def _frame_changed(self, now: bool = False, keep_bar: bool = False) -> None:
        """틀의 자리·크기·화면이 바뀜 — 도구 줄을 다시 놓고, 새 틀 밖이 된 지우개 동그라미는 거두고, 모든 창을 다시 그림: now면 창 안의 틀
        자리가 마지막 그림과 다른 창(_stale)은 같은 차례에 바로(동기 repaint — 도구 줄도 같은 그림에), 나머지는 다음 차례(update).
        keep_bar면 도구 줄을 그대로 둠 — 창 서버가 붙인 틀 창을 플레이어 창과 함께 옮길 따라가기(follow_picture의 carried): 아직 옮기기 전의
        창 자리로 놓으면 옮긴 뒤 옮긴 만큼 틀에서 떨어짐. 창 안의 틀 자리가 달라졌으면 창이 옮겨진 다음 차례 확인(_catch_up)·settle이 놓음.
        맨 앞에서 그릇을 다시 고름(_choose_holder — 누르는 중이면 틀이 창 밖·다른 화면으로 나간 그 순간에 따로 된 창으로). 창 안이면
        (설계 §7.11.4): 도구 줄 → 동그라미 → 창 안 위젯의 자리·마스크(_fit_host — 바뀌었으면 그 안에서 update; 플레이어 창이 옮겨지기만 하면
        창 안 자리가 그대로라 아무것도 안 함), 틀 창은 틀을 그려 둔 것(_stale — 막 창 안으로 바뀐 뒤; 틀이 떠나온 다른 화면의 창도)만 다음
        그림에서 지움(update — 창 안 위젯의 update 뒤에 청함: 새 그릇이 먼저 그리고 옛 그릇은 그 뒤에 비움. 같은 차례에 바로(repaint) 지우면
        창 안 위젯이 그리기 전 한 프레임 틀이 사라짐). now와 상관없이 창 안에서는 모두 다음 그림(창 안 위젯은 영상과 한 그림), 따라가기마다
        화면 크기의 투명 창을 다시 그리지 않음."""
        materials = self._choose_holder()
        if not keep_bar:
            self._place_toolbar()
        ring = self._ring       # 거두기 전 값 — 창 안이면 동그라미가 있었는지로 다시 그릴지 정함
        if ring is not None and self._ring_at(ring) is None:
            self._ring = None   # 새 틀 밖이 된 지우개 동그라미는 거둠 (두 그릇 모두)
        if self._in_window:
            host = self._live_host()
            if not self._fit_host(materials) and ring is not None and host is not None:
                host.update()       # 동그라미는 포인터의 전역 자리 — 창과 함께 옮겨진 틀(자리·마스크 그대로)에서도 위젯 안 자리가 달라졌거나 방금 거뒀음
            for index in sorted(self._stale()):
                self._overlays[index].update()
            return
        stale = self._stale() if now else set()
        for index, overlay in enumerate(self._overlays):
            if not sip.isdeleted(overlay):
                if index in stale:
                    overlay.repaint()
                else:
                    overlay.update()

    # 도구 줄의 신호 — 신호 슬롯이라 예외를 내보내지 않음(_handler_failed: 알리고 취소)
    def _bar_tool(self, tool: str) -> None:
        try:
            self.set_tool(tool)
        except BaseException:
            self._handler_failed("도구 줄의 도구 단추를 처리하다가 오류가 났습니다")

    def _bar_color(self, color: str) -> None:
        try:
            self.set_color(color)
        except BaseException:
            self._handler_failed("도구 줄의 색 단추를 처리하다가 오류가 났습니다")

    def _bar_width(self, width: int) -> None:
        try:
            self.set_width(width)
        except BaseException:
            self._handler_failed("도구 줄의 굵기 단추를 처리하다가 오류가 났습니다")

    def _bar_undo(self) -> None:
        try:
            self.undo()
        except BaseException:
            self._handler_failed("도구 줄의 되돌리기 단추를 처리하다가 오류가 났습니다")

    def _bar_delete(self) -> None:
        try:
            self.delete_selected()
        except BaseException:
            self._handler_failed("도구 줄의 지우기 단추를 처리하다가 오류가 났습니다")

    def _bar_pointer_entered(self) -> None:
        """포인터가 도구 줄 위로 — 지우개 동그라미를 거둠 (도구 줄이 움직임을 삼켜 틀 창은 그 뒤 움직임을 못 받음)."""
        try:
            self._set_ring(None)
        except BaseException:
            self._handler_failed("도구 줄에 들어온 포인터를 처리하다가 오류가 났습니다")

    def _bar_can_undo(self, can_undo: bool) -> None:
        """undoChanged → 되돌리기 단추의 켜짐."""
        try:
            bar = self._toolbar
            if bar is not None and not sip.isdeleted(bar):
                bar.set_can_undo(can_undo)
        except BaseException:
            self._handler_failed("도구 줄의 되돌리기 단추를 맞추다가 오류가 났습니다")

    def _bar_selection(self, selected) -> None:
        """selectionChanged → 휴지통 단추의 켜짐."""
        try:
            bar = self._toolbar
            if bar is not None and not sip.isdeleted(bar):
                bar.set_has_selection(selected is not None)
        except BaseException:
            self._handler_failed("도구 줄의 지우기 단추를 맞추다가 오류가 났습니다")

    def _bar_reset(self) -> None:
        try:
            self.request_reset()
        except BaseException:
            self._handler_failed("도구 줄의 영상에 맞춤 단추를 처리하다가 오류가 났습니다")

    def _bar_drag(self) -> None:
        """끌기 단추를 누름 — 누르는 순간 끌기를 청함 (끌기는 단추가 눌린 채 시작해야 함)."""
        try:
            self.request_drag()
        except BaseException:
            self._handler_failed("도구 줄의 끌기 단추를 처리하다가 오류가 났습니다")

    def _bar_save(self) -> None:
        try:
            self.request_save()
        except BaseException:
            self._handler_failed("도구 줄의 저장 단추를 처리하다가 오류가 났습니다")

    def _bar_note_changed(self) -> None:
        """잠깐 글이 뜨거나 끝남 — 그 글을 도구 줄 옆에 놓음 (_place_toolbar — 도구 줄 자신의 폭·자리는 그대로)."""
        try:
            self._place_toolbar()
        except BaseException:
            self._handler_failed("도구 줄의 글이 바뀐 뒤 도구 줄을 다시 놓다가 오류가 났습니다")

    def _bar_copy(self) -> None:
        try:
            self.request_copy()
        except BaseException:
            self._handler_failed("도구 줄의 복사 단추를 처리하다가 오류가 났습니다")

    def _bar_cancel(self) -> None:
        try:
            self.request_cancel()
        except BaseException:
            self._handler_failed("도구 줄의 취소 단추를 처리하다가 오류가 났습니다")
