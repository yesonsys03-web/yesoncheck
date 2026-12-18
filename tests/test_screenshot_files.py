"""스크린샷 파일 규칙 (screenshot_files — Qt 없음): 이름·폴더·옛 파일 지우기."""

import os
import shutil
import time
from datetime import datetime, timedelta

import pytest

from tests.shot_slot_errors import slot_errors  # noqa: F401 (autouse 픽스처 — Qt 슬롯에서 빠져나간 예외를 실패로)
from yesoncheck import screenshot_files as sf

NOW = datetime(2026, 12, 15, 9, 30, 5)


def test_video_name_uses_stem_and_padded_frame():
    assert sf.file_name("/x/y/EP101_SC001_TK1.mov", 42, NOW) == "EP101_SC001_TK1_f0042.jpg"
    assert sf.file_name("/x/a.b.mp4", 1, NOW) == "a.b_f0001.jpg"


def test_file_names_use_the_encoder_extension(video="/x/a.mov"):
    """파일 이름의 확장자는 JPG 작성기(screenshot_encode)의 것과 한 곳 — 이 모듈(Qt 없음)이 그 글자를 쥐고 작성기가 그대로 씀."""
    from yesoncheck import screenshot_encode

    assert screenshot_encode.EXTENSION == sf.EXTENSION == ".jpg"
    assert sf.file_name(video, 1, NOW).endswith(sf.EXTENSION)
    assert sf.file_name(None, 1, NOW).endswith(sf.EXTENSION)
    assert sf.CLEANED_EXTENSIONS[0] == sf.EXTENSION


def test_long_frame_number_is_not_cut():
    assert sf.file_name("/x/a.mov", 123456, NOW) == "a_f123456.jpg"


def test_sequence_uses_base():
    assert sf.file_name("/x/shots/BG_010.seq", 7, NOW) == "BG_010_f0007.jpg"


@pytest.mark.parametrize("video", [None, ""])
def test_no_video_uses_date_name(video):
    assert sf.file_name(video, 5, NOW) == "YesonCheck_20261215_093005.jpg"


def test_bad_characters_become_underscore():
    assert sf.file_name('/x/a<b>c:"d|e?f*g.mov', 3, NOW) == "a_b_c__d_e_f_g_f0003.jpg"
    assert sf.file_name("/x/a\x01b.mov", 3, NOW) == "a_b_f0003.jpg"


def test_stem_is_cut_to_120():
    name = sf.file_name("/x/" + "가" * 200 + ".mov", 3, NOW)
    assert name == "가" * 120 + "_f0003.jpg"


