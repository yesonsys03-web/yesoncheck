"""스크린샷 틀을 플레이어 창 안에 그리는 그릇 (Windows) — 토글과 상수. 고르기 규칙은 screenshot_rules."""

import sys
from typing import Mapping, Optional

from PyQt5.QtGui import QGuiApplication

from . import screenshot_rules as sr

ENV = "YESONCHECK_SHOT_HOST"


def shot_host_mode(env: Mapping[str, str]) -> str:
    """YESONCHECK_SHOT_HOST — 없거나 비면 auto, 대소문자 무시, auto|overlay 밖의 값은 ValueError (조용한 폴백 없음)."""
    value = env.get(ENV, "")
    if value == "":
        return "auto"
    if value.lower() in sr.HOST_MODES:
        return value.lower()
    raise ValueError(f"{ENV}는 auto 또는 overlay여야 합니다: {value!r}")


def uses_window_host(platform: Optional[str] = None, qpa: Optional[str] = None) -> bool:
    """틀을 창 안 위젯으로 그릴 길을 쓸지 — Windows의 진짜 화면(windows)에서만. 인자를 주지 않으면 지금 값."""
    platform = sys.platform if platform is None else platform
    if platform != "win32":
        return False
    qpa = QGuiApplication.platformName() if qpa is None else qpa
    return qpa == "windows"
