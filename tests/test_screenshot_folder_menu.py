"""Settings → 스크린샷 저장 폴더 ▸ (PlayerScreenshotFolderMixin) — 보기·열기·바꾸기·기본으로.

저장 폴더는 시험마다 임시 prefs 파일 + conftest의 임시 표준 폴더. 폴더 고르기 창·Finder/탐색기는 인스턴스 대역으로만 (진짜로 열지 않음).
"""

import json
import ntpath
import os

import pytest
from PyQt5.QtWidgets import QToolButton

from tests.shot_slot_errors import slot_errors  # noqa: F401 (autouse 픽스처 — Qt 슬롯에서 빠져나간 예외를 실패로)
from tests.test_screenshot_capture import active_overlay, platform_sys, wait_until
from tests.test_work_paths_ui import make_config, new_player  # noqa: F401 (픽스처)
from yesoncheck import player_screenshot, player_screenshot_folder, screenshot_save, ui_text


@pytest.fixture(autouse=True)
def prefs(tmp_path, monkeypatch):
    path = tmp_path / "prefs.json"
    monkeypatch.setattr(screenshot_save, "prefs_path", lambda: str(path))
    return path


@pytest.fixture
def player(new_player, dialogs, tmp_path, qapp, monkeypatch):  # noqa: F811
    monkeypatch.setattr(player_screenshot, "CAPTURE_DELAY_MS", 20)
    monkeypatch.setattr(player_screenshot, "sys", platform_sys("win32"))
    p = new_player(make_config(str(tmp_path / "config"), {}))
    p.resize(1000, 700)
    p.show()
    assert wait_until(p.isVisible)
    qapp.processEvents()
    yield p
    p._screenshot_close(immediate=True)


def settings_menu(player):
    return next(action.menu() for action in player.menuBar().actions() if action.text() == "&Settings")


def default():
    return screenshot_save.default_folder()


def stub_dialog(player, answer, starts):
    def choose(start):
        starts.append(start)
        return answer

    player._screenshot_choose_folder_dialog = choose


def stub_reveal(player, calls):
    player._screenshot_reveal_folder = calls.append


def test_menu_sits_after_slider_thumbnails_with_four_items(player):
    titles = [a.text() for a in settings_menu(player).actions()]
    assert titles[titles.index(ui_text.text("settings.hover_thumbs")) + 1] == ui_text.text("settings.shot_folder")
    items = [a for a in player.screenshot_folder_menu.actions() if not a.isSeparator()]
    assert len(items) == 4
    assert not items[0].isEnabled() and items[0].text() == ui_text.text("settings.shot_folder.default", path=default())
    assert items[0] is player.screenshot_folder_path_action
    assert [a.text() for a in items[1:]] == [ui_text.text("settings.shot_folder.open"), ui_text.text("settings.shot_folder.change"),
                                             ui_text.text("settings.shot_folder.reset")]
    assert player.screenshot_folder_open_action.isEnabled() and player.screenshot_folder_change_action.isEnabled()
    assert not player.screenshot_folder_reset_action.isEnabled()


def test_change_saves_the_folder_and_updates_menu_tooltip_and_log(player, tmp_path, capsys):
    chosen = str(tmp_path / "picked")
    os.makedirs(chosen)
    starts = []
    stub_dialog(player, chosen, starts)
    player.start_screenshot()
    capsys.readouterr()
    player.screenshot_folder_change_action.trigger()
    assert starts == [os.path.dirname(default())]       # 기본 폴더는 아직 없음 → 그 위 폴더
    assert screenshot_save.current_folder() == (chosen, False)
    assert player.screenshot_folder_path_action.text() == chosen
    assert player.screenshot_folder_reset_action.isEnabled()
    tip = active_overlay(player._screenshot_frame).findChild(QToolButton, "shotSave").toolTip()
    assert tip == ui_text.text("shot.save", folder=chosen)
    assert f"[스크린샷] 저장 폴더: {chosen} (Settings 메뉴)" in capsys.readouterr().out


def test_change_starts_in_the_current_folder_when_it_exists(player, tmp_path):
    first = str(tmp_path / "first")
    os.makedirs(first)
    screenshot_save.set_folder(first)
    starts = []
    stub_dialog(player, "", starts)
    player.screenshot_folder_change_action.trigger()
    assert starts == [first]


