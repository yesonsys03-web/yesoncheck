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

파일 나누기 (2026-12-21 — 코드는 옮기기만, 동작 그대로): ScreenshotFrame(이 모듈)은 신호·__init__·읽기 속성, 틀 열기·보이기·숨기기·비움·닫기,
취소·복사·저장·끌기 요청, 도구·색·굵기·되돌리기·지우기, 잠깐 글·저장 폴더·끌기 단추. 나머지는 부모 믹스인 다섯 —
screenshot_frame_holder(FrameHolderMixin — 창 안/따로 된 창 고르기·그릇 이름·영상 따라가기)·screenshot_frame_layer(FrameLayerMixin —
Mac 창 붙이기·떼기, 제자리 그리기·따라잡기)·screenshot_frame_watch(FrameWatchMixin — 화면·포커스·앱 상태 살피기, 처리기 실패 알림)·
screenshot_frame_input(FrameInputMixin — 누름·움직임·놓음·키, 지우개 동그라미, 수정 문구 메뉴)·screenshot_frame_paint(FramePaintMixin —
틀·표시 그리기, 도구 줄 만들기·놓기·신호 처리); 여러 파일이 함께 쓰는 상수·모듈 수준 도우미·_FrameOverlay는 잎 모듈
screenshot_frame_common. 믹스인 규칙: 믹스인은 QObject가 아님(신호·__init__은 여기), 같은 이름의 메서드를 두 곳에 두지 않음(MRO가 가림),
믹스인·잎 모듈은 이 모듈을 모듈 수준에서 import하지 않음(순환). 옛 이름(`screenshot_frame.<상수·도우미·_FrameOverlay>`와 모듈 전역
error_window·sys·QInputDialog …)은 여기서 다시 내보내 그대로 읽힘 — 시험이 모듈 전역을 바꿔 끼울 때는 그 이름을 읽는 모듈 모두에서
(tests/shot_frame_patch.patch_frame_global).
"""

import sys     # 다시 내보내기만 함 (이 모듈은 안 씀): 나누기 전 모듈 전역 — 시험이 screenshot_frame.sys를 읽고 바꿔 끼움
from typing import Callable, List, Optional, Sequence, Tuple, Union

from PyQt5 import sip
from PyQt5.QtCore import QObject, Qt, pyqtSignal
from PyQt5.QtGui import QGuiApplication
from PyQt5.QtWidgets import QApplication, QDialog, QMenu, QToolButton, QWidget

from yesoncheck import screenshot_marks as sm
from yesoncheck import screenshot_markup as markup
from yesoncheck import screenshot_rules as sr
from yesoncheck import screenshot_toolbar
from yesoncheck.screenshot_window_host import WindowHost
from yesoncheck.screenshot_frame_common import AWAY_REASONS, DRAG_BUTTON, LOG_PREFIX, _FrameOverlay, _hide_overlay, _modal_open, uses_mac_window_layer
# ScreenshotFrame의 부모 믹스인 (그릇 고르기·따라가기, Mac 창 붙이기·따라잡기, 앱 신호 살피기, 입력, 그리기·도구 줄)
from yesoncheck.screenshot_frame_holder import FrameHolderMixin
from yesoncheck.screenshot_frame_input import FrameInputMixin
from yesoncheck.screenshot_frame_layer import FrameLayerMixin
from yesoncheck.screenshot_frame_paint import FramePaintMixin
from yesoncheck.screenshot_frame_watch import FrameWatchMixin
# 다시 내보내기만 함 (이 모듈은 안 씀): 나누기 전 모듈 전역·공용 이름 — 바깥 코드·시험의 `screenshot_frame.<이름>`이 같은 객체로 돌게.
# 시험이 바꿔 끼우는 모듈 전역(error_window·sys·QInputDialog·uses_mac_window_layer·mac_window_layer·window_screen)은 그 이름을 읽는 모듈
# 모두에서 바꿔야 닿음 — tests/shot_frame_patch.patch_frame_global
from PyQt5.QtWidgets import QInputDialog
from yesoncheck import error_window
from yesoncheck import mac_window_layer
from yesoncheck import ui_text
from yesoncheck.screenshot_frame_common import (
    COPY_KEYS,
    COPY_TEXTS,
    CUSTOM_PHRASE,
    DELETE_KEYS,
    EDGE_DARK,
    ERASER_KEYS,
    ERASER_TEXTS,
    HANDLE_SIZE,
    HINT_GAP,
    INSIDE,
    LAYER_FAILED_TEXT,
    PENCIL_KEYS,
    PENCIL_TEXTS,
    RESET_KEYS,
    RESET_TEXTS,
    TOOL_KEYS,
    _handle_points,
    window_screen,
)


class ScreenshotFrame(FrameHolderMixin, FrameLayerMixin, FrameWatchMixin, FrameInputMixin, FramePaintMixin, QObject):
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

    # 취소·찍기 요청 --------------------------------------------------------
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

    # 도구 줄 ---------------------------------------------------------------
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
