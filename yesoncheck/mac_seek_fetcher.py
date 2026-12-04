"""(Mac) 빠른 탐색 부품: 순차가 아닌 이동의 프레임 n을 AVPlayer + AVPlayerItemVideoOutput에서 꺼냄 — SeekFetcher(규칙·한도·닫기)와
진짜 백엔드 AVPlayerBackend(PyObjC). 캡처에 끼우는 일(언제 부품에서 꺼낼지·실패·닫기)은 mac_native_source.NativeVTCapture.start_fast_seek와
mac_fast_seek.

왜: 리더(AVAssetReader)는 먼 이동·뒤로 이동마다 리더를 다시 띄워(재시작 — ProRes 4K 수십 ms, H.264는 키프레임부터 디코드) 드래그가
QuickTime보다 뜸했음. QuickTime과 같은 엔진(AVPlayer — 디코더를 열어 둔 채 정확한 시각으로 seek)을 쓰면 ProRes 드래그(뒤로·왕복)가
QuickTime 수준(초당 52~57번 갱신)이 됨 — 스파이크(설계 §4·§6.2 — 내부 records/2026-12-04-fast-seek-spike/findings.md)에서 잼. 만들기가
GUI를 붙잡는 시간 중앙 1.6~1.8ms, ReadyToPlay까지 중앙 7.5~11ms(프로세스의 첫 번째는 최대 130ms).

기다리는 법 — 폴링: fetch(n)은 seekToTime(toleranceBefore·After 0, 완료 콜백 없음) 뒤 FETCH_POLL_S(0.5ms) 간격으로 출력에 새 버퍼가
있는지 봄(앱 안 4K p95 8~11ms). 메인 런 루프를 돌리지 않고 PyObjC 블록·delegate를 쓰지 않음: 완료 콜백(블록)은 메인 큐로 오므로 GUI
스레드에서 그것을 기다리면 런 루프를 돌려야 하고(그사이 Qt 이벤트가 끼어듦 — 재진입), 콜백 본문의 예외는 PyObjC가 삼키거나 프로세스를
끝냄(설계 §6.2). 준비(AVPlayerItem.status가 ReadyToPlay)에는 메인 런 루프가 한 번은 돌아야 함 — 앱에서는 Qt 루프가 줌, state()는
기다리지 않고 지금 상태만 봄(READY_TIMEOUT_S가 지나면 그 자리에서 failed).

함정 둘: ① 출력은 앞 이동의 버퍼를 줄 수 있음 — itemTimeForDisplay(표시 시각)를 번호로 바꿔 n이 아니면 StaleFrame(부품은 기다리지 않고
실패). 표시 시각 확인만으로는 '번호의 바탕이 틀린' 경우를 못 잡음(바탕이 틀리면 표시 시각도 같은 바탕으로 맞아 보임 — 스파이크에서 늦게
시작하는 트랙이 12장 틀린 채 통과) — 그래서 바탕은 리더와 같은 _Movie(time_of·index_of)이고 시험은 그린 번호로 봄. ② 같은 시각으로 다시
seek하면 새 버퍼가 오지 않아 한도까지 기다림 — 같은 n은 쥔 프레임 그대로(백엔드 호출 0).

메모리: 출력은 표면을 돌려 씀(300번 이동에 서로 다른 표면 2개, 500번에 2~3개) — 부품이 쥐는 것은 마지막 한 장(손잡이)뿐이고 닫으면
IOSurface 수가 열기 전 이하로 돌아감. 소유 규칙(S5): copyPixelBufferForItemTime:itemTimeForDisplay:는 Copy 규칙(+1)인데 PyObjC 12.2.2의
메타데이터에 already_cfretained가 이미 있음 — 리더의 copyNextSampleBuffer와 달리 registerMetaDataForSelector를 더하지 않음(더해도 같은 값).
프레임은 리더와 같은 손잡이(mac_native_source._wrap_pixel_buffer — IOSurface 전체·32BGRA·읽기 잠금·색 칸 movie.color).

스레드: fetch·close는 _lock — 다른 스레드의 close는 도는 fetch가 끝나기를 기다린 뒤 백엔드를 닫음. 부품은 스레드를 만들지 않음.
PyObjC는 AVPlayerBackend를 만들 때 mac_pyobjc.prefetch("mac_seek_fetcher")로만(잠금 아래 이름 미리 찾기) — 이 모듈은 PyObjC 없이(Windows)도
import됨.
"""
import sys
import threading
import time
import traceback

