"""H.264 RGB 배율의 순수 규칙 — 정확한 식·최소제곱 맞춤·면 가운데 읽기·걸 대상·prefs 캐시 해석. numpy만(Qt·PyObjC 없음, 어디서나 import).

왜: VideoToolbox가 비디오 범위 8비트 H.264를 32BGRA로 줄 때 정확한 식(709/601 행렬, 16–235/16–240)에 약 1.0046배(≈ 219/218)를 곱해
줘서 'QuickTime과 같은 색 (Mac)'을 켠 창의 H.264가 QuickTime보다 대개 +1 높았음(스파이크 records/2026-12-03-qt-color-pr1/
h264-bias-spike). 배율 하나 k(≈ 218/219)를 받은 RGB에 곱하면 치우침이 사라짐. 그 k를 Mac마다 넣어 둔 클립으로 재는 일은 mac_h264_gain,
여기는 규칙만.

배율이 없는 것(스파이크): 풀 범위 H.264·ProRes — 걸면 안 됨. 10비트 H.264·HEVC·4:2:2·4:4:4 8비트는 재지 않음 — 배율 1(양성 증거로만 켬).
"""
import math
from dataclasses import dataclass

import numpy as np

DEFAULT_GAIN = 218 / 219  # 못 구했을 때 — 이 Intel Mac 한 대에서 잰 값(0.99543)에 가까운 분수
ACCEPT_RANGE = (0.98, 1.01)  # 이 밖으로 맞춰지면 못 구한 것으로 봄 (잘못 잰 값을 그림에 걸지 않음)
MIN_FIT_PATCHES = 20  # 범위 안 면이 이보다 적으면 맞추지 않음 (스파이크: 20~50개면 전체로 맞춘 것과 같은 수준)
GAIN_PIX_FMTS = ("yuv420p",)  # 배율을 거는 픽셀 형식 — 잰 것만 (4:2:2·4:4:4 8비트·10비트는 1)

_KR_KB = {"709": (0.2126, 0.0722), "601": (0.299, 0.114)}
_FIT_LOW, _FIT_HIGH = 0.5, 254.5  # 정확한 값이 이 안이어야(반올림해도 0·255로 잘리지 않음) 맞춤에 넣음
_RGB_LOW, _RGB_HIGH = 1, 254  # 받은 RGB가 0·255로 잘린 면도 뺌


class GainFitError(ValueError):
    """배율을 맞추지 못함 — 범위 안 면이 모자라거나(fit_gain) 맞춘 값이 ACCEPT_RANGE 밖(mac_h264_gain.measure)."""


@dataclass(frozen=True)
class GainFit:
    """맞춘 배율 gain과 쓴 면 수 used, 보정 전·뒤 부호 있는 평균 오차(받은 RGB − 정확한 값, 0..255 눈금) before·after."""

    gain: float
    used: int
    before: float
    after: float


def exact_rgb(ycc, matrix="709"):
    """비디오 범위 YCbCr(8비트 눈금, (N, 3)) → 정확한 RGB(0..255 실수, 자르지 않음) — Y′ = (Y − 16)·255/219, 색차는 (C − 128)·255/224."""
    kr, kb = _KR_KB[matrix]
    kg = 1 - kr - kb
    sy, sc = 255 / 219, 255 / 224
    m = np.array([[sy, 0, 2 * (1 - kr) * sc],
                  [sy, -2 * kb * (1 - kb) / kg * sc, -2 * kr * (1 - kr) / kg * sc],
                  [sy, 2 * (1 - kb) * sc, 0]])
    offset = -m @ np.array([16, 128, 128])
    return np.asarray(ycc, dtype=np.float64) @ m.T + offset


