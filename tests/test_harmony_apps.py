"""하모니 찾기·열기 명령 (harmony_apps — Qt 없음). tmp_path의 가짜 설치 폴더만 읽고, 진짜 하모니·dbu는 부르지 않음."""

import json
import os

import pytest

from yesoncheck import harmony_apps, open_with
from yesoncheck.user_files import UserFileError


def mac_app(root, folder, app):
    path = root / folder / app
    path.mkdir(parents=True)
    return path


def test_mac_finds_harmony_versions_in_version_order(tmp_path):
    mac_app(tmp_path, "Toon Boom Harmony 27.1 Premium", "Harmony 27.1 Premium.app")
    p24 = mac_app(tmp_path, "Toon Boom Harmony 24 Premium", "Harmony 24 Premium.app")
    mac_app(tmp_path, "Toon Boom Harmony 27 Premium", "Harmony 27 Premium.app")
    mac_app(tmp_path, "Toon Boom Harmony 24 Premium", "Harmony 24 Premium Control Center.app")
    mac_app(tmp_path, "Toon Boom Harmony 24 Premium", "Play.app")
    mac_app(tmp_path, "Toon Boom Storyboard Pro 22", "Storyboard Pro 22.app")
    (tmp_path / "Toon Boom Harmony 25 Premium").mkdir()
    (tmp_path / "Toon Boom Harmony 25 Premium" / "Harmony 25 Premium.app").write_bytes(b"")  # 폴더 아님
    apps = harmony_apps.find_harmony_apps("darwin", roots=[str(tmp_path)])
    assert [a.label for a in apps] == ["Harmony 24 Premium", "Harmony 27 Premium", "Harmony 27.1 Premium"]
    assert apps[0].path == str(p24)
    assert apps[0].dbu == os.path.join(str(p24), "Contents", "tba", "macosx", "bin", "dbu")
    assert apps[2].version == (27, 1) and apps[2].edition == "Premium"


def test_edition_order_for_same_version_and_first_label_wins(tmp_path):
    root_a, root_b = tmp_path / "a", tmp_path / "b"
    root_a.mkdir()
    root_b.mkdir()
    mac_app(root_a, "Toon Boom Harmony 22 Essentials", "Harmony 22 Essentials.app")
    first = mac_app(root_a, "Toon Boom Harmony 22 Premium", "Harmony 22 Premium.app")
    mac_app(root_b, "Toon Boom Harmony 22 Premium", "Harmony 22 Premium.app")
    apps = harmony_apps.find_harmony_apps("darwin", roots=[str(root_a), str(root_b)])
    assert [a.label for a in apps] == ["Harmony 22 Premium", "Harmony 22 Essentials"]
    assert apps[0].path == str(first)


def make_windows_harmony(root, version, edition, with_exe=True):
    bin_dir = root / f"Toon Boom Harmony {version} {edition}" / "win64" / "bin"
    bin_dir.mkdir(parents=True)
    if with_exe:
        (bin_dir / f"Harmony{edition}.exe").write_bytes(b"MZ")
    return bin_dir


def test_windows_finds_harmony_in_both_program_files(tmp_path):
    root64, root32 = tmp_path / "pf", tmp_path / "pf86"
    root64.mkdir()
    root32.mkdir()
    bin24 = make_windows_harmony(root32, "24", "Premium")
    make_windows_harmony(root64, "22", "Advanced")
    make_windows_harmony(root64, "27", "Premium", with_exe=False)
    apps = harmony_apps.find_harmony_apps("win32", roots=[str(root64), str(root32)])
    assert [a.label for a in apps] == ["Harmony 22 Advanced", "Harmony 24 Premium"]
    assert apps[1].path == os.path.join(str(bin24), "HarmonyPremium.exe")
    assert apps[1].dbu == os.path.join(str(bin24), "dbu.exe")


def test_missing_root_is_empty_but_unreadable_root_raises(tmp_path, monkeypatch):
    assert harmony_apps.find_harmony_apps("darwin", roots=[str(tmp_path / "nope")]) == []
    assert harmony_apps.find_harmony_apps("win32", roots=[str(tmp_path / "nope")]) == []

    def denied(path):
        raise PermissionError(13, "denied", path)

    monkeypatch.setattr(os, "listdir", denied)
    with pytest.raises(PermissionError):
        harmony_apps.find_harmony_apps("darwin", roots=[str(tmp_path)])


