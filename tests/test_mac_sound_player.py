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

    def stop(self):
        pass

    def release(self):
        pass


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


def test_module_code_never_names_a_layer_or_video_output():
    """레이어(AVPlayerLayer)·영상 출력(AVPlayerItemVideoOutput 등)은 AVPlayer 밖에서 붙이는 것이라 재생기에서 물어볼 길이 없음 —
    그래서 모듈의 **코드**(설명 글 말고 이름·속성 참조)가 그 이름을 쓰지 않음을 AST로 봄."""
    import ast

    with open(mac_sound_player.__file__, encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    names = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
    names |= {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)}
    assert not {name for name in names if "Layer" in name or "VideoOutput" in name or name.endswith("Output_")}, names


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


def settled(qapp, player, timeout=10.0):
    """위치가 0.2초 동안 그대로일 때까지 기다림."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        before = player.position()
        spin(qapp, 0.2)
        if player.position() == before:
            return
    raise AssertionError(f"{timeout}초 안에 위치가 멈추지 않았습니다")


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
    player.release()  # 항목·타이머·끝 알림 구독까지 — 다음 시험에 구독을 남기지 않음
    assert player._end_observers == []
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


def test_ready_item_has_every_video_track_disabled_and_no_output(qapp, silent, clips, avf, capsys):
    """고친 것의 구조적 증거: 항목이 준비되면 영상 항목 트랙이 모두 꺼져 있고(소리는 켜짐), 항목에 붙은 출력(AVPlayerItemOutput)이 없음."""
    _opened(qapp, silent, clips.with_audio)
    item = silent._player.currentItem()
    kinds = {(track.assetTrack().mediaType(), bool(track.isEnabled())) for track in item.tracks()}
    assert kinds == {(avf.AVMediaTypeVideo, False), (avf.AVMediaTypeAudio, True)}, kinds
    assert list(item.outputs()) == []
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
    settled(qapp, silent)  # 멈춤이 소리 경로에 닿는 사이 1ms쯤 더 갈 수 있음(전체 실행에서 619 → 620) — 자리 잡은 뒤부터 섬
    held = silent.position()
    spin(qapp, 0.5)
    assert silent.position() == held
    assert 600 <= held < 3000


def test_set_position_is_an_exact_seek(qapp, silent, clips):
    _opened(qapp, silent, clips.with_audio)
    silent.setPosition(2345)
    spin_until(qapp, lambda: silent.position() == 2345, timeout=10)
    silent.setPosition(-50)  # QMediaPlayer처럼 0으로 자름 (앱은 '− 50ms' 오프셋을 줄 수 있음)
    spin_until(qapp, lambda: silent.position() == 0, timeout=10)


def test_stop_returns_to_zero_in_the_stopped_state(qapp, silent, clips):
    _opened(qapp, silent, clips.with_audio)
    silent.setPosition(1500)
    silent.play()
    spin_until(qapp, lambda: silent.position() > 1600)
    silent.stop()
    assert silent.state() == QMediaPlayer.StoppedState
    spin_until(qapp, lambda: silent.position() == 0, timeout=10)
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
    spin_until(qapp, lambda: 0 < silent.position() < 1500, timeout=10)
    assert silent.state() == QMediaPlayer.PlayingState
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
    """끝난 뒤 앱이 위치를 정하고 Play하면(play_video는 set_media_position 다음 play) 그 자리에서 — 처음으로 되돌리지 않음.

    옮기기는 비동기라 옮긴 직후의 position()은 한동안 옛 자리(끝)를 돌려줄 수 있음 — 그 값을 '2000을 넘었다'로 읽으면 안 됨: 예전 단언
    (`position() > 2000`을 기다린 뒤 멈추고 2000 < 위치 < 3000)은 느린 CI 러너에서 옮기기가 끝나기 전의 끝 자리를 읽고 통과한 뒤, 멈춘 자리에서
    2000(옮기기만 끝남)이나 끝 자리를 읽어 실패했음(2026-12-04 — Apple Silicon 두 번·Intel 한 번). 그래서 2000~3000 사이의 위치가 보일 때까지
    읽은 값을 모아, 그 사이에 2000보다 앞(= 처음부터 다시 재생)이 한 번도 없었음을 본다 — 옛 끝 자리(3000보다 뒤)는 조건에도 실패에도 안 걸림."""
    import CoreMedia

    _opened(qapp, silent, clips.with_audio)
    duration = round(CoreMedia.CMTimeGetSeconds(silent._player.currentItem().duration()) * 1000)
    assert duration > 4000  # 끝 자리가 2000~3000 구간과 겹치지 않아야 위 가름이 성립
    silent.setPosition(duration - 200)
    silent.play()
    spin_until(qapp, lambda: silent.state() == QMediaPlayer.StoppedState, timeout=10)
    silent.setPosition(2000)
    silent.play()
    seen = []

    def playing_from_there():
        seen.append(silent.position())
        return 2000 < seen[-1] < 3000

    spin_until(qapp, playing_from_there, timeout=10)
    # 옮기기가 끝나기 전의 옛 끝 자리를 보고 재생기가 '끝'으로 정지하지 않았어야 함(_check_end — 그랬다면 2000에 선 채 위 기다림이 한도에 걸림)
    assert silent.state() == QMediaPlayer.PlayingState, seen[:60]
    silent.pause()
    assert min(seen) >= 2000, seen[:60]  # 처음(0)부터 다시 재생했다면 2000에 닿기 전의 위치들이 보였을 것
    assert silent.position() >= 2000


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


# ---------------------------------------------------------------- 준비 전의 위치 옮기기·정지


def test_seek_before_the_item_is_ready_is_kept(qapp, silent, clips):
    silent.setMedia(_content(clips.with_audio))
    silent.setPosition(1500)  # 아직 여는 중
    spin_until(qapp, lambda: _loaded(silent))
    spin_until(qapp, lambda: silent.position() == 1500, timeout=10)
    settled(qapp, silent)
    assert silent.position() == 1500


def test_stop_before_the_item_is_ready_leaves_zero(qapp, silent, clips):
    silent.setMedia(_content(clips.with_audio))
    silent.setPosition(1500)  # 아직 여는 중 — 뒤이은 stop이 이것을 덮어야 함
    silent.stop()
    spin_until(qapp, lambda: _loaded(silent))
    settled(qapp, silent)
    assert silent.position() == 0 and silent.state() == QMediaPlayer.StoppedState


# ---------------------------------------------------------------- 재생 중 멈춤·실패는 조용하지 않음


class _Stalled:
    """AVPlayer를 감싸 재생 속도·재생기 상태·오류만 바꿔 보여 줌 (재생이 도중에 멈춘 꼴) — 나머지는 그대로 넘김."""

    def __init__(self, player, rate=None, status=None, error=None):
        self.player = player
        self._rate, self._status, self._error = rate, status, error

    def rate(self):
        return self.player.rate() if self._rate is None else self._rate

    def status(self):
        return self.player.status() if self._status is None else self._status

    def error(self):
        return self.player.error() if self._error is None else self._error

    def __getattr__(self, name):
        return getattr(self.player, name)


def _stall_lines(err):
    return [line for line in err.splitlines() if line.startswith("[소리] 재생이 멈춤: ")]


def test_rate_falling_to_zero_mid_file_is_reported_once_and_stops(qapp, silent, clips, capsys):
    _opened(qapp, silent, clips.with_audio)
    silent.play()
    spin_until(qapp, lambda: silent.position() > 300)
    real = silent._player
    real.pause()  # AVFoundation이 도중에 재생을 멈춘 꼴: 속도 0, 끝이 아님 — 우리 상태는 재생 중
    capsys.readouterr()
    spin_until(qapp, lambda: silent.state() == QMediaPlayer.StoppedState, timeout=10)
    spin(qapp, 0.5)
    lines = _stall_lines(capsys.readouterr().err)
    assert len(lines) == 1, lines
    assert "재생 속도 0" in lines[0] and "항목 오류 없음" in lines[0] and lines[0].endswith("— with_audio.mov"), lines[0]
    assert not silent._timer.isActive()


def test_failed_player_status_mid_file_is_reported_with_its_error(qapp, silent, clips, capsys, avf):
    import Foundation

    _opened(qapp, silent, clips.with_audio)
    silent.play()
    spin_until(qapp, lambda: silent.position() > 300)
    error = Foundation.NSError.errorWithDomain_code_userInfo_(
        "AVFoundationErrorDomain", -11819, {Foundation.NSLocalizedDescriptionKey: "Cannot Complete Action"})
    capsys.readouterr()
    silent._player = _Stalled(silent._player, status=avf.AVPlayerStatusFailed, error=error)
    try:
        spin_until(qapp, lambda: silent.state() == QMediaPlayer.StoppedState, timeout=10)
        lines = _stall_lines(capsys.readouterr().err)
        assert len(lines) == 1, lines
        assert "재생기 오류 Cannot Complete Action (도메인 AVFoundationErrorDomain, 코드 -11819)" in lines[0], lines[0]
        assert "파일을 다시 열면 새 재생기" in lines[0], lines[0]
        assert not silent._timer.isActive()
    finally:
        silent._player = silent._player.player


def test_failed_player_is_replaced_on_the_next_open(qapp, silent, clips, capsys, avf):
    """실패한 AVPlayer는 다시 쓸 수 없음 — 다음 setMedia가 새 AVPlayer를 만들고 볼륨·끝 동작·기다림 설정을 그대로 줌(레이어·출력 없음)."""
    _opened(qapp, silent, clips.with_audio)
    silent.play()
    spin_until(qapp, lambda: silent.position() > 300)
    old = silent._player
    silent._player = _Stalled(old, status=avf.AVPlayerStatusFailed)
    spin_until(qapp, lambda: silent.state() == QMediaPlayer.StoppedState, timeout=10)

    silent.setMedia(_content(clips.no_audio))
    fresh = silent._player
    assert not isinstance(fresh, _Stalled) and fresh is not old and isinstance(fresh, avf.AVPlayer)
    assert fresh.volume() == 0 and fresh.actionAtItemEnd() == avf.AVPlayerActionAtItemEndPause
    assert fresh.automaticallyWaitsToMinimizeStalling() is True
    spin_until(qapp, lambda: _loaded(silent))
    assert list(fresh.currentItem().outputs()) == []
    capsys.readouterr()
    silent.play()
    spin_until(qapp, lambda: silent.position() > 300)
    silent.pause()
    assert _stall_lines(capsys.readouterr().err) == []


def test_healthy_player_is_kept_on_the_next_open(qapp, silent, clips):
    _opened(qapp, silent, clips.with_audio)
    player = silent._player
    _opened(qapp, silent, clips.no_audio)
    assert silent._player is player


def test_player_waits_on_slow_media_instead_of_stopping(qapp, silent, avf):
    """속도 0 = 멈춤으로 보는 규칙은 느린 볼륨을 기다리는 동안 속도가 1로 남는다고 가정 — 그 설정을 SDK 기본값에 맡기지 않고 켬."""
    assert silent._player.automaticallyWaitsToMinimizeStalling() is True


def test_normal_moments_with_rate_zero_stay_quiet(qapp, silent, clips, capsys):
    """Play를 항목이 준비되기 전에 누름·재생 중 위치 옮기기·끝에 닿음 — 멈춤 줄이 나오면 안 됨."""
    import CoreMedia

    capsys.readouterr()
    silent.setMedia(_content(clips.with_audio))
    silent.play()  # 아직 여는 중
    spin_until(qapp, lambda: silent.position() > 300)
    for target in (2000, 500, 3000):
        silent.setPosition(target)
        spin(qapp, 0.15)
    assert silent.state() == QMediaPlayer.PlayingState
    duration = round(CoreMedia.CMTimeGetSeconds(silent._player.currentItem().duration()) * 1000)
    silent.setPosition(duration - 300)
    spin_until(qapp, lambda: silent.mediaStatus() == QMediaPlayer.EndOfMedia, timeout=10)
    spin(qapp, 0.5)
    assert _stall_lines(capsys.readouterr().err) == []


# ---------------------------------------------------------------- 타이머 슬롯은 예외를 내보내지 않음


def test_poll_exception_is_reported_once_and_polling_stops(qapp, silent, clips, monkeypatch):
    reports = []
    monkeypatch.setattr(mac_sound_player.error_window, "report_from_handler",
                        lambda prefix, context: reports.append((prefix, context, sys.exc_info()[1])))
    _opened(qapp, silent, clips.with_audio)
    silent.play()

    def boom():
        raise RuntimeError("시험용 고장")

    monkeypatch.setattr(silent, "_check_end", boom)
    silent._poll()  # 슬롯 밖으로 예외가 나오지 않음
    silent._poll()
    assert len(reports) == 1 and reports[0][0] == "[소리]" and isinstance(reports[0][2], RuntimeError), reports
    context = reports[0][1]
    assert "다시 열" in context and "YESONCHECK_MAC_SOUND=qt" in context, context  # 무엇을 잃었고 어떻게 되살리는지
    assert not silent._timer.isActive()
    silent.pause()
    silent.play()  # 같은 파일에서는 다시 Play해도 타이머를 다시 켜지 않음 — 고장 난 확인을 되풀이하지 않음
    assert not silent._timer.isActive()
    silent.pause()


def test_poll_exception_latch_is_reset_by_opening_a_file(qapp, silent, clips, monkeypatch, capsys):
    """한 번 고장 나도 다음에 연 파일은 다시 확인함 (열림·소리 트랙 줄, 끝)."""
    monkeypatch.setattr(mac_sound_player.error_window, "report_from_handler", lambda prefix, context: None)
    _opened(qapp, silent, clips.with_audio)

    def boom():
        raise RuntimeError("시험용 고장")

    monkeypatch.setattr(silent, "_check_end", boom)
    silent.play()
    silent._poll()
    assert silent._poll_broken
    monkeypatch.delattr(silent, "_check_end")  # 고장의 원인이 사라짐
    silent.pause()
    capsys.readouterr()
    silent.setMedia(_content(clips.no_audio))
    spin_until(qapp, lambda: _loaded(silent))
    assert "[소리] 소리 트랙: 없음 — no_audio.mov" in capsys.readouterr().out
    silent.play()
    assert silent._timer.isActive()
    silent.pause()


# ---------------------------------------------------------------- 창을 닫으면 놓음 (Mac 재생기만)


def assert_clean_close(capsys):
    """창 닫기 정리(_release_resources_on_close)는 예외를 잡아 한 줄만 찍으므로 그 줄이 없고 끝까지 갔는지 봄."""
    out = capsys.readouterr().out
    assert "빠른 리소스 정리 완료" in out and "앱 종료 중 오류" not in out, out


def test_release_drops_the_item_and_stops_the_timer(qapp, silent, clips):
    _opened(qapp, silent, clips.with_audio)
    silent.play()
    silent.release()
    assert silent._player.currentItem() is None and not silent._timer.isActive()
    assert silent._end_observers == []  # 끝 알림 구독도 뗌
    assert silent.state() == QMediaPlayer.StoppedState and silent.mediaStatus() == QMediaPlayer.NoMedia


def test_closing_the_window_releases_the_mac_player(new_player, dialogs, tmp_path, monkeypatch, clips, capsys):  # noqa: F811
    monkeypatch.setenv(ENV, "avplayer")
    player = new_player(make_config(str(tmp_path), {}))
    player._media_volume = 0
    assert player.open_file("A", clips.with_audio)
    media = player._media_player
    capsys.readouterr()
    player.close()
    assert_clean_close(capsys)
    assert media._player.currentItem() is None and not media._timer.isActive()


def test_closing_the_window_keeps_the_qmediaplayer_path(new_player, dialogs, tmp_path, monkeypatch, clips, capsys):  # noqa: F811
    """QMediaPlayer(Windows·킬 스위치)는 닫을 때 예전처럼 stop만 — 미디어를 놓지 않음."""
    monkeypatch.setenv(ENV, "qt")
    player = new_player(make_config(str(tmp_path), {}))
    player._media_volume = 0
    assert player.open_file("A", clips.with_audio)
    media = player._media_player
    capsys.readouterr()
    player.close()
    assert_clean_close(capsys)
    assert isinstance(media, QMediaPlayer) and not media.media().isNull()
    assert media.state() == QMediaPlayer.StoppedState


# ---------------------------------------------------------------- 앱의 진짜 흐름 (Mac 기본 = 이 재생기)


def test_app_flow_with_the_mac_player(new_player, dialogs, tmp_path, monkeypatch, clips, qapp):  # noqa: F811
    """영상 A 열기 → 재생 → 일시정지 → 정지 → 시퀀스 A(소리를 놓음) → 다른 영상 → 창 닫기를 진짜 VideoPlayer로."""
    from tests.test_sequence_capture import make_seq

    monkeypatch.setenv(ENV, "avplayer")
    player = new_player(make_config(str(tmp_path), {}))
    player._media_volume = 0  # 소리가 나지 않게

    assert player.open_file("A", clips.with_audio)
    media = player._media_player
    assert isinstance(media, mac_sound_player.MacSoundPlayer) and media.volume() == 0
    spin_until(qapp, lambda: _loaded(media))
    assert media.state() == QMediaPlayer.StoppedState

    player.play_video()
    assert media.state() == QMediaPlayer.PlayingState
    spin_until(qapp, lambda: media.position() > 400)

    player.pause_video()
    assert media.state() == QMediaPlayer.PausedState
    settled(qapp, media)
    held = media.position()
    spin(qapp, 0.4)
    assert media.position() == held > 400

    player.stop_video()
    assert media.state() == QMediaPlayer.StoppedState
    spin_until(qapp, lambda: media.position() == 0, timeout=10)

    assert player.open_file("A", make_seq(str(tmp_path / "shots"), "tk1", range(1, 7)))
    assert player._media_player is media  # 새로 만들지 않음
    assert media.mediaStatus() == QMediaPlayer.NoMedia and media._player.currentItem() is None
    assert media.state() == QMediaPlayer.StoppedState and media.position() == 0

    assert player.open_file("A", clips.no_audio)
    spin_until(qapp, lambda: _loaded(media))
    assert media._name == "no_audio.mov" and media.state() == QMediaPlayer.StoppedState

    player.close()
    assert media._player.currentItem() is None and not media._timer.isActive()


# ---------------------------------------------------------------- 끝에 닿는 순간의 다시 시작 (반복 재생 — 사용자 세션에서 본 멈춤)


RESUMED = "끝 멈춤이 다시 시작 뒤에 와서 다시 재생함"


def _report_resumes(capsys, label, out, tries):
    """경합이 이 러너에서 실제로 났는지 CI 기록에 남김 (단언하지 않음 — 빠른 기계에서는 안 날 수도)."""
    with capsys.disabled():
        print(f"\n[소리 시험] {label}: {tries}번 중 '다시 재생함' {out.count(RESUMED)}번")


def _moves_from_start(qapp, player, past_ms, timeout=5.0):
    """0으로 옮긴 뒤 소리가 실제로 그 자리에서 past_ms를 넘게 가는가 — 옮긴 직후의 position()은 옮기기 전(끝) 값을 줄 때가 있어(이 Mac, 0.25초
    클립에서 관찰) 먼저 시작 자리(50ms 이하)를 본 뒤에만 셈 (아니면 옛 값에 속아 거짓 통과)."""
    seen_start = False
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        position = player.position()
        if position <= 50:
            seen_start = True
        elif seen_start and position > past_ms:
            return True
        spin(qapp, 0.005)
    return False


def _restart_at_the_end(qapp, player, duration):
    """끝 250ms 앞에서 재생 → 위치가 길이에 닿자마자(우리 확인 타이머가 끝을 알아채기 전) setPosition(0) + play — 반복 재생의 다시 시작.
    → 그 뒤 소리가 다시 가는가."""
    player.setPosition(duration - 250)
    player.play()
    spin_until(qapp, lambda: player.position() >= duration, timeout=10)
    player.setPosition(0)
    player.play()
    ok = _moves_from_start(qapp, player, 300) and player._player.rate() != 0 and player.state() == QMediaPlayer.PlayingState
    player.pause()
    return ok


def test_restart_right_at_the_natural_end_keeps_playing(qapp, silent, clips, capsys):
    """AVPlayer는 끝에 닿은 뒤 '끝에서 멈춤'을 조금 늦게(~30ms) 적용함 — 그 사이에 0으로 옮기고 Play하면 옮긴 뒤에 멈춤이 와서 위치 0·속도 0으로
    남았음(고치기 전 이 Mac에서 9/10·15/15). 매번 다시 가야 하고 멈춤 줄이 없어야 함."""
    import CoreMedia

    _opened(qapp, silent, clips.with_audio)
    duration = round(CoreMedia.CMTimeGetSeconds(silent._player.currentItem().duration()) * 1000)
    capsys.readouterr()
    results = [_restart_at_the_end(qapp, silent, duration) for _ in range(6)]
    captured = capsys.readouterr()
    _report_resumes(capsys, "끝 직후 다시 시작", captured.out, len(results))
    assert results == [True] * 6, results
    assert _stall_lines(captured.err) == []


def test_stale_end_notification_after_a_restart_resumes(qapp, silent, clips, capsys, avf):
    """결정적 재현: 다시 시작(0으로 옮김·Play) 뒤에 AVPlayer가 늦게 끝 멈춤(속도 0)과 끝 알림을 보내는 꼴 — 재생을 이어 가고 멈춤 줄 없음."""
    import Foundation

    _opened(qapp, silent, clips.with_audio)
    silent.play()
    silent.setPosition(0)
    spin_until(qapp, lambda: silent.position() > 100)
    capsys.readouterr()
    silent._player.pause()  # 늦게 온 '끝에서 멈춤'
    Foundation.NSNotificationCenter.defaultCenter().postNotificationName_object_(
        avf.AVPlayerItemDidPlayToEndTimeNotification, silent._player.currentItem())
    held = silent.position()
    spin_until(qapp, lambda: silent.position() > held + 300, timeout=10)
    assert silent.state() == QMediaPlayer.PlayingState and silent._player.rate() != 0
    assert _stall_lines(capsys.readouterr().err) == []
    silent.pause()


def test_end_notification_while_paused_does_not_resume(qapp, silent, clips, avf):
    import Foundation

    _opened(qapp, silent, clips.with_audio)
    silent.setPosition(1000)
    silent.pause()
    Foundation.NSNotificationCenter.defaultCenter().postNotificationName_object_(
        avf.AVPlayerItemDidPlayToEndTimeNotification, silent._player.currentItem())
    spin(qapp, 0.3)
    assert silent._player.rate() == 0 and silent.state() == QMediaPlayer.PausedState


def _short_clip(path, frames=24, audio_seconds=1.0):
    """반복 재생 시험용: 24fps 번호 영상 frames장 + 사인파 소리 audio_seconds초 (소리가 그림과 거의 같이 끝남)."""
    from tests import prores_clips

    count = frames
    prores_clips.run_ffmpeg(
        ["-f", "rawvideo", "-pix_fmt", "yuv422p10le", "-s", f"{prores_clips.WIDTH}x{prores_clips.HEIGHT}", "-framerate", "24",
         "-i", "pipe:0", "-f", "lavfi", "-i", f"sine=frequency=440:duration={audio_seconds}",
         "-map", "0:v:0", "-map", "1:a:0", "-c:v", "prores_ks", "-profile:v", "3", "-pix_fmt", "yuv422p10le", "-c:a", "aac", path],
        "반복 재생 시험 클립", stdin_bytes=prores_clips._numbered_raw(count, "yuv422p10le"))
    return path


def test_app_loop_playback_keeps_the_sound_going(new_player, dialogs, tmp_path, monkeypatch, qapp, avf, capsys):  # noqa: F811
    """진짜 VideoPlayer의 반복 재생(handle_video_end → seek_to_frame(1) → play_video): 그림과 소리가 거의 같이 끝나는 1초 클립을 여러 바퀴 —
    바퀴마다 소리 위치가 가고, 멈춤 줄이 없음."""
    clip = _short_clip(str(tmp_path / "loop.mov"))
    monkeypatch.setenv(ENV, "avplayer")
    player = new_player(make_config(str(tmp_path), {}))
    player._media_volume = 0
    assert player.open_file("A", clip)
    media = player._media_player
    spin_until(qapp, lambda: _loaded(media))
    restarts = []
    real_end = player.handle_video_end
    monkeypatch.setattr(player, "handle_video_end", lambda: (restarts.append(len(samples)), real_end())[1])
    player.loopCheckBox.setChecked(True)
    samples = []
    capsys.readouterr()
    player.play_video()
    end = time.monotonic() + 60
    while len(restarts) < 5 and time.monotonic() < end:
        spin(qapp, 0.01)
        samples.append(media.position())
    player.pause_video()
    assert len(restarts) >= 5, restarts
    bounds = restarts[:5]
    laps = [max(samples[a:b], default=0) for a, b in zip(bounds, bounds[1:])]
    assert all(peak > 300 for peak in laps), laps  # 바퀴마다 소리가 감
    assert _stall_lines(capsys.readouterr().err) == []


def test_end_notifications_of_old_or_foreign_items_are_ignored(qapp, silent, clips, avf):
    """구독은 지금 항목과 바로 앞 항목뿐 — 두 번 전에 연 항목·남의 항목(같은 파일의 다른 AVPlayerItem)의 끝 알림은 새 파일의 재생을 건드리지 않음."""
    import Foundation

    _opened(qapp, silent, clips.with_audio)
    oldest = silent._player.currentItem()
    _opened(qapp, silent, clips.no_audio)
    _opened(qapp, silent, clips.with_audio)
    foreign = avf.AVPlayerItem.playerItemWithURL_(Foundation.NSURL.fileURLWithPath_(clips.with_audio))
    silent.play()
    spin_until(qapp, lambda: silent.position() > 100)
    silent._player.pause()  # 멈춰 둔 채(재생 중 상태) 상관없는 항목들의 알림
    for item in (oldest, foreign):
        Foundation.NSNotificationCenter.defaultCenter().postNotificationName_object_(
            avf.AVPlayerItemDidPlayToEndTimeNotification, item)
    spin(qapp, 0.05)
    assert silent._player.rate() == 0
    silent.pause()


def test_natural_end_is_not_mistaken_for_a_late_pause(qapp, silent, clips, capsys):
    """다시 시작 없이 끝에 닿으면 끝 알림은 진짜 끝 — 다시 재생하지 않고 끝(정지)."""
    import CoreMedia

    _opened(qapp, silent, clips.with_audio)
    duration = round(CoreMedia.CMTimeGetSeconds(silent._player.currentItem().duration()) * 1000)
    silent.setPosition(duration - 300)
    capsys.readouterr()
    silent.play()
    spin_until(qapp, lambda: silent.mediaStatus() == QMediaPlayer.EndOfMedia, timeout=10)
    spin(qapp, 0.3)
    out = capsys.readouterr().out
    assert "[소리] 상태: 끝 — with_audio.mov" in out and "끝 멈춤이 다시 시작 뒤에 와서" not in out, out
    assert silent._player.rate() == 0 and silent.state() == QMediaPlayer.StoppedState


def test_switching_files_right_at_the_natural_end_keeps_playing(qapp, silent, clips, capsys):
    """선택 재생의 다음 파일(setMedia → 0 → Play)도 같은 꼴: 옛 항목이 끝에 닿은 직후 바꾸면 옛 항목의 늦은 '끝에서 멈춤'이 새 파일의 재생을
    멈췄음(반복 재생을 고친 뒤 이 Mac에서 9/15). 매번 새 파일의 소리가 가야 함."""
    import CoreMedia

    results = []
    capsys.readouterr()
    for _ in range(6):
        _opened(qapp, silent, clips.with_audio)
        duration = round(CoreMedia.CMTimeGetSeconds(silent._player.currentItem().duration()) * 1000)
        silent.setPosition(duration - 250)
        silent.play()
        spin_until(qapp, lambda: silent.position() >= duration, timeout=10)
        silent.setMedia(_content(clips.with_audio))
        silent.setPosition(0)
        silent.play()
        end = time.monotonic() + 5
        while time.monotonic() < end and silent.position() <= 300:
            spin(qapp, 0.02)
        results.append(silent.position() > 300 and silent._player.rate() != 0)
        silent.pause()
    captured = capsys.readouterr()
    _report_resumes(capsys, "끝 직후 파일 바꾸기", captured.out, len(results))
    assert results == [True] * 6, results
    assert _stall_lines(captured.err) == []


def test_end_notification_while_playing_fine_does_nothing(qapp, silent, clips, avf, capsys):
    """바로 앞 항목의 늦은 끝 알림이 와도 지금 소리가 잘 가고 있으면(속도 1) 아무것도 안 함 — 기록 줄도 없음."""
    import Foundation

    _opened(qapp, silent, clips.no_audio)
    previous = silent._player.currentItem()
    _opened(qapp, silent, clips.with_audio)
    silent.play()
    spin_until(qapp, lambda: silent.position() > 100)
    capsys.readouterr()
    Foundation.NSNotificationCenter.defaultCenter().postNotificationName_object_(
        avf.AVPlayerItemDidPlayToEndTimeNotification, previous)
    spin(qapp, 0.05)
    assert "끝 멈춤이 다시 시작 뒤에 와서" not in capsys.readouterr().out
    silent.pause()


# ---------------------------------------------------------------- 알림과 늦은 멈춤의 차례·앱 명령 창 (리뷰 M1·M2)


def _post_end(avf, item):
    import Foundation

    Foundation.NSNotificationCenter.defaultCenter().postNotificationName_object_(avf.AVPlayerItemDidPlayToEndTimeNotification, item)


def test_late_pause_after_the_notification_is_caught_by_the_recheck(qapp, silent, clips, avf, capsys, monkeypatch):
    """알림이 속도가 아직 1일 때 처리되고 늦은 멈춤이 바로 뒤에 와도(차례가 반대) 잠깐 뒤 다시 보고 재생을 이어 감."""
    _opened(qapp, silent, clips.with_audio)
    silent.play()
    silent.setPosition(0)
    spin_until(qapp, lambda: silent.position() > 100)
    handled = []
    real_on_item_end = silent._on_item_end
    monkeypatch.setattr(silent, "_on_item_end", lambda item: (handled.append(silent._player.rate()), real_on_item_end(item))[1])
    capsys.readouterr()
    _post_end(avf, silent._player.currentItem())
    spin_until(qapp, lambda: handled, timeout=5)  # 알림 처리됨
    assert handled == [1.0]  # 그때 속도는 아직 1
    silent._player.pause()  # 그 뒤에 온 늦은 멈춤
    held = silent.position()
    spin_until(qapp, lambda: silent.position() > held + 300, timeout=10)
    assert silent._player.rate() != 0 and capsys.readouterr().out.count(RESUMED) == 1
    silent.pause()


def test_note_long_after_the_last_command_does_not_resume_or_loop(qapp, silent, clips, avf, capsys):
    """마지막 앱 명령(Play·파일 열기·재생 중 옮기기)에서 1초 넘게 지난 알림은 늦은 멈춤으로 보지 않음 — 다시 재생하지 않고 되풀이도 없음
    (어떤 파일은 진짜 끝이 길이보다 조금 앞에서 올 수 있음 — 그때 다시 재생 → 또 끝 → … 이 되지 않게)."""
    _opened(qapp, silent, clips.with_audio)
    silent.play()
    spin_until(qapp, lambda: silent.position() > 1300, timeout=10)
    capsys.readouterr()
    silent._player.pause()
    _post_end(avf, silent._player.currentItem())
    spin(qapp, 0.5)
    assert silent._player.rate() == 0 and RESUMED not in capsys.readouterr().out


def test_internal_replay_does_not_extend_the_command_window(qapp, silent, clips, avf, capsys, monkeypatch):
    """다시 재생(우리가 부른 것)은 앱 명령이 아님 — 창을 늘리지 않아 이어지지 않음. 창을 2초로 두고 첫 알림은 1.5초(창 안 — 다시 재생),
    둘째는 2.5초(앱 명령에서는 창 밖, 다시 재생에서는 1초 — 다시 재생이 창을 늘렸다면 또 다시 재생)."""
    monkeypatch.setattr(mac_sound_player, "COMMAND_WINDOW_S", 2.0)
    _opened(qapp, silent, clips.with_audio)
    silent.play()
    started = time.monotonic()

    def note_at(seconds):
        spin(qapp, max(0.0, seconds - (time.monotonic() - started)))
        silent._player.pause()
        _post_end(avf, silent._player.currentItem())

    capsys.readouterr()
    note_at(1.5)
    spin_until(qapp, lambda: silent._player.rate() != 0, timeout=5)  # 창 안 — 다시 재생
    assert capsys.readouterr().out.count(RESUMED) == 1
    note_at(2.5)
    spin(qapp, 0.3)
    assert silent._player.rate() == 0 and RESUMED not in capsys.readouterr().out


def test_real_end_via_the_notification_alone_stops(qapp, silent, clips, monkeypatch, capsys):
    """확인 타이머 없이(알림만으로) 진짜 끝: 정지·끝, 다시 재생하지 않고 되풀이도 없음."""
    import CoreMedia

    _opened(qapp, silent, clips.with_audio)
    duration = round(CoreMedia.CMTimeGetSeconds(silent._player.currentItem().duration()) * 1000)
    silent.setPosition(duration - 300)
    monkeypatch.setattr(silent._timer, "start", lambda *args: None)  # 확인 타이머가 돌지 않게 — 끝은 알림만이 알아챔
    silent._timer.stop()
    capsys.readouterr()
    silent.play()
    assert not silent._timer.isActive()
    spin_until(qapp, lambda: silent.mediaStatus() == QMediaPlayer.EndOfMedia, timeout=10)
    spin(qapp, 0.5)
    out = capsys.readouterr().out
    assert silent.state() == QMediaPlayer.StoppedState and silent._player.rate() == 0
    assert RESUMED not in out and out.count("[소리] 상태: 끝") == 1, out


def test_end_observer_block_guards_its_whole_body(qapp, silent, clips, avf, monkeypatch):
    """끝 알림 블록(메인 큐) 안의 어떤 예외도 밖으로 내보내지 않고 한 번 알림 — 알림 객체를 읽다 실패해도."""
    import Foundation

    reports = []
    monkeypatch.setattr(mac_sound_player.error_window, "report_from_handler",
                        lambda prefix, context: reports.append((prefix, sys.exc_info()[1])))
    _opened(qapp, silent, clips.with_audio)

    def broken_isdeleted(obj):
        raise RuntimeError("시험용 고장")

    # 이 모듈이 쓰는 이름만 바꿈 (PyQt5.sip 자체는 그대로 — 다른 코드의 늦은 지움이 닿지 않게)
    monkeypatch.setattr(mac_sound_player, "sip", types.SimpleNamespace(isdeleted=broken_isdeleted))
    Foundation.NSNotificationCenter.defaultCenter().postNotificationName_object_(
        avf.AVPlayerItemDidPlayToEndTimeNotification, silent._player.currentItem())
    spin_until(qapp, lambda: reports, timeout=5)
    spin(qapp, 0.05)
    assert len(reports) == 1 and isinstance(reports[0][1], RuntimeError), reports


def test_seek_while_playing_counts_as_an_app_command(qapp, silent, clips, avf, capsys):
    """흐름 맞추기(_smooth_audio_sync)처럼 Play 없이 재생 중에 옮겨도 앱 명령 — 그 직후의 늦은 끝 멈춤은 다시 재생."""
    _opened(qapp, silent, clips.with_audio)
    silent.play()
    spin_until(qapp, lambda: silent.position() > 1300, timeout=10)  # Play에서 1초 넘게
    silent.setPosition(200)
    spin_until(qapp, lambda: 200 < silent.position() < 1000, timeout=5)
    capsys.readouterr()
    silent._player.pause()
    _post_end(avf, silent._player.currentItem())
    spin_until(qapp, lambda: silent._player.rate() != 0, timeout=5)
    assert capsys.readouterr().out.count(RESUMED) == 1
    silent.pause()


def _no_poll(player, monkeypatch):
    """확인 타이머가 돌지 않게 (열린 뒤에) — 알림 처리만 봄."""
    monkeypatch.setattr(player._timer, "start", lambda *args: None)
    player._timer.stop()


def test_note_near_the_end_of_a_short_play_does_not_resume(qapp, silent, clips, avf, capsys, monkeypatch):
    """앱 명령 창 안이라도 지금 항목의 알림이 끝 가까이(길이 − 0.05초보다 앞이지만 0.25초 안)에서 오면 늦은 멈춤으로 보지 않음 — 진짜 끝이 길이보다
    조금 앞에서 오는 파일을 짧게 재생할 때 다시 재생 → 또 끝 → … 이 되지 않게. 위치는 멈춘 채 정확히 길이 − 150ms에 고정(진짜 끝 갈래를 타지 않게)."""
    import CoreMedia

    _opened(qapp, silent, clips.with_audio)
    duration = round(CoreMedia.CMTimeGetSeconds(silent._player.currentItem().duration()) * 1000)
    _no_poll(silent, monkeypatch)  # 느린 러너에서 멈춤 확인이 먼저 정지로 바꾸면 알림이 _late_note까지 가지 않음
    silent.play()
    silent._player.pause()  # 길이보다 0.15초 앞에서 온 '진짜 끝'의 꼴 — 우리 상태는 재생 중
    silent.setPosition(duration - 150)  # 재생 중 옮기기 = 앱 명령 (창 안)
    spin_until(qapp, lambda: silent.position() == duration - 150, timeout=10)
    capsys.readouterr()
    assert silent.state() == QMediaPlayer.PlayingState
    _post_end(avf, silent._player.currentItem())
    spin(qapp, 0.3)
    assert silent.position() == duration - 150 and silent.mediaStatus() != QMediaPlayer.EndOfMedia
    assert silent._player.rate() == 0 and RESUMED not in capsys.readouterr().out


# ---------------------------------------------------------------- 아주 짧은 클립의 반복 재생 (6장 = 0.25초)


@pytest.fixture(scope="module")
def tiny_clip(tmp_path_factory, avf):
    return _short_clip(str(tmp_path_factory.mktemp("tiny") / "tiny.mov"), frames=6, audio_seconds=0.25)


def _tiny_duration(player):
    import CoreMedia

    return round(CoreMedia.CMTimeGetSeconds(player._player.currentItem().duration()) * 1000)


def test_restart_at_the_end_of_a_very_short_clip_keeps_playing(qapp, silent, tiny_clip, capsys):
    """6장(0.25초) 클립의 반복 재생: 끝에 닿자마자 0으로 옮기고 Play — 위치 0이 '끝에서 0.25초 안'으로 보여 다시 재생하지 않던 것
    (고치기 전 이 Mac에서 37/40 소리 없음)."""
    _opened(qapp, silent, tiny_clip)
    duration = _tiny_duration(silent)
    assert duration < 400, duration
    capsys.readouterr()
    results = []
    for _ in range(12):
        silent.setPosition(0)
        silent.play()
        spin_until(qapp, lambda: silent.position() >= duration, timeout=10)
        silent.setPosition(0)
        silent.play()
        results.append(_moves_from_start(qapp, silent, 100, timeout=3))
        silent.pause()
    captured = capsys.readouterr()
    _report_resumes(capsys, "아주 짧은 클립 끝 직후 다시 시작", captured.out, len(results))
    assert results == [True] * 12, results
    assert _stall_lines(captured.err) == []


class _Playhead:
    """MacSoundPlayer._player 자리 — 진짜 AVPlayer에 모두 맡기되 currentTime()만 시험이 정한 자리(at_ms). 늦은 멈춤 판정(_settle_end·
    _late_note·position)이 읽는 위치를 진짜 옮기기(seekToTime — 비동기)가 닿는 시간에 기대지 않고 정함. 항목·길이·속도·재생·알림은 진짜."""

    def __init__(self, player):
        self._real = player
        self.at_ms = 0

    def currentTime(self):
        import CoreMedia

        return CoreMedia.CMTimeMake(self.at_ms, 1000)

    def __getattr__(self, name):
        return getattr(self._real, name)


def test_short_item_threshold_scales_with_its_length(qapp, silent, tiny_clip, avf, capsys, monkeypatch):
    """결정적 경계: 0.25초 항목에서 늦은 멈춤으로 보는 것은 끝에서 항목 길이의 절반보다 앞일 때 — 위치 0·40%는 다시 재생, 60% 자리는 아님
    (그 자리의 알림은 길이보다 앞에서 온 진짜 끝일 수 있음 — 다시 재생하면 또 끝 → … ). 깨지는 변경: _late_note가 위치를 보지 않음(60%
    자리에서도 다시 재생) / 짧은 항목의 문턱이 길이를 따르지 않음(min(LATE_PAUSE_MIN_LEFT_S, 길이/2) 대신 0.25초 — 0 자리도 다시 재생 안 함).

    시간에 기대지 않게(2026-12-09): ① 판정이 읽는 위치는 가짜 재생 머리(_Playhead)로 정함 — 예전에는 진짜 옮기기 뒤
    spin_until(position() == 목표, 10초)로 기다렸는데 CI 가상 머신에서 그 등식이 10초 동안 서지 않은 일이 세 번(48024033889·48056626100
    Apple Silicon, 48044772701 Intel — 둘째·셋째 자리, 그동안 기록 줄 없음; 옮기기가 닿지 않았는지 1ms 어긋난 자리에 닿았는지는 기록으로
    가를 수 없음 — 어느 쪽이든 시험 준비 단계의 문제). ② '앱 명령 창'(COMMAND_WINDOW_S 1초) 안이라는 전제는 알림을 처리하기 바로
    앞에서 명령 시각을 지금으로 둠(알림이 메인 큐로 늦게 와도 창 안). ③ 알림을 처리한 뒤에 기록을 봄(고정 시간 대신 — 없음을 볼 때도)."""
    _opened(qapp, silent, tiny_clip)
    duration = _tiny_duration(silent)
    _no_poll(silent, monkeypatch)  # 느린 러너에서 멈춤 확인이 먼저 정지로 바꾸면 알림이 _late_note까지 가지 않음
    playhead = _Playhead(silent._player)
    monkeypatch.setattr(silent, "_player", playhead)
    handled = []
    real_on_item_end = silent._on_item_end

    def on_item_end(item):  # 끝 알림 블록이 부르는 자리 — 처리 바로 앞에 명령 시각(②), 처리한 뒤 셈(③)
        silent._command_at = time.monotonic()
        real_on_item_end(item)
        handled.append(item)
    monkeypatch.setattr(silent, "_on_item_end", on_item_end)
    for position, resumes in ((0, True), (round(duration * 0.4), True), (round(duration * 0.6), False)):
        silent.play()
        silent._player.pause()
        silent.setPosition(position)  # 재생 중 옮기기 = 앱 명령 — 진짜 옮기기도 그대로 감(닿기를 기다리지 않음)
        playhead.at_ms = position
        capsys.readouterr()
        assert silent.state() == QMediaPlayer.PlayingState
        count = len(handled)
        _post_end(avf, silent._player.currentItem())
        spin_until(qapp, lambda: len(handled) > count, timeout=10)  # 알림은 메인 큐로 옴 — 처리될 때까지
        out = capsys.readouterr().out
        assert (RESUMED in out) is resumes, (position, duration, out)
        silent.pause()


