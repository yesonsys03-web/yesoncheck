"""사이드바 우클릭 '하모니로 씬 열기 ▸' (sidebar_harmony): Mov·Seq·All 메뉴의 '다른 앱으로 열기' 바로 아래 줄 — 그 PC의 하모니마다
한 항목. 작품 목록 항목은 경로 규칙으로 곧바로, 폴더 열기·끌어다 놓기 항목은 목록이 뜬 뒤 뒤에서 이름으로 찾아 둔 표로, 같은 이름이
여러 씬에 있으면 고르기, 누를 때의 실패는 오류 창, 찾기의 시작·끝·실패는 기록 줄과 메뉴 상태로만.

진짜 하모니·dbu·데이터베이스·NAS는 쓰지 않음: 하모니는 tmp 뿌리의 가짜 앱 폴더·exe(fake_harmony), 데이터베이스는 tmp 폴더(fake_db —
Mac은 MAC_DB_ROOT, Windows는 db_root의 드라이브 뿌리를 tmp로), dbu는 harmony_scene.read_job_table 대역(job_tables), 띄우기는
harmony_apps.launch_scene 기록기(launches). 이름은 모두 지어낸 것(JOB_A·shot_a_v01 …). 메뉴는 test_sidebar_open_with의 QMenu.exec_
가로채기(menus)로 글자 나무를 적고 pick의 길을 누름. 바꿔치기는 그 이름을 읽는 모듈에서(sidebar_harmony가 모듈 속성으로 부름).
"""

import functools
from unittest import mock
import os
import pathlib
import re
import shutil
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import pytest
from PyQt5 import sip
from PyQt5.QtCore import QEvent, Qt
from PyQt5.QtGui import QKeyEvent
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QAction, QApplication, QInputDialog, QListWidgetItem, QMenu

from tests.conftest import write_test_video
from tests.test_local_works_ui import outside, pick, register  # noqa: F401 (outside: fixture)
from tests.test_sequence_capture import make_seq
from tests.test_sidebar_all_tab import all_item, show_all_tab
from tests.test_sidebar_open_with import (OTHER_APPS, QUICKTIME, find_action, menu_tree, menus, mov_item,  # noqa: F401 (menus: fixture)
                                          right_click)
from tests.test_sidebar_refresh import refresh
from tests.test_sidebar_seq_tab import seq_item, shot
from tests.test_thumbnails import drop_folder, wait_until
from tests.test_work_paths_ui import make_config, new_player  # noqa: F401 (new_player: fixture)
from yesoncheck import app as app_module
from yesoncheck import (harmony_apps, harmony_scene, harmony_scene_search, mac_prefs, manual_content, manual_content_en,
                        open_with, player_menus, sidebar_harmony, ui_text)
from yesoncheck.harmony_scene import SceneRef

