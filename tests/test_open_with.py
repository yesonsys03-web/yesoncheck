"""다른 앱으로 열기 (open_with — Qt 없음): 명령 만들기, 등록한 앱 목록(prefs.json), 띄우기.

진짜 앱은 띄우지 않음 — popen·kernel32를 가짜로 넣어 무엇을 어떤 환경으로 띄우는지만 봄. 플랫폼은 인자로 넣어 어느 OS에서나 돎.
설정 파일은 conftest가 시험마다 새로 만든 HOME 아래(Mac) — Windows 경로(LOCALAPPDATA)는 시험이 새 폴더로 바꿈.
"""

import json
import os
import subprocess
import sys
import threading
from types import SimpleNamespace

import pytest

from yesoncheck import external_tools, open_with
from yesoncheck.user_files import UserFileError


@pytest.fixture
def local_appdata(tmp_path, monkeypatch):
    folder = tmp_path / "localappdata"
    monkeypatch.setenv("LOCALAPPDATA", str(folder))
    return folder


def make_app(tmp_path, name="DJV"):
    """Mac 앱 번들 자리 (폴더 <name>.app)."""
    app = tmp_path / "Applications" / f"{name}.app"
    app.mkdir(parents=True)
    return str(app)


def make_exe(tmp_path, name="djv"):
    exe = tmp_path / "Program Files" / name / f"{name}.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"MZ")
    return str(exe)


# ---------------------------------------------------------------- 명령


def test_quicktime_command_uses_the_bundle_id():
    assert open_with.quicktime_command(["/a/x.mov", "/a/y.mov"]) == [
        "/usr/bin/open", "-b", "com.apple.QuickTimePlayerX", "/a/x.mov", "/a/y.mov"]


def test_mac_app_command_passes_files_as_arguments_to_a_new_instance():
    """등록한 앱은 파일을 명령 줄 인자로 (사용자 보고 2026-11-06: DJV 3.7.5는 `open -a`의 문서 열기 이벤트를 받지 않아 앱만 켜졌음 —
    인자를 적는 가짜 앱으로 확인: 문서 열기는 인자 0개, --args는 공백·한글 경로 그대로). -n: 이미 떠 있어도 인자가 새 프로세스에 닿게."""
    assert open_with.app_command("/Applications/DJV.app", ["/a/x.mov", "/a b/y.mov"], "darwin") == [
        "/usr/bin/open", "-n", "-a", "/Applications/DJV.app", "--args", "/a/x.mov", "/a b/y.mov"]


def test_windows_app_command_passes_each_path_as_one_argument():
    assert open_with.app_command(r"C:\djv\djv.exe", [r"\\nas\a b\x.mov", r"\\nas\c\y-0001.tga"], "win32") == [
        r"C:\djv\djv.exe", r"\\nas\a b\x.mov", r"\\nas\c\y-0001.tga"]


def test_windows_command_over_the_line_limit_is_refused():
    files = [rf"\\nas\share\{'x' * 200}_{i}.mov" for i in range(200)]
    with pytest.raises(ValueError, match="명령 줄"):
        open_with.app_command(r"C:\djv\djv.exe", files, "win32")


def test_no_files_is_an_error():
    with pytest.raises(ValueError):
        open_with.quicktime_command([])
    with pytest.raises(ValueError):
        open_with.app_command("/Applications/DJV.app", [], "darwin")


def test_other_platforms_are_refused():
    with pytest.raises(RuntimeError, match="linux"):
        open_with.app_command("/usr/bin/djv", ["/a/x.mov"], "linux")


def test_quicktime_only_on_mac():
    assert open_with.quicktime_available("darwin") is True
    assert open_with.quicktime_available("win32") is False


def test_app_label_drops_the_extension():
    assert open_with.app_label("/Applications/DJV.app") == "DJV"
    assert open_with.app_label(r"C:\Program Files\VideoLAN\VLC\vlc.exe") == "vlc"


def test_app_missing(tmp_path):
    app = make_app(tmp_path)
    exe = make_exe(tmp_path)
    assert open_with.app_missing(app, "darwin") is False
    assert open_with.app_missing(app + "x", "darwin") is True
    assert open_with.app_missing(exe, "win32") is False
    assert open_with.app_missing(exe + "x", "win32") is True


# ---------------------------------------------------------------- 등록한 앱 목록


def test_prefs_path_per_platform(local_appdata):
    assert open_with.prefs_path("darwin") == os.path.join(
        os.path.expanduser("~"), "Library", "Application Support", "YesonCheck", "prefs.json")
    assert open_with.prefs_path("win32") == os.path.join(str(local_appdata), "YesonCheck", "prefs.json")


@pytest.mark.parametrize("platform", ["darwin", "win32"])
def test_no_file_means_no_apps(platform, local_appdata):
    assert open_with.registered_apps(platform) == []


