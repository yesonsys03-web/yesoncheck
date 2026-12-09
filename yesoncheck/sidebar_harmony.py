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

누르면(`_open_harmony_scene`): 하모니가 아직 있는지 → 데이터베이스 뿌리 → job 표(dbu — 창마다 한 번 읽고, 후보 job이 표에 없으면 한 번
더) → 씬 후보가 여럿이면 고르기 창(고르지 않으면 열지 않음) → 열기 전 확인(prepare_open) → 띄우기(harmony_apps.launch_scene — 고칠 수
있게, 한 번에 한 씬). 실패는 트레이스백째 오류 창(error_window).

시험이 바꿔치기하는 이름은 그 모듈의 속성으로 부름 (harmony_apps.find_harmony_apps·launch_scene, harmony_scene.read_job_table·db_root,
harmony_scene_search.SceneSearch), START_DELAY_S도 부를 때 읽음. player_sidebar·player_base를 모듈 수준에서 import하지 않음 (순환).
"""

import os
import sys
import time
import traceback

import cv2
from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtWidgets import QInputDialog

from yesoncheck import error_window, harmony_apps, harmony_scene, harmony_scene_search, idle_rule, open_with, ui_text, video_list

START_DELAY_S = 1.0  # 목록이 바뀐 뒤 찾기를 시작하기까지 (그사이 또 바뀌면 다시 셈)
SEARCH_TICK_MS = 100  # 찾는 동안 바쁨 표지를 갱신하고 결과를 보는 간격
LOG_PREFIX = "[하모니]"
FAILURES = (OSError, RuntimeError, ValueError)  # 하모니 찾기·누를 때의 실패 (HarmonySceneError·DbuError는 RuntimeError)
WHERE_LIST_CHANGED = "(목록이 바뀜)"  # 찾는 중에 새 목록이 뜬 뒤 아직 그 목록의 열쇠를 넘기지 않았을 때 기록 줄의 '— <폴더>' 자리
LOCAL_NETWORK_HINT = ("하모니 데이터베이스를 읽지 못했습니다. macOS의 로컬 네트워크 권한이 꺼져 있으면 이렇게 실패합니다 — "
                      "시스템 설정 → 개인정보 보호 및 보안 → 로컬 네트워크에서 YesonCheck(목록에는 YesonCheck_Autocut_… 이름)를 켠 뒤 "
                      "다시 여세요. (데이터베이스 서버가 꺼져 있어도 같은 오류입니다.)")  # Mac에서 dbu가 돌고 0이 아닌 코드로 끝났을 때 오류 창 맨 앞
DLL_RESTART_HINT = "이 창에서 나중에 불러오는 기능(OCR·애니매틱2 등)이 실패할 수 있으니 YesonCheck를 다시 켜세요"


def _entry_path(entry):
    """메뉴에 넘긴 항목 (종류, 값) → 경로 (시퀀스는 가상 경로 `<폴더>/<base>.seq`)."""
    kind, value = entry
    return value if kind == "mov" else value.identity


class SidebarHarmonyMixin:
    """VideoPlayer 사이드바 메뉴의 '하모니로 씬 열기' 줄과 뒤에서 씬 찾기 (모듈 설명)."""

    def _init_harmony_search(self):
        """상태·타이머를 만들고 Mov·Seq 목록 변화에 잇기 (VideoPlayerBase.initUI가 _init_all_tab_hooks 다음에 부름)."""
        self._harmony_table = None  # 열쇠 → (SceneRef, …) — 마지막으로 다 훑은 데이터베이스 전체 표 (창이 끝날 때까지)
        self._harmony_root = None  # 그 표를 훑은 데이터베이스 뿌리 (툴팁)
        self._harmony_unreadable = 0  # 그 표를 만든 훑기에서 읽지 못한 폴더 수 (못 찾음 툴팁 — 사유는 기록에)
        self._harmony_missed = set()  # 이 목록에서 훑었는데 없던 열쇠 — 그 이름 때문에 다시 훑지 않음
        self._harmony_unsearched = []  # 이름으로 찾지 않는 곳 — 창을 열 때 받은 파일·이 PC의 작품 폴더(그 아래) (Mov 목록을 비우면 잊음)
        self._harmony_failure = None  # 이 목록에서 찾기 자체가 실패한 사유 (트레이스백 마지막 줄 — 툴팁)
        self._harmony_search = None
        self._harmony_where = ""  # 기록 줄의 '— <폴더>' (지금 목록)
        self._harmony_last_keys = frozenset()  # 마지막으로 찾기·기억한 표 기록에 쓴 열쇠 (같은 목록의 되풀이 기록을 막음)
        self._harmony_busy = False  # 찾기 스레드가 읽는 바쁨 표지 — GUI 스레드만 씀
        self._harmony_moved_at = 0.0  # time.monotonic()
        self._harmony_opening = False  # open_file이 열기를 시작함 — 연 뒤 첫 바쁨 갱신이 그때를 '움직임'으로 적고 내림
        self._harmony_last_pos = None  # 앞 틱에서 읽은 재생 캡처 위치
        self._harmony_job_table = None  # dbu로 읽은 job → 환경 표 (harmony_scene.JobTable)
        self._harmony_closed = False
        self._harmony_start_timer = QTimer(self)
        self._harmony_start_timer.setSingleShot(True)
        self._harmony_start_timer.timeout.connect(self._harmony_start_if_needed)
        self._harmony_tick_timer = QTimer(self)
        self._harmony_tick_timer.setInterval(SEARCH_TICK_MS)
        self._harmony_tick_timer.timeout.connect(self._harmony_tick)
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
        except FAILURES:  # 스레드를 띄우지 못함 — '찾는 중'에 머물지 않고 찾기 실패로 (기록·메뉴 툴팁, 창 없음)
            search.stop()  # 먼저 띄운 갈래가 있으면 나가게
            error = traceback.format_exc()
            self._harmony_failure = error.rstrip().splitlines()[-1]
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
            self._harmony_failure = result.error.rstrip().splitlines()[-1]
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
        self._harmony_search = None
        self._harmony_tick_timer.stop()

    def _harmony_search_pause(self):
        """open_file 맨 앞: 여는 동안은 GUI가 막혀 틱이 못 돌므로 그 자리에서 바쁨. 연 뒤 첫 바쁨 갱신이 그때를 다시 '움직임'으로 적어
        (_harmony_opening) 열기가 끝난 뒤 IDLE_S 동안 이어짐 — 여는 데 IDLE_S보다 오래 걸려도(NAS·4K), ↑↓로 넘겨 재생 위치가 그대로여도."""
        self._harmony_busy = True
        self._harmony_moved_at = time.monotonic()
        self._harmony_opening = True

    def _harmony_close(self):
        """창을 닫음: 두 타이머를 멈추고 찾기를 멈춤 (기다리지 않음 — 데몬 스레드). 그 뒤 목록 변화로 새 찾기 없음."""
        self._harmony_closed = True
        self._harmony_start_timer.stop()
        self._harmony_tick_timer.stop()
        search, self._harmony_search = self._harmony_search, None
        if search is not None:
            search.stop()

    # ---------------------------------------------------------------- 메뉴

    def _add_harmony_actions(self, menu, entries):
        """menu 끝에 '하모니로 씬 열기' 줄 하나 — 하위 메뉴(하모니마다) 또는 꺼진 줄 + 툴팁 사유. entries: [(종류, 값)] (목록 순서)."""
        platform = sys.platform
        try:
            apps = harmony_apps.find_harmony_apps(platform)
        except FAILURES as exc:
            print(f"{LOG_PREFIX} {ui_text.korean('harmony.apps_problem')}\n{traceback.format_exc()}", file=sys.stderr, flush=True)
            self._harmony_off_line(menu, "harmony.apps_problem", f"{type(exc).__name__}: {exc}")
            return
        if not apps:
            places = ", ".join(harmony_apps.search_places(platform))
            self._harmony_off_line(menu, "harmony.no_apps", ui_text.text("harmony.no_apps.tip", places=places))
            return
        if len(entries) != 1:
            self._harmony_off_line(menu, "harmony.pick_one")
            return
        entry = entries[0]
        path = _entry_path(entry)
        link = harmony_scene.link_for(path, from_job_list=self._harmony_from_job_list(path), table=self._harmony_table,
                                      searching=self._harmony_search is not None or self._harmony_start_timer.isActive(),
                                      failure=self._harmony_failure, root=self._harmony_root,
                                      name_search=not self._harmony_name_search_skipped(path))
        if link.state == harmony_scene.NOT_SCENE:
            self._harmony_off_line(menu, "harmony.not_scene", ui_text.text("harmony.not_scene.tip"))
        elif link.state == harmony_scene.NOT_SEARCHED:
            self._harmony_off_line(menu, "harmony.not_scene", ui_text.text("harmony.not_searched.tip"))
        elif link.state == harmony_scene.SEARCHING:
            self._harmony_off_line(menu, "harmony.searching", ui_text.text("harmony.searching.tip"))
        elif link.state == harmony_scene.FAILED:
            self._harmony_off_line(menu, "harmony.not_found", ui_text.text("harmony.failed.tip", reason=link.detail))
        elif link.state == harmony_scene.NOT_FOUND:
            name = os.path.splitext(os.path.basename(path))[0]
            tip = ui_text.text("harmony.not_found.tip", root=link.detail, name=name)
            if self._harmony_unreadable:
                tip += "\n" + ui_text.text("harmony.unreadable.tip", count=self._harmony_unreadable)
            self._harmony_off_line(menu, "harmony.not_found", tip)
        else:
            submenu = menu.addMenu(ui_text.text("harmony.menu"))
            submenu.setToolTipsVisible(True)
            envs = self._harmony_job_table.envs if self._harmony_job_table is not None else {}
            for app in apps:
                if len(link.scenes) > 1:
                    tip = ui_text.text("harmony.choices.tip", count=len(link.scenes), app=app.path)
                else:
                    ref = link.scenes[0]
                    env = envs[ref.job] if ref.job in envs else ui_text.text("harmony.env_later")
                    tip = ui_text.text("harmony.scene.tip", env=env, job=ref.job, scene=ref.scene, app=app.path)
                action = submenu.addAction(app.label)
                action.setToolTip(tip)
                action.triggered.connect(lambda _checked=False, app=app: self._open_harmony_scene(app, entry, link, platform))

    def _harmony_off_line(self, menu, key, tip=None):
        action = menu.addAction(ui_text.text(key))
        action.setEnabled(False)
        if tip:
            action.setToolTip(tip)

    # ---------------------------------------------------------------- 누르기

    def _harmony_read_job_table(self, app, root):
        """dbu로 job 표를 읽어 이 창에 둠 + 기록 한 줄."""
        started = time.monotonic()
        table = harmony_scene.read_job_table(app.dbu, root)
        self._harmony_job_table = table
        print(f"{LOG_PREFIX} job 표 읽음: {len(table.envs)}개 {time.monotonic() - started:.1f}초 — {' '.join(table.command)}", flush=True)
        return table

    def _open_harmony_scene(self, app, entry, link, platform):
        """app으로 link의 씬을 엶 (모듈 설명의 차례) — 실패는 오류 창, 고르기 창에서 고르지 않으면 열지 않음."""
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
            harmony_apps.launch_scene(app, env, ref.job, ref.scene, platform)
        except open_with.DllDirectoryRestoreError:
            if launching:
                done = f"{app.label}(으)로 씬을 열었지만 이 창의 DLL 검색 경로를 되돌리지 못했습니다"
            else:
                done = f"{app.label}의 dbu(job 표)를 실행했지만 이 창의 DLL 검색 경로를 되돌리지 못해 씬을 열지 않았습니다"
            error_window.show_unexpected(LOG_PREFIX, f"{done} — {DLL_RESTART_HINT}")
            return
        except harmony_scene.DbuError as exc:
            context = f"{app.label}(으)로 씬을 열지 못했습니다 — {name}"
            if platform == "darwin" and exc.returncode is not None:
                context = f"{LOCAL_NETWORK_HINT}\n\n{context}"
            error_window.show_unexpected(LOG_PREFIX, context)
            return
        except FAILURES:
            error_window.show_unexpected(LOG_PREFIX, f"{app.label}(으)로 씬을 열지 못했습니다 — {name}")
            return
        print(f"{LOG_PREFIX} 씬 열기: {app.label} — {env} / {ref.job} / {ref.scene} ({name})", flush=True)
