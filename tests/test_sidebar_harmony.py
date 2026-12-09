"""사이드바 우클릭 '하모니로 씬 열기 ▸' (sidebar_harmony): Mov·Seq·All 메뉴의 '다른 앱으로 열기' 바로 아래 줄 — 그 PC의 하모니마다
한 항목. 작품 목록 항목은 경로 규칙으로 곧바로, 폴더 열기·끌어다 놓기 항목은 목록이 뜬 뒤 뒤에서 이름으로 찾아 둔 표로, 같은 이름이
여러 씬에 있으면 고르기, 누를 때의 실패는 오류 창, 찾기의 시작·끝·실패는 기록 줄과 메뉴 상태로만.

진짜 하모니·dbu·데이터베이스·NAS는 쓰지 않음: 하모니는 tmp 뿌리의 가짜 앱 폴더·exe(fake_harmony), 데이터베이스는 tmp 폴더(fake_db —
Mac은 MAC_DB_ROOT, Windows는 db_root의 드라이브 뿌리를 tmp로), dbu는 harmony_scene.read_job_table 대역(job_tables), 띄우기는
harmony_apps.launch_scene 기록기(launches). 이름은 모두 지어낸 것(JOB_A·shot_a_v01 …). 메뉴는 test_sidebar_open_with의 QMenu.exec_
가로채기(menus)로 글자 나무를 적고 pick의 길을 누름. 바꿔치기는 그 이름을 읽는 모듈에서(sidebar_harmony가 모듈 속성으로 부름).
"""

import functools
import os
import shutil
import sys
import time
from types import SimpleNamespace

import pytest
from PyQt5.QtCore import Qt
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QInputDialog, QListWidgetItem, QMenu

from tests.conftest import write_test_video
from tests.test_open_folder_pick import pick_job
from tests.test_sequence_capture import make_seq
from tests.test_sidebar_all_tab import all_item, show_all_tab
from tests.test_sidebar_open_with import OTHER_APPS, QUICKTIME, find_action, menus, mov_item, right_click  # noqa: F401 (menus: fixture)
from tests.test_sidebar_refresh import refresh
from tests.test_sidebar_seq_tab import seq_item, shot
from tests.test_thumbnails import drop_folder, wait_until
from tests.test_work_paths_ui import make_config, new_player  # noqa: F401 (new_player: fixture)
from tests.test_work_season_job import season_player
from yesoncheck import harmony_apps, harmony_scene, harmony_scene_search, open_with, sidebar_harmony
from yesoncheck.harmony_scene import SceneRef

HARMONY = "하모니로 씬 열기"
APPS = ["Harmony 24 Premium", "Harmony 27 Premium"]
ENV_LATER = "(환경은 열 때 읽음)"


