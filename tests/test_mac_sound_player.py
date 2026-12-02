"""(Mac) 소리만 내는 재생기 `mac_sound_player` (2026-12-02 — 소리 재생기가 영상 트랙을 한 번 더 디코드하던 것).

Qt의 AVFoundation 백엔드는 QMediaPlayer 속에 AVPlayerLayer를 단 AVPlayer를 만들어, 앱이 영상을 재생하는 동안 소리 재생기가 영상 트랙을
몰래 한 번 더 디코드했음(이 Intel Mac, 합성 4K ProRes 4444 — VTDecoderXPCService 5.49코어 대 소리 재생기 미디어를 비우면 2.70코어).
레이어가 없는 AVPlayer는 영상 디코드 0 — 그래서 Mac은 그 재생기를 씀.

시험 묶음:
- 고르기(토글·플랫폼·시작 검증·mediaPlayer 속성) — PyObjC 없이 어디서나
- PyObjC 없는 곳에서도 모듈 import (새 프로세스에서 PyObjC를 막고)
- 진짜 AVFoundation (`importorskip` — PyObjC가 없는 Windows CI는 건너뜀). **음량은 늘 0** — 이 기계의 스피커로 소리가 나지 않게.
  pytest 프로세스는 offscreen이라 Qt 이벤트 루프가 메인 실행 루프(CFRunLoop)를 돌리지 않음 → AVPlayerItem의 상태가 바뀌지 않으므로
  시험은 `spin`이 NSRunLoop를 함께 돌림. 진짜 앱(cocoa)에서는 Qt 루프가 메인 실행 루프라 그대로 됨을 새 프로세스(cocoa) 시험이 봄.
"""

import os
import re
import subprocess
import sys
import time
import types

import pytest
from PyQt5.QtCore import QUrl
from PyQt5.QtMultimedia import QMediaContent, QMediaPlayer

from tests.test_work_paths_ui import make_config, new_player  # noqa: F401 (new_player: 픽스처)
from yesoncheck import mac_sound_player

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENV = "YESONCHECK_MAC_SOUND"


# ---------------------------------------------------------------- 토글


@pytest.mark.parametrize("env, expected", [
    ({}, "auto"), ({ENV: ""}, "auto"), ({ENV: "auto"}, "auto"), ({ENV: "AVPlayer"}, "avplayer"), ({ENV: "Qt"}, "qt"),
])
def test_sound_mode_values(env, expected):
    assert mac_sound_player.sound_mode(env) == expected


@pytest.mark.parametrize("bad", ["on", "off", "avfoundation", " qt"])
def test_sound_mode_bad_value_raises_naming_the_variable_and_the_value(bad):
    with pytest.raises(ValueError, match=re.escape(ENV)) as info:
        mac_sound_player.sound_mode({ENV: bad})
    assert repr(bad) in str(info.value)


@pytest.mark.parametrize("platform_name, env, expected", [
    ("darwin", {}, True),
    ("darwin", {ENV: "avplayer"}, True),
    ("darwin", {ENV: "qt"}, False),  # 킬 스위치 — 예전 QMediaPlayer
    ("win32", {}, False),
    ("linux", {}, False),
    ("win32", {ENV: "qt"}, False),
])
def test_use_avplayer(platform_name, env, expected):
    assert mac_sound_player.use_avplayer(env, types.SimpleNamespace(platform=platform_name)) is expected


@pytest.mark.parametrize("platform_name", ["win32", "linux"])
def test_avplayer_off_macos_raises(platform_name):
    with pytest.raises(ValueError, match="macOS"):
        mac_sound_player.use_avplayer({ENV: "avplayer"}, types.SimpleNamespace(platform=platform_name))


def test_use_avplayer_reads_the_process_environment_and_platform_by_default(monkeypatch):
    monkeypatch.setenv(ENV, "auto")
    monkeypatch.setattr(mac_sound_player.sys, "platform", "darwin")
    assert mac_sound_player.use_avplayer() is True
    monkeypatch.setattr(mac_sound_player.sys, "platform", "win32")
    assert mac_sound_player.use_avplayer() is False


def test_conftest_pins_qt_for_existing_tests():
    """기존 시험(QMediaPlayer를 보는 시험)이 Mac에서도 예전 재생기로 돌게 conftest가 qt로 고정 — 새 재생기를 보는 시험만 켬."""
    assert os.environ.get(ENV) == "qt"


def _no_window(**kwargs):
    raise AssertionError("나쁜 값인데 창을 만들었습니다")


