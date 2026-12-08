"""색 기준·모니터·LUT의 PyObjC 쪽 (yesoncheck/mac_colorsync.py): 진짜 ColorSync·CoreVideo로 본다 (mock 없음).

첫 시험(모듈이 PyObjC 없이 import됨)은 어느 플랫폼에서나 돌고, 나머지는 Quartz(PyObjC)가 있는 곳(이 Mac·두 Mac CI job)에서만 —
Windows CI는 importorskip으로 건너뛴다.
"""

import gc
import subprocess
import sys
import tracemalloc
from types import SimpleNamespace

import numpy as np
import pytest

from yesoncheck import mac_color


def test_module_imports_without_pyobjc():
    """깨지는 변경: mac_colorsync가 모듈 수준에서 Quartz·objc·CoreMedia(또는 그것을 부르는 mac_native_source의 _pyobjc)를 부름 —
    Windows에서 import가 깨지고, 끈 상태의 앱도 PyObjC를 불러옴."""
    code = ("import sys, yesoncheck.mac_colorsync; "
            "print(sorted(m for m in ('Quartz', 'objc', 'CoreMedia') if m in sys.modules))")
    assert subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout.strip() == "[]"


Quartz = pytest.importorskip("Quartz", reason="PyObjC 없음 — ColorSync 시험은 Mac lock을 설치한 환경(두 Mac CI job)에서")

from tests import prores_clips  # noqa: E402
from yesoncheck import icc_profile, mac_colorsync  # noqa: E402

GRID_BYTES = 65 * 65 * 65 * 4 * 2  # 격자 그림 한 장 (RGBX 16비트) — 2.2MB


def test_extension_key_names_match_corevideo():
    """깨지는 변경: mac_color의 열쇠 글자가 CoreVideo 상수와 달라 basis_choice가 태그를 못 봄."""
    assert (mac_color.ICC_KEY, mac_color.PRIMARIES_KEY, mac_color.TRANSFER_KEY, mac_color.VALUE_709) == (
        Quartz.kCVImageBufferICCProfileKey, Quartz.kCVImageBufferColorPrimariesKey,
        Quartz.kCVImageBufferTransferFunctionKey, Quartz.kCVImageBufferColorPrimaries_ITU_R_709_2)


def test_default_basis_is_a_generated_icc_space_keyed_coremedia709():
    basis = mac_colorsync.default_basis()
    assert basis.key == mac_color.DEFAULT_BASIS_KEY and basis.label == "CoreMedia709"
    # 2026-12-08: 이름 붙은 kCGColorSpaceCoreMedia709(macOS 15부터만 있음)가 아니라 직접 만든 ICC 공간 (이름은 열쇠에만 남음)
    assert Quartz.CGColorSpaceCopyName(basis.space) is None
    assert bytes(Quartz.CGColorSpaceCopyICCData(basis.space)) == mac_colorsync.default_icc() == icc_profile.matrix_trc_profile(
        mac_colorsync.DEFAULT_ICC_DESCRIPTION, icc_profile.BT709_PRIMARIES_XY, icc_profile.D65_XY, 502 / 256, linear_toe_slope=16)


def test_build_lut_shape_and_identity_when_spaces_match():
    """깨지는 변경: 축 차례(B, G, R — R이 가장 빠름)가 뒤바뀜·격자 값 계산·행 간격(stride)을 무시한 reshape·dtype."""
    srgb = Quartz.CGColorSpaceCreateWithName(Quartz.kCGColorSpaceSRGB)
    lut = mac_colorsync.build_lut(srgb, srgb)
    assert lut.shape == (65, 65, 65, 3) and lut.dtype == np.uint16
    grid = np.round(np.arange(65) * 65535.0 / 64)
    assert np.abs(lut[0, 0, :, 0].astype(int) - grid).max() <= 257  # R축: 8비트 1레벨 안
    assert np.abs(lut[:, 0, 0, 2].astype(int) - grid).max() <= 257  # B축
    assert np.abs(lut[0, :, 0, 1].astype(int) - grid).max() <= 257  # G축
    assert lut[0, 0, 64, 1] <= 257 and lut[0, 0, 64, 2] <= 257  # 빨강 끝에는 G·B가 없음 (채널이 섞이지 않음)


