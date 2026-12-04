"""빠른 탐색의 순수 규칙 (yesoncheck/mac_fast_seek.py) — 언제 무엇으로(route)·코덱별 정책 표·실패한 파일 기록. Qt·PyObjC 없이 세 플랫폼에서.

정답의 출처: 계획 Task 2 지시문 + 덧붙임(스파이크 findings), Task 7 지시문·고침 1차(섞기 "mixed" — H.264; 정책 표 {"prores": "fetch", "h264": "mixed"}).
"""
import pytest

from yesoncheck import mac_fast_seek
from yesoncheck.mac_native_source import NATIVE_SEEK_FORWARD_MAX


def _route(n, *, explicit=True, stream_pos=10, in_ring=False, fetcher_last=None, fetcher_ready=True, after_fetch=False):
    return mac_fast_seek.route(n, explicit=explicit, stream_pos=stream_pos, in_ring=in_ring, fetcher_last=fetcher_last,
                               fetcher_ready=fetcher_ready, after_fetch=after_fetch)


@pytest.mark.parametrize("case, kwargs, expected", [
    ("스트림 위치", dict(n=10), "stream"),
    ("스트림 위치 — 이어 읽기", dict(n=10, explicit=False, after_fetch=True), "stream"),
    ("링", dict(n=5, in_ring=True), "ring"),
    ("링 — 이어 읽기", dict(n=5, in_ring=True, explicit=False, after_fetch=True), "ring"),
    ("부품의 마지막", dict(n=100, fetcher_last=100), "fetcher_last"),
    ("창 안 앞으로 13장", dict(n=10 + 13), "fetch"),
    ("창 끝 앞으로 24장", dict(n=10 + NATIVE_SEEK_FORWARD_MAX), "fetch"),
    ("뒤로 1장 (링 밖)", dict(n=9), "fetch"),
    ("먼 이동", dict(n=150), "fetch"),
    ("먼 뒤로", dict(n=0, stream_pos=150), "fetch"),
    ("이어 읽기 — 부품 뒤 스트림·링 밖", dict(n=101, explicit=False, after_fetch=True), "reader_k0"),
    ("이어 읽기 — 부품 뒤가 아님", dict(n=101, explicit=False, after_fetch=False), "old"),
])
def test_route_table(case, kwargs, expected):
    """매개 표 — 스트림·링이 먼저, 명시한 목표는 부품(앞으로 24장 창 안이어도), 부품 뒤의 이어 읽기는 reader_k0, 나머지는 지금 길.

    깨지는 변경: 앞으로 24장 창을 부품보다 먼저 / 링보다 부품을 먼저 / 이어 읽기도 부품."""
    assert _route(**kwargs) == expected, case


@pytest.mark.parametrize("n, stream_pos, in_ring, explicit, last", [
    (10, 10, False, True, None), (5, 10, True, True, None), (23, 10, False, True, None), (150, 10, False, True, 150),
    (0, 150, False, True, None), (101, 10, False, False, None), (9, 10, False, True, 9),
])
@pytest.mark.parametrize("after_fetch", [False, True])
def test_route_without_ready_fetcher_is_always_the_old_rules(n, stream_pos, in_ring, explicit, last, after_fetch):
    """fetcher_ready=False면 늘 "stream"|"ring"|"old" (준비 전·실패·끔 = 지금 길 그대로 — 부품 뒤 표지가 남아 있어도)."""
    way = _route(n, stream_pos=stream_pos, in_ring=in_ring, explicit=explicit, fetcher_last=last, fetcher_ready=False,
                 after_fetch=after_fetch)
    assert way in ("stream", "ring", "old")
    assert way == ("stream" if n == stream_pos else "ring" if in_ring else "old")


