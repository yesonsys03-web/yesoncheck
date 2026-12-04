"""앱 시작의 QuickTime 색 — 토글 검증·설정 한 번 읽기·LUT 미리 만들기 (app.load_quicktime_color · start_color_prebuild · launch 차례)."""
import os
import subprocess
import sys
import threading

import pytest

from tests.test_mac_app_events import launch_env, process_events, wait_until  # noqa: F401 (launch_env: 픽스처 — 가짜 창으로 launch 차례를 기록)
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
@pytest.mark.parametrize("text, expected", [(None, (True, "기본값")), ('{"quicktime_color": true}', (True, "prefs.json")),  # 키 없음 → 켬 (2026-12-04 뒤집음)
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
def test_load_quicktime_color_logs_default_on(auto, dialogs, capsys):
    """빈 prefs(키 없음)로 켠 Mac — 색이 켜짐(출처 기본값), 기록 한 줄 `[색] 설정: 켬 (기본값)`, 창 없음 (사용자 결정 2026-12-04)."""
    app.load_quicktime_color()
    assert mac_color.preferred() == (True, "기본값") and mac_color.active() and dialogs.messages == []
    assert "[색] 설정: 켬 (기본값)" in capsys.readouterr().out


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
    """설정은 창을 만들기 전에 읽지만 미리 만들기는 창을 만들 때까지 불리지 않음 — 스플래시 앞에서 띄운 스레드가 창을 만드는 메인 스레드와
    GIL을 다퉈 새로 띄운 창의 첫 그림이 +28~47ms 늦었음(실측, 기준 +10ms). 자리는 아래 줄 시험."""
    calls = []
    monkeypatch.setattr(app, "load_slider_thumbnails", lambda: calls.append("슬라이더 썸네일"))
    monkeypatch.setattr(app, "load_quicktime_color", lambda: calls.append("색 설정"))
    monkeypatch.setattr(app, "start_color_prebuild", lambda: calls.append("미리 만들기"))
    stop_at_window(monkeypatch, calls)
    with pytest.raises(StopLaunch):
        app.launch(["yc"])
    assert calls == ["슬라이더 썸네일", "색 설정", "창"]


@pytest.mark.parametrize("with_file", [True, False])
def test_launch_queues_prebuild_after_startup_jobs_and_before_first_open(qapp, launch_env, monkeypatch, tmp_path, with_file):
    """창을 보인 뒤 Qt 루프에서: 시작 일(… 공유 설정 읽기) → 미리 만들기 → 받은 첫 파일 열기. 파일 없이 켠 창도 같은 자리에서 한 번."""
    events = launch_env.events
    monkeypatch.setattr(app, "start_color_prebuild", lambda: events.append("미리 만들기"))
    argv = ["yesoncheck"]
    if with_file:
        video = tmp_path / "a.mov"
        video.write_bytes(b"x")
        argv.append(str(video))
    assert app.launch(argv) == 0
    assert "미리 만들기" not in events  # launch 안(창을 보이기까지)에서는 부르지 않음 — 줄에만
    if with_file:
        wait_until(lambda: ("list", str(video)) in events)
        assert events[-4:] == ["load", "미리 만들기", ("open", "A", str(video)), ("list", str(video))]
    else:
        wait_until(lambda: "미리 만들기" in events)
        process_events()
        assert events[-2:] == ["load", "미리 만들기"]
    assert events.count("미리 만들기") == 1


def test_queued_prebuild_failure_does_not_escape_the_qt_loop(qapp, launch_env, monkeypatch, dialogs, capsys):
    """줄 세운 미리 만들기가 예외를 내도 Qt 루프로 내보내지 않음(PyQt5가 프로세스를 끝냄) — 기록(트레이스백) + 오류 창, 삼키지 않음."""
    def broken():
        launch_env.events.append("미리 만들기")
        raise RuntimeError("미리 만들기 깨짐")
    monkeypatch.setattr(app, "start_color_prebuild", broken)
    assert app.launch(["yesoncheck"]) == 0
    wait_until(lambda: dialogs.criticals)
    assert "미리 만들기 깨짐" in dialogs.criticals[0]
    err = capsys.readouterr().err
    assert "[색] LUT 미리 만들기를 시작하지 못했습니다" in err and "Traceback" in err and "RuntimeError: 미리 만들기 깨짐" in err


def test_launch_rejects_bad_toggle(monkeypatch, qapp):
    monkeypatch.setenv("YESONCHECK_MAC_COLOR", "maybe")
    with pytest.raises(ValueError, match="YESONCHECK_MAC_COLOR"):
        app.launch(["yc"])


@pytest.mark.parametrize("native_env, source_env, warm", [(None, None, True), ("off", None, False), (None, "cv2", False)])
def test_prebuild_passes_warmup_only_when_native_wanted(monkeypatch, auto, native_env, source_env, warm):
    """색이 켜져 있고 H.264를 네이티브로 열 수 있는 창(native_wanted·파이프 모드가 cv2 아님)만 LUT 미리 만들기 뒤에 디코더 미리 깨우기를 넘김."""
    for name, value in (("YESONCHECK_MAC_NATIVE", native_env), ("YESONCHECK_MOVIE_SOURCE", source_env)):
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, value)
    started = []
    def fake(job, after=None):
        started.append((job, after))
        return threading.Thread()
    monkeypatch.setattr(mac_color.LUTS, "start_prebuild", fake)
    monkeypatch.setattr(sys, "platform", "darwin")
    mac_color.set_preferred(True, mac_color.SOURCE_PREFS)
    from yesoncheck import mac_colorsync
    assert app.start_color_prebuild() is not None
    [(job, after)] = started
    assert job is mac_colorsync.prebuild_default
    if warm:
        from yesoncheck import mac_decoder_warmup
        assert after is mac_decoder_warmup.run_in_background
    else:
        assert after is None


def test_prebuild_off_does_not_import_the_warmup_module():
    """끄면 깨우기 모듈도 불러지지 않음 (새 프로세스 — 이 프로세스의 다른 시험이 이미 불렀을 수 있음)."""
    code = ("import sys; from yesoncheck import app; t = app.start_color_prebuild(); "
            "print('RESULT', t is None, 'yesoncheck.mac_decoder_warmup' in sys.modules)")
    env = dict(os.environ, YESONCHECK_MAC_COLOR="off")
    env.pop("YESONCHECK_MAC_NATIVE", None)
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, check=True)
    assert [line for line in result.stdout.splitlines() if line.startswith("RESULT")][-1] == "RESULT True False"
