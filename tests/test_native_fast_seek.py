"""네이티브 캡처의 빠른 탐색 (yesoncheck/mac_native_source.py — NativeVTCapture.start_fast_seek·read의 길 고르기, mac_fast_seek).

진짜 캡처(AVAssetReader — 번호 ProRes 320×180 200장) + 가짜 부품(FakeFetcher — SeekFetcher와 같은 손잡이: state·fetch·close·reason·
last_index; 프레임은 prores_clips.ideal_frame(n)을 BGRX로 바꿔 NativeHandle(index=n)을 씌운 것)로 '언제 무엇으로'를 보고, 끝에 진짜 부품
(AVPlayerBackend — 준비에 메인 런 루프)으로 번호를 본다. 정답은 늘 그린 번호. 어느 길을 탔는지는 restart_count(리더 재시작)·
fetch_count(부품에서 꺼낸 수)·가짜 부품의 호출 기록으로 — 시간 단언 없음.

오류 창은 error_window.show_window를 바꿔치기해 기록 (mac_native_source·mac_fast_seek가 movie_pipe_source의 전달자를 거쳐 그 모듈에서 이
이름을 읽음). 실패한 파일 기록(mac_fast_seek — 프로세스 안)은 시험마다 비움.
"""
import threading
import time

import pytest

AVFoundation = pytest.importorskip("AVFoundation", reason="PyObjC 없음 — 네이티브 캡처 시험은 Mac lock을 설치한 환경에서")

import cv2  # noqa: E402
import Foundation  # noqa: E402
import numpy as np  # noqa: E402

from tests import prores_clips  # noqa: E402
from yesoncheck import error_window, mac_fast_seek, mac_native_source  # noqa: E402
from yesoncheck.frame_handles import NativeHandle, native_surface_of, wrap_native  # noqa: E402
from yesoncheck.mac_native_source import NativeVTCapture  # noqa: E402
from yesoncheck.mac_seek_fetcher import SeekFetchError  # noqa: E402
from yesoncheck.movie_pipe_source import probe_movie  # noqa: E402

POS = cv2.CAP_PROP_POS_FRAMES
COUNT = 200
PREP_THREAD = "native-vt-prep"
WAIT_S = 10


# ---------------------------------------------------------------- 클립·픽스처

@pytest.fixture(scope="session")
def clip(tmp_path_factory):
    path = str(tmp_path_factory.mktemp("fast_seek") / "fs200.mov")
    prores_clips.make_numbered_clip(path, count=COUNT, color="bt709")
    return path


@pytest.fixture(autouse=True)
def _fresh_failures():
    mac_fast_seek.clear_failed()
    yield
    mac_fast_seek.clear_failed()


@pytest.fixture
def windows(monkeypatch, qapp):
    """오류 창을 띄우지 않고 글로 기록 (Qt 루프를 돌려야 들어옴 — shown())."""
    shown = []
    monkeypatch.setattr(error_window, "show_window", lambda text: shown.append(text))

    def flush():
        qapp.processEvents()
        return shown
    yield flush
    qapp.processEvents()


@pytest.fixture
def caps():
    """열어 준 캡처를 시험 끝에 모두 닫음."""
    opened = []

    def open_capture(path):
        cap = NativeVTCapture(path, probe_movie(path))
        opened.append(cap)
        return cap
    yield open_capture
    for cap in opened:
        cap.release()


def fake_frame(n):
    """번호 n의 이상적인 그림을 BGRX로 — NativeHandle(index=n)을 씌운 읽기 전용 NativeFrameArray (부품이 주는 것과 같은 모양)."""
    bgr = prores_clips.ideal_frame(n)
    height, width = bgr.shape[:2]
    bgrx = np.dstack([bgr, np.full((height, width), 255, np.uint8)]).reshape(height, width * 4)
    bgrx.setflags(write=False)
    return wrap_native(bgrx, NativeHandle(iosurface=0, width=width, height=height, index=n, keepalive=None))