def test_folder_per_platform(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    home = os.path.expanduser("~")
    assert sf.folder("darwin") == os.path.join(home, "Library", "Caches", "YesonCheck", "screenshots")
    assert sf.folder("linux") == os.path.join(home, ".cache", "YesonCheck", "screenshots")
    assert sf.folder("win32") == os.path.join(str(tmp_path / "local"), "YesonCheck", "screenshots")


def test_folder_reads_home_each_call(monkeypatch, tmp_path):
    # Windows의 expanduser는 HOME이 아니라 USERPROFILE을 읽으므로 둘 다 바꿈
    monkeypatch.setenv("HOME", str(tmp_path / "a"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "a"))
    first = sf.folder("linux")
    monkeypatch.setenv("HOME", str(tmp_path / "b"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "b"))
    assert sf.folder("linux") != first


def _make(path, age_days):
    path.write_bytes(b"x")
    t = time.time() - age_days * 86400
    os.utime(path, (t, t))


def test_remove_old_boundary_and_image_files_only(tmp_path):
    """오래된 .jpg와 2.6.0이 남긴 .png를 지우고, 새 것·다른 확장자는 남김."""
    now = datetime.now()
    _make(tmp_path / "old.jpg", 7.5)
    _make(tmp_path / "old_2.6.0.png", 7.5)
    _make(tmp_path / "new.jpg", 6.5)
    _make(tmp_path / "new.png", 6.5)
    _make(tmp_path / "old.txt", 30)
    assert sf.remove_old(str(tmp_path), now) == []
    assert sorted(os.listdir(tmp_path)) == ["new.jpg", "new.png", "old.txt"]


def test_remove_old_missing_folder(tmp_path):
    assert sf.remove_old(str(tmp_path / "none"), datetime.now()) == []


def test_remove_old_reports_failures(tmp_path, monkeypatch):
    _make(tmp_path / "old.jpg", 30)

    def boom(path):
        raise PermissionError("잠김")

    monkeypatch.setattr(sf.os, "remove", boom)
    out = sf.remove_old(str(tmp_path), datetime.now())
    assert len(out) == 1 and out[0].endswith("old.jpg: PermissionError: 잠김")


def test_capture_folder_is_new_and_named_by_time_and_pid(tmp_path):
    now = datetime(2026, 12, 16, 9, 8, 7, 654321)
    path = sf.capture_folder(now, base=str(tmp_path), pid=4242)
    assert path == str(tmp_path / "20261216_090807_654321_4242") and os.path.isdir(path)
    with pytest.raises(FileExistsError):
        sf.capture_folder(now, base=str(tmp_path), pid=4242)  # 같은 이름을 다시 쓰지 않음 — 덮지 않고 크게


def test_capture_folder_default_base_is_the_cache_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(sf, "folder", lambda platform=None: str(tmp_path / "c"))
    assert os.path.dirname(sf.capture_folder(datetime(2026, 1, 1))) == str(tmp_path / "c")


def test_remove_old_removes_old_subfolders_and_loose_files_only(tmp_path):
    now = datetime.now()
    old_dir = tmp_path / "old_dir"
    old_dir.mkdir()
    _make(old_dir / "a.jpg", 8)
    t = time.time() - 8 * 86400
    os.utime(old_dir, (t, t))
    fresh_dir = tmp_path / "fresh_dir"
    fresh_dir.mkdir()
    _make(fresh_dir / "a.jpg", 1)
    _make(tmp_path / "old.jpg", 8)
    _make(tmp_path / "fresh.jpg", 1)
    _make(tmp_path / "note.txt", 30)
    assert sf.remove_old(str(tmp_path), now) == []
    assert sorted(os.listdir(tmp_path)) == ["fresh.jpg", "fresh_dir", "note.txt"]


def test_remove_old_reports_a_subfolder_it_cannot_remove(tmp_path, monkeypatch):
    now = datetime.now()
    t = time.time() - 8 * 86400
    for name in ("a_dir", "b_dir"):
        d = tmp_path / name
        d.mkdir()
        os.utime(d, (t, t))
    _make(tmp_path / "old.jpg", 8)
    real = shutil.rmtree

    def flaky(path, *args, **kwargs):
        if os.path.basename(path) == "a_dir":
            raise PermissionError("잠김")
        return real(path, *args, **kwargs)

    monkeypatch.setattr(sf.shutil, "rmtree", flaky)
    out = sf.remove_old(str(tmp_path), now)
    assert len(out) == 1 and out[0].endswith("a_dir: PermissionError: 잠김")
    assert sorted(os.listdir(tmp_path)) == ["a_dir"]  # 다른 것은 계속 지움


def test_is_own_drag():
    assert sf.is_own_drag(["image/png", sf.OWN_DRAG_FORMAT])
    assert not sf.is_own_drag(["text/uri-list", "image/png"])


def test_own_drag_in_progress_makes_every_drag_own_until_it_ends():
    """표지를 실을 수 없는 끌기(Windows 셸 끌기)를 이 앱이 하는 동안은 형식 목록과 상관없이 참 — 끝나면(예외로 끝나도) 다시 표지만 봄."""
    assert not sf.is_own_drag([])
    with sf.own_drag_in_progress():
        assert sf.is_own_drag([]) and sf.is_own_drag(["text/uri-list"])
        with sf.own_drag_in_progress():          # 겹쳐도 안쪽이 끝날 때 바깥 것을 끄지 않음
            assert sf.is_own_drag([])
        assert sf.is_own_drag([])
    assert not sf.is_own_drag(["text/uri-list"]) and sf.is_own_drag([sf.OWN_DRAG_FORMAT])
    with pytest.raises(RuntimeError, match="끌다가 실패"):
        with sf.own_drag_in_progress():
            raise RuntimeError("끌다가 실패")
    assert not sf.is_own_drag([])
