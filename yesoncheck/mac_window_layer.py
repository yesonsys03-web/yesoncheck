"""(Mac) 스크린샷 틀 창을 플레이어 창의 자식 창으로 — ctypes Objective-C(`objc_runtime`), PyObjC 없음, Qt 없음 (설계 §7.7, 2026-12-17).

틀(`screenshot_frame`)은 화면마다 테두리 없는 Tool 창 하나(투명 덮개). 틀이 영상 위에 있을 때 플레이어 창의 자식 창으로 붙여
(`attach_child` — NSWindowAbove) 창을 끌면 AppKit이 함께 옮기게 함; 틀을 영상 밖으로 옮기면 뗌(`detach_child`). 붙이고 뗄지는
부른 쪽(`player_screenshot`)이 정함.

**창 높이(level) — 떨어진 창은 Qt의 모델, 붙인 창은 플레이어 창의 높이**(Task 7 리뷰 Important 1, 설계 §7.7 바로잡음 ③):
Qt cocoa(5.12+, 번들 5.15.14 — qnswindow.mm의 applicationActivationChanged:)는 앱이 비활성이 돼도 숨지 않는 창(틀 창은
`WA_MacAlwaysShowToolWindow`)을 앱이 다른 앱에 밀리면 보통 높이(NSNormalWindowLevel 0)로 내리고, 앱이 다시 앞에 오면
`windowLevel(flags)` — Tool 창은 뜨는 높이(NSFloatingWindowLevel 3) — 로 되돌리며 orderFront: 함 — 그래서 다른 앱으로 가면 그 앱이
틀을 덮음(맨 위 표지 `WindowStaysOnTopHint`를 뺀 것만으로). 떨어진 틀 창은 이 모델 그대로(이 모듈은 그 높이를 붙잡아 두지 않음).
붙인 틀 창도 Qt가 활성 때 3으로 올리므로, 부른 쪽이 그 뒤(applicationStateChanged(Active) — 진짜 활성화 프로브 4번 모두 Qt의 처리
뒤에 옴)에 `match_parent_level`로 플레이어 창의 높이로 되돌림 — 붙인 창은 늘 플레이어 창과 같은 높이로 그 바로 위.

**AppKit이 높이를 바꾸는 곳 — 뗄 때 되돌림**(이 Mac 실측, Fix round 1 (b)): `addChildWindow:ordered:`는 자식 창의 높이를 부모의 높이로
맞추고 `removeChildWindow:`는 되돌리지 않음(같은 표지의 Tool 창: 보일 때 3 → 붙이면 0(플레이어 창) → 떼도 0), Qt가 숨겼다 다시 보여도
그대로 0. 붙인 틀은 그래서 플레이어 창과 같은 높이로 그 바로 위(원하는 것). 그대로 떼면 뗀 틀이 높이 0으로 플레이어 창 **뒤**로 감(프로브
7 — 영상 밖이지만 플레이어 창 위(사이드바·재생 줄)의 틀이 가려짐). 그래서 `detach_child`는 뗀 뒤, `restore_level`은 AppKit이 이미 뗀
창(숨겼다 붙이지 않은 채 다시 보인 창)에 **Qt가 줄 높이**(`[NSApp isActive]`면 `NS_FLOATING_WINDOW_LEVEL` 3, 아니면
`NS_NORMAL_WINDOW_LEVEL` 0 — 위 Qt 처리와 같은 값; 다음 앱 전환부터는 Qt가 다시 맡음)로 되돌리고 플레이어 창 **바로 위**에 놓음
(`orderWindow:NSWindowAbove relativeTo:<플레이어 창 번호>`). orderFront:류는 쓰지 않음 — 비활성 앱에서 다른 앱의 창 위로 올림. 숨은
창(앱 숨김 포함 — `isVisible` 거짓)은 높이만 — 놓으면 AppKit이 그 창을 보이게 함.

모든 함수가 macOS가 아니면 RuntimeError(부른 쪽의 버그 — 런타임을 불러오지도 않음). NSView는 위젯의 `winId()`, NSWindow는
`[view window]` — winId가 0이거나 창이 nil이면 RuntimeError. 바꾼 뒤 늘 다시 읽어 확인 — 붙이기·떼기는 `parentWindow`, 높이는
`level`, 놓기는 이 앱·지금 Space의 창 목록(`windowNumbersWithOptions: 0`, 앞→뒤)에서 틀 창이 플레이어 창보다 앞인지(둘 중 하나가
목록에 없으면 — 최소화·다른 Space — 견줄 순서가 없어 보지 않음); 받아들여지지 않았으면 받은 값과 함께 RuntimeError(조용한 성공 없음).

이 Mac(macOS 26.2, Qt 5.15.14)에서 본 것(2026-12-17 실험 — Task 7 보고서, 화면이 잠겨 앱이 활성이 된 적 없는 채): Qt가 창을
숨기면(orderOut) 자식 창에서 떨어지고 다시 보여도 붙지 않음, 숨긴 창에 addChildWindow를 하면 AppKit이 그 창을 화면에 올림(Qt는
숨긴 줄 앎) → 부른 쪽은 **보이는 창만** 붙이고, 보일 때마다 다시 붙임. 붙어 있지 않은 창을 떼도 오류가 아님. Tool 창(NSPanel)의
`orderedIndex`는 NSNotFound라 놓기 확인에 쓸 수 없음. 앱이 다른 앱에 밀렸다 돌아올 때의 높이·붙임은 활성 프로브
(/private/tmp/yc-layer-probe/activation_probe.py — 화면이 풀린 때)의 몫.
"""