def test_change_cancelled_does_nothing(player, prefs, dialogs):
    starts = []
    stub_dialog(player, "", starts)
    player.screenshot_folder_change_action.trigger()
    assert len(starts) == 1 and not prefs.exists() and not dialogs.errors()
    assert player.screenshot_folder_path_action.text() == ui_text.text("settings.shot_folder.default", path=default())


def test_change_write_failure_is_an_error_and_keeps_the_setting(player, tmp_path, dialogs, monkeypatch):
    def boom(folder):
        raise OSError("disk full")

    monkeypatch.setattr(screenshot_save, "set_folder", boom)
    stub_dialog(player, str(tmp_path / "x"), [])
    player.screenshot_folder_change_action.trigger()
    assert len(dialogs.criticals) == 1 and "disk full" in dialogs.criticals[0] and "Traceback" in dialogs.criticals[0]
    assert screenshot_save.current_folder() == (default(), True)


def test_reset_returns_to_default(player, tmp_path, capsys):
    chosen = str(tmp_path / "picked")
    screenshot_save.set_folder(chosen)
    player._sync_screenshot_folder_menu()
    assert player.screenshot_folder_reset_action.isEnabled()
    capsys.readouterr()
    player.screenshot_folder_reset_action.trigger()
    assert screenshot_save.current_folder() == (default(), True)
    assert player.screenshot_folder_path_action.text() == ui_text.text("settings.shot_folder.default", path=default())
    assert not player.screenshot_folder_reset_action.isEnabled()
    assert f"[스크린샷] 저장 폴더: 기본 ({default()})" in capsys.readouterr().out


def test_open_creates_the_default_folder_then_reveals_it(player):
    calls = []
    stub_reveal(player, calls)
    assert not os.path.exists(default())
    player.screenshot_folder_open_action.trigger()
    assert os.path.isdir(default()) and calls == [default()]


def test_open_existing_chosen_folder_reveals_it(player, tmp_path):
    chosen = str(tmp_path / "picked")
    os.makedirs(chosen)
    screenshot_save.set_folder(chosen)
    calls = []
    stub_reveal(player, calls)
    player.screenshot_folder_open_action.trigger()
    assert calls == [chosen]


def test_open_missing_chosen_folder_is_an_error(player, tmp_path, dialogs):
    chosen = str(tmp_path / "gone")
    screenshot_save.set_folder(chosen)
    calls = []
    stub_reveal(player, calls)
    player.screenshot_folder_open_action.trigger()
    assert calls == [] and not os.path.exists(chosen)
    assert len(dialogs.criticals) == 1 and screenshot_save.MISSING_FOLDER.format(folder=chosen) in dialogs.criticals[0]


def test_open_reveal_failure_shows_the_traceback(player, dialogs):
    def boom(folder):
        raise RuntimeError("cannot open")

    player._screenshot_reveal_folder = boom
    player.screenshot_folder_open_action.trigger()
    assert len(dialogs.criticals) == 1 and "cannot open" in dialogs.criticals[0] and "Traceback" in dialogs.criticals[0]


def test_broken_prefs_menu_says_unreadable_and_change_reports_error(player, dialogs, prefs, capsys):
    prefs.write_text("{ not json", encoding="utf-8")
    capsys.readouterr()
    player._sync_screenshot_folder_menu()
    assert player.screenshot_folder_path_action.text() == ui_text.text("settings.shot_folder.unreadable")
    assert "Traceback" in capsys.readouterr().err
    assert player.screenshot_folder_reset_action.isEnabled()
    starts = []
    stub_dialog(player, "/never", starts)
    player.screenshot_folder_change_action.trigger()
    assert starts == [] and len(dialogs.criticals) == 1 and "Traceback" in dialogs.criticals[0]
    assert player_screenshot_folder.CHANGE_FAILED in dialogs.criticals[0] and "UserFileError" in dialogs.criticals[0]
    assert prefs.read_bytes() == b"{ not json"            # 깨진 JSON은 바꾸기 창을 열지 않고 덮지도 않음 (나쁜 값과 다름 — 아래)
    player.screenshot_folder_reset_action.trigger()
    assert len(dialogs.criticals) == 2 and "Traceback" in dialogs.criticals[1]
    assert prefs.read_bytes() == b"{ not json"            # 깨진 파일은 덮지 않음