def fit_gain(ycc, rgb, matrix="709"):
    """받은 RGB(N, 3)에 곱해 정확한 값에 가장 가까워지는 배율 하나(채널 공통 최소제곱: Σ(rgb·exact)/Σ(rgb²)) → GainFit.
    정확한 값이 [0.5, 254.5] 안이고 받은 RGB가 [1, 254] 안인 면만 씀 — MIN_FIT_PATCHES보다 적으면 GainFitError."""
    exact = exact_rgb(ycc, matrix)
    rgb = np.asarray(rgb, dtype=np.float64)
    use = ((exact >= _FIT_LOW).all(1) & (exact <= _FIT_HIGH).all(1)
           & (rgb >= _RGB_LOW).all(1) & (rgb <= _RGB_HIGH).all(1))
    used = int(use.sum())
    if used < MIN_FIT_PATCHES:
        raise GainFitError(f"RGB 범위 안의 면이 {used}개 — 배율을 맞추려면 {MIN_FIT_PATCHES}개 이상이어야 합니다 (면 {len(rgb)}개 중)")
    x, e = rgb[use], exact[use]
    gain = float((x * e).sum() / (x * x).sum())
    return GainFit(gain=gain, used=used, before=float((x - e).mean()), after=float((gain * x - e).mean()))


def patch_centers(plane, grid, size, channels):
    """면이 격자로 놓인 평면(행 × (폭·channels), 채널 섞어 놓은 줄 — 아래·오른쪽에 남는 줄은 봄 밖)에서 면마다 가운데 절반
    (size//4 ~ 3·size//4)의 채널별 중앙값과 최대 − 최소 → ((N, channels), (N, channels)) float64. grid = (열, 행), 차례는 행 우선."""
    cols, rows = grid
    image = np.asarray(plane)
    image = image.reshape(image.shape[0], -1, channels)
    lo, hi = size // 4, 3 * size // 4
    medians, spreads = [], []
    for r in range(rows):
        for c in range(cols):
            region = image[r * size + lo:r * size + hi, c * size + lo:c * size + hi].reshape(-1, channels).astype(np.float64)
            medians.append(np.median(region, 0))
            spreads.append(region.max(0) - region.min(0))
    return np.array(medians), np.array(spreads)


def gain_wanted(probe):
    """이 파일의 면에 배율을 거는가 — 비디오 범위 8비트 4:2:0 H.264만 (범위 태그가 없으면 비디오 범위로 읽힘)."""
    return probe.codec == "h264" and probe.pix_fmt in GAIN_PIX_FMTS and probe.color_range != "pc"


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _version(value):
    return isinstance(value, int) and not isinstance(value, bool)


def parse_cache(value, macos, arch, model, version):
    """prefs.json에 저장해 둔 값({"gain", "macos", "arch", "model", "version"}) → (배율|None, 사유|None, 깨짐).
    없음(None) → (None, None, False). 판본(정수)이 다르면 모양을 보기 전에 (None, 사유, False) — 다시 잼(옛 판·뒤 판의 값을 깨짐으로 알리지 않음).
    이 Mac(같은 macOS 판·아키텍처·기계 모델 — prefs.json이 마이그레이션으로 다른 Mac에 옮겨 가도 옛 배율을 쓰지 않게)의 값 → (배율, None, False),
    다른 판·아키텍처·모델 → (None, 사유, False) — 다시 잼. 모양이 틀렸거나 배율이 유한한 수가 아니거나 ACCEPT_RANGE 밖 → (None, 사유, True) —
    쓰지 않음(지어내지 않음)."""
    if value is None:
        return None, None, False
    if not isinstance(value, dict):
        return None, f"객체가 아님 ({type(value).__name__})", True
    if _version(value.get("version")) and value["version"] != version:
        return None, f"저장 판본 {value['version']} → {version}", False
    missing = [key for key in ("gain", "macos", "arch", "model", "version") if key not in value]
    if missing:
        return None, f"키 없음: {', '.join(missing)}", True
    gain = value["gain"]
    if not _number(gain) or not math.isfinite(gain):
        return None, f"배율이 유한한 수가 아님: {gain!r}", True
    low, high = ACCEPT_RANGE
    if not low <= gain <= high:
        return None, f"배율 {gain!r}이 허용 범위 [{low}, {high}] 밖", True
    if not all(isinstance(value[key], str) for key in ("macos", "arch", "model")):
        return None, "macos·arch·model이 글자가 아님", True
    if not _version(value["version"]):
        return None, f"판본이 정수가 아님: {value['version']!r}", True
    if value["macos"] != macos:
        return None, f"macOS {value['macos']} → {macos}", False
    if value["arch"] != arch:
        return None, f"아키텍처 {value['arch']} → {arch}", False
    if value["model"] != model:
        return None, f"기계 모델 {value['model']} → {model}", False
    return float(gain), None, False