class FakeFetcher:
    """SeekFetcher의 손잡이 (state·fetch·close·reason·last_index·fetch_count) — 같은 n은 쥔 프레임(백엔드 호출 없음).
    status: "pending"|"ready"|"failed" (바꿀 수 있음), error: fetch가 낼 예외, gate: fetch가 이 Event를 기다림(entered를 세운 뒤).
    requests: fetch에 온 번호 모두, calls: 그중 실제로 꺼낸 번호. events: (이름, 번호) 차례 기록(시험이 공유 목록을 넘길 수 있음)."""

    def __init__(self, status="ready", events=None):
        self.status = status
        self.reason = None
        self.error = None
        self.gate = None
        self.entered = threading.Event()
        self.requests = []
        self.calls = []
        self.events = [] if events is None else events
        self.closed = False
        self.close_thread = None
        self.last_index = None
        self.fetch_count = 0
        self._held = None

    def state(self):
        return "closed" if self.closed else self.status

    def fetch(self, n):
        self.requests.append(n)
        if self.closed:
            raise SeekFetchError("닫힌 부품")
        if self.status != "ready":
            raise SeekFetchError(f"부품이 준비되지 않았습니다 (상태 {self.status})")
        if n == self.last_index:
            return self._held
        self.calls.append(n)
        self.events.append(("fetch_start", n))
        if self.gate is not None:
            self.entered.set()
            assert self.gate.wait(WAIT_S)
        if self.error is not None:
            raise self.error
        frame = fake_frame(n)
        self._held, self.last_index = frame, n
        self.fetch_count += 1
        self.events.append(("fetch_end", n))
        return frame

    def close(self):
        self.closed = True
        self.close_thread = threading.get_ident()
        self._held = None
        self.last_index = None


def started(cap, fake):
    cap.start_fast_seek(make_fetcher=lambda: fake)
    return fake


def number_of(frame):
    index = native_surface_of(frame).index
    assert prores_clips.frame_number(frame[..., :3]) == index
    return index


def seek_read(cap, n):
    assert cap.set(POS, n)
    ok, frame = cap.read()
    assert ok, f"{n}번을 읽지 못했습니다"
    return number_of(frame)


def plain_read(cap):
    ok, frame = cap.read()
    assert ok
    return number_of(frame)


def wait_for(condition, timeout=WAIT_S):
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            return False
        time.sleep(0.005)
    return True


def prep_threads():
    return [t for t in threading.enumerate() if t.name.startswith(PREP_THREAD)]


# ---------------------------------------------------------------- 끄면·준비 전 = 지금 길

def _script():
    """고정 조작열 60개 — 먼 이동·← 연타·→·이어 읽기·끝 자리."""
    ops = []
    for target in (150, 40, 190, 5, 120):
        ops += [("set", target), ("read",), ("read",)]  # 먼 이동 + 이어 읽기 둘 (15)
    ops += [("left",)] * 12  # ← 연타 (27)
    ops += [("right",)] * 6  # → (33)
    ops += [("read",)] * 10  # 이어 읽기 (43)
    ops += [("set", 60), ("read",), ("left",), ("left",), ("set", 75), ("read",), ("right",), ("read",)]  # (51)
    ops += [("set", COUNT - 2), ("read",), ("read",), ("read",), ("set", COUNT), ("read",), ("set", 3), ("read",), ("read",)]  # 끝 자리 (60)
    assert len(ops) == 60
    return ops


def _run_script(cap):
    steps = []
    for op in _script():
        if op[0] == "set":
            cap.set(POS, op[1])
            continue
        if op[0] == "left":
            cap.set(POS, max(int(cap.get(POS)) - 2, 0))
        elif op[0] == "right":
            cap.set(POS, int(cap.get(POS)))
        ok, frame = cap.read()
        steps.append((op[0], ok, number_of(frame) if ok else None, int(cap.get(POS)), cap.restart_count))
    return steps


def test_off_and_pending_take_the_off_path_exactly(clip, caps):
    """부품 없는 캡처와 pending 부품 캡처에 같은 조작열: 매 단계 번호·위치·restart_count 같음, 부품 호출 0 (끄면·준비 전 = 지금 길 그대로).

    깨지는 변경: 준비 전에도 부품."""
    off = caps(clip)
    pending = caps(clip)
    fake = started(pending, FakeFetcher(status="pending"))
    assert off.fast_seek_state() == "off"
    assert pending.fast_seek_state() == "pending"
    expected = _run_script(off)
    assert _run_script(pending) == expected
    assert fake.requests == [] and pending.fetch_count == 0
    assert [s[2] for s in expected if s[1]][:4] == [150, 151, 40, 41]


# ---------------------------------------------------------------- 준비된 부품

def test_far_moves_go_to_fetcher_not_reader(clip, caps):
    """먼 이동(앞·뒤)은 부품에서 — 리더 재시작 0, fetch_count +1씩, 손잡이 번호 == n."""
    cap = caps(clip)
    fake = started(cap, FakeFetcher())
    assert cap.fast_seek_ready() and cap.fast_seek_state() == "ready"
    assert plain_read(cap) == 0
    for k, n in enumerate((150, 40, 190, 5), start=1):
        assert seek_read(cap, n) == n
        assert cap.restart_count == 0
        assert cap.fetch_count == k
    assert fake.calls == [150, 40, 190, 5]


