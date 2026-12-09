"""(Mac) 4K H.264 메모리 캐시의 채움기 — 사용자가 쉬는 동안에만, 보관 창의 빈 곳을 지금 위치에서 가까운 뒤쪽부터 자기 리더로 풀어
보관(native_frame_store.NativeFrameStore)에 넣는다. 캡처마다 하나, 데몬 스레드 하나(native-vt-fill-<이름>).
Qt·PyObjC·mac_native_source 없음 — 세 플랫폼에서 import·시험(세션·시계는 부른 쪽이 넘김).

왜 따로 연 애셋·리더인가(스펙 §3·§5.4): 재생 캡처의 애셋·리더를 함께 쓰면 '같은 애셋의 리더 둘이 겹치지 않게'(한 캡처 안의 재시작
규칙)를 지키려고 재생과 채움이 서로를 기다려야 한다. 같은 파일을 둘째 캡처로 여는 것은 제품이 이미 하는 일이고, §3의 실험에서 같은 파일을
캡처 둘이 동시에 디코드해도 재생 쪽 read가 밀리지 않았다(재생 쪽 read 95% 0.3ms, 채움은 4K 초당 약 45장). 그래서 부른 쪽
(mac_native_source._fill_session_factory)이 처음 열 때 자기 애셋(_Movie)을 만들고 리더 세션(_ReaderSession)을 그 위에 띄운다.

왜 캡처의 _seek_mutex를 잡지 않나: 채움 리더는 재생 리더와 다른 애셋이라 겹쳐도 되고, 창 가운데에서 시작한 첫 장이 키프레임부터 풀리느라
오래 걸려도 그것은 이 스레드 안의 일이어야 한다 — GUI의 read가 채움기를 기다리는 일이 없게. 보관에 넣는 순간만 보관의 잠금(짧음).
캡처를 쥐지 않는다(약한 참조도 없음): 보관·세션 공장·시계만 받는다 — release 없이 버려진 캡처의 GC(채움기 stop + 보관 close가 든
weakref.finalize)가 늘 돌게.

쉬는 때: 시계(clock — 부른 쪽은 mac_native_source.NATIVE_READS, 이 프로세스의 모든 네이티브 캡처의 read와 빠른 탐색 부품의 꺼내기)가
IDLE_FILL_DELAY_S 동안 read 없음. ffmpeg 방식 채움기와 같은 뜻(프로세스 전체 기준 — A/B에서 A만 재생해도 B는 채우지 않음). 쉬는 때가
아니면 FILL_POLL_S마다 다시 볼 뿐 세션을 열지 않는다(↑↓로 0.3초 안에 넘기는 파일은 채움 리더를 열지도 않음). 꺼내는 도중 read가 오면
꺼내던 한 장을 마치고 꺼내기만 멈춘다 — 세션은 열어 둔다. 리더가 안에서 앞서 푸는 몇 장(NATIVE_READAHEAD 4장)까지는 막지 않는다:
§3의 실험에서 쉬지 않고 도는 채움기도 재생 쪽을 밀지 않았다.

차례(본문 — 스레드): ⓪ 넘겨받은 보관(같은 파일을 다시 연 캡처 — native_store_handover, 2026-12-09)이면 옛 채움기 스레드가 끝나기를
FILL_TIMEOUT_S까지 기다림(after — 채움기 둘이 한 보관에 함께 넣지 않게; 넘으면 실패 규칙) — 보관이 이미 쥔 번호는 ③이 빈 곳으로 보지 않으므로
모자란 장만 채움 ① 쉬는 때까지 기다림(멈춤·보관 닫힘이면 끝, 안전장치로 멈춘 보관(guard_stopped)이면 세션을 닫고 rearm()까지 기다림)
② store.rewindow_if_needed() ③ h264_cache_rules.fill_chunks(위치, 창, store.has, FILL_CHUNK)의 첫 덩어리 — 위치는 창 안으로 자른 값
(그사이 GUI가 위치를 옮겨 창 밖이어도 창 범위를 벗어난 덩어리를 만들지 않게); 없으면 세션을 닫고 '채움 끝' 한 줄 뒤 store.wake를
HOLD_CHECK_S까지 기다림. 기록 줄은 한 번의 채움에 한 줄씩: 채움 = 세션을 처음 연 때(`채움 시작: 창 a–b번, n번부터`)부터 빈 곳이 없어질
때(`채움 끝: <장>장 <GB> (<초>초)`)까지 — 같은 창을 다시 채워도(안전장치가 놓은 뒤 rearm·재생으로 창이 돌아옴) 다시 찍고, 채운 것이 없으면
(이미 다 차 있음) 찍지 않음; 창이 바뀌거나 안전장치로 멈추면 그 채움은 끝 줄 없이 끝나고 다음은 새 채움 ④ 세션이 다음에 줄 번호가
덩어리 시작이 아니면 옛 세션을 멈추고 닫히기를
FILL_TIMEOUT_S까지 기다린 뒤(같은 애셋의 리더 둘이 겹치지 않게 — 넘으면 실패) 덩어리 시작에서 새 세션; 이어진 덩어리는 세션을 다시 열지
않고 이어 풂 ⑤ 덩어리 끝까지 한 장씩: 꺼내기 전마다 쉬는 때인지 봄(아니면 ①로), take(FILL_TIMEOUT_S) → 번호가 기대와 다르면 넣지 않고
보관을 비우고 실패, 끝·실패·시간 한도도 실패, 이미 있는 번호(재생 리더가 넣은 것)는 건너뜀, 넣기가 거절되면(창이 바뀜·꽉 참·안전장치로
멈춤) 그 덩어리를 그만두고 ②로. wake 계약(native_frame_store): 기다리던 이 스레드가 깨어난 직후 wake.clear() — 보관은 set만.

남은 메모리 안전장치(스펙 — 쥔 프레임은 IOSurface라 wired 메모리, macOS가 스스로 되찾지 못함; 여유 = 부를 때 읽은
frame_cache_budget.FULL_CACHE_HEADROOM_BYTES):
- 채우는 동안: 채움 세션을 열기 전마다 한 번, 그 뒤 넣은 장(fill_count)이 MEMORY_CHECK_EVERY의 배수가 될 때마다 available()을 봄 —
  여유보다 적으면 store.stop_by_guard() + 상태 guarded + 기록 한 줄(stdout) `[H.264 메모리] 남은 메모리 <GB> < 여유 <GB> — 채우기를
  멈춤(쥔 <장수>장 <GB>): <이름>`; 세션은 ①이 닫음. 저절로는 다시 채우지 않음(몫이 늘어도·메모리가 돌아와도) — store.rearm()만(메뉴).
- 쥐고 있는 동안(상태와 상관없이 — 다 채움·안전장치로 멈춤·재생 중이라 기다림·채움이 실패로 끝난 뒤): 보관이 비어 있지 않으면
  available()을 봄 — 시각으로 HOLD_CHECK_S마다, 그리고 보관이 마지막 확인 뒤의 가장 낮은 장수보다 MEMORY_CHECK_EVERY장 이상 늘었으면
  곧바로(재생 리더가 넣는 프레임 — 4K 24fps면 3초에 72장 2.4GB라 시각만으로는 여유를 넘길 수 있음; 끝 검토 I-2). 기다림 고리가
  FILL_POLL_S마다 돌아도 그 밖의 바퀴는 장수만 읽고 psutil을 부르지 않음. 빈 보관을 본 때는 '확인한 때'로 적지 않음(첫 프레임이 들어오면
  곧바로 봄). 모자라면 store.stop_by_guard()(놓은 자리를 다시 채우지 않게) + store.release_farthest(frames_to_free(...)) + 상태 guarded +
  놓을 때마다 기록 한 줄 `[H.264 메모리] 남은 메모리 <GB> < 여유 — 먼 프레임 <k>장(<GB>)을 놓음: <이름>`(0장이면 기록 없음). 감시는 이
  채움 스레드가 함(새 스레드 없음 — 보관이 닫히면 함께 끝남).
- available()이 예외면 '모자람'으로: stderr에 `[H.264 메모리] 남은 메모리를 읽지 못해 채우기를 멈추고 쥔 프레임을 놓음 — <이름>` +
  트레이스백, store.stop_by_guard() + store.clear() + 상태 guarded(남은 메모리를 모르는 채 wired 메모리를 쥐지 않음 — 조용히 삼키지도
  않음). 스레드는 살아 있고 예외를 밖으로 내지 않음. 창·배지 같은 알림은 없음(기록만).

연 뒤 파일이 바뀌면(끝 검토 I-6 — 같은 이름으로 다시 렌더링): 보관이 다 차면 읽기가 파일을 건드리지 않아 옛 그림을 알림 없이 계속 내주게
되므로, 쥐고 있는 동안(위와 같은 바퀴 + 채우는 동안에도) 보관이 비어 있지 않으면 시각으로 HOLD_CHECK_S마다 changed()(캡처가 넘김 — 연 때의
모습과 견줌, 채움 스레드에서 stat)를 봄 — 바뀌었으면 store.stop_by_guard() + store.clear() + 상태 guarded + 기록 한 줄(stdout)
`[H.264 메모리] 파일이 바뀌어 보관을 비움(<바뀐 것>) — <이름>`; 그 뒤 읽기는 리더 길로 가서 예전의 '다시 쓰였습니다' 알림 길을 탐(새 창
없음). 확인하지 못함(changed()가 예외 — 저장소 끊김)은 '바뀜'이 아님: 보관은 그대로, stderr에 한 번만 `[H.264 메모리] 파일이 바뀌었는지
확인하지 못했습니다(보관은 그대로) — <이름>` + 트레이스백. 세션 공장도 세션을 띄우기 전마다 같은 것을 보고 바뀌었으면 FillFailure로
거절(mac_native_source._FillSessions — 아래 실패 규칙, 사유 한 줄).

실패 규칙(스펙 §5.4 — 최적화일 뿐): 기록(stderr)에 한 번 `[H.264 메모리] 채우기를 멈췄습니다 — <이름>: 원인 <사유>` + 트레이스백(있으면 —
FillFailure는 사유만), 세션 멈춤, state "failed", 다시 채우지 않음. 이미 넣은 장은 그대로 쓰고(번호 어긋남이면 믿을 수 없어 비움), 재생·
탐색은 지금 방식으로 계속. 오류 창 없음. 본문 전체를 막아 어떤 예외도 스레드 밖으로 내지 않는다(기록마저 실패하면 원래 stderr — 알림
사슬의 끝). 실패해도 스레드는 끝나지 않는다(끝 검토 I-1): 보관은 열린 채 쥔 프레임을 내주고 재생 리더의 put도 받으므로, 보관이 닫히거나
stop()일 때까지 감시 고리(_watch_after_failure — 남은 메모리·파일; 바퀴 사이는 보관이 put을 받는 동안 읽는 중이면 FILL_POLL_S·쉬는
때면 IDLE_FILL_DELAY_S, 안전장치로 멈춘 보관이면 HOLD_CHECK_S — 재생 리더가 넣어 24장 늘어난 것을 실패 뒤에도 제때 보게)만 이어 감. 그 감시가 예상 못 한
예외를 만나면 stderr에 `[H.264 메모리] 실패한 채움기의 감시에서 예상 못 한 오류가 나 쥔 프레임을 놓음 — <이름>` + 트레이스백,
store.stop_by_guard() + store.clear()(확인하지 못한 채 쥐지 않음), 고리는 이어 감. 채움 스레드를 띄우지 못하면(start — 감시할 스레드가
없음) 실패 기록 + store.stop_by_guard() + store.clear().
멈춘 뒤(stop·보관 닫힘)의 끊김은 실패가 아니다(상태 stopped, 기록 없음) — 단 트레이스백이 있는 예상 못 한 예외는 멈춘 뒤라도
`[H.264 메모리] 멈춘 채움기에서 예상 못 한 오류가 났습니다 (stop 뒤라 상태는 그대로) — <이름>` + 트레이스백으로 기록한다(조용히 삼키지
않음 — hover_strip_builder의 _log_after_stop 선례).

상수는 부를 때마다 모듈 값으로 읽는다(시험이 바꿔 끼움). 스레드 이름·시간 한도는 이 모듈의 상수(mac_native_source를 불러오지 않음 —
FILL_TIMEOUT_S는 mac_native_source.NATIVE_READ_TIMEOUT_S와 같은 값), 세션 결과 꼬리표는 부른 쪽이 tags로 넘긴다.
"""

