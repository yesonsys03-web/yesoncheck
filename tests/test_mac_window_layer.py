"""(Mac) 틀 창을 플레이어 창의 자식 창으로 (mac_window_layer — 설계 §7.7) — 가짜 Objective-C 런타임으로 셀렉터·인자·형을 봄.
떨어진 창의 높이(level)는 Qt에 맡김(Task 7 리뷰 Important 1) — 단 붙이면 AppKit이 자식 창의 높이를 부모에 맞추고 떼도 되돌리지 않으므로
(이 Mac 실측) 뗄 때는 Qt가 줄 높이로 되돌리고 플레이어 창 바로 위에 놓음(Fix round 1 (b)). 붙인 창은 앱이 활성이 된 뒤 부른 쪽이
match_parent_level로 플레이어 창의 높이로 되돌림(설계 §7.7 바로잡음 ③).

진짜 NSWindow는 offscreen 시험에 없으므로 진짜 창은 Step 5의 cocoa 프로브(보고서)가 봄. 여기서 진짜로 부르는 것은 공유 런타임
(objc_runtime)의 `send`뿐(Mac에서만 — NSObject 클래스 메시지).
"""

import sys
from ctypes import c_bool, c_long, c_void_p
from types import SimpleNamespace

import pytest

from yesoncheck import mac_window_layer, objc_runtime


class platform_sys:
    """mac_window_layer의 `sys` 대역 — platform만 바꿈."""

    def __init__(self, platform):
        self.platform = platform

    def __getattr__(self, name):
        return getattr(sys, name)


NS_APPLICATION, NS_APP, NS_WINDOW_CLASS, WINDOW_LIST = 0xA000, 0xA001, 0xB000, 0xC000
NUMBER = 0xD000                    # NSNumber 대역 — NUMBER + i는 창 목록의 i번째


class FakeRuntime:
    """objc_runtime.ObjCRuntime 대역 — send(restype, argtypes, receiver, selector, *args)를 적고 작은 NSWindow 모형으로 답함.

    view(정수) → window(view + 0x1000), 창 번호 = window + 1. addChildWindow:ordered:/removeChildWindow:는 parentWindow를 바꾸고,
    붙이면 자식 창의 높이를 부모의 높이로 맞추며 떼도 되돌리지 않음(이 Mac에서 잰 AppKit). 창 목록(order — 앞→뒤)은 붙이기와
    orderWindow:relativeTo:가 바꿈. [NSApp isActive]는 active."""

    def __init__(self):
        self.calls = []
        self.windows = {}          # view → window (없으면 view + 0x1000)
        self.parent = {}           # child window → parent window
        self.levels = {}           # window → level (없으면 0)
        self.order = []            # 이 앱의 창 목록 앞→뒤 (windowNumbersWithOptions:)
        self.hidden = set()        # isVisible이 거짓인 창
        self.active = True         # [NSApp isActive]
        self.ignore = set()        # 받아도 아무것도 바꾸지 않을 셀렉터 (확인이 거짓을 잡는지)

    def cls(self, name):
        return {b"NSApplication": NS_APPLICATION, b"NSWindow": NS_WINDOW_CLASS}[name]

    def _put_above(self, window, other):
        if window in self.order:
            self.order.remove(window)
        self.order.insert(self.order.index(other) if other in self.order else 0, window)

    def send(self, restype, argtypes, receiver, selector, *args):
        self.calls.append((selector, receiver, args, restype, tuple(argtypes)))
        if selector == b"window":
            return self.windows.get(receiver, receiver + 0x1000)
        if selector == b"parentWindow":
            return self.parent.get(receiver)
        if selector == b"sharedApplication":
            return NS_APP
        if selector == b"isActive":
            return self.active
        if selector == b"level":
            return self.levels.get(receiver, 0)
        if selector == b"isVisible":
            return receiver not in self.hidden
        if selector == b"windowNumber":
            return receiver + 1
        if selector == b"windowNumbersWithOptions:":
            return WINDOW_LIST
        if selector == b"count":
            return len(self.order)
        if selector == b"objectAtIndex:":
            return NUMBER + args[0]
        if selector == b"integerValue":
            return self.order[receiver - NUMBER] + 1
        if selector in self.ignore:
            return None
        if selector == b"addChildWindow:ordered:":
            self.parent[args[0]] = receiver
            self.levels[args[0]] = self.levels.get(receiver, 0)
            self._put_above(args[0], receiver)
        elif selector == b"removeChildWindow:":
            if self.parent.get(args[0]) == receiver:
                del self.parent[args[0]]
        elif selector == b"setLevel:":
            self.levels[receiver] = args[0]
        elif selector == b"orderWindow:relativeTo:":
            assert args[0] == 1, "NSWindowAbove만 씀"
            self.hidden.discard(receiver)                   # AppKit: 숨은 창을 놓으면 보이게 함
            self._put_above(receiver, args[1] - 1)
        return None

    def selectors(self):
        return [c[0] for c in self.calls]

    def sent(self, selector):
        """그 셀렉터로 보낸 (받는 쪽, 인자) 목록."""
        return [(c[1], c[2]) for c in self.calls if c[0] == selector]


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
    for call in (lambda: mac_window_layer.attach_child(widget(1), widget(2)),
                 lambda: mac_window_layer.detach_child(widget(1), widget(2)),
                 lambda: mac_window_layer.restore_level(widget(1), widget(2)),
                 lambda: mac_window_layer.match_parent_level(widget(1), widget(2))):
        with pytest.raises(RuntimeError, match="macOS"):
            call()
    assert used == []       # 런타임(objc 라이브러리)을 불러오지도 않음