def test_ring_and_stream_still_win(clip, caps):
    """링 안의 뒤로·스트림 위치는 부품보다 먼저 (부품 호출 0, 재시작 0)."""
    cap = caps(clip)
    fake = started(cap, FakeFetcher())
    assert [plain_read(cap) for _ in range(10)] == list(range(10))
    assert seek_read(cap, 5) == 5  # 링
    assert seek_read(cap, 10) == 10  # 스트림 위치
    assert plain_read(cap) == 11
    assert fake.requests == [] and cap.fetch_count == 0 and cap.restart_count == 0


def test_forward_window_is_not_used_when_ready(clip, caps):
    """스트림 + 13장(앞으로 24장 버리기 창 안)도 부품이 준비됐으면 부품 (덧붙임·§6.3 ⑨).

    깨지는 변경: 앞으로 24장 창을 부품보다 먼저."""
    cap = caps(clip)
    fake = started(cap, FakeFetcher())
    assert [plain_read(cap) for _ in range(10)] == list(range(10))
    assert seek_read(cap, 10 + 13) == 23
    assert fake.calls == [23] and cap.fetch_count == 1 and cap.restart_count == 0


def test_repeat_n_does_not_refetch(clip, caps):
    """같은 n을 다시 달라면 부품의 마지막 그림 (꺼내지 않음 — fetch_count 그대로)."""
    cap = caps(clip)
    fake = started(cap, FakeFetcher())
    assert seek_read(cap, 100) == 100
    assert seek_read(cap, 100) == 100
    assert fake.calls == [100] and cap.fetch_count == 1 and cap.restart_count == 0


def test_play_after_fetch_continues_from_reader_at_next_frame(clip, caps):
    """부품 100 → set 없는 read 30번 = 101..130, 리더 재시작 정확히 1번·시작 번호 101 (K = 0 — 미리 채우지 않음).

    깨지는 변경: 이어 읽기도 부품 / 이어 읽기 재시작에 미리 채우기."""
    cap = caps(clip)
    fake = started(cap, FakeFetcher())
    assert seek_read(cap, 100) == 100
    assert [plain_read(cap) for _ in range(30)] == list(range(101, 131))
    assert cap.restart_count == 1
    assert cap._session.start == 101
    assert fake.calls == [100] and cap.fetch_count == 1


def test_set_without_read_then_play(clip, caps, capsys):
    """(과제 9 — 드래그 캐시 적중은 set만 함) 먼 자리를 set만 하고 → set 없는 read 20번: 그 자리부터 연속, 틀림 0, 리더 재시작 ≤ 1번.
    Play의 첫 장이 늦어지지 않는지는 기록만 (시간 단언 없음)."""
    cap = caps(clip)
    started(cap, FakeFetcher())
    assert plain_read(cap) == 0
    assert cap.set(POS, 150)
    numbers, times = [], []
    for _ in range(20):
        began = time.perf_counter()
        numbers.append(plain_read(cap))
        times.append((time.perf_counter() - began) * 1000)
    assert numbers == list(range(150, 170))
    assert cap.restart_count <= 1
    with capsys.disabled():
        print(f"\n[set 뒤 재생] 첫 장 {times[0]:.1f}ms, 둘째 장 {times[1]:.1f}ms, 나머지 최대 {max(times[2:]):.1f}ms")


def test_quiet_prep_restarts_reader_in_background(clip, caps, monkeypatch):
    """부품 이동 뒤 PREP_QUIET_S 동안 조용하면 뒤에서 리더를 n + 1에 미리 띄움 → 다음 이어 읽기는 재시작 없음."""
    monkeypatch.setattr(mac_fast_seek, "PREP_QUIET_S", 0.02)
    cap = caps(clip)
    started(cap, FakeFetcher())
    assert seek_read(cap, 100) == 100
    assert wait_for(lambda: cap.restart_count == 1)
    assert wait_for(lambda: not prep_threads())
    assert cap._session.start == 101
    assert plain_read(cap) == 101
    assert plain_read(cap) == 102
    assert cap.restart_count == 1


