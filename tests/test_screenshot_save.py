"""screenshot_save — 저장 폴더 규칙, 덮어쓰지 않는 저장, 폴더 열기."""

import json
import os
from types import SimpleNamespace

import pytest
from PyQt5.QtCore import QStandardPaths
from PyQt5.QtGui import QColor, QImage

from yesoncheck import screenshot_save
from yesoncheck.user_files import UserFileError


def small_image():
    image = QImage(4, 3, QImage.Format_RGB32)
    image.fill(QColor(10, 20, 30))
    return image


@pytest.fixture
def prefs(tmp_path, monkeypatch):
    path = tmp_path / "prefs.json"
    monkeypatch.setattr(screenshot_save, "prefs_path", lambda: str(path))
    return path


@pytest.mark.parametrize("platform, kind", [("win32", QStandardPaths.DownloadLocation),
                                            ("darwin", QStandardPaths.PicturesLocation)])
def test_default_folder_per_platform(monkeypatch, tmp_path, platform, kind):
    asked = []
    monkeypatch.setattr(screenshot_save, "standard_location", lambda k: asked.append(k) or str(tmp_path))
    assert screenshot_save.default_folder(platform) == str(tmp_path / "yesoncheck_screenshot")
    assert asked == [kind]


def test_default_folder_unknown_location_is_an_error(monkeypatch):
    monkeypatch.setattr(screenshot_save, "standard_location", lambda k: "")
    with pytest.raises(screenshot_save.SaveFolderError, match="사진 폴더"):
        screenshot_save.default_folder("darwin")
    with pytest.raises(screenshot_save.SaveFolderError, match="다운로드"):
        screenshot_save.default_folder("win32")


def test_saved_folder_roundtrip_keeps_other_keys(prefs, tmp_path):
    prefs.write_text(json.dumps({"slider_thumbnails": True}))
    assert screenshot_save.saved_folder() is None
    chosen = str(tmp_path / "mine")
    screenshot_save.set_folder(chosen)
    assert screenshot_save.saved_folder() == chosen
    assert json.loads(prefs.read_text()) == {"slider_thumbnails": True, "screenshot_save_dir": chosen}
    screenshot_save.clear_folder()
    assert screenshot_save.saved_folder() is None
    assert json.loads(prefs.read_text()) == {"slider_thumbnails": True}


def test_saved_folder_none_value_is_none(prefs):
    prefs.write_text(json.dumps({"screenshot_save_dir": None}))
    assert screenshot_save.saved_folder() is None


@pytest.mark.parametrize("value", [3, "", "rel/dir"])
def test_bad_saved_value_is_a_value_error(prefs, value):
    prefs.write_text(json.dumps({"screenshot_save_dir": value}))
    with pytest.raises(ValueError):
        screenshot_save.saved_folder()


def test_broken_prefs_is_a_user_file_error_and_not_overwritten(prefs, tmp_path):
    prefs.write_bytes(b"{broken")
    with pytest.raises(UserFileError):
        screenshot_save.saved_folder()
    with pytest.raises(UserFileError):
        screenshot_save.set_folder(str(tmp_path / "x"))
    assert prefs.read_bytes() == b"{broken"


def test_set_folder_rejects_before_writing(prefs):
    with pytest.raises(TypeError):
        screenshot_save.set_folder(3)
    with pytest.raises(ValueError):
        screenshot_save.set_folder("rel")
    with pytest.raises(ValueError):
        screenshot_save.set_folder("")
    assert not prefs.exists()


def test_current_folder_marks_default(prefs, monkeypatch, tmp_path):
    monkeypatch.setattr(screenshot_save, "default_folder", lambda platform=None: str(tmp_path / "def"))
    assert screenshot_save.current_folder() == (str(tmp_path / "def"), True)
    screenshot_save.set_folder(str(tmp_path / "pick"))
    assert screenshot_save.current_folder() == (str(tmp_path / "pick"), False)


def test_prefs_path_is_the_hover_strip_one():
    from yesoncheck import hover_strip

    assert screenshot_save.prefs_path() == hover_strip.prefs_path()


def test_save_png_writes_the_name_then_numbers(tmp_path):
    img = small_image()
    assert screenshot_save.save_png(img, str(tmp_path), "a_f0001.png", create=False) == str(tmp_path / "a_f0001.png")
    assert screenshot_save.save_png(img, str(tmp_path), "a_f0001.png", create=False) == str(tmp_path / "a_f0001_2.png")
    assert screenshot_save.save_png(img, str(tmp_path), "a_f0001.png", create=False) == str(tmp_path / "a_f0001_3.png")
    assert not [n for n in os.listdir(tmp_path) if n.startswith(".tmp")]
    assert QImage(str(tmp_path / "a_f0001_3.png")).size() == img.size()


