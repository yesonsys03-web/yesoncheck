# -*- coding: utf-8 -*-
"""Mac 'QuickTime과 같은 색'의 PyObjC 쪽 — 영상의 색 기준(형식 설명 → 색공간), 모니터 조회, ColorSync 3D LUT 만들기, 앱 시작 때 미리 만들기.

규칙(어느 기준을 고를지·캐시 열쇠·LRU)은 mac_color(순수)에 있고 이 모듈은 그 규칙을 진짜 프레임워크에 잇는다. PyObjC(Quartz·CoreMedia)는
함수 안에서 mac_pyobjc.prefetch("mac_colorsync")로만 얻는다(_pyobjc) — 네이티브 캡처와 같은 import 잠금(두 스레드의 첫 동시 import가 멈춘
일이 있음, 첫 이름 찾기도 스레드 안전하지 않아 이 모듈이 쓰는 이름을 그 잠금 아래 미리 찾음 — mac_pyobjc.PYOBJC_NAMES)을 쓰고,
이 모듈 자체는 PyObjC 없는 Windows에서도 import된다(모듈 수준에서는 mac_native_source도 부르지 않음 — 순환과 cv2 import를 피함).

실측(2026-12-03, 이 Intel Mac·macOS 26.2·PyObjC 12.2.2): 공장 클립의 태그 없음·709 태그는 CoreMedia709, ICC sRGB 확장은 이름 있는
kCGColorSpaceSRGB, P3 원색 + 709 전달은 이름 없는 공간(ICC 608바이트), 깨진 ICC는 None. 화면 밖 점의 CGGetDisplaysWithPoint는 오류 0·0개.

QuickTime Player가 쓰는 기준(2026-12-03 Digital Color Meter 'Display native values'로 잼 — 화면 캡처 API는 HDR 모드 모니터 위의 영상 레이어를
SDR로 다시 합성한 값을 줘서 쓰지 않음): SDR 모니터(DELL·가상 모니터)에서는 기본 기준 영상이 CoreMedia709 → 모니터 프로파일과 0~1,
HDR 모드로 켜진 외부 모니터(LG HDR 5K)에서는 ITUR_709 → 모니터 프로파일과 ±1(CoreMedia709면 최대 21 차이). 그래서 기본 기준은 모니터의
HDR 여부(display_hdr — 규칙은 mac_color.hdr_video_display·screen_basis_key)에 따라 default_basis 또는 hdr_basis.

두 기준 모두 이름 붙은 색공간이 아니라 직접 만든 ICC(icc_profile, 2026-12-08) — 이 모듈은 kCGColorSpaceCoreMedia709·kCGColorSpaceITUR_709를
찾지 않음. default_basis: 그 상수는 macOS 15부터만 있어(SDK의 CGColorSpace.h: API_AVAILABLE(macos(15.0))) 앱이 지원하는 12.3~14에서는
mac_pyobjc 묶음의 미리 찾기에서 AttributeError — 2.3.0의 색 변환과 창을 옮길 때의 모니터 조회가 모두 그렇게 죽었음(사용자 보고, macOS 12~14 실기
확인은 아직). 같은 값을 내는 ICC로 바꿈(DEFAULT_BASIS_GAMMA·DEFAULT_TOE_SLOPE의 실측).
hdr_basis는 이름 붙은 kCGColorSpaceITUR_709가 아니라 직접 만든 ICC(709 원색·D65·순수 감마 2.4 — icc_profile, 2026-12-08): ColorSync가 그
이름을 프로세스 실행 파일이 링크된 SDK 판에 따라 다르게 바꿈(2026-12-08 이 Intel Mac 실측 — SDK 15 이상인 개발용 파이썬은 회색 8·16·32·64·
128·192 → 1·4·20·53·121·189로 순수 감마 2.4 = 위 QuickTime 값, SDK 14.5인 빌드한 앱(PyInstaller 부트로더)은 20·31·48·79·140·198로 QuickTime보다
최대 28~29 밝음; 2.3.0부터의 빌드 앱이 그랬음). ICC로 만든 공간은 두 프로세스에서 같은 값(순수 감마 2.4). CoreMedia709·sRGB는 SDK와 무관했음.
그 대조는 tests/test_hdr_basis_sdk.py(SDK 14.5로 표기한 파이썬 사본)와 빌드한 앱의 smoke_test.hdr_basis_matches.
"""

