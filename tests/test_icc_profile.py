"""직접 만드는 ICC 프로파일(yesoncheck/icc_profile.py — 행렬/TRC, Qt·PyObjC 없음): 어느 플랫폼에서나 돈다.

HDR 모드 모니터의 기준 색공간(mac_colorsync.hdr_basis)을 이름 붙은 kCGColorSpaceITUR_709 대신 이 바이트로 만든다 — 이름 붙은 공간은
ColorSync가 실행 파일이 링크된 SDK 판에 따라 다르게 해석해 빌드한 앱(SDK 14.5 부트로더)에서 QuickTime보다 밝았음. 여기서는 만든 바이트가
표준 꼴인지(머리·태그 표·4바이트 맞춤·D50으로 옮긴 709 colorant·감마 2.4)만 본다 — 변환 값은 tests/test_hdr_basis_sdk.py.
"""

import struct
import subprocess
import sys

import pytest

from yesoncheck import icc_profile

D50 = (0.9642, 1.0, 0.8249)  # ICC PCS 흰점
# BT.709 원색 + D65를 Bradford로 D50에 옮긴 colorant (sRGB ICC 프로파일의 rXYZ·gXYZ·bXYZ와 같은 값 — 원색이 같음)
BT709_D50_COLORANTS = {
    b"rXYZ": (0.4361, 0.2225, 0.0139),
    b"gXYZ": (0.3851, 0.7169, 0.0971),
    b"bXYZ": (0.1431, 0.0606, 0.7141),
}


def make():
    return icc_profile.matrix_trc_profile("Rec. 709 gamma 2.4", icc_profile.BT709_PRIMARIES_XY, icc_profile.D65_XY, 2.4)


def tags(data):
    """{서명: (자리, 크기)} — 태그 표 그대로."""
    count = struct.unpack(">I", data[128:132])[0]
    table = {}
    for i in range(count):
        signature, offset, size = struct.unpack(">4sII", data[132 + 12 * i:144 + 12 * i])
        assert signature not in table, f"같은 태그가 두 번: {signature}"
        table[signature] = (offset, size)
    return table


def s15(data, at):
    return struct.unpack(">i", data[at:at + 4])[0] / 65536.0


def xyz_tag(data, signature):
    offset, size = tags(data)[signature]
    assert data[offset:offset + 4] == b"XYZ " and data[offset + 4:offset + 8] == bytes(4) and size == 20, (signature, size)
    return tuple(s15(data, offset + 8 + 4 * k) for k in range(3))


def test_module_imports_without_qt_or_pyobjc():
    """깨지는 변경: 순수 모듈이 Qt·PyObjC·numpy를 부름 — Windows·시험에서 무거워지거나 깨짐."""
    code = ("import sys, yesoncheck.icc_profile; "
            "print(sorted(m for m in ('PyQt5', 'Quartz', 'objc', 'numpy') if m in sys.modules))")
    assert subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout.strip() == "[]"


def test_constants():
    assert icc_profile.BT709_PRIMARIES_XY == ((0.64, 0.33), (0.30, 0.60), (0.15, 0.06))
    assert icc_profile.D65_XY == (0.3127, 0.3290)


def test_header():
    data = make()
    assert struct.unpack(">I", data[0:4])[0] == len(data)
    assert data[36:40] == b"acsp"
    assert data[12:16] == b"mntr" and data[16:20] == b"RGB " and data[20:24] == b"XYZ "
    assert data[8:12] == bytes([4, 0x30, 0, 0]), f"프로파일 판 {data[8:12].hex()} (v4.3이어야 함)"
    assert struct.unpack(">I", data[64:68])[0] == 0  # 렌더링 의도: perceptual(기본)
    assert tuple(round(s15(data, 68 + 4 * k), 4) for k in range(3)) == D50  # PCS 흰점
    assert all(b == 0 for b in data[100:128])  # 예약


def test_tag_table_is_complete_and_aligned():
    data = make()
    table = tags(data)
    required = {b"desc", b"cprt", b"wtpt", b"chad", b"rXYZ", b"gXYZ", b"bXYZ", b"rTRC", b"gTRC", b"bTRC"}
    assert required <= set(table), f"빠진 태그: {required - set(table)}"
    assert len(data) % 4 == 0
    end_of_table = 132 + 12 * len(table)
    for signature, (offset, size) in table.items():
        assert offset % 4 == 0, (signature, offset)
        assert offset >= end_of_table and offset + size <= len(data), (signature, offset, size)


def test_colorants_are_bt709_adapted_to_d50():
    data = make()
    for signature, expected in BT709_D50_COLORANTS.items():
        assert xyz_tag(data, signature) == pytest.approx(expected, abs=0.0005), signature


def test_colorants_sum_to_d50_white():
    data = make()
    total = [sum(xyz_tag(data, s)[k] for s in BT709_D50_COLORANTS) for k in range(3)]
    assert total == pytest.approx(D50, abs=0.0005)
    assert xyz_tag(data, b"wtpt") == pytest.approx(D50, abs=0.0005)


