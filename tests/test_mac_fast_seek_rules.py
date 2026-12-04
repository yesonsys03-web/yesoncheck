"""빠른 탐색의 순수 규칙 (yesoncheck/mac_fast_seek.py) — 언제 무엇으로(route)·코덱별 정책 표·실패한 파일 기록. Qt·PyObjC 없이 세 플랫폼에서.

정답의 출처: 계획 Task 2 지시문 + 덧붙임(스파이크 findings — 정책 표 {"prores": "fetch", "h264": "reader"}, 'mixed' 갈래는 만들지 않음).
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


def test_fetch_policy_table_matches_findings():
    """정책 표 = 스파이크의 결론 (덧붙임 2): ProRes는 부품, H.264는 리더 + 링(앞으로·왕복이 리더 쪽이 훨씬 나음). 표에 없는 코덱은 reader.
    route의 policy는 "fetch"만 뜻이 있고 모르는 값은 ValueError ('mixed' 갈래는 만들지 않음)."""
    assert mac_fast_seek.FETCH_POLICY == {"prores": "fetch", "h264": "reader"}
    assert mac_fast_seek.policy_for("prores") == "fetch"
    assert mac_fast_seek.policy_for("h264") == "reader"
    assert mac_fast_seek.policy_for("hevc") == "reader"
    for policy in ("mixed", "reader", ""):
        with pytest.raises(ValueError):
            mac_fast_seek.route(150, explicit=True, stream_pos=10, in_ring=False, fetcher_last=None, fetcher_ready=True,
                                after_fetch=False, policy=policy)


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