import ctypes
import sys
import threading
import time

import numpy as np

from yesoncheck import icc_profile
from yesoncheck.mac_color import (
    DEFAULT_BASIS_KEY, DEFAULT_BASIS_NAME, HDR_BASIS_KEY, HDR_BASIS_NAME, LOG_PREFIX, LUT_SIZE, ColorBasis, ColorConversionError, LutCache, LutKey,
    basis_choice, basis_key, hdr_video_display,
)

DEFAULT_LABEL = "CoreMedia709"  # 기록 줄의 이름 — 식별자로 남은 것, 공간은 직접 만든 ICC (default_basis)
# 기본 기준: 이름 붙은 kCGColorSpaceCoreMedia709의 ICC(이 Mac, macOS 26.2 — v2.1, 660바이트)는 rTRC가 curv 1칸 0x01F6(u8Fixed8) = 502/256
# = 1.9609375이고, ColorSync는 그 curv를 검정 가까이에서 직선 X/16으로 그림(2026-12-08 실측 — 기울기 16이면 이름 붙은 공간과 sRGB·두 모니터 모두
# 차 0, 15·17은 1~2, 직선 없으면 3~4). 그 둘을 para 함수 3으로 적음(icc_profile.parametric_gamma — ColorSync가 스스로 넣는 직선에 기대지 않음).
DEFAULT_BASIS_GAMMA = 502 / 256
DEFAULT_TOE_SLOPE = 16
DEFAULT_ICC_DESCRIPTION = "YesonCheck Rec. 709 gamma 1.961"
HDR_LABEL = "ITUR_709"  # 기록 줄의 이름 — 예전 이름이 남은 것, 공간은 709 원색 + 감마 2.4 ICC (hdr_basis)
HDR_BASIS_GAMMA = 2.4  # HDR 기준의 순수 감마 — SDK 15 이상 프로세스의 ITUR_709·QuickTime Player의 HDR 모드 모니터 값과 같음 (모듈 설명)
HDR_ICC_DESCRIPTION = "YesonCheck Rec. 709 gamma 2.4"
NAME_PREFIX = "kCGColorSpace"  # 이름표에서 떼는 머리 (kCGColorSpaceSRGB → SRGB)
MAX_DISPLAYS = 32  # CGGetOnlineDisplayList에 줄 칸 수
COREDISPLAY_FRAMEWORK = "/System/Library/Frameworks/CoreDisplay.framework/CoreDisplay"  # 비공개 HDR 모드 조회를 ctypes로 (display_hdr_mode)
HDR_MODE_UNAVAILABLE_LOG = f"{LOG_PREFIX} CoreDisplay의 HDR 조회를 쓸 수 없어 EDR 값만으로 판정합니다"
_HDR_MODE_LOCK = threading.Lock()
_HDR_MODE_FUNCTIONS = None  # (SupportsHDRMode, IsHDRModeEnabled) — _hdr_mode_functions가 처음 부를 때 묶음
_HDR_MODE_FAILURE = None  # 묶지 못한 사유 — 기록에 한 번 찍은 뒤 다시 열어 보지 않음


def _pyobjc():
    """{모듈 이름: 모듈}(Quartz·CoreMedia·AppKit) — mac_pyobjc.prefetch("mac_colorsync"): 처음에만 네이티브 캡처와 같은 import 잠금
    아래에서 불러오고 이 모듈이 쓰는 이름을 미리 찾음(PyObjC의 첫 이름 찾기는 스레드 안전하지 않음 — 모듈 설명), 그 뒤는 잠금 없이."""
    from yesoncheck import mac_pyobjc  # 늦게 — 모듈 설명

    return mac_pyobjc.prefetch("mac_colorsync")


def _quartz():
    return _pyobjc()["Quartz"]


