"""H.264 RGB 배율의 순수 규칙 (yesoncheck/h264_gain.py) — 정확한 식·최소제곱 맞춤·면 가운데 읽기·걸 대상·prefs 캐시 해석. numpy만."""
import dataclasses
import math

import numpy as np
import pytest

from yesoncheck import h264_gain
from yesoncheck.movie_pipe_source import MovieProbe


def ycc_grid():
    """정확한 RGB가 잘리는 면·안 잘리는 면이 섞인 YCbCr 격자 (8비트 눈금)."""
    values = [(y, cb, cr) for y in range(16, 236, 12) for cb in range(32, 225, 24) for cr in range(32, 225, 24)]
    return np.array(values, dtype=np.float64)


def test_exact_rgb_known_points():
    """비디오 범위 709: Y 16 → 0, Y 235 → 255, Y 128(회색) → (128 − 16) × 255/219 = 130.411 — 세 채널 모두."""
    got = h264_gain.exact_rgb(np.array([[16, 128, 128], [235, 128, 128], [128, 128, 128]], dtype=np.float64))
    assert got.shape == (3, 3)
    np.testing.assert_allclose(got[0], [0, 0, 0], atol=1e-9)
    np.testing.assert_allclose(got[1], [255, 255, 255], atol=1e-9)
    np.testing.assert_allclose(got[2], [130.411] * 3, atol=1e-3)
    # 색차: 709의 R = Y′ + 2(1 − Kr)·(Cr − 128)·255/224
    red = h264_gain.exact_rgb(np.array([[128, 128, 200]], dtype=np.float64))[0]
    assert red[0] == pytest.approx(130.411 + 2 * (1 - 0.2126) * 72 * 255 / 224, abs=1e-3)
    # 601은 다른 계수
    assert h264_gain.exact_rgb(np.array([[128, 128, 200]], dtype=np.float64), "601")[0][0] != pytest.approx(red[0], abs=1e-3)


def test_fit_recovers_a_known_gain():
    """rgb = exact / k면 맞춘 배율은 k 그대로, VideoToolbox처럼 round(exact × 219/218)면 218/219 근처이고 보정 뒤 평균 오차가 0 근처.

    깨지는 변경: 식을 Σ(rgb·exact)/Σ(exact²)로 뒤집음(역수) / 맞춘 배율로 before·after를 바꿔 계산."""
    ycc = ycc_grid()
    exact = h264_gain.exact_rgb(ycc)
    k = 0.9954
    fit = h264_gain.fit_gain(ycc, exact / k)
    assert fit.gain == pytest.approx(k, abs=1e-9)
    assert abs(fit.after) < 1e-9 and fit.before > 0
    vt = np.round(exact * 219 / 218)
    fit = h264_gain.fit_gain(ycc, vt)
    assert fit.gain == pytest.approx(218 / 219, abs=1e-3)
    assert fit.before > 0.3 and abs(fit.after) < 0.1
    assert fit.used >= h264_gain.MIN_FIT_PATCHES


def test_fit_uses_only_in_range_patches():
    """정확한 값이 [0.5, 254.5] 밖이거나 받은 RGB가 0·255로 잘린(1 미만·254 넘음) 면은 맞춤에 넣지 않음 — 잘린 면을 넣으면 배율이 끌려감.

    깨지는 변경: 범위 거르기를 뺌 → 잘린 면(정확 300, 받은 255)이 배율을 크게 바꿈."""
    ycc = ycc_grid()
    exact = h264_gain.exact_rgb(ycc)
    rgb = np.clip(np.round(exact * 219 / 218), 0, 255)
    inside = (exact >= 0.5).all(1) & (exact <= 254.5).all(1) & (rgb >= 1).all(1) & (rgb <= 254).all(1)
    assert 0 < inside.sum() < len(ycc)  # 시험 격자가 둘 다 담음
    fit = h264_gain.fit_gain(ycc, rgb)
    only = h264_gain.fit_gain(ycc[inside], rgb[inside])
    assert fit.used == inside.sum() == only.used
    assert fit.gain == only.gain
    assert fit.gain == pytest.approx(218 / 219, abs=1e-3)
    # 받은 RGB가 254를 넘는 면 하나(정확한 값은 범위 안)도 빠짐
    one = np.array([[200, 128, 128]], dtype=np.float64)
    assert h264_gain.fit_gain(np.vstack([ycc[inside], one]), np.vstack([rgb[inside], [[254.6, 254.6, 254.6]]])).used == inside.sum()


