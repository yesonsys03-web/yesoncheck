"""screenshot_save — 저장 폴더 규칙, 덮어쓰지 않는 저장, 폴더 열기."""

import errno
import json
import ntpath
import os
import sys
from types import SimpleNamespace

import pytest
from PIL import Image, JpegImagePlugin
from PyQt5.QtCore import QStandardPaths
from PyQt5.QtGui import QColor, QImage

from tests.shot_slot_errors import slot_errors  # noqa: F401 (autouse 픽스처 — Qt 슬롯에서 빠져나간 예외를 실패로)
from tests.test_screenshot_capture import platform_sys
from yesoncheck import screenshot_save, user_files
from yesoncheck.user_files import UserFileError

# 폴더 권한 비트(chmod 0o500)로 쓰기를 막아 진짜 OS 오류를 보는 시험 — Windows의 chmod는 읽기 전용 표시만 바꿔 폴더 쓰기를 막지 못하고,
# root는 권한 비트를 무시하므로 둘에서는 막을 수 없음
needs_posix_permissions = pytest.mark.skipif(
    sys.platform == "win32" or (hasattr(os, "geteuid") and os.geteuid() == 0),
    reason="chmod 0o500으로 폴더 쓰기를 막을 수 없음 (Windows의 chmod는 읽기 전용 표시만, root는 권한 비트를 무시)")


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


def test_save_jpg_writes_the_name_then_numbers(tmp_path):
    img = small_image()
    assert screenshot_save.save_jpg(img, str(tmp_path), "a_f0001.jpg", create=False) == str(tmp_path / "a_f0001.jpg")
    assert screenshot_save.save_jpg(img, str(tmp_path), "a_f0001.jpg", create=False) == str(tmp_path / "a_f0001_2.jpg")
    assert screenshot_save.save_jpg(img, str(tmp_path), "a_f0001.jpg", create=False) == str(tmp_path / "a_f0001_3.jpg")
    assert not [n for n in os.listdir(tmp_path) if n.startswith(".tmp")]
    assert QImage(str(tmp_path / "a_f0001_3.jpg")).size() == img.size()


def test_save_jpg_never_overwrites_existing_files(tmp_path):
    (tmp_path / "a.jpg").write_bytes(b"keep")
    screenshot_save.save_jpg(small_image(), str(tmp_path), "a.jpg", create=False)
    assert (tmp_path / "a.jpg").read_bytes() == b"keep"


def test_save_jpg_skips_a_name_that_appears_between_check_and_write(tmp_path, monkeypatch):
    real_open = os.open
    target = str(tmp_path / "a.jpg")
    intruded = []

    def open_with_intruder(path, flags, *args, **kwargs):
        if path == target and not intruded:
            intruded.append(True)
            with open(target, "wb") as fh:
                fh.write(b"other window")
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(screenshot_save.os, "open", open_with_intruder)
    result = screenshot_save.save_jpg(small_image(), str(tmp_path), "a.jpg", create=False)
    assert intruded
    assert result == str(tmp_path / "a_2.jpg")
    assert (tmp_path / "a.jpg").read_bytes() == b"other window"
    assert not [n for n in os.listdir(tmp_path) if n.startswith(".tmp")]


def test_save_jpg_missing_chosen_folder_fails_without_creating(tmp_path):
    with pytest.raises(screenshot_save.SaveFolderError, match="저장 폴더가 없습니다"):
        screenshot_save.save_jpg(small_image(), str(tmp_path / "gone"), "a.jpg", create=False)
    assert not (tmp_path / "gone").exists()


def test_save_jpg_creates_the_default_folder(tmp_path):
    folder = tmp_path / "new" / "yesoncheck_screenshot"
    result = screenshot_save.save_jpg(small_image(), str(folder), "a.jpg", create=True)
    assert result == str(folder / "a.jpg")
    assert (folder / "a.jpg").is_file()


def test_save_jpg_all_numbers_taken_is_an_error(tmp_path, monkeypatch):
    monkeypatch.setattr(screenshot_save, "MAX_SAME_NAME", 3)
    for name in ("a.jpg", "a_2.jpg", "a_3.jpg"):
        (tmp_path / name).write_bytes(b"keep " + name.encode())
    with pytest.raises(screenshot_save.SaveFolderError, match="a.jpg"):
        screenshot_save.save_jpg(small_image(), str(tmp_path), "a.jpg", create=False)
    for name in ("a.jpg", "a_2.jpg", "a_3.jpg"):
        assert (tmp_path / name).read_bytes() == b"keep " + name.encode()
    assert sorted(os.listdir(tmp_path)) == ["a.jpg", "a_2.jpg", "a_3.jpg"]


