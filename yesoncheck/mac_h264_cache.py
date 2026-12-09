"""(Mac) 4K H.264 메모리 캐시의 설정 — 메모리 몫(물리 RAM 대비 %)의 prefs·환경 변수·프로세스 캐시·글자 표 키.
Qt·PyObjC·mac_native_source 없음 — 세 플랫폼에서 import·시험. mac_fast_seek의 설정 부분과 같은 모양(그 모듈을 본뜸·공통으로 묶지 않음).

설정: prefs.json의 h264_memory_cache(정수 %, PERCENTS 중 하나 — 0 = 끔, 키가 없으면 그 Mac의 기본값 default_percent(); 깨진 파일은 UserFileError, 허용 밖의
값은 ValueError — 값을 지어내지 않음), 진단 토글 YESONCHECK_MAC_H264_CACHE(auto|off|비율 수 0 < p ≤ 50, 소수 가능 — 창 모드 측정용; 숫자는 설정을
덮음, macOS 밖의 숫자는 ValueError), 프로세스 캐시(app.load_h264_cache가 시작 때 한 번 정하고 Settings 메뉴가 바꿈).
active()는 macOS이고 effective 비율이 0보다 클 때.

기본값(키가 없을 때)은 하드웨어를 따름: Intel Mac은 DEFAULT_PERCENT(20), Apple Silicon Mac은 0(끔) — 사용자 실측(2026-12-09, M1 Mac mini 16GB):
메모리에 올리지 않아도 4K H.264 드래그가 충분히 좋음. 판정은 sysctlbyname — hw.optional.arm64가 1이거나 sysctl.proc_translated가 1이면 Apple Silicon
(Intel 빌드를 Rosetta로 돌려도 둘 다 1, platform.machine()은 그때 x86_64), Intel Mac에는 두 이름이 없음(ENOENT = 그 키는 0). 판정 실패는 기록(트레이스백 + 한 줄) 뒤 기존 기본값 20% —
실패를 Apple Silicon으로 치지 않음. 저장한 값·환경 변수는 그대로 기본값을 이김(저장한 값이 있으면 read_percent는 판정하지 않음).
sysctlbyname은 libSystem을 절대 경로 LIBSYSTEM로 열어 묶음 — 이름 찾기(ctypes.util.find_library)는 빌드한 앱(PyInstaller)에서 실패할 수 있고
그러면 판정 실패 → Apple Silicon Mac도 20%로 남음(mac_app_events의 libobjc처럼 절대 경로; macOS 11부터 디스크에 파일이 없어도 dyld 공유
캐시에서 열림). 빌드한 앱에서 실제로 열리는지는 실행 시험(smoke_test)의 '4K H.264 메모리 칩 판정' 단계가 봄.
"""
import ctypes
import errno
import math
import os
import sys
import traceback

from yesoncheck import mac_prefs

PREF_KEY = "h264_memory_cache"
PERCENTS = (0, 10, 20, 30, 40, 50)  # 0 = 끔
DEFAULT_PERCENT = 20
MODE_ENV = "YESONCHECK_MAC_H264_CACHE"
MAX_ENV_PERCENT = 50
LOG_PREFIX = "[H.264 메모리]"
SOURCE_PREFS = "prefs.json"
SOURCE_DEFAULT = "기본값"
SOURCE_DEFAULT_APPLE_SILICON = "기본값 — Apple Silicon"
ARM64_SYSCTL = "hw.optional.arm64"
TRANSLATED_SYSCTL = "sysctl.proc_translated"
LIBSYSTEM = "/usr/lib/libSystem.B.dylib"  # sysctlbyname이 든 라이브러리 — 절대 경로로 (모듈 설명)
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


_libc_cache = None


def _libc():
    """libSystem(LIBSYSTEM — 절대 경로, 이름 찾기 없음)의 sysctlbyname을 인자형·반환형과 함께 한 번만 묶음. 열지 못하면 OSError 그대로."""
    global _libc_cache
    if _libc_cache is None:
        libc = ctypes.CDLL(LIBSYSTEM, use_errno=True)
        libc.sysctlbyname.argtypes = [ctypes.c_char_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_size_t), ctypes.c_void_p, ctypes.c_size_t]
        libc.sysctlbyname.restype = ctypes.c_int
        _libc_cache = libc
    return _libc_cache


def read_sysctl_int(name):
    """sysctlbyname(name)의 정수 값. 그 이름이 없으면(ENOENT) None, 그 밖의 실패는 OSError. macOS 전용(부르는 쪽이 확인)."""
    libc = _libc()
    value = ctypes.c_int(0)
    size = ctypes.c_size_t(ctypes.sizeof(value))
    if libc.sysctlbyname(name.encode(), ctypes.byref(value), ctypes.byref(size), None, 0) != 0:
        err = ctypes.get_errno()
        if err == errno.ENOENT:
            return None
        raise OSError(err, f"sysctlbyname({name}): {os.strerror(err)}")
    return value.value


_sysctl_int = read_sysctl_int  # 시험이 이 이름을 바꿔치기함 (is_apple_silicon이 이 이름으로 부름)
_hardware_default = None  # (비율, 출처) — 한 프로세스에서 한 번만 판정(실패 기록도 한 번)


def forget_hardware_default():
    """판정 결과를 잊음(시험용)."""
    global _hardware_default
    _hardware_default = None


def is_apple_silicon():
    """이 Mac의 칩이 Apple Silicon인가 — hw.optional.arm64가 1이거나 sysctl.proc_translated가 1(Rosetta 아래의 Intel 빌드)이면 True, 두 이름이
    없으면(Intel Mac) False. 판정 실패(라이브러리를 열지 못함·sysctl 오류)는 예외 그대로 — 기본값(_detect_default)은 기록 뒤 20%, 실행 시험은
    실패로 적음. macOS 전용(부르는 쪽이 확인)."""
    return _sysctl_int(ARM64_SYSCTL) == 1 or _sysctl_int(TRANSLATED_SYSCTL) == 1


def _detect_default():
    if sys.platform != "darwin":
        return (DEFAULT_PERCENT, SOURCE_DEFAULT)
    try:
        arm64 = is_apple_silicon()
    except Exception as exc:
        traceback.print_exc()
        print(f"{LOG_PREFIX} Apple Silicon 판정 실패 — 기본값 {DEFAULT_PERCENT}% 그대로: {type(exc).__name__}: {exc}", flush=True)
        return (DEFAULT_PERCENT, SOURCE_DEFAULT)
    return (0, SOURCE_DEFAULT_APPLE_SILICON) if arm64 else (DEFAULT_PERCENT, SOURCE_DEFAULT)


def _default():
    global _hardware_default
    if _hardware_default is None:
        _hardware_default = _detect_default()
    return _hardware_default


def default_percent():
    """이 Mac의 기본 비율 — Apple Silicon 0(끔), 그 밖(Intel·판정 실패·macOS 아님) DEFAULT_PERCENT."""
    return _default()[0]


def default_source():
    """기본값일 때의 출처 글 — Apple Silicon은 SOURCE_DEFAULT_APPLE_SILICON, 그 밖은 SOURCE_DEFAULT."""
    return _default()[1]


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
    """저장된 비율 (키가 없을 때만 이 Mac의 기본값 default_percent() — 키가 있으면 판정하지 않음). PERCENTS 안의 정수(불리언 아님)가 아니면
    ValueError, 깨진 파일은 UserFileError 그대로."""
    prefs = mac_prefs.read_prefs(path or mac_prefs.prefs_path())
    value = prefs[PREF_KEY] if PREF_KEY in prefs else default_percent()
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
