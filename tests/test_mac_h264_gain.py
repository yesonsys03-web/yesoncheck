"""H.264 RGB 배율 자가 보정 (yesoncheck/mac_h264_gain.py) — 프로세스에 한 번·prefs.json 캐시·못 구하면 218/219를 크게 알림.

measure()(진짜 디코드)와 mac_prefs.update_pref는 바꿔치기해 규칙만 본다. 진짜 VideoToolbox로 넣어 둔 클립을 재는 시험은 PyObjC가 있는
환경에서만 (importorskip). prefs.json은 conftest가 시험마다 새 HOME으로 — 사용자의 진짜 파일을 건드리지 않음.
"""
import os
import platform
import subprocess
import sys
import threading

import numpy as np
import pytest

from yesoncheck import mac_decoder_warmup, mac_h264_gain, mac_prefs
from yesoncheck.h264_gain import DEFAULT_GAIN, GainFit, GainFitError
from yesoncheck.mac_native_source import NativeCaptureError

WAIT_S = 10
FIT = GainFit(gain=0.99541, used=48, before=0.61, after=0.01)


# 캐시를 가르는 기계 모델은 `/usr/sbin/sysctl -n hw.model`(mac_h264_gain.machine_model)에서 옴 — 그 명령은 macOS에만 있고
# 앱도 이 모듈을 Mac의 네이티브 경로에서만 부름. 모델을 읽는 규칙(캐시·기록 줄)의 시험은 Mac에서만 돌림.
mac_only = pytest.mark.skipif(sys.platform != "darwin", reason="Mac 전용 — 기계 모델(sysctl hw.model)로 캐시를 가름")


def here():
    return {"macos": platform.mac_ver()[0], "arch": platform.machine(), "model": mac_h264_gain.machine_model(),
            "version": mac_h264_gain.CACHE_VERSION}


@pytest.fixture
def measured(monkeypatch):
    calls = []

    def fake():
        calls.append(1)
        return FIT

    monkeypatch.setattr(mac_h264_gain, "measure", fake)
    return calls


def stored():
    return mac_prefs.read_prefs().get(mac_h264_gain.PREF_KEY)


@mac_only
def test_gain_measures_once_then_writes_cache(measured, capsys):
    """처음엔 재고(기록 한 줄 stdout) prefs.json에 값·macOS 판·아키텍처·기계 모델·판본을 씀, 같은 프로세스의 두 번째는 재지도 기록하지도 않음."""
    assert mac_h264_gain.PREF_KEY == "h264_rgb_gain" and mac_h264_gain.CACHE_VERSION == 2
    assert mac_h264_gain.gain() == FIT.gain
    assert mac_h264_gain.gain() == FIT.gain
    assert measured == [1]
    assert stored() == {"gain": FIT.gain, **here()}
    captured = capsys.readouterr()
    lines = captured.out.splitlines()
    assert len(lines) == 1 and lines[0].startswith("[색] H.264 배율 잼: 0.99541 — 면 48개, 평균 오차 +0.61 → +0.01 · ")
    assert lines[0].endswith("ms") and captured.err == ""


@mac_only
def test_cached_value_is_used_without_decoding(monkeypatch, capsys):
    """이 Mac(같은 판·아키텍처·기계 모델·판본)이 저장해 둔 값이면 디코드 없이 그 값 — 기록 한 줄(stdout)."""
    mac_prefs.update_pref(mac_h264_gain.PREF_KEY, {"gain": 0.99555, **here()})

    def boom():
        raise AssertionError("캐시가 있는데 잼")

    monkeypatch.setattr(mac_h264_gain, "measure", boom)
    assert mac_h264_gain.gain() == 0.99555
    captured = capsys.readouterr()
    info = here()
    assert captured.out == mac_h264_gain.GAIN_CACHED_LOG.format(gain=0.99555, macos=info["macos"], arch=info["arch"], model=info["model"]) + "\n"
    assert captured.err == ""


