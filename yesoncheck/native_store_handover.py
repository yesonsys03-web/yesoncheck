"""(Mac) 4K H.264 보관 넘겨받기 — 이 창에서 같은 파일을 다시 열면(사이드바에서 같은 영상을 다시 누름 등) 옛 캡처의 보관
(native_frame_store.NativeFrameStore)을 닫지 않고 새 캡처가 넘겨받게 하는 열쇠(handover_key)와 프로세스에 하나인 맡김 자리(SLOT).
Qt·PyObjC·mac_native_source 없음 — 세 플랫폼에서 import·시험(보관이 생기는 것은 Mac뿐이라 Windows에서는 쓰이지 않음).

왜(사용자 보고 2026-12-09): open_file은 같은 파일이어도 새 캡처를 열고 옛 캡처를 놓는데, 2.4.0은 놓을 때 보관을 닫아 올려 둔 프레임을
버리고 새 캡처가 처음부터 다시 채웠음. 사용자 결정 '다시 열되 메모리는 넘겨받기' — 다시 여는 일(처음 프레임·주석·소리)은 그대로, 보관의
수명만 바뀜.

같은 파일 = 같은 열쇠(HandoverKey): 정규화한 경로(paths.path_key(os.path.normpath) — Mac은 글자 그대로), 연 때의 파일 모습
(file_change.FileStamp — 크기·고친 때 ns; 캡처마다 연 때 적어 둔 것이라 옛 캡처의 것과 새 캡처의 것이 같으면 두 열기 사이에 파일이 그대로),
장수·폭·높이·한 장 바이트(행 패딩 포함 — 보관의 몫 셈), 번호 속도(probe의 r — PTS → 번호), 코덱. 디코드된 픽셀에 닿는 캡처 설정은 없음:
리더 출력은 늘 32BGRA·IOSurface이고 색('QuickTime과 같은 색' — LUT)·H.264 배율은 그리기 때 GL이 면마다 손잡이의 색 칸으로 건다
(mac_native_source._start_reader·gl_video_item._color_luts) — 그래서 열쇠에 넣지 않음. 색을 끈 창은 H.264를 예전 방식(cv2)으로 열어
넘겨받을 네이티브 캡처가 없으므로 저절로 넘기지 않음. 연 때 모습을 적어 두지 못한 캡처(stat 실패)는 열쇠가 None — 넘기지도 받지도 않음.

맡김 자리(HandoverSlot — SLOT): park(열쇠, 보관, 옛 채움기 스레드) → 표(ticket), take(열쇠) → 같은 열쇠의 맡김 하나(먼저 맡긴 것부터 —
꺼내면 자리에서 빠지므로 한 보관을 두 캡처가 함께 쥐지 않음; 맡긴 뒤 안전장치에 걸린 보관은 닫고 None) 또는 None, discard(표) → 아직 아무도 가져가지 않았으면 닫음(True),
close_all(사유) → 남은 맡김을 모두 닫음(창 닫기·프로세스 끝). 맡김은 open_file 한 번에 많아야 하나(바꿔 끼우는 쪽 — A·B 둘까지)이고
그 열기가 다음 Qt 차례에 discard를 예약하므로(player_h264_cache) 한 Qt 차례보다 오래 살지 않음. 장부(native_frame_store.REGISTRY)의
등록은 맡긴 동안에도 그대로(그 메모리를 실제로 쥐므로 다른 보관의 몫 셈에 들어감) — 넘겨받을 때 다시 올리지 않고, 닫을 때(store.close)만
빠짐. 맡김 자리는 보관을 강하게 쥠(넘겨받거나 닫을 때까지 장부의 약한 참조가 사라지지 않게).

닫기: store.close() 하나(쥔 프레임은 보관의 놓기 — mac_native_source._dispose_frames — 가 놓기 스레드로; 장부에서 빠짐) + 기록 한 줄(stdout)
`[H.264 메모리] 맡긴 보관을 닫음 (<사유>): <장수>장 <GB> — <파일>` — 기록이 예외여도 닫기는 함(finally). 옛 채움기는 맡기기 전에 이미 멈춤(mac_native_source.park_memory_cache) —
여기서는 보관만. 여러 맡김을 닫다 하나가 예외면 나머지도 닫은 뒤 첫 예외를 올림(나머지 예외는 stderr에 트레이스백 — 조용히 삼키지 않음).
프로세스가 끝날 때 남은 맡김은 atexit이 close_all("프로세스 끝") — 정상 길(창 닫기)은 이미 비운 뒤라 보통은 할 일 없음.
"""

import atexit
import os
import sys
import threading
import traceback
from fractions import Fraction
from typing import NamedTuple, Optional

from yesoncheck import frame_cache_budget, paths
from yesoncheck.mac_h264_cache import LOG_PREFIX

WHY_UNCLAIMED = "넘겨받은 캡처 없음"  # 다음 Qt 차례까지 아무도 가져가지 않음 (player_h264_cache의 discard)
WHY_WINDOW_CLOSED = "창을 닫음"
WHY_PROCESS_END = "프로세스 끝"
WHY_GUARD_STOPPED = "안전장치로 멈춘 보관이라 넘겨받지 않음"  # take가 꺼낸 보관이 맡긴 뒤 안전장치에 걸려 있음


class HandoverKey(NamedTuple):
    """같은 파일인가를 가르는 열쇠 (모듈 설명) — 필드가 모두 같을 때만 넘겨받음."""
    path: str
    stamp: object  # file_change.FileStamp (크기·고친 때 ns)
    count: int
    width: int
    height: int
    frame_bytes: int
    rate: Fraction
    codec: str


