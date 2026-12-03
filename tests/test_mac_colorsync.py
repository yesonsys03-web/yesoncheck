"""색 기준·모니터·LUT의 PyObjC 쪽 (yesoncheck/mac_colorsync.py): 진짜 ColorSync·CoreVideo로 본다 (mock 없음).

첫 시험(모듈이 PyObjC 없이 import됨)은 어느 플랫폼에서나 돌고, 나머지는 Quartz(PyObjC)가 있는 곳(이 Mac·두 Mac CI job)에서만 —
Windows CI는 importorskip으로 건너뛴다.
"""

import subprocess
import sys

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
from yesoncheck import mac_colorsync  # noqa: E402


def test_extension_key_names_match_corevideo():
    """깨지는 변경: mac_color의 열쇠 글자가 CoreVideo 상수와 달라 basis_choice가 태그를 못 봄."""
    assert (mac_color.ICC_KEY, mac_color.PRIMARIES_KEY, mac_color.TRANSFER_KEY, mac_color.VALUE_709) == (
        Quartz.kCVImageBufferICCProfileKey, Quartz.kCVImageBufferColorPrimariesKey,
        Quartz.kCVImageBufferTransferFunctionKey, Quartz.kCVImageBufferColorPrimaries_ITU_R_709_2)


def test_default_basis_is_coremedia709():
    basis = mac_colorsync.default_basis()
    assert basis.key == mac_color.DEFAULT_BASIS_KEY and basis.label == "CoreMedia709"
    assert Quartz.CGColorSpaceCopyName(basis.space) == mac_color.DEFAULT_BASIS_NAME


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
    for d in displays:
        assert cache.get(mac_color.LutKey(mac_color.DEFAULT_BASIS_KEY, d), lambda: pytest.fail("미리 만들지 않음"))[1] is None
    out = capsys.readouterr().out
    assert out.count("[색] LUT 만듦: CoreMedia709 → 모니터 ") == len(displays)
    assert f"[색] LUT 미리 만들기 끝: 모니터 {len(displays)}개 " in out