def test_chromatic_adaptation_maps_d65_to_d50():
    """chad(sf32 3×3 — v4 프로파일)가 D65 흰점을 D50으로 옮기는지 — 원래 흰점(D65)은 이 행렬로 되살림."""
    data = make()
    offset, size = tags(data)[b"chad"]
    assert data[offset:offset + 4] == b"sf32" and size == 8 + 36
    m = [s15(data, offset + 8 + 4 * k) for k in range(9)]
    x, y = icc_profile.D65_XY
    d65 = (x / y, 1.0, (1 - x - y) / y)
    mapped = [sum(m[3 * r + c] * d65[c] for c in range(3)) for r in range(3)]
    assert mapped == pytest.approx(D50, abs=0.0005)


@pytest.mark.parametrize("signature", [b"rTRC", b"gTRC", b"bTRC"])
def test_trc_is_pure_gamma_2_4(signature):
    """para 함수 3, g = 2.4·a = 1·b = c = d = 0 (= Y = X^2.4). 깨지는 변경: para 함수 0이나 curv로 씀 — 같은 감마인데 ColorSync가 검정
    가까이를 눌러 회색 8·16·32가 sRGB에서 6·13·22(닫힌 식 1·4·20 — icc_profile.parametric_gamma, tests/test_hdr_basis_sdk.py가 값으로 잡음)."""
    data = make()
    offset, size = tags(data)[signature]
    assert data[offset:offset + 4] == b"para" and size == 12 + 5 * 4, (data[offset:offset + 4], size)
    assert struct.unpack(">H", data[offset + 8:offset + 10])[0] == 3
    g, a, b, c, d = (s15(data, offset + 12 + 4 * k) for k in range(5))
    assert g == pytest.approx(2.4, abs=0.002)
    assert (a, b, c, d) == (1.0, 0.0, 0.0, 0.0)


def test_same_arguments_give_same_bytes():
    assert make() == make()


def test_description_is_in_the_profile():
    data = make()
    offset, size = tags(data)[b"desc"]
    body = data[offset:offset + size]
    assert "Rec. 709 gamma 2.4".encode("utf-16-be") in body or b"Rec. 709 gamma 2.4" in body


def test_different_gamma_changes_only_the_curve():
    a = make()
    b = icc_profile.matrix_trc_profile("Rec. 709 gamma 2.4", icc_profile.BT709_PRIMARIES_XY, icc_profile.D65_XY, 2.2)
    assert len(a) == len(b) and a != b
    for signature in (b"rXYZ", b"gXYZ", b"bXYZ", b"wtpt"):
        assert xyz_tag(a, signature) == xyz_tag(b, signature)


@pytest.mark.parametrize("bad", [0.0, -1.0, float("nan")])
def test_bad_gamma_is_rejected(bad):
    with pytest.raises(ValueError):
        icc_profile.matrix_trc_profile("x", icc_profile.BT709_PRIMARIES_XY, icc_profile.D65_XY, bad)


def test_linear_toe_is_written_as_para_3():
    """기본 기준(CoreMedia709 자리): 감마 502/256에 검정 가까이 직선 x/16 — para 함수 3의 c = 1/16, d = 두 식이 만나는 곳."""
    g = 502 / 256
    data = icc_profile.matrix_trc_profile("t", icc_profile.BT709_PRIMARIES_XY, icc_profile.D65_XY, g, linear_toe_slope=16)
    offset, size = tags(data)[b"rTRC"]
    assert data[offset:offset + 4] == b"para" and struct.unpack(">H", data[offset + 8:offset + 10])[0] == 3
    gg, a, b, c, d = (s15(data, offset + 12 + 4 * k) for k in range(5))
    assert gg == pytest.approx(g, abs=1 / 65536) and (a, b) == (1.0, 0.0)
    assert c == pytest.approx(1 / 16, abs=1 / 65536)
    assert d == pytest.approx((1 / 16) ** (1 / (g - 1)), abs=1 / 65536)
    assert d ** g == pytest.approx(d / 16, rel=1e-3)  # 이어짐


def test_closed_form_with_toe():
    g = 502 / 256
    assert [icc_profile.gamma_to_srgb8(v, g, 16) for v in (0, 1, 2, 4, 8, 16, 32, 128, 255)] == \
        [round(255 * icc_profile.srgb_encode(max((v / 255) ** g, v / 255 / 16))) for v in (0, 1, 2, 4, 8, 16, 32, 128, 255)]
    assert icc_profile.gamma_to_srgb8(8, g, 16) > icc_profile.gamma_to_srgb8(8, g)  # 직선이 검정 가까이를 밝힘


@pytest.mark.parametrize("gamma, slope", [(2.4, 0.0), (2.4, -1.0), (2.4, float("inf")), (1.0, 16)])
def test_bad_toe_is_rejected(gamma, slope):
    with pytest.raises(ValueError):
        icc_profile.matrix_trc_profile("x", icc_profile.BT709_PRIMARIES_XY, icc_profile.D65_XY, gamma, linear_toe_slope=slope)
