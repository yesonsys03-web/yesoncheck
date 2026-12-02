"""(Mac) 영상 트랙을 디코드하지 않는 소리 재생기 (2026-12-02).

Qt의 AVFoundation 백엔드는 QMediaPlayer 속에 AVPlayerLayer를 단 AVPlayer를 만든다 — 그래서 앱이 영상을 재생하는 동안 소리 재생기가 영상
트랙을 몰래 한 번 더 디코드했다(앱은 화면용으로 따로 디코드함). 이 Intel Mac(i9-9900K), 합성 4K ProRes 4444에서 VTDecoderXPCService
5.49코어 대 소리 재생기의 미디어를 비우면 2.70코어. 스파이크: 레이어를 가진 AVPlayer 2.75코어, 레이어 없는 AVPlayer 0.00, 영상 항목 트랙을
끈 AVPlayer 0.00 — 소리는 셋 다 나고 정확한 위치 옮기기는 ~28ms.

그래서 Mac의 창(player_base.mediaPlayer)은 이 재생기를 씀: AVPlayerLayer·영상 출력을 만들지 않고, 항목이 준비되면 영상 항목 트랙을
끔(겹 안전장치). 겉모습은 앱이 쓰는 QMediaPlayer의 부분만 — setVolume·volume·setMedia(빈 QMediaContent면 항목을 놓음)·play·pause·
stop(위치 0·정지)·setPosition(정확한 위치 옮기기, 음수는 0)·position·state(QMediaPlayer의 상태 값) + 진단용 mediaStatus.

고르기 `use_avplayer` — 토글 YESONCHECK_MAC_SOUND=auto|avplayer|qt: 없거나 비면 auto(= macOS면 이 재생기, 아니면 QMediaPlayer), qt는
킬 스위치(예전 QMediaPlayer), avplayer는 macOS가 아니면 ValueError, 그 밖의 값은 ValueError — app.launch가 스플래시 전에 검증.

PyObjC는 함수 안(_pyobjc)에서만 불러온다 — 이 모듈은 PyObjC가 없는 Windows에서도 import된다(빌드의 모듈 검사). 만들다 실패하면(PyObjC
없음 등) 예외 그대로 — QMediaPlayer로 조용히 넘어가지 않는다.

진단 기록(`[소리] …` — media_player_log와 같은 머리): 만들 때 `[소리] 재생기: AVPlayer …(영상을 디코드하지 않음) · 기본 출력 장치 …`,
파일마다 `[소리] 상태: 여는 중|열림|끝 — <파일>`·`[소리] 소리 트랙: 있음|없음 — <파일>`(없음은 정상 — 오류 줄 없음), 열지 못하거나 재생
중 실패하면 stderr에 `[소리] 열 수 없음: <AVFoundation의 설명> (도메인 …, 코드 …[, 원인 …]) — <파일>`.

항목 상태는 AVFoundation이 메인 실행 루프(CFRunLoop)에서 바꾼다 — 진짜 앱(cocoa)은 Qt 이벤트 루프가 그 루프라 POLL_MS마다 보는
타이머로 충분하다(offscreen Qt는 그 루프를 돌리지 않음 — 시험은 따로 돌림). 타이머는 여는 동안과 재생 중에만 돈다.
"""

import os
import sys
import threading

from PyQt5.QtCore import QObject, QTimer
from PyQt5.QtMultimedia import QAudioDeviceInfo, QMediaPlayer

SOUND_MODE_ENV = "YESONCHECK_MAC_SOUND"
SOUND_MODES = ("auto", "avplayer", "qt")
POLL_MS = 100  # 여는 동안·재생 중 항목 상태(열림·실패·끝)를 보는 간격
END_SLACK_S = 0.05  # 끝에 닿았다고 보는 여유 (재생이 멈춘 자리가 길이보다 이만큼 앞이어도 끝)
LOG_PREFIX = "[소리]"


def sound_mode(env=os.environ):
    """YESONCHECK_MAC_SOUND: 없거나 비면 "auto", "auto"·"avplayer"·"qt"(대소문자 무시)는 소문자로, 그 밖은 ValueError."""
    given = env.get(SOUND_MODE_ENV, "")
    mode = given.lower() or "auto"
    if mode not in SOUND_MODES:
        raise ValueError(f"{SOUND_MODE_ENV}는 {', '.join(SOUND_MODES)} 중 하나여야 합니다 (비우면 auto): {given!r}")
    return mode