def test_build_lut_keeps_no_python_buffer():
    """깨지는 변경: 격자 바이트를 CGDataProviderCreateWithData에 넘김 — PyObjC 12.2.2의 이 함수는 넘긴 파이썬 버퍼의 참조를 하나
    더 쥔 채 놓지 않아(제공자가 사라진 뒤에도 refcount +1, 이 Mac 실측) 부를 때마다 격자 bytes(2.2MB)가 남음. 파이썬 할당만 세는
    tracemalloc이라 결정적: 고치기 전 5번에 +11.0MB, 고친 뒤 +0.0MB."""
    srgb = Quartz.CGColorSpaceCreateWithName(Quartz.kCGColorSpaceSRGB)
    mac_colorsync.build_lut(srgb, srgb)  # 첫 호출의 일회성 할당(캐시·import)을 재기 전에
    gc.collect()
    tracemalloc.start()
    try:
        before = tracemalloc.get_traced_memory()[0]
        for _ in range(5):
            mac_colorsync.build_lut(srgb, srgb)
        gc.collect()
        grown = tracemalloc.get_traced_memory()[0] - before
    finally:
        tracemalloc.stop()
    assert grown < GRID_BYTES // 2, f"build_lut 5번에 파이썬 메모리 {grown / 1e6:.1f}MB가 남음"


def test_build_lut_does_not_grow_process_memory():
    """깨지는 변경: 위의 제공자 + 결과를 bytes(NSData)로 읽음 — PyObjC의 NSData.__bytes__(= bytes(self.bytes()))가 부를 때마다
    네이티브 메모리를 남김(retain count·tracemalloc으로는 안 보이고 RSS로만). 고치기 전은 한 번에 약 4.5MB씩 끝없이(이 Mac 240번에
    +1.2GB), 고친 뒤는 CoreGraphics의 색 변환 캐시가 처음 수십 번 동안 차오르다(약 170MB) 멈춤 — 그래서 먼저 60번 불러 캐시를 채운 뒤
    다음 60번의 늘어남만 본다. 상한 80MB: 고치기 전 60번 ≈ 270MB(bytes(NSData) 하나만 새도 ≈ 130MB), 고친 뒤 꼬리는 이 Mac 단독
    실행에서 30번에 0~14MB, pytest 안에서 가장 크게 본 것이 30번에 36MB(다른 시험의 할당이 섞임) — 60번이면 그 두 배 남짓이라 80MB 아래."""
    psutil = pytest.importorskip("psutil")
    process = psutil.Process()
    src, dst = mac_colorsync.default_basis().space, mac_colorsync.display_space(mac_colorsync.main_display())
    for _ in range(60):  # CoreGraphics 캐시가 찰 때까지 (이 Mac은 40번 안팎에서 평평해짐)
        mac_colorsync.build_lut(src, dst)
    gc.collect()
    before = process.memory_info().rss
    for _ in range(60):
        mac_colorsync.build_lut(src, dst)
    gc.collect()
    grown = process.memory_info().rss - before
    assert grown < 80_000_000, f"캐시를 채운 뒤 build_lut 60번에 RSS {grown / 1e6:.0f}MB 늘어남"


def test_coremedia709_to_srgb_brightens_midgray():
    srgb = Quartz.CGColorSpaceCreateWithName(Quartz.kCGColorSpaceSRGB)
    lut = mac_colorsync.build_lut(mac_colorsync.default_basis().space, srgb)
    assert lut[32, 32, 32, 1] > 32 * 65535 // 64  # 감마 1.961 → 2.2 계열이면 가운데가 밝아짐 (11-05: 128 → 139)


@pytest.mark.parametrize("color", [None, "bt709"])
def test_factory_clips_get_the_default_basis(tmp_path, color):
    """태그 없음·709 태그 모두 CoreMedia709 (스펙 §5.3 — 11-05 실측)."""
    AVF = pytest.importorskip("AVFoundation")  # noqa: N806
    F = pytest.importorskip("Foundation")  # noqa: N806
    path = str(tmp_path / "c.mov")
    prores_clips.make_numbered_clip(path, count=2, color=color)
    track = AVF.AVURLAsset.assetWithURL_(F.NSURL.fileURLWithPath_(path)).tracksWithMediaType_(AVF.AVMediaTypeVideo)[0]
    basis = mac_colorsync.basis_from_format_description(track.formatDescriptions()[0])
    assert basis.key == mac_color.DEFAULT_BASIS_KEY and basis.label == "CoreMedia709"


def format_description(extensions):
    """확장 extensions를 단 진짜 형식 설명 (ProRes 'apch' 320×180) — 파일 없이 ICC·다른 태그 갈래를 본다."""
    CM = pytest.importorskip("CoreMedia")  # noqa: N806
    status, fd = CM.CMVideoFormatDescriptionCreate(None, 0x61706368, 320, 180, extensions, None)
    assert status == 0 and fd is not None
    return fd