def test_save_jpg_failed_write_leaves_no_files(tmp_path, monkeypatch):
    def boom(src, dst):
        raise OSError("replace failed")

    monkeypatch.setattr(user_files, "_replace", boom)      # 바꿔 끼우기는 user_files.replace_with_retry — 그 모듈의 이름을 바꿈
    with pytest.raises(OSError, match="replace failed"):
        screenshot_save.save_jpg(small_image(), str(tmp_path), "a.jpg", create=False)
    assert os.listdir(tmp_path) == []


@pytest.fixture
def write_denied_folder(tmp_path):
    """쓰기가 막힌 폴더 (0o500) — 끝나면 권한을 되돌려 임시 폴더를 지울 수 있게."""
    folder = tmp_path / "denied"
    folder.mkdir()
    folder.chmod(0o500)
    yield folder
    folder.chmod(0o700)


@needs_posix_permissions
def test_save_jpg_into_a_write_denied_folder_raises_the_os_permission_error(write_denied_folder):
    with pytest.raises(PermissionError) as info:
        screenshot_save.save_jpg(small_image(), str(write_denied_folder), "a_f0001.jpg", create=False)
    assert info.value.errno in (errno.EACCES, errno.EPERM)
    assert info.value.filename == str(write_denied_folder / "a_f0001.jpg")     # 숨은 임시 파일이 아니라 저장하려던 이름
    assert os.listdir(write_denied_folder) == []


def test_save_jpg_disk_error_while_writing_is_the_os_error_and_leaves_no_files(tmp_path, monkeypatch):
    def disk_full(path, mode="r", *args, **kwargs):
        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC), path)

    monkeypatch.setattr(screenshot_save, "open", disk_full, raising=False)
    with pytest.raises(OSError) as info:
        screenshot_save.save_jpg(small_image(), str(tmp_path), "a.jpg", create=False)
    assert type(info.value) is OSError and info.value.errno == errno.ENOSPC        # 감싸지 않음 — 이유(errno)가 그대로
    assert os.listdir(tmp_path) == []


def test_save_jpg_on_windows_retries_a_busy_replace_then_saves(tmp_path, monkeypatch):
    monkeypatch.setattr(screenshot_save, "sys", platform_sys("win32"))
    real_replace = os.replace
    calls, sleeps = [], []

    def busy_twice(src, dst):       # 백신·색인기가 막 만든 파일을 잠깐 연 것처럼
        calls.append(dst)
        if len(calls) <= 2:
            raise PermissionError(errno.EACCES, "The process cannot access the file", dst)
        real_replace(src, dst)

    monkeypatch.setattr(user_files, "_replace", busy_twice)
    monkeypatch.setattr(user_files, "_sleep", sleeps.append)
    result = screenshot_save.save_jpg(small_image(), str(tmp_path), "a.jpg", create=False)
    assert result == str(tmp_path / "a.jpg")
    assert calls == [result] * 3 and sleeps == [user_files._REPLACE_RETRY_INTERVAL_S] * 2
    assert os.listdir(tmp_path) == ["a.jpg"] and QImage(result).size() == small_image().size()


def test_save_jpg_on_windows_gives_up_after_the_retries_with_the_original_error(tmp_path, monkeypatch):
    monkeypatch.setattr(screenshot_save, "sys", platform_sys("win32"))
    calls, sleeps = [], []

    def always_busy(src, dst):
        calls.append(dst)
        raise PermissionError(errno.EACCES, "The process cannot access the file", dst)

    monkeypatch.setattr(user_files, "_replace", always_busy)
    monkeypatch.setattr(user_files, "_sleep", sleeps.append)
    with pytest.raises(PermissionError, match="cannot access the file"):
        screenshot_save.save_jpg(small_image(), str(tmp_path), "a.jpg", create=False)
    assert len(calls) == user_files._REPLACE_RETRIES + 1 and len(sleeps) == user_files._REPLACE_RETRIES
    assert os.listdir(tmp_path) == []


@pytest.mark.parametrize("platform", ["darwin", "linux"])
def test_save_jpg_off_windows_does_not_retry_the_replace(tmp_path, monkeypatch, platform):
    monkeypatch.setattr(screenshot_save, "sys", platform_sys(platform))
    calls, sleeps = [], []

    def denied(src, dst):
        calls.append(dst)
        raise PermissionError(errno.EACCES, "denied", dst)

    monkeypatch.setattr(user_files, "_replace", denied)
    monkeypatch.setattr(user_files, "_sleep", sleeps.append)
    with pytest.raises(PermissionError, match="denied"):
        screenshot_save.save_jpg(small_image(), str(tmp_path), "a.jpg", create=False)
    assert len(calls) == 1 and sleeps == []
    assert os.listdir(tmp_path) == []


