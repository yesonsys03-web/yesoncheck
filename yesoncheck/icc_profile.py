"""원색·흰점·감마의 숫자에서 행렬/TRC ICC 프로파일(v4, 모니터 종류, RGB → PCS XYZ) 바이트를 만든다 — 표준 라이브러리만(Qt·PyObjC·numpy 없음),
어느 플랫폼에서나 import된다.

쓰는 곳: mac_colorsync의 두 색 기준 — default_basis(709 원색 + D65 + 감마 502/256 + 검정 가까이 직선 X/16 — 예전 이름 붙은
kCGColorSpaceCoreMedia709의 자리; 그 상수는 macOS 15부터만 있어 12~14에서는 찾는 순간 AttributeError)와 hdr_basis(HDR 모드로 켜진 외부 모니터에서
기본 기준 영상의 색 기준 — 709 원색 + D65 + 순수 감마 2.4). hdr_basis는 예전에 이름 붙은 kCGColorSpaceITUR_709를 썼는데 ColorSync가 그 이름을 프로세스 실행 파일이 링크된 SDK 판에 따라 다르게 해석함(2026-12-08 이 Intel Mac
실측 — SDK 15 이상은 순수 감마 2.4, SDK 14.5 이하(PyInstaller 부트로더 = 빌드한 앱)는 BT.709 역 OETF라 회색 128이 121 대신 140). ICC 바이트로
만든 공간은 두 프로세스에서 같은 값을 냄. Apple의 시스템 프로파일 바이트는 넣지 않음(공개 저장소) — 공개된 숫자에서 여기서 만듦.

꼴(ICC.1:2010 v4.3): 머리 128바이트(큰 끝수, PCS 흰점 D50, 렌더링 의도 perceptual, 프로파일 ID = MD5) + 태그 표 + 태그 자료(4바이트 맞춤).
태그: desc·cprt(mluc, en-US), wtpt(= D50 — v4 규칙), chad(D65 → D50 Bradford, sf32), rXYZ·gXYZ·bXYZ(colorant를 Bradford로 D50에 옮긴 값),
rTRC·gTRC·bTRC(para 함수 3에 a = 1·b = 0 — 순수 감마면 c = d = 0, 검정 가까이 직선이면 c = 1/slope·d = 만나는 곳; parametric_gamma의 까닭; 세 태그가 같은 자료를 가리킴). 숫자는 s15Fixed16(65536배 반올림).
"""

import hashlib
import math
import struct

BT709_PRIMARIES_XY = ((0.64, 0.33), (0.30, 0.60), (0.15, 0.06))  # ITU-R BT.709 빨강·초록·파랑 (x, y)
D65_XY = (0.3127, 0.3290)
D50_XYZ = (0.9642, 1.0, 0.8249)  # ICC PCS 흰점
COPYRIGHT = "No copyright, use freely"
PROFILE_VERSION = 0x04300000  # v4.3
PROFILE_DATE = (2026, 12, 8, 0, 0, 0)  # 같은 인자면 같은 바이트 — 만든 날이 아니라 고정 값
# Bradford 원뿔 반응 행렬 (ICC.1 부록 E)
BRADFORD = ((0.8951, 0.2664, -0.1614),
            (-0.7502, 1.7135, 0.0367),
            (0.0389, -0.0685, 1.0296))


def _xyz_of(xy):
    """색도 (x, y) → Y = 1인 XYZ."""
    x, y = xy
    return (x / y, 1.0, (1.0 - x - y) / y)


def _mul(a, b):
    return tuple(tuple(sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)) for i in range(3))


def _apply(m, v):
    return tuple(sum(m[i][k] * v[k] for k in range(3)) for i in range(3))


def _inverse(m):
    (a, b, c), (d, e, f), (g, h, i) = m
    det = a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g)
    if det == 0:
        raise ValueError(f"역행렬이 없는 행렬: {m}")
    return ((( e * i - f * h) / det, (c * h - b * i) / det, (b * f - c * e) / det),
            ((f * g - d * i) / det, (a * i - c * g) / det, (c * d - a * f) / det),
            ((d * h - e * g) / det, (b * g - a * h) / det, (a * e - b * d) / det))


