"""(Mac) 4K H.264 메모리 캐시의 보관과 몫 장부 — 번호 → 네이티브 프레임(손잡이째)을 몫 안에서 쥐고, 프로세스의 몫을 살아 있는 보관 수로 나눈다.
Qt·PyObjC·mac_native_source 없음 — 세 플랫폼에서 import·시험(순수 파이썬, 여러 스레드가 함께 씀).

스레드 규칙:
- NativeFrameStore의 모든 메서드는 어느 스레드에서나 안전하다(자기 threading.Lock). 쓰는 쪽: GUI 스레드의 read()가 get·frontier·
  note_position·(리더에서 꺼낸 프레임의) put, 이어 읽기(재생)면 rewindow_if_needed도(창이 재생을 따라감 — 명시 이동은 창을 다시 잡지
  않음: 멀리 끌었다 돌아와도 창이 남게), 채움 스레드가 put·has·rewindow_if_needed(쉬는 때 — 명시 이동으로 옮긴 위치의 새 창),
  메뉴·다른 캡처의 열고 닫음이 장부의 refresh를 거쳐 set_share.
- 손잡이(프레임)는 보관의 잠금 안에서 놓지 않는다: 놓을 프레임을 목록으로 꺼내 잠금을 푼 뒤에 버린다 — 손잡이가 죽을 때 도는 해제 코드
  (읽기 잠금 풀기 등)가 보관의 잠금 안에서 돌지 않게.
- 놓기(dispose — 생성자 인자, 기본 None): close·clear·set_share·rewindow_if_needed·release_farthest가 뺀 프레임 목록을 잠금 밖에서
  dispose(목록)에 넘긴다 — **부른 스레드에서 놓지 않게**. 왜(진짜 앱 측정 2026-12-05 — Intel Mac·합성 4K H.264): 4K 한 장을 놓는 데 약
  2ms라 꽉 찬 보관(540장)을 GUI 스레드에서 닫으면 파일 넘기기·종료가 1.1초 늘고, 재생 중 창을 다시 잡는 틱이 100ms를 넘었음. 캡처
  (mac_native_source._dispose_frames)가 넘기는 함수는 목록을 짧은 뒤 스레드에서 한 장씩 놓는다. 이 모듈은 스레드·PyObjC를 모른다 —
  dispose가 None이면 지금처럼 그 자리에서 놓인다(목록이 사라질 때). dispose는 예외를 내지 않아야 한다(read 안에서도 불림). 넘긴
  프레임은 장수·held_bytes에 없다(이미 뺐음) — 놓이기까지의 겹침은 남은 메모리 안전장치(시스템 값)가 본다.
- 잠금 차례는 장부 → 보관(반대 없음): 장부의 refresh·register·unregister가 장부 잠금을 쥔 채 보관의 set_share를 부르고, 보관은 장부를
  부를 때(close의 unregister) 자기 잠금을 이미 푼 뒤다.

wake 계약: 몫·창이 바뀌거나 닫히거나 안전장치 표지가 바뀌거나 위치가 새 창이 필요한 자리로 가면(note_position) 보관이 wake.set()만
한다. 기다리던 쪽(채움기)이 깨어난 직후 wake.clear()를 부른다 — 보관은 clear하지 않는다.

guard_stopped: 안전장치(남은 메모리가 모자람·연 뒤 파일이 바뀜·감시할 수 없음 — native_cache_filler)가 채움을 멈췄다는 표지
(stop_by_guard) — 저절로는 풀리지 않고 rearm()(메뉴에서 비율을 고를 때)만 푼다. 표지가 선 동안 put은 거절한다(채움기뿐 아니라 재생
리더가 꺼낸 프레임도 — 아니면 재생 중 리더가 넣고 안전장치가 놓기를 되풀이). 이미 쥔 프레임은 그대로 get으로 내주고, 창은 위치를
따라간다(rewindow_if_needed — 창 밖을 놓음).
"""
import threading
import weakref

from yesoncheck import frame_cache_budget, h264_cache_rules, mac_h264_cache


