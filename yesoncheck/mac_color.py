# -*- coding: utf-8 -*-
"""Mac 'QuickTime과 같은 색' 설정의 순수 규칙 — prefs 키·진단 토글·프로세스 상태·글 상수. Qt·PyObjC 없음.

왜: 같은 ProRes가 QuickTime Player와 이 앱에서 다른 색으로 보인다. 켜면 Mac의 ColorSync가 QuickTime과 같은 변환으로 그린다.
이 모듈은 그 켬/끔을 prefs.json에 두고(read_enabled·save_enabled), 진단 토글 YESONCHECK_MAC_COLOR(auto|on|off)가 덮는 규칙(effective)과,
이 창이 색 변환에 실패한 뒤의 상태(fail_session)를 가진다. 이 모듈은 Qt·PyObjC를 부르지 않는다 — Windows에서도 import되고 Qt 없이 시험한다
(색공간·LUT·GL 코드는 다른 모듈의 몫). 글 상수(메뉴 글의 글자 표 키·기록 머리·설정 창 제목·실패 글)도 순환 없이 가져다 쓰도록 여기 한 곳에 둔다.

설정 키 quicktime_color는 mac_prefs의 위치에 두며 hover_strip의 slider_thumbnails와 같은 규칙이다: 없으면 기본 끔, 깨진 파일은 UserFileError
(빈 값으로 치지 않아 다음 저장이 덮지 않음), 불리언이 아닌 값은 ValueError(값을 지어내지 않음). playback_decoder에는 손대지 않는다.
"""

import os
import sys
from collections.abc import Mapping

from yesoncheck import mac_prefs

PREF_KEY = "quicktime_color"
COLOR_MODE_ENV = "YESONCHECK_MAC_COLOR"
COLOR_MODES = ("auto", "on", "off")
MENU_KEY = "settings.qt_color"  # 글자 표(ui_text)의 키들 — 화면의 글은 ui_text.text(키) (언어를 따름)
TIP_KEY = "settings.qt_color.tip"
SCOPE_TIP_KEY = "settings.qt_color.tip.scope"
ENV_TIP_KEYS = {"on": "settings.qt_color.env_tip.on", "off": "settings.qt_color.env_tip.off"}
NOT_GL_TIP_KEY = "settings.qt_color.not_gl"
FAILED_TIP_KEY = "settings.qt_color.failed"  # {reason} 자리 있음
LOG_PREFIX = "[색]"
SETTINGS_TITLE = "QuickTime과 같은 색 설정"  # 시작 때 읽기 실패·메뉴의 저장 실패 알림 창 제목
FAILURE_LINE = "색 변환에 실패해 이 창은 색 변환 없이 그립니다 (설정 파일은 그대로)"
SOURCE_PREFS = "prefs.json"
SOURCE_DEFAULT = "기본값"
SOURCE_READ_FAILED = "prefs.json 읽기 실패 — 이 세션은 끔"
ENV_SOURCE_PREFIX = "환경 변수"

_preferred = (False, SOURCE_DEFAULT)  # 프로세스 캐시 (켬/끔, 출처) — app이 시작 때 정하고 Settings 메뉴가 바꿈
_failed = None  # 이 창이 색 변환에 실패한 사유 (없으면 None) — 설정 파일은 건드리지 않음


def color_mode(env: Mapping) -> str:
    """YESONCHECK_MAC_COLOR 값 — "auto"·"on"·"off". 없거나 비면 "auto", 대소문자 무시. 그 밖의 값, 그리고 macOS 밖의 on은 ValueError(조용한 폴백 금지)."""
    value = env.get(COLOR_MODE_ENV)
    if not value:
        return "auto"
    mode = value.lower()
    if mode not in COLOR_MODES:
        raise ValueError(f"{COLOR_MODE_ENV}는 auto, on 또는 off여야 합니다: {value!r}")
    if mode == "on" and sys.platform != "darwin":
        raise ValueError(f"{COLOR_MODE_ENV}=on은 macOS에서만 됩니다")
    return mode


def read_enabled(path: str | None = None) -> bool:
    """저장된 켬/끔 (키가 없으면 False). 불리언이 아니면 ValueError, 깨진 파일은 UserFileError 그대로 — 값을 지어내지 않음."""
    value = mac_prefs.read_prefs(path or mac_prefs.prefs_path()).get(PREF_KEY, False)
    if not isinstance(value, bool):
        raise ValueError(f"{PREF_KEY}는 true 또는 false여야 합니다: {value!r}")
    return value


def save_enabled(value: bool, path: str | None = None) -> None:
    """파일에 저장 (그 키만 고침 — 다른 키는 그대로). 불리언이 아니면 TypeError — read_enabled가 거부할 값을 파일에 쓰지 않음.
    깨진 파일은 덮지 않고 UserFileError."""
    if not isinstance(value, bool):
        raise TypeError(f"{PREF_KEY}는 bool이어야 합니다: {value!r}")
    mac_prefs.update_pref(PREF_KEY, value, path or mac_prefs.prefs_path())


def set_preferred(value: bool, source: str) -> None:
    """프로세스 캐시를 (value, source)로. 불리언이 아니면 TypeError — 조용히 참·거짓으로 바꾸지 않으며 캐시는 그대로."""
    global _preferred
    if not isinstance(value, bool):
        raise TypeError(f"{PREF_KEY}는 bool이어야 합니다: {value!r}")
    _preferred = (value, source)


def preferred() -> tuple[bool, str]:
    """프로세스 캐시의 (켬/끔, 출처) — 환경 변수는 보지 않음."""
    return _preferred


def effective(env: Mapping | None = None) -> tuple[bool, str]:
    """실제로 쓸 (켬/끔, 출처). 환경 변수가 on·off면 그것이 우선, auto면 preferred(). env 기본은 os.environ."""
    mode = color_mode(os.environ if env is None else env)
    if mode == "auto":
        return preferred()
    return mode == "on", f"{ENV_SOURCE_PREFIX} {COLOR_MODE_ENV}={mode}"


def fail_session(reason: str) -> None:
    """이 창이 색 변환에 실패했다고 기록 — 이후 active()는 False. prefs.json은 쓰지 않음(다음 창은 다시 시도)."""
    global _failed
    _failed = reason


def failed_reason() -> str | None:
    return _failed


def clear_failure() -> None:
    global _failed
    _failed = None


def active() -> bool:
    """색 변환을 지금 걸어야 하는지 — macOS이고, 켜져 있고(effective), 이 창이 실패한 적 없음."""
    return sys.platform == "darwin" and effective()[0] and failed_reason() is None


def reset_for_tests() -> None:
    """시험 앞뒤로 프로세스 상태를 처음으로 — 캐시 (False, 기본값), 실패 없음."""
    global _preferred, _failed
    _preferred = (False, SOURCE_DEFAULT)
    _failed = None