def _space_from_icc(data: bytes, what: str) -> object:
    Q = _quartz()  # noqa: N806
    space = Q.CGColorSpaceCreateWithICCData(Q.CFDataCreate(None, data, len(data)))
    if space is None:
        raise ColorConversionError(f"{what}(ICC {len(data)}바이트)을 CGColorSpaceCreateWithICCData로 만들지 못했습니다")
    return space


def default_icc() -> bytes:
    """default_basis의 ICC 바이트 — BT.709 원색·D65·감마 DEFAULT_BASIS_GAMMA·검정 가까이 직선 X/DEFAULT_TOE_SLOPE (icc_profile)."""
    return icc_profile.matrix_trc_profile(DEFAULT_ICC_DESCRIPTION, icc_profile.BT709_PRIMARIES_XY, icc_profile.D65_XY,
                                          DEFAULT_BASIS_GAMMA, linear_toe_slope=DEFAULT_TOE_SLOPE)


def default_basis() -> ColorBasis:
    """태그 없음·709 영상의 색 기준 — SDR 모니터에서 QuickTime Player가 쓰는 기준(2026-12-03 Digital Color Meter 실측 — 그때는 이름 붙은
    kCGColorSpaceCoreMedia709; HDR 모드 외부 모니터는 hdr_basis). 공간은 그것과 같은 값을 내는 직접 만든 ICC(default_icc — 모듈 설명): 그 이름의
    상수는 macOS 15부터만 있어(CGColorSpace.h: API_AVAILABLE(macos(15.0))) 12~14에서는 찾는 순간 AttributeError였음. 열쇠·라벨
    (DEFAULT_BASIS_KEY·CoreMedia709)은 식별자로 남김. 만들지 못하면 ColorConversionError."""
    return ColorBasis(DEFAULT_BASIS_KEY, DEFAULT_LABEL, _space_from_icc(default_icc(), f"기본 색 기준(열쇠 {DEFAULT_BASIS_NAME})"))


def hdr_icc() -> bytes:
    """hdr_basis의 ICC 바이트 — BT.709 원색·D65·순수 감마 HDR_BASIS_GAMMA (icc_profile — 숫자에서 직접 만듦)."""
    return icc_profile.matrix_trc_profile(HDR_ICC_DESCRIPTION, icc_profile.BT709_PRIMARIES_XY, icc_profile.D65_XY, HDR_BASIS_GAMMA)


def hdr_basis() -> ColorBasis:
    """HDR 모드로 켜진 외부 모니터에서 기본 기준 영상의 색 기준 — 709 원색 + 순수 감마 2.4의 ICC 공간(hdr_icc, 모듈 설명). 열쇠·기록 글
    (HDR_BASIS_KEY·HDR_LABEL)의 'ITUR_709'는 예전 이름이 남은 것(캐시 열쇠·기록 줄을 바꾸지 않으려고). 만들지 못하면 ColorConversionError —
    이름 붙은 kCGColorSpaceITUR_709로 넘어가지 않음(그 이름은 링크 SDK에 따라 값이 달라짐)."""
    return ColorBasis(HDR_BASIS_KEY, HDR_LABEL,
                      _space_from_icc(hdr_icc(), f"HDR 기준 색공간(열쇠 {HDR_BASIS_NAME} — 709 원색·감마 {HDR_BASIS_GAMMA})"))


def srgb_space() -> object:
    """이름 붙은 sRGB 색공간(kCGColorSpaceSRGB) — 모니터에 기대지 않는 대조의 목적지(smoke_test.hdr_basis_matches). None이면 ColorConversionError."""
    Q = _quartz()  # noqa: N806
    space = Q.CGColorSpaceCreateWithName(Q.kCGColorSpaceSRGB)
    if space is None:
        raise ColorConversionError("색공간 kCGColorSpaceSRGB를 만들지 못했습니다")
    return space