def normalize_path(path):
    """열쇠의 경로 — os.path.normpath 뒤 paths.path_key (Windows: UNC·구분자·대소문자·한글 정규화, Mac: 그대로 — 같은 사이드바 항목은 같은 글)."""
    return paths.path_key(os.path.normpath(path))


def handover_key(path, stamp, *, count, width, height, frame_bytes, rate, codec):
    """열쇠 — stamp(연 때의 FileStamp)가 None이면(연 때 모습을 적어 두지 못함) None: 같은 파일인지 확인할 수 없으므로 넘기지도 받지도 않음."""
    if stamp is None:
        return None
    return HandoverKey(normalize_path(path), stamp, int(count), int(width), int(height), int(frame_bytes), Fraction(rate), str(codec))


class Parked(NamedTuple):
    """맡김 하나 — ticket: 맡긴 쪽이 받은 표(discard에 넘김), previous: 옛 채움기의 스레드(새 채움기가 끝나기를 기다림 — 없으면 None)."""
    ticket: object
    key: HandoverKey
    store: object
    previous: object


class HandoverSlot:
    """프로세스의 맡김 자리 (모듈 설명). 모든 메서드는 어느 스레드에서나(자기 잠금 — 닫기는 잠금 밖)."""

    def __init__(self):
        self._lock = threading.Lock()
        self._parked = []

    def park(self, key, store, previous=None):
        """보관을 맡기고 표를 돌려줌. key가 None이면 ValueError(부른 쪽 버그 — 넘길 수 없는 보관은 닫아야 함)."""
        if key is None:
            raise ValueError("열쇠가 없는 보관은 맡길 수 없습니다 (같은 파일인지 확인할 수 없음 — 닫아야 함)")
        ticket = object()
        with self._lock:
            self._parked.append(Parked(ticket, key, store, previous))
        return ticket

    def take(self, key):
        """같은 열쇠의 맡김 하나를 꺼냄(먼저 맡긴 것부터) → Parked, 없거나 key가 None이면 None. 이미 닫힌 보관은 넘기지 않고 버림(맡긴
        뒤 닫히는 길은 없지만 — 닫힌 보관을 새 캡처가 쥐면 아무것도 넣지 못함). 안전장치로 멈춘 보관(맡긴 뒤 옛 채움기의 마지막 감시가 세울
        수 있음 — stop은 기다리지 않음)도 넘기지 않고 닫음(WHY_GUARD_STOPPED) → None: 넘기면 rearm 전까지 채우지 않아 '남은 메모리로 멈춘
        파일은 다시 열면 새로 채움'(README)이 거짓이 됨 — 넘겨받으려던 캡처는 새 보관을 만듦."""
        if key is None:
            return None
        with self._lock:
            for i, entry in enumerate(self._parked):
                if entry.key == key:
                    del self._parked[i]
                    break
            else:
                return None
        if entry.store.closed:
            return None
        if entry.store.guard_stopped:
            _close(entry, WHY_GUARD_STOPPED)
            return None
        return entry

    def discard(self, ticket, why=WHY_UNCLAIMED):
        """표의 맡김이 아직 자리에 있으면 꺼내 닫음 → True, 이미 넘겨받았거나 닫았으면 False(아무것도 안 함)."""
        with self._lock:
            for i, entry in enumerate(self._parked):
                if entry.ticket is ticket:
                    del self._parked[i]
                    break
            else:
                return False
        _close(entry, why)
        return True

    def close_all(self, why):
        """남은 맡김을 모두 닫음 → 닫은 수. 하나가 예외면 나머지도 닫은 뒤 첫 예외를 올림(나머지는 stderr에 트레이스백)."""
        with self._lock:
            entries, self._parked = self._parked, []
        first = None
        for entry in entries:
            try:
                _close(entry, why)
            except BaseException as exc:
                if first is None:
                    first = exc
                else:
                    print(f"{LOG_PREFIX} 맡긴 보관을 닫다 오류가 났습니다 — {entry.store.name}\n{traceback.format_exc().rstrip()}",
                          file=sys.stderr, flush=True)
        if first is not None:
            raise first
        return len(entries)

    def parked(self):
        """지금 맡긴 것들(Parked 목록의 사본 — 기록·시험용)."""
        with self._lock:
            return list(self._parked)


def _close(entry, why):
    """맡김 하나를 닫음 — 기록 한 줄(닫기 전의 장수·바이트) 뒤 store.close(). 기록 줄이 예외여도(닫힌 stdout — atexit 등) 보관은 닫고
    (finally — wired 메모리를 쥔 채 남기지 않음) 그 예외는 그대로 올림."""
    store = entry.store
    try:
        held, held_bytes = len(store), store.held_bytes()
        print(f"{LOG_PREFIX} 맡긴 보관을 닫음 ({why}): {held}장 {frame_cache_budget.gb(held_bytes)} — {store.name}", flush=True)
    finally:
        store.close()


SLOT = HandoverSlot()


def _close_at_exit():
    """(atexit) 프로세스가 끝날 때 남은 맡김을 닫음 — 예외는 원래 stderr에(인터프리터가 끝나는 중이라 올릴 곳이 없음)."""
    try:
        SLOT.close_all(WHY_PROCESS_END)
    except BaseException:
        stream = sys.__stderr__
        if stream is not None:
            stream.write(f"{LOG_PREFIX} 프로세스가 끝날 때 맡긴 보관을 닫지 못했습니다\n{traceback.format_exc()}\n")


atexit.register(_close_at_exit)


def optional_key(capture) -> Optional[HandoverKey]:
    """capture가 열쇠를 알면(memory_handover_key — 네이티브 캡처) 그 열쇠, 모르면(cv2·파이프·시퀀스·None) None."""
    method = getattr(capture, "memory_handover_key", None)
    return None if method is None else method()