def test_prep_never_overlaps_a_fetch(clip, caps, monkeypatch):
    """부품이 꺼내는 동안 미리 띄우기 시각이 지나도 리더 재시작이 시작되지 않고, 꺼내기가 끝난 뒤에 (덧붙임 3 — 겹치면 부품이 1.3~1.9배 느림).

    깨지는 변경: 꺼내기 시작에 예약을 지우지 않고, 미리 띄우기가 꺼내기와 같은 잠금을 잡지 않고, set한 목표를 보지 않음 (셋 중 하나만
    있어도 지켜짐 — 꺼내는 동안은 목표가 걸려 있음). (101의 미리 띄우기는 시각이 된 뒤 둘째 꺼내기가 시작될 때까지 문에서 붙잡음 — 시간에 기대지 않음)"""
    monkeypatch.setattr(mac_fast_seek, "PREP_QUIET_S", 0.02)
    events = []
    cap = caps(clip)
    fake = started(cap, FakeFetcher(events=events))
    real_restart, real_prep = cap._restart_stream, cap._prep

    def recording_restart(*args, **kwargs):
        events.append(("restart", threading.current_thread().name))
        return real_restart(*args, **kwargs)

    def door_prep(n, cancel):
        if n == 101:  # 예약 시각이 지난 101의 미리 띄우기 — 둘째 꺼내기가 도는 중에 들어가게
            assert fake.entered.wait(WAIT_S)
            events.append(("prep101_due", n))
        return real_prep(n, cancel)
    monkeypatch.setattr(cap, "_restart_stream", recording_restart)
    monkeypatch.setattr(cap, "_prep", door_prep)

    assert seek_read(cap, 100) == 100  # 101의 미리 띄우기가 예약됨
    fake.gate = threading.Event()
    result = {}
    reader = threading.Thread(target=lambda: result.update(n=seek_read(cap, 150)))
    reader.start()
    assert fake.entered.wait(WAIT_S)
    time.sleep(0.3)  # 101의 예약 시각(0.1초)이 꺼내는 동안 지남
    assert [e for e in events if e[0] == "restart"] == []
    fake.gate.set()
    reader.join(WAIT_S)
    assert result == {"n": 150}
    assert wait_for(lambda: cap.restart_count == 1)
    assert [e[0] for e in events if e[0] != "prep101_due"] == ["fetch_start", "fetch_end", "fetch_start", "fetch_end", "restart"]
    assert events[-1] == ("restart", f"{PREP_THREAD}-151")
    assert cap._session.start == 151


def test_prep_and_read_never_restart_twice(clip, caps, monkeypatch):
    """미리 띄우기가 막 재시작을 시작할 때 이어 읽기가 오면 — 이어 읽기는 그 재시작이 끝나기를 기다려 스트림에서 (재시작 합 정확히 1).
    (_seek_mutex가 없어도 재시작 바꿔 끼우기의 '옛 세션 그대로인가' 확인이 두 번째 재시작을 버려 이 시험은 통과함 — 잠금이 지키는 것은
    아래 test_prep_waits_for_a_read_in_progress)"""
    monkeypatch.setattr(mac_fast_seek, "PREP_QUIET_S", 0.02)
    cap = caps(clip)
    started(cap, FakeFetcher())
    real_restart = cap._restart_stream
    entered, go = threading.Event(), threading.Event()

    def held_restart(*args, **kwargs):
        if threading.current_thread().name.startswith(PREP_THREAD):
            entered.set()
            assert go.wait(WAIT_S)
        return real_restart(*args, **kwargs)
    monkeypatch.setattr(cap, "_restart_stream", held_restart)

    assert seek_read(cap, 100) == 100
    assert entered.wait(WAIT_S)
    threading.Timer(0.1, go.set).start()
    assert plain_read(cap) == 101
    assert plain_read(cap) == 102
    assert cap.restart_count == 1


def test_prep_waits_for_a_read_in_progress(clip, caps, monkeypatch):
    """이어 읽기가 리더를 다시 띄우는 중(reader_k0)이면 미리 띄우기는 그 read가 끝나기를 기다림 — 두 재시작이 겹쳐 리더 둘이 같은 애셋을
    함께 읽거나, 미리 띄우기가 먼저 바꿔 끼워 그 read가 (False, None)이 되지 않음 (read의 재시작이 0.3초 머뭇거리는 동안 예약 시각이 지남).

    깨지는 변경: 미리 띄우기가 _seek_mutex 없이."""
    monkeypatch.setattr(mac_fast_seek, "PREP_QUIET_S", 0.02)
    cap = caps(clip)
    started(cap, FakeFetcher())
    real_restart = cap._restart_stream
    prep_done = threading.Event()

    def hesitating_restart(*args, **kwargs):
        if threading.current_thread().name.startswith(PREP_THREAD):
            try:
                return real_restart(*args, **kwargs)
            finally:
                prep_done.set()
        prep_done.wait(0.3)  # 미리 띄우기가 이 read와 겹칠 수 있으면 그 재시작이 여기서 먼저 끝남
        return real_restart(*args, **kwargs)
    monkeypatch.setattr(cap, "_restart_stream", hesitating_restart)

    assert seek_read(cap, 100) == 100
    assert plain_read(cap) == 101
    assert plain_read(cap) == 102
    assert cap.restart_count == 1 and cap._session.start == 101


