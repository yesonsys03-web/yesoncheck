"""(Mac) 4K H.264 메모리 캐시의 설정 — 메모리 몫(물리 RAM 대비 %)의 prefs·환경 변수·프로세스 캐시·글자 표 키.
Qt·PyObjC·mac_native_source 없음 — 세 플랫폼에서 import·시험. mac_fast_seek의 설정 부분과 같은 모양(그 모듈을 본뜸·공통으로 묶지 않음).

설정: prefs.json의 h264_memory_cache(정수 %, PERCENTS 중 하나 — 0 = 끔, 키가 없으면 DEFAULT_PERCENT; 깨진 파일은 UserFileError, 허용 밖의
값은 ValueError — 값을 지어내지 않음), 진단 토글 YESONCHECK_MAC_H264_CACHE(auto|off|비율 수 0 < p ≤ 50, 소수 가능 — 창 모드 측정용; 숫자는 설정을
덮음, macOS 밖의 숫자는 ValueError), 프로세스 캐시(app.load_h264_cache가 시작 때 한 번 정하고 Settings 메뉴가 바꿈).
active()는 macOS이고 effective 비율이 0보다 클 때.
"""
import math
import os
import sys

from yesoncheck import mac_prefs

PREF_KEY = "h264_memory_cache"
PERCENTS = (0, 10, 20, 30, 40, 50)  # 0 = 끔
DEFAULT_PERCENT = 20
MODE_ENV = "YESONCHECK_MAC_H264_CACHE"
MAX_ENV_PERCENT = 50
LOG_PREFIX = "[H.264 메모리]"
SOURCE_PREFS = "prefs.json"
SOURCE_DEFAULT = "기본값"
SOURCE_READ_FAILED = "prefs.json 읽기 실패 — 이 세션은 끔"
ENV_SOURCE_PREFIX = "환경 변수"
SETTINGS_TITLE = "4K H.264 메모리 설정"  # 시작 때 읽기 실패·메뉴의 저장 실패 알림 창 제목
MENU_KEY = "settings.decoder.h264_cache"  # 글자 표(ui_text)의 키들 — 화면의 글은 ui_text.text(키)
OFF_KEY = MENU_KEY + ".off"
ITEM_KEY = MENU_KEY + ".item"
DEFAULT_SUFFIX_KEY = MENU_KEY + ".default"
TIP_KEY = MENU_KEY + ".tip"
NOT_NATIVE_TIP_KEY = MENU_KEY + ".not_native"
COLOR_OFF_TIP_KEY = MENU_KEY + ".color_off"
ENV_TIP_KEY = MENU_KEY + ".env_tip"

_preferred = (DEFAULT_PERCENT, SOURCE_DEFAULT)  # 프로세스 캐시 (비율, 출처) — app이 시작 때 정하고 Settings 메뉴가 바꿈


def cache_mode(env):
    """YESONCHECK_MAC_H264_CACHE 값 — "auto"·"off" 또는 비율(float, 0 < p ≤ 50). 없거나 비면 "auto", auto·off는 대소문자 무시.
    숫자가 아니거나 범위 밖이면, 그리고 macOS 밖의 숫자는 ValueError(조용한 폴백 금지)."""
    value = env.get(MODE_ENV)
    if not value:
        return "auto"
    lowered = value.strip().lower()
    if lowered in ("auto", "off"):
        return lowered
    try:
        percent = float(lowered)
    except ValueError:
        raise ValueError(f"{MODE_ENV}는 auto, off 또는 0 초과 {MAX_ENV_PERCENT} 이하의 숫자여야 합니다: {value!r}") from None
    if math.isnan(percent) or not 0 < percent <= MAX_ENV_PERCENT:
        raise ValueError(f"{MODE_ENV}는 auto, off 또는 0 초과 {MAX_ENV_PERCENT} 이하의 숫자여야 합니다: {value!r}")
    if sys.platform != "darwin":
        raise ValueError(f"{MODE_ENV}의 숫자는 macOS에서만 됩니다")
    return percent


def _check_percent(value):
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{PREF_KEY}는 정수여야 합니다: {value!r}")
    if value not in PERCENTS:
        raise ValueError(f"{PREF_KEY}는 {PERCENTS} 중 하나여야 합니다: {value!r}")


def read_percent(path=None):
    """저장된 비율 (키가 없으면 DEFAULT_PERCENT). PERCENTS 안의 정수(불리언 아님)가 아니면 ValueError, 깨진 파일은 UserFileError 그대로."""
    value = mac_prefs.read_prefs(path or mac_prefs.prefs_path()).get(PREF_KEY, DEFAULT_PERCENT)
    if isinstance(value, bool) or not isinstance(value, int) or value not in PERCENTS:
        raise ValueError(f"{PREF_KEY}는 {PERCENTS} 중 하나의 정수여야 합니다: {value!r}")
    return value


def save_percent(value, path=None):
    """파일에 저장 (그 키만 고침 — 다른 키는 그대로). 불리언·비정수는 TypeError, PERCENTS 밖은 ValueError — read_percent가 거부할 값을
    쓰지 않음. 깨진 파일은 덮지 않고 UserFileError."""
    _check_percent(value)
    mac_prefs.update_pref(PREF_KEY, value, path or mac_prefs.prefs_path())


def set_preferred(percent, source):
    """프로세스 캐시를 (percent, source)로. 불리언·비정수 TypeError, PERCENTS 밖 ValueError — 캐시는 그대로."""
    global _preferred
    _check_percent(percent)
    _preferred = (percent, source)


def preferred():
    """프로세스 캐시의 (비율, 출처) — 환경 변수는 보지 않음."""
    return _preferred


def effective(env=None):
    """실제로 쓸 (비율, 출처). 환경 변수가 off면 0, 숫자면 그 값이 우선, auto면 preferred(). env 기본은 os.environ."""
    env = os.environ if env is None else env
    mode = cache_mode(env)
    if mode == "auto":
        return preferred()
    shown = mode if mode == "off" else env.get(MODE_ENV).strip()
    source = f"{ENV_SOURCE_PREFIX} {MODE_ENV}={shown.lower()}"
    return (0 if mode == "off" else mode), source


def active():
    """보관을 둘지 — macOS이고 effective 비율이 0보다 큼."""
    return sys.platform == "darwin" and effective()[0] > 0
