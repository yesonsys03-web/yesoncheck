"""스크린샷 파일 규칙 (screenshot_files — Qt 없음): 이름·폴더·옛 파일 지우기."""

import os
import time
from datetime import datetime, timedelta

import pytest

from yesoncheck import screenshot_files as sf

NOW = datetime(2026, 12, 15, 9, 30, 5)


def test_video_name_uses_stem_and_padded_frame():
    assert sf.file_name("/x/y/EP101_SC001_TK1.mov", 42, NOW) == "EP101_SC001_TK1_f0042.png"
    assert sf.file_name("/x/a.b.mp4", 1, NOW) == "a.b_f0001.png"


def test_long_frame_number_is_not_cut():
    assert sf.file_name("/x/a.mov", 123456, NOW) == "a_f123456.png"


def test_sequence_uses_base():
    assert sf.file_name("/x/shots/BG_010.seq", 7, NOW) == "BG_010_f0007.png"


@pytest.mark.parametrize("video", [None, ""])
def test_no_video_uses_date_name(video):
    assert sf.file_name(video, 5, NOW) == "YesonCheck_20261215_093005.png"


def test_bad_characters_become_underscore():
    assert sf.file_name('/x/a<b>c:"d|e?f*g.mov', 3, NOW) == "a_b_c__d_e_f_g_f0003.png"
    assert sf.file_name("/x/a\x01b.mov", 3, NOW) == "a_b_f0003.png"


def test_stem_is_cut_to_120():
    name = sf.file_name("/x/" + "가" * 200 + ".mov", 3, NOW)
    assert name == "가" * 120 + "_f0003.png"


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


def test_remove_old_boundary_and_png_only(tmp_path):
    now = datetime.now()
    _make(tmp_path / "old.png", 7.5)
    _make(tmp_path / "new.png", 6.5)
    _make(tmp_path / "old.txt", 30)
    assert sf.remove_old(str(tmp_path), now) == []
    assert sorted(os.listdir(tmp_path)) == ["new.png", "old.txt"]


def test_remove_old_missing_folder(tmp_path):
    assert sf.remove_old(str(tmp_path / "none"), datetime.now()) == []


def test_remove_old_reports_failures(tmp_path, monkeypatch):
    _make(tmp_path / "old.png", 30)

    def boom(path):
        raise PermissionError("잠김")

    monkeypatch.setattr(sf.os, "remove", boom)
    out = sf.remove_old(str(tmp_path), datetime.now())
    assert len(out) == 1 and out[0].endswith("old.png: PermissionError: 잠김")