class NativeFrameStore:
    """한 캡처의 프레임 보관. 몫(share)이 정하는 장수(capacity)만큼, pos 둘레의 창(window) 안 번호만 쥔다."""

    def __init__(self, frame_bytes, count, name, dispose=None):
        self.frame_bytes = frame_bytes
        self.count = count
        self.name = name
        self._dispose = dispose
        self.wake = threading.Event()
        self._lock = threading.Lock()
        self._frames = {}
        self._position = 0
        self._share = 0
        self._capacity = 0
        self._window = h264_cache_rules.Window(0, 0)
        self._closed = False
        self._guard_stopped = False

    # --- 읽기 ---
    @property
    def position(self):
        with self._lock:
            return self._position

    @property
    def window(self):
        with self._lock:
            return self._window

    @property
    def share(self):
        with self._lock:
            return self._share

    @property
    def capacity(self):
        with self._lock:
            return self._capacity

    @property
    def closed(self):
        with self._lock:
            return self._closed

    @property
    def guard_stopped(self):
        with self._lock:
            return self._guard_stopped

    def get(self, n):
        with self._lock:
            return self._frames.get(n)

    def has(self, n):
        with self._lock:
            return n in self._frames

    def __len__(self):
        with self._lock:
            return len(self._frames)

    def held_bytes(self):
        with self._lock:
            return len(self._frames) * self.frame_bytes

    def indices(self):
        with self._lock:
            return sorted(self._frames)

    def ranges(self):
        """지금 쥔 번호의 이어진 구간 [(start, end — 미포함)] (h264_cache_rules.held_ranges), 닫힌 보관은 []. 잠금은 한 번 — 안에서는 번호만
        베끼고 묶기는 밖에서(GUI 스레드의 줄 틱이 부름 — 채움 스레드의 put을 오래 막지 않게)."""
        with self._lock:
            if self._closed:
                return []
            indices = list(self._frames)
        return h264_cache_rules.held_ranges(indices)

    def frontier(self, n):
        """보관 끝 — n 다음으로 보관에 없는 첫 번호(n 자신은 보지 않음), 파일 끝(count)에서 멈춤. 한 잠금 안에서 훑는다
        (h264_cache_rules.frontier_of와 같은 값 — read마다 부르므로 has를 장수만큼 부르지 않게)."""
        with self._lock:
            frames, count = self._frames, self.count
            i = n + 1
            while i < count and i in frames:
                i += 1
            return i

    # --- 넣기·위치 ---
    def put(self, n, frame):
        """넣었으면 True. 닫힘·안전장치로 멈춤(guard_stopped)·창 밖·이미 있음·장수가 capacity면 False(넣지 않음). 같은 객체를 그대로 쥔다(복사 없음)."""
        with self._lock:
            if self._closed or self._guard_stopped or not self._window.start <= n < self._window.end:
                return False
            if n in self._frames or len(self._frames) >= self._capacity:
                return False
            self._frames[n] = frame
            return True

    def note_position(self, n):
        """위치를 적음. 그 자리에서 새 창이 필요해지면(needs_new_window — 창 밖·뒤쪽 여유가 창의 1/4 아래) wake.set(): 다 채우고 쥐고
        있는 채움기가 HOLD_CHECK_S를 다 기다리지 않고 쉬는 때에 곧 새 창을 잡게. 창은 여기서 다시 잡지 않음(rewindow_if_needed의 몫)."""
        with self._lock:
            self._position = n
            wake = not self._closed and h264_cache_rules.needs_new_window(n, self._window, self.count)
        if wake:
            self.wake.set()

    # --- 안전장치 표지 ---
    def stop_by_guard(self):
        with self._lock:
            self._guard_stopped = True
        self.wake.set()

    def rearm(self):
        with self._lock:
            self._guard_stopped = False
        self.wake.set()

    # --- 몫·창 ---
    def _drop_outside_locked(self):
        """창 밖 프레임을 사전에서 빼 목록으로 돌려준다(놓는 것은 잠금 밖에서 — 부른 쪽이 _discard에 넘김)."""
        outside = [n for n in self._frames if not self._window.start <= n < self._window.end]
        return [self._frames.pop(n) for n in outside]

    def _discard(self, dropped):
        """(잠금 밖) 보관에서 뺀 프레임 목록을 넘긴다 — dispose가 있으면 그 함수에(목록째: 부른 스레드에서 놓지 않게 — 모듈 설명의
        '놓기'), 없으면 아무것도 안 함(부른 쪽이 목록을 버리는 그 자리에서 놓임). 빈 목록은 넘기지 않는다."""
        if dropped and self._dispose is not None:
            self._dispose(dropped)

    def set_share(self, share):
        """몫을 바꾸고 capacity·창을 다시 잡아 창 밖을 놓는다. 놓은 장수(늘었으면 0). 창·capacity가 바뀌면 wake.set()."""
        with self._lock:
            if self._closed:  # 닫힌 보관의 몫·창은 다시 잡지 않음
                return 0
            old = (self._capacity, self._window)
            self._share = share
            self._capacity = h264_cache_rules.capacity(share, self.frame_bytes)
            self._window = h264_cache_rules.window_for(self._position, self.count, self._capacity)
            dropped = self._drop_outside_locked()
            changed = old != (self._capacity, self._window)
        released = len(dropped)
        self._discard(dropped)
        del dropped
        if changed:
            self.wake.set()
        return released

    def rewindow_if_needed(self):
        """needs_new_window면 지금 position으로 창을 다시 잡고 창 밖을 놓는다. 창이 실제로 바뀌었으면 True."""
        with self._lock:
            if self._closed or not h264_cache_rules.needs_new_window(self._position, self._window, self.count):
                return False
            window = h264_cache_rules.window_for(self._position, self.count, self._capacity)
            if window == self._window:
                return False
            self._window = window
            dropped = self._drop_outside_locked()
        self._discard(dropped)
        del dropped
        self.wake.set()
        return True

    def release_farthest(self, k):
        """farthest_first 차례로 k장 놓는다. 놓은 장수."""
        with self._lock:
            order = h264_cache_rules.farthest_first(self._frames, self._position)[:max(k, 0)]
            dropped = [self._frames.pop(n) for n in order]
        released = len(dropped)
        self._discard(dropped)
        del dropped
        return released

    # --- 비우기·닫기 ---
    def clear(self):
        """비우기만(번호가 어긋났을 때 — 닫지 않음)."""
        with self._lock:
            dropped = list(self._frames.values())
            self._frames.clear()
        self._discard(dropped)
        del dropped

    def close(self):
        """비우고 닫는다(여러 번 불러도 됨). 장부에서 빠지고 남은 보관이 몫을 다시 받는다."""
        with self._lock:
            self._closed = True
            dropped = list(self._frames.values())
            self._frames.clear()
        self._discard(dropped)
        del dropped
        self.wake.set()
        REGISTRY.unregister(self)


