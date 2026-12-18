"""Windows 앞 창 판단 모듈 (windows_foreground — ctypes, Qt 없음).

- 어느 OS에서나: 가짜 user32(부른 차례를 적고 정해 둔 값을 돌려줌)로 판단 규칙 — 앞 창 없음·이 프로세스의 창·다른 프로세스의 창·두 호출 사이에
  사라진 창·pid 기본값. 가짜 ctypes.WinDLL로 user32를 한 번만 묶는지와 잰 형(restype·argtypes) 그대로인지, 열지 못하면 예외 그대로인지.
  새 프로세스에서 Qt 없이·user32를 열지 않고 import되는지.
- Windows에서만(CI): 진짜 user32가 예외 없이 bool을 답하는지 하나.
"""

import ctypes
import os
import pathlib
import subprocess
import sys
from ctypes import wintypes

import pytest

from yesoncheck import windows_foreground

ROOT = str(pathlib.Path(__file__).resolve().parent.parent)
HWND, THREAD, PID = 0x1234, 77, 4321
ASKED_WINDOW, ASKED_OWNER = ("GetForegroundWindow",), ("GetWindowThreadProcessId", HWND)


class FakeFunction:
    """ctypes 함수 대역 — 부르는 것은 그대로 넘기고, 진짜 ctypes 함수처럼 restype·argtypes를 받아 둠(묶기 시험이 봄 — 받기 전에는 없음)."""

    def __init__(self, body):
        self._body = body

    def __call__(self, *args):
        return self._body(*args)


class FakeUser32:
    """user32 대역 — 부른 차례를 적고 정해 둔 값을 돌려줌. hwnd: GetForegroundWindow의 답(진짜 ctypes는 NULL 포인터를 None으로 줌),
    owner: 그 창을 만든 프로세스의 pid, thread: GetWindowThreadProcessId의 답(그 창의 스레드 id) — 0이면 실패이고 pid 자리에 아무것도
    쓰지 않음(stale을 주면 실패해도 그 값을 pid 자리에 씀 — 실패한 호출이 남긴 값을 믿지 않는지 보려고)."""

    def __init__(self, hwnd=HWND, owner=PID, thread=THREAD, stale=None):
        self.hwnd, self.owner, self.thread, self.stale = hwnd, owner, thread, stale
        self.calls = []
        self.GetForegroundWindow = FakeFunction(self._foreground_window)
        self.GetWindowThreadProcessId = FakeFunction(self._thread_and_owner)

    def _foreground_window(self):
        self.calls.append(ASKED_WINDOW)
        return self.hwnd

    def _thread_and_owner(self, hwnd, out):
        self.calls.append(("GetWindowThreadProcessId", hwnd))
        if self.thread:
            out._obj.value = self.owner          # byref(DWORD)의 원래 객체
        elif self.stale is not None:
            out._obj.value = self.stale
        return self.thread


@pytest.mark.parametrize("null", [0, None])     # 진짜 ctypes(c_void_p 반환)는 NULL을 None으로 줌 — 0이어도 같은 판단
def test_no_foreground_window_is_not_ours(null):
    fake = FakeUser32(hwnd=null)
    assert windows_foreground.foreground_is_ours(fake, pid=PID) is False
    assert fake.calls == [ASKED_WINDOW]         # 창이 없으면 주인을 묻지 않음


def test_foreground_window_of_this_process_is_ours():
    fake = FakeUser32(owner=PID)
    assert windows_foreground.foreground_is_ours(fake, pid=PID) is True
    assert fake.calls == [ASKED_WINDOW, ASKED_OWNER]


def test_foreground_window_of_another_process_is_not_ours():
    fake = FakeUser32(owner=PID + 1)
    assert windows_foreground.foreground_is_ours(fake, pid=PID) is False
    assert fake.calls == [ASKED_WINDOW, ASKED_OWNER]