def test_install_roots_read_module_values_and_env(monkeypatch, tmp_path):
    monkeypatch.setattr(harmony_apps, "MAC_INSTALL_ROOT", str(tmp_path / "apps"))
    assert harmony_apps.install_roots("darwin") == [str(tmp_path / "apps")]
    monkeypatch.setattr(harmony_apps, "WINDOWS_ROOT_ENVS", ("YC_T_PF", "YC_T_PF86", "YC_T_EMPTY", "YC_T_NONE", "YC_T_PF_AGAIN"))
    monkeypatch.setenv("YC_T_PF", str(tmp_path / "pf"))
    monkeypatch.setenv("YC_T_PF86", str(tmp_path / "pf86"))
    monkeypatch.setenv("YC_T_EMPTY", "")
    monkeypatch.delenv("YC_T_NONE", raising=False)
    monkeypatch.setenv("YC_T_PF_AGAIN", str(tmp_path / "pf"))
    assert harmony_apps.install_roots("win32") == [
        os.path.join(str(tmp_path / "pf"), "Toon Boom Animation"),
        os.path.join(str(tmp_path / "pf86"), "Toon Boom Animation")]
    # find_harmony_apps도 roots를 안 주면 모듈 값을 따름
    monkeypatch.setattr(harmony_apps, "MAC_INSTALL_ROOT", str(tmp_path / "none"))
    assert harmony_apps.find_harmony_apps("darwin") == []


def test_search_places_name_the_patterns():
    assert any("Harmony *" in place and place.endswith(".app") for place in harmony_apps.search_places("darwin"))
    assert all(place.endswith(".exe") for place in harmony_apps.search_places("win32"))


def test_other_platforms_have_no_harmony():
    assert harmony_apps.find_harmony_apps("linux") == []


def app_of(path):
    return harmony_apps.HarmonyApp("Harmony 24 Premium", (24,), "Premium", path, path + "/dbu")


def test_scene_command_mac_and_windows():
    mac = harmony_apps.scene_command(app_of("/A/H.app"), "ENV_A", "JOB_A", "shot_a_v01", "darwin")
    assert mac == ["/usr/bin/open", "-n", "-a", "/A/H.app", "--args", "-env", "ENV_A", "-job", "JOB_A", "-scene", "shot_a_v01"]
    win = harmony_apps.scene_command(app_of(r"C:\H\HarmonyPremium.exe"), "ENV_A", "JOB_A", "shot_a_v01", "win32")
    assert win == [r"C:\H\HarmonyPremium.exe", "-env", "ENV_A", "-job", "JOB_A", "-scene", "shot_a_v01"]
    for command in (mac, win):
        assert "-readonly" not in command and "-version" not in command


def test_launch_scene_goes_through_open_with_launch(monkeypatch):
    seen = []
    monkeypatch.setattr(open_with, "launch", lambda *args, **kwargs: seen.append((args, kwargs)))
    app = app_of("/A/H.app")
    marker = object()
    harmony_apps.launch_scene(app, "E", "J", "S", platform="darwin", popen=marker, dll_directory=None)
    assert len(seen) == 1
    args, kwargs = seen[0]
    assert args[0] == harmony_apps.scene_command(app, "E", "J", "S", "darwin")
    assert marker in args or marker in kwargs.values()


def test_launch_scene_asks_for_no_console(monkeypatch):
    seen = []
    monkeypatch.setattr(open_with, "launch", lambda *args, **kwargs: seen.append(kwargs))
    harmony_apps.launch_scene(app_of(r"C:\H\HarmonyPremium.exe"), "E", "J", "S", platform="win32")
    assert seen[0]["no_console"] is True


def test_app_missing(tmp_path):
    folder = tmp_path / "H.app"
    folder.mkdir()
    exe = tmp_path / "H.exe"
    exe.write_bytes(b"MZ")
    assert harmony_apps.app_missing(app_of(str(folder)), "darwin") is False
    assert harmony_apps.app_missing(app_of(str(exe)), "win32") is False
    folder.rmdir()
    exe.unlink()
    assert harmony_apps.app_missing(app_of(str(folder)), "darwin") is True
    assert harmony_apps.app_missing(app_of(str(exe)), "win32") is True


def test_scene_command_with_a_version_number_goes_last():
    """버전을 고르면 `-version <번호>`를 인자 끝에 (Mac은 `--args` 뒤 인자들 끝) — 하모니는 이름을 주면 말없이 현재 버전을 열어 번호만."""
    mac = harmony_apps.scene_command(app_of("/A/H.app"), "ENV_A", "JOB_A", "010", "darwin", version=16)
    assert mac == ["/usr/bin/open", "-n", "-a", "/A/H.app", "--args", "-env", "ENV_A", "-job", "JOB_A", "-scene", "010",
                   "-version", "16"]
    win = harmony_apps.scene_command(app_of(r"C:\H\HarmonyPremium.exe"), "ENV_A", "JOB_A", "010", "win32", version=16)
    assert win == [r"C:\H\HarmonyPremium.exe", "-env", "ENV_A", "-job", "JOB_A", "-scene", "010", "-version", "16"]