def convert_colors(src_space, dst_space, colours) -> list[tuple[int, int, int]]:
    """8비트 (r, g, b)들을 src 공간에서 dst 공간으로 ColorSync가 바꾼 8비트 값 — build_lut와 같은 방법(한 줄 그림을 보간 없이·복사 혼합으로
    그림, CFDataCreate + CGDataProviderCreateWithCFData, 결과는 memoryview — build_lut의 메모리 설명). 대조용(smoke_test) — 그리기 길은 쓰지 않음.
    만들지 못하면 ColorConversionError."""
    Q = _quartz()  # noqa: N806
    n = len(colours)
    data = bytes(v for r, g, b in colours for v in (r, g, b, 255))
    provider = Q.CGDataProviderCreateWithCFData(Q.CFDataCreate(None, data, len(data)))
    image = Q.CGImageCreate(n, 1, 8, 32, n * 4, src_space, Q.kCGImageAlphaNoneSkipLast, provider, None, False, Q.kCGRenderingIntentDefault)
    if image is None:
        raise ColorConversionError(f"대조 그림(CGImageCreate)을 만들지 못했습니다 — 원본 공간 {src_space}")
    ctx = Q.CGBitmapContextCreate(None, n, 1, 8, n * 4, dst_space, Q.kCGImageAlphaNoneSkipLast)
    if ctx is None:
        raise ColorConversionError(f"대조 비트맵 컨텍스트(CGBitmapContextCreate)를 만들지 못했습니다 — 목적지 공간 {dst_space}")
    Q.CGContextSetInterpolationQuality(ctx, Q.kCGInterpolationNone)
    Q.CGContextSetBlendMode(ctx, Q.kCGBlendModeCopy)
    Q.CGContextDrawImage(ctx, ((0, 0), (n, 1)), image)
    out = Q.CGBitmapContextCreateImage(ctx)
    if out is None:
        raise ColorConversionError("대조 결과 그림(CGBitmapContextCreateImage)을 만들지 못했습니다")
    raw = memoryview(Q.CGDataProviderCopyData(Q.CGImageGetDataProvider(out)))
    return [(raw[4 * i], raw[4 * i + 1], raw[4 * i + 2]) for i in range(n)]


def basis_from_format_description(fd) -> ColorBasis:
    """형식 설명(CMFormatDescription)의 확장 → 색 기준 (스펙 §5.3 — 프레임 첨부가 아니라 형식 확장). 규칙은 mac_color.basis_choice:
    "default"면 기본, 아니면 CVImageBufferCreateColorSpaceFromAttachments — ICC인데 공간이 안 나오면 ColorConversionError(기본으로 삼키지 않음),
    그 밖의 태그인데 안 나오면 기본(QuickTime도 macOS 추정 CoreMedia709).
    첨부가 준 공간의 이름이 두 기준의 이름(HDR_BASIS_NAME·DEFAULT_BASIS_NAME)이면 그 이름 붙은 공간 대신 직접 만든 기준(hdr_basis·default_basis)을 줌
    (2026-12-08): 열쇠가 기준의 열쇠와 같은 글자라 그대로 두면 한 열쇠에 공간이 둘(LUT 캐시는 먼저 만든 쪽을 둠)이고, 이름 붙은 ITUR_709는 빌드한
    앱(SDK 14.5)에서 밝게 바뀜(회색 8·32·128 → sRGB 20·48·140, 만든 기준은 1·20·121). 이 Mac(macOS 26.2)에서 첨부가 그 이름을 주는 꼴은 ICC가 그 공간의
    바이트인 파일과 709/709 태그(basis_choice가 첨부 전에 기본으로 보냄)뿐 — 원색만·전달만 적힌 꼴은 None(→ 기본)."""
    modules = _pyobjc()
    Q, CM = modules["Quartz"], modules["CoreMedia"]  # noqa: N806
    extensions = CM.CMFormatDescriptionGetExtensions(fd) or {}
    choice = basis_choice(extensions)
    if choice == "default":
        return default_basis()
    space = Q.CVImageBufferCreateColorSpaceFromAttachments(extensions)
    if space is None:
        if choice == "icc":
            raise ColorConversionError("형식 설명의 ICC 프로파일로 색공간을 만들지 못했습니다 (CVImageBufferCreateColorSpaceFromAttachments가 None)")
        return default_basis()
    name = Q.CGColorSpaceCopyName(space)
    if name == HDR_BASIS_NAME:
        return hdr_basis()
    if name == DEFAULT_BASIS_NAME:
        return default_basis()
    icc = Q.CGColorSpaceCopyICCData(space)
    icc = bytes(icc) if icc is not None else None
    try:
        key = basis_key(name, icc)
    except ValueError as exc:
        raise ColorConversionError(f"형식 설명에서 만든 색공간을 알아볼 수 없습니다: {space}") from exc
    label = name[len(NAME_PREFIX):] if name and name.startswith(NAME_PREFIX) else (name or f"ICC {len(icc)}바이트")
    return ColorBasis(key, label, space)