import sys
from ctypes import c_bool, c_long, c_ulong, c_void_p

from yesoncheck import objc_runtime

NS_WINDOW_ABOVE = 1             # NSWindowOrderingMode.NSWindowAbove
NS_NORMAL_WINDOW_LEVEL = 0      # NSNormalWindowLevel — Qt 5.15가 앱이 다른 앱에 밀렸을 때 Tool 창에 주는 높이(applicationActivationChanged:)
NS_FLOATING_WINDOW_LEVEL = 3    # NSFloatingWindowLevel — Qt 5.15 QCocoaWindow::windowLevel()이 Qt::Tool 창에 주는 높이(앱이 앞일 때)


def _runtime() -> objc_runtime.ObjCRuntime:
    return objc_runtime.runtime()


def _require_mac(name: str) -> None:
    if sys.platform != "darwin":
        raise RuntimeError(f"mac_window_layer.{name}는 macOS에서만 부릅니다 (지금 {sys.platform}) — 부른 쪽의 버그")


def _hex(pointer) -> str:
    return f"0x{pointer:x}" if pointer else "nil"


def _ns_window(rt, widget, role: str) -> int:
    view = int(widget.winId())
    if not view:
        raise RuntimeError(f"{role}에 네이티브 창(NSView)이 없습니다 (winId 0)")
    window = rt.send(c_void_p, (), view, b"window")
    if not window:
        raise RuntimeError(f"{role}의 NSView {_hex(view)}가 NSWindow에 들어 있지 않습니다 ([view window]이 nil)")
    return window


def _qt_tool_level(rt) -> int:
    """Qt가 지금 Tool 창에 줄 높이 — 앱이 앞(`[NSApp isActive]`)이면 뜨는 높이, 아니면 보통 높이(모듈 설명)."""
    app = rt.send(c_void_p, (), rt.cls(b"NSApplication"), b"sharedApplication")
    if not app:
        raise RuntimeError("NSApp이 없습니다 ([NSApplication sharedApplication]이 nil)")
    return NS_FLOATING_WINDOW_LEVEL if rt.send(c_bool, (), app, b"isActive") else NS_NORMAL_WINDOW_LEVEL


def _window_numbers(rt) -> list:
    """이 앱·지금 Space의 창 번호 앞→뒤 (`[NSWindow windowNumbersWithOptions:0]` — NSArray<NSNumber>)."""
    numbers = rt.send(c_void_p, (c_ulong,), rt.cls(b"NSWindow"), b"windowNumbersWithOptions:", 0)
    if not numbers:
        return []
    count = rt.send(c_ulong, (), numbers, b"count")
    return [rt.send(c_long, (), rt.send(c_void_p, (c_ulong,), numbers, b"objectAtIndex:", i), b"integerValue")
            for i in range(count)]