def test_prep_after_fetching_last_frame_does_nothing(clip, caps, windows, monkeypatch):
    """(고침 1차 C1) 마지막 장(count − 1)을 부품에서 꺼낸 뒤 쉬어도 미리 띄우기는 count에 리더를 띄우지 않음 — 재시작 0·죽지 않음, 다음 read는
    끝 (False, None), 창 0."""
    monkeypatch.setattr(mac_fast_seek, "PREP_QUIET_S", 0.02)
    cap = caps(clip)
    started(cap, FakeFetcher())
    assert seek_read(cap, COUNT - 1) == COUNT - 1
    time.sleep(0.15)
    assert wait_for(lambda: not prep_threads())
    assert cap.restart_count == 0 and not cap.is_dead
    assert cap.read() == (False, None)
    assert cap.isOpened() and not cap.is_dead and cap.restart_count == 0
    assert windows() == []


def test_prep_skips_when_a_target_is_set(clip, caps, monkeypatch):
    """(고침 1차 M1) 부품 이동 뒤 set만 해 둔 목표가 있으면(드래그 캐시 적중 — 과제 9) 옛 자리에서 리더를 미리 띄우지 않음 — 쓸모없는
    재시작 0. 그 목표의 read는 부품, 이어지는 재생은 리더를 그다음 장에서 한 번."""
    monkeypatch.setattr(mac_fast_seek, "PREP_QUIET_S", 0.02)
    cap = caps(clip)
    fake = started(cap, FakeFetcher())
    assert seek_read(cap, 100) == 100
    assert cap.set(POS, 30)
    time.sleep(0.15)
    assert wait_for(lambda: not prep_threads())
    assert cap.restart_count == 0
    ok, frame = cap.read()
    assert ok and number_of(frame) == 30
    assert [plain_read(cap) for _ in range(6)] == list(range(31, 37))
    assert cap.restart_count == 1 and cap._session.start == 31 and fake.calls == [100, 30]


def test_playback_never_calls_fetcher(clip, caps):
    """처음부터 120장 이어 읽기 — 부품 호출 0, 부품 상태 ready 그대로 (재생 무변화)."""
    cap = caps(clip)
    fake = started(cap, FakeFetcher())
    assert [plain_read(cap) for _ in range(120)] == list(range(120))
    assert fake.requests == [] and cap.fetch_count == 0 and cap.restart_count == 0
    assert cap.fast_seek_state() == "ready"


def test_end_target_still_returns_false(clip, caps):
    """set(count)는 지금처럼 리더를 띄우지 않고 (False, None) — 부품에도 가지 않음."""
    cap = caps(clip)
    fake = started(cap, FakeFetcher())
    assert plain_read(cap) == 0
    assert cap.set(POS, COUNT)
    assert cap.read() == (False, None)
    assert cap.isOpened() and cap.get(POS) == COUNT
    assert fake.requests == [] and cap.restart_count == 0


def test_stop_fast_seek_returns_to_off_path(clip, caps):
    """stop_fast_seek 뒤 = 부품 닫힘·상태 off·먼 이동은 지금 길(리더 재시작) — 위치·스트림은 그대로, 여러 번 불러도 됨."""
    cap = caps(clip)
    fake = started(cap, FakeFetcher())
    assert seek_read(cap, 100) == 100
    cap.stop_fast_seek()
    cap.stop_fast_seek()
    assert fake.closed and cap.fast_seek_state() == "off"
    assert cap.get(POS) == 101
    assert seek_read(cap, 30) == 30
    assert plain_read(cap) == 31
    assert fake.requests == [100] and cap.restart_count == 1


# ---------------------------------------------------------------- 실패: 그 요청은 지금 길로 정확히, 파일마다 한 번 크게

def test_fetch_failure_serves_exact_frame_by_old_path_and_warns_once(clip, caps, windows, capsys):
    cap = caps(clip)
    fake = started(cap, FakeFetcher())
    fake.error = SeekFetchError("150번 프레임이 2초 안에 오지 않았습니다")
    assert plain_read(cap) == 0
    assert seek_read(cap, 150) == 150
    assert cap.restart_count == 1
    assert fake.closed and cap.fast_seek_state() == "failed"
    shown = windows()
    assert len(shown) == 1
    assert mac_fast_seek.FAILURE_HEADLINE in shown[0] and clip in shown[0] and "2초 안에 오지 않았습니다" in shown[0]
    assert mac_fast_seek.ESCAPE_HINT in shown[0]
    err = capsys.readouterr().err
    assert f"[탐색] 빠른 탐색을 쓰지 못해 이 파일은 예전 방식으로 탐색합니다: {clip}" in err
    assert "Traceback" in err
    # 다음 먼 이동: 부품 호출 0, 창 0
    assert seek_read(cap, 40) == 40
    assert fake.requests == [150] and len(windows()) == 1
    # 같은 경로의 새 캡처: 부품을 만들지 않음
    again = caps(clip)
    again.start_fast_seek(make_fetcher=lambda: pytest.fail("실패한 파일에 부품을 다시 만듦"))
    assert again.fast_seek_state() == "off"
    assert seek_read(again, 150) == 150 and again.restart_count == 1