def test_too_few_patches_is_an_error():
    """범위 안 면이 MIN_FIT_PATCHES(20)보다 적으면 GainFitError(ValueError) — 배율을 지어내지 않음."""
    assert h264_gain.MIN_FIT_PATCHES == 20 and issubclass(h264_gain.GainFitError, ValueError)
    ycc = np.array([[30 + 8 * i, 128, 128] for i in range(19)], dtype=np.float64)
    rgb = h264_gain.exact_rgb(ycc)
    with pytest.raises(h264_gain.GainFitError, match="19"):
        h264_gain.fit_gain(ycc, rgb)
    ycc20 = np.vstack([ycc, [[200, 128, 128]]])
    assert h264_gain.fit_gain(ycc20, h264_gain.exact_rgb(ycc20)).used == 20
    with pytest.raises(h264_gain.GainFitError):  # 잘린 면만이면 0개
        h264_gain.fit_gain(np.array([[16, 128, 128]] * 30, dtype=np.float64), np.zeros((30, 3)))


def probe(**changes):
    base = MovieProbe(codec="h264", width=320, height=180, r=None, avg=None, nb_frames=12, duration_ts=None, time_base=None,
                      video_start=0.0, format_start=0.0, rotation=0, sar_ok=True, pix_fmt="yuv420p", color_space="bt709",
                      color_range="tv", color_transfer="bt709", color_primaries="bt709", codec_tag="avc1")
    return dataclasses.replace(base, **changes)


def test_gain_wanted_rule():
    """대상은 비디오 범위 8비트 4:2:0 H.264만 — 범위 태그가 없어도(비디오 범위로 읽힘) 참. HEVC·ProRes·풀 범위(yuvj420p·pc)·10비트·4:2:2·
    pix_fmt 모름은 배율 1(재지 않았거나 배율이 없는 것 — 스파이크).

    깨지는 변경: pc를 안 봄 / pix_fmt 대신 코덱만 봄 / 모르는 pix_fmt를 대상으로 침."""
    assert h264_gain.GAIN_PIX_FMTS == ("yuv420p",)
    assert h264_gain.gain_wanted(probe())
    assert h264_gain.gain_wanted(probe(color_range=""))
    for changes in (dict(codec="hevc"), dict(codec="prores", pix_fmt="yuv422p10le"), dict(pix_fmt="yuvj420p"),
                    dict(pix_fmt="yuv420p10le"), dict(pix_fmt="yuv422p"), dict(pix_fmt=""), dict(color_range="pc")):
        assert not h264_gain.gain_wanted(probe(**changes)), changes