def use_avplayer(env=os.environ, sys_mod=None):
    """창의 소리 재생기로 이 모듈의 MacSoundPlayer를 쓰는가 — qt는 아니오, avplayer는 예(macOS가 아니면 ValueError), auto는 macOS면 예.
    sys_mod: 플랫폼을 읽을 곳 (기본은 부를 때의 이 모듈의 sys — 시험이 바꿔 끼움)."""
    platform_name = (sys if sys_mod is None else sys_mod).platform
    mode = sound_mode(env)
    if mode == "qt":
        return False
    if mode == "avplayer":
        if platform_name != "darwin":
            raise ValueError(f"{SOUND_MODE_ENV}=avplayer는 macOS에서만 쓸 수 있습니다 (이 시스템: {platform_name}) — 비우거나 qt로 두세요")
        return True
    return platform_name == "darwin"


_FRAMEWORKS = None
_IMPORT_LOCK = threading.Lock()


def _pyobjc():
    """(AVFoundation, CoreMedia, Foundation) — 처음 부를 때 잠금 아래에서 불러옴. PyObjC가 없으면 ModuleNotFoundError 그대로."""
    global _FRAMEWORKS
    with _IMPORT_LOCK:
        if _FRAMEWORKS is None:
            import objc  # noqa: F401 — PyObjC 자체가 없을 때 그 이름으로 실패하게 먼저
            import AVFoundation
            import CoreMedia
            import Foundation

            _FRAMEWORKS = (AVFoundation, CoreMedia, Foundation)
        return _FRAMEWORKS


def _error_text(error):
    """NSError → '설명 (도메인 …, 코드 …[, 원인 …])' — AVFoundation이 준 것을 줄이지 않고."""
    if error is None:
        return "AVFoundation이 오류를 주지 않음"
    text = f"{error.localizedDescription()} (도메인 {error.domain()}, 코드 {error.code()}"
    info = error.userInfo() or {}
    reason = error.localizedFailureReason()
    if reason:
        text += f", 사유 {reason}"
    underlying = info.get("NSUnderlyingError")
    if underlying is not None:
        text += f", 원인 {underlying.domain()} {underlying.code()}: {underlying.localizedDescription()}"
    return text + ")"