@pytest.mark.parametrize("platform", ["darwin", "win32"])
def test_add_and_remove_keep_order_and_other_keys(platform, local_appdata, tmp_path):
    path = open_with.prefs_path(platform)
    os.makedirs(os.path.dirname(path))
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"playback_decoder": "ffmpeg"}, f)
    make = make_app if platform == "darwin" else make_exe
    first, second = make(tmp_path, "DJV"), make(tmp_path, "RV")

    assert open_with.add_app(first, platform) == [first]
    assert open_with.add_app(second, platform) == [first, second]
    assert open_with.add_app(first, platform) == [first, second]  # 이미 있으면 그대로 (자리도)
    assert open_with.registered_apps(platform) == [first, second]
    assert open_with.remove_app(first, platform) == [second]

    with open(path, encoding="utf-8") as f:
        saved = json.load(f)
    assert saved == {"playback_decoder": "ffmpeg", "open_with_apps": [second]}


def test_add_rereads_the_file_so_another_windows_app_is_kept(tmp_path):
    """다른 창(프로세스)이 그사이 더한 앱을 지우지 않음 — 잠금 안에서 다시 읽고 고침."""
    first, second = make_app(tmp_path, "DJV"), make_app(tmp_path, "RV")
    open_with.add_app(first, "darwin")
    path = open_with.prefs_path("darwin")
    with open(path, encoding="utf-8") as f:
        prefs = json.load(f)
    prefs["open_with_apps"].append(second)  # 다른 창이 더함
    with open(path, "w", encoding="utf-8") as f:
        json.dump(prefs, f)
    third = make_app(tmp_path, "mrViewer")
    assert open_with.add_app(third, "darwin") == [first, second, third]


@pytest.mark.parametrize("value", ["/Applications/DJV.app", ["/Applications/DJV.app", 3], {"a": 1}])
def test_bad_list_is_an_error_not_an_empty_list(value, tmp_path):
    path = open_with.prefs_path("darwin")
    os.makedirs(os.path.dirname(path))
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"open_with_apps": value}, f)
    with pytest.raises(UserFileError, match="open_with_apps"):
        open_with.registered_apps("darwin")
    with pytest.raises(UserFileError):
        open_with.add_app(make_app(tmp_path, "RV"), "darwin")
    with open(path, encoding="utf-8") as f:
        assert json.load(f) == {"open_with_apps": value}  # 덮어 지우지 않음


def test_broken_file_is_an_error():
    path = open_with.prefs_path("darwin")
    os.makedirs(os.path.dirname(path))
    with open(path, "w", encoding="utf-8") as f:
        f.write("{ not json")
    with pytest.raises(UserFileError):
        open_with.registered_apps("darwin")


def test_adding_something_that_is_not_an_app_is_refused(tmp_path, local_appdata):
    not_app = tmp_path / "notes"
    not_app.mkdir()
    with pytest.raises(ValueError, match=".app"):
        open_with.add_app(str(not_app), "darwin")
    with pytest.raises(ValueError, match=".exe"):
        open_with.add_app(make_app(tmp_path), "win32")
    assert open_with.registered_apps("darwin") == []


# ---------------------------------------------------------------- 띄우기 — Mac


class FakeProc:
    def __init__(self, returncode=0, output="", hang=False):
        self.returncode = returncode
        self._output = output
        self._hang = hang
        self.killed = False

    def communicate(self, timeout=None):
        if self._hang and not self.killed:
            raise subprocess.TimeoutExpired("open", timeout)
        return self._output, None

    def kill(self):
        self.killed = True


class FakePopen:
    def __init__(self, proc=None):
        self.calls = []
        self.proc = proc or FakeProc()

    def __call__(self, args, **kwargs):
        self.calls.append(SimpleNamespace(args=args, kwargs=kwargs))
        return self.proc


def test_mac_waits_for_open_and_succeeds():
    popen = FakePopen()
    open_with.open_with_quicktime(["/a/x.mov"], platform="darwin", popen=popen)
    assert popen.calls[0].args == ["/usr/bin/open", "-b", "com.apple.QuickTimePlayerX", "/a/x.mov"]
    assert popen.calls[0].kwargs["stdin"] == subprocess.DEVNULL


def test_mac_registered_app_is_launched_once_per_file():
    """DJV 3.7.5는 인자로 파일을 여럿 받아도 마지막 하나만 엶(`djv one.mov two.mov -exit -log` → `Opened ".../two.mov"`, `Files opened: 1`
    — 사용자 보고 2026-11-06: 둘을 골라 열면 하나만) → 등록한 앱은 파일마다 따로 띄움 (QuickTime처럼 고른 것이 다 열림)."""
    popen = FakePopen()
    open_with.open_with_app("/Applications/DJV.app", ["/a/x.mov", "/a/y-0001.tga"], platform="darwin", popen=popen)
    assert [call.args for call in popen.calls] == [
        ["/usr/bin/open", "-n", "-a", "/Applications/DJV.app", "--args", "/a/x.mov"],
        ["/usr/bin/open", "-n", "-a", "/Applications/DJV.app", "--args", "/a/y-0001.tga"]]


def test_windows_registered_app_is_launched_once_per_file(monkeypatch):
    monkeypatch.delattr(sys, "frozen", raising=False)
    popen = FakePopen()
    open_with.open_with_app(r"C:\djv\djv.exe", [r"\\nas\x.mov", r"\\nas\y.mov"], platform="win32", popen=popen)
    assert [call.args for call in popen.calls] == [[r"C:\djv\djv.exe", r"\\nas\x.mov"], [r"C:\djv\djv.exe", r"\\nas\y.mov"]]


