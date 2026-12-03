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

def test_missing_key_is_off():
    write_prefs({"playback_decoder": "ffmpeg"})
    assert mac_color.read_enabled() is False
    assert mac_color.PREF_KEY == "quicktime_color"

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
