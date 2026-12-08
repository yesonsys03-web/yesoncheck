"""빠른 탐색 설정 — 켬/끔 규칙·prefs.json 키 fast_seek·진단 토글 YESONCHECK_MAC_FAST_SEEK·시작 때 한 번 읽기(app.load_fast_seek)·
Settings → 재생 디코더 (Mac) 아래 체크 항목 '빠른 탐색'·고르면 이 창에 바로·영상을 열고 첫 그림 뒤에 부품을 붙임(PlayerFastSeekMixin).

- 순수 규칙(mac_fast_seek)은 Qt·PyObjC 없이 — mac_color와 같은 모양(공통으로 묶지 않음).
- 메뉴는 macOS에서만(sys.platform == "darwin") — 그 밖은 sys.platform을 바꾼 창으로 '항목 없음'을 본다(건너뛰지 않음).
- 플레이어 쪽 '언제 무엇을 부르나'는 가짜 캡처(SeekCap — start_fast_seek·stop_fast_seek·release를 기록)로, 열기는 진짜 길
  (_open_movie_capture → _native_or_pipe_capture — 네이티브 열기 함수만 가짜 캡처를 줌)이라 붙이기 한 줄이 실제로 지나는 자리를 본다.
- 부품을 닫는 것은 '떼어 놓음'이 아니라 **백엔드의 close가 실제로 불렸음**(그리고 GUI 스레드에서)을 진짜 NativeVTCapture로 본다 — 부품은
  진짜 SeekFetcher에 기록하는 백엔드(CloseBackend)를 꽂은 것(NativeVTCapture.new_seek_fetcher 바꿔치기). PyObjC가 없으면 그 시험만 건너뜀.
conftest가 YESONCHECK_MAC_FAST_SEEK=off·YESONCHECK_MAC_NATIVE=off를 고정하므로 auto를 보는 시험은 지운다(fast_auto·native_auto).
"""

import os
import sys
import threading

import cv2
import numpy as np
import pytest

from tests.conftest import write_test_video
from tests.native_fakes import FakeNativeCapture, new_player  # noqa: F401 (new_player: 픽스처)
from tests.test_decoder_menu import decoder_submenu, make_player, settings_menu  # noqa: F401 (make_player: 픽스처)
from tests.test_mac_app_events import wait_until
from tests.test_mac_seek_fetcher import FakeBackend
from tests.test_work_paths_ui import make_config
from yesoncheck import app, error_window, mac_fast_seek, mac_native_gate, mac_prefs, ui_text, user_files
from yesoncheck.mac_seek_fetcher import SeekFetcher
from yesoncheck.movie_pipe_source import SOURCE_MODE_ENV
from yesoncheck.video_widget import VIEWPORT_ENV

mac_only = pytest.mark.skipif(sys.platform != "darwin", reason="Mac 전용 메뉴·설정")
POS = cv2.CAP_PROP_POS_FRAMES
ITEM = "빠른 탐색"


def write_prefs(text):
    path = mac_prefs.prefs_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    return path