def test_failure_after_some_files_says_how_many_opened():
    class FailSecond(FakePopen):
        def __call__(self, args, **kwargs):
            proc = super().__call__(args, **kwargs)
            return FakeProc(returncode=1, output="LSOpenURLsWithRole() failed") if len(self.calls) == 2 else proc

    popen = FailSecond()
    with pytest.raises(RuntimeError) as err:
        open_with.open_with_app("/Applications/DJV.app", ["/a/1.mov", "/a/2.mov", "/a/3.mov"], platform="darwin", popen=popen)
    assert len(popen.calls) == 2  # 실패한 뒤로는 띄우지 않음
    assert "3개 중 1개는 열었고" in str(err.value) and "/a/2.mov" in str(err.value)
    assert "LSOpenURLsWithRole" in str(err.value.__cause__)


def test_mac_open_failure_is_an_error_with_command_and_output():
    popen = FakePopen(FakeProc(returncode=1, output="Unable to find application named 'DJV'\n"))
    with pytest.raises(RuntimeError) as err:
        open_with.open_with_app("/Applications/DJV.app", ["/a/x.mov"], platform="darwin", popen=popen)
    text = str(err.value)
    assert "종료 코드 1" in text and "/Applications/DJV.app" in text and "Unable to find application" in text


def test_mac_open_that_hangs_is_killed_and_reported():
    proc = FakeProc(hang=True)
    with pytest.raises(RuntimeError, match="초 안에"):
        open_with.open_with_app("/Applications/DJV.app", ["/a/x.mov"], platform="darwin", popen=FakePopen(proc))
    assert proc.killed


def test_quicktime_off_mac_is_refused():
    with pytest.raises(RuntimeError, match="QuickTime"):
        open_with.open_with_quicktime(["/a/x.mov"], platform="win32", popen=FakePopen())


# ---------------------------------------------------------------- 띄우기 — Windows


class FakeDllDirectory:
    """open_with._WindowsDllDirectory와 같은 모양 (get·set) — set이 부른 값을 calls에."""

    def __init__(self, current, fail_reset=False, fail_restore=False):
        self.current = current
        self.calls = []
        self.fail_reset = fail_reset
        self.fail_restore = fail_restore

    def get(self):
        return self.current

    def set(self, path):
        self.calls.append(path)
        if (path is None and self.fail_reset) or (path is not None and self.fail_restore):
            raise OSError(f"SetDllDirectoryW({path!r})가 실패했습니다 (오류 5)")
        self.current = path


def frozen(monkeypatch, meipass):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", meipass, raising=False)


def test_windows_source_run_does_not_wait_and_keeps_environment(monkeypatch):
    monkeypatch.delattr(sys, "frozen", raising=False)
    popen = FakePopen()
    dll = FakeDllDirectory(None)
    open_with.open_with_app(r"C:\djv\djv.exe", [r"\\nas\x.mov"], platform="win32", popen=popen, dll_directory=dll)
    call = popen.calls[0]
    assert call.args == [r"C:\djv\djv.exe", r"\\nas\x.mov"]
    assert call.kwargs.get("env") is None
    assert call.kwargs["cwd"] == r"C:\djv"  # 앱 폴더에서 (자기 폴더 기준으로 파일을 찾는 앱)
    assert dll.calls == []  # 소스 실행은 DLL 검색 경로를 바꾸지 않았음


def test_windows_built_app_cleans_what_pyinstaller_changed(monkeypatch):
    """빌드 앱: 다른 Qt 앱이 이 앱의 Qt 플러그인·DLL을 읽지 않게 — PyInstaller 문서 'Launching external programs'."""
    meipass = r"C:\Program Files\YesonCheck\_internal"
    frozen(monkeypatch, meipass)
    monkeypatch.setenv("QT_PLUGIN_PATH", meipass + r"\PyQt5\Qt5\plugins")
    monkeypatch.setenv("QML2_IMPORT_PATH", meipass + r"\PyQt5\Qt5\qml")
    # paddle은 불러올 때 자기 폴더(_MEIPASS 아래)를 PATH 앞에 넣음 — 그 아래 폴더도 뺌 (끝 \\·..도 같은 폴더)
    monkeypatch.setenv("PATH", ";".join([meipass + "\\", meipass + r"\paddle\base", meipass + r"\paddle\base\..\libs",
                                         r"C:\Windows\system32", r"C:\Tools", r"C:\Program Files\YesonCheck_internal_tools"]))
    monkeypatch.setenv("TCL_LIBRARY", meipass + r"\tcl\tcl8.6")  # 런타임 훅이 _MEIPASS 아래를 가리키게 한 다른 변수
    monkeypatch.setenv("YC_SAFE", r"C:\Data;D:\Other")
    popen = FakePopen()
    dll = FakeDllDirectory(meipass)
    open_with.open_with_app(r"C:\djv\djv.exe", [r"\\nas\x.mov"], platform="win32", popen=popen, dll_directory=dll)
    env = popen.calls[0].kwargs["env"]
    assert "QT_PLUGIN_PATH" not in env and "QML2_IMPORT_PATH" not in env and "TCL_LIBRARY" not in env
    assert env["PATH"].split(";") == [r"C:\Windows\system32", r"C:\Tools", r"C:\Program Files\YesonCheck_internal_tools"]
    assert env["YC_SAFE"] == r"C:\Data;D:\Other"
    assert env["PYINSTALLER_RESET_ENVIRONMENT"] == "1"
    assert dll.calls == [None, meipass]  # 띄우는 동안만 풀고 원래 값으로 되돌림
    assert os.environ["QT_PLUGIN_PATH"].endswith("plugins")  # 이 앱의 환경은 그대로


