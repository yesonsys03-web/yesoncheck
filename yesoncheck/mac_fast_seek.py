"""(Mac) 빠른 탐색의 순수 규칙 — 언제 부품(mac_seek_fetcher.SeekFetcher)에서 꺼내고 언제 리더(AVAssetReader)로 가는지(route), 코덱별
정책 표, 프로세스 안 '실패한 파일' 기록, 글·값. Qt·PyObjC 없음 — 세 플랫폼에서 import·시험. 규칙을 쓰는 곳은 mac_native_source.NativeVTCapture
(read의 길 고르기·start_fast_seek·실패 알림).

정책 표(스파이크 — 내부 records/2026-12-04-fast-seek-spike/findings.md): ProRes는 부품(4K 보통 뒤로 8번·257ms → 57번·28ms — QuickTime 수준),
H.264는 섞기 "mixed"(아래 ⑥ — Task 7: 진짜 드래그에서 '보통 뒤'의 뒤처짐이 리더만으로는 B가 QuickTime의 약 2배(424 대 222ms), C가 약 1.4배(514 대 372ms) → 섞기 160·247ms).
표에 없는 코덱은 리더("reader" — 부품을 만들지 않음).

길(route — 캡처가 _lock 안에서 부름; 끝 자리(n ≥ 장수)는 캡처가 먼저 보고 부품 갈래를 끔):
① 스트림 위치(n == 리더가 다음에 줄 번호) → "stream" ② 링 → "ring" — 둘은 부품보다 먼저(재생·작은 뒤로는 지금 그대로)
③ 명시한 목표(set 뒤의 read)이고 부품이 준비됨 → n이 부품의 마지막이면 "fetcher_last"(다시 꺼내지 않음), 아니면 "fetch" — 앞으로 24장
버리기 창 안이어도(스파이크: 창 안도 부품이 빠름) ④ 명시하지 않은 이어 읽기이고 바로 앞이 부품 → "reader_k0"(리더를 n에서 K = 0으로 —
재생은 리더가, 뒤로 재시작의 미리 채우기 없이) ⑤ 그 밖 → "old"(지금 규칙 그대로 — 앞으로 24장 버리기·재시작·뒤로 미리 채우기).
부품이 없거나 준비 전·실패면 캡처가 fetcher_ready=False·after_fetch=False로 불러 늘 "stream"|"ring"|"old" — 끄면 지금 길 글자 그대로.
⑥ 섞기("mixed" — H.264, 명시한 목표이고 부품이 준비됨; ①·②·부품의 마지막은 위와 같음): 스트림보다 앞으로 MIXED_FORWARD_MAX장 안 → "discard"(리더가
꺼내 버림 — 지금 길과 같음). 왜(Task 7 기록 — 리더만 쓰던 길의 되먹임): 키프레임부터의 재시작(앞으로 ≈170ms·뒤로 미리 채우기까지 ≈330ms) 한 번 동안
손이 24장 넘게 가 있어 다음 이벤트도 재시작 → 빠르게 왕복이 회차마다 5.8~29.8번으로 갈렸음; 뒤로·먼 이동을 부품(이동 한 번 — 같은 GOP 안이면 25~80ms)으로 돌려 끊음
· 마지막으로 보인 번호(last)에서 MIXED_STEP_BACK장 뒤로(←·느리게 뒤로) → "old"(링 밖이면 지금처럼 미리 채우는 재시작 — 이어지는 ←는 링에서)
· last보다 앞으로(스트림 24장 밖 — 먼 앞으로·방향을 바꾼 앞으로): 부품 이동 바로 뒤의 첫 앞으로가 MIXED_JITTER장 이하(손 떨림 — forward_run 0)면
"fetch"(한 칸에 리더를 띄우지 않게), 이 파일에서 리더 재시작이 부품 이동보다 싸게 재졌으면(reader_cheaper) "reader_k0"(리더를 그 자리에 K = 0으로
다시 세움 — 그 뒤 앞으로는 버리기), 아니면 부품 뒤 연달아 두 번째 앞으로(24장 안)에서 "reader_k0", 그 밖 "fetch" · 그 밖(뒤로 두 장 넘게, last를
모름) → "fetch". 싼 쪽을 재는 까닭(Task 7 실측): 키프레임 간격에 따라 갈림 — GOP 48(B)은 부품 이동과 리더 재시작이 비슷(≈170 대 ≈190ms)하고
'두 번째 앞으로에서 리더'가 빠르게 왕복 중앙 19.7번, 늘 리더면 14.8번; GOP 250(C)은 부품의 앞으로 이동 160~690ms 대 리더 재시작 105~324ms라
'두 번째 앞으로'면 C 빠르게 왕복이 지금보다 낮아졌음(중앙 15.0 → 10.7번), 늘 리더면 21.3번. 캡처가 last·forward_run(그 앞까지 연달아 last보다
앞으로 간 명시 목표 수)·두 이동 시간의 이동 평균과 고른 것(reader_choice — 여유를 둠, 프로세스 안에서 파일마다 기억)을 쥠. 미리 띄우기는
섞기에서도 그대로(고침 1차에서 '긴 GOP는 미리 띄우지 않음'을 재 보고 되돌림 — 끄면 드래그 시작 전에 리더가 먼 곳에 남아 B 빠르게 왕복
20.6 → 8.3번·C 보통 앞 47.6 → 22.0번으로 나빠졌음). 미리 띄우기가 _seek_mutex를 쥐는 시간 = 옛 리더가 지금 하던 한 장을 마칠 때까지
(stop은 copyNextSampleBuffer를 끊지 못함) + 새 리더 시작: 옛 리더가 쉬고 있으면 짧고(0.25초 조용한 뒤 B 13·C 10·4K E 22ms 중앙, 최대 139ms),
옛 리더가 아직 첫 장을 디코드 중(막 띄운 리더 — 앞 미리 띄우기·reader_k0)이면 그 남은 디코드만큼(4K E는 첫 장까지 ≈470ms) 더 쥠. 새 리더의
키프레임부터의 디코드는 잠금 밖 읽기 스레드에서 하지만, 첫 장을 기다리는 일은 그 뒤 스트림·버리기로 가는 read(멈춘 뒤 →·24장 안의 작은
앞으로)가 _seek_mutex 안에서 이어받음(C ≈210·E ≈470ms에서 지난 시간을 뺀 만큼). 진짜 드래그(고침 2차 — 멈춤이 끼는 궤적 넷, C·E, 32회차)에서는
GUI가 _seek_mutex를 기다린 시간이 모두 0ms, 스트림·버리기 read의 150ms 넘음은 한 번(185ms) — 드물어서 막이를 넣지 않음. 가장 나쁜 순서
(옛 리더가 막 띄운 채 첫 장을 디코드하는 중에 두 번째 미리 띄우기가 오는 것)는 그 측정에서 일어나지 않았고 일부러 만들어 재지도 않았음
(4K E에서는 미리 띄우기가 2번만 돎) — 무거운 H.264에서 '조금 끌고 멈추기'를 빠르게 되풀이하면 한 번에 수백 ms 멈출 수 있는 길로 남음.

설정(켬/끔 — mac_color와 같은 모양, 그 모듈을 본뜸·공통으로 묶지 않음): prefs.json의 fast_seek(mac_prefs 위치 — 없으면 DEFAULT_ENABLED 켬,
깨진 파일은 UserFileError, 불리언이 아닌 값은 ValueError — 값을 지어내지 않음), 진단 토글 YESONCHECK_MAC_FAST_SEEK(auto|on|off — on·off가
설정을 덮음, macOS 밖의 on은 ValueError), 프로세스 캐시(app.load_fast_seek가 시작 때 한 번 정하고 Settings 메뉴가 바꿈 — player_fast_seek).
active()는 macOS이고 켜져 있을 때 — 플레이어가 영상을 연 뒤 부품을 붙일지(PlayerFastSeekMixin._fast_seek_attach).
"""
import os
import sys
import threading

