"""(Mac) 스크린샷 틀 창을 플레이어 창의 자식 창으로 — ctypes Objective-C(`objc_runtime`), PyObjC 없음, Qt 없음 (설계 §7.7, 2026-12-17).

틀(`screenshot_frame`)은 화면마다 테두리 없는 Tool 창 하나(투명 덮개). 틀이 영상 위에 있을 때 플레이어 창의 자식 창으로 붙여
(`attach_child` — NSWindowAbove) 창을 끌면 AppKit이 함께 옮기게 함; 틀을 영상 밖으로 옮기면 뗌(`detach_child`). 붙이고 뗄지는
부른 쪽(`player_screenshot`)이 정함.

**창 높이(level)는 건드리지 않음 — Qt에 맡김**(Task 7 리뷰 Important 1): Qt cocoa(5.12+, 번들 5.15.14 — qnswindow.mm의
applicationActivationChanged:)는 앱이 비활성이 돼도 숨지 않는 창(틀 창은 `WA_MacAlwaysShowToolWindow`)을 앱이 다른 앱에 밀리면
보통 높이(NSNormalWindowLevel 0)로 내리고, 앱이 다시 앞에 오면 `windowLevel(flags)` — Tool 창은 뜨는 높이(NSFloatingWindowLevel 3) —
로 되돌리며 orderFront: 함 — 그래서 다른 앱으로 가면 그 앱이 틀을 덮음(맨 위 표지 `WindowStaysOnTopHint`를 뺀 것만으로). Qt의 처리
뒤에 높이를 다시 바꾸는 것은 때에 기대어 쓰지 않음. 그리고 **addChildWindow:ordered:는 자식 창의 높이를 부모의 높이로 맞추고
removeChildWindow:는 되돌리지 않음**(이 Mac 실측, Fix round 1 — 같은 표지의 Tool 창이 보일 때 3 → 붙이면 0(플레이어 창) → 떼도 0):
붙인 틀은 플레이어 창과 같은 높이로 그 바로 위, 뗀 틀은 앱을 한 번 오가기 전까지 0이라 플레이어 창을 누르면 겹친 곳은 플레이어 창이
덮을 수 있음(앱을 오가면 Qt가 3으로).

두 함수 모두 macOS가 아니면 RuntimeError(부른 쪽의 버그 — 런타임을 불러오지도 않음). NSView는 위젯의 `winId()`, NSWindow는
`[view window]` — winId가 0이거나 창이 nil이면 RuntimeError. 바꾼 뒤 늘 다시 읽어 확인(`parentWindow`) — 받아들여지지 않았으면
받은 값과 함께 RuntimeError(조용한 성공 없음).

이 Mac(macOS 26.2, Qt 5.15.14)에서 본 것(2026-12-17 실험 — Task 7 보고서, 화면이 잠겨 앱이 활성이 된 적 없는 채): Qt가 창을
숨기면(orderOut) 자식 창에서 떨어지고 다시 보여도 붙지 않음, 숨긴 창에 addChildWindow를 하면 AppKit이 그 창을 화면에 올림(Qt는
숨긴 줄 앎) → 부른 쪽은 **보이는 창만** 붙이고, 보일 때마다 다시 붙임. 붙어 있지 않은 창을 떼도 오류가 아님. 앱이 다른 앱에 밀렸다
돌아올 때의 높이·붙임은 활성 프로브(/private/tmp/yc-layer-probe/activation_probe.py — 화면이 풀린 때)의 몫.
"""

import sys
from ctypes import c_long, c_void_p

from yesoncheck import objc_runtime

NS_WINDOW_ABOVE = 1         # NSWindowOrderingMode.NSWindowAbove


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
    """child 창을 parent 창의 자식 창에서 뗌 — 붙어 있지 않아도 됨(숨기면 AppKit이 이미 뗐을 수 있음)."""
    _require_mac("detach_child")
    rt = _runtime()
    parent = _ns_window(rt, parent_widget, "플레이어 창")
    child = _ns_window(rt, child_widget, "틀 창")
    rt.send(None, (c_void_p,), parent, b"removeChildWindow:", child)
    got = rt.send(c_void_p, (), child, b"parentWindow")
    if got == parent:
        raise RuntimeError(f"틀 창(NSWindow {_hex(child)})을 플레이어 창({_hex(parent)})의 자식 창에서 뗐는데 "
                           f"아직 그 창의 자식 창입니다")