def test_windows_several_files_reset_the_dll_directory_once(monkeypatch):
    meipass = r"C:\Program Files\YesonCheck\_internal"
    frozen(monkeypatch, meipass)
    popen = FakePopen()
    dll = FakeDllDirectory(meipass)
    open_with.open_with_app(r"C:\djv\djv.exe", [r"\\nas\x.mov", r"\\nas\y.mov"], platform="win32", popen=popen,
                            dll_directory=dll)
    assert len(popen.calls) == 2 and dll.calls == [None, meipass]


def test_windows_dll_directory_is_restored_to_what_it_was(monkeypatch):
    """되돌리는 값은 _MEIPASS라고 짐작하지 않고 띄우기 전에 읽은 값."""
    frozen(monkeypatch, r"C:\Program Files\YesonCheck\_internal")
    dll = FakeDllDirectory(r"C:\elsewhere")
    open_with.open_with_app(r"C:\djv\djv.exe", [r"\\nas\x.mov"], platform="win32", popen=FakePopen(), dll_directory=dll)
    assert dll.calls == [None, r"C:\elsewhere"]


def test_windows_dll_directory_is_restored_even_when_launch_fails(monkeypatch):
    meipass = r"C:\Program Files\YesonCheck\_internal"
    frozen(monkeypatch, meipass)
    dll = FakeDllDirectory(meipass)

    def broken_popen(args, **kwargs):
        raise FileNotFoundError(2, "지정된 파일을 찾을 수 없습니다", args[0])

    with pytest.raises(FileNotFoundError):
        open_with.open_with_app(r"C:\djv\djv.exe", [r"\\nas\x.mov"], platform="win32", popen=broken_popen,
                                dll_directory=dll)
    assert dll.calls == [None, meipass]


def test_windows_dll_directory_reset_failure_is_an_error(monkeypatch):
    meipass = r"C:\Program Files\YesonCheck\_internal"
    frozen(monkeypatch, meipass)
    popen = FakePopen()
    with pytest.raises(OSError, match="SetDllDirectoryW"):
        open_with.open_with_app(r"C:\djv\djv.exe", [r"\\nas\x.mov"], platform="win32", popen=popen,
                                dll_directory=FakeDllDirectory(meipass, fail_reset=True))
    assert popen.calls == []  # 정리하지 못한 채 띄우지 않음


def test_windows_restore_failure_after_launch_says_the_app_opened(monkeypatch):
    """띄운 뒤 되돌리기만 실패: 열지 못한 것이 아니라 열었지만 되돌리지 못함 (DllDirectoryRestoreError)."""
    meipass = r"C:\Program Files\YesonCheck\_internal"
    frozen(monkeypatch, meipass)
    popen = FakePopen()
    with pytest.raises(open_with.DllDirectoryRestoreError, match="띄웠지만"):
        open_with.open_with_app(r"C:\djv\djv.exe", [r"\\nas\x.mov"], platform="win32", popen=popen,
                                dll_directory=FakeDllDirectory(meipass, fail_restore=True))
    assert len(popen.calls) == 1


def test_windows_restore_failure_after_failed_launch_keeps_the_launch_error(monkeypatch):
    meipass = r"C:\Program Files\YesonCheck\_internal"
    frozen(monkeypatch, meipass)

    def broken_popen(args, **kwargs):
        raise FileNotFoundError(2, "지정된 파일을 찾을 수 없습니다", args[0])

    with pytest.raises(OSError) as err:
        open_with.open_with_app(r"C:\djv\djv.exe", [r"\\nas\x.mov"], platform="win32", popen=broken_popen,
                                dll_directory=FakeDllDirectory(meipass, fail_restore=True))
    assert not isinstance(err.value, open_with.DllDirectoryRestoreError)
    assert isinstance(err.value.__context__, FileNotFoundError)  # 띄우기 실패가 사슬에 남음


@pytest.mark.skipif(sys.platform != "win32", reason="진짜 kernel32 (Windows CI)")
def test_real_windows_dll_directory_binding_round_trips(tmp_path):
    dll = open_with._WindowsDllDirectory()
    before = dll.get()
    try:
        dll.set(str(tmp_path))
        assert dll.get() == str(tmp_path)
        dll.set(None)
        assert dll.get() is None
    finally:
        dll.set(before)
    assert dll.get() == before


# ---------------------------------------------------------------- 띄우기 하나·출력 받기 (하모니 씬 열기용 공개 함수)


