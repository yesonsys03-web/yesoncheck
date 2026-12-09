"""4K H.264 메모리의 기본값 — Apple Silicon Mac은 기본 끔, Intel Mac은 기본 20% 그대로 (2026-12-09).

판정은 하드웨어 기준: sysctlbyname("hw.optional.arm64")가 1이거나 sysctl.proc_translated가 1이면 Apple Silicon (Intel 빌드를 Rosetta로
돌리는 M1은 proc_translated가 1 — 코드는 두 이름을 다 읽고 platform.machine()은 읽지 않음, 그때 그 값은 x86_64). 두 이름이 없으면(ENOENT —
Intel Mac) Apple Silicon 아님. 그 밖의 실패는 한 번 기록하고 기존 기본값(20%) — 실패를 Apple Silicon으로 치지 않음. 저장한 값(prefs.json)·
환경 변수는 그대로 기본값을 이김(저장한 값이 있으면 판정하지 않음). libSystem은 이름 찾기 없이 절대 경로로 엶(빌드한 앱).

진짜 M1은 여기서 돌릴 수 없어 판정 부품(mac_h264_cache._sysctl_int)을 바꿔치기해 네 경우(Apple Silicon·Rosetta·Intel·판정 실패)를 본다.
conftest의 자동 픽스처가 시험 앞뒤로 Intel로 고정해 두므로(M1 러너에서도 기존 시험이 같게) 여기서 필요한 경우만 바꾼다.
"""
import os
import platform
import sys

import pytest

from tests.native_fakes import new_player  # noqa: F401 (픽스처)
from tests.test_decoder_menu import make_player  # noqa: F401 (픽스처)
from tests.test_h264_cache_player import color_applies, mac_only, native_auto  # noqa: F401 (픽스처)
from yesoncheck import app, mac_h264_cache, mac_prefs, ui_text


def set_hardware(monkeypatch, answers):
    """sysctl 대답을 정함 — answers: {이름: 값(없으면 ENOENT = None, 예외 인스턴스면 그것을 던짐)}."""
    def fake(name):
        value = answers.get(name)
        if isinstance(value, BaseException):
            raise value
        return value
    monkeypatch.setattr(mac_h264_cache, "_sysctl_int", fake)
    mac_h264_cache.forget_hardware_default()


APPLE_SILICON = {"hw.optional.arm64": 1}
ROSETTA = {"sysctl.proc_translated": 1}  # Intel 빌드를 M1에서 — 코드가 proc_translated도 읽는지 보려고 arm64 키는 비워 둠(platform.machine()은 x86_64)
INTEL = {}  # hw.optional.arm64 없음 (ENOENT)
FAILS = {"hw.optional.arm64": OSError(13, "Permission denied")}


def write_prefs(text):
    path = mac_prefs.prefs_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


# ---------------------------------------------------------------- 기본값 네 경우

@pytest.mark.parametrize("answers, expected", [
    (APPLE_SILICON, (0, "기본값 — Apple Silicon")),
    (ROSETTA, (0, "기본값 — Apple Silicon")),
    (INTEL, (20, "기본값")),
])
def test_default_follows_hardware(monkeypatch, answers, expected):
    monkeypatch.setattr(sys, "platform", "darwin")
    set_hardware(monkeypatch, answers)
    assert (mac_h264_cache.default_percent(), mac_h264_cache.default_source()) == expected
    assert mac_h264_cache.read_percent() == expected[0]  # 키가 없는 prefs


def test_rosetta_is_apple_silicon_even_though_machine_says_x86(monkeypatch):
    """Rosetta 아래의 모습 — 코드는 platform.machine()을 읽지 않음: 아래 바꿔치기는 그 상황(x86_64)을 보이려는 것일 뿐 판정에 닿지 않음."""
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(platform, "machine", lambda: "x86_64")  # 읽지 않음을 보이려고 (판정은 sysctl만)
    set_hardware(monkeypatch, ROSETTA)
    assert mac_h264_cache.default_percent() == 0


def test_detection_failure_is_logged_once_and_keeps_20(monkeypatch, capsys):
    """판정 실패 = Apple Silicon으로 치지 않음(Intel Mac에서 기능이 몰래 꺼지지 않게) — 기록 한 줄(까닭) + 트레이스백, 기본 20%."""
    monkeypatch.setattr(sys, "platform", "darwin")
    set_hardware(monkeypatch, FAILS)
    assert (mac_h264_cache.default_percent(), mac_h264_cache.default_source()) == (20, "기본값")
    assert mac_h264_cache.default_percent() == 20  # 두 번째 부름은 다시 기록하지 않음
    captured = capsys.readouterr()
    lines = [line for line in captured.out.splitlines() if "판정" in line]
    assert len(lines) == 1 and lines[0].startswith("[H.264 메모리]") and "Permission denied" in lines[0] and "20%" in lines[0]
    assert "Traceback" in captured.err and "Permission denied" in captured.err


