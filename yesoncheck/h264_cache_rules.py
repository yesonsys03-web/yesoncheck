"""4K H.264 메모리 캐시의 순수 규칙 — PyObjC·Qt·파일 I/O 없음(세 플랫폼에서 시험).

근거 숫자(스펙 §3): 4K 한 장은 33.2MB(3840×2160×4 BGRA), 채움기는 4K에서 45장/초.
그래서 한 덩어리 48장은 채우는 데 약 1초 — 사용자가 다시 움직이면 그 덩어리 끝에서 양보한다.

규칙마다의 까닭:
- 대상: 4K H.264만 — 그보다 작거나 다른 코덱은 지금 방식이 이미 충분하거나 다른 길(ProRes)이 있음.
- 한도·몫: 물리 RAM의 비율이 한도, 살아 있는 캡처가 나눠 가짐(A·B가 같은 예산을 넘지 않게).
- 창: 파일이 몫에 다 들어가면 통째로, 아니면 보는 자리 뒤쪽 3/4 + 앞쪽 1/4 —
  드래그·되감기는 뒤로 가는 일이 많아서.
- 다시 잡는 조건: 창 밖이거나 뒤쪽 여유가 창의 1/4 아래일 때만 — 한 장마다 창이 흔들리지 않게.
- 채울 차례: pos를 끝으로 하는 덩어리 먼저(가까운 뒤쪽), 그다음 더 뒤, 그다음 앞쪽 — 창 모양에 맞춰
  지금 자리에서 가까운 것부터 쓸모가 생기게.
- 놓을 차례: 먼 것부터, 앞쪽은 한 장을 뒤쪽 세 장으로 쳐서 창 모양(3:1)을 지킴.
- 보관에서 내줄지(serve_from_store): 리더가 바로 그 번호에 서 있으면 리더가 먼저(보관이 파일 끝까지 이어질 때만 보관) —
  보관에서 내주고 리더를 보관 끝으로 다시 세우는 재시작을 흔한 흐름(멈췄다 다시 재생·연 직후 재생)에 넣지 않게.
- 옮겨 둘 자리(park_at): 보관에서 내줄 때 리더를 보관 끝으로 — 끝까지 다 있거나 리더가 이미 그 구간 안이면 그대로.
- 줄에 보일 구간(held_ranges): 쥔 번호를 이어진 구간으로 묶음 — 화면의 얇은 줄(cache_bar)이 구간마다 한 번만 칠하게.
- 메뉴 숫자: 스펙 표와 맞추려고 장당 33.2MB·24fps로 셈(정확한 33,177,600B면 20%가 35초가 되어 표와 어긋남).

모든 상수는 부를 때마다 모듈 값으로 읽는다(기본 인자로 굳히지 않음 — 시험이 바꿔 끼움).
"""

import math
from typing import Callable, Iterable, NamedTuple, Optional

TARGET_MIN_WIDTH = 3840
BEHIND_FRACTION = 0.75
REWINDOW_MARGIN = 0.25
AHEAD_WEIGHT = 3
FILL_CHUNK = 48
LABEL_FRAME_BYTES = 33_200_000
LABEL_FPS = 24


def target_reason(codec: str, width: int) -> Optional[str]:
    """대상이면 None, 아니면 사유 글."""
    if codec != "h264":
        return f"코덱 {codec} — H.264만"
    if width < TARGET_MIN_WIDTH:
        return f"가로 {width} < {TARGET_MIN_WIDTH}"
    return None


def limit_bytes(percent: float, ram_total: int) -> int:
    return int(ram_total * percent / 100)


def share_bytes(limit: int, live: int) -> int:
    """살아 있는 캡처 수로 한도를 나눈 몫(live ≤ 0이면 한도 전부)."""
    if live <= 0:
        return limit
    return limit // live


def capacity(share: int, frame_bytes: int) -> int:
    """몫에 들어가는 장수(내림)."""
    return share // frame_bytes


class Window(NamedTuple):
    start: int
    end: int  # 미포함

    def whole(self, count: int) -> bool:
        return self.start == 0 and self.end >= count


def window_for(pos: int, count: int, cap: int) -> Window:
    """pos 둘레의 보관 창 — 뒤 BEHIND_FRACTION, 양 끝에서 잘리면 반대쪽으로 넘김."""
    if cap >= count:
        return Window(0, count)
    if cap <= 0:
        return Window(0, 0)
    start = pos - int(cap * BEHIND_FRACTION)
    if start < 0:
        start = 0
    end = start + cap
    if end > count:
        end = count
        start = end - cap
    return Window(start, end)


def needs_new_window(pos: int, window: Window, count: int) -> bool:
    """창 밖이거나, 앞이 더 있는데(start > 0) 뒤쪽 여유가 창의 REWINDOW_MARGIN 아래면 참."""
    if pos < window.start or pos >= window.end:
        return True
    if window.start > 0 and pos - window.start < (window.end - window.start) * REWINDOW_MARGIN:
        return True
    return False


