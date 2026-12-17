"""(Mac) 창 높이·자식 창 (mac_window_layer — 설계 §7.7) — 가짜 Objective-C 런타임으로 셀렉터·인자·형을 봄.

진짜 NSWindow는 offscreen 시험에 없으므로 진짜 창은 Step 5의 cocoa 프로브(보고서)가 봄. 여기서 진짜로 부르는 것은 공유 런타임
(objc_runtime)의 `send`뿐(Mac에서만 — NSObject 클래스 메시지).
"""

import sys
from ctypes import c_long, c_void_p
from types import SimpleNamespace

import pytest

from yesoncheck import mac_window_layer, objc_runtime


class platform_sys:
    """mac_window_layer의 `sys` 대역 — platform만 바꿈."""

    def __init__(self, platform):
        self.platform = platform

    def __getattr__(self, name):
        return getattr(sys, name)


class FakeRuntime:
    """objc_runtime.ObjCRuntime 대역 — send(restype, argtypes, receiver, selector, *args)를 적고 작은 NSWindow 모형으로 답함.

    view(정수) → window(view + 0x1000), setLevel:은 level을 바꾸고 addChildWindow:ordered:/removeChildWindow:는 parentWindow를 바꿈."""

    def __init__(self):
        self.calls = []
        self.windows = {}          # view → window (없으면 view + 0x1000)
        self.level = {}            # window → level
        self.parent = {}           # child window → parent window
        self.ignore = set()        # 받아도 아무것도 바꾸지 않을 셀렉터 (확인이 거짓을 잡는지)

    def send(self, restype, argtypes, receiver, selector, *args):
        self.calls.append((selector, receiver, args, restype, tuple(argtypes)))
        if selector == b"window":
            return self.windows.get(receiver, receiver + 0x1000)
        if selector == b"level":
            return self.level.get(receiver, 3)
        if selector == b"parentWindow":
            return self.parent.get(receiver)
        if selector in self.ignore:
            return None
        if selector == b"setLevel:":
            self.level[receiver] = args[0]
        elif selector == b"addChildWindow:ordered:":
            self.parent[args[0]] = receiver
        elif selector == b"removeChildWindow:":
            if self.parent.get(args[0]) == receiver:
                del self.parent[args[0]]
        return None

    def selectors(self):
        return [c[0] for c in self.calls]


def widget(view):
    return SimpleNamespace(winId=lambda: view)


@pytest.fixture
def rt(monkeypatch):
    fake = FakeRuntime()
    monkeypatch.setattr(mac_window_layer, "sys", platform_sys("darwin"))
    monkeypatch.setattr(mac_window_layer, "_runtime", lambda: fake)
    return fake


@pytest.mark.parametrize("platform", ["win32", "linux"])
def test_off_mac_every_call_is_a_caller_bug(monkeypatch, platform):
    used = []
    monkeypatch.setattr(mac_window_layer, "sys", platform_sys(platform))
    monkeypatch.setattr(mac_window_layer, "_runtime", lambda: used.append("runtime"))
    for call in (lambda: mac_window_layer.set_normal_level(widget(1)),
                 lambda: mac_window_layer.attach_child(widget(1), widget(2)),
                 lambda: mac_window_layer.detach_child(widget(1), widget(2))):
        with pytest.raises(RuntimeError, match="macOS"):
            call()
    assert used == []       # 런타임(objc 라이브러리)을 불러오지도 않음


def test_constants_are_appkit_values():
    assert mac_window_layer.NS_NORMAL_WINDOW_LEVEL == 0     # NSNormalWindowLevel
    assert mac_window_layer.NS_WINDOW_ABOVE == 1            # NSWindowAbove


def test_set_normal_level_sends_level_zero_to_the_views_window(rt):
    mac_window_layer.set_normal_level(widget(0x5000))
    window = 0x6000
    assert rt.calls == [
        (b"window", 0x5000, (), c_void_p, ()),
        (b"setLevel:", window, (0,), None, (c_long,)),
        (b"level", window, (), c_long, ()),
    ]
    assert rt.level[window] == 0


def test_attach_child_adds_the_child_window_above(rt):
    mac_window_layer.attach_child(widget(0x5000), widget(0x7000))
    parent, child = 0x6000, 0x8000
    assert rt.calls == [
        (b"window", 0x5000, (), c_void_p, ()),
        (b"window", 0x7000, (), c_void_p, ()),
        (b"addChildWindow:ordered:", parent, (child, 1), None, (c_void_p, c_long)),
        (b"parentWindow", child, (), c_void_p, ()),
    ]
    assert rt.parent[child] == parent