def test_launch_rejects_a_bad_value_before_the_window(qapp, monkeypatch):
    from yesoncheck import app as app_module

    monkeypatch.setattr(app_module, "VideoPlayer", _no_window)
    monkeypatch.setenv(ENV, "coreaudio")
    with pytest.raises(ValueError, match=re.escape(repr("coreaudio"))):
        app_module.launch(["yesoncheck"])


def test_launch_rejects_avplayer_off_macos_before_the_window(qapp, monkeypatch):
    from yesoncheck import app as app_module

    monkeypatch.setattr(app_module, "VideoPlayer", _no_window)
    monkeypatch.setenv(ENV, "avplayer")
    monkeypatch.setattr(mac_sound_player, "sys", types.SimpleNamespace(platform="win32"))
    with pytest.raises(ValueError, match="macOS"):
        app_module.launch(["yesoncheck"])


# ---------------------------------------------------------------- mediaPlayer 속성이 고름 (PyObjC 없이 — 가짜 재생기)


class _FakeSoundPlayer:
    made = []

    def __init__(self, parent):
        self.parent = parent
        self.volumes = []
        _FakeSoundPlayer.made.append(self)

    def setVolume(self, volume):
        self.volumes.append(volume)


@pytest.fixture
def fake_sound_player(monkeypatch):
    _FakeSoundPlayer.made = []
    monkeypatch.setattr(mac_sound_player, "MacSoundPlayer", _FakeSoundPlayer)
    return _FakeSoundPlayer


def test_property_makes_the_avplayer_player_on_macos(new_player, dialogs, tmp_path, monkeypatch, fake_sound_player):  # noqa: F811
    player = new_player(make_config(str(tmp_path), {}))
    monkeypatch.setenv(ENV, "auto")
    monkeypatch.setattr(mac_sound_player, "sys", types.SimpleNamespace(platform="darwin"))
    media = player.mediaPlayer
    assert fake_sound_player.made == [media] and media.parent is player
    assert media.volumes == [player._media_volume]  # 만들 때 정해 둔 볼륨을 줌 (QMediaPlayer와 같음)
    assert player.mediaPlayer is media  # 한 번만 만듦
    assert player.findChildren(QMediaPlayer) == []  # Qt의 재생기는 만들지 않음 (그 속에 AVPlayerLayer가 있음)


@pytest.mark.parametrize("platform_name, env", [("darwin", "qt"), ("win32", ""), ("linux", "auto")])
def test_property_makes_qmediaplayer_otherwise(new_player, dialogs, tmp_path, monkeypatch, fake_sound_player,  # noqa: F811
                                               platform_name, env, capsys):
    player = new_player(make_config(str(tmp_path), {}))
    monkeypatch.setenv(ENV, env)
    monkeypatch.setattr(mac_sound_player, "sys", types.SimpleNamespace(platform=platform_name))
    capsys.readouterr()
    media = player.mediaPlayer
    assert isinstance(media, QMediaPlayer) and fake_sound_player.made == []
    assert "[소리] 출력 장치: " in capsys.readouterr().out  # 예전 진단 기록 그대로


