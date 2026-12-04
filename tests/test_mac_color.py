import json, os, subprocess, sys
import pytest
from yesoncheck import mac_color, mac_prefs, ui_text, user_files

@pytest.mark.parametrize("env, expected", [({}, "auto"), ({"YESONCHECK_MAC_COLOR": ""}, "auto"),
                                           ({"YESONCHECK_MAC_COLOR": "OFF"}, "off"), ({"YESONCHECK_MAC_COLOR": "Auto"}, "auto")])
def test_color_mode_values(env, expected, monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    assert mac_color.color_mode(env) == expected

def test_color_mode_rejects_unknown():
    with pytest.raises(ValueError, match="YESONCHECK_MAC_COLOR"):
        mac_color.color_mode({"YESONCHECK_MAC_COLOR": "yes"})

@pytest.mark.parametrize("platform", ["win32", "linux"])
def test_on_outside_macos_is_an_error(monkeypatch, platform):
    monkeypatch.setattr(sys, "platform", platform)
    with pytest.raises(ValueError, match="macOS"):
        mac_color.color_mode({"YESONCHECK_MAC_COLOR": "on"})

def write_prefs(obj_or_text):
    path = mac_prefs.prefs_path(); os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(obj_or_text if isinstance(obj_or_text, str) else json.dumps(obj_or_text))
    return path

def test_missing_key_is_on():
    """(2026-12-04 사용자 결정으로 뒤집음 — 예전 이름 test_missing_key_is_off, 단언 `is False`) 키가 없으면 켬."""
    write_prefs({"playback_decoder": "ffmpeg"})
    assert mac_color.read_enabled() is True
    assert mac_color.PREF_KEY == "quicktime_color"

def test_color_default_is_on_when_key_missing():
    """키가 없으면(파일이 없는 것 포함) 켬 — 상수 하나(DEFAULT_ENABLED)를 따름 (사용자 결정 2026-12-04 '색 설정도 기본 켬').
    새 프로세스의 캐시 처음 값도 (켬, 기본값) — 시험의 처음(conftest의 reset_for_tests)은 기존 시험의 옛 길을 위해 끔."""
    assert mac_color.DEFAULT_ENABLED is True
    assert not os.path.exists(mac_prefs.prefs_path())
    assert mac_color.read_enabled() is True
    write_prefs({"playback_decoder": "ffmpeg", "fast_seek": False})
    assert mac_color.read_enabled() is True
    code = "from yesoncheck import mac_color; print(mac_color.preferred())"
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "(True, '기본값')"


def test_color_off_in_prefs_stays_off():
    """메뉴에서 끄면 prefs에 false가 적히고 다음에도 끔 — 기본이 켬이어도 적힌 값이 이김."""
    write_prefs({"quicktime_color": False})
    assert mac_color.read_enabled() is False


def test_non_bool_value_is_value_error():
    write_prefs({"quicktime_color": "yes"})
    with pytest.raises(ValueError, match="quicktime_color"):
        mac_color.read_enabled()

def test_broken_file_is_user_file_error_and_not_overwritten():
    path = write_prefs("{깨짐")
    with pytest.raises(user_files.UserFileError):
        mac_color.read_enabled()
    with pytest.raises(user_files.UserFileError):
        mac_color.save_enabled(True)
    assert open(path, encoding="utf-8").read() == "{깨짐"

def test_save_keeps_other_keys_and_rejects_non_bool():
    path = write_prefs({"playback_decoder": "ffmpeg", "slider_thumbnails": False})
    mac_color.save_enabled(True)
    assert json.load(open(path, encoding="utf-8")) == {"playback_decoder": "ffmpeg", "slider_thumbnails": False, "quicktime_color": True}
    with pytest.raises(TypeError):
        mac_color.save_enabled(1)
    assert json.load(open(path, encoding="utf-8"))["quicktime_color"] is True

def test_effective_env_beats_prefs(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    mac_color.set_preferred(True, mac_color.SOURCE_PREFS)
    assert mac_color.effective({"YESONCHECK_MAC_COLOR": "off"}) == (False, "환경 변수 YESONCHECK_MAC_COLOR=off")
    assert mac_color.effective({"YESONCHECK_MAC_COLOR": "on"}) == (True, "환경 변수 YESONCHECK_MAC_COLOR=on")
    assert mac_color.effective({}) == (True, "prefs.json")

def test_set_preferred_rejects_non_bool_and_keeps_cache():
    mac_color.set_preferred(True, mac_color.SOURCE_PREFS)
    with pytest.raises(TypeError):
        mac_color.set_preferred("on", mac_color.SOURCE_PREFS)
    assert mac_color.preferred() == (True, "prefs.json")

def test_active_needs_darwin_effective_and_no_failure(monkeypatch):
    monkeypatch.delenv("YESONCHECK_MAC_COLOR", raising=False)
    mac_color.set_preferred(True, mac_color.SOURCE_PREFS)
    monkeypatch.setattr(sys, "platform", "win32")
    assert mac_color.active() is False
    monkeypatch.setattr(sys, "platform", "darwin")
    assert mac_color.active() is True
    mac_color.fail_session("RuntimeError: 셰이더")
    assert mac_color.active() is False and mac_color.failed_reason() == "RuntimeError: 셰이더"
    mac_color.clear_failure()
    assert mac_color.active() is True

def test_conftest_pins_color_off():
    assert os.environ["YESONCHECK_MAC_COLOR"] == "off"
    assert mac_color.active() is False and mac_color.preferred() == (False, "기본값") and mac_color.failed_reason() is None

KO_TIP = ("Mac의 QuickTime Player가 보여 주는 색으로 그립니다 — 영상(mov·mp4)만, 이미지 시퀀스는 그대로. "
          "모니터마다 색이 다르게 보입니다(QuickTime과 같음). HDR은 제외.")

def test_texts_in_both_languages():
    keys = [mac_color.MENU_KEY, mac_color.TIP_KEY, mac_color.SCOPE_TIP_KEY, *mac_color.ENV_TIP_KEYS.values(),
            mac_color.NOT_GL_TIP_KEY, mac_color.FAILED_TIP_KEY]
    assert ui_text.missing() == []
    assert ui_text.text(mac_color.MENU_KEY) == "QuickTime과 같은 색 (Mac)"
    assert ui_text.text(mac_color.TIP_KEY) == KO_TIP
    assert ui_text.text(mac_color.NOT_GL_TIP_KEY) == "이 창은 GL 화면이 아니어서 쓸 수 없습니다"
    assert ui_text.text(mac_color.FAILED_TIP_KEY, reason="X") == "색 변환 실패 — 이 창은 변환 없이 그립니다: X"
    ui_text.set_language("en")
    assert all(ui_text.text(k, reason="X") and not any("가" <= ch <= "힣" for ch in ui_text.text(k, reason="X")) for k in keys)

def test_failure_line_is_the_spec_text():
    assert mac_color.FAILURE_LINE == "색 변환에 실패해 이 창은 색 변환 없이 그립니다 (설정 파일은 그대로)"

def test_module_imports_without_qt_or_pyobjc():
    code = "import sys, yesoncheck.mac_color; print(sorted(m for m in ('PyQt5', 'Quartz', 'objc', 'CoreMedia') if m in sys.modules))"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout.strip()
    assert out == "[]"


# ---- 색 기준 고르기·LUT 캐시 (Task 2) ----
import threading
import time
import numpy as np
from yesoncheck.mac_color import LutCache, LutKey, ColorConversionError


@pytest.mark.parametrize("ext, choice", [
    ({}, "default"),
    ({"CVImageBufferYCbCrMatrix": "ITU_R_709_2"}, "default"),                      # 행렬만
    ({"CVImageBufferColorPrimaries": "ITU_R_709_2", "CVImageBufferTransferFunction": "ITU_R_709_2"}, "default"),
    ({"CVImageBufferICCProfile": b"icc", "CVImageBufferColorPrimaries": "ITU_R_709_2"}, "icc"),  # 확장의 ICC가 먼저
    ({"CVImageBufferColorPrimaries": "SMPTE_C", "CVImageBufferTransferFunction": "ITU_R_709_2"}, "attachments"),
    ({"CVImageBufferColorPrimaries": "ITU_R_709_2", "CVImageBufferTransferFunction": "SMPTE_ST_428_1"}, "attachments"),
])
def test_basis_choice(ext, choice):
    assert mac_color.basis_choice(ext) == choice


def test_basis_key():
    assert mac_color.basis_key("kCGColorSpaceSRGB", b"x") == "kCGColorSpaceSRGB"
    assert mac_color.basis_key(None, b"abc") == "ICC:ba7816bf8f01cfea"
    with pytest.raises(ValueError):
        mac_color.basis_key(None, None)


def lut(v):
    return np.full((2, 2, 2, 3), v, np.uint16)


def test_get_builds_once_and_reports_ms():
    cache, calls = LutCache(capacity=2), []
    key = LutKey("K", 1)
    first, ms = cache.get(key, lambda: calls.append(1) or lut(1))
    again, ms2 = cache.get(key, lambda: calls.append(2) or lut(2))
    assert calls == [1] and first is again and isinstance(ms, float) and ms2 is None


def test_lru_drops_least_recently_used():
    cache = LutCache(capacity=2)
    a, b, c = LutKey("A", 1), LutKey("B", 1), LutKey("C", 1)
    cache.get(a, lambda: lut(1)); cache.get(b, lambda: lut(2)); cache.get(a, lambda: lut(9))   # a를 다시 씀
    cache.get(c, lambda: lut(3))                                                             # b가 나감
    built = []
    cache.get(b, lambda: built.append("b") or lut(2)); cache.get(c, lambda: built.append("c") or lut(3))
    assert built == ["b"]


def test_get_waits_for_running_prebuild():
    cache, gate, key = LutCache(), threading.Event(), LutKey("K", 7)
    def job(c):
        gate.wait(5); c.put(key, lut(5))
    cache.start_prebuild(job)
    assert cache.prebuilding()
    threading.Timer(0.05, gate.set).start()
    got, ms = cache.get(key, lambda: pytest.fail("미리 만들기를 기다리지 않고 다시 만듦"), wait_s=5)
    assert ms is None and int(got[0, 0, 0, 0]) == 5 and not cache.prebuilding()


def test_get_times_out_loudly():
    cache, gate = LutCache(), threading.Event()
    cache.start_prebuild(lambda c: gate.wait(5))
    try:
        with pytest.raises(ColorConversionError, match="끝나지 않았습니다"):
            cache.get(LutKey("K", 1), lambda: lut(1), wait_s=0.05)
    finally:
        gate.set()


def test_get_raises_prebuild_error_once_then_builds(capsys):
    cache = LutCache()
    t = cache.start_prebuild(lambda c: (_ for _ in ()).throw(RuntimeError("ColorSync 실패")))
    t.join(5)
    assert "[색] LUT 미리 만들기 실패" in capsys.readouterr().err and isinstance(cache.prebuild_error, RuntimeError)
    with pytest.raises(ColorConversionError) as error:
        cache.get(LutKey("K", 1), lambda: lut(1))
    assert isinstance(error.value.__cause__, RuntimeError)
    assert int(cache.get(LutKey("K", 1), lambda: lut(4))[0][0, 0, 0, 0]) == 4


def test_build_failure_propagates_and_caches_nothing():
    cache = LutCache()
    with pytest.raises(OSError):
        cache.get(LutKey("K", 1), lambda: (_ for _ in ()).throw(OSError("x")))
    assert int(cache.get(LutKey("K", 1), lambda: lut(3))[0][0, 0, 0, 0]) == 3


def test_constants_follow_the_spec():
    assert (mac_color.LUT_SIZE, mac_color.DEFAULT_BASIS_NAME) == (65, "kCGColorSpaceCoreMedia709")


def test_prebuild_base_exception_is_surfaced_and_waiter_released(capsys):
    cache = LutCache()
    def job(c):
        raise KeyboardInterrupt("끊김")
    cache.start_prebuild(job).join(5)
    assert not cache.prebuilding() and isinstance(cache.prebuild_error, KeyboardInterrupt)
    assert "[색] LUT 미리 만들기 실패" in capsys.readouterr().err
    with pytest.raises(ColorConversionError):
        cache.get(LutKey("K", 1), lambda: lut(1))


def test_prebuild_thread_is_marked_running_before_it_starts_and_is_a_named_daemon():
    cache, gate = LutCache(), threading.Event()
    seen = {}
    def job(c):
        seen["prebuilding"] = c.prebuilding(); gate.wait(5)
    thread = cache.start_prebuild(job)
    try:
        assert thread.daemon and thread.name == "color-lut-prebuild" and cache.prebuilding()
    finally:
        gate.set(); thread.join(5)
    assert seen == {"prebuilding": True}


def test_second_prebuild_while_running_is_an_error():
    cache, gate = LutCache(), threading.Event()
    thread = cache.start_prebuild(lambda c: gate.wait(5))
    try:
        with pytest.raises(RuntimeError, match="미리 만들기"):
            cache.start_prebuild(lambda c: None)
    finally:
        gate.set(); thread.join(5)


def test_clear_detaches_a_running_prebuild_without_blocking_or_leaking():
    cache, gate, key = LutCache(), threading.Event(), LutKey("K", 1)
    def job(c):
        gate.wait(5); c.put(key, lut(5))
    thread = cache.start_prebuild(job)
    cache.clear()                                    # 도는 중이어도 막히지 않음
    assert not cache.prebuilding()
    gate.set(); thread.join(5)
    assert not cache.prebuilding() and cache.prebuild_error is None
    assert int(cache.get(key, lambda: lut(8))[0][0, 0, 0, 0]) == 8   # 지난 일의 put이 새 캐시에 들어오지 않음
    cache.start_prebuild(lambda c: None).join(5)     # 지운 뒤 새로 시작할 수 있음


def test_reset_for_tests_clears_the_global_cache():
    mac_color.LUTS.put(LutKey("K", 1), lut(1))
    mac_color.reset_for_tests()
    assert mac_color.LUTS.get(LutKey("K", 1), lambda: lut(2))[1] is not None


# ---- HDR 모드 모니터 (끝 수정 5 — F15) ----


def test_hdr_constants():
    assert mac_color.HDR_BASIS_NAME == mac_color.HDR_BASIS_KEY == "kCGColorSpaceITUR_709"
    assert (mac_color.APPLE_VENDOR_ID, mac_color.HDR_RECHECK_S) == (0x610, 1.0)


@pytest.mark.parametrize("builtin, vendor, edr, hdr", [
    (False, 0x1E6D, 5.0, True),     # 외부·타사·HDR 켜짐
    (True, 0x1E6D, 5.0, False),     # 내장 화면
    (False, 0x610, 5.0, False),     # Apple 제조 (Studio Display·Pro Display XDR — 재지 못함, 지금 기준 그대로)
    (False, 0x1E6D, 1.0, False),    # HDR 꺼짐
    (False, 0x1E6D, 1.0001, True),  # 1을 조금이라도 넘으면
])
def test_hdr_video_display(builtin, vendor, edr, hdr):
    assert mac_color.hdr_video_display(builtin, vendor, edr) is hdr


@pytest.mark.parametrize("builtin, vendor, edr, hdr_mode, hdr", [
    (False, 0x1E6D, 1.0, True, True),    # EDR 값이 1.0으로 흔들려도 CoreDisplay가 'HDR 지원·켜짐'이면 HDR (과제 8 — 실측 결함)
    (False, 0x1E6D, 1.0, False, False),  # CoreDisplay가 아니라고 함
    (False, 0x1E6D, 1.0, None, False),   # CoreDisplay를 쓸 수 없음 — EDR 값만으로
    (True, 0x1E6D, 1.0, True, False),    # 내장 화면은 hdr_mode True여도
    (False, 0x610, 1.0, True, False),    # Apple 제조도
    (False, 0x1E6D, 5.0, False, True),   # 둘 중 하나면 (EDR 5.0)
    (False, 0x1E6D, 5.0, None, True),
])
def test_hdr_video_display_with_coredisplay_hdr_mode(builtin, vendor, edr, hdr_mode, hdr):
    """깨지는 변경: hdr_mode True를 무시함(같은 설정에서 EDR 값이 1.0과 5.0을 오가 LG ProRes가 QuickTime보다 18~20 밝음) · 내장·Apple 제조에도 씀."""
    assert mac_color.hdr_video_display(builtin, vendor, edr, hdr_mode=hdr_mode) is hdr


@pytest.mark.parametrize("key, hdr, expected", [
    (mac_color.DEFAULT_BASIS_KEY, True, mac_color.HDR_BASIS_KEY),
    (mac_color.DEFAULT_BASIS_KEY, False, mac_color.DEFAULT_BASIS_KEY),
    ("ICC:ba7816bf8f01cfea", True, "ICC:ba7816bf8f01cfea"),
    ("kCGColorSpaceSRGB", True, "kCGColorSpaceSRGB"),
    (mac_color.HDR_BASIS_KEY, True, mac_color.HDR_BASIS_KEY),
    (mac_color.HDR_BASIS_KEY, False, mac_color.HDR_BASIS_KEY),
])
def test_screen_basis_key(key, hdr, expected):
    assert mac_color.screen_basis_key(key, hdr) == expected


def test_get_does_not_wait_for_after_hook():
    """after(디코더 미리 깨우기)는 done.set() 뒤에 돎 — 미리 만든 열쇠의 get은 after가 끝나기를 기다리지 않고, prebuilding()도 거짓."""
    cache, gate, key = LutCache(), threading.Event(), LutKey("K", 1)
    entered = threading.Event()
    def after():
        entered.set(); gate.wait(5)
    thread = cache.start_prebuild(lambda c: c.put(key, lut(6)), after=after)
    try:
        assert entered.wait(5)
        started = time.monotonic()
        got, ms = cache.get(key, lambda: pytest.fail("미리 만든 LUT를 다시 만듦"), wait_s=5)
        assert time.monotonic() - started < 1.0
        assert ms is None and int(got[0, 0, 0, 0]) == 6 and not cache.prebuilding()
    finally:
        gate.set(); thread.join(5)


def test_after_hook_failure_is_contained(capsys):
    """job이 실패해도 after는 불림. after의 예외는 스레드 밖으로 나가지 않고 기록 + 트레이스백, prebuild_error는 job의 것 그대로."""
    cache, called = LutCache(), []
    def after():
        called.append(True); 1 / 0
    cache.start_prebuild(lambda c: 1 / 0, after=after).join(5)
    err = capsys.readouterr().err
    assert called == [True]
    assert "[색] LUT 미리 만들기 실패" in err and "[색] LUT 미리 만들기 뒤 일 실패" in err and err.count("ZeroDivisionError") == 2
    assert isinstance(cache.prebuild_error, ZeroDivisionError) and not cache.prebuilding()
    assert mac_color.PREBUILD_AFTER_FAILED_LOG == "[색] LUT 미리 만들기 뒤 일 실패"
