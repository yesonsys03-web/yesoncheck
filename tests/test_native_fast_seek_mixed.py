"""H.264 네이티브 캡처의 섞기 정책 "mixed" (Task 7 — yesoncheck/mac_native_source.py의 read 길 고르기, mac_fast_seek.route ⑥).
정책 표의 H.264는 "mixed"(고침 1차에서 켬). 앞으로 고르기의 이동 시간은 프로세스 안에서 파일마다 기억되므로 시험마다 비움(autouse).

진짜 캡처(AVAssetReader — 번호 H.264 320×180 200장, GOP 48 — 이 크기의 링은 keep_behind_for로 24장) + 가짜 부품(test_native_fast_seek.FakeFetcher)
으로 조작열마다 번호·restart_count(리더 재시작)·fetch_count(부품에서 꺼낸 수)를 보고, 끝에 진짜 부품으로 H.264 GOP 48·250·늦게 시작하는
H.264의 번호를 본다. 정답은 늘 그린 번호. 시간 단언 없음 — 미리 띄우기(조용하면 리더를 다음 장에)는 PREP_QUIET_S를 늘려 붙잡거나 줄여 기다림.

'마지막으로 보인 번호' = set 바로 앞의 위치 − 1 — 플레이어의 드래그 캐시 적중(read 없이 set(n + 1)만)도 그 자리를 남김.
"""
import random
import threading
import time

import pytest

AVFoundation = pytest.importorskip("AVFoundation", reason="PyObjC 없음 — 네이티브 캡처 시험은 Mac lock을 설치한 환경에서")

from tests import prores_clips  # noqa: E402
from tests.test_native_fast_seek import (  # noqa: E402,F401 — 픽스처·도우미를 같이 씀
    POS, FakeFetcher, _fresh_failures, caps, number_of, plain_read, seek_read, spin, started, wait_for, windows)
from yesoncheck import mac_fast_seek  # noqa: E402
from yesoncheck.mac_seek_fetcher import SeekFetchError  # noqa: E402

COUNT = 200


@pytest.fixture(scope="session")
def h264_clip(tmp_path_factory):
    path = str(tmp_path_factory.mktemp("fast_seek_mixed") / "h48.mp4")
    prores_clips.make_numbered_h264(path, count=COUNT, gop=48)
    return path


@pytest.fixture(autouse=True)
def _fresh_costs():
    mac_fast_seek.clear_costs()
    yield
    mac_fast_seek.clear_costs()


@pytest.fixture
def no_prep(monkeypatch):
    """미리 띄우기를 붙잡음 (조용함을 기다리는 시간을 길게) — 조작열의 재시작 수가 시간에 흔들리지 않게."""
    monkeypatch.setattr(mac_fast_seek, "PREP_QUIET_S", 60.0)


def mixed_cap(caps, path):
    cap = caps(path)
    assert cap.codec == "h264" and cap.keep_behind == 24
    fake = started(cap, FakeFetcher())
    assert cap.fast_seek_state() == "ready"
    return cap, fake


def counts(cap):
    return cap.restart_count, cap.fetch_count


def walk(cap, targets):
    for n in targets:
        assert seek_read(cap, n) == n


def test_h264_builds_a_fetcher_and_passes_its_policy(h264_clip, caps, capsys):
    """H.264는 정책이 mixed라 부품을 만듦(기록 한 줄) — 진짜 부품의 꺼내기 한도는 정책별(mixed 3초, ProRes fetch 2초)."""
    assert mac_fast_seek.policy_for("h264") == "mixed"
    cap = caps(h264_clip)
    cap.start_fast_seek(make_fetcher=lambda: FakeFetcher())
    assert "[탐색] 빠른 탐색 부품을 만듦: h48.mp4 (" in capsys.readouterr().out
    assert cap._policy == "mixed"
    real = cap.new_seek_fetcher()
    try:
        assert real._fetch_timeout == 3.0
    finally:
        real.close()


def test_backward_steps_use_the_fetcher_not_restarts(h264_clip, caps, no_prep):
    """먼 이동(부품) 뒤 뒤로 3장씩 10칸 — 재시작 0·부품 10 (지금 길이면 링 밖 뒤로마다 키프레임부터 + 미리 채우기 24장 재시작)."""
    cap, fake = mixed_cap(caps, h264_clip)
    assert plain_read(cap) == 0
    walk(cap, [150])
    base = counts(cap)
    walk(cap, range(147, 117, -3))
    assert counts(cap) == (base[0], base[1] + 10)
    assert fake.calls[-10:] == list(range(147, 117, -3))