import sys
import threading
import time
import traceback
from typing import NamedTuple

from yesoncheck import frame_cache_budget, h264_cache_rules, mac_h264_cache

IDLE_FILL_DELAY_S = 0.3  # 이 프로세스의 네이티브 read가 이만큼 없어야 꺼냄 (ffmpeg 방식 채움기와 같은 값)
FILL_POLL_S = 0.05  # 쉬는 때가 아닐 때 다시 보는 간격
HOLD_CHECK_S = 3.0  # 쥐고 있는 동안 남은 메모리를 보는 간격 — 다 채운 뒤·안전장치로 멈춘 동안 보관의 wake를 기다리는 한도이기도 함
MEMORY_CHECK_EVERY = 24  # 채우는 동안 남은 메모리를 보는 간격(넣은 장수)
FILL_THREAD_NAME = "native-vt-fill"  # 채움 스레드 이름의 머리 (뒤에 파일 이름)
FILL_TIMEOUT_S = 30.0  # take·옛 세션 닫힘의 한도 — mac_native_source.NATIVE_READ_TIMEOUT_S와 같은 값 (넘으면 멈춘 저장소로 보고 실패)
LOG_PREFIX = mac_h264_cache.LOG_PREFIX
STATES = ("waiting", "filling", "full", "guarded", "failed", "stopped")