@pytest.mark.parametrize("value", [3, "", "rel/dir"])
def test_change_with_a_bad_saved_value_opens_at_the_default_and_the_choice_fixes_it(player, prefs, tmp_path, dialogs, capsys,
                                                                                     value):
    """값만 나쁜 설정(글이 아님·빈 글·상대 경로)은 바꾸기를 막지 않음: 트레이스백은 기록, 고르기 창은 기본 폴더에서, 고른 폴더가 그 값을 고침."""
    prefs.write_text(json.dumps({"screenshot_save_dir": value, "slider_thumbnails": True}), encoding="utf-8")
    os.makedirs(default())
    chosen = str(tmp_path / "picked")
    os.makedirs(chosen)
    starts = []
    stub_dialog(player, chosen, starts)
    capsys.readouterr()
    player.screenshot_folder_change_action.trigger()
    assert starts == [default()] and not dialogs.errors()
    err = capsys.readouterr().err
    assert "Traceback" in err and "ValueError" in err and repr(value) in err
    assert json.loads(prefs.read_text(encoding="utf-8")) == {"screenshot_save_dir": chosen, "slider_thumbnails": True}
    assert screenshot_save.current_folder() == (chosen, False)
    assert player.screenshot_folder_path_action.text() == chosen
    assert player.screenshot_folder_reset_action.isEnabled()


def test_change_with_a_bad_saved_value_cancelled_leaves_the_file_as_it_was(player, prefs, dialogs):
    original = json.dumps({"screenshot_save_dir": 3, "slider_thumbnails": True})
    prefs.write_text(original, encoding="utf-8")
    starts = []
    stub_dialog(player, "", starts)
    player.screenshot_folder_change_action.trigger()
    assert starts == [os.path.dirname(default())] and not dialogs.errors()     # 기본 폴더는 아직 없음 → 그 위
    assert prefs.read_text(encoding="utf-8") == original


def test_language_switch_retranslates_the_folder_menu(player):
    ui_text.set_language("en")
    player.retranslate_settings_menus()
    assert player.screenshot_folder_menu.menuAction().text() == "Screenshot folder"
    assert player.screenshot_folder_path_action.text() == f"{default()} (default)"
    assert player.screenshot_folder_open_action.text() == "Open folder"
    assert player.screenshot_folder_change_action.text() == "Change folder…"
    assert player.screenshot_folder_reset_action.text() == "Use default folder"


def test_open_frame_tooltip_follows_a_change_while_the_frame_is_away(player, tmp_path):
    new = str(tmp_path / "picked")
    os.makedirs(new)
    stub_dialog(player, new, [])
    player.start_screenshot()
    frame = player._screenshot_frame
    assert wait_until(lambda: frame.is_open)
    frame.go_away("error")
    assert frame.is_away
    player.screenshot_folder_change_action.trigger()
    player.start_screenshot()                           # S — 되살림
    assert player._screenshot_frame is frame and not frame.is_away
    tip = active_overlay(frame).findChild(QToolButton, "shotSave").toolTip()
    assert tip == ui_text.text("shot.save", folder=new)


def test_change_on_windows_shows_logs_and_stores_native_separators(player, prefs, monkeypatch, capsys):
    """QFileDialog는 Windows에서도 '/' 경로를 줌 — 메뉴 줄·저장 단추 툴팁·기록·저장값은 모두 '\\'로."""
    monkeypatch.setattr(screenshot_save, "path_module", ntpath)
    stub_dialog(player, "C:/Users/me/Shots", [])
    player.start_screenshot()
    capsys.readouterr()
    player.screenshot_folder_change_action.trigger()
    native = "C:\\Users\\me\\Shots"
    assert json.loads(prefs.read_text())[screenshot_save.PREF_KEY] == native
    assert player.screenshot_folder_path_action.text() == native
    assert active_overlay(player._screenshot_frame).findChild(QToolButton, "shotSave").toolTip() == ui_text.text("shot.save", folder=native)
    assert f"[스크린샷] 저장 폴더: {native} (Settings 메뉴)" in capsys.readouterr().out