def _restore(rt, parent: int, child: int) -> None:
    """떨어진 child 창 — Qt가 줄 높이로 되돌리고(다시 읽어 확인) 보이면 parent 창 바로 위에 놓음(창 목록으로 확인). 모듈 설명."""
    want = _qt_tool_level(rt)
    rt.send(None, (c_long,), child, b"setLevel:", want)
    got = rt.send(c_long, (), child, b"level")
    if got != want:
        raise RuntimeError(f"틀 창(NSWindow {_hex(child)})의 높이를 {want}로 되돌렸는데 다시 읽은 높이가 {got}입니다")
    if not rt.send(c_bool, (), child, b"isVisible"):
        return          # 숨은 창 — 놓으면 AppKit이 보이게 함(Qt는 숨긴 줄 앎); 높이만
    parent_number = rt.send(c_long, (), parent, b"windowNumber")
    child_number = rt.send(c_long, (), child, b"windowNumber")
    rt.send(None, (c_long, c_long), child, b"orderWindow:relativeTo:", NS_WINDOW_ABOVE, parent_number)
    order = _window_numbers(rt)
    if child_number in order and parent_number in order and order.index(child_number) > order.index(parent_number):
        raise RuntimeError(f"틀 창(NSWindow {_hex(child)}, 번호 {child_number})을 플레이어 창(번호 {parent_number}) 위에 놓았는데 "
                           f"창 목록(앞→뒤)에서 플레이어 창 뒤에 있습니다: {order}")


def attach_child(parent_widget, child_widget) -> None:
    """child 창을 parent 창의 자식 창으로(위에) — parent를 끌면 AppKit이 함께 옮김. 보이는 창에만 부를 것(모듈 설명)."""
    _require_mac("attach_child")
    rt = _runtime()
    parent = _ns_window(rt, parent_widget, "플레이어 창")
    child = _ns_window(rt, child_widget, "틀 창")
    rt.send(None, (c_void_p, c_long), parent, b"addChildWindow:ordered:", child, NS_WINDOW_ABOVE)
    got = rt.send(c_void_p, (), child, b"parentWindow")
    if got != parent:
        raise RuntimeError(f"틀 창(NSWindow {_hex(child)})을 플레이어 창({_hex(parent)})의 자식 창으로 붙였는데 "
                           f"다시 읽은 부모가 {_hex(got)}입니다")


def detach_child(parent_widget, child_widget) -> None:
    """child 창을 parent 창의 자식 창에서 뗌 — 붙어 있지 않아도 됨(숨기면 AppKit이 이미 뗐을 수 있음). 뗀 뒤 높이를 Qt가 줄 높이로
    되돌리고 parent 창 바로 위에 놓음(붙일 때 AppKit이 맞춘 부모의 높이가 남으므로 — 모듈 설명)."""
    _require_mac("detach_child")
    rt = _runtime()
    parent = _ns_window(rt, parent_widget, "플레이어 창")
    child = _ns_window(rt, child_widget, "틀 창")
    rt.send(None, (c_void_p,), parent, b"removeChildWindow:", child)
    got = rt.send(c_void_p, (), child, b"parentWindow")
    if got == parent:
        raise RuntimeError(f"틀 창(NSWindow {_hex(child)})을 플레이어 창({_hex(parent)})의 자식 창에서 뗐는데 "
                           f"아직 그 창의 자식 창입니다")
    _restore(rt, parent, child)


def match_parent_level(parent_widget, child_widget) -> None:
    """붙인 child 창의 높이를 parent 창의 높이로 — Qt가 앱 활성 때 Tool 창을 뜨는 높이(3)로 올리므로 그 뒤에 부름(모듈 설명). 부모의
    높이를 읽어 자식에 쓰고 다시 읽어 확인. 떼기·붙이기·놓기는 보내지 않음(AppKit이 자식 창을 부모 바로 위에 둠)."""
    _require_mac("match_parent_level")
    rt = _runtime()
    parent = _ns_window(rt, parent_widget, "플레이어 창")
    child = _ns_window(rt, child_widget, "틀 창")
    want = rt.send(c_long, (), parent, b"level")
    rt.send(None, (c_long,), child, b"setLevel:", want)
    got = rt.send(c_long, (), child, b"level")
    if got != want:
        raise RuntimeError(f"틀 창(NSWindow {_hex(child)})의 높이를 {want}(플레이어 창)으로 맞췄는데 다시 읽은 높이가 {got}입니다")


def restore_level(parent_widget, child_widget) -> None:
    """AppKit이 이미 뗀 child 창(붙인 채 숨겼다가 붙이지 않은 채 다시 보인 창 — 붙일 때 맞춘 부모의 높이가 남음)의 높이를 Qt가 줄
    높이로 되돌리고 parent 창 바로 위에 놓음. 떼기는 보내지 않음. 모듈 설명."""
    _require_mac("restore_level")
    rt = _runtime()
    parent = _ns_window(rt, parent_widget, "플레이어 창")
    child = _ns_window(rt, child_widget, "틀 창")
    _restore(rt, parent, child)