def test_fetch_policy_table():
    """정책 표 (Task 7이 바꿈 — 스파이크의 결론은 H.264 "reader"였음): ProRes는 부품 "fetch", H.264는 섞기 "mixed", 표에 없는 코덱은 "reader".
    route의 policy는 POLICIES 중 하나 — 모르는 값은 ValueError. "reader"는 부품이 준비돼 있다고 불러도 지금 규칙(부품 없음과 같음)."""
    assert mac_fast_seek.FETCH_POLICY == {"prores": "fetch", "h264": "mixed"}
    assert mac_fast_seek.POLICIES == ("fetch", "mixed", "reader")
    assert mac_fast_seek.policy_for("prores") == "fetch"
    assert mac_fast_seek.policy_for("h264") == "mixed"
    assert mac_fast_seek.policy_for("hevc") == "reader"
    for policy in ("", "fetcher", "MIXED", None):
        with pytest.raises(ValueError):
            mac_fast_seek.route(150, explicit=True, stream_pos=10, in_ring=False, fetcher_last=None, fetcher_ready=True,
                                after_fetch=False, policy=policy)
    for n, explicit, after_fetch, expected in ((150, True, False, "old"), (9, True, False, "old"), (101, False, True, "old"),
                                               (10, True, False, "stream")):
        assert mac_fast_seek.route(n, explicit=explicit, stream_pos=10, in_ring=False, fetcher_last=None, fetcher_ready=True,
                                   after_fetch=after_fetch, policy="reader", last=n - 1, forward_run=3) == expected


def test_fetch_timeout_by_policy():
    """부품 한 번 꺼내기의 한도는 정책별 — ProRes 2.0초 그대로, H.264 3.0초(먼 이동 최대 1.5초 실측의 약 2배 — 부품이 멈추면 드래그가 이만큼 멈춤)."""
    assert mac_fast_seek.FETCH_TIMEOUT_S == {"fetch": 2.0, "mixed": 3.0}


def _mixed(n, *, stream_pos=200, last=None, forward_run=0, after_fetch=True, in_ring=False, fetcher_last=None, explicit=True,
           fetcher_ready=True, reader_cheaper=False):
    return mac_fast_seek.route(n, explicit=explicit, stream_pos=stream_pos, in_ring=in_ring, fetcher_last=fetcher_last,
                               fetcher_ready=fetcher_ready, after_fetch=after_fetch, policy="mixed", last=last, forward_run=forward_run,
                               reader_cheaper=reader_cheaper)