def bradford(source_white, target_white=D50_XYZ):
    """source_white(XYZ)를 target_white로 옮기는 Bradford 색순응 3×3 행렬."""
    s, t = _apply(BRADFORD, source_white), _apply(BRADFORD, target_white)
    scale = ((t[0] / s[0], 0.0, 0.0), (0.0, t[1] / s[1], 0.0), (0.0, 0.0, t[2] / s[2]))
    return _mul(_inverse(BRADFORD), _mul(scale, BRADFORD))


def rgb_to_xyz(primaries_xy, white_xy):
    """원색·흰점(색도)에서 선형 RGB → XYZ 행렬(열 = 원색의 XYZ, 흰점 Y = 1)."""
    columns = [_xyz_of(p) for p in primaries_xy]
    m = tuple(tuple(columns[j][i] for j in range(3)) for i in range(3))
    s = _apply(_inverse(m), _xyz_of(white_xy))
    return tuple(tuple(m[i][j] * s[j] for j in range(3)) for i in range(3))


def _s15(value):
    raw = int(round(value * 65536))
    if not -2 ** 31 <= raw < 2 ** 31:
        raise ValueError(f"s15Fixed16 범위 밖: {value}")
    return struct.pack(">i", raw)


def _xyz_tag(xyz):
    return b"XYZ " + bytes(4) + b"".join(_s15(v) for v in xyz)


def _mluc(text):
    encoded = text.encode("utf-16-be")
    return b"mluc" + bytes(4) + struct.pack(">II", 1, 12) + b"enUS" + struct.pack(">II", len(encoded), 28) + encoded


def toe_end(gamma, linear_toe_slope):
    """직선 x/slope와 감마 x^gamma가 만나는 x (= (1/slope)^(1/(gamma − 1))) — para 함수 3의 d."""
    return (1.0 / linear_toe_slope) ** (1.0 / (gamma - 1.0))


def parametric_gamma(gamma, linear_toe_slope=None):
    """감마 TRC 자료 — para 함수 3(Y = (aX + b)^g, X ≥ d; 아래는 cX)에 a = 1, b = 0.
    linear_toe_slope가 없으면 c = d = 0(순수 감마 Y = X^gamma), 있으면 c = 1/slope, d = toe_end(검정 가까이는 직선 Y = X/slope).
    para 함수 0(감마 하나)이나 curv(감마 하나·4096칸 표 모두)로 쓰면 ColorSync가 검정 가까이에 직선 X/16을 스스로 넣어(2026-12-08 이 Mac 실측 —
    감마 2.4면 회색 8·16·32가 sRGB에서 6·13·22, 닫힌 식 1·4·20; CGColorSpaceCreateCalibratedRGB와 같은 값) 함수 1·3은 적힌 대로 씀 —
    그래서 직선을 원하면(기본 기준 — 이름 붙은 CoreMedia709의 curv가 그렇게 그려짐) 여기서 적고, 원하지 않으면(HDR 기준) 빼고 적음."""
    if linear_toe_slope is None:
        c = d = 0.0
    else:
        c, d = 1.0 / linear_toe_slope, toe_end(gamma, linear_toe_slope)
    return b"para" + bytes(4) + struct.pack(">HH", 3, 0) + b"".join(_s15(v) for v in (gamma, 1.0, 0.0, c, d))


def _pad4(data):
    return data + bytes(-len(data) % 4)