class MacSoundPlayer(QObject):
    """소리만 내는 AVPlayer — QMediaPlayer 자리에 꽂음 (모듈 설명). GUI 스레드에서만 부른다."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._av, self._cm, foundation = _pyobjc()
        self._url_for = foundation.NSURL.fileURLWithPath_
        # 레이어(AVPlayerLayer)·영상 출력(AVPlayerItemVideoOutput)을 만들지 않는 맨 AVPlayer — 영상을 디코드하지 않음
        self._player = self._av.AVPlayer.alloc().init()
        self._player.setActionAtItemEnd_(self._av.AVPlayerActionAtItemEndPause)
        self._volume = 100  # QMediaPlayer 기본값
        self._player.setVolume_(1.0)
        self._state = QMediaPlayer.StoppedState
        self._status = QMediaPlayer.NoMedia
        self._name = ""
        self._timer = QTimer(self)
        self._timer.setInterval(POLL_MS)
        self._timer.timeout.connect(self._poll)
        device = QAudioDeviceInfo.defaultOutputDevice().deviceName() or "(없음)"
        print(f"{LOG_PREFIX} 재생기: AVPlayer(소리만 — 레이어·영상 출력 없음, 영상 트랙 끔: 영상을 디코드하지 않음) · 기본 출력 장치 {device}",
              flush=True)

    # ---------------------------------------------------------------- QMediaPlayer의 부분

    def setVolume(self, volume):
        self._volume = max(0, min(100, int(volume)))
        self._player.setVolume_(self._volume / 100)

    def volume(self):
        return self._volume

    def setMedia(self, content):
        """content: QMediaContent — 비었으면 항목을 놓음(소리 없음), 아니면 그 로컬 파일을 엶. 어느 쪽이든 정지 상태."""
        self._player.pause()
        self._state = QMediaPlayer.StoppedState
        url = content.canonicalUrl()
        if url.isEmpty():
            self._player.replaceCurrentItemWithPlayerItem_(None)
            self._status, self._name = QMediaPlayer.NoMedia, ""
            self._timer.stop()
            return
        if not url.isLocalFile():
            raise ValueError(f"소리 재생기는 로컬 파일만 엽니다: {url.toString()}")
        self._name = url.fileName()
        self._player.replaceCurrentItemWithPlayerItem_(self._av.AVPlayerItem.playerItemWithURL_(self._url_for(url.toLocalFile())))
        self._status = QMediaPlayer.LoadingMedia
        print(f"{LOG_PREFIX} 상태: 여는 중 — {self._name}", flush=True)
        self._timer.start()

    def play(self):
        if self._player.currentItem() is None or self._status == QMediaPlayer.InvalidMedia:
            return  # QMediaPlayer처럼: 미디어가 없거나 열지 못했으면 정지 그대로
        if self._status == QMediaPlayer.EndOfMedia:  # 끝에서 (옮기지 않고) 다시 Play — QMediaPlayer처럼 처음부터
            self._seek(0)
        self._player.play()
        self._state = QMediaPlayer.PlayingState
        self._timer.start()

    def pause(self):
        if self._player.currentItem() is None or self._status == QMediaPlayer.InvalidMedia:
            return
        self._player.pause()
        self._state = QMediaPlayer.PausedState

    def stop(self):
        """멈추고 위치 0, 정지 상태 (QMediaPlayer.stop과 같음)."""
        self._player.pause()
        if self._player.currentItem() is not None:
            self._seek(0)
        self._state = QMediaPlayer.StoppedState

    def setPosition(self, position_ms):
        """정확한 위치 옮기기 (앞뒤 허용 오차 0). 음수는 0 (QMediaPlayer와 같음)."""
        if self._player.currentItem() is not None:
            self._seek(max(0, int(position_ms)))

    def position(self):
        """지금 위치(ms) — 항목이 없거나 시각을 모르면 0."""
        if self._player.currentItem() is None:
            return 0
        seconds = self._cm.CMTimeGetSeconds(self._player.currentTime())
        return 0 if seconds != seconds else max(0, round(seconds * 1000))  # NaN이면 0

    def state(self):
        return self._state

    def mediaStatus(self):
        """진단·시험용: NoMedia·LoadingMedia·LoadedMedia·EndOfMedia·InvalidMedia 중 하나 (QMediaPlayer의 값)."""
        return self._status

    # ---------------------------------------------------------------- 안쪽

    def _seek(self, position_ms):
        if self._status == QMediaPlayer.EndOfMedia:  # 끝에서 옮기면 다시 열린 상태 — 다음 Play는 그 자리에서
            self._status = QMediaPlayer.LoadedMedia
        zero = self._cm.kCMTimeZero
        self._player.seekToTime_toleranceBefore_toleranceAfter_(self._cm.CMTimeMake(position_ms, 1000), zero, zero)

    def _poll(self):
        """여는 동안: 열림(영상 트랙 끄기·소리 트랙 기록)·실패. 재생 중: 실패·끝. 둘 다 아니면 타이머를 멈춤."""
        item = self._player.currentItem()
        if item is None:
            self._timer.stop()
            return
        status = item.status()
        if status == self._av.AVPlayerItemStatusFailed and self._status != QMediaPlayer.InvalidMedia:
            self._player.pause()
            self._state, self._status = QMediaPlayer.StoppedState, QMediaPlayer.InvalidMedia
            print(f"{LOG_PREFIX} 열 수 없음: {_error_text(item.error())} — {self._name}", file=sys.stderr, flush=True)
        elif status == self._av.AVPlayerItemStatusReadyToPlay and self._status == QMediaPlayer.LoadingMedia:
            self._status = QMediaPlayer.LoadedMedia
            self._ready(item)
        self._check_end()
        if self._status != QMediaPlayer.LoadingMedia and self._state != QMediaPlayer.PlayingState:
            self._timer.stop()

    def _ready(self, item):
        audio = False
        for track in item.tracks():
            kind = track.assetTrack().mediaType()
            if kind == self._av.AVMediaTypeVideo:
                track.setEnabled_(False)  # 겹 안전장치 — 레이어가 없어도 영상 트랙은 끔
            elif kind == self._av.AVMediaTypeAudio:
                audio = True
        print(f"{LOG_PREFIX} 상태: 열림 — {self._name}", flush=True)
        print(f"{LOG_PREFIX} 소리 트랙: {'있음' if audio else '없음'} — {self._name}", flush=True)

    def _check_end(self):
        """재생 중인데 재생이 멈췄고 위치가 길이에 닿았으면 끝 — QMediaPlayer처럼 정지 상태로."""
        if self._state != QMediaPlayer.PlayingState or self._player.rate() != 0:
            return
        item = self._player.currentItem()
        if item is None or self._status != QMediaPlayer.LoadedMedia:
            return
        duration = self._cm.CMTimeGetSeconds(item.duration())
        current = self._cm.CMTimeGetSeconds(self._player.currentTime())
        if duration == duration and current == current and current >= duration - END_SLACK_S:
            self._state, self._status = QMediaPlayer.StoppedState, QMediaPlayer.EndOfMedia
            print(f"{LOG_PREFIX} 상태: 끝 — {self._name}", flush=True)
