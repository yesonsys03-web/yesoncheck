# -*- coding: utf-8 -*-
"""Mac 'QuickTime과 같은 색' 설정의 순수 규칙 — prefs 키·진단 토글·프로세스 상태·글 상수. Qt·PyObjC 없음.

왜: 같은 ProRes가 QuickTime Player와 이 앱에서 다른 색으로 보인다. 켜면 Mac의 ColorSync가 QuickTime과 같은 변환으로 그린다.
이 모듈은 그 켬/끔을 prefs.json에 두고(read_enabled·save_enabled), 진단 토글 YESONCHECK_MAC_COLOR(auto|on|off)가 덮는 규칙(effective)과,
이 창이 색 변환에 실패한 뒤의 상태(fail_session)를 가진다. 이 모듈은 Qt·PyObjC를 부르지 않는다 — Windows에서도 import되고 Qt 없이 시험한다
(색공간·LUT·GL 코드는 다른 모듈의 몫). 글 상수(메뉴 글의 글자 표 키·기록 머리·설정 창 제목·실패 글)도 순환 없이 가져다 쓰도록 여기 한 곳에 둔다.

설정 키 quicktime_color는 mac_prefs의 위치에 두며 hover_strip의 slider_thumbnails와 같은 규칙이다: 없으면 기본 켬(DEFAULT_ENABLED — 사용자 결정
2026-12-04, 그 전에는 끔), 깨진 파일은 UserFileError
(빈 값으로 치지 않아 다음 저장이 덮지 않음), 불리언이 아닌 값은 ValueError(값을 지어내지 않음). playback_decoder 키는 읽지도 쓰지도 지우지도 않는다.
"""

import hashlib
import os
import sys
import threading
import time
import traceback
from collections import OrderedDict
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, NamedTuple

from yesoncheck import mac_prefs

if TYPE_CHECKING:  # numpy는 형식 표시에만 — 이 모듈의 import를 가볍게 둔다
    import numpy as np

PREF_KEY = "quicktime_color"
DEFAULT_ENABLED = True  # 키가 없을 때 (사용자 결정 2026-12-04 — 기본 설정의 H.264도 Mac 디코더로 열려 드래그가 QuickTime 수준·같은 색)
COLOR_MODE_ENV = "YESONCHECK_MAC_COLOR"
COLOR_MODES = ("auto", "on", "off")
MENU_KEY = "settings.qt_color"  # 글자 표(ui_text)의 키들 — 화면의 글은 ui_text.text(키) (언어를 따름)
TIP_KEY = "settings.qt_color.tip"
SCOPE_TIP_KEY = "settings.qt_color.tip.scope"
ENV_TIP_KEYS = {"on": "settings.qt_color.env_tip.on", "off": "settings.qt_color.env_tip.off"}
NOT_GL_TIP_KEY = "settings.qt_color.not_gl"
FAILED_TIP_KEY = "settings.qt_color.failed"  # {reason} 자리 있음
WIPE_MIXED_TIP_KEY = "settings.qt_color.wipe_mixed"  # 한쪽만 변환할 수 있는 와이프라 양쪽 모두 변환 없이 그리는 동안 ④ 툴팁 끝에 붙는 줄
LOG_PREFIX = "[색]"
SETTINGS_TITLE = "QuickTime과 같은 색 설정"  # 시작 때 읽기 실패·메뉴의 저장 실패 알림 창 제목
FAILURE_LINE = "색 변환에 실패해 이 창은 색 변환 없이 그립니다 (설정 파일은 그대로)"
# 와이프의 한 면은 변환할 수 있고(네이티브) 다른 면은 없으면(RGB — 조건에 맞지 않는 H.264·ffmpeg 방식·HDR·시퀀스) 그 그림은 두 면 모두 변환 없이 — 상태가 바뀔 때 한 번씩 기록
WIPE_MIXED_LOG = f"{LOG_PREFIX} 와이프의 한쪽이 변환되지 않는 영상이라 양쪽 모두 변환 없이 그립니다"
WIPE_BOTH_LOG = f"{LOG_PREFIX} 와이프 양쪽 모두 변환함"
# 색이 켜진 창에서 변환이 걸리지 않는 영상을 열 때의 기록 한 줄 ({name} = 파일 이름 — player_color._color_note_opened)
UNCONVERTED_MOVIE_LOG = (f"{LOG_PREFIX} 변환 없음 — 네이티브가 아닌 영상(ffmpeg 방식·HDR·조건에 맞지 않는 H.264·그 밖의 코덱 — 변환은 "
                         "VideoToolbox로 연 ProRes·H.264만): {name}")