def _check(gamma, linear_toe_slope):
    if not (isinstance(gamma, (int, float)) and math.isfinite(gamma) and gamma > 0):
        raise ValueError(f"감마는 양의 유한수여야 합니다: {gamma!r}")
    if linear_toe_slope is not None:
        if not (isinstance(linear_toe_slope, (int, float)) and math.isfinite(linear_toe_slope) and linear_toe_slope > 0):
            raise ValueError(f"직선 기울기(1/slope의 slope)는 양의 유한수여야 합니다: {linear_toe_slope!r}")
        if gamma <= 1:
            raise ValueError(f"검정 가까이 직선은 감마 > 1일 때만 뜻이 있습니다: 감마 {gamma!r}")


def matrix_trc_profile(description, primaries_xy, white_xy, gamma, linear_toe_slope=None):
    """원색(빨·초·파 (x, y))·흰점 (x, y)·감마로 행렬/TRC ICC v4 프로파일 바이트 — 같은 인자면 같은 바이트. linear_toe_slope를 주면 검정 가까이는
    직선 Y = X/slope(parametric_gamma). 감마·기울기가 양의 유한수가 아니거나 직선인데 감마 ≤ 1이면 ValueError."""
    _check(gamma, linear_toe_slope)
    white = _xyz_of(white_xy)
    adapt = bradford(white)
    pcs = _mul(adapt, rgb_to_xyz(primaries_xy, white_xy))  # 열 = D50으로 옮긴 colorant
    trc = parametric_gamma(gamma, linear_toe_slope)
    tags = [
        (b"desc", _mluc(description)),
        (b"cprt", _mluc(COPYRIGHT)),
        (b"wtpt", _xyz_tag(D50_XYZ)),
        (b"chad", b"sf32" + bytes(4) + b"".join(_s15(v) for row in adapt for v in row)),
        (b"rXYZ", _xyz_tag([pcs[i][0] for i in range(3)])),
        (b"gXYZ", _xyz_tag([pcs[i][1] for i in range(3)])),
        (b"bXYZ", _xyz_tag([pcs[i][2] for i in range(3)])),
        (b"rTRC", trc), (b"gTRC", trc), (b"bTRC", trc),
    ]
    table_size = 4 + 12 * len(tags)
    offset = 128 + table_size
    entries, blobs, placed = [], [], {}
    for signature, body in tags:
        if body not in placed:  # 같은 자료(세 TRC)는 한 번만 넣고 같은 자리를 가리킴
            placed[body] = offset
            blobs.append(_pad4(body))
            offset += len(blobs[-1])
        entries.append(struct.pack(">4sII", signature, placed[body], len(body)))
    size = offset
    header = bytearray(128)
    struct.pack_into(">I", header, 0, size)
    struct.pack_into(">I", header, 8, PROFILE_VERSION)
    header[12:24] = b"mntrRGB XYZ "
    struct.pack_into(">6H", header, 24, *PROFILE_DATE)
    header[36:40] = b"acsp"
    header[68:80] = b"".join(_s15(v) for v in D50_XYZ)
    data = bytearray(header) + struct.pack(">I", len(tags)) + b"".join(entries) + b"".join(blobs)
    assert len(data) == size, (len(data), size)
    # 프로파일 ID: 플래그(44)·렌더링 의도(64)·ID(84) 자리를 0으로 둔 전체의 MD5 — 여기서는 그 자리가 이미 0
    data[84:100] = hashlib.md5(bytes(data)).digest()
    return bytes(data)


def srgb_encode(linear):
    """선형 빛 0~1 → sRGB 부호 값 0~1 (IEC 61966-2-1)."""
    return 12.92 * linear if linear <= 0.0031308 else 1.055 * linear ** (1 / 2.4) - 0.055


def gamma_to_srgb8(value, gamma, linear_toe_slope=None):
    """감마 기준(검정 가까이 직선 X/slope — 있으면)의 8비트 값 → 같은 원색의 sRGB 8비트 값(닫힌 식) — 원색이 같으면 채널마다 따로 옮겨짐."""
    x = value / 255
    linear = x ** gamma
    if linear_toe_slope is not None and x < toe_end(gamma, linear_toe_slope):
        linear = x / linear_toe_slope
    return round(255 * srgb_encode(linear))
