"""앱 시작의 QuickTime 색 — 토글 검증·설정 한 번 읽기·LUT 미리 만들기 (app.load_quicktime_color · start_color_prebuild · launch 차례)."""
import os
import subprocess
import sys
import threading

import pytest

from yesoncheck import app, mac_color, mac_prefs

mac_only = pytest.mark.skipif(sys.platform != "darwin", reason="Mac 전용")


class StopLaunch(Exception):
    pass


def stop_at_window(monkeypatch, calls):
    """창(VideoPlayer)을 만들 때 "창"을 적고 멈춤 — test_hover_thumbs_settings의 launch 차례 시험과 같은 바꿔치기."""
    def stop(**kwargs):
        calls.append("창")
        raise StopLaunch
    monkeypatch.setattr(app, "VideoPlayer", stop)


def write_prefs(text):
    path = mac_prefs.prefs_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    return path


@pytest.fixture
def auto(monkeypatch):
    monkeypatch.delenv("YESONCHECK_MAC_COLOR", raising=False)


@mac_only
@pytest.mark.parametrize("text, expected", [(None, (False, "기본값")), ('{"quicktime_color": true}', (True, "prefs.json")),
                                            ('{"quicktime_color": false}', (False, "prefs.json"))])
def test_load_reads_the_key(auto, dialogs, capsys, text, expected):
    if text is not None:
        write_prefs(text)
    app.load_quicktime_color()
    assert mac_color.preferred() == expected and dialogs.messages == []
    assert f"[색] 설정: {'켬' if expected[0] else '끔'} ({expected[1]})" in capsys.readouterr().out


@mac_only
@pytest.mark.parametrize("text, tail", [('{"quicktime_color": "yes"}', "에서 다시 켤 수 있습니다"),
                                        ("{깨짐", "파일을 덮지 않습니다")])
def test_bad_file_warns_once_turns_off_and_keeps_file(auto, dialogs, capsys, text, tail):
    path = write_prefs(text)
    app.load_quicktime_color()
    assert mac_color.preferred() == (False, mac_color.SOURCE_READ_FAILED)
    [(kind, title, body)] = dialogs.messages
    assert (kind, title) == ("warning", "QuickTime과 같은 색 설정") and body.endswith(tail) and "QuickTime과 같은 색 (Mac)" in body
    with open(path, encoding="utf-8") as handle:
        assert handle.read() == text
    assert "Traceback" in capsys.readouterr().err


@mac_only
def test_env_override_does_not_read_the_file(monkeypatch, dialogs):
    write_prefs("{깨짐")
    monkeypatch.setenv("YESONCHECK_MAC_COLOR", "on")
    app.load_quicktime_color()
    assert dialogs.messages == [] and mac_color.effective() == (True, "환경 변수 YESONCHECK_MAC_COLOR=on")


@mac_only
def test_bad_toggle_is_a_value_error_not_a_file_warning(monkeypatch, dialogs):
    monkeypatch.setenv("YESONCHECK_MAC_COLOR", "maybe")
    with pytest.raises(ValueError, match="YESONCHECK_MAC_COLOR"):
        app.load_quicktime_color()
    assert dialogs.messages == []


def test_load_does_nothing_off_mac(monkeypatch, dialogs, auto):
    monkeypatch.setattr(sys, "platform", "win32")
    write_prefs("{깨짐")
    app.load_quicktime_color()
    assert dialogs.messages == [] and mac_color.preferred() == (False, "기본값")


def test_prebuild_starts_only_when_active(monkeypatch, auto):
    started = []
    monkeypatch.setattr(mac_color.LUTS, "start_prebuild", lambda job: started.append(job) or threading.Thread())
    monkeypatch.setattr(sys, "platform", "darwin")
    assert app.start_color_prebuild() is None and started == []
    mac_color.set_preferred(True, mac_color.SOURCE_PREFS)
    from yesoncheck import mac_colorsync
    assert app.start_color_prebuild() is not None and started == [mac_colorsync.prebuild_default]


PYOBJC_PROBE = ("import sys, threading; from yesoncheck import app, mac_color; "
                "names = ('objc', 'Quartz', 'CoreMedia', 'AVFoundation'); "
                "loaded = lambda: sorted(n for n in names if n in sys.modules); "
                "before = loaded(); t = app.start_color_prebuild(); "
                "t is not None and t.join(60); "  # 미리 만들기가 실패해도 PyObjC는 그 앞에서 불러옴 — 실패는 스레드 안에서 기록될 뿐
                "print('RESULT', before, t is not None, "
                "[x.name for x in threading.enumerate()].count(mac_color.PREBUILD_THREAD_NAME), loaded())")


def run_probe(toggle):
    env = dict(os.environ, YESONCHECK_MAC_COLOR=toggle)
    result = subprocess.run([sys.executable, "-c", PYOBJC_PROBE], capture_output=True, text=True, env=env, check=True)
    return [line for line in result.stdout.splitlines() if line.startswith("RESULT")][-1]


def test_prebuild_off_starts_nothing_and_loads_no_pyobjc():
    """끄면 미리 만들기 스레드도 PyObjC가 불러지는 일도 없음 — 부르기 전(app을 import한 것만으로는 안 불러짐)·뒤 모두. (gl_video_item이 mac_colorsync 모듈은
    import하지만 PyObjC는 함수 안에서 늦게.) 이 탐침이 민감하다는 증거는 아래 on 시험."""
    assert run_probe("off") == "RESULT [] False 0 []"


@mac_only
def test_prebuild_on_loads_pyobjc_so_the_probe_is_sensitive():
    """같은 탐침이 켠 Mac에서는 스레드를 돌려받고 PyObjC가 불러진 것을 봄 (join으로 기다림 — LUT가 성공하는지에는 기대지 않음)."""
    line = run_probe("on")
    assert line.startswith("RESULT [] True ") and "'objc'" in line.split("True")[1] and "'Quartz'" in line.split("True")[1]


def test_launch_validates_toggle_and_orders_steps(monkeypatch, qapp):
    calls = []
    monkeypatch.setattr(app, "load_slider_thumbnails", lambda: calls.append("슬라이더 썸네일"))
    monkeypatch.setattr(app, "load_quicktime_color", lambda: calls.append("색 설정"))
    monkeypatch.setattr(app, "start_color_prebuild", lambda: calls.append("미리 만들기"))
    stop_at_window(monkeypatch, calls)
    with pytest.raises(StopLaunch):
        app.launch(["yc"])
    assert calls == ["슬라이더 썸네일", "색 설정", "미리 만들기", "창"]


def test_launch_rejects_bad_toggle(monkeypatch, qapp):
    monkeypatch.setenv("YESONCHECK_MAC_COLOR", "maybe")
    with pytest.raises(ValueError, match="YESONCHECK_MAC_COLOR"):
        app.launch(["yc"])
