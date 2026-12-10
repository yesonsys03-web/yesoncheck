"""이 PC에 깔린 Toon Boom Harmony 찾기와 데이터베이스 씬을 여는 명령 (Qt 없음).

- Mac: `/Applications/Toon Boom Harmony <버전> <판>/Harmony <버전> <판>.app` (dbu는 `<앱>/Contents/tba/macosx/bin/dbu`).
- Windows: `<Program Files>\\Toon Boom Animation\\Toon Boom Harmony <버전> <판>\\win64\\bin\\Harmony<판>.exe` (dbu는 같은 폴더의 dbu.exe).
설치 뿌리(`MAC_INSTALL_ROOT`·`WINDOWS_ROOT_ENVS`)는 부를 때마다 모듈 값을 읽음 — 시험이 바꿔 이 기계의 진짜 하모니를 보지 않게.
뿌리가 없으면 그 뿌리는 0개, 그 밖의 읽기 오류(권한 등)는 그대로 올림. 하모니·dbu는 여기서 실행하지 않음(띄우기는 `open_with.launch`).
"""

import os
import re
import sys
from dataclasses import dataclass

from yesoncheck import open_with

EDITIONS = ("Premium", "Advanced", "Essentials")
MAC_INSTALL_ROOT = "/Applications"
WINDOWS_ROOT_ENVS = ("ProgramFiles", "ProgramFiles(x86)")
WINDOWS_VENDOR_DIR = "Toon Boom Animation"

_EDITION_PATTERN = "|".join(EDITIONS)
_MAC_APP = re.compile(rf"^Harmony (\d+(?:\.\d+)*) ({_EDITION_PATTERN})\.app$")
_WINDOWS_FOLDER = re.compile(rf"^Toon Boom Harmony (\d+(?:\.\d+)*) ({_EDITION_PATTERN})$")
_MAC_FOLDER_PREFIX = "Toon Boom Harmony "


@dataclass(frozen=True)
class HarmonyApp:
    label: str
    version: tuple
    edition: str
    path: str  # Mac .app 폴더, Windows Harmony<판>.exe
    dbu: str


def install_roots(platform) -> list:
    if platform == "darwin":
        return [MAC_INSTALL_ROOT]
    roots = []
    for name in WINDOWS_ROOT_ENVS:
        value = os.environ.get(name)
        if value:
            root = os.path.join(value, WINDOWS_VENDOR_DIR)
            if root not in roots:
                roots.append(root)
    return roots


def search_places(platform) -> list:
    """툴팁에 보일 찾아본 곳."""
    if platform == "darwin":
        return [os.path.join(MAC_INSTALL_ROOT, f"{_MAC_FOLDER_PREFIX}*", f"Harmony * {edition}.app") for edition in EDITIONS]
    return [os.path.join(root, "Toon Boom Harmony * " + edition, "win64", "bin", f"Harmony{edition}.exe")
            for root in install_roots(platform) for edition in EDITIONS]


def _listdir_or_empty(path) -> list:
    try:
        return sorted(os.listdir(path))
    except FileNotFoundError:
        return []


def _version(text) -> tuple:
    return tuple(int(part) for part in text.split("."))


def _mac_apps(root):
    for folder in _listdir_or_empty(root):
        folder_path = os.path.join(root, folder)
        if not folder.startswith(_MAC_FOLDER_PREFIX) or not os.path.isdir(folder_path):
            continue
        for name in sorted(os.listdir(folder_path)):
            match = _MAC_APP.match(name)
            path = os.path.join(folder_path, name)
            if match and os.path.isdir(path):
                yield HarmonyApp(f"Harmony {match.group(1)} {match.group(2)}", _version(match.group(1)), match.group(2), path,
                                 os.path.join(path, "Contents", "tba", "macosx", "bin", "dbu"))


def _windows_apps(root):
    for folder in _listdir_or_empty(root):
        match = _WINDOWS_FOLDER.match(folder)
        if not match:
            continue
        bin_dir = os.path.join(root, folder, "win64", "bin")
        exe = os.path.join(bin_dir, f"Harmony{match.group(2)}.exe")
        if os.path.isfile(exe):
            yield HarmonyApp(f"Harmony {match.group(1)} {match.group(2)}", _version(match.group(1)), match.group(2), exe,
                             os.path.join(bin_dir, "dbu.exe"))


def find_harmony_apps(platform=None, roots=None) -> list:
    """깔린 하모니 — 버전 오름차순(같으면 판 차례), 같은 label은 처음 것 하나. Mac·Windows가 아니면 []."""
    platform = platform or sys.platform
    if platform not in ("darwin", "win32"):
        return []
    scan = _mac_apps if platform == "darwin" else _windows_apps
    found = {}
    for root in (install_roots(platform) if roots is None else roots):
        for app in scan(root):
            found.setdefault(app.label, app)
    return sorted(found.values(), key=lambda app: (app.version, EDITIONS.index(app.edition)))


def app_missing(app, platform) -> bool:
    return not (os.path.isdir(app.path) if platform == "darwin" else os.path.isfile(app.path))


def scene_command(app, env, job, scene, platform, version=None) -> list:
    """version(씬 버전 번호)을 주면 인자 끝에 `-version <번호>` — 번호(정수)만: 하모니는 이름을 주면 말없이 현재 버전을 엶(2026-12-10 실측)."""
    args = ["-env", env, "-job", job, "-scene", scene]
    if version is not None:
        if isinstance(version, bool) or not isinstance(version, int):
            raise TypeError(f"하모니 씬 버전은 번호(정수)로만 넘깁니다 — 이름을 주면 하모니가 현재 버전을 엽니다: {version!r}")
        args += ["-version", str(version)]
    if platform == "darwin":
        return [open_with.MAC_OPEN, "-n", "-a", app.path, "--args", *args]
    return [app.path, *args]


def launch_scene(app, env, job, scene, platform=None, popen=None, dll_directory=None, version=None) -> None:
    platform = platform or sys.platform
    kwargs = {} if popen is None else {"popen": popen}
    open_with.launch(scene_command(app, env, job, scene, platform, version), platform, dll_directory=dll_directory, **kwargs)