def test_icc_srgb_file_gets_srgb():
    """ICC sRGB가 든 파일은 sRGB (스펙 §5.3 — 11-05의 4:2:2 실파일). CoreVideo가 이름 있는 sRGB 공간을 돌려줌(실측)."""
    icc = Quartz.CGColorSpaceCopyICCData(Quartz.CGColorSpaceCreateWithName(Quartz.kCGColorSpaceSRGB))
    basis = mac_colorsync.basis_from_format_description(format_description({Quartz.kCVImageBufferICCProfileKey: icc}))
    assert (basis.key, basis.label) == ("kCGColorSpaceSRGB", "SRGB")


def test_unnamed_space_is_keyed_by_its_icc_bytes():
    """P3 원색 + 709 전달: CoreVideo가 이름 없는 공간(ICC 608바이트, 이 Mac 실측)을 줌 → 열쇠는 ICC 해시, 이름표는 바이트 수."""
    ext = {Quartz.kCVImageBufferColorPrimariesKey: Quartz.kCVImageBufferColorPrimaries_P3_D65,
           Quartz.kCVImageBufferTransferFunctionKey: Quartz.kCVImageBufferTransferFunction_ITU_R_709_2}
    basis = mac_colorsync.basis_from_format_description(format_description(ext))
    icc = bytes(Quartz.CGColorSpaceCopyICCData(basis.space))
    assert basis.key == mac_color.basis_key(None, icc) and basis.label == f"ICC {len(icc)}바이트"
    assert basis.key != mac_color.DEFAULT_BASIS_KEY


def test_unknown_tag_without_space_falls_to_default():
    """원색 태그가 있지만 CoreVideo가 공간을 만들지 못함 → 기본 (basis_choice "attachments"의 규칙)."""
    basis = mac_colorsync.basis_from_format_description(format_description({Quartz.kCVImageBufferColorPrimariesKey: "bogus"}))
    assert basis.key == mac_color.DEFAULT_BASIS_KEY


def test_broken_icc_is_a_color_conversion_error():
    """ICC가 있는데 공간을 만들지 못함 → 기본으로 조용히 가지 않고 ColorConversionError."""
    with pytest.raises(mac_color.ColorConversionError, match="ICC"):
        mac_colorsync.basis_from_format_description(format_description({Quartz.kCVImageBufferICCProfileKey: b"junk"}))


def test_displays_and_spaces():
    main = mac_colorsync.main_display()
    assert mac_colorsync.online_displays()[0] == main
    assert mac_colorsync.display_space(main) is not None
    assert mac_colorsync.display_at(-1e7, -1e7) is None
    bounds = Quartz.CGDisplayBounds(main)
    centre = (bounds.origin.x + bounds.size.width / 2, bounds.origin.y + bounds.size.height / 2)
    assert mac_colorsync.display_at(*centre) == main


def test_prebuild_default_fills_every_online_display(capsys):
    cache = mac_color.LutCache(capacity=8)
    cache.start_prebuild(mac_colorsync.prebuild_default).join(30)
    assert cache.prebuild_error is None
    displays = mac_colorsync.online_displays()
    hdr = [bool(mac_colorsync.display_hdr(d)) for d in displays]  # 끝 수정 5: HDR 모드 모니터는 ITUR_709 기준 (그 밖은 그대로 CoreMedia709)
    for d, h in zip(displays, hdr):
        key = mac_color.HDR_BASIS_KEY if h else mac_color.DEFAULT_BASIS_KEY
        assert cache.get(mac_color.LutKey(key, d), lambda: pytest.fail("미리 만들지 않음"))[1] is None
    out = capsys.readouterr().out
    assert out.count("[색] LUT 만듦: CoreMedia709 → 모니터 ") == hdr.count(False)
    assert out.count("[색] LUT 만듦: ITUR_709 → 모니터 ") == hdr.count(True)
    assert f"[색] LUT 미리 만들기 끝: 모니터 {len(displays)}개 " in out


# ---- HDR 모드 모니터 (끝 수정 5 — F15). 숫자 닻(128 → 121 등)은 넣지 않음: ITUR_709의 해석이 macOS 판마다 다를 수 있음 ----