def test_non_mac_never_probes(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")

    def boom(name):
        raise AssertionError("macOS 밖에서는 sysctl을 부르지 않음")
    monkeypatch.setattr(mac_h264_cache, "_sysctl_int", boom)
    mac_h264_cache.forget_hardware_default()
    assert mac_h264_cache.default_percent() == 20


@mac_only
def test_real_sysctl_reports_missing_key_as_none():
    """진짜 sysctlbyname — 없는 이름은 ENOENT → None (예외 아님)."""
    from yesoncheck.mac_h264_cache import read_sysctl_int as _sysctl_int  # conftest가 _sysctl_int를 바꿔 두므로 진짜 함수
    assert _sysctl_int("hw.yesoncheck_no_such_key") is None
    assert _sysctl_int("hw.ncpu") > 0


# ---------------------------------------------------------------- libSystem은 절대 경로로 (빌드한 앱에서도 이름 찾기 없이)

def refuse_name_lookup(monkeypatch):
    """ctypes.util.find_library를 부르면 실패하게 — 빌드한 앱(PyInstaller)에서 이름 찾기가 실패하는 경우를 흉내. 한 번만 묶은 라이브러리도
    잊게 함(시험 뒤 되돌림)."""
    import ctypes.util

    def refuse(name):
        raise AssertionError(f"ctypes.util.find_library({name!r})를 부름 — libSystem은 절대 경로로 열어야 함")
    monkeypatch.setattr(ctypes.util, "find_library", refuse)
    monkeypatch.setattr(mac_h264_cache, "_libc_cache", None)


def test_libsystem_is_opened_by_absolute_path(monkeypatch):
    """sysctlbyname을 묶는 라이브러리는 이름 찾기 없이 절대 경로 /usr/lib/libSystem.B.dylib로 엶 — 빌드한 앱에서 이름 찾기가 실패하면 판정
    실패 → Apple Silicon Mac도 기본 20%로 남음(이 기본값의 쓸모가 사라짐). 가짜 CDLL로 받은 경로만 봄 — 세 플랫폼."""
    import ctypes
    from types import SimpleNamespace

    refuse_name_lookup(monkeypatch)
    opened = []

    def fake_cdll(path, use_errno=False):
        opened.append((path, use_errno))
        return SimpleNamespace(sysctlbyname=SimpleNamespace())
    monkeypatch.setattr(ctypes, "CDLL", fake_cdll)
    mac_h264_cache._libc()
    assert opened == [("/usr/lib/libSystem.B.dylib", True)]


@mac_only
def test_real_libsystem_opens_without_name_lookup(monkeypatch):
    """진짜 libSystem을 절대 경로로 — 이름 찾기를 막아도 sysctl을 읽음(macOS 11부터 디스크에 그 파일이 없어도 dyld 공유 캐시에서 열림)."""
    refuse_name_lookup(monkeypatch)
    assert mac_h264_cache.read_sysctl_int("hw.ncpu") > 0
    assert mac_h264_cache.read_sysctl_int("hw.yesoncheck_no_such_key") is None


# ---------------------------------------------------------------- 시작 기록 줄

@pytest.mark.parametrize("answers, line", [
    (APPLE_SILICON, "[H.264 메모리] 설정: 끔 (기본값 — Apple Silicon)"),
    (ROSETTA, "[H.264 메모리] 설정: 끔 (기본값 — Apple Silicon)"),
    (INTEL, "[H.264 메모리] 설정: 20% (기본값)"),
])
def test_start_log_line(h264_cache_auto, monkeypatch, capsys, answers, line):
    monkeypatch.setattr(sys, "platform", "darwin")
    set_hardware(monkeypatch, answers)
    app.load_h264_cache()
    assert line in capsys.readouterr().out
    assert mac_h264_cache.preferred()[0] == (0 if answers is not INTEL else 20)


def test_start_log_line_on_detection_failure(h264_cache_auto, monkeypatch, capsys):
    monkeypatch.setattr(sys, "platform", "darwin")
    set_hardware(monkeypatch, FAILS)
    app.load_h264_cache()
    assert "[H.264 메모리] 설정: 20% (기본값)" in capsys.readouterr().out


# ---------------------------------------------------------------- 저장한 값·환경 변수가 이김

@pytest.mark.parametrize("text, expected", [
    ('{"h264_memory_cache": 30}', (30, "prefs.json")),
    ('{"h264_memory_cache": 20}', (20, "prefs.json")),
    ('{"h264_memory_cache": 0}', (0, "prefs.json")),
])
def test_saved_value_wins_on_apple_silicon(h264_cache_auto, monkeypatch, capsys, text, expected):
    monkeypatch.setattr(sys, "platform", "darwin")
    set_hardware(monkeypatch, APPLE_SILICON)
    write_prefs(text)
    app.load_h264_cache()
    assert mac_h264_cache.effective() == expected


def test_saved_value_does_not_probe_the_hardware(h264_cache_auto, monkeypatch, capsys):
    """저장한 값이 있으면 판정하지 않음 — 판정이 실패하는 Mac에서 쓸데없는 '판정 실패' 기록·트레이스백이 찍히지 않게. 키가 없으면 판정하는
    것은 위 test_default_follows_hardware."""
    monkeypatch.setattr(sys, "platform", "darwin")
    asked = []

    def probe(name):
        asked.append(name)
        raise OSError(13, "Permission denied")
    monkeypatch.setattr(mac_h264_cache, "_sysctl_int", probe)
    mac_h264_cache.forget_hardware_default()
    write_prefs('{"h264_memory_cache": 30}')
    assert mac_h264_cache.read_percent() == 30
    app.load_h264_cache()
    assert mac_h264_cache.effective() == (30, "prefs.json")
    assert asked == []
    captured = capsys.readouterr()
    assert "판정 실패" not in captured.out and "Traceback" not in captured.err


def test_env_var_wins_on_apple_silicon(monkeypatch, capsys):
    monkeypatch.setattr(sys, "platform", "darwin")
    set_hardware(monkeypatch, APPLE_SILICON)
    monkeypatch.setenv(mac_h264_cache.MODE_ENV, "12.5")
    app.load_h264_cache()
    assert mac_h264_cache.effective() == (12.5, "환경 변수 YESONCHECK_MAC_H264_CACHE=12.5")
    assert "설정: 12.5% (환경 변수" in capsys.readouterr().out


# ---------------------------------------------------------------- 메뉴의 (기본) 자리

def default_marked(player):
    return [p for p, action in player.h264_cache_actions.items() if action.text().endswith((" (기본)", " (default)"))]


@mac_only
@pytest.mark.parametrize("answers, marked, off_text", [
    (APPLE_SILICON, [0], "끔 (기본)"),
    (ROSETTA, [0], "끔 (기본)"),
    (INTEL, [20], "끔"),
    (FAILS, [20], "끔"),
])
def test_menu_default_suffix_sits_on_this_macs_default(make_player, h264_cache_auto, native_auto, color_applies, monkeypatch, capsys,
                                                       answers, marked, off_text):
    set_hardware(monkeypatch, answers)
    app.load_h264_cache()
    player = make_player()
    assert default_marked(player) == marked
    assert player.h264_cache_actions[0].text() == off_text
    assert [p for p, a in player.h264_cache_actions.items() if a.isChecked()] == [0 if answers in (APPLE_SILICON, ROSETTA) else 20]


@mac_only
def test_menu_default_suffix_survives_language_switch(make_player, h264_cache_auto, native_auto, color_applies, monkeypatch, capsys):
    set_hardware(monkeypatch, APPLE_SILICON)
    app.load_h264_cache()
    player = make_player()
    player.set_ui_language("en")
    assert player.h264_cache_actions[0].text() == "Off (default)" and default_marked(player) == [0]
    player.set_ui_language("ko")
    assert player.h264_cache_actions[0].text() == "끔 (기본)" and default_marked(player) == [0]


@mac_only
def test_menu_default_suffix_stays_on_default_when_saved_value_differs(make_player, h264_cache_auto, native_auto, color_applies,
                                                                       monkeypatch, capsys):
    """저장한 값이 30%여도 '(기본)'은 이 Mac의 기본 항목(끔) 자리 — 체크만 30%로."""
    set_hardware(monkeypatch, APPLE_SILICON)
    write_prefs('{"h264_memory_cache": 30}')
    app.load_h264_cache()
    player = make_player()
    assert default_marked(player) == [0]
    assert [p for p, a in player.h264_cache_actions.items() if a.isChecked()] == [30]


# ---------------------------------------------------------------- 진짜 하드웨어 (Apple Silicon CI 러너가 증거)

@mac_only
def test_real_hardware_probe_matches_this_machine(monkeypatch, capsys):
    """conftest의 Intel 고정을 이 시험만 풀고 진짜 sysctl로 판정 — arm64 CI 러너에서는 Apple Silicon 갈래의 진짜 증거, Intel Mac에서는 Intel 갈래.
    읽은 값은 CI 기록에 찍음(-s 없이도 실패 때 보임)."""
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(mac_h264_cache, "_sysctl_int", mac_h264_cache.read_sysctl_int)
    mac_h264_cache.forget_hardware_default()
    machine = platform.machine()
    arm64_key = mac_h264_cache.read_sysctl_int("hw.optional.arm64")
    translated = mac_h264_cache.read_sysctl_int("sysctl.proc_translated")
    default = (mac_h264_cache.default_percent(), mac_h264_cache.default_source())
    print(f"[실제 하드웨어] platform.machine()={machine} hw.optional.arm64={arm64_key} sysctl.proc_translated={translated} 기본값={default}")
    if machine == "arm64":
        assert arm64_key == 1
        assert default == (0, "기본값 — Apple Silicon")
    elif translated == 1:  # Rosetta 아래의 x86_64 — 실제 칩은 Apple Silicon
        assert default == (0, "기본값 — Apple Silicon")
    else:
        assert machine == "x86_64" and not arm64_key
        assert default == (20, "기본값")