class ShareRegistry:
    """프로세스의 몫 장부 — 살아 있는(닫히지 않은) 보관마다 한도 ÷ 수를 몫으로 준다(창마다 따로 셈). 보관은 약한 참조로만 쥔다."""

    def __init__(self):
        self._lock = threading.RLock()
        self._stores = weakref.WeakSet()

    def _alive(self):
        return [s for s in list(self._stores) if not s.closed]

    def limit(self):
        """지금 한도(바이트) — 메뉴 비율과 물리 RAM을 부를 때마다 읽는다."""
        return h264_cache_rules.limit_bytes(mac_h264_cache.effective()[0], frame_cache_budget.memory_snapshot()[0])

    def live(self):
        with self._lock:
            return len(self._alive())

    def register(self, store):
        with self._lock:
            self._stores.add(store)
            self.refresh()

    def unregister(self, store):
        with self._lock:
            self._stores.discard(store)
            self.refresh()

    def refresh(self):
        """한도를 다시 읽고 살아 있는 보관마다 몫을 다시 준다."""
        with self._lock:
            stores = self._alive()
            share = h264_cache_rules.share_bytes(self.limit(), len(stores))
            for store in stores:
                store.set_share(share)

    def reset_for_tests(self):
        with self._lock:
            self._stores = weakref.WeakSet()


REGISTRY = ShareRegistry()