def fill_chunks(pos: int, window: Window, have: Callable[[int], bool],
                chunk: int) -> list:
    """채울 덩어리 [(시작, 끝 미포함)] — 빈 번호가 있는 것만, 안쪽 첫~마지막 빈 번호로 깎음."""
    raw = []
    first_end = pos + 1
    first_start = max(window.start, first_end - chunk)
    if first_start < first_end:
        raw.append((first_start, first_end))
    end = first_start
    while end > window.start:
        start = max(window.start, end - chunk)
        raw.append((start, end))
        end = start
    start = pos + 1
    while start < window.end:
        end = min(window.end, start + chunk)
        raw.append((start, end))
        start = end
    out = []
    for lo, hi in raw:
        missing = [i for i in range(lo, hi) if not have(i)]
        if missing:
            out.append((missing[0], missing[-1] + 1))
    return out


def frontier_of(n: int, count: int, have: Callable[[int], bool]) -> int:
    """보관 끝 — n 다음으로 보관에 없는 첫 번호(n 자신은 보지 않음), 파일 끝(count)에서 멈춤.
    보관은 같은 것을 한 잠금 안에서 훑어 줌(NativeFrameStore.frontier) — 이 함수는 have로 한 장씩 보는 순수 판."""
    i = n + 1
    while i < count and have(i):
        i += 1
    return i


def serve_from_store(n: int, stream_pos: int, count: int, frontier: int) -> bool:
    """보관에 n이 있을 때 보관에서 내줄지 (frontier = n의 보관 끝).
    리더(스트림)가 바로 그 자리(stream_pos == n — 다음에 줄 번호가 n)에 서 있고 보관이 n부터 파일 끝까지 이어지지 않으면 거짓:
    그 읽기는 리더가 한다(2.3.0과 같은 디코드 — 재시작 0, 선읽기 그대로). 보관에서 내주면 리더를 보관 끝으로 다시 세워야 하는데
    (키프레임부터 — 4K 0.2~1.2초) 멈췄다 다시 재생·연 직후 재생처럼 리더가 이미 맞춰 서 있는 흔한 흐름에 그 재시작을 넣게 됨
    (ffmpeg 방식의 '스트림 위치가 먼저'와 같은 까닭). 파일 끝까지 다 있으면 리더가 필요 없으므로 보관에서, 리더가 다른 자리면
    (끌어서 보관에 착지·한 장 뒤로) 보관에서."""
    return n != stream_pos or frontier >= count


def park_at(n: int, stream_pos: int, count: int, frontier: int) -> Optional[int]:
    """보관에서 n을 내준 뒤 리더를 옮겨 둘 자리 = 보관 끝(frontier — 이미 훑은 값) — 옮길 필요가 없으면 None:
    파일 끝까지 다 있음(frontier ≥ count) / 리더가 이미 그 구간 안(n < stream_pos ≤ frontier)."""
    if frontier >= count:
        return None
    if n < stream_pos <= frontier:
        return None
    return frontier


def park_target(n: int, stream_pos: int, count: int,
                have: Callable[[int], bool]) -> Optional[int]:
    """n 다음으로 보관에 없는 첫 번호 — 옮길 필요가 없으면 None. (보관 끝을 have로 훑는 판 — park_at(…, frontier_of(…)))"""
    return park_at(n, stream_pos, count, frontier_of(n, count, have))


def farthest_first(indices: Iterable[int], pos: int) -> list:
    """놓을 차례 — 먼 것부터(앞쪽은 AHEAD_WEIGHT배), 같으면 큰 번호 먼저."""
    def distance(i: int) -> int:
        return (i - pos) * AHEAD_WEIGHT if i > pos else pos - i
    return sorted(indices, key=lambda i: (distance(i), i), reverse=True)


def frames_to_free(available: int, headroom: int, frame_bytes: int) -> int:
    """여유가 모자란 만큼 놓아야 할 장수(올림), 모자라지 않으면 0."""
    if available >= headroom:
        return 0
    return math.ceil((headroom - available) / frame_bytes)


def menu_numbers(percent: int, ram_total: int) -> tuple:
    """메뉴 글에 쓰는 (GB, 초) — 장당·초당 값은 표시용 상수."""
    limit = limit_bytes(percent, ram_total)
    return (round(limit / 1e9), round(limit / LABEL_FRAME_BYTES / LABEL_FPS))


def held_ranges(indices: Iterable[int]) -> list:
    """번호 모음(차례 없음·겹쳐도 됨) → 이어진 구간 (start, end — end 미포함)의 정렬된 목록. 빈 모음은 [].
    화면의 얇은 줄(cache_bar)이 칠할 구간 — 줄은 번호마다가 아니라 구간마다 그린다(4K 보관이 수백 장이어도 그리기는 구간 수만큼)."""
    ranges = []
    for n in sorted(set(indices)):
        if ranges and ranges[-1][1] == n:
            ranges[-1][1] = n + 1
        else:
            ranges.append([n, n + 1])
    return [(start, end) for start, end in ranges]
