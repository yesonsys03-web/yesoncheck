# -*- coding: utf-8 -*-
"""(Windows) 지금 OS의 앞 창이 이 프로세스의 창인가 — user32의 GetForegroundWindow → GetWindowThreadProcessId (ctypes — Qt 없음, 어느 OS에서나 import됨).

까닭(2026-12-18, 설계 §7.12 '놓은 뒤 앞 창' — Windows 러너에서 진짜 끌기로 잼): 스크린샷 틀을 다른 앱에 끌어 놓으면 그 앱이 앞 창이 되는데,
끌기가 돌아온 순간 Qt의 QGuiApplication.applicationState()는 아직 ApplicationActive(약 0.1초 뒤에야 스스로 Inactive). 그 값을 믿고 틀을 다시
활성화하면 이 앱이 앞 창을 되찾고 키가 틀로 감 — '앱이 활성일 때만 활성화'가 뜻한 것이 아님. 그래서 Windows에서는 '앱이 활성인가'를 OS에 물음.

- foreground_is_ours(user32=None, pid=None) → bool: 앞 창이 없으면(GetForegroundWindow가 NULL — 앞 창이 바뀌는 사이에는 없을 수 있음) False,
  있으면 그 창을 만든 프로세스의 pid == pid. user32를 주지 않으면 이 모듈이 처음 쓸 때 한 번 묶은 것, pid를 주지 않으면 이 프로세스(os.getpid()).
  값을 쥐지 않음 — 부를 때마다 OS에 물음.

실패는 그대로 예외 — Windows가 아닌 곳에서 user32 없이 부르면 ctypes의 예외(WinDLL이 없음), 열지 못하면 OSError. '앞 창이 아님'(False)으로
바꾸지 않음. ctypes.WinDLL은 Windows에만 있어 함수 안에서만 씀(import는 어디서나 됨 — 부르는 쪽은 player_screenshot의 Windows 블록뿐).
"""

import ctypes
import os
from ctypes import wintypes

_user32_dll = None      # 한 번 묶은 user32 (처음 쓸 때 — _user32)


def _user32():
    """인자·반환 형을 정한 user32 — 한 번만 엶(전역 ctypes.windll을 바꾸지 않게 따로 불러옴). 형은 Windows 러너에서 잰 코드 그대로:
    창 핸들은 포인터 폭(c_void_p — 적지 않으면 ctypes가 32비트 int로 다뤄 64비트 핸들이 잘림), NULL은 None으로 옴."""
    global _user32_dll
    if _user32_dll is None:
        dll = ctypes.WinDLL("user32", use_last_error=True)
        dll.GetForegroundWindow.restype = ctypes.c_void_p
        dll.GetForegroundWindow.argtypes = ()
        dll.GetWindowThreadProcessId.restype = wintypes.DWORD            # 그 창을 만든 스레드의 id — 실패하면 0
        dll.GetWindowThreadProcessId.argtypes = (ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD))
        _user32_dll = dll
    return _user32_dll


def foreground_is_ours(user32=None, pid=None) -> bool:
    """지금 OS의 앞 창이 pid(주지 않으면 이 프로세스)의 창인가. 앞 창이 없으면 False. user32는 시험·진단이 바꿔 넣는 자리 — 주지 않으면
    이 모듈이 묶은 것."""
    if user32 is None:
        user32 = _user32()
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return False
    owner = wintypes.DWORD(0)
    if not user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner)):
        # 0 = 그 창이 두 호출 사이에 사라짐(핸들이 더는 창이 아님) — 오류가 아니라 앞 창이 없는 것과 같은 판단. 이때 owner는 쓰이지 않아
        # 0으로 남으므로 pid와 견주지 않음(견주면 pid 0과 같다고 나옴).
        return False
    return owner.value == (os.getpid() if pid is None else pid)