from yesoncheck import mac_prefs

LOG_PREFIX = "[탐색]"
FAILURE_HEADLINE = "빠른 탐색을 쓰지 못해 이 파일은 예전 방식으로 탐색합니다"
ESCAPE_HINT_KEY = "seek.fast.failed"  # 실패 창의 끝 줄 — 글자 표(ui_text)의 키 (화면 언어를 따름; 메뉴 이름 둘을 인용)
ESCAPE_HINT = "끄려면: Settings → 재생 디코더 (Mac) → 빠른 탐색"  # 그 키의 한국어 글 (기록·비교용 — ui_text.korean(ESCAPE_HINT_KEY)와 같음)
PREP_QUIET_S = 0.25  # 부품 이동 뒤 이만큼 새 이동이 없으면 뒤에서 리더를 다음 장에 미리 띄움 (부를 때마다 모듈 값을 읽음 — 시험이 바꿈)
FETCH_POLICY = {"prores": "fetch", "h264": "mixed"}  # 코덱 → "fetch"(부품) | "mixed"(섞기 — 모듈 설명 ⑥) | "reader"(부품을 만들지 않음)
POLICIES = ("fetch", "mixed", "reader")
FETCH_TIMEOUT_S = {"fetch": 2.0, "mixed": 3.0}  # 부품 한 번 꺼내기의 한도(초) — H.264는 먼 이동이 최대 1.5초(4K·GOP 250 실측 905~1488ms)의 약 2배
# (부품이 멈추면 드래그가 이만큼 멈춤 — 와이프 A·B면 두 배)
MIXED_FORWARD_MAX = 24  # 섞기: 스트림보다 이만큼 앞까지는 리더가 꺼내 버림 (= mac_native_source.NATIVE_SEEK_FORWARD_MAX; 64장도 재 봤지만 낫지 않았음 — Task 7)
MIXED_STEP_BACK = 1  # 섞기: 마지막으로 보인 번호에서 이만큼 뒤로는 지금 길(링·미리 채우는 재시작) — ←·느리게 뒤로
MIXED_EMA_WEIGHT = 0.3  # 섞기: 앞으로 부품 이동·리더 K = 0 재시작 시간의 이동 평균 무게 (ema)
MIXED_READER_BELOW = 0.8  # 섞기의 앞으로 고르기(reader_choice): 재시작 < 0.8 × 부품이면 리더, > MIXED_FETCH_ABOVE × 부품이면 부품, 그 사이는 앞 결정 그대로
MIXED_FETCH_ABOVE = 1.2
MIXED_JITTER = 2  # 섞기: 부품 이동 바로 뒤 첫 앞으로가 이만큼 이하면 부품(손 떨림 — 리더를 띄우지 않음; 부품 한 장 앞 ≈21~23ms)
# 메인 슬라이더 드래그의 (간격 ms, 건너뛰기 문턱) — 빠른 탐색이 켜진 네이티브 캡처만(PlayerFastSeekMixin._drag_limits; 그 밖은 플레이어의 30ms·5장).
# 문턱은 '정밀 길이 도는가'를 정함: 걸린 이벤트는 valueChanged → _precise_seek로 가서 그 UI 갱신이 4K를 초당 35~40번에 묶음 — 0·1이면 미리보기 길이
# 모든 이벤트를 그림(스파이크 진짜 드래그 실측: ProRes 15/15 QuickTime 수준, 부품 없는 H.264도 왕복 12.2 → 29.5번)
FAST_DRAG_INTERVAL_MS = 0
FAST_DRAG_SKIP = 1