class _OsWithStuckFiles:
    """screenshot_save의 `os` 대역 — remove만 늘 실패(다른 프로그램이 연 파일처럼), replace도 실패, 나머지는 진짜 os."""

    def __getattr__(self, name):
        return getattr(os, name)

    @staticmethod
    def remove(path):
        raise PermissionError(errno.EACCES, "still open by another program", path)

    @staticmethod
    def replace(src, dst):
        raise OSError(errno.EIO, "replace failed")


def test_save_jpg_cleanup_failure_is_logged_and_the_original_error_is_raised(tmp_path, monkeypatch, capsys):
    def replace_failed(src, dst):
        raise OSError(errno.EIO, "replace failed")

    monkeypatch.setattr(user_files, "_replace", replace_failed)
    monkeypatch.setattr(screenshot_save, "os", _OsWithStuckFiles())
    with pytest.raises(OSError) as info:
        screenshot_save.save_jpg(small_image(), str(tmp_path), "a.jpg", create=False)
    assert type(info.value) is OSError and info.value.errno == errno.EIO and "replace failed" in str(info.value)
    err = capsys.readouterr().err
    assert "Traceback" in err and "still open by another program" in err
    assert "[스크린샷] 저장에 실패한 뒤 차지한 빈 파일을 지우지 못함" in err
    assert str(tmp_path / "a.jpg") in err            # 차지했지만 못 지운 파일 — 기록에 경로


def test_save_jpg_empty_image_is_a_value_error_and_leaves_no_files(tmp_path):
    with pytest.raises(ValueError):
        screenshot_save.save_jpg(QImage(), str(tmp_path), "a.jpg", create=False)
    assert os.listdir(tmp_path) == []


def test_save_jpg_encoder_failure_propagates_and_leaves_no_files(tmp_path, monkeypatch):
    def boom(image):
        raise OSError("encoder exploded")

    monkeypatch.setattr(screenshot_save.screenshot_encode, "jpeg_bytes", boom)
    with pytest.raises(OSError, match="encoder exploded"):
        screenshot_save.save_jpg(small_image(), str(tmp_path), "a.jpg", create=False)
    assert os.listdir(tmp_path) == []


def test_save_jpg_writes_a_444_jpeg_file_and_numbers_the_same_name(tmp_path):
    first = screenshot_save.save_jpg(small_image(), str(tmp_path), "a.jpg", create=False)
    second = screenshot_save.save_jpg(small_image(), str(tmp_path), "a.jpg", create=False)
    assert os.path.basename(second) == "a_2.jpg"
    for path in (first, second):
        with Image.open(path) as im:
            assert im.format == "JPEG" and im.size == (4, 3) and JpegImagePlugin.get_sampling(im) == 0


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


# ---- Windows 경로 구분자: Qt(QStandardPaths·QFileDialog)는 '/'를 주므로 os.path.join이 '\\'를 섞음 — 보이고 저장하는 경로는 모두 기본 구분자로.
# 이 Mac에서는 모듈의 path_module을 ntpath로 바꿔 Windows 길을 그대로 돌림 (진짜 Windows는 CI 몫).

@pytest.fixture
def windows_paths(monkeypatch):
    monkeypatch.setattr(screenshot_save, "path_module", ntpath)


def test_default_folder_uses_native_separators_on_windows(monkeypatch, windows_paths):
    monkeypatch.setattr(screenshot_save, "standard_location", lambda k: "C:/Users/me/Downloads")
    assert screenshot_save.default_folder("win32") == "C:\\Users\\me\\Downloads\\yesoncheck_screenshot"


def test_chosen_folder_is_stored_and_shown_with_native_separators_on_windows(prefs, windows_paths):
    screenshot_save.set_folder("C:/Users/me/Shots/")
    assert json.loads(prefs.read_text())[screenshot_save.PREF_KEY] == "C:\\Users\\me\\Shots"
    assert screenshot_save.current_folder() == ("C:\\Users\\me\\Shots", False)


def test_value_stored_by_an_earlier_build_with_slashes_is_accepted_and_shown_native(prefs, windows_paths):
    prefs.write_text(json.dumps({screenshot_save.PREF_KEY: "C:/Users/me/Old"}))
    assert screenshot_save.saved_folder() == "C:\\Users\\me\\Old"


def test_native_separators_change_nothing_on_posix(prefs, tmp_path, monkeypatch):
    monkeypatch.setattr(screenshot_save, "standard_location", lambda k: str(tmp_path))
    assert screenshot_save.default_folder("darwin") == str(tmp_path / "yesoncheck_screenshot")
    screenshot_save.set_folder(str(tmp_path / "mine"))
    assert screenshot_save.saved_folder() == str(tmp_path / "mine")
