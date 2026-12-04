"""(Mac) 빠른 탐색의 순수 규칙 — 언제 부품(mac_seek_fetcher.SeekFetcher)에서 꺼내고 언제 리더(AVAssetReader)로 가는지(route), 코덱별
정책 표, 프로세스 안 '실패한 파일' 기록, 글·값. Qt·PyObjC 없음 — 세 플랫폼에서 import·시험. 규칙을 쓰는 곳은 mac_native_source.NativeVTCapture
(read의 길 고르기·start_fast_seek·실패 알림).

정책 표(스파이크 — 내부 records/2026-12-04-fast-seek-spike/findings.md): ProRes는 부품(4K 보통 뒤로 8번·257ms → 57번·28ms — QuickTime 수준),
H.264는 리더 + 링(앞으로·왕복은 리더 쪽이 훨씬 나음 — 부품을 만들지 않음; 뒤로만 부품이 나은 것은 뒤의 과제에서 따로). 표에 없는 코덱은 리더.

길(route — 캡처가 _lock 안에서 부름; 끝 자리(n ≥ 장수)는 캡처가 먼저 보고 부품 갈래를 끔):
① 스트림 위치(n == 리더가 다음에 줄 번호) → "stream" ② 링 → "ring" — 둘은 부품보다 먼저(재생·작은 뒤로는 지금 그대로)
③ 명시한 목표(set 뒤의 read)이고 부품이 준비됨 → n이 부품의 마지막이면 "fetcher_last"(다시 꺼내지 않음), 아니면 "fetch" — 앞으로 24장
버리기 창 안이어도(스파이크: 창 안도 부품이 빠름) ④ 명시하지 않은 이어 읽기이고 바로 앞이 부품 → "reader_k0"(리더를 n에서 K = 0으로 —
재생은 리더가, 뒤로 재시작의 미리 채우기 없이) ⑤ 그 밖 → "old"(지금 규칙 그대로 — 앞으로 24장 버리기·재시작·뒤로 미리 채우기).
부품이 없거나 준비 전·실패면 캡처가 fetcher_ready=False·after_fetch=False로 불러 늘 "stream"|"ring"|"old" — 끄면 지금 길 글자 그대로.
"""
import threading

LOG_PREFIX = "[탐색]"
FAILURE_HEADLINE = "빠른 탐색을 쓰지 못해 이 파일은 예전 방식으로 탐색합니다"
ESCAPE_HINT = "끄려면: Settings → 재생 디코더 (Mac) → 빠른 탐색"  # 실패 창의 끝 줄 (메뉴는 다음 과제)
PREP_QUIET_S = 0.25  # 부품 이동 뒤 이만큼 새 이동이 없으면 뒤에서 리더를 다음 장에 미리 띄움 (부를 때마다 모듈 값을 읽음 — 시험이 바꿈)
FETCH_POLICY = {"prores": "fetch", "h264": "reader"}  # 코덱 → "fetch"(부품) | "reader"(부품을 만들지 않음)

_failed_lock = threading.Lock()
_failed_paths = set()


def policy_for(codec):
    """코덱의 정책 — 표에 없으면 "reader"."""
    return FETCH_POLICY.get(codec, "reader")


def route(n, *, explicit, stream_pos, in_ring, fetcher_last, fetcher_ready, after_fetch, policy="fetch"):
    """n번을 어디서 꺼낼지 (모듈 설명의 ①~⑤) → "stream"·"ring"·"fetcher_last"·"fetch"·"reader_k0"·"old".
    explicit: set이 기록한 목표를 실행하는 read인가, fetcher_last: 부품이 쥔 마지막 번호(없으면 None), after_fetch: 바로 앞이 부품 이동이고
    스트림을 아직 다시 맞추지 않음. policy는 "fetch"만 뜻이 있음 — 그 밖은 ValueError ('mixed' 갈래는 스파이크가 접음)."""
    if policy != "fetch":
        raise ValueError(f"route의 정책은 'fetch'만 압니다: {policy!r}")
    if n == stream_pos:
        return "stream"
    if in_ring:
        return "ring"
    if explicit and fetcher_ready:
        return "fetcher_last" if n == fetcher_last else "fetch"
    if not explicit and fetcher_ready and after_fetch:
        return "reader_k0"
    return "old"


def fast_seek_ineligible_reason(probe):
    """부품을 쓰지 않을 파일의 사유 (⓪ 갈림 A) — 스파이크에서 일반 ProRes·H.264·늦게 시작하는 트랙 모두 부품 번호 틀림 0이라 늘 None."""
    return None


def mark_failed(path):
    """이 프로세스에서 path는 빠른 탐색을 다시 시도하지 않음."""
    with _failed_lock:
        _failed_paths.add(path)


def has_failed(path):
    with _failed_lock:
        return path in _failed_paths


def clear_failed():
    """(시험용) 실패한 파일 기록을 비움."""
    with _failed_lock:
        _failed_paths.clear()