def test_hdr_basis_is_a_generated_icc_space_keyed_itur_709():
    basis = mac_colorsync.hdr_basis()
    assert (basis.key, basis.label) == (mac_color.HDR_BASIS_KEY, "ITUR_709")
    # 2026-12-08: 이름 붙은 kCGColorSpaceITUR_709가 아니라 직접 만든 '709 원색 + 감마 2.4' ICC 공간 (이름은 열쇠에만 남음)
    assert Quartz.CGColorSpaceCopyName(basis.space) is None
    assert bytes(Quartz.CGColorSpaceCopyICCData(basis.space)) == mac_colorsync.hdr_icc() == icc_profile.matrix_trc_profile(
        mac_colorsync.HDR_ICC_DESCRIPTION, icc_profile.BT709_PRIMARIES_XY, icc_profile.D65_XY, 2.4)


def test_display_hdr_of_every_online_display_is_a_bool_or_none():
    for display in mac_colorsync.online_displays():
        assert mac_colorsync.display_hdr(display) in (True, False, None)


def test_display_hdr_of_an_unknown_display_is_none():
    """깨지는 변경: 그 모니터의 NSScreen이 없을 때 값을 지어냄(False·첫 화면의 값) — 부른 쪽이 정해야 함."""
    assert mac_colorsync.display_hdr(0xFFFFFFF0) is None


@pytest.mark.parametrize("hdr", [True, False, None])
def test_prebuild_default_uses_the_basis_each_display_needs(monkeypatch, capsys, hdr):
    """깨지는 변경: HDR 모드 모니터에도 CoreMedia709 LUT를 미리 만듦(첫 그림이 기다려 다시 만들거나 틀린 색) · None을 HDR로 봄."""
    asked, built = [], []
    monkeypatch.setattr(mac_colorsync, "display_hdr", lambda d: asked.append(d) or hdr)
    monkeypatch.setattr(mac_colorsync, "build_lut",
                        lambda src, dst: built.append(Quartz.CGColorSpaceCopyName(src)
                                                      or ("ICC", bytes(Quartz.CGColorSpaceCopyICCData(src))))
                        or np.zeros((2, 2, 2, 3), np.uint16))
    cache = mac_color.LutCache(capacity=8)
    cache.start_prebuild(mac_colorsync.prebuild_default).join(30)
    assert cache.prebuild_error is None
    displays = mac_colorsync.online_displays()
    key, name, label = ((mac_color.HDR_BASIS_KEY, ("ICC", mac_colorsync.hdr_icc()), "ITUR_709") if hdr
                        else (mac_color.DEFAULT_BASIS_KEY, ("ICC", mac_colorsync.default_icc()), "CoreMedia709"))
    assert asked == displays and built == [name] * len(displays)
    for d in displays:
        assert cache.get(mac_color.LutKey(key, d), lambda: pytest.fail("미리 만들지 않음"))[1] is None
    assert capsys.readouterr().out.count(f"[색] LUT 만듦: {label} → 모니터 ") == len(displays)


# ── 과제 8: CoreDisplay의 'HDR 지원 + 켜짐' (EDR 잠재값이 같은 설정에서 1.0과 5.0을 오가 LG ProRes가 QuickTime보다 18~20 밝았음) ──

class FakeCoreDisplayFunction:
    """ctypes 함수 자리: restype·argtypes를 받아 두고, 부른 모니터 번호를 기록하고 answer를 돌려줌."""

    def __init__(self, answer):
        self.answer = answer
        self.restype = None
        self.argtypes = None
        self.calls = []

    def __call__(self, display):
        self.calls.append(display)
        return self.answer


@pytest.fixture
def fake_coredisplay(monkeypatch):
    """ctypes.CDLL 가짜(mac_colorsync가 읽는 ctypes 모듈의 CDLL): 연 경로를 opened에. rig.error면 열 때 그 예외, rig.symbol=False면
    기호 없는 라이브러리(AttributeError). 시험마다 묶어 둔 함수·실패 사유를 비움."""
    import ctypes
    monkeypatch.setattr(mac_colorsync, "_HDR_MODE_FUNCTIONS", None)
    monkeypatch.setattr(mac_colorsync, "_HDR_MODE_FAILURE", None)
    rig = SimpleNamespace(opened=[], error=None, symbol=True,
                          supports=FakeCoreDisplayFunction(True), enabled=FakeCoreDisplayFunction(True))

    def cdll(path):
        rig.opened.append(path)
        if rig.error is not None:
            raise rig.error
        library = SimpleNamespace(CoreDisplay_Display_IsHDRModeEnabled=rig.enabled)
        if rig.symbol:
            library.CoreDisplay_Display_SupportsHDRMode = rig.supports
        return library

    monkeypatch.setattr(ctypes, "CDLL", cdll)
    return rig


