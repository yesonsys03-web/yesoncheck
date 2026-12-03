"""(Mac) 영상 트랙을 디코드하지 않는 소리 재생기 (2026-12-02).

Qt의 AVFoundation 백엔드는 QMediaPlayer 속에 AVPlayerLayer를 단 AVPlayer를 만든다 — 그래서 앱이 영상을 재생하는 동안 소리 재생기가 영상
트랙을 몰래 한 번 더 디코드했다(앱은 화면용으로 따로 디코드함). 이 Intel Mac(i9-9900K), 합성 4K ProRes 4444에서 VTDecoderXPCService
5.49코어 대 소리 재생기의 미디어를 비우면 2.70코어. 스파이크: 레이어를 가진 AVPlayer 2.75코어, 레이어 없는 AVPlayer 0.00, 영상 항목 트랙을
끈 AVPlayer 0.00 — 소리는 셋 다 나고 정확한 위치 옮기기는 ~28ms.

그래서 Mac의 창(player_base.mediaPlayer)은 이 재생기를 씀: AVPlayerLayer·영상 출력을 만들지 않고, 항목이 준비되면 영상 항목 트랙을
끔(겹 안전장치). 겉모습은 앱이 쓰는 QMediaPlayer의 부분만 — setVolume·volume·setMedia(빈 QMediaContent면 항목을 놓음)·play·pause·
stop(위치 0·정지)·setPosition(정확한 위치 옮기기, 음수는 0 — 여는 중에 옮겨도 열린 뒤 그 자리)·position·state(QMediaPlayer의 상태 값)
+ 진단용 mediaStatus + 창을 닫을 때 부르는 release(항목을 놓고 타이머를 멈춤 — player_base가 Mac 재생기에만).

고르기 `use_avplayer` — 토글 YESONCHECK_MAC_SOUND=auto|avplayer|qt: 없거나 비면 auto(= macOS면 이 재생기, 아니면 QMediaPlayer), qt는
킬 스위치(예전 QMediaPlayer), avplayer는 macOS가 아니면 ValueError, 그 밖의 값은 ValueError — app.launch가 스플래시 전에 검증.

PyObjC는 함수 안(_pyobjc)에서만 불러온다 — 이 모듈은 PyObjC가 없는 Windows에서도 import된다(빌드의 모듈 검사). 만들다 실패하면(PyObjC
없음 등) 예외 그대로 — QMediaPlayer로 조용히 넘어가지 않는다.

진단 기록(`[소리] …` — media_player_log와 같은 머리): 만들 때 `[소리] 재생기: AVPlayer …(영상을 디코드하지 않음) · 기본 출력 장치 …`,
파일마다 `[소리] 상태: 여는 중|열림|끝 — <파일>`·`[소리] 소리 트랙: 있음|없음 — <파일>`(없음은 정상 — 오류 줄 없음), 열지 못하거나 재생
중 항목이 실패하면 stderr에 `[소리] 열 수 없음: <AVFoundation의 설명> (도메인 …, 코드 …[, 원인 …]) — <파일>`. 재생 중인데 재생기가
실패했거나 끝이 아닌 자리에서 속도가 0으로 STALL_POLLS번 이어지면 stderr에 `[소리] 재생이 멈춤: 재생기 상태 · 재생 속도 · 위치/길이 · 항목
오류 · 항목 오류 기록 · 재생기 오류 — <파일>` 한 줄 뒤 정지(타이머도 멈춤). 상태 확인(타이머 슬롯)의 예외는 한 번만
error_window.report_from_handler(트레이스백 + 오류 창)로 알리고 그 파일에서는 더 확인하지 않음(Play도 타이머를 다시 켜지 않음) —
setMedia가 걸쇠를 풀어 다음에 연 파일은 다시 확인함. 실패한 AVPlayer(status Failed)는 다시 쓸 수 없어 다음 setMedia가 새로 만듦(볼륨·끝 동작·
기다림 설정을 그대로). automaticallyWaitsToMinimizeStalling은 켜 둠 — 멈춤 판정이 '느린 볼륨을 기다리는 동안 속도 1'을 가정하고, 기본값은
실행 파일이 링크한 SDK에 따라 다름.

끝에 닿는 순간의 다시 시작(2026-12-02 — 사용자 세션의 반복 재생에서 한 바퀴 소리 없음): AVPlayer는 항목이 끝에 닿은 뒤 '끝에서 멈춤'(속도 0)과
끝 알림을 ~30ms 늦게 적용한다(이 Mac 실측: 다시 시작의 위치 옮기기가 끝난 뒤 ~1ms에 속도 0). 그 사이에 앱이 0으로 옮기고 Play(반복 재생)하거나
다음 파일을 열어 Play(선택 재생)하면 늦은 멈춤이 '뒤에' 와서 위치 0·속도 0으로 남았다. 그래서 끝 알림(AVPlayerItemDidPlayToEndTimeNotification
— 지금 항목과 바로 앞 항목만 구독, 메인 큐)이 왔을 때 우리가 재생 중인데 속도가 0이면: 지금 항목이고 위치가 끝이면 진짜 끝, 아니면 — 앱
명령(play·setMedia·재생 중 setPosition)에서 COMMAND_WINDOW_S(1초) 안일 때만 — 늦게 온 멈춤이라 다시 재생하고 stdout에 `[소리] 끝 멈춤이
다시 시작 뒤에 와서 다시 재생함 (위치 …ms) — <파일>`(이 다시 재생은 명령 시각을 바꾸지 않음 — 이어지지 않음; 창 밖이면 멈춤 확인에 맡김).
알림을 처리할 때 속도가 아직 1이면(늦은 멈춤이 알림보다 뒤) 창 안일 때 RECHECK_MS 뒤 한 번 더 봄 — 알림과 멈춤의 차례에 기대지 않음.
두 차례 모두 안전: 끝을 우리 확인이 먼저 보면 정지(EndOfMedia) → 앱의 옮기기가 풀고 Play가 그 자리에서; 다시 시작이 먼저면 늦은 멈춤을 알림
(또는 다시 보기)이 다시 재생.

항목 상태는 AVFoundation이 메인 실행 루프(CFRunLoop)에서 바꾼다 — 진짜 앱(cocoa)은 Qt 이벤트 루프가 그 루프라 POLL_MS마다 보는
타이머로 충분하다(offscreen Qt는 그 루프를 돌리지 않음 — 시험은 따로 돌림). 타이머는 여는 동안과 재생 중에만 돈다.
"""