@pytest.fixture
def player(new_player, dialogs, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localappdata"))
    return new_player(make_config(str(tmp_path / "config"), {}))


@pytest.fixture
def fake_harmony(tmp_path, monkeypatch):
    """tmp 뿌리의 하모니 둘(24·27 Premium) — Mac 앱 폴더와 Windows exe. path(label)는 지금 플랫폼의 앱 경로."""
    mac_root = tmp_path / "Applications"
    program_files = tmp_path / "Program Files"
    found = {"darwin": {}, "win32": {}}
    for label in APPS:
        app = mac_root / f"Toon Boom {label}" / f"{label}.app"
        app.mkdir(parents=True)
        bin_dir = program_files / harmony_apps.WINDOWS_VENDOR_DIR / f"Toon Boom {label}" / "win64" / "bin"
        bin_dir.mkdir(parents=True)
        exe = bin_dir / "HarmonyPremium.exe"
        exe.write_bytes(b"MZ")
        found["darwin"][label], found["win32"][label] = str(app), str(exe)
    monkeypatch.setattr(harmony_apps, "MAC_INSTALL_ROOT", str(mac_root))
    monkeypatch.setattr(harmony_apps, "WINDOWS_ROOT_ENVS", ("YC_TEST_PROGRAM_FILES",))
    monkeypatch.setenv("YC_TEST_PROGRAM_FILES", str(program_files))
    return SimpleNamespace(path=lambda label, platform=None: found[platform or sys.platform][label])


@pytest.fixture
def fake_db(tmp_path, monkeypatch):
    """가짜 하모니 데이터베이스: JOB_A/scene-010(shot_a_v01.mov)·JOB_B/scene-020(shot_x.mov)·JOB_A/scene-011(shot_x.mov), 씬마다 stage/.
    Mac은 MAC_DB_ROOT가 이 폴더, Windows는 db_root의 드라이브 뿌리(%SystemDrive%\\ 자리)를 이 폴더의 부모로."""
    db = tmp_path / "drive" / harmony_scene.DB_FOLDER_NAME
    for job, scene, render in (("JOB_A", "010", "shot_a_v01.mov"), ("JOB_B", "020", "shot_x.mov"), ("JOB_A", "011", "shot_x.mov")):
        scene_dir = db / "jobs" / job / f"scene-{scene}"
        (scene_dir / "frames").mkdir(parents=True)
        (scene_dir / "frames" / render).write_bytes(b"")
        (scene_dir / "stage").mkdir()
    monkeypatch.setattr(harmony_scene, "MAC_DB_ROOT", str(db))
    monkeypatch.setattr(harmony_scene, "db_root", functools.partial(harmony_scene.db_root, drive_root=str(db.parent)))
    return db


def add_job_list_scene(db):
    """작품 목록 시험의 씬(job_01/scene-001)을 데이터베이스에 — 이름 찾기 시험의 씬 수(3개)에 들지 않게 따로."""
    (db / "jobs" / "job_01" / "scene-001" / "stage").mkdir(parents=True)


@pytest.fixture
def launches(monkeypatch):
    """harmony_apps.launch_scene 기록기 — calls: [(앱 경로, 환경, job, 씬)]. fail에 예외를 넣으면 적은 뒤 그 예외를 냄."""
    rec = SimpleNamespace(calls=[], fail=None)

    def launch_scene(app, env, job, scene, platform=None, popen=None, dll_directory=None):
        rec.calls.append((app.path, env, job, scene))
        if rec.fail:
            raise rec.fail

    monkeypatch.setattr(harmony_apps, "launch_scene", launch_scene)
    return rec


@pytest.fixture
def job_tables(monkeypatch):
    """harmony_scene.read_job_table 대역 — calls: [(dbu, 뿌리)], tables: 돌려줄 job → 환경 표의 차례(마지막 것은 되풀이), fail: 낼 예외."""
    rec = SimpleNamespace(calls=[], tables=[{"job_01": "ENV_X", "JOB_A": "ENV_X", "JOB_B": "ENV_Y"}], fail=None)

    def read_job_table(dbu, root, runner=None):
        rec.calls.append((dbu, root))
        if rec.fail:
            raise rec.fail
        envs = rec.tables.pop(0) if len(rec.tables) > 1 else rec.tables[0]
        output = "".join(f"{job},{env}\n" for job, env in envs.items())
        return harmony_scene.JobTable(dict(envs), tuple(harmony_scene.job_table_command(dbu, root)), output)

    monkeypatch.setattr(harmony_scene, "read_job_table", read_job_table)
    return rec


@pytest.fixture
def searches(monkeypatch):
    """진짜 SceneSearch를 만들되 만든 것을 적음 (찾기 생성 횟수)."""
    made = []
    real = harmony_scene_search.SceneSearch

    def make(*args, **kwargs):
        search = real(*args, **kwargs)
        made.append(search)
        return search

    monkeypatch.setattr(harmony_scene_search, "SceneSearch", make)
    return made


class FakeSearch:
    """SceneSearch 대역 (문 달림): finish(table)을 부르기 전에는 결과가 없음. 받은 busy 콜백·열쇠 차례·stop을 적음."""

    def __init__(self, keys, busy, **_kwargs):
        self.keys = frozenset(keys)
        self.key_sets = [self.keys]
        self.busy = busy
        self.started = self.stopped = False
        self._result = None

    def start(self):
        self.started = True

    def set_keys(self, keys):
        self.keys = frozenset(keys)
        self.key_sets.append(self.keys)

    def stop(self):
        self.stopped = True

    def result(self):
        return None if self.stopped else self._result

    @property
    def running(self):
        return self.started and not self.stopped and self._result is None

    def finish(self, table, root="/db"):
        self._result = harmony_scene_search.SearchResult(root, table, self.keys, 3, (), 0.1)


@pytest.fixture
def fake_searches(monkeypatch):
    made = []

    def make(keys, busy, **kwargs):
        search = FakeSearch(keys, busy, **kwargs)
        made.append(search)
        return search

    monkeypatch.setattr(harmony_scene_search, "SceneSearch", make)
    return made


@pytest.fixture
def fast_start(monkeypatch):
    """목록이 바뀐 뒤 찾기를 시작하기까지를 짧게 (부를 때 모듈 값을 읽음) — 시작 지연 자체를 보는 시험은 쓰지 않음."""
    monkeypatch.setattr(sidebar_harmony, "START_DELAY_S", 0.05)


def settle(player):
    """시작 타이머가 돌고 찾기가 있으면 그 결과까지 받을 때까지."""
    wait_until(lambda: not player._harmony_start_timer.isActive() and player._harmony_search is None)


def harmony_row(tree):
    return next(row for row in tree if row[0].startswith(HARMONY))


def item_named(widget, name):
    """Mov 목록에서 파일 이름이 name인 항목 (job 목록의 줄 글이 이름과 다를 수 있어 경로로)."""
    return next(widget.item(i) for i in range(widget.count()) if os.path.basename(widget.item(i).data(Qt.UserRole)) == name)


def harmony_menu(player, widget, item, menus, monkeypatch, platform=None):  # noqa: F811
    """item 하나만 고르고 우클릭 → 하모니 줄 (글, 켜짐, 툴팁, 하위 나무)."""
    widget.clearSelection()
    right_click(player, widget, item, platform or sys.platform, monkeypatch)
    return harmony_row(menus.shown[-1])


def job_list_player(new_player, work_area):  # noqa: F811
    """작품 BB → BB_Season1 → job_01을 고른 창 (job_01/scene-001/frames/a.mov)."""
    player = season_player(new_player, work_area)
    pick_job(player)
    return player


def drop_movie(player, folder, name):
    write_test_video(str(folder / name), frames=2, size=(32, 24))
    drop_folder(player, "video", folder)


# ---------------------------------------------------------------- 메뉴 모양


@pytest.mark.parametrize("platform", ["darwin", "win32"])
@pytest.mark.parametrize("widget_name", ["sidebar", "seq_sidebar", "all_sidebar"])
def test_harmony_line_sits_right_below_other_apps(player, menus, monkeypatch, qapp, tmp_path, platform, widget_name):  # noqa: F811
    drop_folder(player, "video", shot(tmp_path))
    widget = getattr(player, widget_name)
    if widget is player.all_sidebar:
        show_all_tab(player, qapp)
        item = all_item(player, "mov", "tk1.mov")
    elif widget is player.seq_sidebar:
        item = seq_item(player, "tk1")
    else:
        item = mov_item(player, "tk1.mov")
    widget.clearSelection()
    right_click(player, widget, item, platform, monkeypatch)
    texts = [row[0] for row in menus.shown[-1]]
    expected = ([QUICKTIME] if platform == "darwin" else []) + [OTHER_APPS, f"{HARMONY} — 하모니가 없습니다"]
    assert texts[-len(expected):] == expected
    assert platform == "darwin" or not any(text.startswith("QuickTime") for text in texts)


@pytest.mark.parametrize("platform", ["darwin", "win32"])
def test_no_harmony_installed_shows_disabled_line_with_places(player, menus, monkeypatch, tmp_path, platform):  # noqa: F811
    monkeypatch.setattr(harmony_apps, "WINDOWS_ROOT_ENVS", ("YC_TEST_PROGRAM_FILES",))
    monkeypatch.setenv("YC_TEST_PROGRAM_FILES", str(tmp_path / "empty program files"))
    drop_folder(player, "video", shot(tmp_path))
    text, enabled, tip, sub = harmony_menu(player, player.sidebar, mov_item(player, "tk1.mov"), menus, monkeypatch, platform)
    assert (text, enabled, sub) == (f"{HARMONY} — 하모니가 없습니다", False, None)
    places = harmony_apps.search_places(platform)
    assert places and tip == "찾아본 곳: " + ", ".join(places)


def test_looking_for_harmony_fails_shows_why_without_a_window(player, menus, monkeypatch, tmp_path, dialogs, capsys):  # noqa: F811
    def broken(platform=None, roots=None):
        raise PermissionError(13, "Permission denied", "/Applications")

    monkeypatch.setattr(harmony_apps, "find_harmony_apps", broken)
    drop_folder(player, "video", shot(tmp_path))
    dialogs.messages.clear()
    text, enabled, tip, _sub = harmony_menu(player, player.sidebar, mov_item(player, "tk1.mov"), menus, monkeypatch)
    assert (text, enabled) == (f"{HARMONY} — 하모니를 찾아보지 못했습니다", False)
    assert tip.startswith("PermissionError: ") and "Permission denied" in tip
    assert dialogs.messages == []
    assert "Traceback" in capsys.readouterr().err


def test_two_selected_says_pick_one(player, fake_harmony, menus, monkeypatch, tmp_path):  # noqa: F811
    folder = shot(tmp_path)
    write_test_video(str(folder / "tk3.mov"), frames=2, size=(32, 24))
    drop_folder(player, "video", folder)
    player.sidebar.clearSelection()
    mov_item(player, "tk1.mov").setSelected(True)
    mov_item(player, "tk3.mov").setSelected(True)
    right_click(player, player.sidebar, mov_item(player, "tk1.mov"), sys.platform, monkeypatch)
    text, enabled, _tip, sub = harmony_row(menus.shown[-1])
    assert (text, enabled, sub) == (f"{HARMONY} — 하나만 고르세요", False, None)


# ---------------------------------------------------------------- 작품 목록 — 경로 규칙


def test_job_list_item_is_linked_without_search(new_player, dialogs, work_area, fake_harmony, searches, menus,  # noqa: F811
                                                monkeypatch):
    player = job_list_player(new_player, work_area)
    text, enabled, _tip, sub = harmony_menu(player, player.sidebar, item_named(player.sidebar, "a.mov"), menus, monkeypatch)
    assert (text, enabled) == (HARMONY, True)
    assert [(label, on) for label, on, _tip, _sub in sub] == [(label, True) for label in APPS]
    assert sub[0][2] == f"{ENV_LATER} / job_01 / 001\n{fake_harmony.path('Harmony 24 Premium')}"
    assert sub[1][2] == f"{ENV_LATER} / job_01 / 001\n{fake_harmony.path('Harmony 27 Premium')}"
    QTest.qWait(int((sidebar_harmony.START_DELAY_S + 0.3) * 1000))
    assert searches == []


def test_job_list_item_outside_scene_frames_is_not_a_scene(new_player, dialogs, work_area, fake_harmony, searches,  # noqa: F811
                                                           menus, monkeypatch, fast_start):
    player = season_player(new_player, work_area)
    write_test_video(os.path.join(work_area.local, "bb", "BB_Season1", "job_01", "direct.mov"), frames=2, size=(32, 24))
    pick_job(player)
    text, enabled, tip, sub = harmony_menu(player, player.sidebar, item_named(player.sidebar, "direct.mov"), menus, monkeypatch)
    assert (text, enabled, sub) == (f"{HARMONY} — 하모니 씬 아님", False, None)
    assert tip == "작품 목록의 이 항목은 …/<job>/scene-<씬>/frames/ 바로 안에 있지 않습니다"
    settle(player)
    assert searches == []


# ---------------------------------------------------------------- 폴더 항목 — 이름으로 찾기


def test_folder_items_are_found_by_name_after_start_delay(player, fake_harmony, fake_db, searches, menus, monkeypatch,  # noqa: F811
                                                          tmp_path, capsys):
    folder = tmp_path / "renders"
    write_test_video(str(folder / "shot_a_v01.mov"), frames=2, size=(32, 24))
    make_seq(str(folder), "shot_b", [1, 2])
    drop_folder(player, "video", folder)
    assert player._harmony_start_timer.isActive() and searches == []  # 목록이 뜬 뒤 START_DELAY_S 뒤에 시작
    text, enabled, tip, sub = harmony_menu(player, player.sidebar, mov_item(player, "shot_a_v01.mov"), menus, monkeypatch)
    assert (text, enabled, sub) == (f"{HARMONY} — 씬 찾는 중…", False, None)
    assert tip == "폴더로 가져온 항목이라 하모니 데이터베이스에서 이름으로 씬을 찾는 중입니다 — 잠시 뒤 다시 여세요"

    wait_until(lambda: len(searches) == 1)
    settle(player)
    text, enabled, _tip, sub = harmony_menu(player, player.sidebar, mov_item(player, "shot_a_v01.mov"), menus, monkeypatch)
    assert (text, enabled) == (HARMONY, True) and [row[0] for row in sub] == APPS
    assert sub[0][2] == f"{ENV_LATER} / JOB_A / 010\n{fake_harmony.path('Harmony 24 Premium')}"
    text, enabled, tip, sub = harmony_menu(player, player.seq_sidebar, seq_item(player, "shot_b"), menus, monkeypatch)
    assert (text, enabled, sub) == (f"{HARMONY} — 하모니 씬을 찾지 못함", False, None)
    assert tip == f"{fake_db}/jobs/*/scene-*/frames 안에서 이름이 'shot_b'인 렌더를 찾지 못했습니다"

    out = capsys.readouterr().out.splitlines()
    assert f"[하모니] 씬 찾기 시작: 이름 2개 — {folder}" in out
    assert [line for line in out if line.startswith("[하모니] 씬 찾기 끝: 찾음 1개(여러 씬 0개)·못 찾음 1개, 씬 3개 ")]


def test_search_failure_is_a_tooltip_not_a_window(player, fake_harmony, fake_db, searches, menus, monkeypatch, tmp_path,  # noqa: F811
                                                  dialogs, capsys, fast_start):
    shutil.rmtree(fake_db)  # 데이터베이스 뿌리가 없음 (Mac: MAC_DB_ROOT, Windows: <드라이브>\USA_DB)
    drop_movie(player, tmp_path / "renders", "one.mov")
    dialogs.messages.clear()
    wait_until(lambda: len(searches) == 1)
    settle(player)
    text, enabled, tip, sub = harmony_menu(player, player.sidebar, mov_item(player, "one.mov"), menus, monkeypatch)
    assert (text, enabled, sub) == (f"{HARMONY} — 하모니 씬을 찾지 못함", False, None)
    assert tip.startswith("씬을 찾지 못했습니다: ") and tip.endswith(f"하모니 데이터베이스({fake_db})를 찾지 못했습니다")
    assert dialogs.messages == []
    err = capsys.readouterr().err
    assert "[하모니] 씬 찾기 실패: " in err and "Traceback" in err


def test_remembered_table_links_next_list_without_scanning(player, fake_harmony, fake_db, searches, menus, monkeypatch,  # noqa: F811
                                                           tmp_path, capsys, fast_start):
    drop_movie(player, tmp_path / "first", "shot_a_v01.mov")
    wait_until(lambda: len(searches) == 1)
    settle(player)
    second = tmp_path / "second"
    drop_movie(player, second, "shot_a_v01.mov")
    text, enabled, _tip, sub = harmony_menu(player, player.sidebar, mov_item(player, "shot_a_v01.mov"), menus, monkeypatch)
    assert (text, enabled) == (HARMONY, True) and [row[0] for row in sub] == APPS  # 곧바로 (시작 타이머가 돌기 전에도)
    settle(player)
    assert len(searches) == 1
    out = capsys.readouterr().out.splitlines()
    assert f"[하모니] 씬 찾기 없이 기억한 표로: 찾음 1개(여러 씬 0개)·못 찾음 0개 — {second}" in out


def test_new_name_rescans_once_per_list(player, fake_harmony, fake_db, searches, monkeypatch, tmp_path, fast_start):
    seq_resets = []
    player.seq_sidebar.model().modelReset.connect(lambda: seq_resets.append(1))
    folder = tmp_path / "renders"
    write_test_video(str(folder / "new_1.mov"), frames=2, size=(32, 24))
    make_seq(str(folder), "new_seq", [1, 2])
    drop_folder(player, "video", folder)
    wait_until(lambda: len(searches) == 1)
    settle(player)
    assert player._harmony_missed == {"new_1", "new_seq"}

    refresh(player)  # 바뀐 것 없음
    settle(player)
    assert len(searches) == 1
    resets = len(seq_resets)
    make_seq(str(folder), "new_seq", [3])  # 이름은 그대로 — Seq 목록만 다시 채워짐 (새 목록이 아님)
    refresh(player)
    settle(player)
    assert len(seq_resets) > resets and len(searches) == 1

    write_test_video(str(folder / "new_2.mov"), frames=2, size=(32, 24))  # 새 렌더 (새 이름)
    refresh(player)
    wait_until(lambda: len(searches) == 2)
    settle(player)
    assert player._harmony_missed == {"new_1", "new_seq", "new_2"}
    refresh(player)
    settle(player)
    assert len(searches) == 2  # 옛 못 찾은 이름 때문에 다시 훑지 않음

    drop_movie(player, tmp_path / "other", "new_1.mov")  # 새 목록 (같은 없는 이름)
    wait_until(lambda: len(searches) == 3)
    settle(player)


def test_list_replaced_mid_search_retargets_keys_and_resets_missed(player, fake_harmony, fake_searches, monkeypatch,  # noqa: F811
                                                                   tmp_path, capsys, fast_start):
    drop_movie(player, tmp_path / "first", "one.mov")
    wait_until(lambda: len(fake_searches) == 1)
    search = fake_searches[0]
    assert search.started and search.keys == {"one"}
    second = tmp_path / "second"
    drop_movie(player, second, "two.mov")
    wait_until(lambda: not player._harmony_start_timer.isActive())
    assert len(fake_searches) == 1 and search.key_sets[-1] == {"two"}

    search.finish({"shot_a_v01": (SceneRef("JOB_A", "010"),)})
    wait_until(lambda: player._harmony_search is None)
    out = capsys.readouterr().out.splitlines()
    assert [line for line in out if line.startswith("[하모니] 씬 찾기 끝: ") and line.endswith(f" — {second}")]
    assert player._harmony_missed == {"two"}


def test_no_search_without_harmony(player, fake_db, searches, tmp_path, fast_start):
    drop_movie(player, tmp_path / "renders", "one.mov")
    settle(player)
    QTest.qWait(100)
    assert searches == []


# ---------------------------------------------------------------- 바쁨 · 닫기


def test_busy_follows_playback_sliders_position_opening_and_thumbnails(player, fake_harmony, fake_searches, monkeypatch,  # noqa: F811
                                                                       tmp_path, fast_start):
    movie = write_test_video(str(tmp_path / "renders" / "one.mov"), frames=2, size=(32, 24))
    player.add_files_to_sidebar([movie])  # 열지 않고 목록에만 (재생 캡처 없음 — 위치는 아래 가짜 캡처로)
    wait_until(lambda: len(fake_searches) == 1)
    busy = fake_searches[0].busy
    player._harmony_tick_timer.stop()  # 틱은 시험이 시계와 함께 직접
    clock = SimpleNamespace(now=time.monotonic() + 1000.0)  # 진짜 시계로 적힌 움직임보다 늘 뒤
    monkeypatch.setattr(sidebar_harmony, "time", SimpleNamespace(monotonic=lambda: clock.now))

    def tick(advance=0.0):
        clock.now += advance
        player._harmony_tick()
        return busy()

    assert tick() is False  # 쉼
    player.timer.start(1000)
    assert tick() is True  # 재생
    player.timer.stop()
    assert tick(0.2) is True and tick(0.2) is False  # 멈춘 뒤 IDLE_S

    player.positionScroll.blockSignals(True)
    player.positionScroll.setSliderDown(True)
    assert tick() is True  # 슬라이더 누름
    player.positionScroll.setSliderDown(False)
    player.positionScroll.blockSignals(False)
    assert tick(0.4) is False

    position = [0.0]
    player.cap_a = SimpleNamespace(isOpened=lambda: True, get=lambda prop: position[0], release=lambda: None)
    try:
        tick()
        assert tick(0.4) is False
        position[0] = 5.0  # ←→·휠 — 재생 위치가 바뀜
        assert tick() is True and tick(0.4) is False
    finally:
        player.cap_a = None

    seen = []

    def open_capture(path):
        seen.append(busy())
        return None  # 열지 못함 — 기록만

    monkeypatch.setattr(player, "_open_movie_capture", open_capture)
    assert player.open_file("A", movie) is False
    assert seen == [True]  # 여는 중 (GUI가 막힌 동안은 틱이 돌지 못함 — open_file 맨 앞에서)
    assert tick(0.4) is False

    player.thumbnail_workers.append(SimpleNamespace(isRunning=lambda: False))
    try:
        assert tick() is True  # 사이드바 썸네일을 만드는 중
    finally:
        player.thumbnail_workers.clear()
    assert tick(0.4) is False


def test_window_close_stops_the_search(player, fake_harmony, fake_searches, tmp_path, fast_start):
    drop_movie(player, tmp_path / "renders", "one.mov")
    wait_until(lambda: len(fake_searches) == 1)
    search = fake_searches[0]
    player.close()
    assert search.stopped and player._harmony_search is None
    assert not player._harmony_start_timer.isActive() and not player._harmony_tick_timer.isActive()
    player.sidebar.addItem(QListWidgetItem("late.mov"))  # 닫힌 뒤 목록 변화
    player._harmony_start_if_needed()
    assert not player._harmony_start_timer.isActive() and len(fake_searches) == 1


# ---------------------------------------------------------------- 누르기 — 열기


def test_several_scenes_ask_and_cancel_opens_nothing(player, fake_harmony, fake_db, searches, job_tables, launches, menus,  # noqa: F811
                                                     monkeypatch, tmp_path, capsys, fast_start):
    drop_movie(player, tmp_path / "renders", "shot_x.mov")
    wait_until(lambda: len(searches) == 1)
    settle(player)
    _text, _on, _tip, sub = harmony_menu(player, player.sidebar, mov_item(player, "shot_x.mov"), menus, monkeypatch)
    assert sub[0][2] == f"씬 후보 2개 — 누른 뒤 고릅니다\n{fake_harmony.path('Harmony 24 Premium')}"
    asked = []

    def get_item(parent, title, label, items, current, editable):
        asked.append((title, label, list(items), current, editable))
        return "", False

    monkeypatch.setattr(QInputDialog, "getItem", get_item)
    menus.pick = (HARMONY, "Harmony 24 Premium")
    harmony_menu(player, player.sidebar, mov_item(player, "shot_x.mov"), menus, monkeypatch)
    assert asked == [("하모니로 열 씬 고르기", "이 이름의 렌더가 여러 씬에 있습니다. 열 씬을 고르세요:",
                      ["ENV_X / JOB_A / 011", "ENV_Y / JOB_B / 020"], 0, False)]
    assert launches.calls == []
    assert "[하모니] 씬을 고르지 않아 열지 않음 — shot_x.mov" in capsys.readouterr().out.splitlines()


def test_several_scenes_open_the_chosen_one(player, fake_harmony, fake_db, searches, job_tables, launches, menus,  # noqa: F811
                                            monkeypatch, tmp_path, dialogs, fast_start):
    drop_movie(player, tmp_path / "renders", "shot_x.mov")
    wait_until(lambda: len(searches) == 1)
    settle(player)
    monkeypatch.setattr(QInputDialog, "getItem", lambda parent, title, label, items, current, editable: (items[1], True))
    menus.pick = (HARMONY, "Harmony 24 Premium")
    harmony_menu(player, player.sidebar, mov_item(player, "shot_x.mov"), menus, monkeypatch)
    assert launches.calls == [(fake_harmony.path("Harmony 24 Premium"), "ENV_Y", "JOB_B", "020")]
    assert dialogs.errors() == []


def test_open_launches_with_env_job_scene_and_logs(new_player, dialogs, work_area, fake_harmony, fake_db, job_tables,  # noqa: F811
                                                   launches, menus, monkeypatch, capsys):
    add_job_list_scene(fake_db)
    job_tables.tables = [{"job_01": "ENV_X"}]
    player = job_list_player(new_player, work_area)
    item = item_named(player.sidebar, "a.mov")
    menus.pick = (HARMONY, "Harmony 24 Premium")
    harmony_menu(player, player.sidebar, item, menus, monkeypatch)
    app = harmony_apps.find_harmony_apps(sys.platform)[0]
    assert launches.calls == [(app.path, "ENV_X", "job_01", "001")]
    assert job_tables.calls == [(app.dbu, str(fake_db))]
    out = capsys.readouterr().out.splitlines()
    command = " ".join(harmony_scene.job_table_command(app.dbu, str(fake_db)))
    assert [line for line in out if line.startswith("[하모니] job 표 읽음: 1개 ") and line.endswith(f" — {command}")]
    assert "[하모니] 씬 열기: Harmony 24 Premium — ENV_X / job_01 / 001 (a.mov)" in out

    _text, _on, _tip, sub = harmony_menu(player, player.sidebar, item, menus, monkeypatch)  # 두 번째 — job 표는 다시 읽지 않음
    assert sub[0][2] == f"ENV_X / job_01 / 001\n{app.path}"  # 읽은 표의 환경
    assert len(launches.calls) == 2 and len(job_tables.calls) == 1
    assert dialogs.errors() == []


def test_open_hands_the_scene_command_to_open_with(new_player, dialogs, work_area, fake_harmony, fake_db, job_tables,  # noqa: F811
                                                   menus, monkeypatch):
    """harmony_apps.launch_scene(popen 기본 None)을 거쳐 open_with.launch가 기본 popen으로 받는지 — 띄우기는 그 자리에서 가로챔."""
    add_job_list_scene(fake_db)
    calls = []
    monkeypatch.setattr(open_with, "launch", lambda args, platform=None, **kwargs: calls.append((list(args), platform, kwargs)))
    player = job_list_player(new_player, work_area)
    menus.pick = (HARMONY, "Harmony 27 Premium")
    harmony_menu(player, player.sidebar, item_named(player.sidebar, "a.mov"), menus, monkeypatch)
    app = harmony_apps.find_harmony_apps(sys.platform)[1]
    assert calls == [(harmony_apps.scene_command(app, "ENV_X", "job_01", "001", sys.platform), sys.platform, {"dll_directory": None})]
    assert dialogs.errors() == []


def test_harmony_removed_after_menu_built_shows_error(new_player, dialogs, work_area, fake_harmony, fake_db, job_tables,  # noqa: F811
                                                      launches, monkeypatch):
    add_job_list_scene(fake_db)
    player = job_list_player(new_player, work_area)
    app_path = fake_harmony.path("Harmony 24 Premium")

    def exec_after_removing(menu, *_args):
        (shutil.rmtree if os.path.isdir(app_path) else os.remove)(app_path)  # 메뉴를 만든 뒤, 누르기 전에 지움
        find_action(menu, (HARMONY, "Harmony 24 Premium")).trigger()

    monkeypatch.setattr(QMenu, "exec_", exec_after_removing)
    player.sidebar.clearSelection()
    right_click(player, player.sidebar, item_named(player.sidebar, "a.mov"), sys.platform, monkeypatch)
    assert launches.calls == [] and job_tables.calls == []
    assert len(dialogs.criticals) == 1
    assert "하모니를 찾을 수 없습니다" in dialogs.criticals[0] and app_path in dialogs.criticals[0]


@pytest.mark.parametrize("tables, opened", [([{}, {}], False), ([{}, {"job_01": "ENV_X"}], True)])
def test_job_missing_from_table_rereads_once_then_errors(new_player, dialogs, work_area, fake_harmony, fake_db, job_tables,  # noqa: F811
                                                         launches, menus, monkeypatch, tables, opened):
    add_job_list_scene(fake_db)
    job_tables.tables = tables
    player = job_list_player(new_player, work_area)
    menus.pick = (HARMONY, "Harmony 24 Premium")
    harmony_menu(player, player.sidebar, item_named(player.sidebar, "a.mov"), menus, monkeypatch)
    assert len(job_tables.calls) == 2
    app = harmony_apps.find_harmony_apps(sys.platform)[0]
    if opened:
        assert launches.calls == [(app.path, "ENV_X", "job_01", "001")] and dialogs.errors() == []
        return
    assert launches.calls == []
    assert len(dialogs.criticals) == 1
    text = dialogs.criticals[0]
    assert "데이터베이스 job 표에 job_01이(가) 없습니다" in text
    assert "명령: " + " ".join(harmony_scene.job_table_command(app.dbu, str(fake_db))) in text


@pytest.mark.parametrize("failure", ["scene_folder", "dbu", "launch"])
def test_scene_folder_missing_dbu_failure_and_launch_failure_show_errors(new_player, dialogs, work_area, fake_harmony,  # noqa: F811
                                                                         fake_db, job_tables, launches, menus, monkeypatch,
                                                                         failure):
    reasons = {"scene_folder": "씬 폴더가 없습니다 (옮겨졌거나 지워짐)", "dbu": "dbu가 실패했습니다", "launch": "open이 종료 코드 1로 끝났습니다"}
    if failure != "scene_folder":
        add_job_list_scene(fake_db)
    if failure == "dbu":
        job_tables.fail = harmony_scene.DbuError("dbu가 실패했습니다\n명령: dbu -l -c -sh Name,Env jobs.db\n종료 코드 1")
    if failure == "launch":
        launches.fail = RuntimeError("다른 앱으로 열지 못했습니다 — open이 종료 코드 1로 끝났습니다.")
    player = job_list_player(new_player, work_area)
    menus.pick = (HARMONY, "Harmony 24 Premium")
    harmony_menu(player, player.sidebar, item_named(player.sidebar, "a.mov"), menus, monkeypatch)
    assert len(dialogs.criticals) == 1
    text = dialogs.criticals[0]
    assert "Harmony 24 Premium(으)로 씬을 열지 못했습니다 — a.mov" in text
    assert reasons[failure] in text and "Traceback" in text
    assert len(launches.calls) == (1 if failure == "launch" else 0)