def test_after_failure_fetcher_is_closed_and_never_called_again(clip, caps, windows):
    """(Task 1 검토) 실패하면 부품을 닫고 그 파일에서는 다시 쓰지 않음 — 같은 n을 다시 달라도 한도를 또 붙잡지 않음."""
    cap = caps(clip)
    fake = started(cap, FakeFetcher())
    fake.error = SeekFetchError("가짜 한도 초과")
    assert seek_read(cap, 150) == 150
    assert seek_read(cap, 150) == 150
    assert seek_read(cap, 60) == 60
    assert fake.requests == [150] and fake.closed
    assert len(windows()) == 1


@pytest.mark.parametrize("error", [RuntimeError("부품 안의 뜻밖의 오류"), KeyError("없는 열쇠")])
def test_exception_in_fetcher_never_leaves_read(clip, caps, windows, capsys, error):
    """부품 안의 어떤 예외도 read 밖으로 나가지 않음 — 그 요청은 지금 길로 정확한 프레임, 기록에 트레이스백."""
    cap = caps(clip)
    fake = started(cap, FakeFetcher())
    fake.error = error
    assert seek_read(cap, 120) == 120
    assert plain_read(cap) == 121
    assert cap.fast_seek_state() == "failed" and fake.closed
    assert len(windows()) == 1
    err = capsys.readouterr().err
    assert type(error).__name__ in err and "Traceback" in err


def test_pending_to_failed_by_ready_timeout_warns_once(clip, caps, windows, capsys):
    """준비가 한도 안에 안 됨(부품 상태 failed) — fast_seek_state에서 실패로: 부품 닫힘·기록·창은 그 경로에 한 번
    (같은 파일의 두 캡처가 둘 다 실패해도 창 하나). 그 뒤 먼 이동은 지금 길.

    깨지는 변경: 실패 창을 매번."""
    cap = caps(clip)
    other = caps(clip)
    fake = started(cap, FakeFetcher(status="pending"))
    fake_other = started(other, FakeFetcher(status="pending"))
    assert seek_read(cap, 150) == 150 and cap.restart_count == 1
    for f in (fake, fake_other):
        f.status = "failed"
        f.reason = "AVPlayer 항목이 5초 안에 준비되지 않았습니다 (상태 unknown)"
    assert cap.fast_seek_state() == "failed"
    assert other.fast_seek_state() == "failed"
    assert fake.closed and fake_other.closed
    shown = windows()
    assert len(shown) == 1 and "5초 안에 준비되지 않았습니다" in shown[0]
    assert capsys.readouterr().err.count("[탐색] 빠른 탐색을 쓰지 못해") == 2
    assert seek_read(cap, 30) == 30 and cap.restart_count == 2
    assert fake.requests == [] and cap.fast_seek_state() == "failed"


def test_make_fetcher_failure_is_a_failure(clip, caps, windows, capsys):
    """부품을 만들다 예외 → 실패(기록·창 한 번)·상태 failed·read는 지금 길."""
    cap = caps(clip)

    def broken():
        raise RuntimeError("AVPlayer를 만들지 못함")
    cap.start_fast_seek(make_fetcher=broken)
    assert cap.fast_seek_state() == "failed"
    assert len(windows()) == 1
    assert "AVPlayer를 만들지 못함" in capsys.readouterr().err
    assert seek_read(cap, 150) == 150 and cap.restart_count == 1


def test_start_fast_seek_logs_and_skips_when_it_should(clip, caps, capsys, monkeypatch):
    """만들면 기록 한 줄 `[탐색] 빠른 탐색 부품을 만듦: <이름> (<ms>ms)`; 이미 있으면·닫힌 캡처면 아무것도 안 함;
    reader 정책 코덱(표에 없는 코덱 — Task 7부터 H.264는 mixed라 부품을 만듦)은 부품을 만들지 않고 기록 한 줄; 사유가 있으면 기록 한 줄."""
    cap = caps(clip)
    started(cap, FakeFetcher())
    assert "[탐색] 빠른 탐색 부품을 만듦: fs200.mov (" in capsys.readouterr().out
    cap.start_fast_seek(make_fetcher=lambda: pytest.fail("이미 있는데 또 만듦"))

    hevc = caps(clip)
    monkeypatch.setattr(hevc, "codec", "hevc")
    monkeypatch.setattr(hevc, "_policy", mac_fast_seek.policy_for("hevc"))
    hevc.start_fast_seek(make_fetcher=lambda: pytest.fail("reader 정책 코덱에 부품을 만듦"))
    assert "[탐색] 빠른 탐색 부품을 쓰지 않음 — hevc는 정책이 reader: fs200.mov" in capsys.readouterr().out
    assert hevc.fast_seek_state() == "off"

    odd = caps(clip)
    monkeypatch.setattr(mac_fast_seek, "fast_seek_ineligible_reason", lambda probe: "가짜 사유")
    odd.start_fast_seek(make_fetcher=lambda: pytest.fail("사유가 있는데 만듦"))
    assert "[탐색] 빠른 탐색 부품을 쓰지 않음 — 가짜 사유: fs200.mov" in capsys.readouterr().out

    closed = caps(clip)
    closed.release()
    closed.start_fast_seek(make_fetcher=lambda: pytest.fail("닫힌 캡처에 만듦"))
    assert closed.fast_seek_state() == "off"