def test_turning_forward_restarts_reader_once_at_the_second_step(h264_clip, caps, no_prep):
    """뒤로(부품) 뒤 방향을 바꿔 앞으로 3장씩 10칸 — 첫째는 부품, 둘째에서 리더를 그 자리에 K = 0으로 한 번, 그 뒤는 리더 버리기:
    재시작 정확히 1·부품 1, 그리고 그 뒤 이어 읽기는 리더(부품 0)."""
    cap, fake = mixed_cap(caps, h264_clip)
    walk(cap, [150, 140, 130, 120])
    base = counts(cap)
    walk(cap, range(123, 153, 3))
    assert counts(cap) == (base[0] + 1, base[1] + 1)
    assert fake.calls[-1] == 123
    before = counts(cap)
    assert [plain_read(cap) for _ in range(5)] == [151, 152, 153, 154, 155]
    assert counts(cap) == before


def test_one_step_forward_jitter_then_back_does_not_restart(h264_clip, caps, no_prep):
    """한 칸짜리 앞으로(손 떨림) 뒤 다시 뒤로 — 리더를 띄우지 않음(재시작 0): 앞으로 첫 칸은 부품, 다시 뒤로도 부품."""
    cap, fake = mixed_cap(caps, h264_clip)
    walk(cap, [150, 100])
    base = counts(cap)
    walk(cap, [101, 97, 98, 94])
    assert counts(cap) == (base[0], base[1] + 4)


def test_back_again_after_reader_is_ring_then_fetcher(h264_clip, caps, no_prep):
    """리더를 다시 세우고 앞으로 간 뒤 다시 뒤로: 링(24장) 안은 링에서(부품·재시작 0), 링 밖은 부품."""
    cap, fake = mixed_cap(caps, h264_clip)
    walk(cap, [150, 120, 123, 126])  # 126에서 리더
    walk(cap, range(129, 171, 3))  # 리더 버리기 — 링은 147..170
    base = counts(cap)
    walk(cap, range(168, 146, -3))  # 링 안
    assert counts(cap) == base
    walk(cap, [140, 130])  # 링 밖
    assert counts(cap) == (base[0], base[1] + 2)


class SlowFetcher(FakeFetcher):
    """꺼낼 때마다 delay초 걸리는 가짜 부품 (GOP가 긴 H.264처럼 부품 이동이 리더 재시작보다 비쌈)."""

    def __init__(self, delay, **kwargs):
        super().__init__(**kwargs)
        self.delay = delay

    def fetch(self, n):
        if n != self.last_index:
            time.sleep(self.delay)
        return super().fetch(n)


def test_forward_goes_to_reader_once_reader_is_measured_cheaper(h264_clip, caps, no_prep):
    """부품 이동이 리더의 K = 0 재시작보다 비싸게 재진 파일(GOP 250 H.264 — 실측 앞으로 부품 160~690ms 대 재시작 105~324ms)은 앞으로를 리더로:
    두 쪽을 다 재기 전에는 지시문 규칙(첫 앞으로 부품·둘째 리더), 잰 뒤에는 첫 앞으로(3장)·먼 앞으로 모두 재시작(부품 0) — 손 떨림(2장)과 뒤로는 부품."""
    cap = caps(h264_clip)
    fake = started(cap, SlowFetcher(0.4))
    assert plain_read(cap) == 0
    walk(cap, [150, 140, 143, 146])  # 140 부품 → 143 부품(첫 앞으로) → 146 리더(둘째) — 이제 두 쪽 다 잼
    assert cap._restart_ms is not None and cap._fetch_ms is not None and cap._restart_ms < cap._fetch_ms
    base = counts(cap)
    walk(cap, [100, 103])  # 뒤로는 부품, 첫 앞으로 3장은 리더
    assert counts(cap) == (base[0] + 1, base[1] + 1)
    walk(cap, [104, 180])  # 스트림 → 먼 앞으로도 리더
    assert counts(cap) == (base[0] + 2, base[1] + 1)
    walk(cap, [120, 122])  # 뒤로 부품 → 손 떨림 2장도 부품
    assert counts(cap) == (base[0] + 2, base[1] + 3)


