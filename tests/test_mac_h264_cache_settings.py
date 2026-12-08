"""(Mac) 4K H.264 메모리 캐시의 설정 층 — 순수 설정 모듈(mac_h264_cache)·app의 시작 읽기·검증·글자 표 키·conftest 고정.
tests/test_mac_fast_seek_settings.py를 본뜸."""
import os
import sys

import pytest

from yesoncheck import app, mac_h264_cache, mac_prefs, ui_text, user_files

mac_only = pytest.mark.skipif(sys.platform != "darwin", reason="Mac 전용 설정")


def write_prefs(text):
    path = mac_prefs.prefs_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    return path


def read_text(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


# ---------------------------------------------------------------- 순수 규칙 (mac_h264_cache)

def test_mode_values(monkeypatch):
    """없거나 비면 auto, auto·off는 대소문자 무시, 숫자는 0 < p ≤ 50 (소수 가능), 그 밖은 ValueError, macOS 밖의 숫자도 ValueError."""
    env = mac_h264_cache.MODE_ENV
    assert env == "YESONCHECK_MAC_H264_CACHE" and mac_h264_cache.LOG_PREFIX == "[H.264 메모리]"
    monkeypatch.setattr(sys, "platform", "darwin")
    assert mac_h264_cache.cache_mode({}) == "auto"
    assert mac_h264_cache.cache_mode({env: ""}) == "auto"
    assert mac_h264_cache.cache_mode({env: "AUTO"}) == "auto"
    assert mac_h264_cache.cache_mode({env: "Off"}) == "off"
    assert mac_h264_cache.cache_mode({env: "5"}) == 5.0
    assert mac_h264_cache.cache_mode({env: "0.5"}) == 0.5
    assert mac_h264_cache.cache_mode({env: "50"}) == 50.0
    for bad in ("0", "51", "x", "-3", "nan"):
        with pytest.raises(ValueError, match=env):
            mac_h264_cache.cache_mode({env: bad})
    monkeypatch.setattr(sys, "platform", "win32")
    with pytest.raises(ValueError, match="macOS"):
        mac_h264_cache.cache_mode({env: "5"})
    assert mac_h264_cache.cache_mode({env: "off"}) == "off"
    assert mac_h264_cache.cache_mode({env: "auto"}) == "auto"


def test_constants():
    assert mac_h264_cache.PREF_KEY == "h264_memory_cache"
    assert mac_h264_cache.PERCENTS == (0, 10, 20, 30, 40, 50) and mac_h264_cache.DEFAULT_PERCENT == 20
    assert mac_h264_cache.SETTINGS_TITLE == "4K H.264 메모리 설정"


def test_read_missing_key_is_default_20():
    """키가 없으면(파일이 없는 것 포함) DEFAULT_PERCENT — 다른 키는 보지 않음."""
    assert not os.path.exists(mac_prefs.prefs_path())
    assert mac_h264_cache.read_percent() == 20
    write_prefs('{"playback_decoder": "ffmpeg", "fast_seek": false}')
    assert mac_h264_cache.read_percent() == 20
    write_prefs('{"h264_memory_cache": 30}')
    assert mac_h264_cache.read_percent() == 30
    write_prefs('{"h264_memory_cache": 0}')
    assert mac_h264_cache.read_percent() == 0


@pytest.mark.parametrize("raw", ["true", "15", '"20"', "20.0", "null", "[20]", "60"])
def test_read_rejects_bool_and_unknown_percent(raw):
    write_prefs('{"h264_memory_cache": %s}' % raw)
    with pytest.raises(ValueError, match="h264_memory_cache"):
        mac_h264_cache.read_percent()


def test_broken_prefs_raises_user_file_error():
    write_prefs("{깨짐")
    with pytest.raises(user_files.UserFileError):
        mac_h264_cache.read_percent()


def test_save_touches_only_its_key():
    path = write_prefs('{"playback_decoder": "ffmpeg", "fast_seek": true, "open_with_apps": ["/A.app"]}')
    mac_h264_cache.save_percent(30)
    assert mac_prefs.read_prefs() == {"playback_decoder": "ffmpeg", "fast_seek": True, "open_with_apps": ["/A.app"], "h264_memory_cache": 30}
    before = read_text(path)
    for bad, error in ((True, TypeError), ("20", TypeError), (20.0, TypeError), (15, ValueError), (60, ValueError)):
        with pytest.raises(error, match="h264_memory_cache"):
            mac_h264_cache.save_percent(bad)
    assert read_text(path) == before


def test_set_preferred_validates():
    assert mac_h264_cache.preferred() == (20, "기본값")
    mac_h264_cache.set_preferred(0, mac_h264_cache.SOURCE_PREFS)
    assert mac_h264_cache.preferred() == (0, "prefs.json")
    for bad, error in ((True, TypeError), ("20", TypeError), (15, ValueError)):
        with pytest.raises(error):
            mac_h264_cache.set_preferred(bad, mac_h264_cache.SOURCE_PREFS)
    assert mac_h264_cache.preferred() == (0, "prefs.json")


def test_effective_env_overrides_prefs(monkeypatch):
    """환경 변수 off·숫자가 캐시보다 먼저, auto면 캐시. 숫자는 그 값 그대로(소수 포함)."""
    env = mac_h264_cache.MODE_ENV
    monkeypatch.setattr(sys, "platform", "darwin")
    mac_h264_cache.set_preferred(30, mac_h264_cache.SOURCE_PREFS)
    assert mac_h264_cache.effective({}) == (30, "prefs.json")
    assert mac_h264_cache.effective({env: "auto"}) == (30, "prefs.json")
    assert mac_h264_cache.effective({env: "off"}) == (0, "환경 변수 YESONCHECK_MAC_H264_CACHE=off")
    assert mac_h264_cache.effective({env: "OFF"}) == (0, "환경 변수 YESONCHECK_MAC_H264_CACHE=off")
    assert mac_h264_cache.effective({env: "0.5"}) == (0.5, "환경 변수 YESONCHECK_MAC_H264_CACHE=0.5")
    assert mac_h264_cache.effective({env: "off"})[1].startswith(mac_h264_cache.ENV_SOURCE_PREFIX)
    monkeypatch.setenv(env, "off")
    assert mac_h264_cache.effective() == (0, "환경 변수 YESONCHECK_MAC_H264_CACHE=off")


def test_active_false_off_macos(monkeypatch, h264_cache_auto):
    """active()는 macOS이고 effective 비율이 0보다 클 때만 — 끔(0)·환경 변수 off·macOS 밖은 거짓."""
    monkeypatch.setattr(sys, "platform", "darwin")
    mac_h264_cache.set_preferred(20, mac_h264_cache.SOURCE_PREFS)
    assert mac_h264_cache.active() is True
    mac_h264_cache.set_preferred(0, mac_h264_cache.SOURCE_PREFS)
    assert mac_h264_cache.active() is False
    mac_h264_cache.set_preferred(20, mac_h264_cache.SOURCE_PREFS)
    monkeypatch.setenv(mac_h264_cache.MODE_ENV, "off")
    assert mac_h264_cache.active() is False
    monkeypatch.setenv(mac_h264_cache.MODE_ENV, "auto")
    monkeypatch.setattr(sys, "platform", "win32")
    assert mac_h264_cache.active() is False


def test_conftest_pins_off():
    """기존 시험의 클립에 보관·채움 스레드가 붙지 않게 — 고정과 캐시 되돌림."""
    assert os.environ[mac_h264_cache.MODE_ENV] == "off"
    assert mac_h264_cache.active() is False
    assert mac_h264_cache.preferred() == (mac_h264_cache.DEFAULT_PERCENT, mac_h264_cache.SOURCE_DEFAULT)


def test_h264_cache_auto_fixture_unpins(h264_cache_auto):
    assert os.environ[mac_h264_cache.MODE_ENV] == "auto"
    assert mac_h264_cache.cache_mode(os.environ) == "auto"


# ---------------------------------------------------------------- 시작 때 한 번 읽기 (app.load_h264_cache · launch)

@mac_only
@pytest.mark.parametrize("text, expected", [(None, (20, "기본값")), ('{"h264_memory_cache": 30}', (30, "prefs.json")),
                                            ('{"h264_memory_cache": 0}', (0, "prefs.json"))])
def test_load_h264_cache_logs_source(h264_cache_auto, dialogs, capsys, text, expected):
    if text is not None:
        write_prefs(text)
    app.load_h264_cache()
    assert mac_h264_cache.preferred() == expected and dialogs.messages == []
    shown = "끔" if expected[0] == 0 else f"{expected[0]}%"
    assert f"[H.264 메모리] 설정: {shown} ({expected[1]})" in capsys.readouterr().out


@mac_only
def test_load_h264_cache_default_line(h264_cache_auto, dialogs, capsys):
    app.load_h264_cache()
    assert "[H.264 메모리] 설정: 20% (기본값)" in capsys.readouterr().out


@mac_only
def test_load_h264_cache_env_does_not_read_the_file(monkeypatch, dialogs, capsys):
    write_prefs("{깨짐")
    monkeypatch.setenv(mac_h264_cache.MODE_ENV, "off")
    app.load_h264_cache()
    assert dialogs.messages == []
    assert "[H.264 메모리] 설정: 끔 (환경 변수 YESONCHECK_MAC_H264_CACHE=off)" in capsys.readouterr().out


@mac_only
@pytest.mark.parametrize("text, tail", [('{"h264_memory_cache": 15}', "에서 다시 고를 수 있습니다"), ("{깨짐", "파일을 덮지 않습니다")])
def test_load_h264_cache_bad_value_warns_and_turns_session_off(h264_cache_auto, dialogs, capsys, text, tail):
    """깨진 파일·나쁜 값은 기본(20%)으로 치지 않음: 트레이스백 + 경고 창 1회(제목 SETTINGS_TITLE, 끝 글 둘) + 이 세션 끔, 파일은 그대로."""
    path = write_prefs(text)
    app.load_h264_cache()
    assert mac_h264_cache.preferred() == (0, mac_h264_cache.SOURCE_READ_FAILED) == (0, "prefs.json 읽기 실패 — 이 세션은 끔")
    [(kind, title, body)] = dialogs.messages
    assert (kind, title) == ("warning", "4K H.264 메모리 설정") and body.endswith(tail)
    assert "4K H.264 메모리" in body and "이 세션은 4K H.264 메모리를 쓰지 않습니다" in body
    assert read_text(path) == text
    out, err = capsys.readouterr()
    assert "Traceback" in err and "[H.264 메모리] 설정: 끔 (prefs.json 읽기 실패 — 이 세션은 끔)" in out


def test_load_h264_cache_does_nothing_off_mac(monkeypatch, h264_cache_auto, dialogs, capsys):
    monkeypatch.setattr(sys, "platform", "win32")
    write_prefs("{깨짐")
    app.load_h264_cache()
    assert dialogs.messages == [] and "[H.264 메모리]" not in capsys.readouterr().out


class StopLaunch(Exception):
    pass


def test_launch_validates_env_before_splash(monkeypatch, qapp):
    """나쁜 토글 값은 스플래시 전에 ValueError. 설정은 빠른 탐색 설정 바로 뒤, 창을 만들기 전에 읽음."""
    splashes = []
    real_splash = app.QSplashScreen
    monkeypatch.setattr(app, "QSplashScreen", lambda *a, **k: splashes.append(a) or (_ for _ in ()).throw(AssertionError("스플래시")))
    monkeypatch.setenv(mac_h264_cache.MODE_ENV, "bad")
    with pytest.raises(ValueError, match=mac_h264_cache.MODE_ENV):
        app.launch(["yc"])
    assert splashes == []

    monkeypatch.setenv(mac_h264_cache.MODE_ENV, "off")
    monkeypatch.setattr(app, "QSplashScreen", real_splash)
    calls = []
    monkeypatch.setattr(app, "load_fast_seek", lambda: calls.append("빠른 탐색 설정"))
    monkeypatch.setattr(app, "load_h264_cache", lambda: calls.append("H.264 메모리 설정"))
    monkeypatch.setattr(app, "load_downscale_filter", lambda: calls.append("축소 필터"))

    def stop(**kwargs):
        calls.append("창")
        raise StopLaunch
    monkeypatch.setattr(app, "VideoPlayer", stop)
    with pytest.raises(StopLaunch):
        app.launch(["yc"])
    assert calls == ["빠른 탐색 설정", "H.264 메모리 설정", "축소 필터", "창"]


# ---------------------------------------------------------------- 글자 표

def test_ui_text_keys_have_ko_and_en():
    keys = [mac_h264_cache.MENU_KEY, mac_h264_cache.OFF_KEY, mac_h264_cache.ITEM_KEY, mac_h264_cache.DEFAULT_SUFFIX_KEY,
            mac_h264_cache.TIP_KEY, mac_h264_cache.NOT_NATIVE_TIP_KEY, mac_h264_cache.COLOR_OFF_TIP_KEY, mac_h264_cache.ENV_TIP_KEY]
    assert len(set(keys)) == 8
    base = "settings.decoder.h264_cache"
    assert keys == [base, base + ".off", base + ".item", base + ".default", base + ".tip", base + ".not_native",
                    base + ".color_off", base + ".env_tip"]
    for key in keys:
        entry = ui_text.TEXTS[key]
        assert entry["ko"].strip() and entry["en"].strip(), key
    item = ui_text.TEXTS[mac_h264_cache.ITEM_KEY]
    for language in ("ko", "en"):
        for name in ("{percent}", "{gb}", "{seconds}"):
            assert name in item[language]
    assert ui_text.TEXTS[mac_h264_cache.MENU_KEY] == {"ko": "4K H.264 메모리", "en": "4K H.264 memory"}
    assert ui_text.TEXTS[mac_h264_cache.OFF_KEY] == {"ko": "끔", "en": "Off"}
    assert ui_text.TEXTS[mac_h264_cache.DEFAULT_SUFFIX_KEY] == {"ko": " (기본)", "en": " (default)"}
    assert ui_text.korean(mac_h264_cache.ITEM_KEY, percent=20, gb=6, seconds=35) == "20% — 6GB · 4K 약 35초"
    assert ui_text.TEXTS[mac_h264_cache.ITEM_KEY]["en"].format(percent=20, gb=6, seconds=35) == "20% — 6 GB · 4K about 35 s"
    assert "{source}" in ui_text.TEXTS[mac_h264_cache.ENV_TIP_KEY]["ko"] and "{source}" in ui_text.TEXTS[mac_h264_cache.ENV_TIP_KEY]["en"]