def test_launch_on_mac_waits_for_open():
    args = ["/usr/bin/open", "-n", "-a", "/Applications/X.app", "--args", "-scene", "s"]
    popen = FakePopen()
    open_with.launch(args, platform="darwin", popen=popen)
    assert popen.calls[0].args == args
    failing = FakePopen(FakeProc(returncode=1, output="boom"))
    with pytest.raises(RuntimeError) as err:
        open_with.launch(args, platform="darwin", popen=failing)
    assert "종료 코드 1" in str(err.value) and " ".join(args) in str(err.value)
    hanging = FakePopen(FakeProc(hang=True))
    with pytest.raises(RuntimeError, match="초 안에"):
        open_with.launch(args, platform="darwin", popen=hanging)


def test_launch_on_windows_built_app_cleans_environment_and_restores_dll_directory(monkeypatch):
    meipass = r"C:\Program Files\YesonCheck\_internal"
    frozen(monkeypatch, meipass)
    monkeypatch.setenv("QT_PLUGIN_PATH", meipass + r"\PyQt5\Qt5\plugins")
    monkeypatch.setenv("PATH", ";".join([meipass, r"C:\Windows\system32"]))
    args = [r"C:\Harmony\bin\HarmonyPremium.exe", "-env", "E", "-job", "J", "-scene", "S"]
    popen = FakePopen()
    dll = FakeDllDirectory(meipass)
    open_with.launch(args, platform="win32", popen=popen, dll_directory=dll)
    call = popen.calls[0]
    assert call.args == args
    assert "QT_PLUGIN_PATH" not in call.kwargs["env"]
    assert call.kwargs["env"]["PATH"].split(";") == [r"C:\Windows\system32"]
    assert call.kwargs["env"]["PYINSTALLER_RESET_ENVIRONMENT"] == "1"
    assert call.kwargs["cwd"] == r"C:\Harmony\bin"
    assert dll.calls == [None, meipass]


def test_launch_no_console_passes_create_no_window_on_windows_only_when_asked(monkeypatch):
    monkeypatch.setattr(external_tools, "IS_WINDOWS", True)
    monkeypatch.setattr(subprocess, "CREATE_NO_WINDOW", 0x08000000, raising=False)
    args = [r"C:\Harmony\bin\HarmonyPremium.exe", "-env", "E", "-job", "J", "-scene", "S"]
    popen = FakePopen()
    open_with.launch(args, platform="win32", popen=popen, no_console=True)
    assert popen.calls[0].kwargs["creationflags"] == 0x08000000
    assert popen.calls[0].kwargs["cwd"] == r"C:\Harmony\bin"
    plain = FakePopen()
    open_with.launch(args, platform="win32", popen=plain)
    assert "creationflags" not in plain.calls[0].kwargs
    registered = FakePopen()
    open_with.open_with_app(r"C:\Djv\djv.exe", [r"C:\a.mov"], platform="win32", popen=registered)
    assert "creationflags" not in registered.calls[0].kwargs
    mac = FakePopen()
    open_with.launch(["/usr/bin/open", "-n", "-a", "/A.app"], platform="darwin", popen=mac, no_console=True)
    assert "creationflags" not in mac.calls[0].kwargs


def test_launch_other_platform_is_refused():
    with pytest.raises(RuntimeError, match="linux"):
        open_with.launch(["x"], platform="linux", popen=FakePopen())


class CapturedProc:
    """run_captured가 띄운 자식(dbu)의 대역 — communicate(timeout)이 (stdout, stderr), hang이면 kill되기 전까지 TimeoutExpired.
    log를 주면 기다릴 때마다 ("wait", 그때의 DLL 검색 경로 dll.current)를 거기 적음."""

    def __init__(self, args, returncode=0, stdout="", stderr="", hang=False, dll=None):
        self.args, self.returncode, self.stdout, self.stderr, self.hang, self.dll = args, returncode, stdout, stderr, hang, dll
        self.waits = []  # communicate에 넘긴 timeout들
        self.killed = False

    def communicate(self, timeout=None):
        self.waits.append(timeout)
        if self.dll is not None:
            self.dll.log.append(("wait", self.dll.current))
        if self.hang and not self.killed:
            raise subprocess.TimeoutExpired(self.args, timeout)
        return self.stdout, self.stderr

    def kill(self):
        self.killed = True


def captured_popen(dll=None, **proc):
    """run_captured의 popen 대역 — 부른 인자를 calls에, 띄운 자식(CapturedProc)을 procs에. dll(RecordingDll)을 주면 띄울 때
    ("popen", 그때의 DLL 검색 경로 — 자식이 물려받을 값)를 dll.log에 적음."""
    calls, procs = [], []

    def popen(args, **kwargs):
        calls.append(SimpleNamespace(args=args, kwargs=kwargs))
        if dll is not None:
            dll.log.append(("popen", dll.current))
        procs.append(CapturedProc(args, dll=dll, **proc))
        return procs[-1]

    popen.calls, popen.procs = calls, procs
    return popen