def test_patch_centers_median_and_spread():
    """면 가운데 절반(size//4 ~ 3·size//4)의 채널별 중앙값과 최대 − 최소, 행 우선 차례 — 면 가장자리의 값(색차 보간·블록 경계)은 보지 않음."""
    cols, rows, size = 3, 2, 8
    plane = np.zeros((rows * size + 3, cols * size * 2), dtype=np.uint8)  # 2채널 섞어 놓은 줄 + 아래 남는 줄
    for r in range(rows):
        for c in range(cols):
            block = plane[r * size:(r + 1) * size, c * size * 2:(c + 1) * size * 2].reshape(size, size, 2)
            block[...] = (10 * (r * cols + c), 200)
            block[0, :] = (255, 0)  # 가장자리 줄 — 안 봄
            if (r, c) == (1, 2):
                block[size // 2, size // 2] = (57, 201)  # 가운데 한 점 — 퍼짐에 잡히고 중앙값은 그대로
    median, spread = h264_gain.patch_centers(plane, (cols, rows), size, 2)
    assert median.shape == spread.shape == (cols * rows, 2)
    np.testing.assert_array_equal(median[:, 0], [0, 10, 20, 30, 40, 50])
    np.testing.assert_array_equal(median[:, 1], [200] * 6)
    np.testing.assert_array_equal(spread[:5], np.zeros((5, 2)))
    assert spread[5].tolist() == [7, 1]
    assert median.dtype == np.float64


CURRENT = ("26.2", "x86_64", "iMac19,1", 2)


def cache(**changes):
    value = {"gain": 0.99543, "macos": "26.2", "arch": "x86_64", "model": "iMac19,1", "version": 2}
    value.update(changes)
    return value


def test_parse_cache():
    """prefs.json의 값 해석: 맞으면 (배율, None, False), 다른 macOS·아키텍처·기계 모델·판본이면 (None, 사유, False) — 다시 잼, 깨진 값(객체 아님·키 빠짐·
    숫자 아닌 배율·nan·허용 범위 밖·판본이 정수 아님)이면 (None, 사유, True) — 쓰지 않음, 없으면 (None, None, False).

    깨지는 변경: macos·model 비교를 뺌 / 깨진 값을 씀(문자열 "1"·nan·1.02) / 범위 밖을 다시 잼으로 침."""
    assert h264_gain.parse_cache(cache(), *CURRENT) == (0.99543, None, False)
    assert h264_gain.parse_cache(None, *CURRENT) == (None, None, False)
    for changes, word in ((dict(macos="15.1"), "15.1"), (dict(arch="arm64"), "arm64"), (dict(model="Mac14,3"), "Mac14,3"),
                          (dict(version=3), "3")):
        gain, reason, broken = h264_gain.parse_cache(cache(**changes), *CURRENT)
        assert gain is None and not broken and word in reason, changes
    broken_values = ["x", {"gain": "1"}, cache(gain=float("nan")), cache(gain=1.02), cache(gain=0.97), cache(gain=True),
                     cache(gain="0.99543"), cache(version="1"), cache(macos=26.2), cache(model=19), [0.99543]]
    for key in ("gain", "macos", "arch", "model", "version"):
        value = cache()
        del value[key]
        broken_values.append(value)
    for value in broken_values:
        gain, reason, broken = h264_gain.parse_cache(value, *CURRENT)
        assert gain is None and broken and reason, value
    assert math.isclose(h264_gain.parse_cache(cache(gain=1), *CURRENT)[0], 1.0)  # 정수 1도 숫자 (범위 안)


def test_parse_cache_checks_version_before_shape():
    """판본이 다른 값은 모양을 보기 전에 '다시 잼'(깨짐 아님) — 옛 판(모델 키가 없는 판본 1)도, 뒤 판(모양이 다른 판본 3)도 깨짐으로 크게 알리지 않음
    (과제 5 Minor ④). 판본이 정수가 아니면 그때는 깨짐.

    깨지는 변경: 판본 검사를 키·배율 검사 뒤에 두면 둘 다 broken."""
    old = {"gain": 0.99543, "macos": "26.2", "arch": "x86_64", "version": 1}
    newer = {"gain": [0.995, 0.996, 0.994], "machine": {"model": "iMac19,1"}, "version": 3}
    for value, word in ((old, "1 → 2"), (newer, "3 → 2")):
        gain, reason, broken = h264_gain.parse_cache(value, *CURRENT)
        assert (gain, broken) == (None, False) and word in reason, value
    assert h264_gain.parse_cache({"version": True}, *CURRENT)[2] is True