def test_far_forward_uses_the_fetcher(h264_clip, caps, no_prep):
    """스트림보다 24장 넘게 앞(먼 앞으로) → 부품 (지금 길이면 키프레임부터 재시작) — 부품이 리더보다 비싸게 재지기 전."""
    cap, fake = mixed_cap(caps, h264_clip)
    assert plain_read(cap) == 0
    base = counts(cap)
    walk(cap, [60, 150])
    assert counts(cap) == (base[0], base[1] + 2)


def test_left_arrow_keeps_the_ring_rule(h264_clip, caps, no_prep):
    """화살표 ←(마지막으로 보인 번호에서 한 장 뒤로)는 지금 길 그대로: 리더로 읽어 온 링 24장 안은 재시작·부품 0, 링을 벗어나는 ←는
    미리 채우는 재시작 한 번(부품 아님) — 그 뒤 23번은 다시 링에서."""
    cap, fake = mixed_cap(caps, h264_clip)
    assert [plain_read(cap) for _ in range(100)] == list(range(100))
    base = counts(cap)

    def left():
        cap.set(POS, int(cap.get(POS)) - 2)
        ok, frame = cap.read()
        assert ok
        return number_of(frame)
    assert [left() for _ in range(23)] == list(range(98, 75, -1))  # 링 76..99
    assert counts(cap) == base
    assert left() == 75
    assert counts(cap) == (base[0] + 1, base[1])
    assert cap._restart_ms is None  # 미리 채우는 뒤로 재시작은 '싼 쪽' 재기에 넣지 않음 (K = 0 재시작만)
    assert [left() for _ in range(23)] == list(range(74, 51, -1))
    assert counts(cap) == (base[0] + 1, base[1])


def test_drag_cache_hit_counts_as_shown(h264_clip, caps, no_prep):
    """플레이어의 드래그 캐시 적중은 read 없이 set(n + 1)만 — 그 다음 목표의 '마지막으로 보인 번호'는 n: 캐시가 준 99 뒤의 98은 한 장 뒤로가
    아니라 두 장 뒤 → 부품 / 캐시가 준 100 뒤의 99는 한 장 뒤로 → 지금 길(링)."""
    cap, fake = mixed_cap(caps, h264_clip)
    assert [plain_read(cap) for _ in range(110)] == list(range(110))
    walk(cap, [150])  # 부품
    base = counts(cap)
    cap.set(POS, 100 + 1)  # 캐시가 100을 보임
    assert seek_read(cap, 99) == 99  # 한 장 뒤로 → 링 (86..109)
    assert counts(cap) == base
    cap.set(POS, 97 + 1)  # 캐시가 97을 보임
    assert seek_read(cap, 95) == 95  # 두 장 뒤로 — 링에 있으므로 링 (링이 부품보다 먼저)
    assert counts(cap) == base
    cap.set(POS, 60 + 1)
    assert seek_read(cap, 58) == 58  # 링 밖 두 장 뒤로 → 부품
    assert counts(cap) == (base[0], base[1] + 1)


def test_prep_after_fetch_puts_reader_at_next_frame(h264_clip, caps, monkeypatch):
    """미리 띄우기는 리더 K = 0 재시작이 60ms 이하로 재진 파일에서만(이 작은 클립은 몇 ms): 재시작을 한 번 잰 뒤 부품 이동 뒤 조용하면 리더를
    다음 장에(재시작 1) — 그 뒤 앞으로는 스트림·버리기(재시작·부품 없음)."""
    monkeypatch.setattr(mac_fast_seek, "PREP_QUIET_S", 0.05)
    cap, fake = mixed_cap(caps, h264_clip)
    assert plain_read(cap) == 0
    walk(cap, [150, 140, 143, 146])  # 146에서 리더 K = 0 재시작 — 시간을 잼
    assert cap._restart_ms is not None and cap._restart_ms <= mac_fast_seek.PREP_MAX_RESTART_MS
    walk(cap, [100])
    base = counts(cap)
    assert wait_for(lambda: cap.restart_count == base[0] + 1)
    walk(cap, [101, 104, 110, 125])
    assert counts(cap) == (base[0] + 1, base[1])