def test_run_captured_returns_output_and_cleans_environment_when_frozen(monkeypatch):
    from yesoncheck import external_tools

    args = [r"C:\Harmony\bin\dbu.exe", "-list"]
    # 소스 실행: 환경을 건드리지 않음
    monkeypatch.delattr(sys, "frozen", raising=False)
    popen = captured_popen(returncode=3, stdout="out", stderr="err")
    done = open_with.run_captured(args, 12.5, platform="darwin", popen=popen)
    assert (done.args, done.returncode, done.stdout, done.stderr) == (args, 3, "out", "err")
    kwargs = popen.calls[0].kwargs
    assert popen.procs[0].waits == [12.5] and "timeout" not in kwargs and kwargs.get("env") is None
    assert kwargs["stdin"] == subprocess.DEVNULL and kwargs["stdout"] == subprocess.PIPE
    assert kwargs["stderr"] == subprocess.PIPE and kwargs["encoding"] == "utf-8" and kwargs["errors"] == "replace"
    assert "creationflags" not in kwargs
    # Windows 빌드 앱: 콘솔 창 없음·앱 폴더 cwd·환경 정리·DLL 경로 되돌리기
    meipass = r"C:\Program Files\YesonCheck\_internal"
    frozen(monkeypatch, meipass)
    monkeypatch.setenv("QT_PLUGIN_PATH", meipass + r"\plugins")
    monkeypatch.setattr(external_tools, "IS_WINDOWS", True)
    monkeypatch.setattr(subprocess, "CREATE_NO_WINDOW", 0x08000000, raising=False)
    popen = captured_popen(stdout="out", stderr="err")
    dll = FakeDllDirectory(meipass)
    done = open_with.run_captured(args, 5, platform="win32", popen=popen, dll_directory=dll)
    assert (done.args, done.returncode, done.stdout, done.stderr) == (args, 0, "out", "err")
    kwargs = popen.calls[0].kwargs
    assert "QT_PLUGIN_PATH" not in kwargs["env"] and kwargs["env"]["PYINSTALLER_RESET_ENVIRONMENT"] == "1"
    assert kwargs["creationflags"] == 0x08000000
    assert kwargs["cwd"] == r"C:\Harmony\bin"
    assert popen.procs[0].waits == [5]
    assert dll.calls == [None, meipass]


def test_run_captured_on_a_mac_built_app_cleans_what_pyinstaller_changed(monkeypatch):
    """Mac 빌드 앱도: dbu(QtCore 6을 링크)에 이 앱 번들의 Qt5 플러그인 경로가 가지 않게 Windows 길과 같은 환경 정리 — 앱 폴더(_MEIPASS)
    아래를 가리키는 변수와 PATH 조각을 빼고 PYINSTALLER_RESET_ENVIRONMENT=1 (Mac 규칙: 구분자 ':'). DLL 검색 경로는 Windows만 (끝 검토 M3)."""
    meipass = "/Applications/YesonCheck.app/Contents/Frameworks"
    frozen(monkeypatch, meipass)
    monkeypatch.setenv("QT_PLUGIN_PATH", meipass + "/PyQt5/Qt5/plugins")
    monkeypatch.setenv("QML2_IMPORT_PATH", meipass + "/PyQt5/Qt5/qml")
    monkeypatch.setenv("TCL_LIBRARY", "/usr/lib:" + meipass + "/tcl")  # ':'로 나눈 어느 조각이든 앱 폴더 아래면 통째로
    monkeypatch.setenv("PATH", ":".join([meipass + "/", meipass + "/paddle/base/../libs", "/usr/bin", "/bin",
                                         "/Applications/YesonCheck.app/Contents/FrameworksX"]))
    monkeypatch.setenv("YC_SAFE", "/data:/other")
    popen = captured_popen(stdout="out")
    dll = FakeDllDirectory(None)
    args = ["/Applications/Harmony.app/Contents/tba/macosx/bin/dbu", "-l"]
    done = open_with.run_captured(args, 5, platform="darwin", popen=popen, dll_directory=dll)
    assert (done.returncode, done.stdout, done.stderr) == (0, "out", "")
    kwargs = popen.calls[0].kwargs
    env = kwargs["env"]
    assert "QT_PLUGIN_PATH" not in env and "QML2_IMPORT_PATH" not in env and "TCL_LIBRARY" not in env
    assert env["PATH"].split(":") == ["/usr/bin", "/bin", "/Applications/YesonCheck.app/Contents/FrameworksX"]
    assert env["YC_SAFE"] == "/data:/other" and env["PYINSTALLER_RESET_ENVIRONMENT"] == "1"
    assert dll.calls == [] and "cwd" not in kwargs and "creationflags" not in kwargs  # Windows만의 것
    assert os.environ["QT_PLUGIN_PATH"].endswith("plugins")  # 이 앱의 환경은 그대로