PREF_KEY = "fast_seek"
DEFAULT_ENABLED = True  # 키가 없을 때 (사용자 결정 — 드래그가 QuickTime Player 수준)
MODE_ENV = "YESONCHECK_MAC_FAST_SEEK"
MODES = ("auto", "on", "off")
SOURCE_PREFS = "prefs.json"
SOURCE_DEFAULT = "기본값"
SOURCE_READ_FAILED = "prefs.json 읽기 실패 — 이 세션은 끔"
ENV_SOURCE_PREFIX = "환경 변수"
SETTINGS_TITLE = "빠른 탐색 설정"  # 시작 때 읽기 실패·메뉴의 저장 실패 알림 창 제목
MENU_KEY = "settings.decoder.fast_seek"  # 글자 표(ui_text)의 키들 — 화면의 글은 ui_text.text(키)
TIP_KEY = "settings.decoder.fast_seek.tip"
NOT_VT_TIP_KEY = "settings.decoder.fast_seek.not_vt"
ENV_TIP_KEYS = {"on": "settings.decoder.fast_seek.env_tip.on", "off": "settings.decoder.fast_seek.env_tip.off"}

_failed_lock = threading.Lock()
_failed_paths = set()
_costs = {}  # 경로 → (앞으로 부품 ms, 재시작 ms, 고른 것) — 섞기의 앞으로 고르기 (remember_costs)
_preferred = (DEFAULT_ENABLED, SOURCE_DEFAULT)  # 프로세스 캐시 (켬/끔, 출처) — app이 시작 때 정하고 Settings 메뉴가 바꿈


