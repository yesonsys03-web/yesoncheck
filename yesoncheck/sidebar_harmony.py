"""사이드바 우클릭 '하모니로 씬 열기 ▸' 믹스인 (SidebarHarmonyMixin) — Mov·Seq·All 메뉴의 '다른 앱으로 열기' 무리 바로 아래 한 줄
(sidebar_open_with._add_open_with_actions 끝에서 `_add_harmony_actions`):

  하모니로 씬 열기 ▸   Harmony 24 Premium      그 PC에서 찾은 하모니마다 (harmony_apps — 메뉴를 만들 때마다 찾음, 로컬 폴더 몇 개)
                      Harmony 27 Premium      툴팁: `환경 / job / 씬` + 앱 경로 (씬 후보가 여럿이면 '씬 후보 n개 — 누른 뒤 고릅니다')
  또는 꺼진 한 줄 + 툴팁 사유: '— 하모니가 없습니다'(찾아본 곳) · '— 하모니를 찾아보지 못했습니다'(예외 — 기록에 트레이스백) ·
  '— 하나만 고르세요' · '— 하모니 씬 아님'(작품 목록 항목이 scene-*/frames 밖) · '— 씬 찾는 중…' · '— 하모니 씬을 찾지 못함'
  (어디서 어떤 이름을, 또는 찾기 자체의 실패 사유). 메뉴를 만드는 동안 모달·데이터베이스 뿌리 풀기(Windows는 PowerShell)는 없음.

연결(harmony_scene.link_for): 경로가 `…/<job>/scene-<씬>/frames/` 바로 안이면 곧바로(글자 처리 — 디스크를 읽지 않음). 아니면 작품
목록(job) 항목은 '하모니 씬 아님', 폴더 열기·끌어다 놓기 항목은 이름 열쇠로 이 창이 기억한 표(데이터베이스 전체의 이름 → 씬)에서.
창을 열 때 받은 파일(Finder 더블클릭·다음으로 열기·새 창 — `list_opened_video`)과 '이 PC의 작품' 목록(`load_videos_from_folder(quiet=True)`)은
이름으로 찾지 않음(스펙 §5.2 — 창마다 데이터베이스 전체를 훑지 않게): 그 둘이 넣기 전에 `_harmony_skip_name_search`로 알리고(Mov 목록을
비우면 잊음) 메뉴는 '하모니 씬 아님' + 그 사실의 툴팁.

뒤에서 찾기(harmony_scene_search.SceneSearch — 창마다 하나): Mov·Seq 목록이 바뀌면(rowsInserted·modelReset) START_DELAY_S 뒤 한 번
`_harmony_start_if_needed` — 이름 찾기 항목이 있고 하모니가 있고 표에도 '이 목록에서 훑었는데 없던 이름'에도 없는 열쇠가 있을 때만 시작
(찾는 중이면 찾을 열쇠·폴더만 새 목록 것으로). Mov 목록이 비워지면(modelAboutToBeReset) 새 목록 — 없던 이름·찾기 실패를
잊고 찾는 중이면 찾을 열쇠를 비움(Seq만 다시 채워질 때는 새 목록이 아님). 찾는 동안 SEARCH_TICK_MS마다 GUI 틱이 바쁨 표지 `_harmony_busy`(재생 ∨ 슬라이더 누름 ∨ 재생 위치가
idle_rule.IDLE_S 안에 바뀜 ∨ 사이드바 썸네일을 만드는 중 — 영상을 여는 중은 open_file 맨 앞의 `_harmony_search_pause` — 연 뒤 IDLE_S까지,
재생을 시작하면 play_video가 곧바로 `_harmony_busy = True` — 다음 틱 전에도)를 갱신하고 결과를
받음. 찾기 스레드가 부르는 busy 콜백은 이 값만 읽음(Qt 위젯·재생 캡처를 건드리지 않음). 시작·끝은 기록(stdout), 실패는 기록(stderr —
트레이스백째)과 메뉴 툴팁 — 창·배지 없음. 읽지 못한 폴더가 있는 결과는 옛 표와 합치고(그곳의 옛 연결은 남김 — merge_unreadable) 못 찾은
이름을 '훑었는데 없던 이름'으로 굳히지 않으며, 못 찾음 툴팁에 읽지 못한 폴더 수. 창을 닫으면(`_harmony_close`) 멈춤(기다리지 않음 — 데몬 스레드).

씬 버전(2026-12-10 — 사용자 요청 '하모니에서 오픈할 때처럼 씬 버전 선택', 보이는 글은 하모니 열기 창과 똑같이): 씬 하나로 이어진
항목이면 하모니마다 하위 메뉴 —

  Harmony 24 Premium ▸  ✓ Current Version      (체크 — 하모니의 기본 고름, 누르면 `-version` 없이 = 지금까지의 열기)
                          17 take_c *          (씬의 버전들, 번호 큰 것부터 `<번호> <이름>`·이름이 비면 번호만, 현재 버전 끝 ` *` — 구분선 없음)
                          16 take_b
                          …

버전 목록은 GUI 스레드에서 읽지 않음: '하모니로 씬 열기' 칸이 열릴 때(aboutToShow — 메뉴 하나에 한 번, 메뉴를 열 때마다 새로) 뒤 스레드가
`db_root` → `read_scene_versions`(**찾은 하모니 중 첫 것 = 가장 낮은 버전의 dbu로 한 번** — 모든 하모니 줄을 채움, 2.5.0과 같음; 사용자 PC
실측: Harmony 24의 dbu는 4.5초, 다른 하모니는 0.5~0.7초)를 읽어 `_VersionRead`(Qt 객체 없음)에 두고, GUI 틱(VERSIONS_TICK_MS)이
받아 기록하고 그 읽기를 기다리는 메뉴(`_VersionView` — 같은 dbu·씬의 읽기가 도는 중에 연 메뉴는 새로 띄우지 않고 거기 붙음)마다, 아직
있으면(닫힘(aboutToHide)·지워짐(sip.isdeleted)·창 닫힘이 아니면) Current Version 아래의 꺼진 '버전 읽는 중…'을 버전들로 바꿈(메뉴가 열려
있어도). 실패는 그 자리에 꺼진 '버전을 읽지 못함' + 툴팁(사유 = `harmony_scene.failure_reason` — 예외 글의 첫 줄, 0 아닌 종료면 종료 코드·
stderr의 마지막 말; Mac에서 dbu가 0 아닌 코드로 끝났으면 로컬 네트워크 안내, DLL 검색 경로를 되돌리지 못했으면 다시 켜라는 안내 — 둘 다
지금 언어), 트레이스백은 기록(stderr) — 창 없음, Current Version은 그대로. 그 하나로 읽기가 실패하면(예: Apple Silicon Mac의 Harmony 20 dbu가
데이터베이스에 연결하지 못함, 2026-12-11) 첫 하모니 줄만 실패 줄이 되고 다른 하모니 줄은 '버전 읽는 중…'인 채 자기 dbu로 다시 읽음 — 그 줄이 열려
있으면(aboutToShow~aboutToHide) 곧바로, 아니면 그 줄을 열 때(부하를 늘리지 않게 열려 있거나 새로 여는 줄만; 메뉴가 닫힌 뒤에는 다시 읽지 않음). 이름 찾기가 여러 씬을 찾은 항목(씬을 고르기 전에는
버전을 모름)은 하위 메뉴 없이 지금처럼 하모니 줄이 바로 동작. 버전을 고르면 `launch_scene(…, version=<번호>)`(번호만 — 하모니는 이름을
주면 말없이 현재 버전을 엶).

누르면(`_open_harmony_scene`): 하모니가 아직 있는지 → 데이터베이스 뿌리 → job 표(dbu — 창마다 한 번 읽고, 후보 job이 표에 없으면 한 번
더) → 씬 후보가 여럿이면 고르기 창(고르지 않으면 열지 않음) → 열기 전 확인(prepare_open) → 띄우기(harmony_apps.launch_scene — 고칠 수
있게, 한 번에 한 씬). 실패는 트레이스백째 오류 창(error_window).

단축키 H(한글 자판 ㅗ — 2026-12-10, 사용자 요청 '씬 선택하고 H 누르면 커런트버전으로', 어느 하모니는 사용자 결정 '마지막으로 고른 하모니'):
키는 player_menus.HARMONY_KEY_SHORTCUT(run_key_shortcut의 규칙 — 수식 키 없이·자동 반복 삼킴)이 `_harmony_open_for_key`로 넘김. 지금 탭에서
고른 항목 하나를 메뉴와 같은 판정(`_harmony_target`)으로 보고, 열 수 있으면 H가 쓸 하모니(`_harmony_key_app` — 메뉴에서 마지막으로 연
하모니, 이 PC의 prefs.json `harmony_last_app`; 없거나 없어졌으면 가장 높은 버전)로 `_open_harmony_scene`(version 없음 = Current Version),
아니면 메뉴의 꺼진 줄과 같은 글(+ 툴팁 사유)을 안내 창으로. 메뉴에서 하모니를 누르면(`_harmony_open_from_menu`) 그 하모니를 기억하고
(실패는 기록만), 메뉴의 그 하모니 줄 끝에 ` (H)`.

시험이 바꿔치기하는 이름은 그 모듈의 속성으로 부름 (harmony_apps.find_harmony_apps·launch_scene, harmony_scene.read_job_table·db_root·
read_scene_versions, harmony_scene_search.SceneSearch, threading.Thread), START_DELAY_S도 부를 때 읽음. player_sidebar·player_base를 모듈
수준에서 import하지 않음 (순환).
"""