@pytest.mark.parametrize("key, value", [("macos", "11.0"), ("arch", "arm64-다른"), ("model", "Mac14,3-다른"), ("version", 0)])
@mac_only
def test_other_macos_arch_or_version_measures_again(measured, capsys, key, value):
    """macOS를 올렸거나 다른 아키텍처(Rosetta 빌드)·다른 기계(마이그레이션으로 옮겨 온 prefs.json)·옛 판본이 쓴 값은 쓰지 않고 다시 재 덮어씀 — 사유 한 줄(stdout)."""
    old = {"gain": 0.99555, **here(), key: value}
    mac_prefs.update_pref(mac_h264_gain.PREF_KEY, old)
    assert mac_h264_gain.gain() == FIT.gain
    assert measured == [1]
    assert stored() == {"gain": FIT.gain, **here()}
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith("[색] H.264 배율을 다시 잼: ") and str(value) in out[0]
    assert out[1].startswith("[색] H.264 배율 잼: ")


@mac_only
def test_broken_cache_value_is_not_used(measured, capsys):
    """깨진 값(문자열 배율)은 쓰지 않고 크게(stderr에 repr) 알린 뒤 다시 재 그 키만 새 값으로 — 다른 키는 그대로."""
    mac_prefs.update_pref("playback_decoder", "ffmpeg")
    mac_prefs.update_pref(mac_h264_gain.PREF_KEY, {"gain": "1", **here()})
    assert mac_h264_gain.gain() == FIT.gain
    assert measured == [1]
    prefs = mac_prefs.read_prefs()
    assert prefs == {"playback_decoder": "ffmpeg", mac_h264_gain.PREF_KEY: {"gain": FIT.gain, **here()}}
    err = capsys.readouterr().err
    assert mac_h264_gain.GAIN_BROKEN_CACHE_LOG.format(value={"gain": "1", **here()}) in err
    assert "'gain': '1'" in err


@mac_only
def test_broken_prefs_file_is_not_overwritten(measured, capsys):
    """prefs.json 자체가 깨졌으면(UserFileError) 그 파일을 덮지 않음 — 트레이스백째 stderr, 잰 값은 이 프로세스에만."""
    path = mac_prefs.prefs_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write("{깨짐")
    assert mac_h264_gain.gain() == FIT.gain
    with open(path, encoding="utf-8") as f:
        assert f.read() == "{깨짐"
    captured = capsys.readouterr()
    assert "UserFileError" in captured.err and "Traceback" in captured.err
    assert "[색] H.264 배율 잼: " in captured.out


@mac_only
def test_save_failure_is_logged_and_value_kept(measured, monkeypatch, capsys):
    """저장 실패(OSError·잠금 시간 초과)는 트레이스백째 stderr 한 줄 — 잰 값은 그대로 쓰고 다음에 켤 때 다시 잼."""
    def fail(key, value, path=None):
        raise TimeoutError("잠금 시간 초과")

    monkeypatch.setattr(mac_prefs, "update_pref", fail)
    assert mac_h264_gain.gain() == FIT.gain
    err = capsys.readouterr().err
    assert err.startswith(mac_h264_gain.GAIN_SAVE_FAILED_LOG.format(reason="TimeoutError: 잠금 시간 초과") + "\n")
    assert "Traceback" in err
    assert mac_h264_gain.gain() == FIT.gain and measured == [1]


@pytest.mark.parametrize("error", [NativeCaptureError("AVFoundation으로 영상을 열지 못했습니다", "/x/h264_warmup.mov"),
                                   GainFitError("맞춘 배율 1.03000이 허용 범위 밖")])
@mac_only
def test_measure_failure_uses_default_loudly(monkeypatch, capsys, error):
    """못 구하면(열기 실패·범위 밖) 218/219를 쓰고 크게(사유·트레이스백 stderr) — 1.0이 아님(그러면 +1이 말없이 남음), prefs에 쓰지 않음,
    같은 프로세스의 두 번째는 다시 재지도 기록하지도 않음."""
    calls = []

    def broken():
        calls.append(1)
        raise error

    monkeypatch.setattr(mac_h264_gain, "measure", broken)
    assert DEFAULT_GAIN == 218 / 219
    assert mac_h264_gain.gain() == DEFAULT_GAIN
    captured = capsys.readouterr()
    line = mac_h264_gain.GAIN_DEFAULT_LOG.format(gain=DEFAULT_GAIN, reason=f"{type(error).__name__}: {error}")
    assert captured.err.startswith(line + "\n") and "Traceback" in captured.err
    assert "218/219" in line
    assert captured.out == ""
    assert not os.path.exists(mac_prefs.prefs_path())
    assert mac_h264_gain.gain() == DEFAULT_GAIN
    assert calls == [1]
    assert capsys.readouterr() == ("", "")