@pytest.mark.parametrize("bad", ["16", "take_b", 16.0, True])
def test_scene_command_version_must_be_an_int(bad):
    with pytest.raises(TypeError, match="번호"):
        harmony_apps.scene_command(app_of("/A/H.app"), "E", "J", "S", "darwin", version=bad)


def test_launch_scene_passes_the_version(monkeypatch):
    seen = []
    monkeypatch.setattr(open_with, "launch", lambda *args, **kwargs: seen.append((args, kwargs)))
    app = app_of("/A/H.app")
    harmony_apps.launch_scene(app, "E", "J", "S", platform="darwin", version=9)
    assert len(seen) == 1 and seen[0][0][0] == harmony_apps.scene_command(app, "E", "J", "S", "darwin", version=9)


# ---------------------------------------------------------------- 단축키 H(ㅗ)가 쓸 하모니 (사용자 요청 2026-12-10 — 마지막으로 고른 하모니)


def labeled(label, version):
    return harmony_apps.HarmonyApp(label, version, "Premium", f"/A/{label}.app", f"/A/{label}.app/dbu")


APPS = [labeled("Harmony 22 Premium", (22,)), labeled("Harmony 24 Premium", (24,)), labeled("Harmony 27 Premium", (27,))]


@pytest.mark.parametrize("remembered, expected", [(None, "Harmony 27 Premium"), ("Harmony 24 Premium", "Harmony 24 Premium"),
                                                  ("Harmony 22 Premium", "Harmony 22 Premium"),
                                                  ("Harmony 21 Premium", "Harmony 27 Premium")])
def test_key_app_is_the_remembered_harmony_if_it_is_here_else_the_highest(remembered, expected):
    """기억한 label의 하모니가 지금 있으면 그것, 기억이 없거나 그 하모니가 없어졌으면 가장 높은 버전(find_harmony_apps의 마지막)."""
    assert harmony_apps.key_app(APPS, remembered).label == expected


@pytest.mark.parametrize("platform", ["darwin", "win32"])
def test_last_app_is_kept_in_this_pcs_prefs_next_to_other_keys(platform, tmp_path, monkeypatch):
    """이 PC의 prefs.json(open_with와 같은 파일 — Mac ~/Library/…, Windows %LOCALAPPDATA%)의 harmony_last_app에 label — 다른 키는 그대로."""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localappdata"))
    path = open_with.prefs_path(platform)
    assert harmony_apps.read_last_app(platform) is None  # 파일 없음
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({open_with.PREF_KEY: ["/A/DJV.app"]}, fh)
    assert harmony_apps.read_last_app(platform) is None  # 키 없음
    harmony_apps.save_last_app(APPS[1], platform)
    assert harmony_apps.read_last_app(platform) == "Harmony 24 Premium"
    with open(path, encoding="utf-8") as fh:
        assert json.load(fh) == {open_with.PREF_KEY: ["/A/DJV.app"], harmony_apps.LAST_APP_PREF: "Harmony 24 Premium"}
    harmony_apps.save_last_app(APPS[2], platform)
    assert harmony_apps.read_last_app(platform) == "Harmony 27 Premium"


@pytest.mark.parametrize("value", [27, None, ["Harmony 24 Premium"], {"label": "Harmony 24 Premium"}])
def test_last_app_that_is_not_text_is_an_error_not_a_guess(value):
    """깨진 값(글자가 아님 — null도)은 ValueError — 없는 셈 치지 않음(부른 쪽이 트레이스백을 남기고 가장 높은 버전으로)."""
    path = open_with.prefs_path("darwin")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({harmony_apps.LAST_APP_PREF: value}, fh)
    with pytest.raises(ValueError, match=harmony_apps.LAST_APP_PREF):
        harmony_apps.read_last_app("darwin")


def test_broken_prefs_file_is_an_error_and_is_not_overwritten():
    path = open_with.prefs_path("darwin")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("{not json")
    with pytest.raises(UserFileError):
        harmony_apps.read_last_app("darwin")
    with pytest.raises(UserFileError):
        harmony_apps.save_last_app(APPS[1], "darwin")
    with open(path, encoding="utf-8") as fh:
        assert fh.read() == "{not json"