HARMONY = "하모니로 씬 열기"
APPS = ["Harmony 24 Premium", "Harmony 27 Premium"]
H_MARK = " (H)"  # 단축키 H가 쓸 하모니 줄 끝 (2026-12-10)
SHOWN = [APPS[0], APPS[1] + H_MARK]  # 메뉴의 하모니 줄 — 기억한 하모니가 없으면 가장 높은 버전에 (H)
ENV_LATER = "(환경은 열 때 읽음)"
CURRENT = "Current Version"  # 하모니 열기 창의 버전 목록 첫 줄과 같은 글 (한/영 같음 — 사용자 결정 2026-12-10)
LOADING = "버전 읽는 중…"
VERSIONS_FAILED = "버전을 읽지 못함"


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
    Mac은 MAC_DB_ROOT가 이 폴더(실행 OS와 상관없이 — to_native도 이 뿌리는 그대로), Windows는 db_root의 드라이브 뿌리(%SystemDrive%\\ 자리)를 이 폴더의 부모로."""
    db = tmp_path / "drive" / harmony_scene.DB_FOLDER_NAME
    for job, scene, render in (("JOB_A", "010", "shot_a_v01.mov"), ("JOB_B", "020", "shot_x.mov"), ("JOB_A", "011", "shot_x.mov")):
        scene_dir = db / "jobs" / job / f"scene-{scene}"
        (scene_dir / "frames").mkdir(parents=True)
        (scene_dir / "frames" / render).write_bytes(b"")
        (scene_dir / "stage").mkdir()
    monkeypatch.setattr(harmony_scene, "MAC_DB_ROOT", str(db))
    # paths.to_native는 실행 중인 OS(IS_WINDOWS)를 봐서 Windows에서는 Mac 경로를 못 풂 — Mac 흉내가 실행 OS에 기대지 않게 이 뿌리만 그대로 돌려줌
    real_to_native = harmony_scene.paths.to_native
    monkeypatch.setattr(harmony_scene.paths, "to_native",
                        lambda path, *a, **k: path if path == str(db) else real_to_native(path, *a, **k))
    monkeypatch.setattr(harmony_scene, "db_root", functools.partial(harmony_scene.db_root, drive_root=str(db.parent)))
    return db


def add_job_list_scene(db):
    """작품 목록 시험의 씬(job_01/scene-001)을 데이터베이스에 — 이름 찾기 시험의 씬 수(3개)에 들지 않게 따로."""
    (db / "jobs" / "job_01" / "scene-001" / "stage").mkdir(parents=True)


@pytest.fixture
def launches(monkeypatch):
    """harmony_apps.launch_scene 기록기 — calls: [(앱 경로, 환경, job, 씬)], versions: 같은 차례의 version(씬 버전 번호 또는 None).
    fail에 예외를 넣으면 적은 뒤 그 예외를 냄."""
    rec = SimpleNamespace(calls=[], versions=[], fail=None)

    def launch_scene(app, env, job, scene, platform=None, popen=None, dll_directory=None, version=None):
        rec.calls.append((app.path, env, job, scene))
        rec.versions.append(version)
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

    def finish(self, table, root="/db", unreadable=()):
        self._result = harmony_scene_search.SearchResult(root, table, self.keys, 3, tuple(unreadable), 0.1)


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


def job_list_player(new_player, work_area, extra=()):  # noqa: F811
    """작품 SHOW_X → SEASON_A → job_01을 고른 창 (job_01/scene-001/frames/a.mov, 옆 job_02/scene-001/frames/b.mov) — 이름은 모두
    지어낸 것. extra: 고르기 전에 job_01 안에 더 둘 영상 (job 폴더에서의 상대 경로)."""
    season = os.path.join(work_area.local, "show_x", "SEASON_A")
    write_test_video(os.path.join(season, "job_01", "scene-001", "frames", "a.mov"), frames=2, size=(32, 24))
    write_test_video(os.path.join(season, "job_02", "scene-001", "frames", "b.mov"), frames=2, size=(32, 24))
    for name in extra:
        write_test_video(os.path.join(season, "job_01", name), frames=2, size=(32, 24))
    player = new_player(make_config(work_area.local, {"SHOW_X": work_area.stored + "/show_x"}, work_area.path_map))
    player.workComboBox.setCurrentText("SHOW_X")
    player.seasonComboBox.setCurrentText("SEASON_A")
    player.jobComboBox.setCurrentText("job_01")
    return player


def fire_start(player):
    """시작 타이머를 기다리지 않고 지금 돌림 (타이머는 멈춤) — 찾기가 끝나는 때와 타이머의 차례를 시험이 정할 때."""
    player._harmony_start_timer.stop()
    player._harmony_start_if_needed()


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


def test_two_selected_says_pick_one(player, fake_harmony, fake_db, menus, monkeypatch, tmp_path):  # noqa: F811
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
    assert [(label, on) for label, on, _tip, _sub in sub] == [(label, True) for label in SHOWN]
    assert sub[0][2] == f"{ENV_LATER} / job_01 / 001\n{fake_harmony.path('Harmony 24 Premium')}"
    assert sub[1][2] == f"{ENV_LATER} / job_01 / 001\n{fake_harmony.path('Harmony 27 Premium')}"
    QTest.qWait(int((sidebar_harmony.START_DELAY_S + 0.3) * 1000))
    assert searches == []


def test_job_list_item_outside_scene_frames_is_not_a_scene(new_player, dialogs, work_area, fake_harmony, searches,  # noqa: F811
                                                           menus, monkeypatch, fast_start):
    player = job_list_player(new_player, work_area, extra=["direct.mov"])  # job 폴더 바로 안 — scene-*/frames 밖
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
    assert (text, enabled) == (HARMONY, True) and [row[0] for row in sub] == SHOWN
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
    assert tip == f"씬을 찾지 못했습니다: HarmonyDbMissing: 하모니 데이터베이스({fake_db})를 찾지 못했습니다"  # 글 첫 줄 (검토 고침)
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
    assert (text, enabled) == (HARMONY, True) and [row[0] for row in sub] == SHOWN  # 곧바로 (시작 타이머가 돌기 전에도)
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


def test_rescan_with_unreadable_folders_keeps_old_links_and_settles_nothing(player, fake_harmony, fake_searches, menus,  # noqa: F811
                                                                           monkeypatch, tmp_path, capsys, slow_start):
    """다시 훑기에 읽지 못한 폴더가 있으면(NAS가 잠깐 끊김 — 끝 검토 M1): 읽지 못한 폴더 아래 씬의 옛 연결은 남기고 새로 읽은 것은 새
    것으로, 그 결과로 못 찾은 이름을 '이 목록에서 훑었는데 없던 이름'으로 굳히지 않고(그 목록에서 다시 훑음), 못 찾음 툴팁에 읽지 못한
    폴더 수."""
    a, b, c = SceneRef("JOB_A", "010"), SceneRef("JOB_B", "020"), SceneRef("JOB_C", "030")
    for name in ("kept.mov", "moved.mov"):
        write_test_video(str(tmp_path / "first" / name), frames=2, size=(32, 24))
    drop_folder(player, "video", tmp_path / "first")
    fire_start(player)
    fake_searches[0].finish({"kept": (a,), "moved": (b,)}, root="/db")
    wait_until(lambda: player._harmony_search is None)

    second = tmp_path / "second"
    for name in ("kept.mov", "moved.mov", "new.mov"):
        write_test_video(str(second / name), frames=2, size=(32, 24))
    drop_folder(player, "video", second)
    fire_start(player)
    assert len(fake_searches) == 2
    unreadable = [(os.path.join("/db", "jobs", "JOB_A"), "PermissionError: [Errno 13] Permission denied")]
    fake_searches[1].finish({"moved": (c,)}, root="/db", unreadable=unreadable)
    wait_until(lambda: player._harmony_search is None)
    assert player._harmony_table == {"kept": (a,), "moved": (c,)}
    assert player._harmony_missed == set()
    assert " · 읽지 못한 폴더 1개" in capsys.readouterr().out

    text, enabled, tip, sub = harmony_menu(player, player.sidebar, mov_item(player, "new.mov"), menus, monkeypatch)
    assert (text, enabled, sub) == (f"{HARMONY} — 하모니 씬을 찾지 못함", False, None)
    assert tip == "/db/jobs/*/scene-*/frames 안에서 이름이 'new'인 렌더를 찾지 못했습니다\n읽지 못한 폴더 1개 — 기록 참고"
    text, enabled, _tip, _sub = harmony_menu(player, player.sidebar, mov_item(player, "kept.mov"), menus, monkeypatch)
    assert (text, enabled) == (HARMONY, True)  # 옛 연결 그대로
    fire_start(player)
    assert len(fake_searches) == 3 and fake_searches[2].keys == {"kept", "moved", "new"}  # 굳히지 않았으므로 이 목록에서 다시 훑음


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


@pytest.fixture
def slow_start(monkeypatch):
    """시작 타이머가 시험 동안 저절로 돌지 않게 — 시작은 fire_start로."""
    monkeypatch.setattr(sidebar_harmony, "START_DELAY_S", 60.0)


def test_scan_ending_after_the_list_was_replaced_keeps_the_new_lists_rescan(player, fake_harmony, fake_searches, tmp_path,
                                                                            capsys, slow_start):
    """찾는 중에 새 목록이 뜨고 시작 타이머가 돌기 전에 찾기가 끝남 → 옛 목록의 못 찾은 이름이 새 목록의 '훑었는데 없던 이름'이 되지
    않음 (같은 이름이 새 목록에 있으면 그 목록의 다시 훑기 한 번이 남음 — 검토 고침 1a)."""
    drop_movie(player, tmp_path / "first", "one.mov")
    fire_start(player)
    search = fake_searches[0]
    drop_movie(player, tmp_path / "second", "one.mov")  # 새 목록 — 같은 이름 (그사이 데이터베이스에 렌더됐을 수 있음)
    assert player._harmony_start_timer.isActive() and search.key_sets[-1] == frozenset()
    search.finish({"shot_a_v01": (SceneRef("JOB_A", "010"),)})
    wait_until(lambda: player._harmony_search is None)
    assert player._harmony_missed == set()
    out = capsys.readouterr().out.splitlines()
    assert [line for line in out if line.startswith("[하모니] 씬 찾기 끝: 찾음 0개(여러 씬 0개)·못 찾음 0개, ")
            and line.endswith(" — (목록이 바뀜)")]
    fire_start(player)
    assert len(fake_searches) == 2 and fake_searches[1].keys == {"one"}


def test_job_list_opened_mid_search_drops_the_old_names(new_player, dialogs, work_area, fake_harmony, fake_searches,  # noqa: F811
                                                        tmp_path, capsys, slow_start):
    """찾는 중에 이름으로 찾을 항목이 없는 작품 목록으로 바뀜 → 찾을 열쇠를 비움 — 그 목록에 나중에 따로 더한 파일은 다시 훑음 (검토 고침 1b)."""
    player = job_list_player(new_player, work_area)
    folder = tmp_path / "renders"
    drop_movie(player, folder, "one.mov")
    fire_start(player)
    search = fake_searches[0]
    player.jobComboBox.setCurrentText("job_02")  # 작품 목록 — scene-*/frames 안의 항목뿐
    fire_start(player)
    assert search.key_sets[-1] == frozenset()
    search.finish({})
    wait_until(lambda: player._harmony_search is None)
    assert player._harmony_missed == set()
    assert [line for line in capsys.readouterr().out.splitlines()
            if line.startswith("[하모니] 씬 찾기 끝: ") and line.endswith(" — (목록이 바뀜)")]
    player.add_files_to_sidebar([str(folder / "one.mov")])  # 그 목록에 따로 더한 파일
    fire_start(player)
    assert len(fake_searches) == 2 and fake_searches[1].keys == {"one"}


def test_search_that_cannot_start_is_reported_not_left_searching(player, fake_harmony, fake_searches, menus, monkeypatch,  # noqa: F811
                                                                 tmp_path, dialogs, capsys, slow_start):
    """찾기 스레드를 띄우지 못하면 '찾는 중'에 머물지 않음: 기록(stderr)에 트레이스백, 메뉴는 '찾지 못함' + 사유, 창 없음 (검토 고침 4)."""
    started = []

    def cannot_start(self):
        started.append(self)
        raise RuntimeError("can't start new thread")

    monkeypatch.setattr(FakeSearch, "start", cannot_start)
    drop_movie(player, tmp_path / "renders", "one.mov")
    dialogs.messages.clear()
    fire_start(player)
    assert len(started) == 1 and started[0].stopped  # 띄운 갈래가 있으면 멈추게
    assert player._harmony_search is None and not player._harmony_tick_timer.isActive()
    text, enabled, tip, sub = harmony_menu(player, player.sidebar, mov_item(player, "one.mov"), menus, monkeypatch)
    assert (text, enabled, sub) == (f"{HARMONY} — 하모니 씬을 찾지 못함", False, None)
    assert tip == "씬을 찾지 못했습니다: RuntimeError: can't start new thread"
    err = capsys.readouterr().err
    assert "[하모니] 씬 찾기를 시작하지 못했습니다" in err and "Traceback" in err
    assert dialogs.messages == []


def test_conftest_hides_this_machines_harmony_and_database():
    """시험마다 이 기계의 하모니·데이터베이스를 보지 않음 — Mac(MAC_DB_ROOT)·Windows(%SystemDrive% 자리) 모두 없는 곳 (검토 고침 3)."""
    assert harmony_apps.find_harmony_apps("darwin") == [] and harmony_apps.find_harmony_apps("win32") == []
    for platform, missing in (("darwin", "no_such_usa_db"), ("win32", "no_such_system_drive")):
        with pytest.raises(harmony_scene.HarmonyDbMissing, match=missing):
            harmony_scene.db_root(platform)


def test_no_search_without_harmony(player, fake_db, searches, tmp_path, fast_start):
    drop_movie(player, tmp_path / "renders", "one.mov")
    settle(player)
    QTest.qWait(100)
    assert searches == []


# ---------------------------------------------------------------- 이름으로 찾지 않는 항목 (스펙 §5.2 — 끝 검토 I2)


NOT_SEARCHED_TIP = ("이 항목은 …/<job>/scene-<씬>/frames/ 바로 안에 있지 않고, 이름으로 씬 찾기는 폴더 열기·끌어다 놓기로 넣은 항목만 "
                    "합니다 — 그 폴더를 폴더 열기로 열면 찾습니다")


def test_file_received_when_the_window_opened_is_not_looked_up_by_name(player, fake_harmony, fake_db, searches, menus,  # noqa: F811
                                                                       monkeypatch, tmp_path, fast_start):
    """창을 열 때 받은 파일(Finder 더블클릭·다음으로 열기·새 창 — app.open_startup_file → list_opened_video)은 이름으로 찾지 않음:
    창(프로세스)마다 데이터베이스 전체를 훑지 않게. 데이터베이스에 있는 이름이어도 메뉴는 꺼진 '하모니 씬 아님' + 사실대로의 툴팁."""
    movie = write_test_video(str(tmp_path / "renders" / "shot_a_v01.mov"), frames=2, size=(32, 24))
    app_module.open_startup_file(player, movie)
    assert player.sidebar.count() == 1
    settle(player)
    assert searches == []
    text, enabled, tip, sub = harmony_menu(player, player.sidebar, mov_item(player, "shot_a_v01.mov"), menus, monkeypatch)
    assert (text, enabled, sub) == (f"{HARMONY} — 하모니 씬 아님", False, None)
    assert tip == NOT_SEARCHED_TIP


def test_this_pcs_work_list_is_not_looked_up_by_name(outside, dialogs, fake_harmony, fake_db, searches, menus, monkeypatch,  # noqa: F811
                                                     tmp_path, fast_start):
    """회사 밖 PC의 '이 PC의 작품' 목록(작품 고르기 → 폴더 열기 규칙)도 이름으로 찾지 않음 — 사내 작품 목록처럼 고를 때마다 훑지 않게."""
    work = tmp_path / "projects" / "MyShow"
    write_test_video(str(work / "ep01" / "shot_a_v01.mov"), frames=2, size=(32, 24))
    player = outside()
    register(player, "MyShow", str(work), 0)
    pick(player.workComboBox, "MyShow")
    assert player.sidebar.count() == 1
    settle(player)
    assert searches == []
    text, enabled, tip, sub = harmony_menu(player, player.sidebar, mov_item(player, "shot_a_v01.mov"), menus, monkeypatch)
    assert (text, enabled, sub) == (f"{HARMONY} — 하모니 씬 아님", False, None)
    assert tip == NOT_SEARCHED_TIP


def test_open_folder_and_brought_in_files_are_still_looked_up_by_name(player, fake_harmony, fake_searches, tmp_path, slow_start):
    """받은 파일 옆에 '폴더 열기'로 고른 파일(끌어다 놓은 파일과 같은 길)은 찾고, 받은 파일의 폴더를 폴더 열기로 열면 그 파일도 찾음."""
    received = write_test_video(str(tmp_path / "received" / "got.mov"), frames=2, size=(32, 24))
    app_module.open_startup_file(player, received)
    brought = write_test_video(str(tmp_path / "picked" / "brought.mov"), frames=2, size=(32, 24))
    player.open_picked_paths([brought])
    assert player.sidebar.count() == 2
    fire_start(player)
    assert len(fake_searches) == 1 and fake_searches[0].keys == {"brought"}
    player.load_videos_from_folder(str(tmp_path / "received"))  # 폴더 열기 — 새 목록
    fire_start(player)
    assert len(fake_searches) == 1 and fake_searches[0].key_sets[-1] == {"got"}


# ---------------------------------------------------------------- 바쁨 · 닫기


def busy_rig(player, fake_searches, monkeypatch, tmp_path):
    """가짜 찾기 하나를 띄우고 sidebar_harmony.time을 시험 시계로 → (영상 경로, 시계, tick, busy). tick(advance)는 시계를 advance초
    옮기고 틱 하나를 돌린 뒤 찾기 스레드가 볼 바쁨(busy())을 돌려줌. 틱 타이머는 멈춤(틱은 시험이 직접)."""
    movie = write_test_video(str(tmp_path / "renders" / "one.mov"), frames=2, size=(32, 24))
    player.add_files_to_sidebar([movie])  # 열지 않고 목록에만 (재생 캡처 없음 — 위치는 가짜 캡처로)
    wait_until(lambda: len(fake_searches) == 1)
    busy = fake_searches[0].busy
    player._harmony_tick_timer.stop()
    clock = SimpleNamespace(now=time.monotonic() + 1000.0)  # 진짜 시계로 적힌 움직임보다 늘 뒤
    monkeypatch.setattr(sidebar_harmony, "time", SimpleNamespace(monotonic=lambda: clock.now))

    def tick(advance=0.0):
        clock.now += advance
        player._harmony_tick()
        return busy()

    return movie, clock, tick, busy


def test_busy_follows_playback_sliders_position_opening_and_thumbnails(player, fake_harmony, fake_searches, monkeypatch,  # noqa: F811
                                                                       tmp_path, fast_start):
    movie, _clock, tick, busy = busy_rig(player, fake_searches, monkeypatch, tmp_path)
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
    assert tick() is True and tick(0.4) is False  # 연 뒤 IDLE_S

    player.thumbnail_workers.append(SimpleNamespace(isRunning=lambda: False))
    try:
        assert tick() is True  # 사이드바 썸네일을 만드는 중
    finally:
        player.thumbnail_workers.clear()
    assert tick(0.4) is False


def test_busy_lasts_idle_s_after_a_slow_open(player, fake_harmony, fake_searches, monkeypatch, tmp_path, fast_start):
    """여는 데 IDLE_S보다 오래 걸려도(NAS·4K) 연 뒤 IDLE_S 동안 바쁨 — 새 파일의 첫 화면·채움과 찾기 4갈래가 겹치지 않게. ↑↓로 파일을
    넘기면 재생 위치는 늘 처음이라 위치 변화로는 잡히지 않음 (검토 고침 2)."""
    movie, clock, tick, _busy = busy_rig(player, fake_searches, monkeypatch, tmp_path)
    assert tick() is False

    def slow_open(path):
        clock.now += 1.0  # 여는 동안 GUI가 막힘 — 틱이 돌지 못함
        return None

    monkeypatch.setattr(player, "_open_movie_capture", slow_open)
    player.open_file("A", movie)
    assert tick() is True  # 연 뒤 첫 틱
    assert tick(0.2) is True and tick(0.2) is False  # 연 뒤부터 IDLE_S


def test_busy_right_after_play_before_the_next_tick(player, fake_harmony, fake_searches, monkeypatch, tmp_path, fast_start):
    """재생을 시작하면(Space — play_video) 다음 틱(SEARCH_TICK_MS) 전에도 곧바로 바쁨 — 재생 첫 100ms 동안 4갈래로 읽지 않게 (끝 검토 M6)."""
    movie, _clock, tick, busy = busy_rig(player, fake_searches, monkeypatch, tmp_path)
    assert player.open_file("A", movie)
    tick()
    tick(0.4)
    assert tick(0.4) is False  # 연 뒤 IDLE_S가 지나 쉼
    player.play_video()
    try:
        assert player.timer.isActive() and busy() is True  # 틱 없이 곧바로
    finally:
        player.pause_video()


def test_window_close_stops_the_search(player, fake_harmony, fake_searches, tmp_path, fast_start):
    drop_movie(player, tmp_path / "renders", "one.mov")
    wait_until(lambda: len(fake_searches) == 1)
    search = fake_searches[0]
    player.close()
    assert search.stopped and player._harmony_search is None
    assert not player._harmony_start_timer.isActive() and not player._harmony_tick_timer.isActive()
    late = QListWidgetItem("late.mov")  # 닫힌 뒤 목록 변화 — 이름으로 찾을 항목 (닫힘 확인이 없으면 새 찾기가 생김)
    late.setData(Qt.UserRole, str(tmp_path / "renders" / "late.mov"))
    player.sidebar.addItem(late)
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
    menus.pick = (HARMONY, "Harmony 24 Premium", CURRENT)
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
    menus.pick = (HARMONY, "Harmony 27 Premium", CURRENT)
    harmony_menu(player, player.sidebar, item_named(player.sidebar, "a.mov"), menus, monkeypatch)
    app = harmony_apps.find_harmony_apps(sys.platform)[1]
    assert calls == [(harmony_apps.scene_command(app, "ENV_X", "job_01", "001", sys.platform), sys.platform, {"dll_directory": None, "no_console": True})]
    assert dialogs.errors() == []


def test_harmony_removed_after_menu_built_shows_error(new_player, dialogs, work_area, fake_harmony, fake_db, job_tables,  # noqa: F811
                                                      launches, monkeypatch):
    add_job_list_scene(fake_db)
    player = job_list_player(new_player, work_area)
    app_path = fake_harmony.path("Harmony 24 Premium")

    def exec_after_removing(menu, *_args):
        (shutil.rmtree if os.path.isdir(app_path) else os.remove)(app_path)  # 메뉴를 만든 뒤, 누르기 전에 지움
        find_action(menu, (HARMONY, "Harmony 24 Premium", CURRENT)).trigger()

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
    menus.pick = (HARMONY, "Harmony 24 Premium", CURRENT)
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
    menus.pick = (HARMONY, "Harmony 24 Premium", CURRENT)
    harmony_menu(player, player.sidebar, item_named(player.sidebar, "a.mov"), menus, monkeypatch)
    assert len(dialogs.criticals) == 1
    text = dialogs.criticals[0]
    assert "Harmony 24 Premium(으)로 씬을 열지 못했습니다 — a.mov" in text
    assert reasons[failure] in text and "Traceback" in text
    assert len(launches.calls) == (1 if failure == "launch" else 0)


def _dbu_failure_case(kind):
    if kind == "exit":
        error = harmony_scene.DbuError("dbu가 실패했습니다\n명령: dbu -l -c -sh Name,Env jobs.db\n종료 코드 1", returncode=1)
    else:
        error = harmony_scene.DbuError({"missing": "dbu를 찾지 못했습니다: dbu", "timeout": "dbu가 30초 안에 끝나지 않았습니다",
                                        "parse": "dbu 출력을 해석하지 못했습니다: x"}[kind])
    return error


@pytest.mark.parametrize("platform, kind, hinted", [("darwin", "exit", True), ("darwin", "missing", False),
                                                    ("darwin", "timeout", False), ("darwin", "parse", False),
                                                    ("win32", "exit", False)])
def test_dbu_failure_gets_the_local_network_hint_only_for_a_nonzero_exit_on_mac(
        new_player, dialogs, work_area, fake_harmony, fake_db, job_tables, launches, menus, monkeypatch,  # noqa: F811
        platform, kind, hinted):
    add_job_list_scene(fake_db)
    job_tables.fail = _dbu_failure_case(kind)
    player = job_list_player(new_player, work_area)
    menus.pick = (HARMONY, "Harmony 24 Premium", CURRENT)
    harmony_menu(player, player.sidebar, item_named(player.sidebar, "a.mov"), menus, monkeypatch, platform)
    assert len(dialogs.criticals) == 1
    text = dialogs.criticals[0]
    assert (sidebar_harmony.LOCAL_NETWORK_HINT in text) is hinted
    assert "Traceback" in text and "Harmony 24 Premium(으)로 씬을 열지 못했습니다" in text
    if hinted:
        assert text.startswith(sidebar_harmony.LOCAL_NETWORK_HINT)
        assert "로컬 네트워크" in sidebar_harmony.LOCAL_NETWORK_HINT and "YesonCheck_Autocut_" in sidebar_harmony.LOCAL_NETWORK_HINT


def test_dbu_failure_logs_the_full_output_while_the_window_shows_the_first_lines(
        new_player, dialogs, work_area, fake_harmony, fake_db, job_tables, launches, menus, monkeypatch, capsys):  # noqa: F811
    add_job_list_scene(fake_db)
    out = "\n".join(f"JOB_{i},ENV_X" for i in range(152)) + "\n"
    command = ["dbu", "-l"]
    done = SimpleNamespace(returncode=0, stdout=out, stderr="err text")
    job_tables.fail = harmony_scene.DbuError(
        f"dbu 출력을 해석하지 못했습니다: x\n{harmony_scene._dbu_detail(command, done)}", stderr="err text", stdout=out)
    player = job_list_player(new_player, work_area)
    menus.pick = (HARMONY, "Harmony 24 Premium", CURRENT)
    capsys.readouterr()
    harmony_menu(player, player.sidebar, item_named(player.sidebar, "a.mov"), menus, monkeypatch)
    text = dialogs.criticals[0]
    assert "dbu 출력을 해석하지 못했습니다" in text and "종료 코드 0" in text and "err text" in text and "… 외 132줄" in text
    assert "JOB_20,ENV_X" not in text
    err = capsys.readouterr().err
    assert all(f"JOB_{i},ENV_X" in err for i in range(152)) and "err text" in err


def test_job_missing_from_table_logs_the_full_table_output_while_the_window_shows_20_lines(
        new_player, dialogs, work_area, fake_harmony, fake_db, job_tables, launches, menus, monkeypatch, capsys):  # noqa: F811
    add_job_list_scene(fake_db)
    job_tables.tables = [{f"JOB_{i}": "ENV_X" for i in range(152)}]
    player = job_list_player(new_player, work_area)
    menus.pick = (HARMONY, "Harmony 24 Premium", CURRENT)
    capsys.readouterr()
    harmony_menu(player, player.sidebar, item_named(player.sidebar, "a.mov"), menus, monkeypatch)
    text = dialogs.criticals[0]
    assert "데이터베이스 job 표에 job_01이(가) 없습니다" in text and "… 외 132줄" in text and "JOB_20,ENV_X" not in text
    err = capsys.readouterr().err
    assert all(f"JOB_{i},ENV_X" in err for i in range(152))
    assert err.count("JOB_100,ENV_X") == 1  # 전체 출력은 한 번 (트레이스백의 예외 글에는 앞 줄만)


def test_other_failures_get_no_local_network_hint_on_mac(new_player, dialogs, work_area, fake_harmony, fake_db, job_tables,  # noqa: F811
                                                         launches, menus, monkeypatch):
    job_tables.tables = [{"job_01": "ENV_X"}]  # job은 있으나 씬 폴더가 없음 (fake_db에 job_01 씬을 만들지 않음)
    player = job_list_player(new_player, work_area)
    menus.pick = (HARMONY, "Harmony 24 Premium", CURRENT)
    harmony_menu(player, player.sidebar, item_named(player.sidebar, "a.mov"), menus, monkeypatch, "darwin")
    assert len(dialogs.criticals) == 1
    assert "씬 폴더가 없습니다" in dialogs.criticals[0] and sidebar_harmony.LOCAL_NETWORK_HINT not in dialogs.criticals[0]


# ---------------------------------------------------------------- 씬 버전 고르기 (2026-12-10 — 하모니 버전 ▸ Current Version·씬 버전들)


@pytest.fixture
def versions_dbu(monkeypatch):
    """open_with.run_captured 대역 — 버전 읽기의 dbu 두 번(버전 표 `ID,Name`·씬 표 `Name,CurrentVersion`). 부른 스레드·명령을 적고
    gate가 열릴 때까지 기다린 뒤 돌려줌(gate는 처음에 닫힘 — 결과가 오는 때를 시험이 정함; 끝나면 열어 남은 스레드가 나가게).
    code·err로 0 아닌 종료, fail에 예외를 넣으면 그 예외. 버전 이름은 지어낸 것."""
    rec = SimpleNamespace(calls=[], threads=[], gate=threading.Event(), code=0, err="", fail=None, fail_dbu=None,
                          versions="1,\n16,take_b\n17,take_c\n2,\n", current="000,3\n001,17\n")

    def run_captured(args, timeout_s, **_kwargs):
        rec.threads.append(threading.get_ident())
        rec.calls.append(list(args))
        assert rec.gate.wait(10), "시험이 gate를 열지 않았습니다"
        if rec.fail and (rec.fail_dbu is None or args[0] == rec.fail_dbu):  # fail_dbu: 그 dbu(하모니)로 읽을 때만 실패
            raise rec.fail
        out = rec.versions if harmony_scene.VERSIONS_FIELDS in args else rec.current
        return subprocess.CompletedProcess(list(args), rec.code, out, rec.err)

    monkeypatch.setattr(open_with, "run_captured", run_captured)
    yield rec
    rec.gate.set()


@pytest.fixture
def held(monkeypatch):
    """QMenu.exec_ 대역: 띄운 메뉴를 적고 곧바로 돌아감 — 메뉴는 열린 채로 남은 셈(닫힘은 시험이 aboutToHide로, 지움은 sip.delete로)."""
    shown = []
    monkeypatch.setattr(QMenu, "exec_", lambda menu, *_args: shown.append(menu))
    return shown


def app_menus(harmony):
    """'하모니로 씬 열기' 칸 안의 하모니별 하위 메뉴 (하모니 차례)."""
    return [action.menu() for action in harmony.actions() if action.menu()]


def show_all_apps(harmony):
    """하모니 줄을 하나씩 엶(aboutToShow)."""
    for app_menu in app_menus(harmony):
        app_menu.aboutToShow.emit()


def dbu_of(label):
    return next(app for app in harmony_apps.find_harmony_apps(sys.platform) if app.label == label).dbu


def open_harmony(player, item, held, monkeypatch, platform=None, show=True):
    """Mov 항목 하나를 고르고 우클릭 → (메뉴, '하모니로 씬 열기' 칸). show면 그 칸을 엶(aboutToShow — 버전 읽기가 시작됨)."""
    player.sidebar.clearSelection()
    right_click(player, player.sidebar, item, platform or sys.platform, monkeypatch)
    menu = held[-1]
    harmony = next(action.menu() for action in menu.actions() if action.menu() and action.text() == ui_text.text("harmony.menu"))
    if show:
        harmony.aboutToShow.emit()
    return menu, harmony


def versions_settled(player):
    """뒤에서 도는 버전 읽기를 GUI 틱이 모두 받을 때까지 (gate를 연 뒤)."""
    wait_until(lambda: not player._harmony_version_reads)


def qt_menu_calls(monkeypatch):
    """메뉴 줄을 바꾸는 Qt 호출(QMenu.addAction·removeAction, QAction.setText·setToolTip·setEnabled)을 부른 스레드와 함께 적음 —
    결과를 GUI 스레드에서만 메뉴에 놓는지 (뒤 스레드가 Qt 객체를 건드리면 여기 적힘)."""
    calls = []
    for cls, name in ((QMenu, "addAction"), (QMenu, "removeAction"), (QAction, "setText"), (QAction, "setToolTip"),
                      (QAction, "setEnabled")):
        def spy(self, *args, _original=getattr(cls, name), _name=name, **kwargs):
            calls.append((_name, threading.get_ident()))
            return _original(self, *args, **kwargs)

        monkeypatch.setattr(cls, name, spy)
    return calls


def test_single_scene_rows_show_current_version_then_the_scene_versions(new_player, dialogs, work_area, fake_harmony,  # noqa: F811
                                                                       fake_db, versions_dbu, held, monkeypatch, capsys):
    """씬 하나로 이어진 항목: 하모니마다 하위 메뉴 — 첫 줄 Current Version(체크), 다 읽기 전에는 꺼진 '버전 읽는 중…', 다 읽으면
    (메뉴가 열린 채) 그 자리에 번호 큰 것부터 `<번호> <이름>`·현재 버전 끝 ` *`·이름이 비면 번호만, 구분선 없음. dbu는 뒤 스레드에서만,
    결과는 GUI 스레드에서만 메뉴에."""
    player = job_list_player(new_player, work_area)
    applied = []
    apply = player._harmony_versions_apply
    monkeypatch.setattr(player, "_harmony_versions_apply", lambda *args: (applied.append(threading.get_ident()), apply(*args)))
    menu, harmony = open_harmony(player, item_named(player.sidebar, "a.mov"), held, monkeypatch, show=False)
    tree = menu_tree(harmony)
    assert [(label, on) for label, on, _tip, _rows in tree] == [(label, True) for label in SHOWN]
    assert tree[1][2] == f"{ENV_LATER} / job_01 / 001\n{fake_harmony.path('Harmony 27 Premium')}"  # 툴팁은 그대로
    for _label, _on, _tip, rows in tree:
        assert [(text, on, sub) for text, on, _tip, sub in rows] == [(CURRENT, True, None), (LOADING, False, None)]
    for label in APPS:
        current = find_action(menu, (HARMONY, label, CURRENT))
        assert current.isCheckable() and current.isChecked()
        assert not any(action.isSeparator() for action in current.parent().actions())
    assert versions_dbu.calls == []  # 칸을 열기 전에는 읽지 않음

    qt_calls = qt_menu_calls(monkeypatch)
    harmony.aboutToShow.emit()
    wait_until(lambda: len(versions_dbu.calls) == 1)
    QTest.qWait(sidebar_harmony.VERSIONS_TICK_MS * 2)
    assert [[text for text, *_ in rows] for *_, rows in menu_tree(harmony)] == [[CURRENT, LOADING]] * 2  # 다 읽기 전
    versions_dbu.gate.set()
    versions_settled(player)
    for _label, _on, _tip, rows in menu_tree(harmony):
        assert [(text, on) for text, on, *_ in rows] == [(CURRENT, True), ("17 take_c *", True), ("16 take_b", True), ("2", True),
                                                         ("1", True)]
    assert sum(action.isChecked() for action in find_action(menu, (HARMONY, APPS[0], CURRENT)).parent().actions()) == 1

    app = harmony_apps.find_harmony_apps(sys.platform)[0]  # dbu는 찾은 하모니 중 첫 것
    ref = SceneRef("job_01", "001")
    assert versions_dbu.calls == [harmony_scene.versions_command(app.dbu, str(fake_db), ref),
                                  harmony_scene.current_version_command(app.dbu, str(fake_db), ref)]
    main = threading.main_thread().ident
    assert len(versions_dbu.threads) == 2 and main not in versions_dbu.threads
    assert applied == [main]
    assert qt_calls and {thread for _name, thread in qt_calls} == {main}
    out = capsys.readouterr().out.splitlines()
    assert [line for line in out if line.startswith("[하모니] 씬 버전 읽음: 4개(현재 17) ") and line.endswith(f"초 — job_01 / 001 — {app.dbu}")]
    assert dialogs.messages == []


@pytest.mark.parametrize("pick, version", [(CURRENT, None), ("16 take_b", 16), ("17 take_c *", 17)])
def test_version_rows_open_that_version_and_current_version_opens_without(new_player, dialogs, work_area, fake_harmony,  # noqa: F811
                                                                          fake_db, job_tables, launches, versions_dbu, held,
                                                                          monkeypatch, capsys, pick, version):
    add_job_list_scene(fake_db)
    job_tables.tables = [{"job_01": "ENV_X"}]
    player = job_list_player(new_player, work_area)
    versions_dbu.gate.set()
    menu, _harmony = open_harmony(player, item_named(player.sidebar, "a.mov"), held, monkeypatch)
    versions_settled(player)
    find_action(menu, (HARMONY, "Harmony 27 Premium", pick)).trigger()
    app = harmony_apps.find_harmony_apps(sys.platform)[1]
    assert launches.calls == [(app.path, "ENV_X", "job_01", "001")] and launches.versions == [version]
    tail = "" if version is None else f" · 버전 {version}"
    assert f"[하모니] 씬 열기: Harmony 27 Premium — ENV_X / job_01 / 001 (a.mov){tail}" in capsys.readouterr().out.splitlines()
    assert dialogs.errors() == []


DLL_RESTORE = "실행은 했지만 DLL 검색 경로를 되돌리지 못했습니다 (C:\\YC\\_internal): 오류 5"


def set_versions_failure(versions_dbu, fake_db, kind):
    """versions_dbu(가짜 dbu)·가짜 데이터베이스로 버전 읽기를 kind 갈래로 실패하게."""
    if kind == "exit":
        versions_dbu.code, versions_dbu.err = 1, 'Expecting configuration file "x/shortcuts.conf"\nCould not connect to server\n'
    elif kind == "exit_empty":
        versions_dbu.code = 1
    elif kind == "missing":
        versions_dbu.fail = FileNotFoundError(2, "No such file or directory")
    elif kind == "timeout":
        versions_dbu.fail = subprocess.TimeoutExpired(["dbu"], harmony_scene.DBU_TIMEOUT_S)
    elif kind == "scene_missing":
        versions_dbu.current = "000,3\n002,5\n"
    elif kind == "parse":
        versions_dbu.versions, versions_dbu.err = "garbage\n", 'Expecting configuration file "x/shortcuts.conf"\n'
    elif kind == "dll_restore":
        versions_dbu.fail = open_with.DllDirectoryRestoreError(DLL_RESTORE)
    else:
        shutil.rmtree(fake_db)


@pytest.mark.parametrize("platform, kind, hinted", [("darwin", "exit", True), ("darwin", "exit_empty", True),
                                                    ("darwin", "missing", False), ("darwin", "timeout", False),
                                                    ("darwin", "scene_missing", False), ("darwin", "parse", False),
                                                    ("darwin", "no_db", False), ("darwin", "dll_restore", False),
                                                    ("win32", "exit", False)])
def test_versions_read_failure_is_a_disabled_line_with_the_reason(new_player, dialogs, work_area, fake_harmony,  # noqa: F811
                                                                  fake_db, versions_dbu, held, monkeypatch, capsys, platform,
                                                                  kind, hinted):
    """읽기 실패: 꺼진 '버전을 읽지 못함' + 툴팁 첫 줄에 사유 = 예외 글의 첫 줄(0 아닌 종료면 종료 코드·stderr의 마지막 말 — 트레이스백 마지막
    줄이 아님, 검토 고침), Mac에서 dbu가 0 아닌 코드로 끝났으면 로컬 네트워크 안내, DLL 검색 경로를 되돌리지 못했으면 다시 켜라는 안내.
    트레이스백은 기록(stderr), 창 없음. Current Version은 그대로 누를 수 있음."""
    player = job_list_player(new_player, work_area)
    set_versions_failure(versions_dbu, fake_db, kind)
    dialogs.messages.clear()
    _menu, harmony = open_harmony(player, item_named(player.sidebar, "a.mov"), held, monkeypatch, platform, show=False)
    qt_calls = qt_menu_calls(monkeypatch)
    harmony.aboutToShow.emit()
    show_all_apps(harmony)
    versions_dbu.gate.set()
    versions_settled(player)
    assert qt_calls and {thread for _name, thread in qt_calls} == {threading.main_thread().ident}
    apps = harmony_apps.find_harmony_apps(platform)
    reason = {"exit": "DbuError: dbu가 실패했습니다 — 종료 코드 1: Could not connect to server",
              "exit_empty": "DbuError: dbu가 실패했습니다 — 종료 코드 1",
              "missing": "DbuError: dbu를 찾지 못했습니다: {dbu}",  # 하모니마다 자기 dbu
              "timeout": f"DbuError: dbu가 {harmony_scene.DBU_TIMEOUT_S}초 안에 끝나지 않았습니다",
              "scene_missing": "HarmonySceneError: 데이터베이스 씬 표에 001이(가) 없습니다",
              "parse": "DbuError: dbu 출력을 해석하지 못했습니다: 버전 줄을 해석하지 못했습니다: 'garbage'",
              "dll_restore": f"DllDirectoryRestoreError: {DLL_RESTORE}",
              "no_db": f"HarmonyDbMissing: 하모니 데이터베이스({fake_db})를 찾지 못했습니다"}[kind]
    for app, (_label, _on, _tip, rows) in zip(apps, menu_tree(harmony)):
        assert [(text, on) for text, on, *_ in rows] == [(CURRENT, True), (VERSIONS_FAILED, False)]
        tip = rows[1][2]
        assert tip.splitlines()[0] == f"버전을 읽지 못했습니다: {reason.format(dbu=app.dbu)}"
        assert (sidebar_harmony.LOCAL_NETWORK_HINT in tip) is hinted
        assert (sidebar_harmony.DLL_RESTART_HINT in tip) is (kind == "dll_restore")
    assert dialogs.messages == []
    err = capsys.readouterr().err
    assert "[하모니] 씬 버전을 읽지 못함 — job_01 / 001" in err and "Traceback" in err
    assert len(versions_dbu.calls) == {"no_db": 0, "scene_missing": 4}.get(kind, 2)  # 공용 읽기 + 그 줄 자기 dbu로 다시 읽기


def test_versions_read_failure_logs_the_full_dbu_output_while_the_tooltip_stays_one_line(
        new_player, dialogs, work_area, fake_harmony, fake_db, versions_dbu, held, monkeypatch, capsys):  # noqa: F811
    player = job_list_player(new_player, work_area)
    versions_dbu.current = "".join(f"shot_{i},3\n" for i in range(152))  # 001 이 없는 씬 표
    _menu, harmony = open_harmony(player, item_named(player.sidebar, "a.mov"), held, monkeypatch, show=False)
    capsys.readouterr()
    harmony.aboutToShow.emit()
    show_all_apps(harmony)
    versions_dbu.gate.set()
    versions_settled(player)
    for _label, _on, _tip, rows in menu_tree(harmony):
        assert len(rows[1][2].splitlines()[0]) < 200 and "shot_100" not in rows[1][2]
    err = capsys.readouterr().err
    assert all(f"shot_{i},3" in err for i in range(152)) and err.count("shot_100,3") == 2  # 공용 읽기 + 다시 읽기


class UnprintableError(RuntimeError):
    """str()이 예외를 내는 예외."""

    def __str__(self):
        raise ValueError("str 고장")


def test_versions_read_failure_whose_message_cannot_be_read_still_shows_the_failed_line(new_player, dialogs, work_area,  # noqa: F811
                                                                                       fake_harmony, fake_db, versions_dbu,
                                                                                       held, monkeypatch, capsys):
    """버전 읽기의 예외가 str()마저 실패해도 GUI 틱이 사유를 만들다 멈추지 않음 — 꺼진 '버전을 읽지 못함' + 그 사실의 사유, 슬롯 밖으로
    예외 없음 (끝 검토 2 M3 — 전에는 '버전 읽는 중…'에 머물고 예외가 Qt 슬롯을 빠져나갔음)."""
    hooked = []
    monkeypatch.setattr(sys, "excepthook", lambda *exc_info: hooked.append(exc_info))  # 슬롯을 빠져나간 예외 (PyQt5가 abort하지 않게)
    player = job_list_player(new_player, work_area)
    versions_dbu.fail = UnprintableError()
    dialogs.messages.clear()
    _menu, harmony = open_harmony(player, item_named(player.sidebar, "a.mov"), held, monkeypatch)
    show_all_apps(harmony)
    versions_dbu.gate.set()
    versions_settled(player)
    QTest.qWait(sidebar_harmony.VERSIONS_TICK_MS * 2)
    assert hooked == []
    for _label, _on, _tip, rows in menu_tree(harmony):
        assert [(text, on) for text, on, *_ in rows] == [(CURRENT, True), (VERSIONS_FAILED, False)]
        assert rows[1][2].splitlines()[0] == "버전을 읽지 못했습니다: UnprintableError: <str() 실패: ValueError>"
    assert "[하모니] 씬 버전을 읽지 못함 — job_01 / 001" in capsys.readouterr().err
    assert dialogs.messages == []


@pytest.mark.parametrize("kind", ["exit", "dll_restore"])
def test_versions_failure_tooltip_follows_the_language(new_player, dialogs, work_area, fake_harmony, fake_db,  # noqa: F811
                                                       versions_dbu, held, monkeypatch, kind):
    """English 화면: 실패 줄·툴팁 머리·안내(로컬 네트워크·다시 켜기)가 English — 한국어 상수(LOCAL_NETWORK_HINT·DLL_RESTART_HINT)는 오류
    창 몫 (검토 고침). 사유(예외 글)는 그대로."""
    player = job_list_player(new_player, work_area)
    set_versions_failure(versions_dbu, fake_db, kind)
    versions_dbu.gate.set()
    ui_text.set_language("en")
    _menu, harmony = open_harmony(player, item_named(player.sidebar, "a.mov"), held, monkeypatch, "darwin")
    versions_settled(player)
    rows = menu_tree(harmony)[0][3]
    assert [(text, on) for text, on, *_ in rows] == [("Current Version", True), ("Could not read versions", False)]
    tip = rows[1][2]
    assert tip.startswith("Could not read the scene versions: ")
    hint = {"exit": "harmony.local_network.tip", "dll_restore": "harmony.dll_restart.tip"}[kind]
    assert ui_text.text(hint) in tip and ui_text.korean(hint) not in tip
    assert sidebar_harmony.LOCAL_NETWORK_HINT not in tip and sidebar_harmony.DLL_RESTART_HINT not in tip
    assert sidebar_harmony.LOCAL_NETWORK_HINT == ui_text.korean("harmony.local_network.tip")
    assert sidebar_harmony.DLL_RESTART_HINT == ui_text.korean("harmony.dll_restart.tip")


def test_opening_the_submenu_reads_once_with_the_lowest_harmonys_dbu_and_fills_every_row(new_player, dialogs, work_area,  # noqa: F811
                                                                                          fake_harmony, fake_db, versions_dbu,
                                                                                          held, monkeypatch, capsys):
    """칸을 열면 가장 낮은 버전 하모니(apps[0])의 dbu로 읽기 하나(버전 표·씬 표) — 두 줄 모두 채워지고, 줄을 모두 열어도 읽기가 늘지
    않으며 높은 dbu는 한 번도 안 불림. 기록 줄 하나(끝이 낮은 dbu)."""
    player = job_list_player(new_player, work_area)
    versions_dbu.gate.set()
    _menu, harmony = open_harmony(player, item_named(player.sidebar, "a.mov"), held, monkeypatch)
    show_all_apps(harmony)
    versions_settled(player)
    ref, root = SceneRef("job_01", "001"), str(fake_db)
    low, high = dbu_of(APPS[0]), dbu_of(APPS[1])
    assert low != high
    assert versions_dbu.calls == [harmony_scene.versions_command(low, root, ref), harmony_scene.current_version_command(low, root, ref)]
    assert [[text for text, *_ in sub] for *_, sub in menu_tree(harmony)] == [[CURRENT, "17 take_c *", "16 take_b", "2", "1"]] * 2
    show_all_apps(harmony)
    assert player._harmony_version_reads == [] and len(versions_dbu.calls) == 2
    lines = [line for line in capsys.readouterr().out.splitlines() if line.startswith("[하모니] 씬 버전 읽음: ")]
    assert len(lines) == 1 and lines[0].endswith(f"초 — job_01 / 001 — {low}")


def test_a_failing_higher_dbu_is_never_used(new_player, dialogs, work_area, fake_harmony, fake_db, versions_dbu, held,  # noqa: F811
                                            monkeypatch):
    """높은 dbu만 실패하게 해도 두 줄 모두 채워짐 — 쓰지 않으므로."""
    player = job_list_player(new_player, work_area)
    versions_dbu.fail, versions_dbu.fail_dbu = harmony_scene.DbuError("usadb: unable to connect", returncode=1), dbu_of(APPS[1])
    versions_dbu.gate.set()
    _menu, harmony = open_harmony(player, item_named(player.sidebar, "a.mov"), held, monkeypatch)
    versions_settled(player)
    assert [[text for text, *_ in sub] for *_, sub in menu_tree(harmony)] == [[CURRENT, "17 take_c *", "16 take_b", "2", "1"]] * 2
    assert len(versions_dbu.calls) == 2


@pytest.fixture
def low_fails(versions_dbu, fake_harmony):  # noqa: F811 — dbu_of가 가짜 하모니를 찾으므로 그 픽스처가 먼저 서야 함
    versions_dbu.fail, versions_dbu.fail_dbu = harmony_scene.DbuError("usadb: unable to connect to database", returncode=1), dbu_of(APPS[0])
    return versions_dbu


def test_lowest_dbu_failure_rereads_an_open_row_with_its_own_dbu_at_once(new_player, dialogs, work_area, fake_harmony, fake_db,  # noqa: F811
                                                                         low_fails, held, monkeypatch, capsys):
    """공용 읽기(낮은 dbu)가 실패했을 때 높은 줄이 이미 열려 있으면 실패가 오자마자 높은 dbu로 다시 읽음 — 높은 줄은 버전들, 낮은 줄은
    '버전을 읽지 못함'(툴팁에 사유). 전환 기록 한 줄."""
    player = job_list_player(new_player, work_area)
    _menu, harmony = open_harmony(player, item_named(player.sidebar, "a.mov"), held, monkeypatch, show=False)
    harmony.aboutToShow.emit()
    show_all_apps(harmony)
    app_menus(harmony)[1].aboutToShow.emit()  # 높은 줄이 열려 있음
    low_fails.gate.set()
    versions_settled(player)
    tree = menu_tree(harmony)
    assert [(text, on) for text, on, *_ in tree[0][3]] == [(CURRENT, True), (VERSIONS_FAILED, False)]
    assert "unable to connect to database" in tree[0][3][1][2]
    assert [text for text, *_ in tree[1][3]] == [CURRENT, "17 take_c *", "16 take_b", "2", "1"]
    ref, root = SceneRef("job_01", "001"), str(fake_db)
    assert low_fails.calls == [harmony_scene.versions_command(dbu_of(APPS[0]), root, ref),  # 낮은 dbu는 첫 명령에서 실패, 다시 읽기는 높은 dbu 하나
                               harmony_scene.versions_command(dbu_of(APPS[1]), root, ref),
                               harmony_scene.current_version_command(dbu_of(APPS[1]), root, ref)]
    captured = capsys.readouterr()
    assert captured.out.splitlines().count(f"[하모니] {APPS[0]}로 버전을 읽지 못해 다른 하모니는 줄마다 자기 dbu로 읽음 — job_01 / 001") == 1
    assert dialogs.messages == []


@pytest.mark.parametrize("opened_then_closed", [False, True])
def test_lowest_dbu_failure_does_not_reread_a_row_that_is_not_open_until_it_opens(new_player, dialogs, work_area, fake_harmony,  # noqa: F811
                                                                                  fake_db, low_fails, held, monkeypatch, capsys,
                                                                                  opened_then_closed):
    """높은 줄이 열려 있지 않으면(처음부터 안 열었거나 열었다 닫음 — aboutToHide) 다시 읽기를 띄우지 않고 '읽는 중'인 채, 그 줄을 열 때 읽음."""
    player = job_list_player(new_player, work_area)
    _menu, harmony = open_harmony(player, item_named(player.sidebar, "a.mov"), held, monkeypatch, show=False)
    harmony.aboutToShow.emit()
    high_menu = app_menus(harmony)[1]
    if opened_then_closed:
        high_menu.aboutToShow.emit()
        high_menu.aboutToHide.emit()
    low_fails.gate.set()
    versions_settled(player)
    assert len(low_fails.calls) == 1 and player._harmony_version_reads == []  # 낮은 dbu는 첫 명령에서 실패
    tree = menu_tree(harmony)
    assert [(text, on) for text, on, *_ in tree[0][3]] == [(CURRENT, True), (VERSIONS_FAILED, False)]
    assert [text for text, *_ in tree[1][3]] == [CURRENT, LOADING]
    high_menu.aboutToShow.emit()
    versions_settled(player)
    assert len(low_fails.calls) == 3
    assert [text for text, *_ in menu_tree(harmony)[1][3]] == [CURRENT, "17 take_c *", "16 take_b", "2", "1"]
    assert capsys.readouterr().out.splitlines().count(
        f"[하모니] {APPS[0]}로 버전을 읽지 못해 다른 하모니는 줄마다 자기 dbu로 읽음 — job_01 / 001") == 1


def test_lowest_dbu_failure_after_the_menu_closed_starts_no_reread(new_player, dialogs, work_area, fake_harmony, fake_db,  # noqa: F811
                                                                    low_fails, held, monkeypatch, capsys):
    player = job_list_player(new_player, work_area)
    menu, harmony = open_harmony(player, item_named(player.sidebar, "a.mov"), held, monkeypatch, show=False)
    harmony.aboutToShow.emit()
    app_menus(harmony)[1].aboutToShow.emit()
    menu.aboutToHide.emit()
    low_fails.gate.set()
    versions_settled(player)
    assert len(low_fails.calls) == 1 and player._harmony_version_reads == []
    assert "다른 하모니는 줄마다 자기 dbu로 읽음" not in capsys.readouterr().out


@pytest.mark.parametrize("first_closed", [False, True])
def test_a_menu_opened_while_the_same_read_runs_joins_it(new_player, dialogs, work_area, fake_harmony, fake_db,  # noqa: F811
                                                         job_tables, launches, versions_dbu, held, monkeypatch, capsys,
                                                         first_closed):
    """같은 dbu·씬의 읽기가 도는 동안 메뉴를 또 열면 새로 띄우지 않고 그 읽기에 붙음(그 읽기는 이번 열기 무렵 시작했으므로 '열 때마다 새로'
    그대로) — 결과는 아직 열린 메뉴마다(먼저 닫힌 메뉴는 그대로), 기록은 한 줄, 붙은 메뉴의 버전도 그 메뉴의 항목으로 엶 (검토 고침)."""
    add_job_list_scene(fake_db)
    job_tables.tables = [{"job_01": "ENV_X"}]
    player = job_list_player(new_player, work_area)
    item = item_named(player.sidebar, "a.mov")
    first_menu, first = open_harmony(player, item, held, monkeypatch)
    wait_until(lambda: len(versions_dbu.calls) == 1)
    if first_closed:
        first_menu.aboutToHide.emit()
    second_menu, second = open_harmony(player, item, held, monkeypatch)
    assert len(player._harmony_version_reads) == 1
    versions_dbu.gate.set()
    versions_settled(player)
    assert len(versions_dbu.calls) == 2  # 읽기 하나 (버전 표·씬 표)
    filled = [CURRENT, "17 take_c *", "16 take_b", "2", "1"]
    assert [[text for text, *_ in rows] for *_, rows in menu_tree(second)] == [filled] * 2
    assert [[text for text, *_ in rows] for *_, rows in menu_tree(first)] == [[CURRENT, LOADING] if first_closed else filled] * 2
    assert len([line for line in capsys.readouterr().out.splitlines() if line.startswith("[하모니] 씬 버전 읽음: ")]) == 1
    find_action(second_menu, (HARMONY, APPS[0], "16 take_b")).trigger()
    assert launches.calls == [(fake_harmony.path(APPS[0]), "ENV_X", "job_01", "001")] and launches.versions == [16]


def test_menus_for_different_scenes_read_separately(player, fake_harmony, fake_db, versions_dbu, held, monkeypatch,  # noqa: F811
                                                    tmp_path):
    """붙는 것은 같은 dbu·**같은 씬**의 읽기뿐 — 다른 씬의 메뉴는 따로 읽음(그 씬의 버전을 다른 씬 메뉴에 놓지 않게)."""
    for job, scene, name in (("JOB_A", "010", "a.mov"), ("JOB_B", "020", "b.mov")):
        write_test_video(str(tmp_path / "work" / job / f"scene-{scene}" / "frames" / name), frames=2, size=(32, 24))
    player.add_files_to_sidebar([str(tmp_path / "work" / "JOB_A" / "scene-010" / "frames" / "a.mov"),
                                 str(tmp_path / "work" / "JOB_B" / "scene-020" / "frames" / "b.mov")], announce=False)
    open_harmony(player, mov_item(player, "a.mov"), held, monkeypatch)
    open_harmony(player, mov_item(player, "b.mov"), held, monkeypatch)
    assert [read.ref for read in player._harmony_version_reads] == [SceneRef("JOB_A", "010"), SceneRef("JOB_B", "020")]
    versions_dbu.gate.set()
    versions_settled(player)
    assert len(versions_dbu.calls) == 4


def test_several_candidate_scenes_keep_plain_harmony_rows_without_versions(player, fake_harmony, fake_db, searches,  # noqa: F811
                                                                           versions_dbu, held, monkeypatch, tmp_path,
                                                                           fast_start):
    """이름 찾기가 여러 씬을 찾은 항목: 씬을 고르기 전에는 버전을 알 수 없어 하모니 줄이 지금처럼 바로 동작(하위 메뉴·읽기 없음)."""
    drop_movie(player, tmp_path / "renders", "shot_x.mov")
    wait_until(lambda: len(searches) == 1)
    settle(player)
    _menu, harmony = open_harmony(player, mov_item(player, "shot_x.mov"), held, monkeypatch)
    assert [(label, rows) for label, _on, _tip, rows in menu_tree(harmony)] == [(label, None) for label in SHOWN]
    QTest.qWait(sidebar_harmony.VERSIONS_TICK_MS * 2)
    assert player._harmony_version_reads == [] and versions_dbu.calls == []


@pytest.mark.parametrize("how", ["menu_closed", "menu_deleted", "window_closed"])
def test_versions_arriving_after_the_menu_is_gone_are_dropped(new_player, dialogs, work_area, fake_harmony, fake_db,  # noqa: F811
                                                              versions_dbu, held, monkeypatch, capsys, how):
    """결과가 오기 전에 메뉴가 닫힘(aboutToHide)·지워짐·창이 닫힘 → 결과를 버림: 닫힌 메뉴의 줄은 그대로, 지워진 Qt 객체를 건드리지
    않음(틱을 GUI 스레드에서 직접 돌려 예외가 시험에 그대로 오게)."""
    player = job_list_player(new_player, work_area)
    menu, harmony = open_harmony(player, item_named(player.sidebar, "a.mov"), held, monkeypatch)
    [read] = player._harmony_version_reads
    if how == "menu_closed":
        menu.aboutToHide.emit()
    elif how == "menu_deleted":
        sip.delete(menu)
    else:
        player.close()
    versions_dbu.gate.set()
    assert read.done.wait(10)
    player._harmony_versions_tick()
    assert player._harmony_version_reads == [] and not player._harmony_versions_timer.isActive()
    if how == "menu_deleted":
        assert sip.isdeleted(harmony)
    else:
        assert [[text for text, *_ in rows] for *_, rows in menu_tree(harmony)] == [[CURRENT, LOADING]] * 2
    if how == "menu_closed":  # 결과는 버려도 읽은 것은 기록
        assert [line for line in capsys.readouterr().out.splitlines() if line.startswith("[하모니] 씬 버전 읽음: 4개(현재 17) ")]


def test_versions_are_read_once_per_menu_and_again_for_the_next_menu(new_player, dialogs, work_area, fake_harmony,  # noqa: F811
                                                                     fake_db, versions_dbu, held, monkeypatch):
    """메뉴를 열 때마다 새로 읽음(저장하면 버전이 늘어남) — 한 메뉴 안에서 칸을 다시 열면 다시 읽지 않음."""
    player = job_list_player(new_player, work_area)
    versions_dbu.gate.set()
    item = item_named(player.sidebar, "a.mov")
    menu, harmony = open_harmony(player, item, held, monkeypatch)
    versions_settled(player)
    harmony.aboutToHide.emit()
    harmony.aboutToShow.emit()
    assert player._harmony_version_reads == [] and len(versions_dbu.calls) == 2
    menu.aboutToHide.emit()
    versions_dbu.versions, versions_dbu.current = "1,\n2,take_b\n3,take_c\n", "001,3\n"  # 그사이 하모니에서 저장
    _menu, harmony = open_harmony(player, item, held, monkeypatch)
    versions_settled(player)
    assert len(versions_dbu.calls) == 4
    assert [text for text, *_ in menu_tree(harmony)[0][3]] == [CURRENT, "3 take_c *", "2 take_b", "1"]


def test_versions_read_that_cannot_start_is_a_failure_line(new_player, dialogs, work_area, fake_harmony, fake_db,  # noqa: F811
                                                           versions_dbu, held, monkeypatch, capsys):
    """읽기 스레드를 띄우지 못하면 '읽는 중'에 머물지 않고 실패 줄 + 사유, 트레이스백은 기록 — 창 없음."""
    player = job_list_player(new_player, work_area)
    _menu, harmony = open_harmony(player, item_named(player.sidebar, "a.mov"), held, monkeypatch, show=False)

    class NoThread:
        def __init__(self, *args, **kwargs):
            pass

        def start(self):
            raise RuntimeError("can't start new thread")

    dialogs.messages.clear()
    with monkeypatch.context() as m:
        m.setattr(sidebar_harmony.threading, "Thread", NoThread)
        harmony.aboutToShow.emit()
    versions_settled(player)
    rows = menu_tree(harmony)[0][3]
    assert [(text, on) for text, on, *_ in rows] == [(CURRENT, True), (VERSIONS_FAILED, False)]
    assert rows[1][2] == "버전을 읽지 못했습니다: RuntimeError: can't start new thread"
    assert "Traceback" in capsys.readouterr().err and versions_dbu.calls == [] and dialogs.messages == []


# ---------------------------------------------------------------- 단축키 H(ㅗ) — 고른 항목을 Current Version으로, 마지막으로 고른 하모니 (2026-12-10)


def key_event(key, text, modifiers=Qt.NoModifier, repeat=False):
    return QKeyEvent(QEvent.KeyPress, key, modifiers, text, repeat)


def press_h(player, text="h", focus=None):
    """메인 창이 키를 받음(keyPressEvent)에서 H(또는 한글 자판 ㅗ — 키 값 없이 글자만). 포커스는 focus 위젯 — 기본은 지금 사이드바 탭의 목록
    (창이 활성이 아닌 시험 환경에서도 QApplication.focusWidget()이 그 자리를 가리키게 함)."""
    widget = focus or player.sidebar_tabs.currentWidget()
    with mock.patch.object(QApplication, "focusWidget", staticmethod(lambda: widget)):
        player.keyPressEvent(key_event(Qt.Key_H if text in ("h", "H") else 0, text))


def remember(label):
    mac_prefs.update_pref(harmony_apps.LAST_APP_PREF, label, open_with.prefs_path(sys.platform))


def prefs_file():
    return open_with.prefs_path(sys.platform)


def write_prefs(text):
    os.makedirs(os.path.dirname(prefs_file()), exist_ok=True)
    with open(prefs_file(), "w", encoding="utf-8") as fh:
        fh.write(text)


def read_prefs_text():
    with open(prefs_file(), encoding="utf-8") as fh:
        return fh.read()


def only(widget, item):
    widget.clearSelection()
    item.setSelected(True)


@pytest.fixture
def scene_folder(player, qapp, tmp_path):
    """경로 규칙으로 이어진 항목 — <작업>/JOB_A/scene-010/frames 안의 a.mov와 시퀀스 b(fake_db의 JOB_A 010; 끌어다 놓은 폴더라도 경로
    규칙이 먼저라 이름으로 찾지 않음)."""
    folder = tmp_path / "work" / "JOB_A" / "scene-010" / "frames"
    write_test_video(str(folder / "a.mov"), frames=2, size=(32, 24))
    make_seq(str(folder), "b", [1, 2])
    drop_folder(player, "video", folder)
    return folder


def pick_in_tab(player, qapp, tab):
    """tab(sidebar·seq_sidebar·all_sidebar)을 보이고 scene_folder의 항목 하나만 고름 → 그 목록."""
    widget = getattr(player, tab)
    if widget is player.all_sidebar:
        show_all_tab(player, qapp)
        item = all_item(player, "seq", "b")  # All 탭의 시퀀스 항목도 메뉴와 같이
    else:
        player.sidebar_tabs.setCurrentWidget(widget)
        qapp.processEvents()
        item = mov_item(player, "a.mov") if widget is player.sidebar else seq_item(player, "b")
    only(widget, item)
    return widget


@pytest.mark.parametrize("text", ["h", "ㅗ"])
@pytest.mark.parametrize("focus", ["window", "list"])
@pytest.mark.parametrize("tab", ["sidebar", "seq_sidebar", "all_sidebar"])
def test_h_opens_the_selected_item_at_current_version(player, fake_harmony, fake_db, job_tables, launches, scene_folder, qapp,
                                                      dialogs, capsys, tab, focus, text):
    """H·ㅗ — 메인 창 포커스(keyPressEvent)·목록 포커스(eventFilter) 어디서든: 지금 탭에서 고른 항목의 씬을 Current Version(-version
    없음)으로, 기억한 하모니가 없으면 가장 높은 버전으로 — 메뉴의 Current Version과 같은 길(job 표·기록 줄)."""
    widget = pick_in_tab(player, qapp, tab)
    dialogs.messages.clear()  # 끌어다 놓기의 알림
    capsys.readouterr()
    event = key_event(Qt.Key_H if text == "h" else 0, text)
    with mock.patch.object(QApplication, "focusWidget", staticmethod(lambda: widget)):  # 목록 포커스
        if focus == "window":
            player.keyPressEvent(event)  # 키는 창이 받음
        else:
            assert player.eventFilter(widget, event) is True  # 목록의 글자 찾기(타이핑으로 줄 고르기)로 가지 않음
    assert launches.calls == [(fake_harmony.path(APPS[1]), "ENV_X", "JOB_A", "010")] and launches.versions == [None]
    assert len(job_tables.calls) == 1
    name = "a.mov" if tab == "sidebar" else "b.seq"
    assert f"[하모니] 씬 열기: Harmony 27 Premium — ENV_X / JOB_A / 010 ({name})" in capsys.readouterr().out.splitlines()
    assert dialogs.messages == []


def test_h_in_the_video_area_opens_the_shown_a_whatever_the_sidebar_selection(
        player, fake_harmony, fake_db, job_tables, launches, scene_folder, qapp, dialogs, monkeypatch):
    """영상 영역 포커스의 H·ㅗ — 사이드바에 고른 것이 없거나 다른 둘이어도 보이는 A(우클릭 메뉴와 같은 대상)의 씬을 엶."""
    player.filename_a = str(scene_folder / "a.mov")
    player.sidebar_tabs.setCurrentWidget(player.sidebar)
    player.sidebar.clearSelection()
    dialogs.messages.clear()
    for target in (player.videoWidget, player.videoWidget.viewport() if hasattr(player.videoWidget, "viewport") else player.videoWidget):
        launches.calls.clear()
        press_h(player, focus=target)
        assert launches.calls == [(fake_harmony.path(APPS[1]), "ENV_X", "JOB_A", "010")]
    player.sidebar.selectAll()  # 둘 이상 골라도 A
    launches.calls.clear()
    press_h(player, "ㅗ", focus=player.videoWidget)
    assert launches.calls == [(fake_harmony.path(APPS[1]), "ENV_X", "JOB_A", "010")] and dialogs.messages == []


def test_h_in_the_sidebar_list_still_uses_the_selection(player, fake_harmony, fake_db, job_tables, launches, scene_folder, qapp,
                                                         dialogs, monkeypatch):
    """사이드바 목록 포커스의 H — 열린 A와 상관없이 그 탭에서 고른 항목: 하나면 열고, 둘이면 '하나만 고르세요'."""
    player.filename_a = str(scene_folder / "b.seq")
    write_test_video(str(scene_folder / "c.mov"), frames=2, size=(32, 24))
    drop_folder(player, "video", scene_folder)
    widget = pick_in_tab(player, qapp, "sidebar")
    dialogs.messages.clear()
    press_h(player, focus=widget)
    assert launches.calls == [(fake_harmony.path(APPS[1]), "ENV_X", "JOB_A", "010")] and dialogs.messages == []
    widget.selectAll()
    launches.calls.clear()
    press_h(player, focus=widget)
    assert launches.calls == [] and len(dialogs.messages) == 1 and ui_text.text("harmony.pick_one") in str(dialogs.messages[0])


def test_h_in_the_video_area_without_a_video_says_so(player, fake_harmony, launches, dialogs, monkeypatch):
    """영상 영역 포커스인데 열린 것이 없음 — 우클릭 메뉴의 꺼진 줄과 같은 글의 안내 창, 하모니는 안 띄움."""
    player.filename_a = None
    dialogs.messages.clear()
    press_h(player, focus=player.videoWidget)
    assert launches.calls == [] and len(dialogs.messages) == 1 and ui_text.text("harmony.no_video") in str(dialogs.messages[0])


def test_h_typed_into_a_text_field_is_text_not_the_shortcut(player, qapp, monkeypatch):
    """글자를 치는 칸(프레임 번호·OCR 패턴)에서 친 h·H·ㅗ는 그 칸의 것 — 창까지 오지 않음 (기존 단축키와 같은 조건)."""
    called = []
    monkeypatch.setattr(player, "_harmony_open_for_key", lambda: called.append(True))
    player.resize(1400, 860)
    player.show()
    QApplication.setActiveWindow(player)
    QTest.qWait(250)
    player.show_tool_panel("ocr")
    player.ocrPatternLineEdit.setVisible(True)  # 사용자 패턴 방식에서만 보이는 칸 — 키가 어디로 가는지만 봄
    player.ocrPatternLineEdit.setEnabled(True)
    qapp.processEvents()
    for field in (player.transportBar.frameField, player.ocrPatternLineEdit):
        field.setFocus()
        qapp.processEvents()
        assert field.hasFocus(), field.objectName()
        QTest.keyClicks(field, "hH")
        QApplication.sendEvent(field, key_event(0, "ㅗ"))
    assert called == []
    assert player.ocrPatternLineEdit.text().endswith("hHㅗ")


@pytest.mark.parametrize("modifier", [Qt.ControlModifier, Qt.AltModifier, Qt.MetaModifier])
def test_h_with_cmd_ctrl_or_alt_is_left_to_the_system(player, monkeypatch, modifier):
    """수식 키 없이 누른 H만: ⌘H(Mac 앱 가리기 — Qt의 ControlModifier)·Ctrl+H(Mac은 MetaModifier)·Alt+H(Windows 메뉴 &Help의 니모닉)는
    받지 않고 지나가게(창의 필터가 False) — 받으면 가리기·Help 메뉴가 깨짐."""
    called = []
    monkeypatch.setattr(player, "_harmony_open_for_key", lambda: called.append(True))
    player.keyPressEvent(key_event(Qt.Key_H, "h", modifier))
    for source in (player, player.sidebar, player.seq_sidebar, player.all_sidebar):
        assert player.eventFilter(source, key_event(Qt.Key_H, "h", modifier)) is False
        assert player.eventFilter(source, key_event(0, "ㅗ", modifier)) is False
    assert called == []


def test_a_held_h_opens_once(player, monkeypatch):
    """누르고 있을 때의 자동 반복은 삼킴 — 하모니가 거듭 뜨지 않게 (다른 단축키와 같은 규칙)."""
    called = []
    monkeypatch.setattr(player, "_harmony_open_for_key", lambda: called.append(True))
    player.keyPressEvent(key_event(Qt.Key_H, "h"))
    player.keyPressEvent(key_event(Qt.Key_H, "h", repeat=True))
    assert player.eventFilter(player.sidebar, key_event(Qt.Key_H, "h", repeat=True)) is True
    assert called == [True]


@pytest.mark.parametrize("remembered, opened, logged", [
    (None, APPS[1], None),
    (APPS[0], APPS[0], None),
    (APPS[1], APPS[1], None),
    ("Harmony 22 Premium", APPS[1], "[하모니] 기억한 Harmony 22 Premium이 없어 Harmony 27 Premium로 엶"),
])
def test_h_uses_the_remembered_harmony_or_the_highest(player, fake_harmony, fake_db, job_tables, launches, scene_folder, qapp,
                                                      capsys, remembered, opened, logged):
    if remembered:
        remember(remembered)
    pick_in_tab(player, qapp, "sidebar")
    capsys.readouterr()
    press_h(player)
    assert launches.calls == [(fake_harmony.path(opened), "ENV_X", "JOB_A", "010")]
    out = capsys.readouterr().out.splitlines()
    assert [line for line in out if "기억한" in line] == ([logged] if logged else [])


@pytest.mark.parametrize("content", ['{"harmony_last_app": 24}', '{"harmony_last_app": null}', '{"harmony_last_app": ["x"]}',
                                     "{not json"])
def test_h_with_a_broken_remembered_value_uses_the_highest_and_keeps_the_file(player, fake_harmony, fake_db, job_tables,
                                                                             launches, scene_folder, qapp, dialogs, capsys,
                                                                             content):
    """깨진 설정(글자가 아닌 값·JSON이 아님): 트레이스백 기록 + 가장 높은 버전으로 엶, 창 없음, 설정 파일은 덮지 않음 (다음 메뉴 열기가
    값을 고쳐 씀)."""
    write_prefs(content)
    pick_in_tab(player, qapp, "sidebar")
    dialogs.messages.clear()
    capsys.readouterr()
    press_h(player)
    assert launches.calls == [(fake_harmony.path(APPS[1]), "ENV_X", "JOB_A", "010")]
    err = capsys.readouterr().err
    assert "[하모니] 기억한 하모니를 읽지 못해 가장 높은 버전으로 엶" in err and "Traceback" in err
    assert dialogs.messages == []
    assert read_prefs_text() == content


@pytest.mark.parametrize("pick, version", [(CURRENT, None), ("16 take_b", 16)])
def test_opening_from_the_menu_remembers_that_harmony_for_h(new_player, dialogs, work_area, fake_harmony, fake_db,  # noqa: F811
                                                            job_tables, launches, versions_dbu, held, monkeypatch, pick, version):
    """메뉴에서 어느 버전(Current Version이든 씬 버전이든)으로 열든 그 하모니를 기억 → H는 그 하모니로 Current Version, 메뉴의 (H)도 그 줄로."""
    add_job_list_scene(fake_db)
    job_tables.tables = [{"job_01": "ENV_X"}]
    remember(APPS[1])
    player = job_list_player(new_player, work_area)
    versions_dbu.gate.set()
    item = item_named(player.sidebar, "a.mov")
    menu, _harmony = open_harmony(player, item, held, monkeypatch)
    versions_settled(player)
    find_action(menu, (HARMONY, APPS[0], pick)).trigger()
    assert launches.calls == [(fake_harmony.path(APPS[0]), "ENV_X", "job_01", "001")] and launches.versions == [version]
    assert harmony_apps.read_last_app(sys.platform) == APPS[0]

    press_h(player)  # a.mov는 고른 채
    assert launches.calls[-1] == (fake_harmony.path(APPS[0]), "ENV_X", "job_01", "001") and launches.versions[-1] is None
    _menu, harmony = open_harmony(player, item, held, monkeypatch, show=False)
    assert [label for label, *_ in menu_tree(harmony)] == [APPS[0] + H_MARK, APPS[1]]
    assert dialogs.errors() == []


@pytest.mark.parametrize("failure", ["broken_file", "lock_timeout"])
def test_menu_still_opens_when_remembering_the_harmony_fails(new_player, dialogs, work_area, fake_harmony, fake_db,  # noqa: F811
                                                             job_tables, launches, menus, monkeypatch, capsys, failure):
    """기억하지 못해도(깨진 설정 파일·잠금 시간 초과) 열기는 그대로 — 트레이스백 기록만, 창 없음(상태 저장일 뿐), 깨진 파일은 덮지 않음."""
    add_job_list_scene(fake_db)
    job_tables.tables = [{"job_01": "ENV_X"}]
    if failure == "broken_file":
        write_prefs("{not json")
    else:
        def locked(*_args, **_kwargs):
            raise TimeoutError("잠금을 잡지 못했습니다: prefs.json.lock")

        monkeypatch.setattr(mac_prefs, "update_pref", locked)
    player = job_list_player(new_player, work_area)
    dialogs.messages.clear()
    capsys.readouterr()
    menus.pick = (HARMONY, APPS[0], CURRENT)
    harmony_menu(player, player.sidebar, item_named(player.sidebar, "a.mov"), menus, monkeypatch)
    assert launches.calls == [(fake_harmony.path(APPS[0]), "ENV_X", "job_01", "001")]
    err = capsys.readouterr().err
    assert f"[하모니] 고른 하모니를 기억하지 못함 ({APPS[0]}) — 열기는 그대로" in err and "Traceback" in err
    assert dialogs.messages == []
    if failure == "broken_file":
        assert read_prefs_text() == "{not json"


@pytest.mark.parametrize("remembered, shown", [(None, SHOWN), (APPS[0], [APPS[0] + H_MARK, APPS[1]]),
                                               ("Harmony 22 Premium", SHOWN), (APPS[1], SHOWN)])
def test_menu_marks_only_the_harmony_line_h_will_use(new_player, dialogs, work_area, fake_harmony, versions_dbu, held,  # noqa: F811
                                                     monkeypatch, remembered, shown):
    """'하모니로 씬 열기' 안의 하모니 줄 중 H가 쓸 하모니 글 끝에만 ` (H)` (기존 메뉴의 `파일 복사 (C)` 꼴) — 툴팁·Current Version·
    버전 줄은 그대로."""
    if remembered:
        remember(remembered)
    player = job_list_player(new_player, work_area)
    _menu, harmony = open_harmony(player, item_named(player.sidebar, "a.mov"), held, monkeypatch, show=False)
    tree = menu_tree(harmony)
    assert [label for label, *_ in tree] == shown
    assert tree[0][2] == f"{ENV_LATER} / job_01 / 001\n{fake_harmony.path(APPS[0])}"
    for _label, _on, _tip, rows in tree:
        assert [text for text, *_ in rows] == [CURRENT, LOADING]


def test_several_candidates_menu_marks_the_line_and_h_asks_then_opens_current_version(player, fake_harmony, fake_db, searches,
                                                                                    job_tables, launches, menus, monkeypatch,
                                                                                    tmp_path, dialogs, fast_start):
    """이름 찾기가 여러 씬을 찾은 항목: 메뉴의 하모니 줄(하위 메뉴 없음)에도 (H), 누르면 기억 → H는 메뉴처럼 씬 고르기 → Current Version."""
    drop_movie(player, tmp_path / "renders", "shot_x.mov")
    wait_until(lambda: len(searches) == 1)
    settle(player)
    item = mov_item(player, "shot_x.mov")
    _text, _on, _tip, sub = harmony_menu(player, player.sidebar, item, menus, monkeypatch)
    assert [(label, rows) for label, _on, _tip, rows in sub] == [(label, None) for label in SHOWN]
    asked = []

    def get_item(parent, title, label, items, current, editable):
        asked.append(list(items))
        return items[1], True

    monkeypatch.setattr(QInputDialog, "getItem", get_item)
    menus.pick = (HARMONY, APPS[0])
    harmony_menu(player, player.sidebar, item, menus, monkeypatch)
    assert harmony_apps.read_last_app(sys.platform) == APPS[0]
    menus.pick = None
    _text, _on, _tip, sub = harmony_menu(player, player.sidebar, item, menus, monkeypatch)
    assert [label for label, *_ in sub] == [APPS[0] + H_MARK, APPS[1]]

    press_h(player, "ㅗ")
    assert asked == [["ENV_X / JOB_A / 011", "ENV_Y / JOB_B / 020"]] * 2
    assert launches.calls == [(fake_harmony.path(APPS[0]), "ENV_Y", "JOB_B", "020")] * 2 and launches.versions == [None, None]
    assert dialogs.errors() == []


def test_h_failure_shows_the_same_error_window_as_the_menu(new_player, dialogs, work_area, fake_harmony, fake_db,  # noqa: F811
                                                           job_tables, launches, monkeypatch):
    """H는 메뉴의 Current Version과 같은 길 — dbu가 실패하면 같은 오류 창(트레이스백째)."""
    add_job_list_scene(fake_db)
    job_tables.fail = harmony_scene.DbuError("dbu가 실패했습니다\n명령: dbu -l -c -sh Name,Env jobs.db\n종료 코드 1")
    player = job_list_player(new_player, work_area)
    only(player.sidebar, item_named(player.sidebar, "a.mov"))
    press_h(player)
    assert launches.calls == [] and len(dialogs.criticals) == 1
    assert "Harmony 27 Premium(으)로 씬을 열지 못했습니다 — a.mov" in dialogs.criticals[0] and "Traceback" in dialogs.criticals[0]


# H로 열 수 없을 때: 메뉴의 꺼진 줄과 같은 글(+ 그 툴팁의 사유)을 작은 안내 창으로 — 키를 눌렀는데 아무 일 없이 지나가지 않게


def h_notice_matches_menu(player, widget, item, menus, monkeypatch, dialogs, capsys, select=True, log=None):  # noqa: F811
    """item(select면 그것 하나만 고르고, 아니면 지금 선택 그대로) 위 우클릭 메뉴의 꺼진 하모니 줄 → H의 안내 창 글 == 그 줄 + 툴팁
    (툴팁이 없는 줄은 Qt가 글을 툴팁으로 돌려줌 — 그때는 줄만), 제목은 메뉴 칸의 글, 기록 한 줄(한국어 — log, 없으면 줄 글), 열지 않음.
    → (줄, 툴팁 — 없으면 "")."""
    if select:
        widget.clearSelection()
    right_click(player, widget, item, sys.platform, monkeypatch)
    text, enabled, tip, sub = next(row for row in menus.shown[-1] if row[0].startswith(ui_text.text("harmony.menu")))
    assert not enabled and sub is None
    tip = "" if tip == text else tip
    dialogs.messages.clear()
    capsys.readouterr()
    press_h(player)
    assert dialogs.messages == [("information", ui_text.text("harmony.menu"), text + (f"\n\n{tip}" if tip else ""))]
    out = capsys.readouterr().out.splitlines()
    assert [line for line in out if line.startswith(f"[하모니] H 키: 열지 않음 — {log or text}")], out
    return text, tip


def test_h_without_harmony_says_so(player, menus, monkeypatch, tmp_path, dialogs, capsys):  # noqa: F811
    drop_folder(player, "video", shot(tmp_path))
    text, tip = h_notice_matches_menu(player, player.sidebar, mov_item(player, "tk1.mov"), menus, monkeypatch, dialogs, capsys)
    assert text == f"{HARMONY} — 하모니가 없습니다" and tip.startswith("찾아본 곳: ")


def test_h_when_looking_for_harmony_fails_says_so(player, menus, monkeypatch, tmp_path, dialogs, capsys):  # noqa: F811
    def broken(platform=None, roots=None):
        raise PermissionError(13, "Permission denied", "/Applications")

    monkeypatch.setattr(harmony_apps, "find_harmony_apps", broken)
    drop_folder(player, "video", shot(tmp_path))
    text, tip = h_notice_matches_menu(player, player.sidebar, mov_item(player, "tk1.mov"), menus, monkeypatch, dialogs, capsys)
    assert text == f"{HARMONY} — 하모니를 찾아보지 못했습니다" and tip.startswith("PermissionError: ")


def test_h_with_two_selected_or_none_says_select_one(player, fake_harmony, fake_db, menus, monkeypatch, tmp_path, dialogs,  # noqa: F811
                                                     capsys):
    folder = shot(tmp_path)
    write_test_video(str(folder / "tk3.mov"), frames=2, size=(32, 24))
    drop_folder(player, "video", folder)
    player.sidebar.clearSelection()
    mov_item(player, "tk1.mov").setSelected(True)
    mov_item(player, "tk3.mov").setSelected(True)
    text, tip = h_notice_matches_menu(player, player.sidebar, mov_item(player, "tk1.mov"), menus, monkeypatch, dialogs, capsys,
                                      select=False)
    assert (text, tip) == (f"{HARMONY} — 하나만 고르세요", "")
    player.sidebar.clearSelection()  # 고른 것 없음 — 메뉴는 항목 위에서만 뜨지만 같은 줄(하나만 고르세요)
    dialogs.messages.clear()
    press_h(player)
    assert dialogs.messages == [("information", HARMONY, text)]


def test_h_on_a_job_list_item_outside_scene_frames_says_not_a_scene(new_player, dialogs, work_area, fake_harmony, menus,  # noqa: F811
                                                                    monkeypatch, capsys, slow_start):
    player = job_list_player(new_player, work_area, extra=["direct.mov"])
    text, tip = h_notice_matches_menu(player, player.sidebar, item_named(player.sidebar, "direct.mov"), menus, monkeypatch,
                                      dialogs, capsys)
    assert text == f"{HARMONY} — 하모니 씬 아님" and tip == ui_text.text("harmony.not_scene.tip")


def test_h_on_a_file_not_looked_up_by_name_says_so(player, fake_harmony, fake_db, menus, monkeypatch, tmp_path, dialogs,  # noqa: F811
                                                   capsys, slow_start):
    movie = write_test_video(str(tmp_path / "renders" / "shot_a_v01.mov"), frames=2, size=(32, 24))
    app_module.open_startup_file(player, movie)
    text, tip = h_notice_matches_menu(player, player.sidebar, mov_item(player, "shot_a_v01.mov"), menus, monkeypatch, dialogs,
                                      capsys)
    assert text == f"{HARMONY} — 하모니 씬 아님" and tip == NOT_SEARCHED_TIP


def test_h_while_the_scene_is_being_found_says_so(player, fake_harmony, fake_db, menus, monkeypatch, tmp_path, dialogs,  # noqa: F811
                                                  capsys, slow_start):
    drop_movie(player, tmp_path / "renders", "shot_a_v01.mov")
    assert player._harmony_start_timer.isActive()
    text, _tip = h_notice_matches_menu(player, player.sidebar, mov_item(player, "shot_a_v01.mov"), menus, monkeypatch, dialogs,
                                       capsys)
    assert text == f"{HARMONY} — 씬 찾는 중…"


def test_h_when_no_scene_was_found_says_so(player, fake_harmony, fake_db, searches, menus, monkeypatch, tmp_path, dialogs,  # noqa: F811
                                           capsys, fast_start):
    drop_movie(player, tmp_path / "renders", "nowhere.mov")
    wait_until(lambda: len(searches) == 1)
    settle(player)
    text, tip = h_notice_matches_menu(player, player.sidebar, mov_item(player, "nowhere.mov"), menus, monkeypatch, dialogs, capsys)
    assert text == f"{HARMONY} — 하모니 씬을 찾지 못함" and "'nowhere'" in tip


def test_h_when_the_search_failed_says_why(player, fake_harmony, fake_db, searches, menus, monkeypatch, tmp_path, dialogs,  # noqa: F811
                                           capsys, fast_start):
    shutil.rmtree(fake_db)
    drop_movie(player, tmp_path / "renders", "one.mov")
    wait_until(lambda: len(searches) == 1)
    settle(player)
    text, tip = h_notice_matches_menu(player, player.sidebar, mov_item(player, "one.mov"), menus, monkeypatch, dialogs, capsys)
    assert text == f"{HARMONY} — 하모니 씬을 찾지 못함" and tip.startswith("씬을 찾지 못했습니다: HarmonyDbMissing")


def test_h_notice_follows_the_language(player, menus, monkeypatch, tmp_path, dialogs, capsys):  # noqa: F811
    """English 화면: 안내 창의 제목·글은 메뉴처럼 English (기록 줄은 한국어)."""
    drop_folder(player, "video", shot(tmp_path))
    ui_text.set_language("en")
    text, _tip = h_notice_matches_menu(player, player.sidebar, mov_item(player, "tk1.mov"), menus, monkeypatch, dialogs, capsys,
                                       log=f"{HARMONY} — 하모니가 없습니다")
    assert text == "Open scene in Harmony — Harmony is not installed"


def test_h_is_the_only_single_key_shortcut_on_h_and_the_manual_lists_it():
    """새로 더한 H가 다른 처리를 가리지 않음(사용자 요청 '단축키 겹치는 거 없는지도'): 키 표에 H·ㅗ는 하나뿐, 코드에서 H·ㅗ를 받는
    곳은 그 표 하나(Qt.Key_H·'ㅗ' 비교·QKeySequence/setShortcut("H") 없음 — Key_Home 등은 아님), 매뉴얼(한/영) 단축키 표에 H는
    `H (ㅗ)` 한 줄."""
    rows = [*player_menus.KEY_SHORTCUTS, *player_menus.ITEM_KEY_SHORTCUTS, player_menus.HARMONY_KEY_SHORTCUT]
    assert [row[0] for row in rows].count(Qt.Key_H) == 1 and [row[1] for row in rows].count("ㅗ") == 1
    assert player_menus.HARMONY_KEY_SHORTCUT == (Qt.Key_H, "ㅗ", "harmony.menu", "_harmony_open_for_key")
    hits = {}
    for path in sorted(pathlib.Path(sidebar_harmony.__file__).parent.glob("*.py")):
        text = path.read_text(encoding="utf-8")
        for pattern in (r"Key_H\b", r"""["']ㅗ["']""", r"""(QKeySequence|setShortcut)\(\s*["']H["']"""):
            hits.setdefault(path.name, []).extend(pattern for _ in re.finditer(pattern, text))
    assert {name: found for name, found in hits.items() if found} == {"player_menus.py": [r"Key_H\b", r"""["']ㅗ["']"""]}
    for content in (manual_content, manual_content_en):
        page = next(item for item in content.PAGES if item.key == "shortcuts")
        specs = [spec for block in page.blocks if block[0] == "keys" for row_spec, _text in block[1]
                 for spec in ((row_spec,) if isinstance(row_spec, str) else row_spec)]
        assert [spec for spec in specs if re.match(r"H\b", spec)] == ["H (ㅗ)"], content.__name__