def test_property_lets_a_failing_avplayer_player_raise(new_player, dialogs, tmp_path, monkeypatch):  # noqa: F811
    """새 재생기를 만들지 못하면(PyObjC 없음 등) 조용히 QMediaPlayer로 넘어가지 않고 예외 그대로 (대기 커서는 되돌림)."""
    from PyQt5.QtWidgets import QApplication

    def failing(parent):
        raise ModuleNotFoundError("No module named 'AVFoundation'", name="AVFoundation")

    player = new_player(make_config(str(tmp_path), {}))
    monkeypatch.setenv(ENV, "avplayer")
    monkeypatch.setattr(mac_sound_player, "sys", types.SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(mac_sound_player, "MacSoundPlayer", failing)
    with pytest.raises(ModuleNotFoundError, match="AVFoundation"):
        player.mediaPlayer
    assert player._media_player is None and player.findChildren(QMediaPlayer) == []
    assert QApplication.overrideCursor() is None


# ---------------------------------------------------------------- PyObjC 없이 import


def test_module_imports_without_pyobjc():
    """빌드의 모듈 검사는 Windows에서도 모든 모듈을 import함 — PyObjC는 함수 안에서만. 새 프로세스에서 PyObjC 모듈을 막고 import·고르기는 되고,
    재생기를 만들면 ModuleNotFoundError 그대로(조용히 다른 재생기로 넘어가지 않음)."""
    code = (
        "import sys\n"
        "class Block:\n"
        "    def find_spec(self, name, path=None, target=None):\n"
        "        if name.split('.')[0] in ('objc', 'AVFoundation', 'CoreMedia', 'Foundation', 'AppKit', 'Quartz'):\n"
        "            raise ModuleNotFoundError(f'No module named {name!r} (막음)', name=name)\n"
        "        return None\n"
        "sys.meta_path.insert(0, Block())\n"
        "from yesoncheck import mac_sound_player, player_base\n"
        "print(mac_sound_player.use_avplayer({}, type('S', (), {'platform': 'win32'})))\n"
        "print(any(name in sys.modules for name in ('objc', 'AVFoundation', 'CoreMedia')))\n"
        "from PyQt5.QtWidgets import QApplication\n"
        "app = QApplication([])\n"
        "try:\n"
        "    mac_sound_player.MacSoundPlayer()\n"
        "except ModuleNotFoundError as exc:\n"
        "    print('ModuleNotFoundError', exc.name)\n"
    )
    env = dict(os.environ, PYTHONIOENCODING="utf-8", QT_QPA_PLATFORM="offscreen")
    proc = subprocess.run([sys.executable, "-c", code], cwd=PROJECT_ROOT, env=env, capture_output=True, text=True, encoding="utf-8",
                          timeout=300, check=False)
    assert proc.returncode == 0, f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    assert proc.stdout.strip().splitlines()[-3:] == ["False", "False", "ModuleNotFoundError objc"], proc.stdout


# ---------------------------------------------------------------- 진짜 AVFoundation (Mac)


@pytest.fixture(scope="module")
def avf():
    return pytest.importorskip("AVFoundation", reason="PyObjC(AVFoundation)가 없는 환경 — Mac lock을 설치한 곳에서만")


def spin(qapp, seconds):
    """Qt 이벤트와 메인 실행 루프(CFRunLoop — offscreen Qt는 돌리지 않음)를 함께 seconds초 돌림."""
    import Foundation

    end = time.monotonic() + seconds
    while time.monotonic() < end:
        Foundation.NSRunLoop.currentRunLoop().runUntilDate_(Foundation.NSDate.dateWithTimeIntervalSinceNow_(0.01))
        qapp.processEvents()


def spin_until(qapp, condition, timeout=15.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if condition():
            return
        spin(qapp, 0.02)
    raise AssertionError(f"{timeout}초 안에 조건이 맞지 않았습니다")


@pytest.fixture(scope="module")
def clips(tmp_path_factory, avf):
    from tests import prores_clips

    folder = tmp_path_factory.mktemp("sound_clips")
    with_audio = str(folder / "with_audio.mov")
    no_audio = str(folder / "no_audio.mov")
    prores_clips.make_voff(with_audio)  # 영상 120장(5초) + 사인파 소리 트랙
    prores_clips.make_numbered_clip(no_audio, count=48)  # 소리 트랙 없음
    return types.SimpleNamespace(with_audio=with_audio, no_audio=no_audio, missing=str(folder / "없는 파일.mov"))


@pytest.fixture
def silent(qapp, avf):
    """음량 0의 재생기 (만들자마자 — 미디어를 주기 전에)."""
    player = mac_sound_player.MacSoundPlayer()
    player.setVolume(0)
    yield player
    player.stop()
    player.setMedia(QMediaContent())
    player.deleteLater()


def _content(path):
    return QMediaContent(QUrl.fromLocalFile(path))


def _loaded(player):
    return player.mediaStatus() == QMediaPlayer.LoadedMedia


def _failed(player):
    return player.mediaStatus() == QMediaPlayer.InvalidMedia


def _opened(qapp, player, path):
    player.setMedia(_content(path))
    spin_until(qapp, lambda: _loaded(player))


def test_creation_line_says_it_does_not_decode_video(qapp, avf, capsys):
    player = mac_sound_player.MacSoundPlayer()
    out = capsys.readouterr().out
    assert "[소리] 재생기: AVPlayer" in out and "영상을 디코드하지 않음" in out, out
    assert player.state() == QMediaPlayer.StoppedState and player.position() == 0 and player.volume() == 100
    player.deleteLater()


def test_ready_item_has_every_video_track_disabled_and_no_layer(qapp, silent, clips, avf, capsys):
    """고친 것의 구조적 증거: 항목이 준비되면 영상 항목 트랙이 모두 꺼져 있고(소리는 켜짐), 재생기는 AVPlayerLayer를 갖지 않음."""
    _opened(qapp, silent, clips.with_audio)
    tracks = silent._player.currentItem().tracks()
    kinds = {(track.assetTrack().mediaType(), bool(track.isEnabled())) for track in tracks}
    assert kinds == {(avf.AVMediaTypeVideo, False), (avf.AVMediaTypeAudio, True)}, kinds
    assert not any(isinstance(value, avf.AVPlayerLayer) for value in vars(silent).values())
    out = capsys.readouterr().out
    assert "[소리] 상태: 여는 중 — with_audio.mov" in out
    assert "[소리] 상태: 열림 — with_audio.mov" in out
    assert "[소리] 소리 트랙: 있음 — with_audio.mov" in out


def test_position_advances_while_playing_and_holds_while_paused(qapp, silent, clips):
    _opened(qapp, silent, clips.with_audio)
    silent.play()
    assert silent.state() == QMediaPlayer.PlayingState
    spin_until(qapp, lambda: silent.position() >= 600)
    silent.pause()
    assert silent.state() == QMediaPlayer.PausedState
    spin(qapp, 0.2)  # 멈춤이 소리 경로에 닿는 사이 1ms쯤 더 갈 수 있음(전체 실행에서 619 → 620) — 자리 잡은 뒤부터 섬
    held = silent.position()
    spin(qapp, 0.5)
    assert silent.position() == held
    assert 600 <= held < 3000


def test_set_position_is_an_exact_seek(qapp, silent, clips):
    _opened(qapp, silent, clips.with_audio)
    silent.setPosition(2345)
    spin(qapp, 0.2)
    assert silent.position() == 2345
    silent.setPosition(-50)  # QMediaPlayer처럼 0으로 자름 (앱은 '− 50ms' 오프셋을 줄 수 있음)
    spin(qapp, 0.2)
    assert silent.position() == 0


def test_stop_returns_to_zero_in_the_stopped_state(qapp, silent, clips):
    _opened(qapp, silent, clips.with_audio)
    silent.setPosition(1500)
    silent.play()
    spin(qapp, 0.3)
    silent.stop()
    assert silent.state() == QMediaPlayer.StoppedState
    spin(qapp, 0.3)
    assert silent.position() == 0 and silent.state() == QMediaPlayer.StoppedState


def test_volume_round_trip(qapp, silent, avf):
    for volume in (0, 1, 37, 100):
        silent.setVolume(volume)
        assert silent.volume() == volume
        assert silent._player.volume() == pytest.approx(volume / 100)
    silent.setVolume(150)  # QMediaPlayer처럼 0..100으로 자름
    assert silent.volume() == 100
    silent.setVolume(-3)
    assert silent.volume() == 0 and silent._player.volume() == 0


def test_empty_media_drops_the_item(qapp, silent, clips):
    _opened(qapp, silent, clips.with_audio)
    silent.setPosition(1000)
    silent.setMedia(QMediaContent())
    assert silent._player.currentItem() is None
    assert silent.state() == QMediaPlayer.StoppedState and silent.position() == 0
    silent.play()  # 미디어가 없으면 아무것도 안 함
    assert silent.state() == QMediaPlayer.StoppedState


def test_file_without_audio_is_normal(qapp, silent, clips, capsys):
    capsys.readouterr()
    _opened(qapp, silent, clips.no_audio)
    captured = capsys.readouterr()
    assert "[소리] 소리 트랙: 없음 — no_audio.mov" in captured.out
    assert "[소리] 상태: 열림 — no_audio.mov" in captured.out
    assert captured.err == ""  # 오류 줄 없음
    silent.play()
    spin(qapp, 0.3)
    silent.pause()


def test_unreadable_file_leaves_a_visible_error_line(qapp, silent, clips, capsys):
    """열지 못한 파일: 오류 창 없이 기록(stderr)에 AVFoundation이 준 사유(설명·도메인·코드) 그대로 한 줄."""
    capsys.readouterr()
    silent.setMedia(_content(clips.missing))
    spin_until(qapp, lambda: _failed(silent))
    err = capsys.readouterr().err
    line = next((line for line in err.splitlines() if line.startswith("[소리] 열 수 없음: ")), None)
    assert line is not None and line.endswith("— 없는 파일.mov"), err
    assert "도메인 " in line and "코드 " in line, line
    silent.play()  # 열지 못한 파일은 재생하지 않음 (QMediaPlayer의 InvalidMedia와 같음)
    assert silent.state() == QMediaPlayer.StoppedState


def test_end_of_media_stops_like_qmediaplayer(qapp, silent, clips):
    _opened(qapp, silent, clips.with_audio)
    import CoreMedia

    duration = round(CoreMedia.CMTimeGetSeconds(silent._player.currentItem().duration()) * 1000)
    assert duration > 4000
    silent.setPosition(duration - 300)
    silent.play()
    spin_until(qapp, lambda: silent.state() == QMediaPlayer.StoppedState, timeout=10)
    silent.play()  # 끝에서 다시 Play — QMediaPlayer처럼 처음부터
    spin(qapp, 0.2)
    assert silent.state() == QMediaPlayer.PlayingState and silent.position() < 1500
    silent.pause()


def test_real_property_gives_the_avplayer_player(new_player, dialogs, tmp_path, monkeypatch, avf):  # noqa: F811
    player = new_player(make_config(str(tmp_path), {}))
    player._media_volume = 0  # 소리가 나지 않게 (재생도 하지 않음)
    monkeypatch.setenv(ENV, "auto")
    media = player.mediaPlayer
    assert isinstance(media, mac_sound_player.MacSoundPlayer) and media.parent() is player
    assert media.volume() == 0 and player.findChildren(QMediaPlayer) == []


COCOA_CHILD = r"""
import sys
sys.path.insert(0, sys.argv[1])
from PyQt5.QtCore import QTimer, QUrl
from PyQt5.QtMultimedia import QMediaContent, QMediaPlayer
from PyQt5.QtWidgets import QApplication
app = QApplication([])
from yesoncheck import mac_sound_player
player = mac_sound_player.MacSoundPlayer()
player.setVolume(0)
player.setMedia(QMediaContent(QUrl.fromLocalFile(sys.argv[2])))
def check():
    status = player.mediaStatus()
    if status in (QMediaPlayer.LoadedMedia, QMediaPlayer.InvalidMedia):
        print("loaded" if status == QMediaPlayer.LoadedMedia else "failed", flush=True)
        app.quit()
QTimer.singleShot(15000, app.quit)
poll = QTimer()
poll.timeout.connect(check)
poll.start(20)
app.exec_()
"""


def test_qt_event_loop_alone_drives_it_in_the_real_platform(clips):
    """진짜 앱(cocoa)에서는 Qt 이벤트 루프만으로 항목이 열림 — 위 시험들처럼 NSRunLoop를 따로 돌리지 않음."""
    env = dict(os.environ, PYTHONIOENCODING="utf-8", QT_QPA_PLATFORM="cocoa")
    proc = subprocess.run([sys.executable, "-c", COCOA_CHILD, PROJECT_ROOT, clips.with_audio], env=env, capture_output=True,
                          text=True, encoding="utf-8", timeout=120, check=False)
    assert proc.returncode == 0, f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    assert "[소리] 상태: 열림 — with_audio.mov" in proc.stdout
    assert proc.stdout.strip().splitlines()[-1] == "loaded", proc.stdout



def test_seek_after_the_end_is_kept_by_play(qapp, silent, clips):
    """끝난 뒤 앱이 위치를 정하고 Play하면(play_video는 set_media_position 다음 play) 그 자리에서 — 처음으로 되돌리지 않음."""
    import CoreMedia

    _opened(qapp, silent, clips.with_audio)
    duration = round(CoreMedia.CMTimeGetSeconds(silent._player.currentItem().duration()) * 1000)
    silent.setPosition(duration - 200)
    silent.play()
    spin_until(qapp, lambda: silent.state() == QMediaPlayer.StoppedState, timeout=10)
    silent.setPosition(2000)
    silent.play()
    spin(qapp, 0.2)
    silent.pause()
    assert 2000 <= silent.position() < 3000


class _RecordingSeeks:
    """AVPlayer를 감싸 위치 옮기기의 인자를 기록하고 그대로 넘김."""

    def __init__(self, player):
        self.player = player
        self.seeks = []

    def seekToTime_toleranceBefore_toleranceAfter_(self, target, before, after):
        self.seeks.append((target, before, after))
        return self.player.seekToTime_toleranceBefore_toleranceAfter_(target, before, after)

    def __getattr__(self, name):
        return getattr(self.player, name)


def test_seeks_ask_for_zero_tolerance(qapp, silent, clips):
    """정확한 위치 옮기기: 앞뒤 허용 오차 0으로 부르고, 음수는 0으로 잘라 부름 (작은 시험 클립은 허용 오차가 있어도 같은 자리에 닿아 결과만으로는 못 가름)."""
    import CoreMedia

    _opened(qapp, silent, clips.with_audio)
    recorder = _RecordingSeeks(silent._player)
    silent._player = recorder
    silent.setPosition(1234)
    silent.setPosition(-50)
    silent.stop()
    assert [(CoreMedia.CMTimeGetSeconds(target), CoreMedia.CMTimeCompare(before, CoreMedia.kCMTimeZero),
             CoreMedia.CMTimeCompare(after, CoreMedia.kCMTimeZero)) for target, before, after in recorder.seeks] == \
        [(1.234, 0, 0), (0.0, 0, 0), (0.0, 0, 0)]
    silent._player = recorder.player
