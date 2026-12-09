"""실행 시험(yesoncheck/smoke_test.py)의 '4K H.264 메모리 칩 판정' 단계(Mac만) 단위 시험 — 소스 실행에서 단계 함수를 직접 부름.

이 단계가 진짜로 지키는 것은 빌드한 앱 안에서 libSystem(절대 경로)을 열어 sysctl로 칩을 가를 수 있는지이고(앱 안에서는 판정 실패가 기록 한
줄 + 기본 20%뿐이라 Apple Silicon Mac이 말없이 20%로 남음) 그것은 CI의 빌드 앱 smoke가 본다(arm64 러너 True·Intel 러너 False). 여기서는
단계 자체: 판정 값을 단언하지 않고 그대로 적음, 판정이 실패하면 그 예외로 크게 실패.
진짜 칩 대신 판정 부품(mac_h264_cache._sysctl_int)을 바꿔치기함 — conftest의 autouse가 시험마다 Intel로 고정해 둠.
"""

import sys

import pytest

from yesoncheck import mac_h264_cache, smoke_test

mac_only = pytest.mark.skipif(sys.platform != "darwin", reason="진짜 sysctl은 macOS에서만")


def set_hardware(monkeypatch, answers):
    """sysctl 대답 — answers: {이름: 값(없으면 ENOENT = None), 예외 인스턴스면 그것을 던짐}."""
    def fake(name):
        value = answers.get(name)
        if isinstance(value, BaseException):
            raise value
        return value
    monkeypatch.setattr(mac_h264_cache, "_sysctl_int", fake)


@pytest.mark.parametrize("answers, expected", [
    ({"hw.optional.arm64": 1}, True),
    ({"sysctl.proc_translated": 1}, True),  # Intel 빌드를 Rosetta로
    ({}, False),  # Intel Mac — 두 이름이 없음
])
def test_step_records_the_answer_without_judging_it(monkeypatch, answers, expected):
    set_hardware(monkeypatch, answers)
    detail = smoke_test.h264_memory_chip_probe()
    assert detail["apple_silicon"] is expected
    assert set(detail) == {"apple_silicon", "machine"}


def test_step_fails_loudly_when_the_probe_fails(monkeypatch):
    """판정이 실패하면 앱처럼 20%로 넘어가지 않고 그 예외 그대로 — smoke가 실패로 적음."""
    set_hardware(monkeypatch, {"hw.optional.arm64": OSError(13, "Permission denied")})
    with pytest.raises(OSError, match="Permission denied"):
        smoke_test.h264_memory_chip_probe()


@mac_only
def test_step_with_the_real_sysctl(monkeypatch):
    monkeypatch.setattr(mac_h264_cache, "_sysctl_int", mac_h264_cache.read_sysctl_int)
    detail = smoke_test.h264_memory_chip_probe()
    print(f"[실제 하드웨어] {detail}")
    assert isinstance(detail["apple_silicon"], bool)