import os
import sys
import threading
import time
import traceback

import cv2
from PyQt5 import sip
from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtWidgets import QApplication, QInputDialog, QMessageBox

from yesoncheck import (error_window, harmony_apps, harmony_scene, harmony_scene_search, idle_rule, open_with, sequence_scan, ui_text,
                       video_list)
from yesoncheck.user_files import UserFileError

KEY_MARK = " (H)"  # 메뉴에서 단축키 H가 쓸 하모니 줄 끝 (기존 메뉴의 `파일 복사 (C)` 꼴)
START_DELAY_S = 1.0  # 목록이 바뀐 뒤 찾기를 시작하기까지 (그사이 또 바뀌면 다시 셈)
SEARCH_TICK_MS = 100  # 찾는 동안 바쁨 표지를 갱신하고 결과를 보는 간격
VERSIONS_TICK_MS = 50  # 씬 버전 읽기가 도는 동안 결과를 보는 간격 (GUI 스레드)
LOG_PREFIX = "[하모니]"
FAILURES = (OSError, RuntimeError, ValueError)  # 하모니 찾기·누를 때의 실패 (HarmonySceneError·DbuError는 RuntimeError)
WHERE_LIST_CHANGED = "(목록이 바뀜)"  # 찾는 중에 새 목록이 뜬 뒤 아직 그 목록의 열쇠를 넘기지 않았을 때 기록 줄의 '— <폴더>' 자리
# Mac에서 dbu가 돌고 0이 아닌 코드로 끝났을 때 오류 창 맨 앞 — 오류 창은 한국어(프로젝트 규칙), 버전 실패 툴팁은 같은 키의 지금 언어 글
LOCAL_NETWORK_HINT = ui_text.korean("harmony.local_network.tip")
DLL_RESTART_HINT = ui_text.korean("harmony.dll_restart.tip")  # DLL 검색 경로를 되돌리지 못함 (오류 창 — 툴팁은 같은 키의 지금 언어 글)


def _entry_path(entry):
    """메뉴에 넘긴 항목 (종류, 값) → 경로 (시퀀스는 가상 경로 `<폴더>/<base>.seq`)."""
    kind, value = entry
    return value if kind == "mov" else value.identity


class _VersionView:
    """버전 읽기를 기다리는 줄들의 묶음 — GUI 스레드만 만짐. 공용 view(가장 낮은 하모니의 dbu로 읽음)는 모든 하모니 줄을 들고, 그 읽기가
    실패하면 다른 하모니마다의 view(fallbacks — 자기 dbu로, 줄 하나)가 다시 읽을 수 있게 됨(armed)."""

    def __init__(self, ref, dbu, platform, entry, link):
        self.ref, self.dbu, self.platform, self.entry, self.link = ref, dbu, platform, entry, link
        self.rows = []  # [(하모니, 그 하위 메뉴, '버전 읽는 중…' 줄)]
        self.started = False  # 이 view의 읽기를 시작했거나 도는 읽기에 붙음
        self.fallbacks = []  # 공용 view만: 다른 하모니의 view들 (공용 읽기가 실패하면 자기 dbu로 다시 읽음)
        self.armed = False  # fallback view만: 공용 읽기가 실패해 자기 dbu로 읽어도 됨
        self.opened = False  # fallback view만: 그 줄이 지금 열려 있음 (그 줄의 aboutToShow~aboutToHide)
        self.dropped = False  # 메뉴가 닫혔거나 창이 닫힘 — 결과를 놓지 않음 (기록은 읽기마다 한 줄)