def display_at(x: float, y: float) -> int | None:
    """전역 좌표(점) (x, y)가 놓인 모니터의 CGDirectDisplayID — 어느 모니터 위도 아니면 None. 오류 코드 ≠ 0이면 ColorConversionError."""
    Q = _quartz()  # noqa: N806
    err, ids, count = Q.CGGetDisplaysWithPoint((x, y), 1, None, None)
    if err != 0:
        raise ColorConversionError(f"CGGetDisplaysWithPoint 실패 (CGError {err}) — 좌표 {x}, {y}")
    return int(ids[0]) if count else None


def main_display() -> int:
    return int(_quartz().CGMainDisplayID())


def online_displays() -> list[int]:
    """켜져 있는 모니터 — 주 모니터가 맨 앞. 오류 코드 ≠ 0이면 ColorConversionError."""
    Q = _quartz()  # noqa: N806
    err, ids, count = Q.CGGetOnlineDisplayList(MAX_DISPLAYS, None, None)
    if err != 0:
        raise ColorConversionError(f"CGGetOnlineDisplayList 실패 (CGError {err})")
    main = main_display()
    displays = [int(d) for d in ids[:count]]
    return [main] + [d for d in displays if d != main] if main in displays else displays


def _hdr_mode_functions():
    """CoreDisplay.framework의 CoreDisplay_Display_SupportsHDRMode·CoreDisplay_Display_IsHDRModeEnabled(uint32 → bool)를 ctypes로 묶은 짝 —
    처음 부를 때만 잠금 아래 한 번 묶고(GUI 그리기 길과 LUT 미리 만들기 스레드 양쪽에서 불림), 그 뒤는 잠금 없이 묶은 값을 읽음.
    프레임워크를 열지 못하거나(OSError) 기호가 없으면(AttributeError) None — 사유를 stderr에 한 줄로 프로세스에 한 번 찍고 다시 열어 보지
    않음(조용하지 않게, 1초마다 쌓이지 않게). 그 밖의 예외는 그대로 올림. ctypes라 mac_pyobjc 묶음과 무관(PyObjC 이름 찾기 없음)."""
    global _HDR_MODE_FUNCTIONS, _HDR_MODE_FAILURE
    functions = _HDR_MODE_FUNCTIONS
    if functions is not None or _HDR_MODE_FAILURE is not None:
        return functions
    with _HDR_MODE_LOCK:
        if _HDR_MODE_FUNCTIONS is None and _HDR_MODE_FAILURE is None:
            try:
                library = ctypes.CDLL(COREDISPLAY_FRAMEWORK)
                pair = (library.CoreDisplay_Display_SupportsHDRMode, library.CoreDisplay_Display_IsHDRModeEnabled)
            except (OSError, AttributeError) as exc:
                _HDR_MODE_FAILURE = f"{type(exc).__name__}: {exc}"
                print(f"{HDR_MODE_UNAVAILABLE_LOG} — {_HDR_MODE_FAILURE}", file=sys.stderr, flush=True)
            else:
                for function in pair:
                    function.restype = ctypes.c_bool
                    function.argtypes = [ctypes.c_uint32]
                _HDR_MODE_FUNCTIONS = pair
        return _HDR_MODE_FUNCTIONS


def display_hdr_mode(display: int) -> bool | None:
    """비공개 CoreDisplay가 그 모니터(CGDirectDisplayID)를 'HDR 모드 지원이고 켜짐'으로 보는지 — 둘 다면 True, 아니면 False(DELL 같은 SDR
    모니터는 켜짐에 True를 주지만 지원이 False라 뜻 없음), 쓸 수 없으면 None(_hdr_mode_functions — 기록 한 번). EDR 잠재값이 같은
    HDR 설정에서 1.0과 5.0을 오가서(2026-12-04 실측) display_hdr가 이 값을 함께 봄. 한계: 'HDR을 끈 HDR 모니터'에서 QuickTime이 무엇을 쓰는지는 재지 못함."""
    functions = _hdr_mode_functions()
    if functions is None:
        return None
    supports, enabled = functions
    return bool(supports(display)) and bool(enabled(display))