def test_constants_are_appkit_values():
    assert mac_window_layer.NS_WINDOW_ABOVE == 1            # NSWindowAbove
    assert mac_window_layer.NS_NORMAL_WINDOW_LEVEL == 0     # NSNormalWindowLevel
    assert mac_window_layer.NS_FLOATING_WINDOW_LEVEL == 3   # NSFloatingWindowLevel — Qt 5.15 windowLevel()의 Qt::Tool


def test_attaching_leaves_the_level_to_appkit_and_nothing_orders_the_window_front(rt):
    """붙일 때는 높이를 건드리지 않음 — AppKit이 자식 창을 부모의 높이로 맞춤(붙인 틀은 플레이어 창 바로 위). Qt cocoa가 앱이 앞에 오면
    Tool 창을 뜨는 높이(3)로, 다른 앱으로 가면 보통 높이(0)로 둠(qnswindow.mm applicationActivationChanged:)과 다투지 않게 높이를
    붙잡아 두지 않음(Task 7 리뷰 Important 1 — set_normal_level은 없음). orderFront:류는 쓰지 않음(비활성 앱에서 다른 앱 창 위로 올림)."""
    assert not hasattr(mac_window_layer, "set_normal_level")
    mac_window_layer.attach_child(widget(0x5000), widget(0x7000))
    assert not {b"setLevel:", b"orderWindow:relativeTo:"} & set(rt.selectors())
    mac_window_layer.detach_child(widget(0x5000), widget(0x7000))
    mac_window_layer.restore_level(widget(0x5000), widget(0x7000))
    assert not {b"orderFront:", b"orderFrontRegardless", b"makeKeyAndOrderFront:"} & set(rt.selectors())