FETCH_POLL_S = 0.0005  # 출력에 새 버퍼가 있는지 보는 간격 (스파이크: 앱 안 4K p95 8~11ms)
FETCH_TIMEOUT_S = 2.0  # 한 번 꺼내기의 한도 (기본 — 만들 때 fetch_timeout으로 바꿈: 캡처가 정책별 값 mac_fast_seek.FETCH_TIMEOUT_S를 넘김)
READY_TIMEOUT_S = 5.0  # 만든 때부터 ReadyToPlay까지의 한도


class SeekFetchError(RuntimeError):
    """부품이 프레임을 주지 못함. reason: 사람이 읽을 원인(기록·창에 그대로 — 백엔드 예외면 트레이스백 전문, 원인 사슬은 __cause__)."""

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


class StaleFrame:
    """백엔드 take(n)의 값 — 출력이 n이 아니라 shown번의 그림을 보임 (함정 ①)."""

    def __init__(self, shown):
        self.shown = shown

    def __repr__(self):
        return f"StaleFrame({self.shown})"


class SeekFetcher:
    """파일 하나의 빠른 탐색 부품 (모듈 설명). backend: 백엔드 계약(status·error_text·on_ready·seek·take·close — AVPlayerBackend).
    fetch_timeout: 한 번 꺼내기의 한도(초 — 없으면 부를 때의 모듈 값 FETCH_TIMEOUT_S). clock·sleep: 시험용 (기본 time.perf_counter·time.sleep). 시험·기록용 속성: last_index(쥔 프레임의 번호)·ready_ms(만든 때부터
    ready까지)·fetch_count(백엔드에서 꺼낸 수)·reason(failed의 사유)."""

    def __init__(self, backend, *, fetch_timeout=None, clock=time.perf_counter, sleep=time.sleep):
        self._backend = backend
        self._fetch_timeout = fetch_timeout
        self._clock = clock
        self._sleep = sleep
        self._lock = threading.Lock()
        self._made_at = clock()
        self._state = "pending"
        self._held = None  # 마지막으로 꺼낸 프레임 (last_index번)
        self.reason = None
        self.last_index = None
        self.ready_ms = None
        self.fetch_count = 0

    def state(self):
        """"pending" | "ready" | "failed" | "closed" — 기다리지 않음. pending이면 백엔드에 물음: ready면 처음 한 번 on_ready(소리 트랙 끔)와
        ready_ms, failed면 사유에 item.error() 전문, READY_TIMEOUT_S가 지났으면 failed. 백엔드 예외도 failed(사유에 트레이스백)."""
        if self._state != "pending":
            return self._state
        with self._lock:
            if self._state == "pending":
                self._poll_ready()
            return self._state

    def fetch(self, n):
        """n번 프레임(NativeFrameArray). ready가 아니거나 닫혔거나 꺼내지 못하면 SeekFetchError (쥔 프레임·last_index는 그대로)."""
        with self._lock:
            if self._state == "closed":
                raise SeekFetchError("닫힌 부품")
            if self._state != "ready":
                raise SeekFetchError(f"부품이 준비되지 않았습니다 (상태 {self._state})")
            if n == self.last_index:  # 함정 ② — 같은 시각으로 다시 seek하지 않음
                return self._held
            try:
                frame = self._take(n)
            except SeekFetchError:
                raise
            except Exception as exc:
                raise SeekFetchError(f"{n}번 프레임을 꺼내다 예외가 났습니다:\n{traceback.format_exc().rstrip()}") from exc
            self._held = frame
            self.last_index = n
            self.fetch_count += 1
            return frame

    def close(self):
        """닫기 (여러 번 불러도 됨, 다른 스레드에서도): 도는 fetch가 끝나기를 기다린 뒤 백엔드를 닫고 쥔 프레임을 놓음. 백엔드 close의
        예외는 그대로 올림(부품은 이미 닫힌 것으로 침)."""
        with self._lock:
            if self._state == "closed":
                return
            self._state = "closed"
            self._held = None
            self.last_index = None
            self._backend.close()

    # ------------------------------------------------------------ 안

    def _poll_ready(self):
        """(_lock 안, pending) 백엔드 상태를 보고 ready·failed로 넘기거나 그대로 둠."""
        try:
            status = self._backend.status()
            if status == "ready":
                self._backend.on_ready()
                self.ready_ms = (self._clock() - self._made_at) * 1000
                self._state = "ready"
            elif status == "failed":
                self._fail(f"AVPlayer 항목이 실패했습니다: {self._backend.error_text()}")
            elif self._clock() - self._made_at > READY_TIMEOUT_S:
                self._fail(f"AVPlayer 항목이 {READY_TIMEOUT_S:g}초 안에 준비되지 않았습니다 (상태 {status})")
        except Exception:
            self._fail(f"AVPlayer 항목의 상태를 보다 예외가 났습니다:\n{traceback.format_exc().rstrip()}")

    def _fail(self, reason):
        self._state = "failed"
        self.reason = reason

    def _take(self, n):
        """(_lock 안) seek(n) 뒤 FETCH_POLL_S 간격으로 take(n) — 프레임이면 그것, StaleFrame이면 바로 실패, 한도를 넘으면 실패."""
        self._backend.seek(n)
        timeout = FETCH_TIMEOUT_S if self._fetch_timeout is None else self._fetch_timeout
        deadline = self._clock() + timeout
        while True:
            got = self._backend.take(n)
            if isinstance(got, StaleFrame):
                raise SeekFetchError(f"표시 시각이 {n}번이 아니라 {got.shown}번입니다")
            if got is not None:
                return got
            if self._clock() > deadline:
                raise SeekFetchError(f"{n}번 프레임이 {timeout:g}초 안에 오지 않았습니다")
            self._sleep(FETCH_POLL_S)