def display_hdr(display: int) -> bool | None:
    """그 모니터(CGDirectDisplayID)에서 기본 기준 영상을 HDR 규칙으로 그릴지 — 그 모니터의 NSScreen(deviceDescription의 NSScreenNumber가 같은 것)의
    maximumPotentialExtendedDynamicRangeColorComponentValue·CGDisplayIsBuiltin·CGDisplayVendorNumber와 display_hdr_mode(CoreDisplay — EDR 값이
    같은 설정에서 1.0과 5.0을 오가서) → mac_color.hdr_video_display.
    그 모니터의 NSScreen이 없으면(막 뽑힘·미러) None — 값을 지어내지 않음(부른 쪽이 정함). AppKit도 Quartz와 함께 _pyobjc()로(같은
    import 잠금 아래 불러오고 이름을 미리 찾음). 뒤 스레드에서도 읽힘(이 Mac 실측 — prebuild_default)."""
    modules = _pyobjc()
    Q, AppKit = modules["Quartz"], modules["AppKit"]  # noqa: N806
    for screen in AppKit.NSScreen.screens() or ():
        number = screen.deviceDescription().get("NSScreenNumber")
        if number is not None and int(number) == display:
            return hdr_video_display(bool(Q.CGDisplayIsBuiltin(display)), int(Q.CGDisplayVendorNumber(display)),
                                     float(screen.maximumPotentialExtendedDynamicRangeColorComponentValue()),
                                     hdr_mode=display_hdr_mode(display))
    return None


def display_space(display: int) -> object:
    """모니터의 색공간(CGDisplayCopyColorSpace) — 목적지. None이면 ColorConversionError."""
    space = _quartz().CGDisplayCopyColorSpace(display)
    if space is None:
        raise ColorConversionError(f"모니터 {display}의 색공간을 얻지 못했습니다 (CGDisplayCopyColorSpace가 None)")
    return space