# ---------------------------------------------------------------- 영상 영역 우클릭 메뉴 (2026-12-10 — 보이는 A 파일)

NO_VIDEO = f"{HARMONY} — 열린 영상이 없습니다"


def video_menu(player):
    """영상 영역 우클릭 메뉴 (띄우지 않고 만들기만) → (메뉴, 맨 위 하모니 줄 동작)."""
    menu = player.build_video_context_menu()
    return menu, menu.actions()[0]


def video_harmony(player):
    """영상 영역 메뉴의 하모니 하위 메뉴 (aboutToShow — 버전 읽기가 시작됨)."""
    menu, line = video_menu(player)
    line.menu().aboutToShow.emit()
    return menu, line.menu()


def test_video_menu_has_the_harmony_line_on_top_then_a_separator_then_the_menu_bar(player, fake_harmony, monkeypatch):
    player.filename_a = ""
    menu, line = video_menu(player)
    try:
        assert (line.text(), line.isEnabled(), line.menu()) == (NO_VIDEO, False, None)
        actions = menu.actions()
        assert actions[1].isSeparator()
        assert actions[2:] == player.menuBar().actions()
    finally:
        menu.deleteLater()


def test_video_menu_without_harmony_has_the_same_disabled_line_as_the_sidebar(new_player, dialogs, work_area, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setattr(harmony_apps, "WINDOWS_ROOT_ENVS", ("YC_TEST_PROGRAM_FILES",))
    monkeypatch.setenv("YC_TEST_PROGRAM_FILES", str(tmp_path / "empty program files"))
    player = job_list_player(new_player, work_area)
    player.filename_a = item_named(player.sidebar, "a.mov").data(Qt.UserRole)
    menu, line = video_menu(player)
    try:
        assert (line.text(), line.isEnabled()) == (f"{HARMONY} — 하모니가 없습니다", False)
        assert line.toolTip().startswith("찾아본 곳: ")
    finally:
        menu.deleteLater()


@pytest.mark.parametrize("pick, version", [(CURRENT, None), ("16 take_b", 16)])
def test_video_menu_opens_the_scene_of_the_shown_A_file(new_player, dialogs, work_area, fake_harmony, fake_db, job_tables,  # noqa: F811
                                                        launches, versions_dbu, monkeypatch, pick, version):
    add_job_list_scene(fake_db)
    job_tables.tables = [{"job_01": "ENV_X"}]
    player = job_list_player(new_player, work_area)
    player.filename_a = item_named(player.sidebar, "a.mov").data(Qt.UserRole)
    player.filename_b = item_named(player.sidebar, "a.mov").data(Qt.UserRole)
    versions_dbu.gate.set()
    menu, harmony = video_harmony(player)
    try:
        versions_settled(player)
        assert menu.actions()[0].text() == HARMONY
        assert [row[0] for row in menu_tree(harmony)] == SHOWN
        find_action(harmony, ("Harmony 27 Premium", pick)).trigger()
        app = harmony_apps.find_harmony_apps(sys.platform)[1]
        assert launches.calls == [(app.path, "ENV_X", "job_01", "001")] and launches.versions == [version]
        assert dialogs.errors() == []
    finally:
        menu.deleteLater()


def test_video_menu_follows_A_not_B(new_player, dialogs, work_area, fake_harmony, monkeypatch):  # noqa: F811
    player = job_list_player(new_player, work_area)
    player.filename_a = item_named(player.sidebar, "a.mov").data(Qt.UserRole)
    player.filename_b = os.path.join(os.path.dirname(os.path.dirname(player.filename_a)), "direct.mov")  # scene-*/frames 밖 — 경로 규칙에 안 맞는 B
    menu, line = video_menu(player)
    try:
        assert (line.text(), line.isEnabled()) == (HARMONY, True)
    finally:
        menu.deleteLater()
    player.filename_a, player.filename_b = player.filename_b, player.filename_a
    menu, line = video_menu(player)
    try:
        assert (line.text(), line.isEnabled()) == (f"{HARMONY} — 하모니 씬 아님", False)
    finally:
        menu.deleteLater()


def test_video_menu_links_an_A_found_by_name(player, fake_harmony, fake_db, searches, tmp_path):
    folder = tmp_path / "renders"
    write_test_video(str(folder / "shot_a_v01.mov"), frames=2, size=(32, 24))
    drop_folder(player, "video", folder)
    settle(player)
    player.filename_a = str(folder / "shot_a_v01.mov")
    menu, line = video_menu(player)
    try:
        assert (line.text(), line.isEnabled()) == (HARMONY, True)
        assert menu_tree(line.menu())[0][2].startswith(f"{ENV_LATER} / JOB_A / 010\n")
    finally:
        menu.deleteLater()


def test_video_menu_skips_the_name_search_for_a_file_the_sidebar_skips(player, fake_harmony, fake_db, searches, tmp_path):
    folder = tmp_path / "renders"
    write_test_video(str(folder / "shot_a_v01.mov"), frames=2, size=(32, 24))
    drop_folder(player, "video", folder)
    settle(player)
    player._harmony_skip_name_search(str(folder / "shot_a_v01.mov"))  # 창을 열 때 받은 파일처럼 — 표에 이름이 있어도 이름으로 잇지 않음
    player.filename_a = str(folder / "shot_a_v01.mov")
    menu, line = video_menu(player)
    try:
        assert line.text() == f"{HARMONY} — 하모니 씬 아님" and not line.isEnabled()
    finally:
        menu.deleteLater()


def test_video_menu_takes_a_sequence_A_from_the_seq_list_or_from_its_path(player, fake_harmony, fake_db, monkeypatch, tmp_path):
    frames = tmp_path / "JOB_A" / "scene-010" / "frames"
    make_seq(str(frames), "shot_s", [1, 2])
    drop_folder(player, "video", frames)
    seq = seq_item(player, "shot_s").data(Qt.UserRole)
    seen = []
    target = player._harmony_target
    monkeypatch.setattr(player, "_harmony_target", lambda entries, platform: (seen.append(entries), target(entries, platform))[1])
    for listed in (True, False):
        if not listed:
            player.seq_sidebar.clear()
        player.filename_a = seq.identity  # 열린 시퀀스는 가상 경로 <폴더>/<base>.seq
        menu, line = video_menu(player)
        try:
            assert (line.text(), line.isEnabled()) == (HARMONY, True)
        finally:
            menu.deleteLater()
    assert [[(kind, value.identity) for kind, value in entries] for entries in seen] == [[("seq", seq.identity)]] * 2
    assert seen[0][0][1] == seq


def test_versions_arriving_after_the_video_menu_is_deleted_are_dropped(new_player, dialogs, work_area, fake_harmony,  # noqa: F811
                                                                       fake_db, versions_dbu, monkeypatch):
    player = job_list_player(new_player, work_area)
    player.filename_a = item_named(player.sidebar, "a.mov").data(Qt.UserRole)
    menu, harmony = video_harmony(player)
    [read] = player._harmony_version_reads
    sip.delete(menu)  # show_video_context_menu가 deleteLater로 지운 뒤
    versions_dbu.gate.set()
    assert read.done.wait(10)
    player._harmony_versions_tick()
    assert player._harmony_version_reads == [] and sip.isdeleted(harmony)


# ---------------------------------------------------------------- Mac: 공유 설정을 다 읽은 뒤에 이름 찾기 (2026-12-11)
# 그 Mac의 공유 위치 변환(`/usadata2` → `/System/Volumes/Data/mnt/usadata2`)은 공유 설정을 읽은 뒤에야 생김 — 그 전에 찾기를 시작하면 모든 씬
# 링크가 끊겨 보여 '읽을 것 없음'으로 굳음. Windows는 글자 그대로. 플랫폼은 동기로 도는 시작 판단·완료 처리 둘레에서만 바꿈 (찾기 스레드가 도는 동안
# sys.platform을 바꾸지 않게 — 여기는 가짜 찾기라 스레드 없음).

DEFERRED_LINE = "[하모니] 공유 설정을 읽는 중이라 씬 찾기를 미룸 — 다 읽은 뒤 시작"


def loading_player(player, tmp_path):
    """이름 찾기 항목이 하나 있고 공유 설정을 아직 읽는 중인 창 (시작 타이머는 멈춤)."""
    drop_movie(player, tmp_path / "renders", "shot_a_v01.mov")
    player._harmony_start_timer.stop()
    player.shared_config_loading = True


def start_on(platform, monkeypatch, player):
    with monkeypatch.context() as m:
        m.setattr(sys, "platform", platform)
        fire_start(player)


def test_mac_defers_the_name_search_while_shared_config_loads_and_logs_once(player, fake_harmony, fake_db, fake_searches,
                                                                            monkeypatch, tmp_path, capsys):
    loading_player(player, tmp_path)
    capsys.readouterr()
    start_on("darwin", monkeypatch, player)
    start_on("darwin", monkeypatch, player)
    assert fake_searches == [] and player._harmony_search is None
    assert capsys.readouterr().out.splitlines().count(DEFERRED_LINE) == 1  # 타이머가 두 번 돌아도 한 줄


def test_mac_search_starts_after_shared_config_finishes_loading(player, fake_harmony, fake_db, fake_searches, monkeypatch, tmp_path,
                                                                ):
    """진짜 `_on_shared_config_loaded`를 돌림(새 버전 확인만 대역 — NAS를 읽지 않게): 끝나면 시작 타이머가 켜지고 찾기가 시작됨."""
    from yesoncheck.shared_config_load import SharedConfigState

    loading_player(player, tmp_path)
    start_on("darwin", monkeypatch, player)
    assert fake_searches == []
    monkeypatch.setattr(player, "start_update_check", lambda manual=False: None)
    with monkeypatch.context() as m:
        m.setattr(sys, "platform", "darwin")
        player._on_shared_config_loaded(SharedConfigState(elapsed=0.0))
    assert player.shared_config_loading is False and player._harmony_start_timer.isActive()
    start_on("darwin", monkeypatch, player)
    assert len(fake_searches) == 1 and fake_searches[0].started and fake_searches[0].keys == {"shot_a_v01"}


def test_windows_search_is_not_deferred_and_loading_does_not_retrigger(player, fake_harmony, fake_db, fake_searches, monkeypatch,
                                                                       tmp_path, capsys):
    from yesoncheck.shared_config_load import SharedConfigState

    loading_player(player, tmp_path)
    capsys.readouterr()
    start_on("win32", monkeypatch, player)
    assert len(fake_searches) == 1 and fake_searches[0].started
    assert DEFERRED_LINE not in capsys.readouterr().out
    player._harmony_start_timer.stop()
    monkeypatch.setattr(player, "start_update_check", lambda manual=False: None)
    with monkeypatch.context() as m:
        m.setattr(sys, "platform", "win32")
        player._on_shared_config_loaded(SharedConfigState(elapsed=0.0))
    assert not player._harmony_start_timer.isActive()  # Windows는 다시 시작을 걸지 않음


# ---------------------------------------------------------------- 미룬 동안의 메뉴·H 키 (최종 검토 — 거짓 '못 찾음'이 아니라 '찾는 중')

def deferred_target(player, platform):
    return player._harmony_target([("mov", player.sidebar.item(0).data(Qt.UserRole))], platform)


def test_mac_menu_target_is_searching_while_the_search_is_deferred(player, fake_harmony, fake_db, fake_searches, monkeypatch,
                                                                    tmp_path):
    loading_player(player, tmp_path)
    start_on("darwin", monkeypatch, player)  # 미룸 — 찾기도 표도 없음
    assert fake_searches == [] and player._harmony_table is None
    assert deferred_target(player, "darwin")[3][0] == "harmony.searching"


def test_windows_menu_target_while_loading_is_unchanged_not_searching(player, fake_harmony, fake_db, fake_searches, monkeypatch,
                                                                       tmp_path):
    loading_player(player, tmp_path)
    player._harmony_search = None  # 시작 타이머도 멈춤 — 예전과 같이 '못 찾음'으로 판정됨
    assert deferred_target(player, "win32")[3][0] == "harmony.not_found"


@pytest.mark.skipif(sys.platform != "darwin", reason="H 키는 sys.platform을 읽음 — Mac 판정만 봄")
def test_h_key_during_the_mac_deferral_says_searching_not_not_found(player, fake_harmony, fake_db, fake_searches, menus, monkeypatch,
                                                                    tmp_path, dialogs, capsys):
    loading_player(player, tmp_path)
    start_on("darwin", monkeypatch, player)
    text, _tip = h_notice_matches_menu(player, player.sidebar, mov_item(player, "shot_a_v01.mov"), menus, monkeypatch, dialogs,
                                       capsys)
    assert text == f"{HARMONY} — 씬 찾는 중…"
