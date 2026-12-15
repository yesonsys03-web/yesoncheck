# -*- coding: utf-8 -*-
"""Mac 화면 기록 권한 — CoreGraphics의 두 함수를 ctypes로 묶어 부름(PyObjC·Qt 없음, Windows에서도 import됨).

- CGPreflightScreenCaptureAccess: 이 앱이 지금 화면 기록 권한을 갖는지만 물음(시스템 물음을 띄우지 않음) → preflight()
- CGRequestScreenCaptureAccess: 권한을 요청 — 처음이면 시스템 물음이 뜰 수 있음(권한은 보통 앱을 다시 켜야 적용) → request()

프레임워크는 darwin에서 처음 부를 때만 엶(mac_colorsync._hdr_mode_functions와 같은 모양: 잠금 아래 한 번 묶고, 묶지 못하면 사유를 stderr에
프로세스에 한 번만 적고 다시 열어 보지 않음). darwin이 아니거나 묶지 못하면 None — 값을 지어내지 않음(부른 쪽이 정함).
시험은 이 모듈의 진짜 함수에 닿으면 안 됨(request가 사용자 화면에 물음을 띄울 수 있음) — tests/conftest.py의 _fake_screen_access가 막음.
"""

import ctypes
import sys
import threading

COREGRAPHICS = "/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics"
UNAVAILABLE_LOG = "[스크린샷] 화면 기록 권한을 확인할 수 없음"
_LOCK = threading.Lock()
_FUNCTIONS = None  # (Preflight, Request) — _functions가 처음 부를 때 묶음
_FAILURE = None  # 묶지 못한 사유 — 기록에 한 번 찍은 뒤 다시 열어 보지 않음


def _functions():
    """(CGPreflightScreenCaptureAccess, CGRequestScreenCaptureAccess)(인자 없음 → bool) 또는 None.
    darwin이 아니면 아무것도 열지 않고 None(기록 없음). 프레임워크를 열지 못하거나(OSError) 기호가 없으면(AttributeError) None + stderr 한 줄을
    프로세스에 한 번. 그 밖의 예외는 그대로 올림."""
    global _FUNCTIONS, _FAILURE
    if sys.platform != "darwin":
        return None
    functions = _FUNCTIONS
    if functions is not None or _FAILURE is not None:
        return functions
    with _LOCK:
        if _FUNCTIONS is None and _FAILURE is None:
            try:
                coregraphics = ctypes.CDLL(COREGRAPHICS)
                pair = (coregraphics.CGPreflightScreenCaptureAccess, coregraphics.CGRequestScreenCaptureAccess)
            except (OSError, AttributeError) as exc:
                _FAILURE = f"{type(exc).__name__}: {exc}"
                print(f"{UNAVAILABLE_LOG} — {_FAILURE}", file=sys.stderr, flush=True)
            else:
                for function in pair:
                    function.restype = ctypes.c_bool
                    function.argtypes = []
                _FUNCTIONS = pair
        return _FUNCTIONS


def preflight():
    """화면 기록 권한이 있는지 — 시스템 물음을 띄우지 않음. 쓸 수 없으면 None."""
    functions = _functions()
    if functions is None:
        return None
    return bool(functions[0]())


def request():
    """화면 기록 권한 요청 — 처음이면 시스템 물음이 뜰 수 있음. 쓸 수 없으면 None."""
    functions = _functions()
    if functions is None:
        return None
    return bool(functions[1]())


def reset_for_tests():
    """묶어 둔 함수와 기억한 실패를 비움(시험마다 처음 상태로)."""
    global _FUNCTIONS, _FAILURE
    with _LOCK:
        _FUNCTIONS = None
        _FAILURE = None