SOURCE_PREFS = "prefs.json"
SOURCE_DEFAULT = "기본값"
SOURCE_READ_FAILED = "prefs.json 읽기 실패 — 이 세션은 끔"
ENV_SOURCE_PREFIX = "환경 변수"

LUT_SIZE = 65  # 3D LUT 한 변의 격자 수 (65³, 16비트)
LUT_CACHE_SIZE = 8  # (색 기준, 모니터)마다 하나 — 프로세스 안 작은 LRU
LUT_WAIT_S = 10.0  # 미리 만들기가 도는 중일 때 get이 기다리는 최대 시간
# 태그가 없거나 709인 영상의 색 기준 — 두 값은 식별자(오류 글·캐시 열쇠)로 남은 예전 색공간 이름: 2026-12-08부터 공간은 이름 붙은
# kCGColorSpaceCoreMedia709(macOS 15부터만 있는 상수)가 아니라 같은 값을 내는 직접 만든 ICC(mac_colorsync.default_basis)
DEFAULT_BASIS_NAME = "kCGColorSpaceCoreMedia709"
DEFAULT_BASIS_KEY = "kCGColorSpaceCoreMedia709"
# HDR 모드로 켜진 외부 모니터에서는 기본 기준 영상을 QuickTime Player가 ITUR_709로 바꿈(2026-12-03 Digital Color Meter 실측 — screen_basis_key).
# 두 값은 식별자로 남은 예전 이름(캐시 열쇠·오류 글): 2026-12-08부터 그 기준의 공간은 이름 붙은 kCGColorSpaceITUR_709가 아니라 직접 만든
# '709 원색 + 감마 2.4' ICC(mac_colorsync.hdr_basis — 이름 붙은 공간은 링크 SDK 판에 따라 값이 달라 빌드한 앱에서 밝았음)
HDR_BASIS_NAME = "kCGColorSpaceITUR_709"
HDR_BASIS_KEY = "kCGColorSpaceITUR_709"
APPLE_VENDOR_ID = 0x610  # CGDisplayVendorNumber — Apple 제조 화면(내장·Studio Display·Pro Display XDR)은 재지 못해 지금 기준 그대로
HDR_RECHECK_S = 1.0  # 그리기가 모니터의 HDR 여부를 다시 조회하는 간격(초)
ICC_KEY = "CVImageBufferICCProfile"  # 형식 설명 확장의 열쇠들
PRIMARIES_KEY = "CVImageBufferColorPrimaries"
TRANSFER_KEY = "CVImageBufferTransferFunction"
VALUE_709 = "ITU_R_709_2"
PREBUILD_THREAD_NAME = "color-lut-prebuild"
PREBUILD_FAILED_LOG = f"{LOG_PREFIX} LUT 미리 만들기 실패"
PREBUILD_AFTER_FAILED_LOG = f"{LOG_PREFIX} LUT 미리 만들기 뒤 일 실패"

_preferred = (DEFAULT_ENABLED, SOURCE_DEFAULT)  # 프로세스 캐시 (켬/끔, 출처) — app이 시작 때 정하고 Settings 메뉴가 바꿈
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
    """저장된 켬/끔 (키가 없으면 DEFAULT_ENABLED). 불리언이 아니면 ValueError, 깨진 파일은 UserFileError 그대로 — 값을 지어내지 않음."""
    value = mac_prefs.read_prefs(path or mac_prefs.prefs_path()).get(PREF_KEY, DEFAULT_ENABLED)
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


class ColorConversionError(RuntimeError):
    """색 변환을 준비하지 못함 (LUT 미리 만들기 실패·시간 초과 등) — 호출자가 기록·오류 창으로 드러낸다."""