def build_lut(src_space, dst_space, n: int = LUT_SIZE) -> np.ndarray:
    """(n, n, n, 3) uint16 3D LUT — 축 B, G, R(R이 가장 빠름 = 3D 텍스처의 s·t·r 차례), 값은 src 공간의 격자 색을 ColorSync가 dst 공간으로
    바꾼 것. 11월 시험판(qt_color.build_lut)의 방법 그대로: 격자 그림을 src 공간의 16비트 CGImage로 만들어 dst 공간의 비트맵 컨텍스트에
    보간 없이·복사 혼합으로 그림 — 이 ColorSync 변환(기준 → 모니터 프로파일)의 값이 QuickTime Player의 화면 값과 0~1(SDR DELL·CoreMedia709)·±1(HDR
    모드 LG·ITUR_709) — 2026-12-03 Digital Color Meter 실측, 32면(바꾸지 말 것; 11-05의 'LG에서 최대 1레벨'은 화면 캡처 대조라 HDR 모드 LG에서는
    화면 값이 아니었음 — 모듈 설명). 만들지 못하면 ColorConversionError.

    메모리(2026-12-03 실측 — PyObjC 12.2.2): 시험판은 부를 때마다 약 5~6.5MB를 끝없이 남겼다. ① CGDataProviderCreateWithData는 넘긴 파이썬 버퍼의
    참조를 하나 더 쥔 채 제공자가 사라져도 놓지 않음(격자 bytes 2.2MB가 남음) → 격자는 CFDataCreate로 CF가 복사해 쥐게 하고
    CGDataProviderCreateWithCFData로 넘김(제공자가 놓이면 CFData도 놓임). ② 결과를 bytes(NSData)로 읽으면 PyObjC의 NSData.__bytes__
    (= bytes(self.bytes()))가 부를 때마다 네이티브 메모리를 남김(retain count로는 안 보임) → memoryview(NSData)로 버퍼를 직접 읽고
    마지막 .copy()가 떼어 냄. 바이트는 시험판과 같음(두 모니터 대조). 이 둘을 bytes·CreateWithData로 되돌리지 말 것.
    고친 뒤에도 남는 것: CoreGraphics가 색 변환한 그림을 자기 캐시에 두어, 새 격자 그림을 그릴 때마다 처음 40번 안팎까지 RSS가 늘다가
    약 150~190MB에서 멈춤(240번에도 그대로 — 새는 것이 아니라 상한이 있는 캐시; 앱은 LUT를 프로세스에 몇 번만 만듦)."""
    Q = _quartz()  # noqa: N806
    level = np.round(np.arange(n) * 65535.0 / (n - 1)).astype(np.uint16)
    b, g, r = np.meshgrid(level, level, level, indexing="ij")
    grid = np.stack([r, g, b, np.full_like(r, 65535)], axis=-1).reshape(n, n * n, 4).astype("<u2")
    w, h = n * n, n
    info = Q.kCGImageAlphaNoneSkipLast | Q.kCGBitmapByteOrder16Little
    data = grid.tobytes()
    provider = Q.CGDataProviderCreateWithCFData(Q.CFDataCreate(None, data, len(data)))  # 위 ①
    image = Q.CGImageCreate(w, h, 16, 64, w * 8, src_space, info, provider, None, False, Q.kCGRenderingIntentDefault)
    if image is None:
        raise ColorConversionError(f"LUT 격자 그림(CGImageCreate)을 만들지 못했습니다 — 원본 공간 {src_space}")
    ctx = Q.CGBitmapContextCreate(None, w, h, 16, w * 8, dst_space, info)
    if ctx is None:
        raise ColorConversionError(f"LUT 비트맵 컨텍스트(CGBitmapContextCreate)를 만들지 못했습니다 — 목적지 공간 {dst_space}")
    Q.CGContextSetInterpolationQuality(ctx, Q.kCGInterpolationNone)
    Q.CGContextSetBlendMode(ctx, Q.kCGBlendModeCopy)
    Q.CGContextDrawImage(ctx, ((0, 0), (w, h)), image)
    out = Q.CGBitmapContextCreateImage(ctx)
    if out is None:
        raise ColorConversionError("LUT 결과 그림(CGBitmapContextCreateImage)을 만들지 못했습니다")
    raw = memoryview(Q.CGDataProviderCopyData(Q.CGImageGetDataProvider(out)))  # 위 ② — 뷰가 CFData를 쥠, 끝의 copy()가 떼어 냄
    stride = Q.CGImageGetBytesPerRow(out)
    arr = np.frombuffer(raw, "<u2").reshape(h, stride // 2)[:, :w * 4].reshape(n, n, n, 4)
    return arr[..., :3].copy()


def prebuild_default(cache: LutCache) -> None:
    """(미리 만들기 스레드 — LutCache.start_prebuild) 켜져 있는 모니터마다 기본 기준 영상의 LUT를 cache에 넣고 기록 — HDR 모드 모니터
    (display_hdr가 True)는 hdr_basis(709 원색 + 감마 2.4 ICC — 기록 글 ITUR_709), 그 밖(False·None)은 default_basis(CoreMedia709); 열쇠는 그 기준의 열쇠.
    예외는 그대로 올림 — LutCache가 받아 기록하고 다음 get이 ColorConversionError로 올린다."""
    started = time.perf_counter()
    default = default_basis()
    displays = online_displays()
    for display in displays:
        basis = hdr_basis() if display_hdr(display) else default
        t = time.perf_counter()
        cache.put(LutKey(basis.key, display), build_lut(basis.space, display_space(display)))
        print(f"{LOG_PREFIX} LUT 만듦: {basis.label} → 모니터 {display} {(time.perf_counter() - t) * 1000:.0f}ms", flush=True)
    print(f"{LOG_PREFIX} LUT 미리 만들기 끝: 모니터 {len(displays)}개 {(time.perf_counter() - started) * 1000:.0f}ms", flush=True)