def test_start_after_failure_logs_once_per_capture(clip, caps, capsys):
    """(끝 검토 B2) 앞서 실패한 파일이면 start_fast_seek는 부품을 만들지 않고 기록 한 줄 — 메뉴를 껐다 켜도 다시 시도하지 않는다는 것을;
    같은 캡처에서는 한 번, 다른 캡처(같은 파일을 다시 엶)에서는 다시 한 번."""
    mac_fast_seek.mark_failed(clip)
    line = "[탐색] 이 파일은 앞서 빠른 탐색에 실패해 이 창에서는 다시 쓰지 않음: fs200.mov"
    cap = caps(clip)
    capsys.readouterr()
    cap.start_fast_seek(make_fetcher=lambda: pytest.fail("실패한 파일에 부품을 만듦"))
    cap.stop_fast_seek()
    cap.start_fast_seek(make_fetcher=lambda: pytest.fail("실패한 파일에 부품을 만듦"))  # 메뉴를 껐다 켬
    assert capsys.readouterr().out.count(line) == 1
    other = caps(clip)
    other.start_fast_seek(make_fetcher=lambda: pytest.fail("실패한 파일에 부품을 만듦"))
    assert capsys.readouterr().out.count(line) == 1


def test_prep_thread_that_cannot_start_does_not_leave_read(clip, caps, capsys, monkeypatch):
    """(끝 검토 B1) 미리 띄우기 스레드를 띄우지 못해도(RuntimeError: can't start new thread) read는 프레임을 정상으로 내주고 기록 한 줄 +
    트레이스백, 예약은 지워짐(시작 못 한 표지가 남지 않음) — 이어 읽기는 지금 길(리더 재시작)."""
    cap = caps(clip)
    started(cap, FakeFetcher())

    def cannot_start(self):
        if self.name.startswith(PREP_THREAD):
            raise RuntimeError("can't start new thread")
        return real_start(self)
    real_start = threading.Thread.start
    monkeypatch.setattr(threading.Thread, "start", cannot_start)
    capsys.readouterr()
    assert seek_read(cap, 100) == 100
    err = capsys.readouterr().err
    assert "[탐색] 리더를 101번에 미리 띄울 스레드를 시작하지 못했습니다(미리 띄우기 없이 계속)" in err
    assert "RuntimeError: can't start new thread" in err and "Traceback" in err
    assert cap._prep_cancel is None
    monkeypatch.setattr(threading.Thread, "start", real_start)
    assert plain_read(cap) == 101 and plain_read(cap) == 102


# ---------------------------------------------------------------- 수명: 닫기·죽음·부품을 닫는 스레드

def test_release_closes_fetcher_and_prep(clip, caps):
    cap = caps(clip)
    fake = started(cap, FakeFetcher())
    assert seek_read(cap, 100) == 100  # 미리 띄우기 예약 (0.25초)
    assert prep_threads()
    cap.release()
    assert fake.closed
    assert wait_for(lambda: not prep_threads(), timeout=0.5)
    assert cap.restart_count == 0


def test_release_during_fetch(clip, caps):
    """부품이 꺼내는 동안 다른 스레드가 release → read는 예외 없이 (False, None)으로 끝나고, 부품은 그 read가 끝날 때 닫힘(부품을 만든 스레드에서)."""
    cap = caps(clip)
    fake = started(cap, FakeFetcher())
    fake.gate = threading.Event()

    def release_while_fetching():
        assert fake.entered.wait(WAIT_S)
        cap.release()
        assert not fake.closed  # 다른 스레드는 닫지 않음 — 표지만
        fake.gate.set()
    helper = threading.Thread(target=release_while_fetching)
    helper.start()
    assert cap.set(POS, 100)
    assert cap.read() == (False, None)
    helper.join(WAIT_S)
    assert fake.closed and fake.close_thread == threading.get_ident()
    assert not cap.isOpened()