def test_fetch_failure_serves_exactly_then_reader(h264_clip, caps, windows, capsys, no_prep):
    """부품이 실패하면 그 요청은 지금 길로 정확히(키프레임부터 재시작) + 창 한 번 + 그 파일은 그 뒤 리더만(부품 상태 failed)."""
    cap, fake = mixed_cap(caps, h264_clip)
    assert plain_read(cap) == 0
    fake.error = SeekFetchError("가짜 꺼내기 실패")
    base = counts(cap)
    assert seek_read(cap, 150) == 150
    assert cap.fast_seek_state() == "failed" and fake.closed
    assert cap.restart_count == base[0] + 1 and cap.fetch_count == base[1]
    assert len(windows()) == 1
    assert "가짜 꺼내기 실패" in capsys.readouterr().err
    walk(cap, [120, 60, 190])
    assert cap.fetch_count == base[1]
    assert len(windows()) == 1


def _h264_script():
    ops = []
    for target in (150, 40, 190, 5, 120):
        ops += [("set", target), ("read",), ("read",)]
    ops += [("left",)] * 30 + [("right",)] * 6 + [("read",)] * 10
    ops += [("set", 60), ("read",), ("set", 57), ("read",), ("set", 75), ("read",), ("set", 78), ("read",), ("set", COUNT), ("read",)]
    return ops


def _run(cap):
    steps = []
    for op in _h264_script():
        if op[0] == "set":
            cap.set(POS, op[1])
            continue
        if op[0] == "left":
            cap.set(POS, max(int(cap.get(POS)) - 2, 0))
        elif op[0] == "right":
            cap.set(POS, int(cap.get(POS)))
        ok, frame = cap.read()
        steps.append((ok, number_of(frame) if ok else None, int(cap.get(POS)), cap.restart_count))
    return steps


def test_h264_off_and_pending_take_the_old_path_exactly(h264_clip, caps):
    """H.264도 부품이 없거나(끔) 준비 전이면 지금 길 글자 그대로 — 같은 조작열의 번호·위치·restart_count가 같고 부품 호출 0."""
    off = caps(h264_clip)
    pending = caps(h264_clip)
    fake = started(pending, FakeFetcher(status="pending"))
    expected = _run(off)
    assert _run(pending) == expected
    assert fake.requests == [] and pending.fetch_count == 0


# ---------------------------------------------------------------- 진짜 부품 (H.264 — 준비에 메인 런 루프)

@pytest.fixture(scope="session")
def real_h264(tmp_path_factory):
    folder = tmp_path_factory.mktemp("fast_seek_mixed_real")
    makers = {
        "h264_gop48": (lambda p: prores_clips.make_numbered_h264(p, count=200, gop=48), 200),
        "h264_gop250_23976": (lambda p: prores_clips.make_numbered_h264(p, count=200, gop=250, fps="24000/1001"), 200),
        "late_h264": (lambda p: prores_clips.make_late_start_h264(p, 0.5, count=120, gop=48), 120),
    }
    made = {}

    def get(name):
        if name not in made:
            make, count = makers[name]
            path = str(folder / (name + ".mov"))
            make(path)
            made[name] = (path, count)
        return made[name]
    return get


@pytest.mark.parametrize("name", ["h264_gop48", "h264_gop250_23976", "late_h264"])
def test_real_mixed_drag_numbers(real_h264, caps, name, monkeypatch):
    """진짜 부품(H.264): 뒤로 40 + 방향을 바꿔 앞으로 40 + 다시 뒤로 20 + 이어 읽기 — 모든 번호 = 그린 번호, 부품·재시작 모두 쓰임,
    이어 읽기 중 부품 0. 첫 요청은 0이 아닌 번호(늦게 시작하는 클립 — 리더가 0번을 읽기 전에 부품이 먼저)."""
    monkeypatch.setattr(mac_fast_seek, "PREP_QUIET_S", 60.0)
    path, count = real_h264(name)
    cap = caps(path)
    cap.start_fast_seek()
    while cap.fast_seek_state() == "pending":
        spin()
    assert cap.fast_seek_state() == "ready"
    rng = random.Random(20261204)
    wrong = []

    def go(n):
        got = seek_read(cap, n)
        if got != n:
            wrong.append((n, got))

    n = count - 5
    for _ in range(40):  # 뒤로 — 1~4장씩
        n -= rng.randint(1, 4)
        go(n)
    for _ in range(40):  # 앞으로 — 1~3장씩
        n += rng.randint(1, 3)
        go(n)
    for _ in range(20):  # 다시 뒤로 — 1~5장씩
        n = max(0, n - rng.randint(1, 5))
        go(n)
    before = cap.fetch_count
    start = int(cap.get(POS))
    for k in range(10):
        ok, frame = cap.read()
        assert ok
        if number_of(frame) != start + k:
            wrong.append((start + k, number_of(frame)))
    assert cap.fetch_count == before, "이어 읽기 중에 부품을 씀"
    assert wrong == []
    assert cap.fetch_count > 0 and cap.restart_count > 0