@dataclass(frozen=True)
class ColorBasis:
    """영상의 색 기준 — key(캐시 열쇠)·label(기록용)이 같으면 같은 기준. space는 ColorSync 색공간 객체(비교·표시에서 뺌)."""

    key: str
    label: str
    space: object = field(compare=False, repr=False)


def basis_choice(extensions: Mapping) -> str:
    """형식 설명 확장으로 색 기준을 어떻게 고를지 — "icc"(ICC 열쇠가 있음) | "default"(원색·전달이 없거나 둘 다 709)
    | "attachments"(그 밖의 태그 — 첨부로 색공간이 만들어지면 그것, 없으면 기본). 행렬(YCbCr)만 있는 것은 태그가 아님."""
    if ICC_KEY in extensions:
        return "icc"
    tagged = [extensions[key] for key in (PRIMARIES_KEY, TRANSFER_KEY) if key in extensions]
    if all(value == VALUE_709 for value in tagged):
        return "default"
    return "attachments"


def basis_key(name: str | None, icc: bytes | None) -> str:
    """색 기준의 캐시 열쇠 — 색공간 이름이 있으면 이름, 없으면 ICC 바이트의 해시. 둘 다 없으면 ValueError."""
    if name:
        return name
    if icc:
        return "ICC:" + hashlib.sha256(icc).hexdigest()[:16]
    raise ValueError("색 기준의 이름도 ICC 프로파일도 없습니다")


def hdr_video_display(builtin: bool, vendor: int, edr_potential: float, hdr_mode: bool | None = None) -> bool:
    """이 모니터에서 기본 기준 영상을 HDR 규칙(ITUR_709)으로 그릴지 — 외부(내장 아님)이고 Apple 제조가 아니고(vendor ≠ APPLE_VENDOR_ID)
    HDR 모드로 켜져 있을 때만 True. 'HDR 모드'는 둘 중 하나: NSScreen의 maximumPotentialExtendedDynamicRangeColorComponentValue > 1.0,
    또는 hdr_mode is True(비공개 CoreDisplay가 'HDR 지원이고 켜짐'이라고 함 — mac_colorsync.display_hdr_mode; False·None(알 수 없음)이면 EDR 값만).
    근거(2026-12-03, 이 Intel Mac·macOS 26.2, Digital Color Meter 'Display native values'): HDR 모드 LG(값 5.0)에서 QuickTime Player 값은
    ITUR_709 → 모니터 프로파일과 ±1, SDR DELL(1.0)·가상 모니터는 CoreMedia709와 0~1. EDR 값은 같은 모니터·같은 HDR 설정에서 1.0과 5.0을
    오감(2026-12-04 실측 — 1.0일 때 LG ProRes가 QuickTime보다 18~20 밝았음; QuickTime은 두 경우 모두 ITUR_709)이라 CoreDisplay를 더함.
    Apple 화면·HDR을 끈 LG는 재지 못함."""
    return not builtin and vendor != APPLE_VENDOR_ID and (edr_potential > 1.0 or hdr_mode is True)


def screen_basis_key(key: str, hdr: bool) -> str:
    """그 모니터에서 쓸 색 기준 열쇠 — HDR 모드 모니터(hdr_video_display)이고 기본 기준(DEFAULT_BASIS_KEY)이면 HDR_BASIS_KEY, 아니면 key 그대로
    (ICC·다른 태그의 기준은 HDR에서 어떻게 되는지 재지 못해 그대로)."""
    if hdr and key == DEFAULT_BASIS_KEY:
        return HDR_BASIS_KEY
    return key


class LutKey(NamedTuple):
    basis: str  # 색 기준의 열쇠 (basis_key·DEFAULT_BASIS_KEY)
    display: int  # 목적지 모니터 (CGDirectDisplayID)