def _full_output_text(exc):
    """기록에 남길 dbu 출력 전체(오류 글에는 앞 줄만 들어감) — DbuError는 stdout·stderr, 출력을 들고 온 HarmonySceneError는 그 출력, 그 밖은 ""."""
    if isinstance(exc, harmony_scene.DbuError):
        return f"dbu 출력 전체 — 종료 코드 {exc.returncode}\nstdout:\n{exc.stdout}\nstderr:\n{exc.stderr}"
    if isinstance(exc, harmony_scene.HarmonySceneError) and exc.full_output:
        return f"dbu 출력 전체:\n{exc.full_output}"
    return ""


class _VersionRead:
    """dbu 읽기 하나 — 뒤 스레드는 result·error·exc·done만 씀(Qt 객체를 건드리지 않음), views(기다리는 메뉴들)는 GUI 스레드만."""

    def __init__(self, ref, dbu, platform):
        self.ref, self.dbu, self.platform = ref, dbu, platform
        self.views = []
        self.done = threading.Event()
        self.result = None  # harmony_scene.SceneVersions
        self.error = None  # 트레이스백 글
        self.exc = None


def _read_versions(read):
    """뒤 스레드: 데이터베이스 뿌리 → 씬 버전 목록·현재 버전(dbu 두 번). 어떤 실패든 트레이스백째 read에 두고 done — '읽는 중'에 머물지 않게."""
    try:
        root = harmony_scene.db_root(read.platform)
        read.result = harmony_scene.read_scene_versions(read.dbu, root, read.ref)
    except Exception as exc:  # noqa: BLE001 — 스레드 밖으로 낼 곳이 없음: 메뉴 줄·툴팁·기록(stderr)으로 그대로 보임
        read.error = traceback.format_exc()
        read.exc = exc
    finally:
        read.done.set()