@pytest.mark.parametrize("supports, enabled, expected", [(True, True, True), (True, False, False), (False, True, False), (False, False, False)])
def test_display_hdr_mode_needs_support_and_enabled(fake_coredisplay, capsys, supports, enabled, expected):
    """깨지는 변경: 켜짐만 봄(DELL은 지원 False인데 켜짐 True를 줌) · 인자형·반환형이 c_uint32 → c_bool이 아님 · 부를 때마다 다시 엶."""
    import ctypes
    fake_coredisplay.supports.answer, fake_coredisplay.enabled.answer = supports, enabled
    assert mac_colorsync.display_hdr_mode(459105429) is expected
    assert mac_colorsync.display_hdr_mode(459105429) is expected
    assert fake_coredisplay.opened == [mac_colorsync.COREDISPLAY_FRAMEWORK] == ["/System/Library/Frameworks/CoreDisplay.framework/CoreDisplay"]
    for function in (fake_coredisplay.supports, fake_coredisplay.enabled):
        assert (function.restype, function.argtypes) == (ctypes.c_bool, [ctypes.c_uint32])
    assert fake_coredisplay.supports.calls == [459105429, 459105429]
    assert capsys.readouterr().err == ""


@pytest.mark.parametrize("case", ["symbol missing", "framework missing"])
def test_display_hdr_mode_unavailable_is_none_and_says_why_once(fake_coredisplay, capsys, case):
    """프레임워크를 못 열거나 기호가 없으면 None(값을 지어내지 않음) + stderr 한 줄(프로세스에 한 번 — 1초마다 쌓이지 않게), 다시 열어 보지 않음."""
    if case == "framework missing":
        fake_coredisplay.error = OSError("dlopen(CoreDisplay, 0x0006): image not found")
    else:
        fake_coredisplay.symbol = False
    assert mac_colorsync.display_hdr_mode(1) is None
    assert mac_colorsync.display_hdr_mode(2) is None
    assert fake_coredisplay.opened == [mac_colorsync.COREDISPLAY_FRAMEWORK]
    captured = capsys.readouterr()
    assert captured.out == ""
    [line] = captured.err.splitlines()
    assert line.startswith("[색] CoreDisplay의 HDR 조회를 쓸 수 없어 EDR 값만으로 판정합니다 — ")
    assert ("OSError" if case == "framework missing" else "AttributeError") in line


def test_display_hdr_mode_unexpected_error_is_not_swallowed(fake_coredisplay):
    fake_coredisplay.error = RuntimeError("예상 못 한 오류")
    with pytest.raises(RuntimeError, match="예상 못 한 오류"):
        mac_colorsync.display_hdr_mode(1)


def test_display_hdr_mode_of_the_real_framework_is_a_bool_or_none(capsys):
    """이 Mac의 진짜 CoreDisplay: 켜진 모니터마다 예외 없이 bool 또는 None (값은 고정하지 않음 — 다른 Mac·CI)."""
    for display in mac_colorsync.online_displays():
        assert mac_colorsync.display_hdr_mode(display) in (True, False, None)


@pytest.mark.parametrize("hdr_mode, expected", [(True, True), (False, False), (None, False)])
def test_display_hdr_uses_coredisplay_when_edr_is_one(monkeypatch, hdr_mode, expected):
    """깨지는 변경: display_hdr가 display_hdr_mode를 hdr_video_display에 넘기지 않음 — EDR 잠재값 1.0(같은 HDR 설정에서 흔들린 값)이면 SDR로 봄."""
    screen = SimpleNamespace(deviceDescription=lambda: {"NSScreenNumber": 459105429},
                             maximumPotentialExtendedDynamicRangeColorComponentValue=lambda: 1.0)
    fake = {"AppKit": SimpleNamespace(NSScreen=SimpleNamespace(screens=lambda: [screen])),
            "Quartz": SimpleNamespace(CGDisplayIsBuiltin=lambda d: False, CGDisplayVendorNumber=lambda d: 0x1E6D)}
    asked = []
    monkeypatch.setattr(mac_colorsync, "_pyobjc", lambda: fake)
    monkeypatch.setattr(mac_colorsync, "display_hdr_mode", lambda d: asked.append(d) or hdr_mode)
    assert mac_colorsync.display_hdr(459105429) is expected
    assert asked == [459105429]