def test_save_png_never_overwrites_existing_files(tmp_path):
    (tmp_path / "a.png").write_bytes(b"keep")
    screenshot_save.save_png(small_image(), str(tmp_path), "a.png", create=False)
    assert (tmp_path / "a.png").read_bytes() == b"keep"


def test_save_png_skips_a_name_that_appears_between_check_and_write(tmp_path, monkeypatch):
    real_open = os.open
    target = str(tmp_path / "a.png")
    intruded = []

    def open_with_intruder(path, flags, *args, **kwargs):
        if path == target and not intruded:
            intruded.append(True)
            with open(target, "wb") as fh:
                fh.write(b"other window")
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(screenshot_save.os, "open", open_with_intruder)
    result = screenshot_save.save_png(small_image(), str(tmp_path), "a.png", create=False)
    assert intruded
    assert result == str(tmp_path / "a_2.png")
    assert (tmp_path / "a.png").read_bytes() == b"other window"
    assert not [n for n in os.listdir(tmp_path) if n.startswith(".tmp")]


def test_save_png_missing_chosen_folder_fails_without_creating(tmp_path):
    with pytest.raises(screenshot_save.SaveFolderError, match="저장 폴더가 없습니다"):
        screenshot_save.save_png(small_image(), str(tmp_path / "gone"), "a.png", create=False)
    assert not (tmp_path / "gone").exists()


def test_save_png_creates_the_default_folder(tmp_path):
    folder = tmp_path / "new" / "yesoncheck_screenshot"
    result = screenshot_save.save_png(small_image(), str(folder), "a.png", create=True)
    assert result == str(folder / "a.png")
    assert (folder / "a.png").is_file()


def test_save_png_all_numbers_taken_is_an_error(tmp_path, monkeypatch):
    monkeypatch.setattr(screenshot_save, "MAX_SAME_NAME", 3)
    for name in ("a.png", "a_2.png", "a_3.png"):
        (tmp_path / name).write_bytes(b"keep " + name.encode())
    with pytest.raises(screenshot_save.SaveFolderError, match="a.png"):
        screenshot_save.save_png(small_image(), str(tmp_path), "a.png", create=False)
    for name in ("a.png", "a_2.png", "a_3.png"):
        assert (tmp_path / name).read_bytes() == b"keep " + name.encode()
    assert sorted(os.listdir(tmp_path)) == ["a.png", "a_2.png", "a_3.png"]


def test_save_png_failed_write_leaves_no_files(tmp_path, monkeypatch):
    def boom(src, dst):
        raise OSError("replace failed")

    monkeypatch.setattr(screenshot_save.os, "replace", boom)
    with pytest.raises(OSError, match="replace failed"):
        screenshot_save.save_png(small_image(), str(tmp_path), "a.png", create=False)
    assert os.listdir(tmp_path) == []


def test_save_png_image_save_false_is_a_save_error(tmp_path):
    with pytest.raises(screenshot_save.SaveFolderError, match="스크린샷을 저장하지 못했습니다"):
        screenshot_save.save_png(QImage(), str(tmp_path), "a.png", create=False)
    assert os.listdir(tmp_path) == []


def test_open_folder_commands(monkeypatch, tmp_path):
    calls = []

    def run(command, **kwargs):
        calls.append(command)
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(screenshot_save.subprocess, "run", run)
    screenshot_save.open_folder(str(tmp_path), "darwin")
    assert calls == [["/usr/bin/open", str(tmp_path)]]

    monkeypatch.setattr(screenshot_save.subprocess, "run",
                        lambda command, **kw: SimpleNamespace(returncode=1, stdout="", stderr="nope"))
    with pytest.raises(RuntimeError, match="nope") as info:
        screenshot_save.open_folder(str(tmp_path), "darwin")
    assert "/usr/bin/open" in str(info.value)

    started = []
    monkeypatch.setattr(os, "startfile", started.append, raising=False)
    screenshot_save.open_folder(str(tmp_path), "win32")
    assert started == [str(tmp_path)]


def test_conftest_keeps_standard_location_in_a_temp_folder():
    assert (screenshot_save.standard_location(QStandardPaths.PicturesLocation)
            != QStandardPaths.writableLocation(QStandardPaths.PicturesLocation))


def test_standard_location_is_one_stable_temp_folder_per_test():
    first = screenshot_save.standard_location(QStandardPaths.PicturesLocation)
    assert screenshot_save.standard_location(QStandardPaths.DownloadLocation) == first
    assert screenshot_save.default_folder("darwin") == screenshot_save.default_folder("darwin")
    assert first != QStandardPaths.writableLocation(QStandardPaths.PicturesLocation)