def test_release_from_another_thread_during_mixed_fetch(h264_clip, caps, no_prep):
    """섞기의 부품 꺼내기 중 다른 스레드의 release — read는 (False, None), 부품은 만든 스레드에서 닫힘 (fetch 정책과 같은 수명 규칙)."""
    cap, fake = mixed_cap(caps, h264_clip)
    assert plain_read(cap) == 0
    fake.gate = threading.Event()

    def release_while_fetching():
        assert fake.entered.wait(10)
        cap.release()
        fake.gate.set()
    helper = threading.Thread(target=release_while_fetching)
    helper.start()
    assert cap.set(POS, 150)
    assert cap.read() == (False, None)
    helper.join(10)
    assert fake.closed and fake.close_thread == threading.get_ident()


def test_no_prep_while_restart_is_unknown_or_slow(h264_clip, caps, monkeypatch):
    """(고침 1차 I-2) 섞기에서 리더 재시작 시간을 모르거나 문턱보다 길면 부품 이동 뒤 조용해도 미리 띄우지 않음 — 미리 띄우기 스레드 0·재시작 0
    (긴 GOP에서는 그 재시작이 _seek_mutex를 수백 ms 쥐어 다음 드래그의 read를 붙잡음)."""
    monkeypatch.setattr(mac_fast_seek, "PREP_QUIET_S", 0.05)
    cap, fake = mixed_cap(caps, h264_clip)
    assert plain_read(cap) == 0
    walk(cap, [100])
    base = counts(cap)
    time.sleep(0.3)
    assert not [t for t in threading.enumerate() if t.name.startswith("native-vt-prep")] and counts(cap) == base
    walk(cap, [150, 140, 143, 146])  # 재시작을 잼 (몇 ms)
    monkeypatch.setattr(mac_fast_seek, "PREP_MAX_RESTART_MS", cap._restart_ms / 2)  # '느린 파일'로
    walk(cap, [60])
    base = counts(cap)
    time.sleep(0.3)
    assert counts(cap) == base


def test_prep_restart_time_counts(h264_clip, caps, monkeypatch):
    """미리 띄우기의 재시작도 리더 K = 0 재시작 시간에 들어감 (고침 1차 I-2 — 예전에는 빠졌음)."""
    monkeypatch.setattr(mac_fast_seek, "PREP_QUIET_S", 0.05)
    cap, fake = mixed_cap(caps, h264_clip)
    assert plain_read(cap) == 0
    walk(cap, [150, 140, 143, 146])
    cap._restart_ms = 1.0
    walk(cap, [100])
    assert wait_for(lambda: cap._restart_ms != 1.0)


def test_forward_choice_uses_only_forward_fetches_and_is_remembered(h264_clip, caps, no_prep):
    """(고침 1차 I-3) 앞으로 고르기의 부품 시간은 '앞으로' 부품 이동만 — 뒤로 이동은 넣지 않음; 고른 것은 같은 파일의 새 캡처가 이어받음."""
    cap = caps(h264_clip)
    started(cap, SlowFetcher(0.4))  # 재시작(프로세스의 첫 재시작은 ≈190ms)보다 0.8배 넘게 비쌈 — 여유 안에 들지 않게
    assert plain_read(cap) == 0
    walk(cap, [150])  # 앞으로 부품 — 잼
    first = cap._fetch_ms
    assert first is not None and first >= 400
    walk(cap, [140, 120, 100])  # 뒤로 부품 — 넣지 않음
    assert cap._fetch_ms == first
    walk(cap, [103, 106])  # 첫 앞으로(3장) 부품 — 잼, 둘째는 리더(재시작 잼)
    assert cap._fetch_ms != first and cap._restart_ms is not None and cap._fwd_reader is True
    again = caps(h264_clip)
    started(again, FakeFetcher())
    assert (again._fetch_ms, again._restart_ms, again._fwd_reader) == (cap._fetch_ms, cap._restart_ms, True)