def read_text(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


@pytest.fixture
def fast_auto(monkeypatch):
    """토글 auto — conftest의 YESONCHECK_MAC_FAST_SEEK=off 고정을 풂 (설정·기본값을 따르게)."""
    monkeypatch.delenv(mac_fast_seek.MODE_ENV, raising=False)


@pytest.fixture
def native_auto(monkeypatch):
    """재생 디코더 토글 auto — conftest의 YESONCHECK_MAC_NATIVE=off 고정을 풂 (유효 디코더가 기본 videotoolbox)."""
    monkeypatch.delenv(mac_native_gate.NATIVE_MODE_ENV, raising=False)


# ---------------------------------------------------------------- 순수 규칙 (mac_fast_seek)

def test_mode_values(monkeypatch):
    """없거나 비면 auto, 대소문자 무시, 그 밖의 값은 ValueError, macOS 밖의 on은 ValueError (off·auto는 어디서나)."""
    env = mac_fast_seek.MODE_ENV
    assert env == "YESONCHECK_MAC_FAST_SEEK" and mac_fast_seek.MODES == ("auto", "on", "off")
    monkeypatch.setattr(sys, "platform", "darwin")
    assert mac_fast_seek.fast_seek_mode({}) == "auto"
    assert mac_fast_seek.fast_seek_mode({env: ""}) == "auto"
    assert mac_fast_seek.fast_seek_mode({env: "ON"}) == "on"
    assert mac_fast_seek.fast_seek_mode({env: "Off"}) == "off"
    assert mac_fast_seek.fast_seek_mode({env: "auto"}) == "auto"
    with pytest.raises(ValueError, match=env):
        mac_fast_seek.fast_seek_mode({env: "maybe"})
    monkeypatch.setattr(sys, "platform", "win32")
    with pytest.raises(ValueError, match="macOS"):
        mac_fast_seek.fast_seek_mode({env: "on"})
    assert mac_fast_seek.fast_seek_mode({env: "off"}) == "off"


def test_read_missing_key_is_default_true():
    """키가 없으면(파일이 없는 것 포함) DEFAULT_ENABLED(켬) — 다른 키는 보지 않음."""
    assert mac_fast_seek.PREF_KEY == "fast_seek" and mac_fast_seek.DEFAULT_ENABLED is True
    assert not os.path.exists(mac_prefs.prefs_path())
    assert mac_fast_seek.read_enabled() is True
    write_prefs('{"playback_decoder": "ffmpeg", "quicktime_color": false}')
    assert mac_fast_seek.read_enabled() is True
    write_prefs('{"fast_seek": false}')
    assert mac_fast_seek.read_enabled() is False


def test_read_non_bool_raises():
    write_prefs('{"fast_seek": "yes"}')
    with pytest.raises(ValueError, match="fast_seek"):
        mac_fast_seek.read_enabled()


def test_broken_prefs_raises_user_file_error():
    write_prefs("{깨짐")
    with pytest.raises(user_files.UserFileError):
        mac_fast_seek.read_enabled()


def test_save_touches_only_its_key():
    path = write_prefs('{"playback_decoder": "ffmpeg", "quicktime_color": true, "open_with_apps": ["/A.app"]}')
    mac_fast_seek.save_enabled(False)
    assert mac_prefs.read_prefs() == {"playback_decoder": "ffmpeg", "quicktime_color": True, "open_with_apps": ["/A.app"], "fast_seek": False}
    before = read_text(path)
    with pytest.raises(TypeError, match="fast_seek"):
        mac_fast_seek.save_enabled("yes")
    assert read_text(path) == before


def test_effective_env_overrides_prefs(monkeypatch):
    """환경 변수 on·off가 캐시(prefs·기본값)보다 먼저, auto면 캐시. active()는 macOS이고 effective 켬일 때만."""
    env = mac_fast_seek.MODE_ENV
    monkeypatch.setattr(sys, "platform", "darwin")
    assert mac_fast_seek.preferred() == (True, mac_fast_seek.SOURCE_DEFAULT) == (True, "기본값")
    mac_fast_seek.set_preferred(False, mac_fast_seek.SOURCE_PREFS)
    assert mac_fast_seek.effective({}) == (False, "prefs.json")
    assert mac_fast_seek.effective({env: "on"}) == (True, "환경 변수 YESONCHECK_MAC_FAST_SEEK=on")
    mac_fast_seek.set_preferred(True, mac_fast_seek.SOURCE_PREFS)
    assert mac_fast_seek.effective({env: "OFF"}) == (False, "환경 변수 YESONCHECK_MAC_FAST_SEEK=off")
    assert mac_fast_seek.effective({env: "off"})[1].startswith(mac_fast_seek.ENV_SOURCE_PREFIX)
    monkeypatch.delenv(env, raising=False)
    assert mac_fast_seek.active() is True
    monkeypatch.setenv(env, "off")
    assert mac_fast_seek.active() is False
    monkeypatch.delenv(env, raising=False)
    monkeypatch.setattr(sys, "platform", "win32")
    assert mac_fast_seek.active() is False
    with pytest.raises(TypeError):
        mac_fast_seek.set_preferred("yes", mac_fast_seek.SOURCE_PREFS)
    assert mac_fast_seek.preferred() == (True, "prefs.json")


def test_failure_window_hint_matches_the_menu_text():
    """실패 창 끝 줄(Task 2)의 탈출구가 이 과제의 글자 표 키와 같은 글 — 메뉴 이름 둘이 그대로 들어 있음(한/영)."""
    assert mac_fast_seek.ESCAPE_HINT_KEY == "seek.fast.failed"
    assert ui_text.korean("seek.fast.failed") == mac_fast_seek.ESCAPE_HINT == "끄려면: Settings → 재생 디코더 (Mac) → 빠른 탐색"
    english = ui_text.TEXTS["seek.fast.failed"]["en"]
    assert ui_text.TEXTS["settings.decoder"]["en"] in english and ui_text.TEXTS["settings.decoder.fast_seek"]["en"] in english


def test_conftest_pins_fast_seek_off():
    """기존 시험(작은 ProRes를 네이티브로 여는 것 포함)이 부품을 붙이지 않는 옛 길을 타게 — 고정과 캐시 되돌림."""
    assert os.environ[mac_fast_seek.MODE_ENV] == "off"
    assert mac_fast_seek.active() is False
    assert mac_fast_seek.preferred() == (mac_fast_seek.DEFAULT_ENABLED, mac_fast_seek.SOURCE_DEFAULT)


# ---------------------------------------------------------------- 시작 때 한 번 읽기 (app.load_fast_seek · launch)

@mac_only
@pytest.mark.parametrize("text, expected", [(None, (True, "기본값")), ('{"fast_seek": true}', (True, "prefs.json")),
                                            ('{"fast_seek": false}', (False, "prefs.json"))])
def test_load_fast_seek_logs_source(fast_auto, dialogs, capsys, text, expected):
    if text is not None:
        write_prefs(text)
    app.load_fast_seek()
    assert mac_fast_seek.preferred() == expected and dialogs.messages == []
    assert f"[탐색] 빠른 탐색 설정: {'켬' if expected[0] else '끔'} ({expected[1]})" in capsys.readouterr().out


@mac_only
def test_load_fast_seek_env_does_not_read_the_file(monkeypatch, dialogs, capsys):
    write_prefs("{깨짐")
    monkeypatch.setenv(mac_fast_seek.MODE_ENV, "off")
    app.load_fast_seek()
    assert dialogs.messages == []
    assert "[탐색] 빠른 탐색 설정: 끔 (환경 변수 YESONCHECK_MAC_FAST_SEEK=off)" in capsys.readouterr().out


@mac_only
@pytest.mark.parametrize("text, tail", [('{"fast_seek": "yes"}', "에서 다시 켤 수 있습니다"), ("{깨짐", "파일을 덮지 않습니다")])
def test_load_fast_seek_bad_value_warns_and_turns_session_off(fast_auto, dialogs, capsys, text, tail):
    """깨진 파일·나쁜 값은 기본(켬)으로 치지 않음: 트레이스백 + 경고 창 1회(제목 SETTINGS_TITLE, 끝 글 둘) + 이 세션 끔, 파일은 그대로."""
    path = write_prefs(text)
    app.load_fast_seek()
    assert mac_fast_seek.preferred() == (False, mac_fast_seek.SOURCE_READ_FAILED) == (False, "prefs.json 읽기 실패 — 이 세션은 끔")
    [(kind, title, body)] = dialogs.messages
    assert (kind, title) == ("warning", "빠른 탐색 설정") and body.endswith(tail)
    assert "재생 디코더 (Mac) → 빠른 탐색" in body and "이 세션은 빠른 탐색을 끕니다" in body
    assert read_text(path) == text
    out, err = capsys.readouterr()
    assert "Traceback" in err and "[탐색] 빠른 탐색 설정: 끔 (prefs.json 읽기 실패 — 이 세션은 끔)" in out


def test_load_fast_seek_does_nothing_off_mac(monkeypatch, fast_auto, dialogs, capsys):
    monkeypatch.setattr(sys, "platform", "win32")
    write_prefs("{깨짐")
    app.load_fast_seek()
    assert dialogs.messages == [] and "[탐색]" not in capsys.readouterr().out


class StopLaunch(Exception):
    pass


def test_launch_validates_env_before_splash(monkeypatch, qapp):
    """나쁜 토글 값은 스플래시 전에 ValueError (첫 영상을 열 때 뒤늦게 알게 되지 않게). 설정은 색 설정 바로 뒤, 창을 만들기 전에 읽음."""
    splashes = []
    real_splash = app.QSplashScreen
    monkeypatch.setattr(app, "QSplashScreen", lambda *a, **k: splashes.append(a) or (_ for _ in ()).throw(AssertionError("스플래시")))
    monkeypatch.setenv(mac_fast_seek.MODE_ENV, "maybe")
    with pytest.raises(ValueError, match=mac_fast_seek.MODE_ENV):
        app.launch(["yc"])
    assert splashes == []

    monkeypatch.setenv(mac_fast_seek.MODE_ENV, "off")
    monkeypatch.setattr(app, "QSplashScreen", real_splash)
    calls = []
    monkeypatch.setattr(app, "load_quicktime_color", lambda: calls.append("색 설정"))
    monkeypatch.setattr(app, "load_fast_seek", lambda: calls.append("빠른 탐색 설정"))
    monkeypatch.setattr(app, "load_downscale_filter", lambda: calls.append("축소 필터"))

    def stop(**kwargs):
        calls.append("창")
        raise StopLaunch
    monkeypatch.setattr(app, "VideoPlayer", stop)
    with pytest.raises(StopLaunch):
        app.launch(["yc"])
    assert calls == ["색 설정", "빠른 탐색 설정", "축소 필터", "창"]


# ---------------------------------------------------------------- 메뉴 (Settings → 재생 디코더 (Mac) → 빠른 탐색)

def every_action_text(menu):
    texts = []
    for action in menu.actions():
        texts.append(action.text())
        if action.menu() is not None:
            texts.extend(every_action_text(action.menu()))
    return texts


@mac_only
def test_menu_item_first_in_decoder_submenu(make_player, fast_auto, native_auto):
    """재생 디코더 (Mac) 하위 메뉴의 첫 항목이 체크 항목 '빠른 탐색'(구분선 없음 — 2026-12-08에 디코더 두 항목을 뺌) — 기본 켬(체크)·활성·툴팁
    settings.decoder.fast_seek.tip."""
    player = make_player()
    items = decoder_submenu(player).actions()
    assert items[0].text() == ITEM and not any(a.isSeparator() for a in items) and len(items) == 2
    assert items[1].menu() is player.h264_cache_menu  # 빠른 탐색 다음은 하위 메뉴 '4K H.264 메모리' (PlayerH264CacheMixin)
    action = items[0]
    assert action is player.fast_seek_action and action.isCheckable() and action.isChecked() and action.isEnabled()
    assert action.toolTip() == ui_text.text("settings.decoder.fast_seek.tip")
    assert "QuickTime Player" in action.toolTip() and "다른 창은 다음에 켤 때부터" in action.toolTip()
    assert every_action_text(settings_menu(player)).count(ITEM) == 1


@mac_only
@pytest.mark.parametrize("case, checked, tip_key", [
    ("cv2", True, "settings.decoder.cv2_tip"),
    ("ffmpeg", True, "settings.decoder.fast_seek.not_vt"),
    ("env_on", True, "settings.decoder.fast_seek.env_tip.on"),
    ("env_off", False, "settings.decoder.fast_seek.env_tip.off"),
])
def test_menu_disabled_when_ffmpeg_cv2_or_env(make_player, fast_auto, native_auto, monkeypatch, case, checked, tip_key):
    """쓰이지 않는 설정이면 비활성 + 사유 툴팁: YESONCHECK_MOVIE_SOURCE=cv2 · 유효 디코더 ffmpeg · 환경 변수가 덮음 (체크는 effective)."""
    if case == "cv2":
        monkeypatch.setenv(SOURCE_MODE_ENV, "cv2")
    elif case == "ffmpeg":  # 이 창만 ffmpeg (네이티브 그리기 실패 자동 전환이 두는 출처 — 고르는 메뉴는 없음)
        mac_native_gate.set_preferred_decoder("ffmpeg", source=mac_native_gate.SOURCE_GL_FALLBACK)
    else:
        monkeypatch.setenv(mac_fast_seek.MODE_ENV, "on" if case == "env_on" else "off")
    player = make_player()
    action = player.fast_seek_action
    assert action.isChecked() == checked and not action.isEnabled() and action.toolTip() == ui_text.text(tip_key)
    if case == "ffmpeg":  # 유효 디코더가 VideoToolbox로 돌아오면 다시 활성 (_sync_decoder_menu 끝에서 맞춤)
        mac_native_gate.set_preferred_decoder("videotoolbox", source=mac_native_gate.SOURCE_DEFAULT)
        player._sync_decoder_menu()
        assert action.isEnabled() and action.toolTip() == ui_text.text("settings.decoder.fast_seek.tip")


@pytest.mark.parametrize("platform", ["win32", "linux"])
def test_non_mac_has_no_item_and_menu_unchanged(make_player, monkeypatch, platform):
    """macOS가 아니면 항목이 없음 — 디코더 하위 메뉴도 없고 Settings 어디에도 '빠른 탐색'이 없음. 맞춤 함수는 할 일이 없음."""
    with monkeypatch.context() as m:
        m.setattr(sys, "platform", platform)
        player = make_player()
        assert player.fast_seek_action is None
        assert ITEM not in every_action_text(settings_menu(player))
        assert "재생 디코더 (Mac)" not in [a.text() for a in settings_menu(player).actions()]
        player._sync_fast_seek_item()
        player._fast_seek_attach(SeekCap([], "x"))  # 붙이지 않음 (macOS 아님)


# ---------------------------------------------------------------- 플레이어: 고르기·열면 붙이기 (가짜 캡처)

class SeekCap(FakeNativeCapture):
    """빠른 탐색을 아는 캡처의 대역 (NativeVTCapture와 같은 이름) — start_fast_seek·stop_fast_seek·release를 log에 (이름, 일)로 적음."""

    def __init__(self, log, name, count=24):
        super().__init__([np.full((18, 32, 3), i, np.uint8) for i in range(count)])
        self.log, self.name = log, name

    def start_fast_seek(self):
        self.log.append(("start", self.name))

    def stop_fast_seek(self):
        self.log.append(("stop", self.name))

    def release(self):
        self.log.append(("release", self.name))
        super().release()


def fake_probe(width=32, height=18, count=24):
    """네이티브 게이트(②~⑥·⑦ prores·⑨)를 통과하는 가짜 probe — 진짜 ffprobe는 시험 영상(cv2가 쓴 mp4v)을 ProRes라고 하지 않음."""
    from fractions import Fraction

    from yesoncheck.movie_pipe_source import MovieProbe

    return MovieProbe(codec="prores", width=width, height=height, r=Fraction(24), avg=Fraction(24), nb_frames=count,
                      duration_ts=count * 512, time_base=Fraction(1, 12288), video_start=0.0, format_start=0.0, rotation=0, sar_ok=True,
                      pix_fmt="yuv422p10le", codec_tag="apcn")


@pytest.fixture
def seek_world(new_player, dialogs, tmp_path, monkeypatch, qapp):  # noqa: F811 (new_player: 픽스처)
    """가짜 캡처를 진짜 열기 길로 여는 창 → SimpleNamespace(player, log, open(side, name)).
    _open_movie_capture → _native_or_pipe_capture(네이티브 원함 → probe → 게이트 → 네이티브 열기 → 붙이기 한 줄)는 진짜이고, 바꿔치기는 셋뿐:
    native_wanted(참), probe_for_open(fake_probe), mac_native_source.open_native_capture(SeekCap(파일 이름)). 소리용 진짜 영상 파일을 이름마다 만듦."""
    from types import SimpleNamespace

    from yesoncheck import mac_native_source, player_playback

    log = []
    player = new_player(make_config(str(tmp_path / "config"), {}))
    world = SimpleNamespace(player=player, log=log, caps={})

    def open_native(path, probe):
        name = os.path.splitext(os.path.basename(path))[0]
        cap = SeekCap(log, name)
        world.caps[name] = cap
        return cap

    monkeypatch.setattr(player_playback, "native_wanted", lambda: True)
    monkeypatch.setattr(player_playback, "probe_for_open", lambda path, mode: fake_probe())
    monkeypatch.setattr(mac_native_source, "open_native_capture", open_native)

    def open_side(side, name):
        path = write_test_video(str(tmp_path / f"{name}.mov"), frames=24, size=(32, 18))
        assert player.open_file(side, path) is True
        return world.caps[name]

    world.open = open_side
    return world


def starts(log):
    return [name for kind, name in log if kind == "start"]


@mac_only
def test_open_attaches_after_first_draw(fast_auto, seek_world, monkeypatch, qapp):
    """붙이기는 열기 길 밖 — 첫 그림(updateFrame)이 먼저, 그 뒤 Qt 차례에서 start_fast_seek 한 번. 꺼져 있으면 0번."""
    player, log = seek_world.player, seek_world.log
    real_update = player.videoWidget.updateFrame

    def recording_update(*args, **kwargs):
        log.append(("draw", None))
        return real_update(*args, **kwargs)

    monkeypatch.setattr(player.videoWidget, "updateFrame", recording_update)
    seek_world.open("A", "first")
    assert ("draw", None) in log and starts(log) == []  # open_file 안에서는 아직 — 첫 그림을 늦추지 않음
    wait_until(lambda: starts(log) == ["first"])
    assert log.index(("draw", None)) < log.index(("start", "first"))
    for _ in range(5):
        qapp.processEvents()
    assert starts(log) == ["first"]

    mac_fast_seek.set_preferred(False, mac_fast_seek.SOURCE_PREFS)
    log.clear()
    seek_world.open("A", "second")
    for _ in range(5):
        qapp.processEvents()
    assert starts(log) == [] and ("draw", None) in log


@mac_only
def test_each_side_gets_its_own_fetcher(fast_auto, seek_world, qapp):
    """A·B 각각 한 번. 붙이기 전에 다른 캡처로 바뀐 캡처(놓은 것)에는 붙이지 않음 — 지금 cap_a·cap_b인 것만."""
    log = seek_world.log
    seek_world.open("A", "a1")
    seek_world.open("B", "b1")
    wait_until(lambda: sorted(starts(log)) == ["a1", "b1"])
    for _ in range(5):
        qapp.processEvents()
    assert sorted(starts(log)) == ["a1", "b1"]
    log.clear()
    seek_world.open("A", "a2")
    seek_world.open("A", "a3")  # a2는 Qt 차례가 오기 전에 놓임
    wait_until(lambda: starts(log) == ["a3"])
    for _ in range(5):
        qapp.processEvents()
    assert starts(log) == ["a3"] and ("release", "a2") in log


@mac_only
def test_toggle_applies_to_open_captures_without_moving(fast_auto, native_auto, seek_world, qapp, capsys):
    """메뉴에서 켜면 열린 A·B에 바로 start, 끄면 stop — 저장·기록 한 줄, 위치·재생 타이머·드래그 캐시는 그대로."""
    player, log = seek_world.player, seek_world.log
    mac_fast_seek.set_preferred(False, mac_fast_seek.SOURCE_PREFS)
    player._sync_fast_seek_item()
    a = seek_world.open("A", "a")
    b = seek_world.open("B", "b")
    for _ in range(5):
        qapp.processEvents()
    player.seek_to_frame(5)
    player.timer.start(100000)
    cache = player.frame_cache
    cache_keys = list(cache.keys())
    before = (a.get(POS), b.get(POS), player.timer.isActive())
    log.clear()
    capsys.readouterr()

    action = player.fast_seek_action
    assert not action.isChecked()
    action.trigger()
    assert log == [("start", "a"), ("start", "b")] and action.isChecked()
    assert mac_prefs.read_prefs()["fast_seek"] is True and mac_fast_seek.preferred() == (True, "prefs.json")
    assert "[탐색] 빠른 탐색 설정: 켬 (Settings 메뉴)" in capsys.readouterr().out
    assert (a.get(POS), b.get(POS), player.timer.isActive()) == before
    assert player.frame_cache is cache and list(cache.keys()) == cache_keys

    log.clear()
    action.trigger()
    assert log == [("stop", "a"), ("stop", "b")] and not action.isChecked()
    assert mac_prefs.read_prefs()["fast_seek"] is False and mac_fast_seek.active() is False
    assert "[탐색] 빠른 탐색 설정: 끔 (Settings 메뉴)" in capsys.readouterr().out
    assert (a.get(POS), b.get(POS), player.timer.isActive()) == before
    player.timer.stop()


@mac_only
def test_save_failure_reverts_check_and_warns(fast_auto, native_auto, seek_world, dialogs, monkeypatch, qapp, capsys):
    """저장 실패(깨진 파일·쓰기·잠금 시간 초과)면 트레이스백 + 창(제목 SETTINGS_TITLE) + 체크 되돌림 — 캐시·캡처 그대로."""
    player, log = seek_world.player, seek_world.log
    seek_world.open("A", "a")
    wait_until(lambda: starts(log) == ["a"])
    log.clear()
    monkeypatch.setattr(mac_prefs, "update_pref", lambda *a, **k: (_ for _ in ()).throw(TimeoutError("잠금")))
    action = player.fast_seek_action
    assert action.isChecked()
    action.trigger()
    [(kind, title, body)] = dialogs.messages
    assert (kind, title) == ("critical", "빠른 탐색 설정") and body.startswith("설정을 저장하지 못해 바꾸지 않았습니다.")
    assert action.isChecked() and mac_fast_seek.preferred() == (True, "기본값") and log == []
    assert "Traceback" in capsys.readouterr().err


@mac_only
def test_slot_error_does_not_escape(fast_auto, native_auto, seek_world, monkeypatch, capsys):
    """슬롯 본문의 예상 못 한 예외는 밖으로 내보내지 않음(PyQt5가 프로세스를 끝냄) — 기록 + 오류 창(report_from_handler)."""
    reports = []
    monkeypatch.setattr(error_window, "report_from_handler", lambda prefix, context: reports.append((prefix, context)))
    a = seek_world.open("A", "a")
    monkeypatch.setattr(a, "stop_fast_seek", lambda: (_ for _ in ()).throw(RuntimeError("깨짐")))
    seek_world.player.set_fast_seek(False)
    assert reports and reports[0][0] == "[탐색]"
    seek_world.player._fast_seek_start(a)  # 꺼진 뒤 늦게 온 붙이기 — 아무것도 안 함
    monkeypatch.setattr(a, "start_fast_seek", lambda: (_ for _ in ()).throw(RuntimeError("깨짐")))
    mac_fast_seek.set_preferred(True, mac_fast_seek.SOURCE_PREFS)
    seek_world.player._fast_seek_start(a)
    assert len(reports) == 2


# ---------------------------------------------------------------- 놓는 길이 부품을 실제로 닫음 (진짜 NativeVTCapture)

class CloseBackend(FakeBackend):
    """늘 ready인 가짜 AVPlayer 백엔드 — close를 부른 스레드를 적음."""

    made = []

    def __init__(self):
        super().__init__(statuses=("ready",))
        self.close_threads = []
        CloseBackend.made.append(self)

    def close(self):
        super().close()
        self.close_threads.append(threading.get_ident())


@pytest.fixture
def real_native(monkeypatch, fast_auto, native_auto, dialogs):
    """진짜 NativeVTCapture로 여는 준비 — 부품만 CloseBackend를 꽂은 진짜 SeekFetcher. 오류 창(빠른 탐색 실패 등)은 기록해 시험 끝에 없음을 봄."""
    pytest.importorskip("AVFoundation", reason="PyObjC 없음 — 진짜 네이티브 캡처는 Mac lock을 설치한 환경에서")
    from yesoncheck import mac_native_source

    CloseBackend.made = []
    monkeypatch.setattr(mac_native_source.NativeVTCapture, "new_seek_fetcher", lambda self: SeekFetcher(CloseBackend()))
    starts_seen = []
    real_start = mac_native_source.NativeVTCapture.start_fast_seek

    def counting_start(self, *args, **kwargs):
        starts_seen.append(self)
        return real_start(self, *args, **kwargs)

    monkeypatch.setattr(mac_native_source.NativeVTCapture, "start_fast_seek", counting_start)
    windows = []
    monkeypatch.setattr(error_window, "show_window", lambda text: windows.append(text))
    yield starts_seen
    assert windows == [] and dialogs.criticals == []


def closed_on_gui_thread(backend):
    return backend.events.count("close") == 1 and backend.close_threads == [threading.get_ident()]


@pytest.fixture(scope="module")
def prores_clips_dir(tmp_path_factory):
    from tests import prores_clips

    root = tmp_path_factory.mktemp("fast_seek_settings")
    paths = {}
    for name in ("p1", "p2", "p3"):
        paths[name] = str(root / f"{name}.mov")
        prores_clips.make_numbered_clip(paths[name], count=24, fps="24", profile="3", pix_fmt="yuv422p10le")
    paths["h264"] = str(root / "h264.mp4")
    prores_clips.make_numbered_h264(paths["h264"], count=24, gop=12)
    return paths


@mac_only
def test_window_close_and_file_switch_close_fetchers(new_player, real_native, prores_clips_dir, tmp_path, qapp):  # noqa: F811
    """파일을 바꾸면(A를 다른 영상으로) 옛 A의 부품, 창을 닫으면 남은 A·B의 부품 — 백엔드 close가 GUI 스레드에서 한 번씩."""
    from yesoncheck.mac_native_source import NativeVTCapture

    player = new_player(make_config(str(tmp_path / "config"), {}))
    assert player.open_file("A", prores_clips_dir["p1"]) and player.open_file("B", prores_clips_dir["p2"])
    assert isinstance(player.cap_a, NativeVTCapture) and isinstance(player.cap_b, NativeVTCapture)
    wait_until(lambda: len(CloseBackend.made) == 2)
    first_a, first_b = CloseBackend.made
    assert not first_a.events.count("close") and not first_b.events.count("close")

    assert player.open_file("A", prores_clips_dir["p3"])
    assert closed_on_gui_thread(first_a) and "close" not in first_b.events
    wait_until(lambda: len(CloseBackend.made) == 3)
    new_a = CloseBackend.made[2]

    player.close()
    assert closed_on_gui_thread(first_b) and closed_on_gui_thread(new_a) and closed_on_gui_thread(first_a)


@mac_only
def test_decoder_to_ffmpeg_closes_fetcher(new_player, real_native, prores_clips_dir, tmp_path, qapp):  # noqa: F811
    """재생 디코더를 ffmpeg로(네이티브 그리기 실패의 자동 전환 — _on_stream_paint_failed) — 바꿔 끼운 새 캡처는 파이프(start_fast_seek 없음), 옛 네이티브의
    부품은 백엔드 close까지 (GUI 스레드)."""
    starts_seen = real_native
    player = new_player(make_config(str(tmp_path / "config"), {}))
    assert player.open_file("A", prores_clips_dir["p1"])
    wait_until(lambda: len(CloseBackend.made) == 1)
    [backend] = CloseBackend.made
    player._on_stream_paint_failed(True)
    assert mac_native_gate.effective_decoder() == ("ffmpeg", mac_native_gate.SOURCE_GL_FALLBACK)
    assert not hasattr(player.cap_a, "start_fast_seek")
    assert closed_on_gui_thread(backend)
    for _ in range(5):
        qapp.processEvents()
    assert len(CloseBackend.made) == 1 and len(starts_seen) == 1


@mac_only
def test_color_swap_replaces_fetcher(new_player, real_native, prores_clips_dir, tmp_path, monkeypatch, qapp):  # noqa: F811
    """색 켬/끔의 바꿔 끼우기도 열기 길을 지나므로 같은 한 자리로 덮음: 켜면 새 네이티브 H.264에 start_fast_seek 한 번(부품 하나),
    끄면 옛 네이티브를 놓아 부품의 백엔드 close(GUI 스레드). H.264는 Task 7부터 정책이 mixed라 부품을 만듦 (예전에는 이 시험만 정책 표를
    fetch로 바꿔 뒀음)."""
    from yesoncheck import mac_color
    from yesoncheck.mac_native_source import NativeVTCapture

    starts_seen = real_native
    assert mac_fast_seek.policy_for("h264") == "mixed"
    monkeypatch.setenv(VIEWPORT_ENV, "gl")
    monkeypatch.delenv("YESONCHECK_MAC_COLOR", raising=False)
    player = new_player(make_config(str(tmp_path / "config"), {}))
    assert player.videoWidget.video_item_stream
    assert player.open_file("A", prores_clips_dir["h264"]) and isinstance(player.cap_a, cv2.VideoCapture)
    for _ in range(5):
        qapp.processEvents()
    assert CloseBackend.made == [] and starts_seen == []

    player.set_quicktime_color(True)
    assert isinstance(player.cap_a, NativeVTCapture) and mac_color.active()
    wait_until(lambda: len(CloseBackend.made) == 1)
    for _ in range(5):
        qapp.processEvents()
    assert starts_seen == [player.cap_a] and len(CloseBackend.made) == 1
    [backend] = CloseBackend.made

    player.set_quicktime_color(False)
    assert isinstance(player.cap_a, cv2.VideoCapture) and closed_on_gui_thread(backend)