@pytest.mark.parametrize("case, kwargs, expected", [
    # 스트림·링·부품의 마지막은 fetch 정책과 같음
    ("스트림 위치", dict(n=200, last=150), "stream"),
    ("링", dict(n=190, in_ring=True, last=192), "ring"),
    ("부품의 마지막", dict(n=100, fetcher_last=100, last=99), "fetcher_last"),
    # 앞으로 가까움(스트림 기준 24장 안) → 리더가 꺼내 버림
    ("스트림 앞 한 장", dict(n=201, last=200), "discard"),
    ("스트림 앞 24장", dict(n=200 + 24, last=200), "discard"),
    ("스트림 앞 25장 — 먼 앞으로", dict(n=200 + 25, last=200, after_fetch=False), "fetch"),
    # 뒤로
    ("뒤로 한 장(←·느리게 뒤로) — 지금 길", dict(n=99, last=100), "old"),
    ("뒤로 두 장 — 부품", dict(n=98, last=100), "fetch"),
    ("먼 뒤로 — 부품", dict(n=10, last=150), "fetch"),
    ("마지막을 모름 + 뒤로 — 부품", dict(n=99, last=None), "fetch"),
    # 방향을 바꿔 앞으로 (스트림보다 뒤)
    ("부품 뒤 첫 앞으로 — 부품", dict(n=103, last=100, forward_run=0), "fetch"),
    ("부품 뒤 연달아 둘째 앞으로 — 리더를 그 자리에", dict(n=106, last=103, forward_run=1), "reader_k0"),
    ("부품 뒤 셋째 앞으로도 (스트림이 아직 먼 곳)", dict(n=109, last=106, forward_run=2), "reader_k0"),
    ("부품 뒤 둘째 앞으로지만 24장 넘게 — 부품", dict(n=140, last=103, forward_run=1), "fetch"),
    ("부품 뒤가 아님 + 스트림보다 뒤의 앞으로 — 부품", dict(n=106, last=103, forward_run=1, after_fetch=False), "fetch"),
    # 이 파일에서 리더 재시작이 부품 이동보다 싸게 재졌음 (reader_cheaper — GOP가 긴 H.264)
    ("싼 리더 — 부품 뒤 첫 앞으로 3장", dict(n=103, last=100, reader_cheaper=True), "reader_k0"),
    ("싼 리더 — 먼 앞으로", dict(n=225, last=200, after_fetch=False, reader_cheaper=True), "reader_k0"),
    ("싼 리더 — 부품 뒤 24장 넘는 앞으로", dict(n=140, last=103, forward_run=1, reader_cheaper=True), "reader_k0"),
    ("싼 리더라도 손 떨림(부품 뒤 첫 앞으로 2장)은 부품", dict(n=102, last=100, reader_cheaper=True), "fetch"),
    ("싼 리더라도 뒤로 두 장은 부품", dict(n=98, last=100, reader_cheaper=True), "fetch"),
    ("싼 리더라도 ←는 지금 길", dict(n=99, last=100, reader_cheaper=True), "old"),
    ("손 떨림 두 장 — 부품", dict(n=102, last=100), "fetch"),
    # 이어 읽기·준비 전
    ("이어 읽기 — 부품 뒤", dict(n=101, explicit=False, after_fetch=True), "reader_k0"),
    ("이어 읽기 — 부품 뒤가 아님", dict(n=101, explicit=False, after_fetch=False), "old"),
    ("준비 전 먼 뒤로", dict(n=10, last=150, fetcher_ready=False), "old"),
    ("준비 전 앞으로 가까움", dict(n=201, last=200, fetcher_ready=False), "old"),
])
def test_mixed_route_table(case, kwargs, expected):
    """섞기 표 (Task 7 — 모듈 설명 ⑥): 뒤로 연속·먼 이동 → 부품, ←·한 장 뒤로 → 지금 길(링·미리 채우는 재시작), 앞으로 첫 칸 → 부품,
    둘째 칸 → 리더를 그 자리에, 그 뒤 앞으로(스트림 24장 안) → 리더 버리기, 준비 전 → 지금 길. 리더 재시작이 부품 이동보다 싸게 재진 파일
    (reader_cheaper)은 앞으로를 모두 리더로 — 단 부품 뒤 첫 앞으로가 두 장 이하(손 떨림)면 부품.

    깨지는 변경: 섞기를 fetch처럼(창 안 앞으로도 부품) / 한 장 뒤로를 부품으로(← 연타가 링을 못 씀) / 첫째 앞으로에 리더를 띄움(손 떨림마다 재시작) /
    둘째 앞으로도 부품(앞으로가 부품의 한 장 21ms + 6.5ms/장에 묶임) / 싼 리더를 보지 않음(GOP 250에서 앞으로 부품 160~690ms) /
    손 떨림에도 리더."""
    assert _mixed(**kwargs) == expected, case


@pytest.mark.parametrize("n, stream_pos", [(101, 10), (50, 150), (0, 150)])
def test_plain_read_after_fetch_is_reader_k0_even_backward(n, stream_pos):
    """부품 뒤의 이어 읽기는 스트림이 앞에 있든 뒤에 있든 reader_k0 (리더를 n에서 K = 0으로 — 뒤로 재시작의 미리 채우기 없음)."""
    assert _route(n, explicit=False, stream_pos=stream_pos, after_fetch=True) == "reader_k0"


def test_failed_paths_are_per_process_and_clearable():
    """실패한 파일은 프로세스 안에서 기억(다시 시도하지 않음), 경로마다 따로, clear_failed가 지움(시험용)."""
    mac_fast_seek.clear_failed()
    try:
        assert not mac_fast_seek.has_failed("/a/x.mov")
        mac_fast_seek.mark_failed("/a/x.mov")
        mac_fast_seek.mark_failed("/a/x.mov")
        assert mac_fast_seek.has_failed("/a/x.mov")
        assert not mac_fast_seek.has_failed("/a/y.mov")
        mac_fast_seek.clear_failed()
        assert not mac_fast_seek.has_failed("/a/x.mov")
    finally:
        mac_fast_seek.clear_failed()


def test_ineligible_reason_default_none():
    """⓪ 갈림 A의 결과: 일반 ProRes·H.264·늦게 시작하는 트랙 모두 부품 번호 틀림 0 → 기본 None (어떤 probe든)."""
    assert mac_fast_seek.fast_seek_ineligible_reason(None) is None
    assert mac_fast_seek.fast_seek_ineligible_reason(object()) is None


