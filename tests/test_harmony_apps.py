"""하모니 찾기·열기 명령 (harmony_apps — Qt 없음). tmp_path의 가짜 설치 폴더만 읽고, 진짜 하모니·dbu는 부르지 않음."""

import os

import pytest

from yesoncheck import harmony_apps, open_with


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