class AVPlayerBackend:
    """진짜 백엔드 (Mac): 캡처의 애셋(movie.asset — 번호·트랙 시작이 리더와 같은 출처)으로 AVPlayerItem + 영상 출력(32BGRA·IOSurface —
    리더와 같은 사전) + AVPlayer(음소거·멈춤 최소화 기다림 끔·끝에서 멈춤, 레이어 없음). fw: mac_native_source.frameworks()의 묶음(objc의
    autorelease_pool), movie: 캡처의 _Movie(time_of·index_of), wrap_pixel_buffer(buffer, n): 손잡이 씌우기(mac_native_source._wrap_pixel_buffer에
    fw·movie를 묶은 것). PyObjC 호출은 autorelease_pool 안. 만든 스레드(앱은 GUI)에서 쓸 것."""

    def __init__(self, fw, movie, wrap_pixel_buffer):
        from yesoncheck import mac_pyobjc

        modules = mac_pyobjc.prefetch("mac_seek_fetcher")
        self._av, self._cm = modules["AVFoundation"], modules["CoreMedia"]
        Q = modules["Quartz"]  # noqa: N806
        self._fw = fw
        self._movie = movie
        self._wrap = wrap_pixel_buffer
        self._time = None  # (n, CMTime) — 마지막 seek
        self._player = self._item = self._output = None
        try:
            with fw.objc.autorelease_pool():
                self._item = self._av.AVPlayerItem.playerItemWithAsset_(movie.asset)
                attributes = mac_pyobjc.cf_values(modules["Foundation"], {  # 순수 CF 값 — 출력이 쥐고 자기 스레드에서 읽음 (mac_pyobjc.cf_values)
                    Q.kCVPixelBufferPixelFormatTypeKey: Q.kCVPixelFormatType_32BGRA, Q.kCVPixelBufferIOSurfacePropertiesKey: {}})
                self._output = self._av.AVPlayerItemVideoOutput.alloc().initWithPixelBufferAttributes_(attributes)
                self._item.addOutput_(self._output)
                self._player = self._av.AVPlayer.playerWithPlayerItem_(self._item)
                self._player.setMuted_(True)
                self._player.setAutomaticallyWaitsToMinimizeStalling_(False)
                self._player.setActionAtItemEnd_(self._av.AVPlayerActionAtItemEndPause)
        except BaseException:  # 만든 것까지 정리하고 원래 예외 그대로 (정리 실패는 기록 — 원래 예외를 가리지 않음)
            try:
                self.close()
            except Exception:
                print(f"[탐색] 만들다 실패한 AVPlayer를 정리하지 못했습니다:\n{traceback.format_exc().rstrip()}", file=sys.stderr, flush=True)
            raise

    def status(self):
        status = self._item.status()
        if status == self._av.AVPlayerItemStatusReadyToPlay:
            return "ready"
        if status == self._av.AVPlayerItemStatusFailed:
            return "failed"
        return "unknown"

    def error_text(self):
        return f"{self._item.error()}"

    def on_ready(self):
        """항목의 소리 트랙을 끔 (음소거에 더해 — 소리를 디코드하지 않게)."""
        with self._fw.objc.autorelease_pool():
            for track in self._item.tracks():
                if track.assetTrack().mediaType() == self._av.AVMediaTypeAudio:
                    track.setEnabled_(False)

    def seek(self, n):
        """n번 시각으로 정확히(앞뒤 허용 0) — 완료 콜백 없음 (모듈 설명). seek 앞에 플레이어가 서 있던 번호를 적어 둠(take의 '이동 전 버퍼')."""
        target = self._movie.time_of(n)
        with self._fw.objc.autorelease_pool():
            before = self._movie.index_of(self._player.currentTime())
            self._time = (n, target, before)
            self._player.seekToTime_toleranceBefore_toleranceAfter_(target, self._cm.kCMTimeZero, self._cm.kCMTimeZero)

    def take(self, n):
        """출력에 새 버퍼가 있으면 꺼내 표시 시각을 번호로 바꿔 n이면 손잡이를 씌운 프레임, 없으면 None. 이동 전 자리(seek 앞의 플레이어
        번호)의 버퍼는 버리고 None — 준비 뒤 첫 이동에서 출력이 준비 때의 첫 그림을 먼저 줌(H.264는 ReadyToPlay 뒤 최대 수십 ms 늦게 와 준비 때
        비워 둘 수 없음 — 이 Mac 실측); 그 밖의 번호면 StaleFrame(부품이 바로 실패)."""
        seen, target, before = self._time
        if seen != n:
            raise RuntimeError(f"{n}번을 꺼내려는데 마지막 seek은 {seen}번입니다 (부른 쪽 버그)")
        with self._fw.objc.autorelease_pool():
            if not self._output.hasNewPixelBufferForItemTime_(target):
                return None
            buffer, shown = self._output.copyPixelBufferForItemTime_itemTimeForDisplay_(target, None)
            if buffer is None:
                return None
            index = self._movie.index_of(shown)
            if index == n:
                return self._wrap(buffer, n)
            if index == before:
                return None
            return StaleFrame(index)

    def close(self):
        """멈춤 → 출력 떼기 → 항목 비우기 → 참조 놓기 (도중 예외여도 참조는 놓고 예외는 그대로 올림). 만들다 실패한 반쪽(없는 것은
        건너뜀)에도 씀."""
        try:
            with self._fw.objc.autorelease_pool():
                if self._player is not None:
                    self._player.pause()
                if self._item is not None and self._output is not None:
                    self._item.removeOutput_(self._output)
                if self._player is not None:
                    self._player.replaceCurrentItemWithPlayerItem_(None)
        finally:
            self._player = self._item = self._output = None
