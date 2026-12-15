"""Mac 화면 기록 권한 모듈 — 가짜 ctypes.CDLL로 묶는 규칙만 봄. 진짜 CGRequest/CGPreflight는 어떤 시험에서도 부르지 않음(시스템 물음이 뜰 수 있음)."""
import ctypes
import sys
from types import SimpleNamespace

import pytest

from yesoncheck import mac_screen_access

# conftest의 autouse가 시험 안에서 _functions를 바꾸므로, 모듈을 불러온 때(수집 시점 — 픽스처 전)의 원래 함수를 잡아 둠
REAL_FUNCTIONS = mac_screen_access._functions


class FakeSys:
    """모듈이 읽는 sys 대역 — stderr는 읽을 때의 진짜 sys.stderr(capsys가 바꾼 것)."""

    def __init__(self, platform):
        self.platform = platform

    @property
    def stderr(self):
        return sys.stderr


class FakeFunction:
    def __init__(self, answer):
        self.answer = answer
        self.restype = None
        self.argtypes = None
        self.calls = 0

    def __call__(self):
        self.calls += 1
        return self.answer


@pytest.fixture
def fake_cdll(monkeypatch):
    """가짜 ctypes.CDLL + 가짜 sys(platform·stderr) — 원래 _functions를 되돌려 놓고 묶은 상태를 비움."""
    monkeypatch.setattr(mac_screen_access, "_functions", REAL_FUNCTIONS)
    mac_screen_access.reset_for_tests()
    rig = SimpleNamespace(opened=[], error=None, symbol=True, platform="darwin",
                          preflight=FakeFunction(True), request=FakeFunction(True))

    def cdll(path):
        rig.opened.append(path)
        if rig.error is not None:
            raise rig.error
        library = SimpleNamespace(CGRequestScreenCaptureAccess=rig.request)
        if rig.symbol:
            library.CGPreflightScreenCaptureAccess = rig.preflight
        return library

    fake_ctypes = SimpleNamespace(CDLL=cdll, c_bool=ctypes.c_bool)
    monkeypatch.setattr(mac_screen_access, "ctypes", fake_ctypes)
    monkeypatch.setattr(mac_screen_access, "sys", FakeSys("darwin"))
    rig.set_platform = lambda name: monkeypatch.setattr(
        mac_screen_access, "sys", FakeSys(name))
    yield rig
    mac_screen_access.reset_for_tests()


def test_real_functions_capture_is_the_original():
    """수집 시점에 잡은 것이 conftest 대역이 아니라 모듈의 원래 함수 — import 순서가 바뀌어도 시험이 대역을 시험하지 않게."""
    assert REAL_FUNCTIONS.__module__ == "yesoncheck.mac_screen_access"
    assert REAL_FUNCTIONS.__name__ == "_functions"


@pytest.mark.parametrize("value", [True, False])
def test_preflight_and_request_on_mac(fake_cdll, value):
    fake_cdll.preflight.answer = value
    fake_cdll.request.answer = value
    assert mac_screen_access.preflight() is value
    assert mac_screen_access.request() is value
    assert mac_screen_access.preflight() is value
    assert fake_cdll.opened == [mac_screen_access.COREGRAPHICS] == [
        "/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics"]
    for function in (fake_cdll.preflight, fake_cdll.request):
        assert (function.restype, function.argtypes) == (ctypes.c_bool, [])
    assert (fake_cdll.preflight.calls, fake_cdll.request.calls) == (2, 1)


def test_not_mac_opens_nothing_and_is_none(fake_cdll, capsys):
    fake_cdll.set_platform("win32")
    assert mac_screen_access.preflight() is None
    assert mac_screen_access.request() is None
    assert fake_cdll.opened == []
    assert (fake_cdll.preflight.calls, fake_cdll.request.calls) == (0, 0)
    assert capsys.readouterr().err == ""


@pytest.mark.parametrize("case", ["no_framework", "no_symbol"])
def test_unavailable_is_none_and_says_why_once(fake_cdll, capsys, case):
    if case == "no_framework":
        fake_cdll.error = OSError("dlopen(CoreGraphics): image not found")
    else:
        fake_cdll.symbol = False
    assert mac_screen_access.preflight() is None
    assert mac_screen_access.request() is None
    assert fake_cdll.opened == [mac_screen_access.COREGRAPHICS]
    captured = capsys.readouterr()
    assert captured.out == ""
    [line] = captured.err.splitlines()
    assert line.startswith("[스크린샷] 화면 기록 권한을 확인할 수 없음 — ")
    assert ("OSError" if case == "no_framework" else "AttributeError") in line


def test_unexpected_error_is_not_swallowed(fake_cdll):
    fake_cdll.error = RuntimeError("예상 못 한 오류")
    with pytest.raises(RuntimeError, match="예상 못 한 오류"):
        mac_screen_access.preflight()


@pytest.mark.skipif(sys.platform != "darwin", reason="CoreGraphics는 macOS에만")
def test_real_framework_binds_without_calling(monkeypatch):
    """진짜 프레임워크를 묶기만 함 — 어느 쪽도 부르지 않음(request는 시스템 물음을 띄울 수 있음)."""
    monkeypatch.setattr(mac_screen_access, "_functions", REAL_FUNCTIONS)
    mac_screen_access.reset_for_tests()
    try:
        pair = mac_screen_access._functions()
        assert pair is not None
        for function in pair:
            assert (function.restype, function.argtypes) == (ctypes.c_bool, [])
    finally:
        mac_screen_access.reset_for_tests()


def test_conftest_forbids_real_request():
    assert mac_screen_access.preflight() is True
    with pytest.raises(AssertionError):
        mac_screen_access.request()
