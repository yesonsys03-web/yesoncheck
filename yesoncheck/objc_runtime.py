"""(Mac) Objective-C 런타임을 ctypes로 — PyObjC 없음, Qt 없음. `mac_app_events`(Dock 클릭·앱 다시 열기)와 `mac_window_layer`
(스크린샷 틀을 플레이어 창의 자식 창으로)가 함께 씀.

2026-12-17에 `mac_app_events._ObjCRuntime`을 그대로 옮김(동작 그대로 — 불러오는 라이브러리·함수 형·호출 모양 넷) + 일반 호출
`send`를 더함. 처음 쓸 때 한 번만 불러옴(`runtime()` — 프로세스에 하나); 다른 플랫폼에서는 이 모듈을 import해도 라이브러리를
열지 않음.

**objc_msgSend는 가변 인자로 부르지 않는다**(arm64에서 인자가 깨짐): 호출 모양(반환 형 + 인자 형)마다 그 형을 정한 CFUNCTYPE을
objc_msgSend의 주소로 만들어 부름 — `send`는 모양마다 하나를 만들어 `_shapes`에 두고 다시 씀.
"""

import ctypes
from ctypes import CFUNCTYPE, c_bool, c_char_p, c_int32, c_size_t, c_uint32, c_void_p

LIBOBJC = "/usr/lib/libobjc.A.dylib"
FOUNDATION = "/System/Library/Frameworks/Foundation.framework/Foundation"  # NSAppleEventManager 등


class ObjCRuntime:
    """Objective-C 런타임 함수 (Mac에서 처음 쓸 때 한 번 불러옴 — 다른 플랫폼에서는 불러오지 않음).

    objc_msgSend는 가변 인자로 부르지 않는다(arm64에서 인자가 깨짐): 호출 모양마다 인자·반환 형을 정한 함수 포인터를
    그 주소로 만든다."""

    def __init__(self):
        self.lib = ctypes.CDLL(LIBOBJC)
        ctypes.CDLL(FOUNDATION)
        lib = self.lib
        lib.objc_getClass.restype = c_void_p
        lib.objc_getClass.argtypes = [c_char_p]
        lib.sel_registerName.restype = c_void_p
        lib.sel_registerName.argtypes = [c_char_p]
        lib.objc_allocateClassPair.restype = c_void_p
        lib.objc_allocateClassPair.argtypes = [c_void_p, c_char_p, c_size_t]
        lib.objc_registerClassPair.restype = None
        lib.objc_registerClassPair.argtypes = [c_void_p]
        lib.class_addMethod.restype = c_bool
        lib.class_addMethod.argtypes = [c_void_p, c_void_p, c_void_p, c_char_p]
        self.msg_send = ctypes.cast(lib.objc_msgSend, c_void_p).value
        # -(id)selector · +(id)selector
        self.send_id = CFUNCTYPE(c_void_p, c_void_p, c_void_p)(self.msg_send)
        # -(void)setEventHandler:(id)h andSelector:(SEL)s forEventClass:(AEEventClass)c andEventID:(AEEventID)i
        self.send_set_handler = CFUNCTYPE(None, c_void_p, c_void_p, c_void_p, c_void_p, c_uint32, c_uint32)(
            self.msg_send)
        # -(NSAppleEventDescriptor *)attributeDescriptorForKeyword:(AEKeyword)k
        self.send_attribute = CFUNCTYPE(c_void_p, c_void_p, c_void_p, c_uint32)(self.msg_send)
        # -(SInt32)int32Value
        self.send_int32 = CFUNCTYPE(c_int32, c_void_p, c_void_p)(self.msg_send)
        self._shapes = {}  # (반환 형, 인자 형 튜플) → CFUNCTYPE 함수 (send)

    def cls(self, name: bytes) -> int:
        found = self.lib.objc_getClass(name)
        if not found:
            raise RuntimeError(f"Objective-C 클래스 {name.decode()}를 찾지 못했습니다")
        return found

    def sel(self, name: bytes) -> int:
        return self.lib.sel_registerName(name)

    def send(self, restype, argtypes, receiver, selector: bytes, *args):
        """[receiver selector …] — restype(None이면 void)·argtypes(receiver·SEL 뒤의 인자 형)가 호출 모양.

        같은 모양이면 만든 함수를 다시 씀. 인자 수가 argtypes와 다르면 ctypes가 TypeError."""
        key = (restype, tuple(argtypes))
        fn = self._shapes.get(key)
        if fn is None:
            fn = CFUNCTYPE(restype, c_void_p, c_void_p, *argtypes)(self.msg_send)
            self._shapes[key] = fn
        return fn(receiver, self.sel(selector), *args)


_runtime = None  # ObjCRuntime (Mac에서 처음 쓸 때)


def runtime() -> ObjCRuntime:
    """프로세스에 하나인 런타임 (처음 부를 때 libobjc·Foundation을 엶 — macOS 밖에서는 부르지 말 것: OSError)."""
    global _runtime
    if _runtime is None:
        _runtime = ObjCRuntime()
    return _runtime