def test_concurrent_calls_measure_once(monkeypatch):
    """깨우기 스레드와 첫 H.264 그리기가 함께 불러도 한 번만 잼 (잠금 아래) — 둘 다 같은 값."""
    calls = []
    entered = threading.Event()
    release = threading.Event()

    def slow():
        calls.append(1)
        entered.set()
        assert release.wait(WAIT_S)
        return FIT

    monkeypatch.setattr(mac_h264_gain, "measure", slow)
    got = []
    threads = [threading.Thread(target=lambda: got.append(mac_h264_gain.gain())) for _ in range(2)]
    threads[0].start()
    assert entered.wait(WAIT_S)
    threads[1].start()
    release.set()
    for t in threads:
        t.join(WAIT_S)
    assert calls == [1] and got == [FIT.gain, FIT.gain]


@mac_only
def test_machine_model_is_the_sysctl_value():
    """기계 모델은 /usr/sbin/sysctl -n hw.model 그대로(지어내지 않음 — 빈 값·실패는 RuntimeError)."""
    result = subprocess.run(["/usr/sbin/sysctl", "-n", "hw.model"], capture_output=True, text=True, check=True)
    assert mac_h264_gain.machine_model() == result.stdout.strip() != ""


@mac_only
def test_v1_cache_without_model_measures_again_quietly(measured, capsys):
    """판본 1(모델 키 없음)이 쓴 값은 깨짐이 아니라 '다시 잼'(stdout 한 줄, stderr 없음) — 재서 모델과 함께 덮어씀.

    깨지는 변경: CACHE_VERSION을 올리지 않으면 판본 1이 그대로 맞아 모델 없이 옛 값을 씀(키 없음 → 깨짐)."""
    mac_prefs.update_pref(mac_h264_gain.PREF_KEY, {"gain": 0.99555, "macos": platform.mac_ver()[0], "arch": platform.machine(), "version": 1})
    assert mac_h264_gain.gain() == FIT.gain and measured == [1]
    assert stored() == {"gain": FIT.gain, **here()}
    captured = capsys.readouterr()
    assert captured.err == ""
    assert captured.out.splitlines()[0] == mac_h264_gain.GAIN_REMEASURE_LOG.format(reason="저장 판본 1 → 2")


@mac_only
def test_model_lookup_failure_measures_without_cache(measured, monkeypatch, capsys):
    """기계 모델을 얻지 못하면 값을 지어내지 않고 기록 한 줄(사유·트레이스백 stderr) — 그 실행은 캐시를 읽지도 쓰지도 않고 재기만.

    깨지는 변경: 모델 대신 빈 값·'unknown'으로 캐시를 읽거나 쓰면 저장된 값이 쓰이거나 prefs.json이 바뀜."""
    mac_prefs.update_pref(mac_h264_gain.PREF_KEY, {"gain": 0.99555, **here()})
    before = mac_prefs.read_prefs()

    def fail():
        raise RuntimeError("sysctl hw.model 실패")

    monkeypatch.setattr(mac_h264_gain, "machine_model", fail)
    assert mac_h264_gain.gain() == FIT.gain and measured == [1]
    assert mac_prefs.read_prefs() == before
    captured = capsys.readouterr()
    assert captured.err.startswith(mac_h264_gain.GAIN_MODEL_UNKNOWN_LOG.format(reason="RuntimeError: sysctl hw.model 실패") + "\n")
    assert "Traceback" in captured.err
    assert "[색] H.264 배율 잼: " in captured.out