def fast_seek_mode(env):
    """YESONCHECK_MAC_FAST_SEEK 값 — "auto"·"on"·"off". 없거나 비면 "auto", 대소문자 무시. 그 밖의 값, 그리고 macOS 밖의 on은 ValueError(조용한 폴백 금지)."""
    value = env.get(MODE_ENV)
    if not value:
        return "auto"
    mode = value.lower()
    if mode not in MODES:
        raise ValueError(f"{MODE_ENV}는 auto, on 또는 off여야 합니다: {value!r}")
    if mode == "on" and sys.platform != "darwin":
        raise ValueError(f"{MODE_ENV}=on은 macOS에서만 됩니다")
    return mode


def read_enabled(path=None):
    """저장된 켬/끔 (키가 없으면 DEFAULT_ENABLED). 불리언이 아니면 ValueError, 깨진 파일은 UserFileError 그대로 — 값을 지어내지 않음."""
    value = mac_prefs.read_prefs(path or mac_prefs.prefs_path()).get(PREF_KEY, DEFAULT_ENABLED)
    if not isinstance(value, bool):
        raise ValueError(f"{PREF_KEY}는 true 또는 false여야 합니다: {value!r}")
    return value


def save_enabled(value, path=None):
    """파일에 저장 (그 키만 고침 — 다른 키는 그대로). 불리언이 아니면 TypeError — read_enabled가 거부할 값을 쓰지 않음. 깨진 파일은 덮지 않고 UserFileError."""
    if not isinstance(value, bool):
        raise TypeError(f"{PREF_KEY}는 bool이어야 합니다: {value!r}")
    mac_prefs.update_pref(PREF_KEY, value, path or mac_prefs.prefs_path())


def set_preferred(value, source):
    """프로세스 캐시를 (value, source)로. 불리언이 아니면 TypeError — 캐시는 그대로."""
    global _preferred
    if not isinstance(value, bool):
        raise TypeError(f"{PREF_KEY}는 bool이어야 합니다: {value!r}")
    _preferred = (value, source)


def preferred():
    """프로세스 캐시의 (켬/끔, 출처) — 환경 변수는 보지 않음."""
    return _preferred


def effective(env=None):
    """실제로 쓸 (켬/끔, 출처). 환경 변수가 on·off면 그것이 우선, auto면 preferred(). env 기본은 os.environ."""
    mode = fast_seek_mode(os.environ if env is None else env)
    if mode == "auto":
        return preferred()
    return mode == "on", f"{ENV_SOURCE_PREFIX} {MODE_ENV}={mode}"


def active():
    """부품을 붙일지 — macOS이고 켜져 있음(effective)."""
    return sys.platform == "darwin" and effective()[0]