def test_texts_and_values():
    assert mac_fast_seek.LOG_PREFIX == "[탐색]"
    assert mac_fast_seek.FAILURE_HEADLINE == "빠른 탐색을 쓰지 못해 이 파일은 예전 방식으로 탐색합니다"
    assert mac_fast_seek.PREP_QUIET_S == 0.25
    assert "Settings → 재생 디코더 (Mac) → 빠른 탐색" in mac_fast_seek.ESCAPE_HINT


def test_module_imports_without_qt_or_pyobjc():
    """순수 모듈 — 새 프로세스에서 불러도 PyQt5·PyObjC를 불러오지 않음 (Windows에서도 import)."""
    import subprocess
    import sys

    code = ("import sys; import yesoncheck.mac_fast_seek; "
            "bad = [m for m in ('PyQt5', 'objc', 'AVFoundation', 'cv2') if m in sys.modules]; print(bad); sys.exit(1 if bad else 0)")
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stdout + result.stderr


def test_ema():
    """이동 평균: 처음은 그 값, 그 뒤는 MIXED_EMA_WEIGHT만큼 다가감."""
    assert mac_fast_seek.MIXED_EMA_WEIGHT == 0.3
    assert mac_fast_seek.ema(None, 100.0) == 100.0
    assert mac_fast_seek.ema(100.0, 200.0) == pytest.approx(130.0)


@pytest.mark.parametrize("previous, restart_ms, fetch_ms, expected", [
    (None, None, 300.0, None), (True, None, 300.0, True), (False, 200.0, None, False),  # 하나라도 모르면 앞 결정
    (None, 239.0, 300.0, True), (False, 239.0, 300.0, True),  # 0.8배 아래 → 리더
    (None, 361.0, 300.0, False), (True, 361.0, 300.0, False),  # 1.2배 위 → 부품
    (None, 300.0, 300.0, None), (True, 300.0, 300.0, True), (False, 300.0, 300.0, False),  # 사이 — 앞 결정 그대로 (B는 166 대 166ms)
    (True, 359.0, 300.0, True), (False, 241.0, 300.0, False), (None, 240.0, 300.0, None), (None, 360.0, 300.0, None),  # 경계 (정확히 0.8·1.2배는 사이)
])
def test_reader_choice_has_a_dead_band(previous, restart_ms, fetch_ms, expected):
    """앞으로를 리더로 할지 — 재시작 < 0.8 × 앞으로 부품이면 리더, > 1.2배면 부품, 그 사이는 앞 결정 (고침 1차 I-3 — 여유 없이 견주면 B가 동전 던지기)."""
    assert (mac_fast_seek.MIXED_READER_BELOW, mac_fast_seek.MIXED_FETCH_ABOVE) == (0.8, 1.2)
    assert mac_fast_seek.reader_choice(previous, restart_ms, fetch_ms) is expected


@pytest.mark.parametrize("policy, restart_ms, expected", [
    ("fetch", None, True), ("fetch", 500.0, True),  # ProRes는 그대로
    ("mixed", None, False), ("mixed", 61.0, False), ("mixed", 60.0, True), ("mixed", 20.0, True),
])
def test_prep_allowed(policy, restart_ms, expected):
    """미리 띄우기 — 섞기는 리더 K = 0 재시작이 60ms 이하로 재진 파일만 (고침 1차 I-2 — 긴 GOP에서 _seek_mutex를 수백 ms 쥐어 드래그를 멈춤)."""
    assert mac_fast_seek.PREP_MAX_RESTART_MS == 60.0
    assert mac_fast_seek.prep_allowed(policy, restart_ms) is expected


def test_costs_are_remembered_per_path():
    """같은 파일을 다시 열면 앞으로 고르기를 처음부터 재지 않음 — 경로마다, 프로세스 안, clear_costs가 지움(시험용)."""
    mac_fast_seek.clear_costs()
    try:
        assert mac_fast_seek.recall_costs("/a/x.mov") == (None, None, None)
        mac_fast_seek.remember_costs("/a/x.mov", (300.0, 200.0, True))
        assert mac_fast_seek.recall_costs("/a/x.mov") == (300.0, 200.0, True)
        assert mac_fast_seek.recall_costs("/a/y.mov") == (None, None, None)
    finally:
        mac_fast_seek.clear_costs()
