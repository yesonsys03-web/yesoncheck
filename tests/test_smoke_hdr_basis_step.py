"""실행 시험(yesoncheck/smoke_test.py)의 'HDR 색 기준'·'기본 색 기준' 단계(Mac만) 단위 시험 — 소스 실행에서 단계 함수를 직접 부름.

이 단계가 진짜로 지키는 것은 빌드한 앱 안(부트로더가 SDK 14.5로 링크 — 예전 기준 kCGColorSpaceITUR_709가 QuickTime보다 밝게 바뀌던 곳)의
값이고 그것은 CI의 빌드 앱 smoke가 본다. 여기서는 단계 자체의 판정: 맞는 값이면 통과, 틀린 변환이면 받은 값·기대 값을 든 실패.
"""

import importlib.util
import sys

import pytest

from yesoncheck import smoke_test

needs_quartz = pytest.mark.skipif(importlib.util.find_spec("Quartz") is None, reason="PyObjC 없음 — 이 단계는 Mac 빌드 앱에서만")


@needs_quartz
def test_hdr_basis_matches_passes_with_the_real_conversion():
    detail = smoke_test.hdr_basis_matches()
    assert detail["max_diff"] <= 1
    assert detail["colours"] == len(smoke_test.BASIS_CHECK_COLOURS) > 256
    assert len(detail["grays"]) == len(smoke_test.BASIS_REPORT_GRAYS)


@needs_quartz
def test_hdr_basis_matches_fails_loudly_on_wrong_values():
    """깨지는 변경: 틀린 값(예: SDK 14.5 프로세스의 이름 붙은 ITUR_709처럼 밝은 값)인데 조용히 통과."""
    def brighter(src, dst, colours):
        return [tuple(min(255, v + 12) for v in c) for c in smoke_test.expected_hdr_srgb(colours)]

    with pytest.raises(AssertionError) as info:
        smoke_test.hdr_basis_matches(convert=brighter)
    message = str(info.value)
    gray_8 = smoke_test.expected_hdr_srgb([(8, 8, 8)])[0][0]
    assert "받은 값" in message and "기대 값" in message
    assert f"{gray_8 + 12}" in message and f"{gray_8}" in message


@needs_quartz
def test_hdr_basis_matches_fails_on_a_single_channel_off_by_two():
    """±1을 넘는 한 채널만 어긋나도 실패 — 유채색 표본도 본다(채널마다 따로 옮겨짐)."""
    target = next(c for c in smoke_test.BASIS_CHECK_COLOURS if len(set(c)) > 1)

    def one_off(src, dst, colours):
        got = smoke_test.expected_hdr_srgb(colours)
        i = colours.index(target)
        got[i] = (got[i][0], got[i][1], min(255, got[i][2] + 2) if got[i][2] < 254 else got[i][2] - 2)
        return got

    with pytest.raises(AssertionError, match=r"\(" + ", ".join(map(str, target)) + r"\)"):
        smoke_test.hdr_basis_matches(convert=one_off)


@needs_quartz
def test_default_basis_matches_passes_with_the_real_conversion():
    detail = smoke_test.default_basis_matches()
    assert detail["max_diff"] <= 1 and detail["colours"] == len(smoke_test.BASIS_CHECK_COLOURS)


@needs_quartz
def test_default_basis_matches_fails_loudly_on_wrong_values():
    """깨지는 변경: 기본 기준(SDR 모니터)의 값이 틀린데 조용히 통과 — 예: 직선 없는 순수 감마(어두운 회색이 다름)."""
    def darker(src, dst, colours):
        return [tuple(max(0, v - 3) for v in c) for c in smoke_test.expected_default_srgb(colours)]

    with pytest.raises(AssertionError, match=r"기본 색 기준.*받은 값.*기대 값"):
        smoke_test.default_basis_matches(convert=darker)


def test_step_is_registered_only_on_mac():
    assert smoke_test.platform_steps("darwin") == [("H.264 디코더 미리 깨우기", smoke_test.decoder_warmup),
                                                   ("HDR 색 기준", smoke_test.hdr_basis_matches),
                                                   ("기본 색 기준", smoke_test.default_basis_matches),
                                                   ("4K H.264 메모리 칩 판정", smoke_test.h264_memory_chip_probe)]
    for platform in ("win32", "linux"):
        assert smoke_test.platform_steps(platform) == []
    assert sys.platform != "darwin" or smoke_test.platform_steps() == smoke_test.platform_steps("darwin")