def policy_for(codec):
    """코덱의 정책 — 표에 없으면 "reader"."""
    return FETCH_POLICY.get(codec, "reader")


def route(n, *, explicit, stream_pos, in_ring, fetcher_last, fetcher_ready, after_fetch, policy="fetch", last=None, forward_run=0,
          reader_cheaper=False):
    """n번을 어디서 꺼낼지 (모듈 설명의 ①~⑥) → "stream"·"ring"·"fetcher_last"·"fetch"·"reader_k0"·"discard"·"old".
    explicit: set이 기록한 목표를 실행하는 read인가, fetcher_last: 부품이 쥔 마지막 번호(없으면 None), after_fetch: 바로 앞이 부품 이동이고
    스트림을 아직 다시 맞추지 않음. policy: POLICIES 중 하나(모르는 값은 ValueError) — "reader"는 부품이 없는 것과 같음(늘 지금 규칙).
    last·forward_run·reader_cheaper는 "mixed"만 씀: last = 마지막으로 보인 번호(없으면 None), forward_run = 그 앞까지 연달아 last보다 앞으로 간 명시
    목표 수, reader_cheaper = 이 파일에서 앞으로를 리더로 고름(reader_choice가 True)."""
    if policy not in POLICIES:
        raise ValueError(f"route의 정책은 {POLICIES} 중 하나여야 합니다: {policy!r}")
    if policy == "reader":
        fetcher_ready = False
    if n == stream_pos:
        return "stream"
    if in_ring:
        return "ring"
    if explicit and fetcher_ready:
        if n == fetcher_last:
            return "fetcher_last"
        if policy == "fetch":
            return "fetch"
        if 0 < n - stream_pos <= MIXED_FORWARD_MAX:
            return "discard"
        if last is not None and 0 < last - n <= MIXED_STEP_BACK:
            return "old"
        if last is not None and n > last:
            if after_fetch and forward_run == 0 and n - last <= MIXED_JITTER:
                return "fetch"
            if reader_cheaper or (after_fetch and forward_run >= 1 and n - last <= MIXED_FORWARD_MAX):
                return "reader_k0"
        return "fetch"
    if not explicit and fetcher_ready and after_fetch:
        return "reader_k0"
    return "old"


def ema(old, sample):
    """이동 평균 (MIXED_EMA_WEIGHT — 처음이면 그 값). 캡처가 부품 이동·리더 재시작의 걸린 ms를 쌓음."""
    return sample if old is None else old + MIXED_EMA_WEIGHT * (sample - old)


def reader_choice(previous, restart_ms, fetch_ms):
    """섞기의 앞으로를 리더로 할지 (True 리더·False 부품·None 아직 모름 — 지시문 규칙) — 같은 것을 견줌: 리더의 K = 0 재시작 대 '앞으로' 부품 이동.
    둘 중 하나라도 모르면 previous. 재시작 < MIXED_READER_BELOW × 부품이면 True, > MIXED_FETCH_ABOVE × 부품이면 False, 그 사이는 previous(여유 —
    B(GOP 48)는 두 값이 같아 흔들렸음: 166 대 166ms)."""
    if restart_ms is None or fetch_ms is None:
        return previous
    if restart_ms < MIXED_READER_BELOW * fetch_ms:
        return True
    if restart_ms > MIXED_FETCH_ABOVE * fetch_ms:
        return False
    return previous


def remember_costs(path, costs):
    """이 프로세스에서 path의 (앞으로 부품 ms, 재시작 ms, 고른 것)을 기억 — 같은 파일을 다시 열면 처음부터 재지 않음."""
    with _failed_lock:
        _costs[path] = costs


def recall_costs(path):
    """기억한 (앞으로 부품 ms, 재시작 ms, 고른 것) — 없으면 (None, None, None)."""
    with _failed_lock:
        return _costs.get(path, (None, None, None))


def clear_costs():
    """(시험용) 기억한 이동 시간을 비움."""
    with _failed_lock:
        _costs.clear()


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