def test_death_closes_fetcher(clip, caps, windows, monkeypatch):
    """리더가 도중에 죽으면 부품도 닫힘 (세션 → 부품 → 링)."""
    cap = caps(clip)
    fake = started(cap, FakeFetcher())
    assert plain_read(cap) == 0

    def broken(output):
        raise RuntimeError("가짜 디코드 실패")
    monkeypatch.setattr(mac_native_source, "_copy_next_sample", broken)
    for _ in range(mac_native_source.NATIVE_READAHEAD + 2):
        ok, _frame = cap.read()
        if not ok:
            break
    assert cap.is_dead
    assert fake.closed and cap.fast_seek_state() == "off"
    assert len(windows()) == 1  # 리더 죽음의 창 (빠른 탐색 실패 창은 없음)


def test_stop_from_another_thread_defers_close_to_the_fetchers_thread(clip, caps):
    """(Task 1 검토 — 부품을 닫는 스레드, 고른 것 (가)) 다른 스레드의 stop_fast_seek는 부품을 닫지 않고 떼어 놓기만 —
    그 뒤 부품을 더 쓰지 않음(먼 이동은 지금 길), 부품을 만든 스레드의 다음 호출(get)이 닫음."""
    cap = caps(clip)
    fake = started(cap, FakeFetcher())
    assert seek_read(cap, 100) == 100
    stopper = threading.Thread(target=cap.stop_fast_seek)
    stopper.start()
    stopper.join(WAIT_S)
    assert not fake.closed
    cap.get(POS)
    assert fake.closed and fake.close_thread == threading.get_ident()
    assert seek_read(cap, 30) == 30
    assert fake.requests == [100] and cap.fast_seek_state() == "off"


# ---------------------------------------------------------------- 진짜 부품 (AVPlayerBackend — 준비에 메인 런 루프)

@pytest.fixture(scope="session")
def real_clips(tmp_path_factory):
    folder = tmp_path_factory.mktemp("fast_seek_real")
    made = {}
    makers = {
        "prores200": (".mov", lambda p: prores_clips.make_numbered_clip(p, count=200, color="bt709"), 200),
        "h264_gop250_23976": (".mp4", lambda p: prores_clips.make_numbered_h264(p, count=120, gop=250, fps="24000/1001"), 120),
        "late_prores": (".mov", lambda p: prores_clips.make_late_start(p, 0.5), 120),
    }

    def get(name):
        if name not in made:
            suffix, make, count = makers[name]
            path = str(folder / (name + suffix))
            make(path)
            made[name] = (path, count)
        return made[name]
    return get


def spin(seconds=0.01):
    Foundation.NSRunLoop.currentRunLoop().runUntilDate_(Foundation.NSDate.dateWithTimeIntervalSinceNow_(seconds))


@pytest.mark.parametrize("name, uses_fetcher", [("prores200", True), ("h264_gop250_23976", True), ("late_prores", True)])
def test_real_drag_then_play_numbers(real_clips, caps, name, uses_fetcher):
    """진짜 부품: 먼 이동 40 + ← 20, 그 사이 이어 읽기 10장씩 3번 — 모든 번호 = 기대(그린 번호), 이어 읽기 중 fetch_count 증가 0.
    첫 요청은 0이 아닌 번호(늦게 시작하는 클립 — 리더가 0번을 읽기 전에 부품이 먼저). H.264는 Task 7부터 정책이 mixed라 부품도 씀
    (섞기의 뒤로·방향 바꾸기 번호는 test_native_fast_seek_mixed.test_real_mixed_drag_numbers)."""
    import random

    path, count = real_clips(name)
    cap = caps(path)
    cap.start_fast_seek()
    while cap.fast_seek_state() == "pending":
        spin()
    assert cap.fast_seek_state() == ("ready" if uses_fetcher else "off")
    rng = random.Random(20261204)
    wrong = []

    def check(expected, got):
        if expected != got:
            wrong.append((expected, got))

    def plays():
        before = cap.fetch_count
        start = int(cap.get(POS))
        for k in range(10):
            ok, frame = cap.read()
            assert ok
            check(start + k, number_of(frame))
        assert cap.fetch_count == before, "이어 읽기 중에 부품을 씀"

    for k in range(40):
        n = rng.randrange(1, count - 12)
        check(n, seek_read(cap, n))
        if k in (12, 25, 39):
            plays()
    check(count // 2 + 20, seek_read(cap, count // 2 + 20))
    for _ in range(20):
        n = int(cap.get(POS)) - 2
        check(n, seek_read(cap, n))
    assert wrong == []
    if uses_fetcher:
        assert cap.fetch_count > 0
    else:
        assert cap.fetch_count == 0