class SessionTags(NamedTuple):
    """세션 take의 결과 꼬리표 — 부른 쪽(mac_native_source의 _FRAME·_END·_FAILED·_TIMEOUT·_STOPPED)이 넘김."""
    frame: object
    end: object
    failed: object
    timeout: object
    stopped: object


class FillFailure(Exception):
    """채움 실패 — 사유 글만(예상된 실패: 트레이스백 없이 기록). 본문이 올리고, 세션 공장(open_session)도 올릴 수 있음 — 열기를 거절할
    사유가 있을 때(연 뒤 파일이 바뀜 등 — mac_native_source._FillSessions). 그 밖의 예외는 '예상 못 한 오류'로 트레이스백째."""


class _Stopped(Exception):
    """본문 안에서 멈춤(stop·보관 닫힘)을 봄 — 조용히 끝."""


class CacheFiller:
    """한 캡처의 채움기 (모듈 설명). store: NativeFrameStore, open_session(시작 번호) → 세션(take(timeout)·stop()·closed(Event)·start —
    열기를 거절하려면 FillFailure(사유)), clock: idle_for()가 있는 시계, name: 기록·스레드 이름의 파일 이름, tags: SessionTags.
    available: 남은 메모리(바이트)를 주는 함수 — 기본은 부를 때마다 frame_cache_budget.memory_snapshot()[1] (남은 메모리 안전장치),
    changed: 연 뒤 파일이 바뀌었는지 — 부르면 바뀐 것의 글(바뀜)·None(그대로), 확인하지 못하면 예외(캡처가 file_change로 만든 함수를
    넘김 — mac_native_source를 불러오지 않으려고 인자로); 기본 None이면 파일을 보지 않음,
    track: 스레드를 시작 전에 넘기는 함수(캡처가 mac_native_source._track을 넘김 — 끝날 때 기다림), 기본은 그대로 돌려줌.
    after: 넘겨받은 보관(같은 파일을 다시 연 캡처 — native_store_handover)의 옛 채움기 스레드, 기본 None. 주면 이 채움기의 스레드는 보관을
    건드리기 전에(쉬는 때 기다리기·감시·세션 열기 모두 앞) 그 스레드가 끝나기를 FILL_TIMEOUT_S까지 기다림 — 채움기 둘이 한 보관에 함께
    넣지 않게(옛 채움기는 맡기기 전에 멈췄지만 stop은 기다리지 않으므로, 꺼내던 한 장을 마저 넣을 수 있음). 기다리는 동안 stop이면 조용히
    끝, 한도를 넘으면 실패(FillFailure — 기록 한 번, 채우지 않음; 쥔 프레임은 그대로 쓰고 감시 고리는 돎 — 실패 규칙).
    시험용: state(STATES), failure(사유 글|None), fill_count(이 채움기가 넣은 장수), thread, open_session."""

    def __init__(self, store, open_session, clock, name, *, tags, available=None, changed=None, track=None, after=None):
        self.store = store
        self.open_session = open_session
        self.clock = clock
        self.name = name
        self.tags = tags
        self.available = available if available is not None else (lambda: frame_cache_budget.memory_snapshot()[1])
        self.changed = changed
        self._track = track if track is not None else (lambda thread: thread)
        self._after = after  # 넘겨받은 보관의 옛 채움기 스레드 — 끝나기를 기다린 뒤 놓음 (_wait_previous)
        self._lock = threading.Lock()  # _stopping·_session·state·failure
        self._stopping = False
        self._session = None  # 지금 채움 세션 (stop()이 멈출 것)
        self.state = "waiting"
        self.failure = None
        self.fill_count = 0
        self.thread = None
        self._next = None  # 지금 세션이 다음에 줄 번호
        self._window = None  # 지금 채우는 창 — 바뀌면 새 채움('채움 시작'을 다시 찍음)
        self._run_started = None  # 지금 채움('채움 시작'을 찍은 뒤 '채움 끝' 전)의 첫 세션을 연 때 (time.monotonic) — 채우는 중이 아니면 None
        self._held_checked = None  # 쥐고 있는 동안 남은 메모리를 마지막으로 본 때 (time.monotonic) — 빈 보관을 본 때는 적지 않음
        self._held_count = 0  # 그때의 장수 — 그 뒤 줄면 줄어든 값으로(가장 낮은 자리에서 늘어난 장수를 셈)
        self._file_checked = None  # 쥐고 있는 동안 파일이 바뀌었는지 마지막으로 본 때 (time.monotonic)
        self._file_check_failed = False  # '확인하지 못함'을 이미 기록했는가 (한 번만)

    # ------------------------------------------------------------ 밖에서

    def start(self):
        """채움 스레드를 띄움(데몬, track을 거쳐). 띄우지 못하면 예외를 내지 않고 실패로 기록 + 보관을 안전장치로 멈추고 비움
        (_release_unwatched — 남은 메모리를 볼 스레드가 없는 채 재생 리더의 put을 받지 않음)."""
        try:
            self.thread = self._track(threading.Thread(target=self._run, name=f"{FILL_THREAD_NAME}-{self.name}", daemon=True))
            self.thread.start()
        except Exception:
            self._fail("채움 스레드를 띄우지 못했습니다", traceback.format_exc())
            self._release_unwatched("채움 스레드를 띄우지 못해")  # 감시할 스레드가 없음 — 재생 리더의 put도 받지 않게

    def stop(self):
        """멈춤 (어느 스레드에서나, 여러 번, 기다리지 않음): 표지 → store.wake.set() → 세션 stop."""
        with self._lock:
            self._stopping = True
            session = self._session
            if self.thread is None or not self.thread.is_alive():
                if self.state not in ("failed",):
                    self.state = "stopped"
        self.store.wake.set()
        if session is not None:
            session.stop()

    # ------------------------------------------------------------ 스레드

    def _run(self):
        try:
            try:
                self._wait_previous()
                self._fill()
            except _Stopped:
                return
            except FillFailure as failure:
                self._fail(str(failure))
            except BaseException:  # 어떤 예외도 스레드 밖으로 내지 않음 — 트레이스백째 실패로
                self._fail("채움기에서 예상 못 한 오류가 났습니다", _format_exc())
            self._watch_after_failure()  # 채우지는 않지만 쥔 프레임의 감시는 보관이 닫힐 때까지 (모듈 설명의 '실패 규칙')
        finally:
            try:
                self._drop_session(wait=False)
            except BaseException:
                _last_resort(f"채움 세션을 멈추지 못했습니다 — {self.name}")
            with self._lock:
                if self.state != "failed":
                    self.state = "stopped"

    def _wait_previous(self):
        """(스레드 맨 앞) after(옛 채움기 스레드)가 있으면 끝나기를 기다림 — FILL_POLL_S마다 멈춤·보관 닫힘을 봄(_check), FILL_TIMEOUT_S를
        넘으면 FillFailure. 끝나면 참조를 놓음(끝난 스레드 객체를 쥐지 않음). 띄우지 않은 스레드(ident None)는 기다릴 것이 없음."""
        previous, self._after = self._after, None
        if previous is None or previous.ident is None:
            return
        timeout = FILL_TIMEOUT_S
        deadline = time.monotonic() + timeout
        while previous.is_alive():
            self._check()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise FillFailure(f"넘겨받은 보관의 옛 채움기({previous.name})가 {timeout:g}초 안에 끝나지 않아 채우지 않습니다 "
                                  "(쥔 프레임은 그대로 씀)")
            previous.join(min(remaining, FILL_POLL_S))

    def _check(self):
        """멈춤·보관 닫힘이면 _Stopped."""
        if self._stopping or self.store.closed:
            raise _Stopped()

    def _set_state(self, state):
        with self._lock:
            if not self._stopping and self.state != "failed":
                self.state = state

    def _idle(self):
        return self.clock.idle_for() >= IDLE_FILL_DELAY_S

    def _wait_ready(self):
        """① 쉬는 때까지(안전장치로 멈춘 동안은 rearm까지) 기다림. 멈춤이면 _Stopped."""
        store = self.store
        while True:
            self._check()
            if store.guard_stopped:
                self._set_state("guarded")
                self._run_started = None  # 안전장치가 그 채움을 끝냄 — rearm 뒤 다시 채우면 새 채움('채움 시작'부터)
                self._drop_session(wait=True)
                self._watch()
                store.wake.wait(HOLD_CHECK_S)
                store.wake.clear()
                continue
            if self._idle():
                return
            self._watch()  # 재생 중에도 감시 (시각으로 HOLD_CHECK_S마다 — 남은 메모리는 재생 리더가 넣어 늘어난 장수로도)
            store.wake.wait(FILL_POLL_S)
            store.wake.clear()

    def _fill(self):
        store, tags = self.store, self.tags
        while True:
            self._wait_ready()
            store.rewindow_if_needed()  # ②
            window = store.window
            if window != self._window:
                self._window, self._run_started = window, None
            if window.end <= window.start:  # 몫이 0장 — 채울 곳 없음
                self._hold()
                continue
            pos = min(max(store.position, window.start), window.end - 1)  # 그사이 옮긴 위치가 창 밖이어도 창 안 덩어리만 (모듈 설명 ③)
            chunks = h264_cache_rules.fill_chunks(pos, window, store.has, h264_cache_rules.FILL_CHUNK)
            if not chunks:
                self._drop_session(wait=True)
                if self._run_started is not None:  # 이번 채움이 끝남 — 한 번의 채움에 한 줄(채운 것이 없으면 줄도 없음)
                    self._log_full()
                    self._run_started = None
                self._set_state("full")
                self._hold()
                continue
            lo, hi = chunks[0]
            session = self._session_at(lo, window)  # ④ (열기 전 안전장치에 걸리면 None)
            if session is None:
                continue
            while self._next < hi:  # ⑤
                self._check()
                self._watch_file()  # 채우는 동안에도 파일이 바뀌었는지(HOLD_CHECK_S마다) — 바뀌었으면 비우고 guard, 아래에서 그만둠
                if store.guard_stopped or not self._idle():
                    self._set_state("waiting")
                    break
                self._set_state("filling")
                timeout = FILL_TIMEOUT_S
                outcome, value = session.take(timeout)
                if outcome == tags.frame:
                    expected = self._next
                    index = value.native.index
                    if index != expected:
                        del value
                        store.clear()
                        raise FillFailure(f"리더가 준 번호 {index}가 기대 번호 {expected}와 다릅니다 — 번호를 믿을 수 없어 보관을 비웁니다 "
                                          f"({session.start}번부터 연 채움 리더)")
                    self._next = expected + 1
                    if store.has(expected):  # 재생 리더가 이미 넣음 — 건너뜀
                        del value
                        continue
                    kept = store.put(expected, value)
                    del value
                    if kept:
                        self.fill_count += 1
                        if self.fill_count % MEMORY_CHECK_EVERY == 0 and self._guard_filling():
                            break  # ①이 세션을 닫고 rearm까지 기다림
                        continue
                    if store.has(expected):  # 넣는 사이 재생 리더가 넣음
                        continue
                    self._set_state("waiting")
                    break  # 창이 바뀜·꽉 참 — 그 덩어리를 그만두고 ②로
                self._check()
                if outcome == tags.stopped:
                    raise _Stopped()
                raise FillFailure(self._outcome_reason(outcome, value, session, timeout))

    def _watch_after_failure(self):
        """(스레드 — 채움이 실패로 끝난 뒤) 다시 채우지 않고 감시 고리만: 멈춤·보관 닫힘을 봄(_check) → 쥔 프레임 감시(_watch — 남은
        메모리·파일) → store.wake를 기다림(_failed_watch_wait — 깨어난 직후 clear) — 보관이 닫히거나 stop()이면 끝. 실패해도 보관은 열린 채
        쥔 프레임을 내주고 재생 리더의 put도 받으므로 남은 메모리를 볼 스레드가 있어야 함(스펙 §5.3 '보관이 비어 있지 않은 동안'). 상태는
        failed 그대로. 감시 한 바퀴가 예상 못 한 예외를 내면 삼키지 않고 기록(stderr, 트레이스백) + 확인하지 못한 채 쥐지 않음
        (_release_unwatched — 안전장치로 멈춤 + 보관 비움; 비운 보관은 그 뒤 볼 것이 없어 같은 기록을 되풀이하지 않음), 고리는 이어 감
        (메뉴의 rearm 뒤에도 봄). 고리 자체가 죽으면(여기서도 막지 못한 예외) 같은 뒤처리 뒤 끝. 예외를 내지 않음."""
        try:
            while True:
                self._check()
                wait = HOLD_CHECK_S
                try:
                    self._watch()
                    wait = self._failed_watch_wait()
                except BaseException:
                    self._watch_broke(_format_exc())
                self.store.wake.wait(wait)
                self.store.wake.clear()
        except _Stopped:
            return
        except BaseException:  # 감시 고리까지 죽음 — 볼 스레드가 없는 채 쥐지 않음
            self._watch_broke(_format_exc())

    def _failed_watch_wait(self):
        """실패 뒤 감시 고리가 다음 바퀴까지 기다릴 초. 안전장치로 멈춘 보관은 put을 받지 않으므로 HOLD_CHECK_S(시각으로만 봄 — 다 채운
        채움기의 _hold와 같음). 그 밖에는 재생 리더가 계속 넣을 수 있으므로 장수가 늘어난 것을 제때 보게(I-2 — _watch_held의 '24장 늘면
        곧바로'는 바퀴가 돌아야 봄): 읽는 중(쉬는 때가 아님)이면 FILL_POLL_S(_wait_ready의 바퀴와 같은 간격), 쉬는 때면 IDLE_FILL_DELAY_S
        (읽기가 다시 시작돼도 그 안에 알아챔 — 실패한 파일을 열어 둔 채 쉬는 동안 초당 몇 번만 깸). 바퀴는 장수만 읽음(psutil은 그 규칙대로)."""
        if self.store.guard_stopped:
            return HOLD_CHECK_S
        return max(IDLE_FILL_DELAY_S, FILL_POLL_S) if self._idle() else FILL_POLL_S

    def _watch_broke(self, trace):
        """실패 뒤의 감시가 예상 못 한 예외를 만남: 쥔 프레임을 놓고 put을 막은 뒤(_release_unwatched) 기록(stderr) + 트레이스백. 예외를 내지 않음."""
        self._release_unwatched("실패한 채움기의 감시에서 예상 못 한 오류가 나")
        try:
            print(f"{LOG_PREFIX} 실패한 채움기의 감시에서 예상 못 한 오류가 나 쥔 프레임을 놓음 — {self.name}\n{trace.rstrip()}",
                  file=sys.stderr, flush=True)
        except BaseException:
            _last_resort(f"실패한 채움기의 감시에서 예상 못 한 오류가 나 쥔 프레임을 놓음 — {self.name}")

    def _release_unwatched(self, why):
        """남은 메모리를 볼 수 없게 됨(why — 채움 스레드를 띄우지 못함·감시가 예외로 깨짐): 확인하지 못한 채 wired 메모리를 쥐지 않음 —
        store.stop_by_guard()(재생 리더의 put도 거절 — rearm까지) + store.clear(). available()을 읽지 못할 때(_available)와 같은 원칙.
        예외를 내지 않음(실패하면 원래 stderr)."""
        try:
            self.store.stop_by_guard()
            self.store.clear()
        except BaseException:
            _last_resort(f"{why} 보관을 멈추고 비우려 했으나 실패했습니다 — {self.name}")

    def _hold(self):
        """다 채움·채울 곳 없음 — 쥔 프레임을 감시하고 store.wake를 HOLD_CHECK_S까지 기다린 뒤 깨어난 직후 clear (wake 계약)."""
        self._watch()
        self.store.wake.wait(HOLD_CHECK_S)
        self.store.wake.clear()
        self._check()

    def _session_at(self, lo, window):
        """④ 다음 번호가 lo인 세션 — 지금 세션이 이어지면 그것, 아니면 옛 세션을 닫고(닫힘까지 기다림) 남은 메모리를 본 뒤 lo에서 새로.
        남은 메모리가 모자라면(안전장치에 걸림) 열지 않고 None."""
        with self._lock:
            session = self._session
        if session is not None and self._next == lo:
            return session
        self._drop_session(wait=True)
        self._check()
        if self._guard_filling():
            return None
        session = self.open_session(lo)
        with self._lock:
            stopping = self._stopping
            if not stopping:
                self._session = session
        if stopping:  # 여는 사이 stop() — 연 세션은 여기서 멈춤
            session.stop()
            raise _Stopped()
        self._next = lo
        if self._run_started is None:
            self._run_started = time.monotonic()
            print(f"{LOG_PREFIX} 채움 시작: 창 {window.start}–{window.end - 1}번, {lo}번부터 — {self.name}", flush=True)
        return session

    # ------------------------------------------------------------ 남은 메모리 안전장치

    def _available(self):
        """available() — 예외면 '모자람'으로 다룸: 기록(stderr, 트레이스백) + 안전장치로 멈춤 + 보관 비움 + 상태 guarded, None을 돌려줌."""
        try:
            return self.available()
        except Exception:
            trace = _format_exc()
            store = self.store
            store.stop_by_guard()
            store.clear()
            self._set_state("guarded")
            try:
                print(f"{LOG_PREFIX} 남은 메모리를 읽지 못해 채우기를 멈추고 쥔 프레임을 놓음 — {self.name}\n{trace.rstrip()}",
                      file=sys.stderr, flush=True)
            except BaseException:
                _last_resort(f"남은 메모리를 읽지 못해 채우기를 멈추고 쥔 프레임을 놓음 — {self.name}")
            return None

    def _guard_filling(self):
        """채우는 동안의 안전장치 — 남은 메모리 < 여유면 안전장치로 멈추고(상태 guarded) 기록 한 줄. 멈췄으면 True."""
        available = self._available()
        if available is None:
            return True
        headroom = frame_cache_budget.FULL_CACHE_HEADROOM_BYTES
        if available >= headroom:
            return False
        store = self.store
        store.stop_by_guard()
        self._set_state("guarded")
        print(f"{LOG_PREFIX} 남은 메모리 {frame_cache_budget.gb(available)} < 여유 {frame_cache_budget.gb(headroom)} — 채우기를 멈춤"
              f"(쥔 {len(store)}장 {frame_cache_budget.gb(store.held_bytes())}): {self.name}", flush=True)
        return True

    def _watch(self):
        """쥐고 있는 동안의 감시 한 바퀴 — 남은 메모리(_watch_held) 먼저, 그다음 파일이 바뀌었는지(_watch_file). 메모리가 먼저인 까닭:
        파일 확인은 저장소의 stat이라 멈춘 저장소(NFS hard mount)에서는 돌아오지 않을 수 있음 — 그 앞에서 메모리는 보고 들어가게
        (stat에 묶여 있는 동안은 이 스레드의 감시가 모두 멈춤 — 알려진 한계)."""
        self._watch_held()
        self._watch_file()

    def _watch_file(self):
        """쥐고 있는 동안 연 뒤 파일이 바뀌었는지 — changed가 있고 보관이 비어 있지 않으면 시각으로 HOLD_CHECK_S마다 changed()를 부름
        (채움 스레드 — 저장소의 stat이 GUI를 막지 않게). 바뀌었으면: store.stop_by_guard()(재생 리더의 put도 거절) + store.clear() + 상태
        guarded + 기록 한 줄(stdout) — 그 뒤 읽기는 보관에 없으므로 리더 길로 가서 예전의 '다시 쓰였습니다' 알림 길을 탐(새 알림 없음).
        왜: 보관이 다 차면 읽기가 파일을 건드리지 않아, 같은 이름으로 다시 렌더링된 파일의 옛 그림을 알림 없이 계속 내주게 됨.
        비운 보관은 볼 것이 없어 다시 보지 않음(rearm 뒤 프레임이 들어오면 다시 봄 — 그때도 바뀌어 있으면 다시 비우고 한 줄).
        확인하지 못함(changed()가 예외 — 저장소 끊김 등)은 '바뀜'이 아님: 보관은 그대로, stderr에 한 번만 기록(+ 트레이스백, 되풀이 없음).
        → 바뀌어 비웠으면 True."""
        if self.changed is None:
            return False
        store = self.store
        if len(store) == 0:
            return False
        now = time.monotonic()
        if self._file_checked is not None and now - self._file_checked < HOLD_CHECK_S:
            return False
        self._file_checked = now
        try:
            change = self.changed()
        except Exception:
            if not self._file_check_failed:
                self._file_check_failed = True
                trace = _format_exc()
                try:
                    print(f"{LOG_PREFIX} 파일이 바뀌었는지 확인하지 못했습니다(보관은 그대로) — {self.name}\n{trace.rstrip()}",
                          file=sys.stderr, flush=True)
                except BaseException:
                    _last_resort(f"파일이 바뀌었는지 확인하지 못했습니다(보관은 그대로) — {self.name}")
            return False
        if change is None:
            return False
        store.stop_by_guard()
        store.clear()
        self._set_state("guarded")
        print(f"{LOG_PREFIX} 파일이 바뀌어 보관을 비움({change}) — {self.name}", flush=True)
        return True

    def _watch_held(self):
        """쥐고 있는 동안의 안전장치 — 보관이 비어 있지 않으면 남은 메모리를 보고, 모자라면 안전장치로 멈춘 뒤 먼 프레임부터 모자란 만큼
        놓음(놓았으면 기록 한 줄). 보는 때: 시각으로 HOLD_CHECK_S마다, 그리고 보관이 마지막 확인 뒤의 가장 낮은 장수보다
        MEMORY_CHECK_EVERY장 이상 늘었으면 곧바로(재생 리더가 넣는 프레임 — 4K 24fps면 3초에 72장 2.4GB라 시각만으로는 여유 2GiB를
        넘길 수 있음; 채움기 자신의 put이 MEMORY_CHECK_EVERY장마다 보는 것과 같은 간격). 그 밖의 바퀴(FILL_POLL_S마다)는 장수만 읽고
        psutil을 부르지 않음. 빈 보관은 볼 것이 없고 본 때도 적지 않음 — 첫 프레임이 들어오면 곧바로 봄(연 직후에 확인 없는 구간이 없게)."""
        store = self.store
        held = len(store)
        if held < self._held_count:
            self._held_count = held  # 줄었음(창을 다시 잡음·몫이 줆·놓음) — 늘어난 장수는 여기서부터 셈
        if held == 0:
            return
        now = time.monotonic()
        if (self._held_checked is not None and now - self._held_checked < HOLD_CHECK_S
                and held - self._held_count < MEMORY_CHECK_EVERY):
            return
        self._held_checked = now
        self._held_count = held
        available = self._available()
        if available is None:
            return
        wanted = h264_cache_rules.frames_to_free(available, frame_cache_budget.FULL_CACHE_HEADROOM_BYTES, store.frame_bytes)
        if wanted <= 0:
            return
        store.stop_by_guard()  # 놓은 자리를 채움기가 다시 채우지 않게
        released = store.release_farthest(wanted)
        self._set_state("guarded")
        if released:
            print(f"{LOG_PREFIX} 남은 메모리 {frame_cache_budget.gb(available)} < 여유 — 먼 프레임 {released}장"
                  f"({frame_cache_budget.gb(released * store.frame_bytes)})을 놓음: {self.name}", flush=True)

    def _drop_session(self, wait):
        """지금 세션을 멈춤. wait면 닫히기를 FILL_TIMEOUT_S까지 기다림(같은 애셋의 리더 둘이 겹치지 않게) — 넘으면(멈춤이 아니면) 실패."""
        with self._lock:
            session, self._session = self._session, None
        self._next = None
        if session is None:
            return
        session.stop()
        if wait:
            timeout = FILL_TIMEOUT_S
            if not session.closed.wait(timeout) and not self._stopping:
                raise FillFailure(f"채움 리더({session.start}번부터)가 {timeout:g}초 안에 멈추지 않았습니다 (저장소가 멈췄을 수 있음)")

    def _outcome_reason(self, outcome, value, session, timeout):
        got = f"{session.start}번부터 연 채움 리더가 {self._next - session.start}장을 준 뒤"
        tags = self.tags
        if outcome == tags.end:
            return f"리더가 {self._next}번 프레임 앞에서 끝났습니다 — 파일이 probe보다 짧거나 잘림 ({got})"
        if outcome == tags.failed:
            return f"{value}\n({got})"
        if outcome == tags.timeout:
            return f"리더가 {timeout:g}초 동안 다음 프레임을 주지 않았습니다 ({got})"
        return f"리더 세션의 결과를 알 수 없습니다: {outcome!r} ({got})"

    def _log_full(self):
        store = self.store
        elapsed = 0.0 if self._run_started is None else time.monotonic() - self._run_started
        print(f"{LOG_PREFIX} 채움 끝: {len(store)}장 {frame_cache_budget.gb(store.held_bytes())} ({elapsed:.1f}초) — {self.name}",
              flush=True)

    def _fail(self, reason, trace=None):
        """채움 실패 (처음 한 번만): state failed·failure → 세션 멈춤 → 기록 한 번. 예외를 내지 않음.
        멈춘 뒤(stop·보관 닫힘)면 실패가 아님 — 상태는 그대로이고, 트레이스백이 없는 끊김(멈춘 세션의 결과 등)은 조용히, 트레이스백이 있는
        예상 못 한 예외(멈춘 뒤 애셋 열기·스레드 띄우기 등)는 사라지지 않게 기록에 한 줄 + 트레이스백 (_log_after_stop)."""
        with self._lock:
            stopping = self._stopping
            skip = stopping or self.state == "failed"
            if not skip:
                self.state = "failed"
                self.failure = reason
                session, self._session = self._session, None
        if skip:
            if stopping and trace:  # 잠금 밖에서 기록
                self._log_after_stop(reason, trace)
            return
        try:
            if session is not None:
                session.stop()
        except BaseException:
            _last_resort(f"채움 세션을 멈추지 못했습니다 — {self.name}")
        try:
            text = f"{LOG_PREFIX} 채우기를 멈췄습니다 — {self.name}: 원인 {reason}"
            if trace:
                text += f"\n{trace.rstrip()}"
            print(text, file=sys.stderr, flush=True)
        except BaseException:
            _last_resort(f"채우기를 멈췄습니다 — {self.name}: 원인 {reason}")

    def _log_after_stop(self, reason, trace):
        """멈춘 뒤의 예상 못 한 예외를 기록(stderr)에 — 머리에 stop 뒤임을 드러냄. 예외를 내지 않음."""
        try:
            print(f"{LOG_PREFIX} 멈춘 채움기에서 예상 못 한 오류가 났습니다 (stop 뒤라 상태는 그대로) — {self.name}: {reason}\n{trace.rstrip()}",
                  file=sys.stderr, flush=True)
        except BaseException:
            _last_resort(f"멈춘 채움기에서 예상 못 한 오류가 났습니다 — {self.name}: {reason}")


def _format_exc():
    """(except 블록 안에서) 트레이스백 글 — 만들다 실패하면 예외 한 줄."""
    try:
        return traceback.format_exc()
    except BaseException:
        error = sys.exc_info()[1]
        return f"{type(error).__name__} (트레이스백을 만들지 못함)"


def _last_resort(message):
    """(except 블록 안에서) 알리다 또 실패함: 원래 stderr(sys.__stderr__)에 message와 그 예외의 트레이스백 — 거기마저 실패하면 남길 곳이
    없다(스레드 밖으로 내지 않음). mac_native_source._last_resort와 같은 사슬의 끝."""
    stream = sys.__stderr__
    if stream is None:
        return
    try:
        stream.write(f"{LOG_PREFIX} 오류를 알리지 못했습니다 — {message}\n{traceback.format_exc()}\n")
        stream.flush()
    except BaseException:  # 남길 곳이 없음
        pass