@pytest.mark.parametrize("active, level", [(True, 3), (False, 0)])
def test_detach_restores_the_level_qt_would_give_and_orders_the_child_just_above_the_player(rt, active, level):
    """AppKit은 붙일 때 자식 창의 높이를 부모(플레이어 0)에 맞추고 뗄 때 되돌리지 않음(이 Mac 실측 — 그대로면 뗀 틀이 플레이어 창
    뒤로 감). 뗀 뒤 Qt가 줄 높이(앱이 앞이면 NSFloatingWindowLevel 3, 아니면 NSNormalWindowLevel 0)로 되돌리고 플레이어 창 바로 위에
    놓음(orderWindow:NSWindowAbove relativeTo:<플레이어 창 번호>)."""
    parent, child = 0x6000, 0x8000
    rt.order = [parent]
    mac_window_layer.attach_child(widget(0x5000), widget(0x7000))
    assert rt.levels[child] == 0                         # AppKit이 부모의 높이로 맞춤
    rt.active = active
    rt.order = [0x9000, parent, child]                   # 그대로 두면 플레이어 창 뒤 (프로브 7의 순서)
    rt.calls.clear()
    mac_window_layer.detach_child(widget(0x5000), widget(0x7000))
    names = [s for s in rt.selectors() if s in (b"removeChildWindow:", b"isActive", b"setLevel:", b"orderWindow:relativeTo:")]
    assert names == [b"removeChildWindow:", b"isActive", b"setLevel:", b"orderWindow:relativeTo:"]
    assert rt.sent(b"sharedApplication") == [(NS_APPLICATION, ())]
    assert rt.sent(b"setLevel:") == [(child, (level,))]
    assert rt.sent(b"orderWindow:relativeTo:") == [(child, (1, parent + 1))]
    assert rt.levels[child] == level and child not in rt.parent
    assert rt.order == [0x9000, child, parent]           # 플레이어 창 바로 위
    shapes = {c[0]: (c[3], c[4]) for c in rt.calls}
    assert shapes[b"setLevel:"] == (None, (c_long,))
    assert shapes[b"orderWindow:relativeTo:"] == (None, (c_long, c_long))
    assert shapes[b"windowNumber"] == (c_long, ())
    assert shapes[b"isActive"][0] is c_bool


@pytest.mark.parametrize("active, level", [(True, 3), (False, 0)])
def test_restore_level_does_the_same_for_a_window_appkit_already_detached(rt, active, level):
    """숨기면(orderOut) AppKit이 자식 창을 떼지만 높이(부모의 0)는 남고, Qt가 다시 보여도 그대로(이 Mac 실측) — 부른 쪽이 붙이지 않은 채
    다시 보일 때 restore_level. 떼기(removeChildWindow:)는 보내지 않음."""
    parent, child = 0x6000, 0x8000
    rt.levels[child] = 0
    rt.order = [parent, child]
    rt.active = active
    mac_window_layer.restore_level(widget(0x5000), widget(0x7000))
    assert b"removeChildWindow:" not in rt.selectors()
    assert rt.sent(b"setLevel:") == [(child, (level,))]
    assert rt.order == [child, parent]


def test_a_hidden_window_gets_its_level_but_is_not_ordered(rt):
    """숨은 창에 orderWindow:relativeTo:를 보내면 AppKit이 그 창을 보이게 함(Qt는 숨긴 줄 앎) — 높이만 되돌리고 놓지 않음(앱 숨김도)."""
    child = 0x8000
    rt.hidden.add(child)
    mac_window_layer.restore_level(widget(0x5000), widget(0x7000))
    assert rt.sent(b"setLevel:") == [(child, (3,))]
    assert b"orderWindow:relativeTo:" not in rt.selectors() and child in rt.hidden


def test_a_level_that_did_not_take_is_reported(rt):
    rt.ignore.add(b"setLevel:")
    rt.levels[0x8000] = 0
    with pytest.raises(RuntimeError, match="높이"):
        mac_window_layer.restore_level(widget(0x5000), widget(0x7000))
    assert b"orderWindow:relativeTo:" not in rt.selectors()


def test_an_order_that_did_not_take_is_reported(rt):
    parent, child = 0x6000, 0x8000
    rt.ignore.add(b"orderWindow:relativeTo:")
    rt.order = [parent, child]
    with pytest.raises(RuntimeError, match="위에 놓"):
        mac_window_layer.restore_level(widget(0x5000), widget(0x7000))


def test_the_order_is_not_judged_when_a_window_is_not_in_this_space_list(rt):
    """플레이어 창이 최소화됐거나 다른 Space면 창 목록(windowNumbersWithOptions: 0 — 이 앱·지금 Space)에 없어 견줄 순서가 없음 — 오류가 아님."""
    parent, child = 0x6000, 0x8000
    rt.ignore.add(b"orderWindow:relativeTo:")
    rt.order = [child]
    mac_window_layer.restore_level(widget(0x5000), widget(0x7000))
    assert rt.sent(b"orderWindow:relativeTo:") == [(child, (1, parent + 1))]