def test_run_captured_restore_failure_after_success_is_reported(monkeypatch, capsys):
    meipass = r"C:\Program Files\YesonCheck\_internal"
    frozen(monkeypatch, meipass)
    popen = captured_popen()
    with pytest.raises(open_with.DllDirectoryRestoreError):
        open_with.run_captured([r"C:\H\dbu.exe"], 5, platform="win32", popen=popen,
                               dll_directory=FakeDllDirectory(meipass, fail_restore=True))
    assert popen.procs[0].waits == [5]  # 되돌리지 못해도 dbu는 끝까지 기다림 ('실행은 했지만')
    # 실행이 실패했으면 원래 예외 — 되돌리기 실패는 기록에 (띄우지 못함·시간 초과 모두)
    def broken(args, **kwargs):
        raise FileNotFoundError(2, "No such file or directory", args[0])

    for failing, error in ((broken, FileNotFoundError), (captured_popen(hang=True), subprocess.TimeoutExpired)):
        with pytest.raises(error):
            open_with.run_captured([r"C:\H\dbu.exe"], 5, platform="win32", popen=failing,
                                   dll_directory=FakeDllDirectory(meipass, fail_restore=True))
        assert "실행이 실패한 데다 DLL 검색 경로도 되돌리지 못했습니다" in capsys.readouterr().err


def test_run_captured_restores_the_dll_directory_right_after_starting_the_child(monkeypatch):
    """(Windows 빌드 앱) 풀기 → 띄우기 → 되돌리기 → 기다리기: 자식은 띄울 때(CreateProcess) 풀린 경로를 물려받고, dbu가 끝나기를
    기다리는 동안(서버에 닿지 않으면 30초까지)은 이 앱의 DLL 검색 경로가 원래 값 (끝 검토 2 M1 — 전에는 dbu가 끝날 때까지 풀린 채)."""
    meipass = r"C:\Program Files\YesonCheck\_internal"
    frozen(monkeypatch, meipass)
    dll = RecordingDll(meipass)
    popen = captured_popen(dll=dll, stdout="JOB_A,ENV_X\n")
    done = open_with.run_captured([r"C:\Harmony\bin\dbu.exe", "-l"], 30, platform="win32", popen=popen, dll_directory=dll)
    assert dll.log == [("get", meipass), ("set", None), ("popen", None), ("set", meipass), ("wait", meipass)]
    assert done.stdout == "JOB_A,ENV_X\n" and done.returncode == 0


@pytest.mark.parametrize("built", [False, True])
@pytest.mark.parametrize("platform", ["darwin", "win32"])
def test_run_captured_timeout_kills_and_reaps_the_child(monkeypatch, built, platform):
    """시간 초과: 자식을 끝내고(kill) 거둔 뒤(communicate — 남은 출력도) subprocess.run과 같은 TimeoutExpired(명령, 한도) — DLL 검색
    경로는 기다리기 전에 이미 되돌림."""
    meipass = r"C:\Program Files\YesonCheck\_internal"
    if built:
        frozen(monkeypatch, meipass)
    else:
        monkeypatch.delattr(sys, "frozen", raising=False)
    dll = RecordingDll(meipass)
    popen = captured_popen(dll=dll, hang=True, stdout="part", stderr="err")
    args = [r"C:\Harmony\bin\dbu.exe", "-l"]
    with pytest.raises(subprocess.TimeoutExpired) as err:
        open_with.run_captured(args, 7, platform=platform, popen=popen, dll_directory=dll)
    assert err.value.cmd == args and err.value.timeout == 7
    assert (err.value.stdout, err.value.stderr) == ("part", "err")
    proc = popen.procs[0]
    assert proc.killed and proc.waits == [7, None]  # 끝낸 뒤 한 번 더 — 거둠
    assert dll.current == meipass
    if built and platform == "win32":
        assert dll.log == [("get", meipass), ("set", None), ("popen", None), ("set", meipass), ("wait", meipass), ("wait", meipass)]
    else:
        assert [entry for entry in dll.log if entry[0] in ("get", "set")] == []


# ---------------------------------------------------------------- DLL 검색 경로 — 겹친 실행·띄우기 (하모니 씬 버전은 dbu를 뒤 스레드에서 돌림)


class RecordingDll:
    """get·set을 차례로 적는 가짜 DLL 검색 경로 (두 스레드가 함께 부름) — log: [("get", 돌려준 값) | ("set", 값)]."""

    def __init__(self, current):
        self.current = current
        self.log = []
        self._lock = threading.Lock()

    def get(self):
        with self._lock:
            self.log.append(("get", self.current))
            return self.current

    def set(self, path):
        with self._lock:
            self.log.append(("set", path))
            self.current = path


class Gate:
    """자식 하나 띄우기의 대역: 들어오면 entered, go가 열릴 때까지 기다린 뒤 그때의 DLL 검색 경로(자식이 물려받을 값)를 seen에."""

    def __init__(self, dll):
        self.dll, self.entered, self.go, self.seen = dll, threading.Event(), threading.Event(), []

    def wait(self):
        self.entered.set()
        assert self.go.wait(10), "시험이 go를 열지 않았습니다"
        self.seen.append(self.dll.current)