class SidebarHarmonyMixin:
    """VideoPlayer 사이드바 메뉴의 '하모니로 씬 열기' 줄과 뒤에서 씬 찾기 (모듈 설명)."""

    def _init_harmony_search(self):
        """상태·타이머를 만들고 Mov·Seq 목록 변화에 잇기 (VideoPlayerBase.initUI가 _init_all_tab_hooks 다음에 부름)."""
        self._harmony_table = None  # 열쇠 → (SceneRef, …) — 마지막으로 다 훑은 데이터베이스 전체 표 (창이 끝날 때까지)
        self._harmony_root = None  # 그 표를 훑은 데이터베이스 뿌리 (툴팁)
        self._harmony_unreadable = 0  # 그 표를 만든 훑기에서 읽지 못한 폴더 수 (못 찾음 툴팁 — 사유는 기록에)
        self._harmony_missed = set()  # 이 목록에서 훑었는데 없던 열쇠 — 그 이름 때문에 다시 훑지 않음
        self._harmony_unsearched = []  # 이름으로 찾지 않는 곳 — 창을 열 때 받은 파일·이 PC의 작품 폴더(그 아래) (Mov 목록을 비우면 잊음)
        self._harmony_failure = None  # 이 목록에서 찾기 자체가 실패한 사유 (harmony_scene.failure_reason — 툴팁)
        self._harmony_search = None
        self._harmony_where = ""  # 기록 줄의 '— <폴더>' (지금 목록)
        self._harmony_last_keys = frozenset()  # 마지막으로 찾기·기억한 표 기록에 쓴 열쇠 (같은 목록의 되풀이 기록을 막음)
        self._harmony_busy = False  # 찾기 스레드가 읽는 바쁨 표지 — GUI 스레드만 씀
        self._harmony_moved_at = 0.0  # time.monotonic()
        self._harmony_opening = False  # open_file이 열기를 시작함 — 연 뒤 첫 바쁨 갱신이 그때를 '움직임'으로 적고 내림
        self._harmony_last_pos = None  # 앞 틱에서 읽은 재생 캡처 위치
        self._harmony_job_table = None  # dbu로 읽은 job → 환경 표 (harmony_scene.JobTable)
        self._harmony_version_reads = []  # 뒤에서 도는 씬 버전 읽기 (_VersionRead) — 끝나면 버전 틱이 받음
        self._harmony_deferral_logged = False  # Mac: 공유 설정을 읽는 중이라 미뤘다는 기록 줄을 이번 읽는 기간에 냈는지
        self._harmony_closed = False
        self._harmony_start_timer = QTimer(self)
        self._harmony_start_timer.setSingleShot(True)
        self._harmony_start_timer.timeout.connect(self._harmony_start_if_needed)
        self._harmony_tick_timer = QTimer(self)
        self._harmony_tick_timer.setInterval(SEARCH_TICK_MS)
        self._harmony_tick_timer.timeout.connect(self._harmony_tick)
        self._harmony_versions_timer = QTimer(self)
        self._harmony_versions_timer.setInterval(VERSIONS_TICK_MS)
        self._harmony_versions_timer.timeout.connect(self._harmony_versions_tick)
        for model in (self.sidebar.model(), self.seq_sidebar.model()):
            model.rowsInserted.connect(self._harmony_list_changed)
            model.modelReset.connect(self._harmony_list_changed)
        self.sidebar.model().modelAboutToBeReset.connect(self._harmony_forget_list)  # Mov만 — Seq만 다시 채우는 것은 새 목록이 아님

    # ---------------------------------------------------------------- 목록 → 찾기

    def _harmony_list_changed(self, *_args):
        """목록을 넣는 동안 몇 번이 와도 마지막 변화의 START_DELAY_S 뒤 한 번."""
        if not self._harmony_closed:
            self._harmony_start_timer.start(int(START_DELAY_S * 1000))

    def _harmony_forget_list(self):
        """Mov 목록을 비움 = 새 목록: 이 목록에서 없던 이름·찾기 실패를 잊음 (기억한 표는 그대로). 찾는 중이면 찾을 열쇠를 비움 — 옛 목록의
        이름이 새 목록의 '훑었는데 없던 이름'이 되지 않게 (새 목록의 열쇠는 시작 타이머가 넘김; 이름으로 찾을 항목이 없는 목록이면 빈 채)."""
        self._harmony_missed.clear()
        self._harmony_unsearched.clear()
        self._harmony_failure = None
        self._harmony_last_keys = frozenset()  # 새 목록은 기억한 표로 이어도 기록 한 줄
        if self._harmony_search is not None:
            self._harmony_search.set_keys(())
            self._harmony_where = WHERE_LIST_CHANGED

    def _harmony_from_job_list(self, path):
        """path가 작품 목록(job)으로 넣은 곳 아래인지 — 그런 항목은 이름으로 찾지 않음."""
        return any(source.kind == "job" and video_list.is_under(path, source.folder) for source in self._sidebar_sources)

    def _harmony_skip_name_search(self, place):
        """place(파일 또는 폴더 — 그 아래까지)의 항목은 이름으로 찾지 않음. 목록에 넣기 **전에** 부름(넣은 뒤면 시작 타이머가 먼저 돌 수 있음):
        `list_opened_video`(창을 열 때 받은 파일)·`load_videos_from_folder(quiet=True)`(이 PC의 작품 — 목록을 비운 뒤)."""
        self._harmony_unsearched.append(place)

    def _harmony_name_search_skipped(self, path):
        return any(video_list.is_under(path, place) for place in self._harmony_unsearched)

    def _harmony_name_items(self):
        """이름으로 찾을 항목(경로 규칙에 안 맞고 작품 목록·이름으로 찾지 않는 곳 밖)의 (열쇠 모음, 부모 폴더들 — 목록 차례, 겹침 없이). Mov 다음 Seq."""
        item_paths = [self.sidebar.item(i).data(Qt.UserRole) for i in range(self.sidebar.count())]
        item_paths += [self.seq_sidebar.item(i).data(Qt.UserRole).identity for i in range(self.seq_sidebar.count())]
        keys, folders = set(), []
        for path in item_paths:
            if (harmony_scene.scene_from_path(path) is not None or self._harmony_from_job_list(path)
                    or self._harmony_name_search_skipped(path)):
                continue
            keys.add(harmony_scene.item_key(path))
            folder = os.path.dirname(path)
            if folder not in folders:
                folders.append(folder)
        return frozenset(keys), folders

    def _harmony_start_if_needed(self):
        """시작 타이머: 표·이 목록에서 없던 이름에 없는 열쇠가 있으면 찾기 시작 (찾는 중이면 열쇠·폴더만 바꿈 — 모듈 설명)."""
        if self._harmony_closed:
            return
        keys, folders = self._harmony_name_items()
        if not keys:
            return
        if sys.platform == "darwin" and getattr(self, "shared_config_loading", False):
            # Mac: 공유 위치 변환(`/usadata2` → `/System/Volumes/Data/mnt/usadata2`)은 공유 설정을 읽은 뒤에야 생김 — 그 전에 찾으면 모든 씬
            # 링크가 끊겨 '읽을 것 없음'으로 굳음. 다 읽으면 `_on_shared_config_loaded`가 `_harmony_list_changed`로 다시 시작함 (Windows는 해당 없음)
            if not self._harmony_deferral_logged:
                self._harmony_deferral_logged = True
                print(f"{LOG_PREFIX} 공유 설정을 읽는 중이라 씬 찾기를 미룸 — 다 읽은 뒤 시작", flush=True)
            return
        self._harmony_deferral_logged = False  # 다음에 읽는 기간에는 다시 한 줄
        try:
            apps = harmony_apps.find_harmony_apps(sys.platform)
        except FAILURES:
            print(f"{LOG_PREFIX} 하모니를 찾아보지 못해 씬 찾기를 하지 않음\n{traceback.format_exc()}", file=sys.stderr, flush=True)
            return
        if not apps:
            return
        self._harmony_where = harmony_scene_search.describe_where(folders)
        if self._harmony_search is not None:
            self._harmony_search.set_keys(keys)
            self._harmony_last_keys = keys
            return
        table = self._harmony_table or {}
        if not keys - set(table) - self._harmony_missed:
            if keys != self._harmony_last_keys:
                found = [key for key in keys if key in table]
                several = sum(1 for key in found if len(table[key]) > 1)
                print(harmony_scene_search.memory_line(len(found), several, len(keys) - len(found), self._harmony_where), flush=True)
                self._harmony_last_keys = keys
            return
        self._harmony_update_busy()  # 시작할 때의 바쁨 (첫 틱 전에도 맞는 값)
        search = harmony_scene_search.SceneSearch(keys, lambda: self._harmony_busy)
        try:
            search.start()
        except FAILURES as exc:  # 스레드를 띄우지 못함 — '찾는 중'에 머물지 않고 찾기 실패로 (기록·메뉴 툴팁, 창 없음)
            search.stop()  # 먼저 띄운 갈래가 있으면 나가게
            error = traceback.format_exc()
            self._harmony_failure = harmony_scene.failure_reason(exc)
            print(f"{LOG_PREFIX} 씬 찾기를 시작하지 못했습니다 — {self._harmony_where}\n{error}", file=sys.stderr, flush=True)
            return
        self._harmony_search = search
        self._harmony_last_keys = keys
        print(harmony_scene_search.start_line(len(keys), self._harmony_where), flush=True)
        self._harmony_tick_timer.start()

    def _harmony_update_busy(self):
        """바쁨 표지 갱신 (GUI 스레드): 재생·썸네일을 만드는 중이면 그때를 '움직임'으로 적고, 아니면 재생 캡처 위치가 앞 틱과 다를 때."""
        now = time.monotonic()
        playing = self.timer.isActive()
        opened, self._harmony_opening = self._harmony_opening, False  # 열기 뒤 첫 갱신: 열기가 끝난 때부터 IDLE_S
        if playing or opened or self._sidebar_thumbnails_busy():
            self._harmony_moved_at = now
        else:
            cap = self.cap_a
            if cap is not None and cap.isOpened():
                position = cap.get(cv2.CAP_PROP_POS_FRAMES)
                if position != self._harmony_last_pos:
                    self._harmony_last_pos = position
                    self._harmony_moved_at = now
        self._harmony_busy = idle_rule.is_busy(
            playing=playing, sliders_down=self.positionScroll.isSliderDown() or self.overlaySlider.isSliderDown(),
            moved_at=self._harmony_moved_at, now=now)

    def _harmony_tick(self):
        """SEARCH_TICK_MS마다 (찾는 동안): 바쁨 표지를 넘기고 결과가 왔으면 받음 → 표·없던 이름·기록, 틱 멈춤."""
        self._harmony_update_busy()
        search = self._harmony_search
        if search is None:
            self._harmony_tick_timer.stop()
            return
        result = search.result()
        if result is None:
            return
        if result.error:  # 옛 표는 둠
            self._harmony_failure = result.reason
            print(f"{harmony_scene_search.failure_line(result, self._harmony_where)}\n{result.error}", file=sys.stderr, flush=True)
        else:
            if result.unreadable:  # 읽지 못한 폴더(NAS가 잠깐 끊김 등) — 그곳의 옛 연결은 남기고, 못 찾은 이름은 굳히지 않음(다음에 다시 훑음)
                self._harmony_table = harmony_scene_search.merge_unreadable(self._harmony_table or {}, result)
            else:
                self._harmony_table = result.table
                self._harmony_missed |= {key for key in result.keys if key not in result.table}
            self._harmony_root = result.root
            self._harmony_unreadable = len(result.unreadable)
            self._harmony_failure = None
            print(harmony_scene_search.end_line(result, self._harmony_where), flush=True)
            for line in harmony_scene_search.unreadable_lines(result):
                print(line, file=sys.stderr, flush=True)
            dangling = harmony_scene_search.dangling_line(result)
            if dangling:
                print(dangling, file=sys.stderr, flush=True)
        self._harmony_search = None
        self._harmony_tick_timer.stop()

    def _harmony_search_pause(self):
        """open_file 맨 앞: 여는 동안은 GUI가 막혀 틱이 못 돌므로 그 자리에서 바쁨. 연 뒤 첫 바쁨 갱신이 그때를 다시 '움직임'으로 적어
        (_harmony_opening) 열기가 끝난 뒤 IDLE_S 동안 이어짐 — 여는 데 IDLE_S보다 오래 걸려도(NAS·4K), ↑↓로 넘겨 재생 위치가 그대로여도."""
        self._harmony_busy = True
        self._harmony_moved_at = time.monotonic()
        self._harmony_opening = True

    def _harmony_close(self):
        """창을 닫음: 타이머를 멈추고 찾기를 멈춤 (기다리지 않음 — 데몬 스레드). 그 뒤 목록 변화로 새 찾기 없음. 도는 씬 버전 읽기는
        결과를 버림(스레드는 dbu가 끝나면 저절로 끝남)."""
        self._harmony_closed = True
        self._harmony_start_timer.stop()
        self._harmony_tick_timer.stop()
        self._harmony_versions_timer.stop()
        for read in self._harmony_version_reads:
            for view in read.views:
                view.dropped = True
        self._harmony_version_reads = []
        search, self._harmony_search = self._harmony_search, None
        if search is not None:
            search.stop()

    # ---------------------------------------------------------------- 메뉴

    def _harmony_target(self, entries, platform):
        """메뉴와 단축키 H가 함께 쓰는 판정 → (하모니들, 항목, 연결, 꺼짐): 열 수 있으면 꺼짐이 None, 아니면 (꺼진 줄의 글 키, 툴팁 사유 —
        없으면 None)이고 그때 항목·연결은 None일 수 있음. 하모니를 찾다 실패하면 기록(stderr)에 트레이스백."""
        try:
            apps = harmony_apps.find_harmony_apps(platform)
        except FAILURES as exc:
            print(f"{LOG_PREFIX} {ui_text.korean('harmony.apps_problem')}\n{traceback.format_exc()}", file=sys.stderr, flush=True)
            return None, None, None, ("harmony.apps_problem", f"{type(exc).__name__}: {exc}")
        if not apps:
            places = ", ".join(harmony_apps.search_places(platform))
            return apps, None, None, ("harmony.no_apps", ui_text.text("harmony.no_apps.tip", places=places))
        if len(entries) != 1:
            return apps, None, None, ("harmony.pick_one", None)
        entry = entries[0]
        path = _entry_path(entry)
        link = harmony_scene.link_for(path, from_job_list=self._harmony_from_job_list(path), table=self._harmony_table,
                                      searching=(self._harmony_search is not None or self._harmony_start_timer.isActive()
                                                 or (platform == "darwin" and getattr(self, "shared_config_loading", False))),  # Mac: 미룬 동안
                                      failure=self._harmony_failure, root=self._harmony_root,
                                      name_search=not self._harmony_name_search_skipped(path))
        off = None
        if link.state == harmony_scene.NOT_SCENE:
            off = ("harmony.not_scene", ui_text.text("harmony.not_scene.tip"))
        elif link.state == harmony_scene.NOT_SEARCHED:
            off = ("harmony.not_scene", ui_text.text("harmony.not_searched.tip"))
        elif link.state == harmony_scene.SEARCHING:
            off = ("harmony.searching", ui_text.text("harmony.searching.tip"))
        elif link.state == harmony_scene.FAILED:
            off = ("harmony.not_found", ui_text.text("harmony.failed.tip", reason=link.detail))
        elif link.state == harmony_scene.NOT_FOUND:
            name = os.path.splitext(os.path.basename(path))[0]
            tip = ui_text.text("harmony.not_found.tip", root=link.detail, name=name)
            if self._harmony_unreadable:
                tip += "\n" + ui_text.text("harmony.unreadable.tip", count=self._harmony_unreadable)
            off = ("harmony.not_found", tip)
        return apps, entry, link, off

    def _add_harmony_actions(self, menu, entries):
        """menu 끝에 '하모니로 씬 열기' 줄 하나 — 하위 메뉴(하모니마다 — H가 쓸 하모니 줄 끝에 ' (H)') 또는 꺼진 줄 + 툴팁 사유.
        entries: [(종류, 값)] (목록 순서)."""
        platform = sys.platform
        apps, entry, link, off = self._harmony_target(entries, platform)
        if off is not None:
            self._harmony_off_line(menu, *off)
            return
        key_app = self._harmony_key_app(apps, platform)

        def label(app):
            return app.label + KEY_MARK if app == key_app else app.label

        submenu = menu.addMenu(ui_text.text("harmony.menu"))
        submenu.setToolTipsVisible(True)
        if len(link.scenes) > 1:  # 씬을 고르기 전에는 버전을 모름 — 하모니 줄이 바로 동작 (누르면 씬 고르기 → 현재 버전)
            for app in apps:
                action = submenu.addAction(label(app))
                action.setToolTip(ui_text.text("harmony.choices.tip", count=len(link.scenes), app=app.path))
                action.triggered.connect(lambda _checked=False, app=app: self._harmony_open_from_menu(app, entry, link, platform))
            return
        ref = link.scenes[0]
        envs = self._harmony_job_table.envs if self._harmony_job_table is not None else {}
        env = envs[ref.job] if ref.job in envs else ui_text.text("harmony.env_later")
        shared = _VersionView(ref, apps[0].dbu, platform, entry, link)  # 가장 낮은 버전 하모니의 dbu로 한 번 — 모든 줄을 채움
        views = [shared]
        for app in apps:
            app_menu = submenu.addMenu(label(app))
            app_menu.setToolTipsVisible(True)
            app_menu.menuAction().setToolTip(ui_text.text("harmony.scene.tip", env=env, job=ref.job, scene=ref.scene, app=app.path))
            current = app_menu.addAction(ui_text.text("harmony.current_version"))
            current.setCheckable(True)
            current.setChecked(True)
            current.triggered.connect(lambda _checked=False, app=app: self._harmony_open_from_menu(app, entry, link, platform))
            loading = app_menu.addAction(ui_text.text("harmony.versions_loading"))
            loading.setEnabled(False)
            shared.rows.append((app, app_menu, loading))
            if app.dbu == shared.dbu:
                app_menu.aboutToShow.connect(lambda: self._harmony_versions_start(shared))
                continue
            own = _VersionView(ref, app.dbu, platform, entry, link)  # 공용 읽기가 실패했을 때만 쓰는 자기 dbu의 view
            own.rows.append((app, app_menu, loading))
            shared.fallbacks.append(own)
            views.append(own)
            app_menu.aboutToShow.connect(lambda own=own: self._harmony_row_shown(shared, own))
            app_menu.aboutToHide.connect(lambda own=own: setattr(own, "opened", False))
        submenu.aboutToShow.connect(lambda: self._harmony_versions_start(shared))
        menu.aboutToHide.connect(lambda: [self._harmony_versions_drop(view) for view in views])

    def _harmony_view_entry(self, path):
        """영상 영역에 보이는 A 파일 → 사이드바 메뉴가 넘기는 항목 모양: 영상은 ("mov", 경로), 시퀀스(가상 경로 `.seq`)는 ("seq", SeqInfo) —
        Seq 목록에 있으면 그 SeqInfo, 없으면(목록 밖에서 연 시퀀스) 경로만 아는 SeqInfo(판정은 `identity`만 봄)."""
        if not sequence_scan.is_sequence_path(path):
            return ("mov", path)
        listed = self._seq_items_with_identity(path)
        if listed:
            return ("seq", listed[0].data(Qt.UserRole))
        base = os.path.splitext(os.path.basename(path))[0]
        return ("seq", sequence_scan.SeqInfo(os.path.dirname(path), base, "", 0, 0, 0, 0))

    def _harmony_off_line(self, menu, key, tip=None):
        action = menu.addAction(ui_text.text(key))
        action.setEnabled(False)
        if tip:
            action.setToolTip(tip)

    # ---------------------------------------------------------------- 단축키 H(ㅗ) · 마지막으로 고른 하모니

    def _harmony_key_app(self, apps, platform, log=False):
        """H가 쓸 하모니 (메뉴의 ' (H)' 표시도) — 기억한 하모니가 지금 있으면 그것, 아니면 가장 높은 버전(harmony_apps.key_app).
        기억을 읽지 못하면(깨진 설정 파일·글자가 아닌 값) 트레이스백 기록 + 가장 높은 버전 — 여기서는 파일을 덮지 않음: 고쳐 쓰는 것은 메뉴에서
        하모니를 고를 때뿐(_harmony_open_from_menu — 글자가 아닌 값은 그때 바뀜), 깨진 JSON이면 그때도 고치지 못하고(기록만) 같은 파일을
        읽는 '다른 앱으로 열기'의 꺼진 줄('설정 파일을 읽지 못했습니다')로 드러남.
        log: 기억한 하모니가 없어 다른 것으로 열 때 기록 한 줄 (H로 열 때만 — 메뉴를 만들 때마다 적지 않게)."""
        try:
            remembered = harmony_apps.read_last_app(platform)
        except (UserFileError, ValueError):
            print(f"{LOG_PREFIX} 기억한 하모니를 읽지 못해 가장 높은 버전으로 엶\n{traceback.format_exc()}", file=sys.stderr, flush=True)
            remembered = None
        app = harmony_apps.key_app(apps, remembered)
        if log and remembered is not None and app.label != remembered:
            print(f"{LOG_PREFIX} 기억한 {remembered}이 없어 {app.label}로 엶", flush=True)
        return app

    def _harmony_open_from_menu(self, app, entry, link, platform, version=None):
        """메뉴에서 하모니(Current Version·씬 버전·후보가 여럿인 항목의 하모니 줄)를 누름: 그 하모니를 H용으로 기억한 뒤 엶. 기억하지
        못해도(깨진 설정 파일·잠금 시간 초과·쓰기 실패) 트레이스백 기록만 — 창 없음(상태 저장일 뿐), 열기는 그대로."""
        try:
            harmony_apps.save_last_app(app, platform)
        except (UserFileError, OSError):
            print(f"{LOG_PREFIX} 고른 하모니를 기억하지 못함 ({app.label}) — 열기는 그대로\n{traceback.format_exc()}",
                  file=sys.stderr, flush=True)
        self._open_harmony_scene(app, entry, link, platform, version=version)

    def _harmony_open_for_key(self):
        """H 키(한글 ㅗ — player_menus.HARMONY_KEY_SHORTCUT): 사이드바 목록 포커스면 지금 탭에서 고른 항목 하나, 그 밖(영상 영역)이면 보이는 A의 씬을 메뉴와 같은 판정으로, H가 쓸 하모니로
        Current Version(-version 없음)으로 엶 — 메뉴의 Current Version과 같은 길. 열 수 없으면 메뉴의 꺼진 줄과 같은 글(+ 툴팁 사유)을
        안내 창(키를 눌렀으므로 아무 일 없이 지나가지 않게)과 기록 한 줄로."""
        platform = sys.platform
        if self._harmony_focus_in_sidebar():
            entries = self._harmony_key_entries(self._key_tab())
        elif self.filename_a:
            entries = [self._harmony_view_entry(self.filename_a)]  # 영상 영역(사이드바 밖)이면 우클릭 메뉴와 같은 대상 = 보이는 A
        else:
            print(f"{LOG_PREFIX} H 키: 열지 않음 — {ui_text.korean('harmony.no_video')}", flush=True)
            QMessageBox.information(self, ui_text.text("harmony.menu"), ui_text.text("harmony.no_video"))
            return
        apps, entry, link, off = self._harmony_target(entries, platform)
        if off is not None:
            key, tip = off
            names = ", ".join(os.path.basename(_entry_path(item)) for item in entries)
            print(f"{LOG_PREFIX} H 키: 열지 않음 — {ui_text.korean(key)}" + (f" ({names})" if names else ""), flush=True)
            text = ui_text.text(key) + (f"\n\n{tip}" if tip else "")
            QMessageBox.information(self, ui_text.text("harmony.menu"), text)
            return
        self._open_harmony_scene(self._harmony_key_app(apps, platform, log=True), entry, link, platform)

    def _harmony_focus_in_sidebar(self):
        """키를 받은 자리가 사이드바 탭(Mov·Seq·All 목록과 그 안의 편집기)인지 — `QApplication.focusWidget()`: keyPressEvent는 영상 영역 등
        자식이 넘긴 키도 받아 들어온 길로는 가를 수 없어서."""
        focus = QApplication.focusWidget()
        return focus is not None and (focus is self.sidebar_tabs or self.sidebar_tabs.isAncestorOf(focus))

    def _harmony_key_entries(self, tab):
        """H가 볼 항목 [(종류, 값)] — 지금 탭에서 **고른 것만**(현재 항목으로 대신하지 않음 — 사이드바 키 규칙), 목록 순서. 메뉴에 넘기는
        것과 같은 모양(Mov는 경로, Seq는 SeqInfo, All은 종류대로)."""
        if tab is self.seq_sidebar:
            widget = self.seq_sidebar
            return [("seq", widget.item(i).data(Qt.UserRole)) for i in range(widget.count()) if widget.item(i).isSelected()]
        if tab is self.all_sidebar:
            return self._all_open_entries()
        return self._mov_open_entries()

    # ---------------------------------------------------------------- 씬 버전

    def _harmony_versions_start(self, view):
        """view의 읽기를 시작함 — 공용 view는 '하모니로 씬 열기' 칸이 열릴 때(aboutToShow), 다른 하모니의 view는 공용 읽기가 실패한 뒤 그 줄이 열려 있거나 열릴 때: 이 view에서 처음이면 — 같은 dbu·씬의 읽기가 도는 중이면 거기 붙고(이번 열기 무렵 시작한
        읽기), 아니면 뒤 스레드에서 새로 읽음. 결과는 버전 틱이 받음. 스레드를 띄우지 못하면 그 사유를 실패 결과로 (틱이 실패 줄로)."""
        if view.started or self._harmony_closed:
            return
        view.started = True
        for read in self._harmony_version_reads:
            if read.dbu == view.dbu and read.ref == view.ref and not read.done.is_set():
                read.views.append(view)
                return
        read = _VersionRead(view.ref, view.dbu, view.platform)
        read.views.append(view)
        try:
            threading.Thread(target=_read_versions, args=(read,), name="harmony-scene-versions", daemon=True).start()
        except FAILURES as exc:
            read.error = traceback.format_exc()
            read.exc = exc
            read.done.set()
        self._harmony_version_reads.append(read)
        self._harmony_versions_timer.start()

    def _harmony_row_shown(self, shared, own):
        """다른 하모니의 줄이 열림(aboutToShow): 열려 있다고 적고, 공용 읽기가 아직 시작 전이면 시작(보통 칸이 열릴 때 이미 시작함), 공용 읽기가
        이미 실패했으면 이 줄을 자기 dbu로 읽음."""
        own.opened = True
        self._harmony_versions_start(shared)
        if own.armed:
            self._harmony_versions_start(own)

    def _harmony_versions_drop(self, view):
        """그 메뉴가 닫힘(aboutToHide): 뒤에 온 결과는 그 메뉴에 놓지 않음 (기록은 틱이 그대로)."""
        view.dropped = True

    def _harmony_versions_tick(self):
        """VERSIONS_TICK_MS마다 (GUI 스레드): 끝난 버전 읽기를 받아 한 번 기록하고, 기다리던 메뉴 중 닫히지도 지워지지도 않은 것의 줄을 바꿈."""
        for read in [read for read in self._harmony_version_reads if read.done.is_set()]:
            self._harmony_version_reads.remove(read)
            if read.result is None:
                full = _full_output_text(read.exc) if read.exc is not None else ""
                print(f"{LOG_PREFIX} 씬 버전을 읽지 못함 — {read.ref} — {read.dbu}\n{read.error}" + (f"\n{full}" if full else ""),
                      file=sys.stderr, flush=True)
            else:
                versions = read.result
                print(f"{LOG_PREFIX} 씬 버전 읽음: {len(versions.versions)}개(현재 {versions.current}) {versions.seconds:.2f}초 — "
                      f"{read.ref} — {read.dbu}", flush=True)
            for view in read.views:
                if view.dropped or any(sip.isdeleted(obj) for _app, menu, loading in view.rows for obj in (menu, loading)):
                    continue
                self._harmony_versions_apply(read, view)
        if not self._harmony_version_reads:
            self._harmony_versions_timer.stop()

    def _harmony_versions_apply(self, read, view):
        """GUI 스레드: 그 view의 줄들(공용 view = 모든 하모니 줄, fallback view = 줄 하나)의 '버전 읽는 중…'을 버전들(번호 큰 것부터, 현재 버전
        끝 ' *')로. 실패면 그 읽기의 dbu를 쓰는 줄만 꺼진 '버전을 읽지 못함' + 툴팁(사유 한 줄 + 안내 — 지금 언어)이고, 공용 읽기의 실패면
        fallbacks를 armed로 두고 열려 있는 줄은 곧바로 자기 dbu로 읽기 시작(나머지는 열 때)."""
        if read.result is None:
            for fallback in view.fallbacks:  # 공용 읽기의 실패 — 다른 하모니 줄은 자기 dbu로 다시 읽음 (열려 있는 줄은 곧바로, 나머지는 열 때)
                fallback.armed = True
            if view.fallbacks:
                print(f"{LOG_PREFIX} {view.rows[0][0].label}로 버전을 읽지 못해 다른 하모니는 줄마다 자기 dbu로 읽음 — {read.ref}", flush=True)
            for fallback in view.fallbacks:
                if fallback.opened:
                    self._harmony_versions_start(fallback)
            tip = ui_text.text("harmony.versions_failed.tip", reason=harmony_scene.failure_reason(read.exc))
            if view.platform == "darwin" and isinstance(read.exc, harmony_scene.DbuError) and read.exc.returncode is not None:
                tip += "\n\n" + ui_text.text("harmony.local_network.tip")
            if isinstance(read.exc, open_with.DllDirectoryRestoreError):
                tip += "\n\n" + ui_text.text("harmony.dll_restart.tip")
            for app, _menu, loading in view.rows:
                if app.dbu != read.dbu:  # 공용 읽기의 실패는 그 dbu의 줄만 — 다른 줄은 자기 dbu로 다시 읽음
                    continue
                loading.setText(ui_text.text("harmony.versions_failed"))
                loading.setToolTip(tip)
            return
        current = read.result.current
        for app, app_menu, loading in view.rows:
            app_menu.removeAction(loading)
            for version in read.result.versions:
                action = app_menu.addAction(version.label() + (" *" if version.id == current else ""))
                action.triggered.connect(lambda _checked=False, app=app, number=version.id: self._harmony_open_from_menu(
                    app, view.entry, view.link, view.platform, version=number))

    # ---------------------------------------------------------------- 누르기

    def _harmony_read_job_table(self, app, root):
        """dbu로 job 표를 읽어 이 창에 둠 + 기록 한 줄."""
        started = time.monotonic()
        table = harmony_scene.read_job_table(app.dbu, root)
        self._harmony_job_table = table
        print(f"{LOG_PREFIX} job 표 읽음: {len(table.envs)}개 {time.monotonic() - started:.1f}초 — {' '.join(table.command)}", flush=True)
        return table

    def _open_harmony_scene(self, app, entry, link, platform, version=None):
        """app으로 link의 씬을 엶 (모듈 설명의 차례) — 실패는 오류 창, 고르기 창에서 고르지 않으면 열지 않음. version: 고른 씬 버전 번호
        (None이면 하모니의 현재 버전)."""
        name = os.path.basename(_entry_path(entry))
        if harmony_apps.app_missing(app, platform):
            error_window.show_error(LOG_PREFIX, f"하모니를 찾을 수 없습니다 (지웠거나 옮김): {app.path}")
            return
        launching = False
        try:
            root = harmony_scene.db_root(platform)
            table = self._harmony_job_table
            if table is None:
                table = self._harmony_read_job_table(app, root)
            if any(ref.job not in table.envs for ref in link.scenes):
                table = self._harmony_read_job_table(app, root)  # 표에 없는 job — 한 번 더 (새로 만든 job일 수 있음)
            ref = link.scenes[0]
            if len(link.scenes) > 1:
                missing = ui_text.text("harmony.not_in_table")
                choices = [f"{table.envs[scene.job] if scene.job in table.envs else missing} / {scene.job} / {scene.scene}"
                           for scene in link.scenes]
                chosen, ok = QInputDialog.getItem(self, ui_text.text("harmony.choose.title"), ui_text.text("harmony.choose.label"),
                                                  choices, 0, False)
                if not ok:
                    print(f"{LOG_PREFIX} 씬을 고르지 않아 열지 않음 — {name}", flush=True)
                    return
                ref = link.scenes[choices.index(chosen)]
            env = harmony_scene.prepare_open(ref, table, root)
            launching = True
            harmony_apps.launch_scene(app, env, ref.job, ref.scene, platform, version=version)
        except open_with.DllDirectoryRestoreError:
            if launching:
                done = f"{app.label}(으)로 씬을 열었지만 이 창의 DLL 검색 경로를 되돌리지 못했습니다"
            else:
                done = f"{app.label}의 dbu(job 표)를 실행했지만 이 창의 DLL 검색 경로를 되돌리지 못해 씬을 열지 않았습니다"
            error_window.show_unexpected(LOG_PREFIX, f"{done} — {DLL_RESTART_HINT}")
            return
        except harmony_scene.DbuError as exc:
            print(f"{LOG_PREFIX} {_full_output_text(exc)}", file=sys.stderr, flush=True)  # 창 글에는 앞 줄만 — 전체는 기록에 한 번
            context = f"{app.label}(으)로 씬을 열지 못했습니다 — {name}"
            if platform == "darwin" and exc.returncode is not None:
                context = f"{LOCAL_NETWORK_HINT}\n\n{context}"
            error_window.show_unexpected(LOG_PREFIX, context)
            return
        except FAILURES as exc:
            if _full_output_text(exc):
                print(f"{LOG_PREFIX} {_full_output_text(exc)}", file=sys.stderr, flush=True)
            error_window.show_unexpected(LOG_PREFIX, f"{app.label}(으)로 씬을 열지 못했습니다 — {name}")
            return
        chosen_version = "" if version is None else f" · 버전 {version}"
        print(f"{LOG_PREFIX} 씬 열기: {app.label} — {env} / {ref.job} / {ref.scene} ({name}){chosen_version}", flush=True)