class LutCache:
    """(색 기준, 모니터) → 3D LUT의 작은 LRU와 '앱 시작 때 미리 만들기' 한 번.

    잠금 하나가 사전·미리 만들기 표시를 지키고, 오래 걸리는 build()는 잠금 밖에서 돈다. 미리 만들기 스레드의 예외는 스레드 밖으로
    나가지 않고 prebuild_error에 두며 stderr에 기록하고, 다음 get이 ColorConversionError로 한 번 올린다. 스레드가 어떻게 끝나든
    (BaseException 포함) '끝남'이 알려져 기다리는 쪽이 영원히 막히지 않는다.
    """

    def __init__(self, capacity: int | None = None) -> None:
        self._capacity = capacity  # None이면 부를 때마다 LUT_CACHE_SIZE
        self._lock = threading.Lock()
        self._luts: OrderedDict = OrderedDict()
        self._done = threading.Event()  # 켜져 있으면 미리 만들기가 돌고 있지 않음
        self._done.set()
        self._generation = 0  # clear()가 올림 — 지워진 뒤 끝나는 옛 미리 만들기가 새 상태를 건드리지 않게
        self._thread: threading.Thread | None = None  # 지금(또는 마지막) 미리 만들기 스레드
        self._detached: set = set()  # clear()가 떼어 낸 채 아직 도는 스레드 — 이들의 put은 새 캐시에 넣지 않음
        # 띄운 미리 만들기 스레드 전부(떼어 낸 것·after를 도는 것 포함 — 끝난 것은 다음 start_prebuild가 걸러 냄): 앱이 끝날 때 join_prebuild가 기다림
        self._started: list = []
        self._error: BaseException | None = None
        self._error_pending = False  # 실패를 아직 get이 내보내지 않음

    @property
    def prebuild_error(self) -> BaseException | None:
        return self._error

    def prebuilding(self) -> bool:
        return not self._done.is_set()

    def put(self, key: LutKey, lut: "np.ndarray") -> None:
        """넣고 가장 최근으로. 넘치면 가장 오래 안 쓴 것부터 버림. clear()가 떼어 낸 옛 미리 만들기 스레드의 put은 무시(지난 캐시의 일)."""
        with self._lock:
            if threading.current_thread() in self._detached:
                return
            self._luts[key] = lut
            self._luts.move_to_end(key)
            limit = LUT_CACHE_SIZE if self._capacity is None else self._capacity
            while len(self._luts) > limit:
                self._luts.popitem(last=False)

    def get(self, key: LutKey, build: Callable[[], "np.ndarray"], wait_s: float | None = None) -> tuple["np.ndarray", float | None]:
        """(LUT, 지금 만든 ms) — 캐시에 있었으면 ms는 None. 미리 만들기가 도는 중이면 끝나기를 wait_s(None이면 LUT_WAIT_S)까지 기다리고
        넘으면 ColorConversionError. 미리 만들기가 실패했고 아직 안 내보냈으면 그 실패를 ColorConversionError로 한 번 올림. 그 밖엔 build()."""
        wait = LUT_WAIT_S if wait_s is None else wait_s
        deadline = time.monotonic() + wait
        while True:
            with self._lock:
                if key in self._luts:
                    self._luts.move_to_end(key)
                    return self._luts[key], None
                running = not self._done.is_set()
                done = self._done
                if not running and self._error_pending:
                    self._error_pending = False
                    error = self._error
                    raise ColorConversionError(f"LUT 미리 만들기가 실패했습니다: {error!r}") from error
            if not running:
                break
            if not done.wait(max(0.0, deadline - time.monotonic())):
                raise ColorConversionError(f"LUT 미리 만들기가 {wait}초 안에 끝나지 않았습니다")
        started = time.perf_counter()
        lut = build()
        ms = (time.perf_counter() - started) * 1000.0
        self.put(key, lut)
        return lut, ms

    def start_prebuild(self, job: Callable[["LutCache"], None], after: Callable[[], None] | None = None) -> threading.Thread:
        """job(self)을 데몬 스레드에서 부름. 스레드를 띄우기 전에 '도는 중'으로 표시해 그 사이의 get이 기다리게 한다. 이미 돌고 있으면 RuntimeError.
        after(있으면)는 '끝남'을 알린 **뒤** 같은 스레드에서 부름(get이 기다리지 않음 — 디코더 미리 깨우기), job이 실패해도 부름. after의 예외는
        PREBUILD_AFTER_FAILED_LOG + 트레이스백(stderr)으로 남기고 스레드 밖으로 내보내지 않음(prebuild_error는 job의 것 그대로).
        clear()가 떼어 낸 옛 스레드도 after를 돈다(캐시는 건드리지 않음)."""
        with self._lock:
            if not self._done.is_set():
                raise RuntimeError("LUT 미리 만들기가 이미 돌고 있습니다")
            self._done.clear()
            self._error = None
            self._error_pending = False
            generation, done = self._generation, self._done
            thread = self._thread = threading.Thread(
                target=self._run_prebuild, args=(job, generation, done, after), name=PREBUILD_THREAD_NAME, daemon=True)
            self._started = [old for old in self._started if old.is_alive()] + [thread]
        try:
            thread.start()
        except BaseException:
            done.set()  # 못 띄웠으면 기다리는 쪽을 풀고 그대로 올림
            raise
        return thread

    def _run_prebuild(self, job: Callable[["LutCache"], None], generation: int, done: threading.Event,
                      after: Callable[[], None] | None = None) -> None:
        try:
            job(self)
        except BaseException as error:  # 스레드 밖으로 내보내지 않음 — 기록하고 다음 get이 올린다
            with self._lock:
                if generation == self._generation:
                    self._error, self._error_pending = error, True
            sys.stderr.write(PREBUILD_FAILED_LOG + "\n" + "".join(traceback.format_exception(error)))
        finally:
            with self._lock:
                self._detached.discard(threading.current_thread())
            done.set()  # 어떻게 끝나든 기다리는 쪽을 푼다
        if after is None:
            return
        try:
            after()  # done 뒤 — get은 이것을 기다리지 않음
        except BaseException as error:  # 스레드 밖으로 내보내지 않음 — 크게 기록만
            sys.stderr.write(PREBUILD_AFTER_FAILED_LOG + "\n" + "".join(traceback.format_exception(error)))

    def join_prebuild(self, timeout_s: float) -> list[str]:
        """(앱이 끝날 때 — app.finish_native_threads) 띄운 미리 만들기 스레드(지금 것·clear()가 떼어 낸 것)가 after(디코더 미리 깨우기·H.264 배율)까지
        끝나기를 모두 합쳐 timeout_s초까지 기다리고, 그래도 살아 있는 스레드의 이름을 돌려줌(없으면 빈 목록). 인터프리터 정리가 시작된 뒤 이 스레드가
        PyObjC 호출 안에서 파이썬으로 되돌아오면 프로세스가 죽음(libdispatch abort — app.finish_native_threads)."""
        deadline = time.monotonic() + timeout_s
        with self._lock:
            threads = list(self._started)
        for thread in threads:
            if thread.is_alive():
                thread.join(max(0.0, deadline - time.monotonic()))
        return [thread.name for thread in threads if thread.is_alive()]

    def clear(self) -> None:
        """사전·실패 기록을 비움. 도는 미리 만들기가 있으면 기다리지 않고 떼어 냄 — 그 스레드는 끝나도 이 캐시를 바꾸지 않고, 기다리던 get은 풀린다."""
        with self._lock:
            self._luts.clear()
            self._error, self._error_pending = None, False
            self._generation += 1
            if not self._done.is_set():
                self._detached.add(self._thread)
                self._done.set()  # 기다리던 get을 풀고, 떼어 낸 스레드가 나중에 켜는 것은 이 옛 Event뿐
                self._done = threading.Event()
                self._done.set()


LUTS = LutCache()  # 프로세스에 하나 — reset_for_tests가 clear()


def reset_for_tests() -> None:
    """시험 앞뒤로 프로세스 상태를 처음으로 — 캐시 (False, 기본값), 실패 없음, LUT 캐시 비움(도는 미리 만들기는 기다리지 않고 떼어 냄).
    캐시는 앱의 처음 값(DEFAULT_ENABLED — 켬)이 아니라 끔: conftest의 YESONCHECK_MAC_COLOR=off 고정과 같은 뜻으로 기존 시험은 색이 꺼진 옛 길에서
    시작한다(색을 보는 시험이 켬). 앱의 기본값은 read_enabled·app.load_quicktime_color가 따름."""
    global _preferred, _failed
    _preferred = (False, SOURCE_DEFAULT)
    _failed = None
    LUTS.clear()