@pytest.mark.parametrize("parent_level", [0, 8])
def test_match_parent_level_gives_the_child_the_parent_level(rt, parent_level):
    """붙인 틀 창은 늘 플레이어 창과 같은 높이(설계 §7.7 바로잡음 ③) — Qt가 앱 활성 때 Tool 창을 뜨는 높이(3)로 올린 것을 플레이어 창의
    높이로 되돌림(부모를 읽어 자식에 씀, 다시 읽어 확인). 떼기·붙이기·놓기는 보내지 않음(AppKit이 자식 창을 부모 바로 위에 둠)."""
    parent, child = 0x6000, 0x8000
    rt.levels[parent], rt.levels[child] = parent_level, 3
    mac_window_layer.match_parent_level(widget(0x5000), widget(0x7000))
    assert rt.levels[child] == parent_level
    assert rt.sent(b"setLevel:") == [(child, (parent_level,))]
    assert rt.sent(b"level") == [(parent, ()), (child, ())]
    assert not {b"addChildWindow:ordered:", b"removeChildWindow:", b"orderWindow:relativeTo:", b"orderFront:",
                b"orderFrontRegardless", b"makeKeyAndOrderFront:"} & set(rt.selectors())
    shapes = {c[0]: (c[3], c[4]) for c in rt.calls}
    assert shapes[b"setLevel:"] == (None, (c_long,)) and shapes[b"level"] == (c_long, ())


def test_a_matched_level_that_did_not_take_is_reported_with_the_values(rt):
    rt.levels[0x6000], rt.levels[0x8000] = 0, 3
    rt.ignore.add(b"setLevel:")
    with pytest.raises(RuntimeError, match=r"높이를 0\(플레이어 창\)으로 맞췄는데 다시 읽은 높이가 3"):
        mac_window_layer.match_parent_level(widget(0x5000), widget(0x7000))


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
    assert rt.calls[:4] == [
        (b"window", 0x5000, (), c_void_p, ()),
        (b"window", 0x7000, (), c_void_p, ()),
        (b"removeChildWindow:", parent, (child,), None, (c_void_p,)),
        (b"parentWindow", child, (), c_void_p, ()),
    ]
    assert child not in rt.parent


def test_detach_of_a_window_that_is_not_a_child_is_fine(rt):
    """숨기면(orderOut) AppKit이 이미 뗐을 수 있음 — 붙어 있지 않은 창을 떼도 오류가 아님."""
    mac_window_layer.detach_child(widget(0x5000), widget(0x7000))
    assert rt.selectors()[2:4] == [b"removeChildWindow:", b"parentWindow"]
    assert rt.sent(b"setLevel:") == [(0x8000, (3,))]


def test_a_view_without_a_window_raises_before_sending_anything_else(rt):
    rt.windows[0x5000] = None
    with pytest.raises(RuntimeError, match="NSWindow"):
        mac_window_layer.attach_child(widget(0x5000), widget(0x7000))
    assert rt.selectors() == [b"window"]
    with pytest.raises(RuntimeError, match="NSWindow"):
        mac_window_layer.detach_child(widget(0x7000), widget(0x5000))
    assert b"addChildWindow:ordered:" not in rt.selectors() and b"removeChildWindow:" not in rt.selectors()


def test_a_widget_without_a_native_view_raises(rt):
    with pytest.raises(RuntimeError, match="NSView"):
        mac_window_layer.attach_child(widget(0), widget(0x7000))
    with pytest.raises(RuntimeError, match="NSView"):
        mac_window_layer.detach_child(widget(0x5000), widget(0))
    assert rt.selectors() == [b"window"]        # 둘째는 부모 창을 읽은 뒤 자식에서 멈춤 — 붙이기·떼기는 보내지 않음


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