def test_detach_child_removes_the_child_window(rt):
    mac_window_layer.attach_child(widget(0x5000), widget(0x7000))
    rt.calls.clear()
    mac_window_layer.detach_child(widget(0x5000), widget(0x7000))
    parent, child = 0x6000, 0x8000
    assert rt.calls == [
        (b"window", 0x5000, (), c_void_p, ()),
        (b"window", 0x7000, (), c_void_p, ()),
        (b"removeChildWindow:", parent, (child,), None, (c_void_p,)),
        (b"parentWindow", child, (), c_void_p, ()),
    ]
    assert child not in rt.parent


def test_detach_of_a_window_that_is_not_a_child_is_fine(rt):
    """숨기면(orderOut) AppKit이 이미 뗐을 수 있음 — 붙어 있지 않은 창을 떼도 오류가 아님."""
    mac_window_layer.detach_child(widget(0x5000), widget(0x7000))
    assert rt.selectors()[-2:] == [b"removeChildWindow:", b"parentWindow"]


def test_a_view_without_a_window_raises_before_sending_anything_else(rt):
    rt.windows[0x5000] = None
    with pytest.raises(RuntimeError, match="NSWindow"):
        mac_window_layer.set_normal_level(widget(0x5000))
    assert rt.selectors() == [b"window"]
    with pytest.raises(RuntimeError, match="NSWindow"):
        mac_window_layer.attach_child(widget(0x7000), widget(0x5000))
    assert b"addChildWindow:ordered:" not in rt.selectors()


def test_a_widget_without_a_native_view_raises(rt):
    with pytest.raises(RuntimeError, match="NSView"):
        mac_window_layer.set_normal_level(widget(0))
    assert rt.calls == []


def test_a_level_that_did_not_take_is_reported(rt):
    """조용한 성공 없음 — setLevel: 뒤 다시 읽은 높이가 0이 아니면 RuntimeError (받은 값과 함께)."""
    rt.ignore.add(b"setLevel:")
    with pytest.raises(RuntimeError, match="높이 3"):
        mac_window_layer.set_normal_level(widget(0x5000))


def test_an_attach_that_did_not_take_is_reported(rt):
    rt.ignore.add(b"addChildWindow:ordered:")
    with pytest.raises(RuntimeError, match="자식 창"):
        mac_window_layer.attach_child(widget(0x5000), widget(0x7000))


def test_a_detach_that_did_not_take_is_reported(rt):
    mac_window_layer.attach_child(widget(0x5000), widget(0x7000))
    rt.ignore.add(b"removeChildWindow:")
    with pytest.raises(RuntimeError, match="자식 창"):
        mac_window_layer.detach_child(widget(0x5000), widget(0x7000))


def test_module_does_not_import_qt():
    """Qt 없는 모듈 — 이 모듈과 공유 런타임이 PyQt5를 import하지 않음 (새 프로세스로 봄)."""
    import subprocess
    code = ("import sys; import yesoncheck.mac_window_layer, yesoncheck.objc_runtime; "
            "print(any(m.startswith('PyQt5') for m in sys.modules))")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout.strip()
    assert out == "False"


@pytest.mark.skipif(sys.platform != "darwin", reason="Objective-C 런타임은 macOS에만")
def test_shared_runtime_send_reuses_one_function_per_call_shape():
    """공유 런타임의 send — 호출 모양마다 CFUNCTYPE 하나(가변 인자로 부르지 않음), 진짜 클래스 메시지가 답함."""
    rt = objc_runtime.runtime()
    assert rt is objc_runtime.runtime()        # 프로세스에 하나
    nsobject = rt.cls(b"NSObject")
    assert rt.send(c_void_p, (), nsobject, b"class") == nsobject
    shapes = len(rt._shapes)
    assert rt.send(c_void_p, (), nsobject, b"self") == nsobject
    assert len(rt._shapes) == shapes            # 같은 모양 — 새 함수 없음


@pytest.mark.skipif(sys.platform != "darwin", reason="Objective-C 런타임은 macOS에만")
def test_mac_app_events_uses_the_shared_runtime():
    from yesoncheck import mac_app_events
    assert mac_app_events._objc_runtime() is objc_runtime.runtime()