import os
import sys
import threading
import time
import weakref

from PyQt5 import sip
from PyQt5.QtCore import QObject, QTimer
from PyQt5.QtMultimedia import QAudioDeviceInfo, QMediaContent, QMediaPlayer

from yesoncheck import error_window

SOUND_MODE_ENV = "YESONCHECK_MAC_SOUND"
SOUND_MODES = ("auto", "avplayer", "qt")
POLL_MS = 100  # 여는 동안·재생 중 항목 상태(열림·실패·끝)를 보는 간격
END_SLACK_S = 0.05  # 끝에 닿았다고 보는 여유 (재생이 멈춘 자리가 길이보다 이만큼 앞이어도 끝)
COMMAND_WINDOW_S = 1.0  # 끝 알림을 '늦게 온 끝 멈춤'으로 보는 것은 앱 명령(Play·파일 열기·재생 중 옮기기)에서 이 안일 때만
LATE_PAUSE_MIN_LEFT_S = 0.25  # 지금 항목의 알림을 늦은 멈춤으로 보려면 위치가 끝에서 이만큼(짧은 항목은 길이의 절반)은 앞이어야 함 (끝 가까이면 진짜 끝일 수 있음)
RECHECK_MS = 50  # 끝 알림을 처리할 때 속도가 아직 1이면 이만큼 뒤에 다시 봄 (늦은 멈춤이 알림보다 뒤에 와도)
STALL_POLLS = 2  # 재생 중인데 속도 0(끝이 아님)이 이만큼 이어지면 멈춤으로 봄 — 한 번의 확인으로는 판단하지 않음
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
    """(AVFoundation, CoreMedia, Foundation) — 처음 부를 때 잠금 아래에서 불러옴. PyObjC가 없으면 ModuleNotFoundError 그대로.
    세 모듈은 mac_pyobjc.prefetch("mac_sound_player")로 — 네이티브 캡처의 읽기 스레드·LUT 스레드와 같은 잠금 아래 쓰는 이름을 미리 찾음(PyObjC의
    첫 이름 찾기는 스레드 안전하지 않아 같은 이름(AVMediaTypeVideo·CMTimeMake·NSURL …)을 두 스레드가 처음 동시에 찾으면 KeyError)."""
    global _FRAMEWORKS
    with _IMPORT_LOCK:
        if _FRAMEWORKS is None:
            import objc  # noqa: F401 — PyObjC 자체가 없을 때 그 이름으로 실패하게 먼저
            from yesoncheck import mac_pyobjc  # mac_native_source(cv2·네이티브 캡처)는 부르지 않음 — 네이티브가 꺼진 창에서도 돎

            modules = mac_pyobjc.prefetch("mac_sound_player")
            _FRAMEWORKS = (modules["AVFoundation"], modules["CoreMedia"], modules["Foundation"])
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
        self._center = foundation.NSNotificationCenter.defaultCenter()
        self._main_queue = foundation.NSOperationQueue.mainQueue()
        self._end_observers = []  # '끝에 닿음' 알림 구독 — 지금 항목과 바로 앞 항목 (_watch_end)
        self._command_at = None  # 마지막 앱 명령(play·setMedia·재생 중 setPosition)의 time.monotonic() — 우리가 부른 다시 재생은 넣지 않음
        self._volume = 100  # QMediaPlayer 기본값
        self._player = self._new_player()
        self._state = QMediaPlayer.StoppedState
        self._status = QMediaPlayer.NoMedia
        self._name = ""
        self._zero_rate_polls = 0  # 재생 중 속도 0(끝이 아님)을 본 연속 확인 수
        self._poll_broken = False  # 상태 확인이 예외로 한 번 실패함 — 알렸고 그 뒤로 확인하지 않음
        self._timer = QTimer(self)
        self._timer.setInterval(POLL_MS)
        self._timer.timeout.connect(self._poll)
        device = QAudioDeviceInfo.defaultOutputDevice().deviceName() or "(없음)"
        print(f"{LOG_PREFIX} 재생기: AVPlayer(소리만 — 레이어·영상 출력 없음, 영상 트랙 끔: 영상을 디코드하지 않음) · 기본 출력 장치 {device}",
              flush=True)

    def _new_player(self):
        """레이어(AVPlayerLayer)·영상 출력을 만들지 않는 맨 AVPlayer — 영상을 디코드하지 않음. 끝에서 멈춤, 지금 볼륨."""
        player = self._av.AVPlayer.alloc().init()
        player.setActionAtItemEnd_(self._av.AVPlayerActionAtItemEndPause)
        # 느린 볼륨(NAS)을 기다리는 동안 속도를 1로 둠 — 기본값은 실행 파일이 링크한 SDK에 따라 달라서 못 박음(멈춤 판정이 이것을 가정)
        player.setAutomaticallyWaitsToMinimizeStalling_(True)
        player.setVolume_(self._volume / 100)
        return player

    # ---------------------------------------------------------------- QMediaPlayer의 부분

    def setVolume(self, volume):
        self._volume = max(0, min(100, int(volume)))
        self._player.setVolume_(self._volume / 100)

    def volume(self):
        return self._volume

    def setMedia(self, content):
        """content: QMediaContent — 비었으면 항목을 놓음(소리 없음), 아니면 그 로컬 파일을 엶. 어느 쪽이든 정지 상태.
        실패한 AVPlayer(status Failed — 다시 쓸 수 없음)는 버리고 새로 만듦. 상태 확인의 고장 걸쇠는 파일마다 새로."""
        self._player.pause()
        self._state = QMediaPlayer.StoppedState
        self._poll_broken = False
        if self._player.status() == self._av.AVPlayerStatusFailed:
            self._player.replaceCurrentItemWithPlayerItem_(None)
            self._player = self._new_player()
            print(f"{LOG_PREFIX} 실패한 재생기를 버리고 새 AVPlayer를 만듦", flush=True)
        url = content.canonicalUrl()
        if url.isEmpty():
            self._player.replaceCurrentItemWithPlayerItem_(None)
            self._status, self._name = QMediaPlayer.NoMedia, ""
            self._timer.stop()
            return
        if not url.isLocalFile():
            raise ValueError(f"소리 재생기는 로컬 파일만 엽니다: {url.toString()}")
        self._name = url.fileName()
        self._command_at = time.monotonic()
        item = self._av.AVPlayerItem.playerItemWithURL_(self._url_for(url.toLocalFile()))
        self._player.replaceCurrentItemWithPlayerItem_(item)
        self._watch_end(item)
        self._status = QMediaPlayer.LoadingMedia
        print(f"{LOG_PREFIX} 상태: 여는 중 — {self._name}", flush=True)
        self._timer.start()

    def play(self):
        if self._player.currentItem() is None or self._status == QMediaPlayer.InvalidMedia:
            return  # QMediaPlayer처럼: 미디어가 없거나 열지 못했으면 정지 그대로
        if self._status == QMediaPlayer.EndOfMedia:  # 끝에서 (옮기지 않고) 다시 Play — QMediaPlayer처럼 처음부터
            self._seek(0)
        self._command_at = time.monotonic()
        self._player.play()
        self._state = QMediaPlayer.PlayingState
        self._zero_rate_polls = 0
        if not self._poll_broken:  # 상태 확인이 고장 난 파일에서는 다시 켜지 않음 (파일을 다시 열면 새로)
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
            if self._state == QMediaPlayer.PlayingState:  # 재생 중 옮기기(흐름 맞추기 등 — Play 없이)도 앱 명령
                self._command_at = time.monotonic()
            self._seek(max(0, int(position_ms)))

    def position(self):
        """지금 위치(ms) — 항목이 없거나 시각을 모르면 0."""
        if self._player.currentItem() is None:
            return 0
        seconds = self._cm.CMTimeGetSeconds(self._player.currentTime())
        return 0 if seconds != seconds else max(0, round(seconds * 1000))  # NaN이면 0

    def state(self):
        return self._state

    def release(self):
        """창을 닫을 때(player_base — Mac 재생기만): 멈추고 항목을 놓고 타이머를 멈춤 — AVPlayer·항목을 창이 GC될 때까지 쥐지 않게."""
        self.setMedia(QMediaContent())
        self._unwatch_end()

    def mediaStatus(self):
        """진단·시험용: NoMedia·LoadingMedia·LoadedMedia·EndOfMedia·InvalidMedia 중 하나 (QMediaPlayer의 값)."""
        return self._status

    # ---------------------------------------------------------------- 안쪽

    def _watch_end(self, item):
        """항목의 '끝에 닿음' 알림(AVPlayerItemDidPlayToEndTimeNotification)을 메인 큐(= Qt GUI 스레드의 실행 루프)에서 받음 — 지금 항목과
        바로 앞 항목(파일을 바꾼 직후 옛 항목의 늦은 알림)만, 그보다 오래된 구독은 뗌. 블록은 이 객체를 약하게만 가리킴 — 지워진 뒤에 온
        알림은 할 일이 없음."""
        ref = weakref.ref(self)

        def on_end(note):
            try:
                player = ref()
                if player is not None and not sip.isdeleted(player):
                    player._on_item_end(note.object())
            except BaseException:  # 메인 큐의 PyObjC 블록 밖으로 예외를 내보내지 않음
                error_window.report_from_handler(LOG_PREFIX, "소리 재생기가 끝 알림을 받다 실패했습니다")

        self._end_observers.append(self._center.addObserverForName_object_queue_usingBlock_(
            self._av.AVPlayerItemDidPlayToEndTimeNotification, item, self._main_queue, on_end))
        while len(self._end_observers) > 2:
            self._center.removeObserver_(self._end_observers.pop(0))

    def _unwatch_end(self):
        while self._end_observers:
            self._center.removeObserver_(self._end_observers.pop())

    def _on_item_end(self, item):
        """끝 알림 — AVPlayer는 항목이 끝에 닿은 뒤 '끝에서 멈춤'(속도 0)과 이 알림을 ~30ms 늦게 적용함. 그 사이에 앱이 다시 시작(0으로 옮기고
        Play — 반복 재생)하거나 다음 파일을 열어 Play(선택 재생)했으면 그 멈춤이 '뒤에' 와서 위치 0·속도 0으로 남음(소리 없이 한 바퀴 —
        이 Mac에서 재현). 재생 중인데 속도가 0이면 바로 _settle_end, 아직 1이고 앱 명령 창 안이면 RECHECK_MS 뒤에 한 번 더(늦은 멈춤이 알림보다
        뒤에 와도 — 차례에 기대지 않음). 예외는 내보내지 않음."""
        try:
            if self._state != QMediaPlayer.PlayingState or self._player.currentItem() is None:
                return
            if self._player.rate() == 0:
                self._settle_end(item)
            elif self._recent_command():
                ref = weakref.ref(self)
                QTimer.singleShot(RECHECK_MS, lambda: _recheck_end(ref, item))
        except BaseException:
            error_window.report_from_handler(LOG_PREFIX, f"소리 재생기가 끝 알림을 처리하다 실패했습니다: {self._name}")

    def _recent_command(self):
        return self._command_at is not None and time.monotonic() - self._command_at <= COMMAND_WINDOW_S

    def _late_note(self, item):
        """이 끝 알림이 앱 명령 직후의 늦은 것인가: 앱 명령(play·setMedia·재생 중 setPosition)에서 COMMAND_WINDOW_S 안이고, 지금 항목의 알림이면
        위치가 끝에서 min(LATE_PAUSE_MIN_LEFT_S, 길이/2)보다 앞(끝 가까이면 진짜 끝이 길이보다 조금 앞에서 왔을 수 있음 — 짧은 항목은 길이의
        절반까지만: 아니면 반복 재생의 위치 0도 '끝 가까이'가 됨; 다시 재생은 절반보다 앞에서만이라 이어서 닿는 끝은 늘 이 안 — 이어지지 않음).
        바로 앞 항목의 알림(파일을 바꾼 직후)은 위치를 보지 않음."""
        if not self._recent_command():
            return False
        current_item = self._player.currentItem()
        if item != current_item:
            return True
        duration = self._cm.CMTimeGetSeconds(current_item.duration())
        current = self._cm.CMTimeGetSeconds(self._player.currentTime())
        return duration == duration and current == current and current < duration - min(LATE_PAUSE_MIN_LEFT_S, duration / 2)

    def _settle_end(self, item):
        """재생 중·속도 0일 때 끝 알림의 뜻을 정함: 지금 항목이고 위치가 끝이면 진짜 끝(_check_end), 늦은 알림(_late_note)이면 늦게 온 끝 멈춤으로
        보고 다시 재생 + 기록 한 줄 — 이 다시 재생은 명령 시각을 바꾸지 않아 이어지지 않음. 그 밖은 아무것도 안 함(멈춤 확인에 맡김 — 진짜 끝이
        길이보다 앞에서 온 파일이면 멈춤 줄 한 번, 되풀이 없음)."""
        current_item = self._player.currentItem()
        if self._state != QMediaPlayer.PlayingState or current_item is None or self._player.rate() != 0:
            return
        if item == current_item:
            duration = self._cm.CMTimeGetSeconds(current_item.duration())
            current = self._cm.CMTimeGetSeconds(self._player.currentTime())
            if not (duration == duration and current == current and current < duration - END_SLACK_S):
                self._check_end()
                return
        if not self._late_note(item):
            return
        print(f"{LOG_PREFIX} 끝 멈춤이 다시 시작 뒤에 와서 다시 재생함 (위치 {self.position()}ms) — {self._name}", flush=True)
        self._zero_rate_polls = 0
        self._player.play()

    def _seek(self, position_ms):
        if self._status == QMediaPlayer.EndOfMedia:  # 끝에서 옮기면 다시 열린 상태 — 다음 Play는 그 자리에서
            self._status = QMediaPlayer.LoadedMedia
        zero = self._cm.kCMTimeZero
        self._player.seekToTime_toleranceBefore_toleranceAfter_(self._cm.CMTimeMake(position_ms, 1000), zero, zero)

    def _poll(self):
        """타이머 슬롯 — 본문의 예외는 밖으로 내보내지 않음(PyQt5 슬롯에서 빠져나간 예외는 소스 실행을 끝냄): 한 번만 트레이스백 + 오류 창
        (error_window.report_from_handler)으로 알리고 그 파일에서는 더 확인하지 않음(같은 실패를 100ms마다 되풀이하지 않게 — setMedia가 걸쇠를 풂)."""
        if self._poll_broken:
            self._timer.stop()
            return
        try:
            self._poll_once()
        except BaseException:
            self._poll_broken = True
            self._timer.stop()
            error_window.report_from_handler(
                LOG_PREFIX,
                f"소리 재생기의 상태를 확인하다 실패했습니다: {self._name}\n이 파일에서는 열림·소리 트랙 기록, 열지 못함, 끝, 재생 멈춤을 더 알아채지 "
                f"못합니다 — 파일을 다시 열면 다시 확인합니다. 계속되면 환경 변수 {SOUND_MODE_ENV}=qt 로 켜면 예전 소리 재생기를 씁니다.")

    def _poll_once(self):
        """여는 동안: 열림(영상 트랙 끄기·소리 트랙 기록)·실패. 재생 중: 실패·끝·멈춤. 둘 다 아니면 타이머를 멈춤."""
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
        self._check_stall(item)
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

    def _check_stall(self, item):
        """재생 중(열린 항목)인데 재생기가 실패했거나 끝이 아닌 자리에서 속도가 0으로 STALL_POLLS번 이어지면 — 조용히 '재생 중'으로 남지
        않게 stderr에 한 줄(재생기 상태·속도·위치·항목 오류·오류 기록·재생기 오류) 뒤 정지. 끝(_check_end가 먼저 정지로 바꿈)·여는 중의
        Play·위치 옮기기는 속도가 0이 아님."""
        if self._state != QMediaPlayer.PlayingState or self._status != QMediaPlayer.LoadedMedia:
            self._zero_rate_polls = 0
            return
        failed = self._player.status() == self._av.AVPlayerStatusFailed
        rate = self._player.rate()
        self._zero_rate_polls = self._zero_rate_polls + 1 if rate == 0 else 0
        if not failed and self._zero_rate_polls < STALL_POLLS:
            return
        self._player.pause()
        self._state, self._zero_rate_polls = QMediaPlayer.StoppedState, 0
        duration = self._cm.CMTimeGetSeconds(item.duration())
        events = item.errorLog().events() if item.errorLog() is not None else []
        log = "; ".join(f"{event.errorDomain()} {event.errorStatusCode()} {event.errorComment()}" for event in events) or "없음"
        print(f"{LOG_PREFIX} 재생이 멈춤: 재생기 상태 {self._player.status()} · 재생 속도 {rate:g} · 위치 {self.position()}/"
              f"{'?' if duration != duration else round(duration * 1000)}ms · "
              f"항목 오류 {'없음' if item.error() is None else _error_text(item.error())} · 항목 오류 기록 {log} · "
              f"재생기 오류 {'없음' if self._player.error() is None else _error_text(self._player.error())}"
              f"{' · 파일을 다시 열면 새 재생기를 만듦' if failed else ''} — {self._name}",
              file=sys.stderr, flush=True)


def _recheck_end(ref, item):
    """(Qt 타이머) 끝 알림 RECHECK_MS 뒤 — 재생기가 그사이 지워졌으면 할 일이 없음. 예외는 내보내지 않음."""
    try:
        player = ref()
        if player is not None and not sip.isdeleted(player):
            player._settle_end(item)
    except BaseException:
        error_window.report_from_handler(LOG_PREFIX, "소리 재생기가 끝 알림을 다시 보다 실패했습니다")