def start_windows_child(kind, gate, dll, errors):
    """kind 'run'이면 run_captured(dbu 같은 출력 받기), 'launch'면 launch(하모니 띄우기)를 뒤 스레드에서 — 자식을 띄우는 자리(popen)가
    gate에서 기다림 (run_captured도 popen으로 띄운 뒤 되돌리고 기다림 — 끝 검토 2 M1)."""
    def popen(args, **kwargs):
        gate.wait()
        return FakeProc()

    def body():
        try:
            if kind == "run":
                open_with.run_captured([r"C:\Harmony\bin\dbu.exe", "-l"], 5, platform="win32", popen=popen, dll_directory=dll)
            else:
                open_with.launch([r"C:\Harmony\bin\HarmonyPremium.exe", "-scene", "S"], platform="win32", popen=popen,
                                 dll_directory=dll)
        except BaseException as exc:  # noqa: BLE001 — 시험이 errors로 봄
            errors.append(exc)

    thread = threading.Thread(target=body, daemon=True)
    thread.start()
    assert gate.entered.wait(10)
    return thread


@pytest.mark.parametrize("first, second", [("run", "run"), ("run", "launch"), ("launch", "run"), ("launch", "launch")])
@pytest.mark.parametrize("first_leaves_first", [True, False])
def test_overlapping_children_keep_the_dll_directory_unset_and_restore_it_once(monkeypatch, first, second, first_leaves_first):
    """dbu(run_captured)·띄우기(launch)가 두 스레드에서 겹쳐도: 처음 들어온 것만 앞 값을 읽고 풀며(두 번째가 None을 '앞 값'으로 삼지
    않음), 두 자식 모두 풀린 경로를 물려받고, 마지막으로 나가는 것만 원래 값으로 되돌림 — 끝 값은 원래 값 (검토 고침 — 잠금 없이는 끝이
    None으로 남거나 늦게 띄운 자식이 이 앱의 DLL 검색 경로를 물려받았음)."""
    meipass = r"C:\Program Files\YesonCheck\_internal"
    frozen(monkeypatch, meipass)
    dll = RecordingDll(meipass)
    errors = []
    gates = [Gate(dll), Gate(dll)]
    threads = [start_windows_child(first, gates[0], dll, errors), start_windows_child(second, gates[1], dll, errors)]
    for index in ((0, 1) if first_leaves_first else (1, 0)):
        gates[index].go.set()
        threads[index].join(10)
        assert not threads[index].is_alive()
    assert errors == []
    assert gates[0].seen == [None] and gates[1].seen == [None]
    assert dll.log == [("get", meipass), ("set", None), ("set", meipass)]
    assert dll.current == meipass


def test_failed_unset_is_not_counted_as_a_user(monkeypatch):
    """풀지 못한 실행(OSError — 띄우지 않음)은 쓰는 중으로 세지 않음: 다음 실행이 다시 읽고 풀고 되돌림."""
    meipass = r"C:\Program Files\YesonCheck\_internal"
    frozen(monkeypatch, meipass)
    with pytest.raises(OSError, match="SetDllDirectoryW"):
        open_with.launch([r"C:\H\HarmonyPremium.exe"], platform="win32", popen=FakePopen(),
                         dll_directory=FakeDllDirectory(meipass, fail_reset=True))
    dll = FakeDllDirectory(meipass)
    open_with.launch([r"C:\H\HarmonyPremium.exe"], platform="win32", popen=FakePopen(), dll_directory=dll)
    assert dll.calls == [None, meipass]


@pytest.mark.parametrize("how", ["launch", "open_with_app"])
def test_environment_cleanup_failure_leaves_the_dll_directory_untouched(monkeypatch, how):
    """빌드 앱의 환경 정리(_clean_env)가 예외를 내면 DLL 검색 경로를 풀지 않고 쓰는 수도 0 그대로 — 풀린 뒤 try 밖에서 실패하면 쓰는 수가
    영구히 남아 그 뒤 모든 실행·띄우기가 되돌리지 않았음 (버전 고침 다시 검토의 Minor). 다음 띄우기는 다시 읽고 풀고 되돌림."""
    meipass = r"C:\Program Files\YesonCheck\_internal"
    frozen(monkeypatch, meipass)
    monkeypatch.setattr(open_with, "_dll_users", open_with._dll_users)  # 고치기 전 실패해도 끝나면 되돌려 다른 시험에 남지 않게
    monkeypatch.setattr(open_with, "_dll_saved", open_with._dll_saved)
    real_clean_env = open_with._clean_env

    def broken(*args, **kwargs):
        raise KeyError("PATH")

    monkeypatch.setattr(open_with, "_clean_env", broken)
    dll = RecordingDll(meipass)
    exe = r"C:\H\HarmonyPremium.exe"
    with pytest.raises(KeyError, match="PATH"):
        if how == "launch":
            open_with.launch([exe, "-scene", "S"], platform="win32", popen=FakePopen(), dll_directory=dll)
        else:
            open_with.open_with_app(exe, [r"\\nas\x.mov"], platform="win32", popen=FakePopen(), dll_directory=dll)
    assert dll.log == [] and open_with._dll_users == 0 and dll.current == meipass

    monkeypatch.setattr(open_with, "_clean_env", real_clean_env)
    again = FakeDllDirectory(meipass)
    open_with.launch([exe], platform="win32", popen=FakePopen(), dll_directory=again)
    assert again.calls == [None, meipass] and again.current == meipass