@pytest.mark.parametrize("pid, stale", [(0, None), (PID, PID)], ids=["slot-left-0", "slot-holds-the-pid"])
def test_window_gone_between_the_two_calls_is_not_ours(pid, stale):
    """GetWindowThreadProcessId가 0(실패 — 두 호출 사이에 그 창이 사라짐): 앞 창이 없는 것과 같은 판단 — 실패한 호출의 pid 자리는 보지 않음.
    쓰이지 않아 0으로 남은 자리를 넘긴 pid 0과 견줘도, 그 자리에 넘긴 pid와 같은 값이 남아 있어도 참이 되면 안 됨."""
    fake = FakeUser32(owner=PID, thread=0, stale=stale)
    assert windows_foreground.foreground_is_ours(fake, pid=pid) is False
    assert fake.calls == [ASKED_WINDOW, ASKED_OWNER]


def test_default_pid_is_this_process():
    assert windows_foreground.foreground_is_ours(FakeUser32(owner=os.getpid())) is True
    assert windows_foreground.foreground_is_ours(FakeUser32(owner=os.getpid() + 1)) is False


def test_user32_is_bound_once_with_the_measured_signatures(monkeypatch):
    fake, loads = FakeUser32(owner=PID), []
    monkeypatch.setattr(windows_foreground, "_user32_dll", None)     # 묶어 둔 것 없이 시작 — 끝나면 monkeypatch가 앞 값으로(가짜가 남지 않음)
    monkeypatch.setattr(ctypes, "WinDLL", lambda *args, **kwargs: loads.append((args, kwargs)) or fake, raising=False)   # Windows 밖에는 없는 이름
    assert windows_foreground.foreground_is_ours(pid=PID) is True
    assert windows_foreground.foreground_is_ours(pid=PID + 1) is False
    assert loads == [(("user32",), {"use_last_error": True})]        # 두 번 불러도 한 번만 엶
    assert fake.calls == [ASKED_WINDOW, ASKED_OWNER] * 2             # 두 번 모두 그 하나에 물음
    assert fake.GetForegroundWindow.restype is ctypes.c_void_p and fake.GetForegroundWindow.argtypes == ()
    assert fake.GetWindowThreadProcessId.restype is wintypes.DWORD
    assert fake.GetWindowThreadProcessId.argtypes == (ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD))


def test_a_user32_that_cannot_be_opened_raises_instead_of_answering_false(monkeypatch):
    """user32를 열지 못하면(Windows가 아닌 곳에서 부름 등) 그 예외 그대로 — '앞 창이 아님'(False)으로 바꾸지 않고, 다음에 불러도 다시 예외
    (열지 못한 것을 묶은 것으로 쥐지 않음)."""
    def refuse(*args, **kwargs):
        raise OSError("user32를 열 수 없음 (시험)")

    monkeypatch.setattr(windows_foreground, "_user32_dll", None)
    monkeypatch.setattr(ctypes, "WinDLL", refuse, raising=False)
    for _ in range(2):
        with pytest.raises(OSError, match="시험"):
            windows_foreground.foreground_is_ours()


def test_module_imports_without_qt():
    """Qt 없이(ctypes만) 어느 OS에서나 import되고 그때 user32를 열지 않음 — 새 프로세스에서 모듈만 불러 sys.modules와 WinDLL 호출을 봄."""
    code = ("import ctypes, sys\n"
            "opened = []\n"
            "ctypes.WinDLL = lambda *args, **kwargs: opened.append(args)\n"
            "import yesoncheck.windows_foreground\n"
            "qt = sorted(m for m in sys.modules if m.split('.')[0] == 'PyQt5')\n"
            "print(qt, opened)\n"
            "sys.exit(1 if qt or opened else 0)\n")
    result = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, f"stdout {result.stdout!r} stderr {result.stderr!r}"


@pytest.mark.skipif(sys.platform != "win32", reason="진짜 Windows user32를 부름")
def test_real_user32_answers_without_raising():
    assert isinstance(windows_foreground.foreground_is_ours(), bool)