@mac_only
def test_saving_happens_outside_the_process_lock(measured, monkeypatch):
    """prefs.json 저장(update_pref — 파일 잠금, 한도 10초)이 막혀 있는 동안에도 다른 스레드의 gain()은 기다리지 않고 바로 값을 받음 — 저장은 한 번.

    깨지는 변경: _LOCK을 쥔 채 저장하면 둘째 스레드가 저장이 끝날 때까지 멈춤(아래 wait가 시간 초과)."""
    saving = threading.Event()
    release = threading.Event()
    saves = []
    real = mac_prefs.update_pref

    def blocked(key, value, path=None):
        saves.append(value)
        saving.set()
        assert release.wait(WAIT_S)
        return real(key, value, path)

    monkeypatch.setattr(mac_prefs, "update_pref", blocked)
    first = threading.Thread(target=mac_h264_gain.gain)
    first.start()
    try:
        assert saving.wait(WAIT_S)
        got = []
        second = threading.Thread(target=lambda: got.append(mac_h264_gain.gain()))
        second.start()
        second.join(WAIT_S)
        assert not second.is_alive() and got == [FIT.gain]
    finally:
        release.set()
        first.join(WAIT_S)
    assert measured == [1] and len(saves) == 1
    assert stored() == {"gain": FIT.gain, **here()}


def test_module_imports_without_pyobjc():
    """PyObjC를 막은 새 프로세스에서도 import되고 PyObjC 모듈이 불러지지 않음 (Windows 빌드의 모듈 검사)."""
    code = ("import sys\n"
            "class Block:\n"
            "    def find_spec(self, name, path=None, target=None):\n"
            "        if name.split('.')[0] in ('objc', 'AVFoundation', 'CoreMedia', 'Quartz', 'Foundation', 'VideoToolbox'):\n"
            "            raise ImportError('막음: ' + name)\n"
            "sys.meta_path.insert(0, Block())\n"
            "from yesoncheck import mac_h264_gain\n"
            "print('RESULT', mac_h264_gain.PREF_KEY, sorted(n for n in ('objc', 'AVFoundation', 'yesoncheck.mac_native_source') "
            "if n in sys.modules))\n")
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert result.stdout.strip().splitlines()[-1] == "RESULT h264_rgb_gain []"


def test_real_clip_420v_reads_the_patch_values():
    """진짜 VideoToolbox의 420v 첫 프레임에서 면 가운데 YCbCr가 넣은 값(PATCH_VALUES)과 ±1, 32BGRA도 같은 수의 면."""
    pytest.importorskip("AVFoundation", reason="PyObjC 없음 — 진짜 디코드는 Mac lock을 설치한 환경에서")
    ycc, rgb, uniform = mac_h264_gain.decode_clip_patches()
    expected = np.array(mac_decoder_warmup.PATCH_VALUES, dtype=np.float64)
    assert ycc.shape == rgb.shape == expected.shape == (50, 3) and uniform.shape == (50,)
    assert np.abs(ycc - expected).max() <= 1, np.abs(ycc - expected).max(0)


def test_real_clip_gain_is_in_range(capsys):
    """진짜 VideoToolbox로 넣어 둔 클립의 배율이 [0.99, 1.001] 안, 보정 뒤 부호 있는 평균 |오차| < 0.15, 면 40개 이상 — 잰 값·시간은 출력."""
    pytest.importorskip("AVFoundation", reason="PyObjC 없음 — 진짜 디코드는 Mac lock을 설치한 환경에서")
    fit = mac_h264_gain.measure()
    assert 0.99 <= fit.gain <= 1.001, fit
    assert abs(fit.after) < 0.15 and fit.used >= 40, fit
    assert mac_h264_gain.gain() == fit.gain  # 결정적 디코드 — 같은 값
    out = capsys.readouterr().out
    assert out.startswith("[색] H.264 배율 잼: ")
    with capsys.disabled():
        print(f"\n[시험 출력] {out.strip()} (before {fit.before:+.4f}, after {fit.after:+.4f}, gain {fit.gain:.6f})")
