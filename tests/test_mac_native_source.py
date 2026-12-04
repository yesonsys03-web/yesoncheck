"""네이티브(VideoToolbox) 캡처 (yesoncheck/mac_native_source.py): 실제 AVAssetReader로 클립 공장(tests/prores_clips.py)의 320×180
클립을 읽는다 (mock 없음 — 오류 창 호출과 멈춤 시험의 copyNextSampleBuffer 자리만 바꿔치기). 게이트(ProRes·HDR 등 — mac_native_gate)는 거치지 않는다 —
게이트는 플레이어가 보고(Task 14), 캡처는 받은 파일을 그대로 읽는다.

정답은 늘 프레임에 그려 넣은 번호(frame_number)와 ffmpeg 파이프 명령의 bgr24(prores_clips.pipe_frames — 색 기준; cv2는 색 태그를
무시해 기준이 못 됨)이다. 어느 탐색 경로를 탔는지는 시간이 아니라 restart_count(리더를 새로 띄운 횟수)로 본다.
내부(`cap._session` — 리더·읽기 스레드, `mac_native_source._pyobjc`·`_start_reader`·`_copy_next_sample`)는 수명·소유 계약 단언에만
들여다본다. 오류 창은 `error_window.show_window`를 바꿔치기해 기록한다 (mac_native_source가 movie_pipe_source의 전달자를 거쳐 그
모듈에서 이 이름을 읽으므로 그 모듈에서 바꾼다 — CLAUDE.md 바꿔치기 규칙).

PyObjC(AVFoundation)가 없는 환경(Windows CI·Mac lock을 설치하지 않은 환경)에서는 모듈 전체를 건너뛴다.
"""

import ctypes
import dataclasses
import gc
import math
import os
import random
import re
import threading
import time
import weakref
from fractions import Fraction
from types import SimpleNamespace

import pytest

AVFoundation = pytest.importorskip("AVFoundation", reason="PyObjC 없음 — 네이티브 캡처 시험은 Mac lock을 설치한 환경(두 Mac CI job)에서")

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from tests import prores_clips  # noqa: E402
from yesoncheck import error_window, file_change, mac_color, mac_colorsync, mac_native_source  # noqa: E402
from yesoncheck.frame_handles import native_surface_of, whole_surface_handle  # noqa: E402
from yesoncheck.mac_native_gate import native_ineligible_reason  # noqa: E402
from yesoncheck.mac_native_source import (  # noqa: E402
    NATIVE_FAILURE_HEADLINE, NATIVE_KEEP_BEHIND, NATIVE_LOG_PREFIX, NATIVE_READ_TIMEOUT_S, NATIVE_READAHEAD,
    NATIVE_READER_THREAD, NATIVE_SEEK_FORWARD_MAX, NativeCaptureError, NativeVTCapture, open_native_capture,
)
from yesoncheck.movie_pipe_source import probe_movie  # noqa: E402

NATIVE_ESCAPE_HINT = ("탈출구(네이티브 재생을 끄고 ffmpeg 파이프로 엶): Settings → 재생 디코더 (Mac) → ffmpeg (예전 방식) — "
                      "또는 환경 변수 YESONCHECK_MAC_NATIVE=off (그 실행만)")  # 한국어 화면의 글 — native_escape_hint()
NATIVE_ESCAPE_HINT_H264 = ("탈출구(네이티브 재생을 끄고 예전 방식(OpenCV)으로 엶): Settings → QuickTime과 같은 색 (Mac) 끄기 또는 "
                           "Settings → 재생 디코더 (Mac) → ffmpeg (예전 방식) — 또는 환경 변수 YESONCHECK_MAC_NATIVE=off (그 실행만)")

POS = cv2.CAP_PROP_POS_FRAMES
COLOR_TOLERANCE = 4  # 사용자 허용 폭 (스펙 — 4:4:4는 Stage 0 실측 최대 1)
WAIT_S = 10  # 읽기 스레드가 끝나기를 기다리는 한도 (보통 수 ms)
STACK_MARK = "읽던 곳 (가장 최근 호출이 마지막):"  # 죽음 기록의 호출 스택 머리 — 트레이스백이 한 번 찍혔는지 셈
# 300장 동안 본 서로 다른 IOSurface 수의 상한 (Ruling 13): 샘플이 새면 VT 풀이 표면을 돌려받지 못해 장마다 새 표면(300),
# 고치면 선읽기 + 링 + 손에 든 장 근처(Intel 실측 12~13)에서 돌려 씀
DISTINCT_SURFACES_MAX = 2 * (NATIVE_READAHEAD + NATIVE_KEEP_BEHIND) + 8
assert DISTINCT_SURFACES_MAX == 32


# ---------------------------------------------------------------- 클립 (session: 인코딩 반복 방지)

@pytest.fixture(scope="session")
def clip30(tmp_path_factory):
    """번호 클립 30장 24fps, 4:4:4 HQ, bt709 태그 (이름 n.mov — 기록 줄 시험이 이름을 봄)."""
    path = str(tmp_path_factory.mktemp("native30") / "n.mov")
    prores_clips.make_numbered_clip(path, count=30, color="bt709")
    return path


@pytest.fixture(scope="session")
def clip60(tmp_path_factory):
    """번호 클립 60장 — 탐색·재시작 시험 (링 8장·앞으로 24장 규칙이 여러 번 돌 만큼)."""
    path = str(tmp_path_factory.mktemp("native60") / "n60.mov")
    prores_clips.make_numbered_clip(path, count=60, color="bt709")
    return path


@pytest.fixture(scope="session")
def clip200(tmp_path_factory):
    """번호 클립 200장(공장 최대) — 300장 읽기 누수 시험 (200장 + 처음으로 돌아가 100장)."""
    path = str(tmp_path_factory.mktemp("native200") / "n200.mov")
    prores_clips.make_numbered_clip(path, count=200, color="bt709")
    return path


@pytest.fixture(scope="session")
def chroma444(tmp_path_factory):
    """유채색 4444(ap4h) bt709 24장 — 4:4:4의 색 경로 (4:2:2도 게이트를 통과하지만 VideoToolbox는 빠진 색차를 보간하고 파이프는
    복사해 색 가장자리가 달라지므로 파이프 bgr24 기준의 색 시험은 4:4:4만)."""
    path = str(tmp_path_factory.mktemp("native_chroma") / "chroma_4444.mov")
    prores_clips.make_chroma_clip(path, count=24, profile="4", pix_fmt="yuv444p10le", color="bt709")
    return path


@pytest.fixture(scope="session")
def alpha_clip(tmp_path_factory):
    """유채색 4444 알파 bt709 24장 — 왼쪽 절반 알파 0(색은 그대로), 오른쪽 절반 알파 최대."""
    path = str(tmp_path_factory.mktemp("native_alpha") / "alpha_4444.mov")
    prores_clips.make_chroma_clip(path, count=24, alpha=True, color="bt709")
    return path


class _Shown(list):
    """windows 픽스처의 기록: 오류 창은 이 목록 자체에, 알림 창(error_window.show_notice)은 notices에."""

    def __init__(self):
        super().__init__()
        self.notices = []


@pytest.fixture
def windows(monkeypatch, qapp):
    """오류 창(error_window.show_window)을 띄우지 않고 글로 기록. 끝날 때 남은 Qt 이벤트를 비워 진짜 창이 뜨지 않게.
    알림 창(error_window.show_notice — 연 뒤 다시 쓰인 파일의 도중 실패)도 여기서 함께 막아 `.notices`에 (글, 자세히)로 모음."""
    shown = _Shown()
    monkeypatch.setattr(error_window, "show_window", lambda text: shown.append(text))
    monkeypatch.setattr(error_window, "show_notice", lambda text, details: shown.notices.append(SimpleNamespace(text=text, details=details)))
    yield shown
    qapp.processEvents()


@pytest.fixture
def notices(windows):
    """알림 창의 기록 (windows 픽스처가 막고 모은 것)."""
    return windows.notices


# ---------------------------------------------------------------- 도구

def open_capture(path, **probe_changes):
    probe = probe_movie(path)
    if probe_changes:
        probe = dataclasses.replace(probe, **probe_changes)
    return NativeVTCapture(path, probe)


def number_of(frame):
    """프레임의 손잡이 번호와 그림 번호가 같은지 보고 그 번호."""
    index = native_surface_of(frame).index
    assert prores_clips.frame_number(frame[..., :3]) == index
    return index


def read_until_false(cap):
    frames = []
    while True:
        ok, frame = cap.read()
        if not ok:
            assert frame is None
            return frames
        frames.append(frame)


def seek_read(cap, n):
    """set(n) 뒤 read → 프레임 번호 (손잡이 번호 = 그림 번호 단언)."""
    assert cap.set(POS, n)
    ok, frame = cap.read()
    assert ok, f"{n}번 프레임을 읽지 못했습니다"
    return number_of(frame)


def reader_threads():
    return [t for t in threading.enumerate() if t.name.startswith(NATIVE_READER_THREAD)]


def wait_for(condition, timeout=WAIT_S):
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            return False
        time.sleep(0.01)
    return True


def assert_dead(cap):
    assert cap.is_dead and not cap.isOpened()
    assert cap.read() == (False, None)
    assert cap.get(cv2.CAP_PROP_FRAME_COUNT) == 0.0 and cap.get(POS) == 0.0
    assert cap.set(POS, 0) is False


def max_color_diff(frames, reference):
    assert len(frames) == len(reference)
    return max(int(np.abs(f[..., :3].astype(np.int16) - r.astype(np.int16)).max()) for f, r in zip(frames, reference))


_IOSURFACE = ctypes.CDLL("/System/Library/Frameworks/IOSurface.framework/IOSurface")
_IOSURFACE.IOSurfaceGetID.restype = ctypes.c_uint32
_IOSURFACE.IOSurfaceGetID.argtypes = [ctypes.c_void_p]


def surface_id(frame):
    """프레임 표면의 IOSurface ID (프레임이 살아 있는 동안만 불러야 함 — 손잡이의 포인터)."""
    return _IOSURFACE.IOSurfaceGetID(native_surface_of(frame).iosurface)


# ---------------------------------------------------------------- 순차 읽기 · 번호 · 색

def test_read_sequence_matches_pipe_numbers_and_colors(clip30):
    """깨지는 변경: PTS → 번호 계산이 어긋남(트랙 시작을 빼지 않음·속도를 거꾸로 곱함) / 손잡이 번호 대신 받은 순서를 씀 /
    BGRA가 아닌 출력 형식(색 채널 순서)·행 여백을 무시한 reshape — 번호와 파이프 대비 색이 어긋남. 끝에서 pos가 30이 아님."""
    cap = NativeVTCapture(clip30, probe_movie(clip30))
    pipe = prores_clips.pipe_frames(clip30)
    got, frames = [], []
    try:
        while True:
            ok, f = cap.read()
            if not ok:
                break
            assert native_surface_of(f) is not None and f.shape == (180, 320, 4) and f.dtype == np.uint8
            got.append((native_surface_of(f).index, prores_clips.frame_number(f[..., :3])))
            frames.append(f)
        assert got == [(i, i) for i in range(30)] and cap.get(POS) == 30
        assert max_color_diff(frames, pipe) <= COLOR_TOLERANCE
    finally:
        cap.release()


@pytest.mark.parametrize("clip_name", ["chroma444", "alpha_clip"])
def test_colors_within_4_of_pipe(clip_name, request):
    """깨지는 변경: 출력 설정이 32BGRA가 아님(RGBA·ARGB면 채널이 섞임) / [..., :3]이 BGR이 아님 / 알파 클립을 premultiplied로
    받음(알파 0 쪽이 검정) — 유채색 4:4:4·알파 클립의 BGR이 ffmpeg 파이프 bgr24와 ±4를 넘게 다름."""
    clip = request.getfixturevalue(clip_name)
    cap = NativeVTCapture(clip, probe_movie(clip))
    try:
        frames = read_until_false(cap)
        assert max_color_diff(frames, prores_clips.pipe_frames(clip)) <= COLOR_TOLERANCE
    finally:
        cap.release()


def test_alpha_clip_draws_opaque_or_is_ineligible(alpha_clip):
    """알파 클립(왼쪽 절반 알파 0): VideoToolbox BGRA가 straight(Stage 0)라 알파를 무시하고 불투명하게 그리면 파이프와 같은 그림 —
    그래서 게이트는 알파 4:4:4를 받는다(크기·크로마 조건이 없고 HDR만 거름). 깨지는 변경: 출력이 premultiplied로 바뀜(알파 0 아래 BGR이 0) —
    그때는 이 시험이 실패하고 게이트가 알파를 음성으로 돌려야 한다."""
    probe = probe_movie(alpha_clip)
    assert probe.pix_fmt.startswith("yuva444p")
    assert native_ineligible_reason(probe) is None  # (이 클립은 4K가 아니어도 통과 — 알파 클립이 게이트 밖으로 밀리지 않음)
    cap = NativeVTCapture(alpha_clip, probe)
    try:
        frames = read_until_false(cap)
    finally:
        cap.release()
    half = probe.width // 2
    pipe = prores_clips.pipe_frames(alpha_clip)
    for frame, reference in zip(frames, pipe):
        transparent = frame[:, :half, :3]
        assert transparent.mean() > 50  # 검정(premultiplied)으로 지워지지 않음
        assert int(np.abs(transparent.astype(np.int16) - reference[:, :half].astype(np.int16)).max()) <= COLOR_TOLERANCE
    assert len(frames) == len(pipe) == 24


def test_frames_are_whole_surface_handles(clip30):
    """깨지는 변경: 쓰기 가능한 memoryview로 감쌈(읽기 잠금 버퍼에 쓸 수 있게 됨) / 링에서 내줄 때 조각·복사본을 줌 / wrap_native에
    (높이, bytesPerRow) 전체가 아닌 뷰를 넘김 — GPU 쪽이 whole_surface_handle로 표면을 꺼내지 못함."""
    cap = NativeVTCapture(clip30, probe_movie(clip30))
    try:
        frames = [cap.read()[1] for _ in range(5)]
        frames.append(cap.read()[1] if cap.set(POS, 2) else None)  # 링에서 내준 프레임도
        for frame in frames:
            handle = whole_surface_handle(frame)
            assert handle is not None and handle is native_surface_of(frame)
            assert frame.flags.writeable is False
            with pytest.raises(ValueError):
                frame[0, 0, 0] = 1
        assert native_surface_of(frames[-1]).index == 2 and frames[-1] is frames[2]  # 링은 같은 프레임 그대로 (복사 없음)
    finally:
        cap.release()


# ---------------------------------------------------------------- 탐색

def test_seek_rules(clip60):
    """깨지는 변경: 링(8장)을 보지 않고 재시작 / 앞으로 24장 이내를 버리지 않고 재시작 / 먼 탐색에서 재시작하지 않고 끝까지 버림 /
    뒤로 재시작이 목표에서 바로 시작(미리 채우기 없음 — ←마다 재시작) / 앞으로 재시작도 미리 채움 / 링을 재시작에서 비우지 않음."""
    cap = NativeVTCapture(clip60, probe_movie(clip60))
    try:
        assert [number_of(cap.read()[1]) for _ in range(20)] == list(range(20))  # 스트림 20, 링 12..19
        assert cap.restart_count == 0
        assert seek_read(cap, 15) == 15 and cap.restart_count == 0  # 링 안 ←
        assert [number_of(cap.read()[1]) for _ in range(6)] == [16, 17, 18, 19, 20, 21]  # 링의 나머지 → 스트림으로 이어짐
        assert cap.restart_count == 0
        assert seek_read(cap, 22 + NATIVE_SEEK_FORWARD_MAX) == 46 and cap.restart_count == 0  # 앞으로 24장 — 버리기
        assert seek_read(cap, 30) == 30 and cap.restart_count == 1  # 링(39..46) 밖 ← — 재시작, 22부터 미리 채움
        for n in range(29, 30 - NATIVE_KEEP_BEHIND, -1):  # 이어지는 ← 7번은 링에서
            assert seek_read(cap, n) == n
        assert cap.restart_count == 1
        assert seek_read(cap, 30 - NATIVE_KEEP_BEHIND) == 22 and cap.restart_count == 2  # 8번째 ← 에 다음 재시작
        assert seek_read(cap, 50) == 50 and cap.restart_count == 3  # 먼 앞(28장) — 재시작, 미리 채우지 않음
        assert seek_read(cap, 49) == 49 and cap.restart_count == 4  # 그래서 바로 ← 는 재시작
        assert seek_read(cap, 3) == 3 and cap.restart_count == 5  # 0에서 자른 미리 채우기
        assert [seek_read(cap, n) for n in (2, 1, 0)] == [2, 1, 0] and cap.restart_count == 5
        assert [number_of(cap.read()[1]) for _ in range(5)] == [1, 2, 3, 4, 5] and cap.restart_count == 5
    finally:
        cap.release()


def test_backward_step_restarts_once_per_8(clip60):
    """뒤로 한 칸씩(set(n-1)·read) — 8번에 한 번만 재시작 (Ruling 11 ①, 파이프의 '뒤로 재시작 미리 채우기'와 같은 규칙: 착지 뒤
    링은 목표−7..목표). 깨지는 변경: 미리 채우는 장수가 KEEP_BEHIND가 아님 / 미리 채운 장을 링에 넣지 않음 / 링 FIFO가 8장이 아님."""
    cap = NativeVTCapture(clip60, probe_movie(clip60))
    try:
        assert len(read_until_false(cap)) == 60
        position, restarts = 59, []
        while position > 0:
            before = cap.restart_count
            assert seek_read(cap, position - 1) == position - 1
            position -= 1
            if cap.restart_count != before:
                restarts.append(position)
        assert restarts == [51, 43, 35, 27, 19, 11, 3]  # 52..59가 링이라 51부터 8장마다
        for start in range(0, 56, NATIVE_KEEP_BEHIND):  # 어느 8칸 묶음이든 +1 이하
            assert sum(start <= r < start + NATIVE_KEEP_BEHIND for r in restarts) <= 1
    finally:
        cap.release()


def test_rapid_restarts_do_not_kill_capture(clip60, capsys):
    """리더를 연달아 새로 띄워도(재시작 연타 — M1에서 -11821 Cannot Decode로 죽었던 상황, Ruling 11 ②) 캡처가 살아 있고 번호가
    정확하다. 깨지는 변경: 재시작 때 옛 리더를 cancelReading하지 않거나 옛 큐·리더 참조를 쥔 채 새 리더를 띄움(리더 churn) / 재시작
    착지 번호 단언이 빠짐. 1초에 10번 뒤로 한 칸(파일 끝 → 처음) + 쉬지 않고 먼 점프 120번."""
    cap = NativeVTCapture(clip60, probe_movie(clip60))
    try:
        assert len(read_until_false(cap)) == 60
        for n in range(59, -1, -1):
            assert seek_read(cap, n) == n
            time.sleep(0.1)
        rng = np.random.default_rng(11)
        before = cap.restart_count
        for jump in range(120):  # 앞쪽 [0, 15) ↔ 뒤쪽 [45, 60) 번갈아 — 앞으로는 24장 넘게, 뒤로는 링 밖이라 늘 재시작
            target = int(rng.integers(45, 60)) if jump % 2 == 0 else int(rng.integers(0, 15))
            assert seek_read(cap, target) == target
        assert cap.isOpened() and not cap.is_dead
        assert cap.restart_count - before == 120
        err = capsys.readouterr().err
        assert NATIVE_FAILURE_HEADLINE not in err
    finally:
        cap.release()


class _RecordingReader:
    """AVAssetReader·출력 대역 — 진짜 객체에 그대로 넘기되 cancelReading을 부른 스레드와 그때 copyNextSampleBuffer가 진행 중이었는지
    적는다. 복사는 진짜 호출 앞에서 잠깐 쉬어(진행 중 표지를 세운 채) 재시작이 그 틈에 겹치게 만든다 — 진짜 복사 전이라 옛 코드도
    여기서는 죽지 않고(취소된 리더의 복사는 None) 겹침만 기록된다."""

    def __init__(self, real, log, copying):
        self._real, self._log, self._copying = real, log, copying

    def __getattr__(self, name):
        return getattr(self._real, name)

    def cancelReading(self):  # noqa: N802 (AVFoundation 이름)
        self._log.append(SimpleNamespace(thread=threading.current_thread().name, during_copy=bool(self._copying)))
        return self._real.cancelReading()

    def copyNextSampleBuffer(self):  # noqa: N802
        self._copying.append(1)
        try:
            time.sleep(0.005)
            return self._real.copyNextSampleBuffer()
        finally:
            self._copying.pop()


def test_reader_is_cancelled_only_by_its_own_thread(clip60, monkeypatch):
    """리더를 만든 뒤로는 읽기 스레드만 그 리더를 만진다: cancelReading은 읽기 스레드가 하던 복사를 마친 뒤 스스로 하고, 재시작은 옛 읽기
    스레드가 리더를 놓고 끝난 뒤에야 새 리더를 만든다(Ruling 11 ② — 두 리더가 겹쳐 돌지 않음). 다른 스레드(재시작·release·죽음)가
    cancelReading하면 copyNextSampleBuffer 안의 읽기 스레드가 AVFoundation 안에서 죽는다(이 Mac 실측 SIGSEGV — 재시작 연타 2,000번에서
    확률적으로). 깨지는 변경: stop()이 그 자리에서 cancelReading / 재시작이 옛 읽기 스레드를 기다리지 않고 새 리더를 띄움."""
    sessions, old_closed_at_start, log = [], [], []
    real_init, real_start = mac_native_source._ReaderSession.__init__, mac_native_source._start_reader

    def recording_init(self, *args):
        sessions.append(self)
        real_init(self, *args)

    def recording_start(fw, movie, start_index):
        old_closed_at_start.append(all(s.closed.is_set() for s in sessions[:-1]))  # 옛 세션의 읽기 스레드는 다 끝났나
        reader, output = real_start(fw, movie, start_index)
        copying = []  # 이 리더의 복사 진행 표지 (리더·출력 대역이 같이 봄)
        return _RecordingReader(reader, log, copying), _RecordingReader(output, log, copying)

    monkeypatch.setattr(mac_native_source._ReaderSession, "__init__", recording_init)
    monkeypatch.setattr(mac_native_source, "_start_reader", recording_start)
    cap = NativeVTCapture(clip60, probe_movie(clip60))
    try:
        for jump in range(40):  # 큐를 채우는 도중(복사 중)에 곧바로 다음 재시작
            target = 50 if jump % 2 == 0 else 5
            assert seek_read(cap, target) == target
        assert cap.restart_count == 40
    finally:
        cap.release()
    assert wait_for(lambda: all(s.closed.is_set() for s in sessions))
    assert len(old_closed_at_start) == 41 and all(old_closed_at_start)
    assert log, "cancelReading이 한 번도 불리지 않음"
    wrong = [entry for entry in log if not entry.thread.startswith(NATIVE_READER_THREAD) or entry.during_copy]
    assert not wrong, wrong


def test_index_gap_dies(clip30, monkeypatch, qapp, windows, capsys):
    """PTS에서 계산한 번호가 기대 번호(+1씩, 빈틈 없음)와 다르면 죽음 — 번호를 믿을 수 없는 프레임을 내주지 않음.
    깨지는 변경: 받은 순서로 번호를 매김(번호 검사 없음) / 빈틈을 건너뛰고 계속 감."""
    real = mac_native_source._frame_index

    def skipping(*args):
        index = real(*args)
        return index + 1 if index >= 10 else index  # 10번부터 한 칸 밀림 = 10번이 빠진 것처럼

    monkeypatch.setattr(mac_native_source, "_frame_index", skipping)
    cap = NativeVTCapture(clip30, probe_movie(clip30))
    try:
        frames = read_until_false(cap)
        assert [number_of(f) for f in frames] == list(range(10))
        assert_dead(cap)
        err = capsys.readouterr().err
        assert err.count(NATIVE_FAILURE_HEADLINE) == 1 and "번호" in err
        qapp.processEvents()
        assert len(windows) == 1
    finally:
        cap.release()


def test_frame_index_is_exact_over_10000_frames_at_23976():
    """번호 = round((PTS − 트랙 시작) × r)을 CMTime 분수 그대로(Fraction) 계산 — 23.976fps(24000/1001)에서 1만 장이 어긋나지 않음,
    시간 단위가 600·2997이라 PTS가 반올림된 파일(프레임마다 ±0.5틱)도. 깨지는 변경: 반올림 대신 버림(int — 반올림으로 앞당겨진
    PTS가 앞 번호로 감) / 트랙 시작을 빼지 않음 / 속도를 r이 아니라 1/r로 곱함."""
    rate = Fraction(24000, 1001)
    for timescale in (24000, 600, 2997):
        start_value = 7 * timescale  # 트랙이 7초에서 시작
        for i in range(10_000):
            exact = Fraction(i) / rate * timescale
            value = start_value + math.floor(exact + Fraction(1, 2))  # 파일이 시간 단위로 반올림해 둔 PTS
            assert mac_native_source._frame_index(value, timescale, Fraction(start_value, timescale), rate) == i


# ---------------------------------------------------------------- 끝 · 실패

def test_eof_invariants_and_get(clip30):
    """cv2 의미: FRAME_COUNT·FPS(float(avg))·크기는 probe 값, 끝에서 (False, None)이고 pos 그대로·열린 채, 끝 뒤 탐색도 됨, set은
    0~count로 자름. 깨지는 변경: 끝을 죽음으로 처리 / 끝에서 pos를 올림 / get이 AVFoundation 값(nominalFrameRate)을 씀 / set(count)
    뒤 read가 리더를 끝 너머로 띄움."""
    probe = probe_movie(clip30)
    cap = NativeVTCapture(clip30, probe)
    try:
        assert cap.get(cv2.CAP_PROP_FRAME_COUNT) == 30.0 and cap.get(cv2.CAP_PROP_FPS) == float(probe.avg) == 24.0
        assert (cap.get(cv2.CAP_PROP_FRAME_WIDTH), cap.get(cv2.CAP_PROP_FRAME_HEIGHT)) == (320.0, 180.0)
        assert cap.get(POS) == 0.0 and cap.get(cv2.CAP_PROP_BRIGHTNESS) == 0.0
        assert len(read_until_false(cap)) == 30
        for _ in range(2):
            assert cap.read() == (False, None) and cap.get(POS) == 30.0
        assert cap.isOpened() and not cap.is_dead
        assert seek_read(cap, 29) == 29 and cap.read() == (False, None)  # 링에서 마지막 장, 다시 끝
        assert cap.set(POS, 30) and cap.get(POS) == 30.0 and cap.read() == (False, None)
        restarts = cap.restart_count
        assert cap.set(POS, 0) and cap.get(POS) == 0.0  # 지연 — 아직 이동하지 않음
        assert cap.restart_count == restarts
        assert number_of(cap.read()[1]) == 0 and cap.restart_count == restarts + 1
        assert cap.set(POS, -3) and cap.get(POS) == 0.0
        assert cap.set(POS, 35) and cap.get(POS) == 30.0
        assert cap.set(POS, float("nan")) and cap.get(POS) == 0.0
        assert cap.set(POS, 7.9) and cap.get(POS) == 7.0
        assert cap.set(cv2.CAP_PROP_FPS, 10) is False
        assert number_of(cap.read()[1]) == 7
    finally:
        cap.release()
    assert not cap.isOpened() and not cap.is_dead
    assert cap.read() == (False, None) and cap.get(cv2.CAP_PROP_FPS) == 0.0 and cap.set(POS, 0) is False


@pytest.mark.parametrize("claimed, delivered", [(40, 30), (20, 20)], ids=["file_shorter_than_claimed", "file_longer_than_claimed"])
def test_short_file_is_failure_not_eof(clip30, claimed, delivered, qapp, windows, capsys):
    """EOF 불변식 (Ruling 11 ③): 받은 장 수가 nb_frames와 같을 때만 끝 — 리더가 일찍 끝나면(파일이 probe보다 짧음) 조용한 EOF가
    아니라 죽음 + 기록 1회 + 창 1회, 넘쳐도(파일이 더 김) 죽음. 깨지는 변경: 리더의 끝(None)을 그대로 EOF로 처리 / 넘친 프레임을 내줌."""
    cap = open_capture(clip30, nb_frames=claimed)
    try:
        frames = read_until_false(cap)
        assert [number_of(f) for f in frames] == list(range(delivered))
        assert_dead(cap)
        err = capsys.readouterr().err
        assert err.count(NATIVE_FAILURE_HEADLINE) == 1 and err.count(STACK_MARK) == 1
        assert f"프레임 수 {claimed}" in err and clip30 in err
        assert windows == []  # 창은 Qt 루프로 미룸
        qapp.processEvents()
        assert len(windows) == 1 and f"프레임 수 {claimed}" in windows[0]
        assert windows[0].rstrip().endswith("\n" + NATIVE_ESCAPE_HINT)
    finally:
        cap.release()


def rewritten_clip(tmp_path, count=23):
    """시험이 덮어쓸 수 있는 자기만의 클립 (보고된 영상처럼 23장, 23.976fps)."""
    path = str(tmp_path / "shot.mov")
    prores_clips.make_numbered_clip(path, count=count, fps="24000/1001")
    return path


def test_a_file_rewritten_while_open_is_explained_in_plain_words(tmp_path, qapp, windows, notices, capsys):
    """열어 둔 영상이 다시 렌더링되면(여기서는 다시 쓰기 시작한 직후의 빈 파일): 긴 오류 창 대신 알림 창 — 본문은 쉬운 말뿐(무슨 일인지:
    연 뒤에 파일이 다시 쓰였음, 할 일: 렌더가 끝난 뒤 다시 열기), 기술적인 원인·호출 스택은 '자세히'와 기록에 그대로. 디코더를 바꿔도
    소용없는 일이라 탈출구 안내는 붙이지 않음. 사용자 보고(2026-11-26)의 글 '리더가 N번 프레임 앞에서 끝났습니다 … 0장을 준 뒤'가 이 경우.
    기술적인 원인 글은 실행마다 다를 수 있어(이 Mac 40번: 38번은 그 글, 2번은 AVAssetReader의 -11880 Invalid sample cursor) 글의
    내용이 아니라 '자세히와 기록에 같은 원인이 있음'만 봄 — 알림 창은 40번 모두 같았음."""
    path = rewritten_clip(tmp_path)
    cap = open_capture(path)
    try:
        assert len(read_until_false(cap)) == 23  # 열어서 끝까지 재생함
        assert windows == [] and notices == [] and NATIVE_FAILURE_HEADLINE not in capsys.readouterr().err
        open(path, "wb").close()  # 렌더가 같은 이름으로 다시 쓰기 시작함

        cap.set(POS, 5)  # 휠로 프레임을 옮김
        assert cap.read() == (False, None)
        assert_dead(cap)

        err = capsys.readouterr().err
        assert err.count(file_change.REWRITTEN_HEADLINE) == 1 and err.count(NATIVE_FAILURE_HEADLINE) == 1  # 기록에는 둘 다
        assert f"{NATIVE_LOG_PREFIX} {file_change.REWRITTEN_HEADLINE}" in err  # 기록의 머리는 이 캡처의 것
        assert (err.index(file_change.REWRITTEN_HEADLINE) < err.index(file_change.TECHNICAL_HEADER)
                < err.index(NATIVE_FAILURE_HEADLINE))  # 쉬운 말이 먼저
        assert err.count(STACK_MARK) == 1
        assert notices == []  # 창은 read 안이 아니라 Qt 루프에서
        qapp.processEvents()
        assert windows == [] and len(notices) == 1  # 오류 창이 아니라 알림 창 하나
        notice = notices[0]
        assert notice.text.startswith(f"{file_change.REWRITTEN_HEADLINE}\n{file_change.REWRITTEN_ADVICE}\n")
        assert f"파일: {path}" in notice.text and "바뀐 것: 크기 " in notice.text and "→ 0바이트" in notice.text
        for technical_word in (NATIVE_FAILURE_HEADLINE, "리더가", STACK_MARK, "VideoToolbox"):  # 본문에는 기술 글이 없음
            assert technical_word not in notice.text
        assert notice.details.startswith(f"{NATIVE_FAILURE_HEADLINE}.\n원인: ")
        reason = notice.details.splitlines()[1]
        assert len(reason) > len("원인: ") and reason in err and notice.details.count(STACK_MARK) == 1
        assert NATIVE_ESCAPE_HINT not in notice.text + notice.details
    finally:
        cap.release()


def test_a_file_that_is_gone_while_open_is_explained_too(tmp_path, qapp, windows, notices, capsys):
    """지웠다 다시 만드는 렌더: 실패한 때 파일이 없으면 그것도 '다시 쓰였음'으로 알림."""
    path = rewritten_clip(tmp_path)
    cap = open_capture(path)
    try:
        assert len(read_until_false(cap)) == 23
        os.remove(path)
        cap._die("시험이 낸 실패")

        qapp.processEvents()
        assert windows == [] and len(notices) == 1 and notices[0].text.startswith(file_change.REWRITTEN_HEADLINE)
        assert "바뀐 것: 지금은 파일이 없습니다" in notices[0].text and "시험이 낸 실패" in notices[0].details
    finally:
        cap.release()


def test_a_failure_while_the_file_cannot_be_checked_keeps_the_technical_notice(tmp_path, qapp, windows, notices, capsys, monkeypatch):
    """실패한 때 파일을 확인하지 못하면(NAS 연결 끊김·권한) '다시 쓰였다'고 하지 않음 — 원래 글 그대로, 확인하지 못한 사유는 기록에.
    읽는 중(read 안)이라 예외를 내지 않음."""
    path = rewritten_clip(tmp_path)
    cap = open_capture(path)
    try:
        def refused(target):
            raise PermissionError(13, "Permission denied", target)

        monkeypatch.setattr(file_change, "stamp", refused)  # 연 뒤로는 파일을 확인할 수 없음
        cap._die("시험이 낸 실패")

        err = capsys.readouterr().err
        assert file_change.REWRITTEN_HEADLINE not in err and err.count(NATIVE_FAILURE_HEADLINE) == 1
        assert "파일이 다시 쓰였는지 확인하지 못했습니다" in err and "PermissionError" in err
        qapp.processEvents()
        assert notices == [] and len(windows) == 1
        assert windows[0].startswith(f"{NATIVE_FAILURE_HEADLINE}.\n파일: {path}\n원인: 시험이 낸 실패\n"
                                     f"{file_change.UNCHECKED_HEADLINE} — PermissionError: ")  # 사유 한 줄은 머리 쪽(잘리지 않는 곳)에
        assert windows[0].rstrip().endswith("\n" + NATIVE_ESCAPE_HINT)
        assert "Traceback (most recent call last)" in err and err.index("Traceback") < err.index(STACK_MARK)  # 확인의 트레이스백은 기록에
    finally:
        cap.release()


def test_reader_stall_dies_with_one_window(clip30, monkeypatch, qapp, windows, capsys):
    """copyNextSampleBuffer가 멈추면(NAS hard mount 등) NATIVE_READ_TIMEOUT_S 뒤 죽음: 큐에 있던 정상 프레임을 다 준 뒤 read
    (False, None), isOpened False, 기록(트레이스백) 1회, 오류 창 1회(Qt 루프에서 — 끝 줄은 탈출구 안내), 죽음이 리더를 정리(큐 비움 ·
    cancelReading). 깨지는 변경: read가 무한히 기다림 / 시간 초과를 EOF로 처리 / 창을 read 안에서 바로 띄움 / 창이나 기록이 두 번."""
    monkeypatch.setattr(mac_native_source, "NATIVE_READ_TIMEOUT_S", 0.5)
    release_stall = threading.Event()
    real_copy = mac_native_source._copy_next_sample

    def stalled(output):
        release_stall.wait(WAIT_S)
        return None

    cap = NativeVTCapture(clip30, probe_movie(clip30))
    try:
        assert [number_of(cap.read()[1]) for _ in range(3)] == [0, 1, 2]
        assert wait_for(lambda: len(cap._session.frames) == NATIVE_READAHEAD)  # 선읽기 큐가 참 (읽기 스레드는 자리를 기다림)
        monkeypatch.setattr(mac_native_source, "_copy_next_sample", stalled)
        started = time.monotonic()
        frames = read_until_false(cap)
        assert [number_of(f) for f in frames] == list(range(3, 3 + NATIVE_READAHEAD))  # 큐의 정상 프레임은 다 받음
        assert time.monotonic() - started < WAIT_S
        assert_dead(cap)
        err = capsys.readouterr().err
        assert err.count(NATIVE_FAILURE_HEADLINE) == 1 and err.count(STACK_MARK) == 1
        assert "0.5초" in err and "test_reader_stall_dies_with_one_window" in err  # 원인 · 읽던 곳의 호출 스택
        assert windows == []
        qapp.processEvents()
        assert len(windows) == 1 and NATIVE_FAILURE_HEADLINE in windows[0] and clip30 in windows[0]
        assert windows[0].rstrip().endswith("\n" + NATIVE_ESCAPE_HINT)
        for _ in range(3):
            assert cap.read() == (False, None)
        qapp.processEvents()
        assert len(windows) == 1
        assert NATIVE_FAILURE_HEADLINE not in capsys.readouterr().err
    finally:
        release_stall.set()
        monkeypatch.setattr(mac_native_source, "_copy_next_sample", real_copy)
        cap.release()
    assert wait_for(lambda: not reader_threads())


# ---------------------------------------------------------------- 열기 · 수명 · 메모리

def test_open_native_capture_logs_line(clip30, capsys):
    """열기 기록 한 줄 — 기록에 이 줄이 있으면 네이티브 경로. 깨지는 변경: 줄을 남기지 않음 / 형식이 바뀜(크기 ×·fps·프레임 수·
    32BGRA·hw)."""
    probe = probe_movie(clip30)
    cap = open_native_capture(clip30, probe)
    try:
        out = capsys.readouterr().out
        hw = {True: "yes", False: "no", None: "?"}[cap.hardware_decode_supported]
        assert f"{NATIVE_LOG_PREFIX} n.mov (prores 320×180 24fps, 프레임 30, 32BGRA, hw={hw})\n" in out
        assert re.search(r"^\[재생\] 네이티브\(VideoToolbox\): n\.mov \(prores 320×180 24fps, 프레임 30, 32BGRA, hw=(yes|no|\?)\)$",
                         out, re.M)
        assert cap.isOpened()
    finally:
        cap.release()


def test_open_failures_raise_native_capture_error(tmp_path, clip30):
    """열기 실패만 예외 — 생성자가 NativeCaptureError(원인·파일). 깨지는 변경: AVFoundation이 못 읽는 파일·크기가 probe와 다른
    파일을 열린 캡처로 돌려줌(그 뒤 read에서야 죽음) / 원인을 감춘 채 다른 예외."""
    broken = tmp_path / "broken.mov"
    broken.write_bytes(b"not a movie" * 100)
    with pytest.raises(NativeCaptureError, match="broken.mov"):
        NativeVTCapture(str(broken), probe_movie(clip30))
    with pytest.raises(NativeCaptureError, match="640"):
        open_capture(clip30, width=640)
    assert wait_for(lambda: not reader_threads())


def test_release_stops_reader_thread_and_frees(clip30):
    """release: 읽기 스레드가 끝나고(threading.enumerate에 없음) 링·큐가 쥔 프레임의 keepalive(잠금 주인)가 풀림 — 호출자가 쥔
    프레임은 그대로 읽힘. 두 번 불러도 됨. release 없이 버린 캡처도 GC 안전망(weakref.finalize)이 스레드를 끝냄.
    깨지는 변경: release가 리더를 멈추지 않음 / 링을 비우지 않음 / keepalive가 캡처·배열을 쥐는 순환 / finalize 안전망이 없음."""
    handles, owners = weakref.WeakSet(), weakref.WeakSet()
    cap = NativeVTCapture(clip30, probe_movie(clip30))
    for _ in range(12):
        frame = cap.read()[1]
        handles.add(native_surface_of(frame))
        owners.add(native_surface_of(frame).keepalive)
    kept = frame  # 호출자가 쥔 마지막 프레임 (11번)
    del frame
    assert reader_threads()
    cap.release()
    cap.release()
    assert wait_for(lambda: not reader_threads())
    gc.collect()
    assert len(handles) == 1 and len(owners) == 1  # 쥐고 있는 프레임 하나만
    assert number_of(kept) == 11
    del kept
    gc.collect()
    assert len(handles) == 0 and len(owners) == 0

    dropped = NativeVTCapture(clip30, probe_movie(clip30))
    assert dropped.read()[0] and reader_threads()
    del dropped
    gc.collect()
    assert wait_for(lambda: not reader_threads())


def test_sample_buffers_are_released(clip200):
    """샘플 버퍼가 새지 않음 (Ruling 13 — M1 83GB 누수): copyNextSampleBuffer의 +1(Copy 규칙)을 PyObjC가 갚게 메타데이터를 등록.
    300장을 읽는 동안 본 서로 다른 IOSurface가 32개 이하(새면 장마다 새 표면 — 300), 복사 직후 샘플의 참조 수 1, 샘플을 놓으면 버퍼는
    우리 쪽 하나. 깨지는 변경: registerMetaDataForSelector 줄을 지움(rc 2·표면 300) / 호출처마다 CFRelease를 더함(메타데이터와
    겹치면 이중 해제 — rc 0·크래시)."""
    fw = mac_native_source._pyobjc()
    retval = AVFoundation.AVAssetReaderTrackOutput.copyNextSampleBuffer.__metadata__()["retval"]
    assert retval.get("already_cfretained") is True

    import CoreFoundation

    movie = mac_native_source._Movie(fw, clip200, probe_movie(clip200).r)
    reader, output = mac_native_source._start_reader(fw, movie, 0)
    with fw.objc.autorelease_pool():
        sample = mac_native_source._copy_next_sample(output)
        assert CoreFoundation.CFGetRetainCount(sample) == 1
        buffer = fw.CoreMedia.CMSampleBufferGetImageBuffer(sample)
        del sample
    assert CoreFoundation.CFGetRetainCount(buffer) == 1
    reader.cancelReading()
    del buffer, reader, output, movie

    cap = NativeVTCapture(clip200, probe_movie(clip200))
    surfaces = set()
    try:
        for i in range(300):
            if i == 200:
                assert cap.set(POS, 0)
            ok, frame = cap.read()
            assert ok and native_surface_of(frame).index == i % 200
            surfaces.add(surface_id(frame))
            del frame
    finally:
        cap.release()
    assert len(surfaces) <= DISTINCT_SURFACES_MAX, f"서로 다른 IOSurface {len(surfaces)}개 (300장)"


def test_constants_match_the_brief():
    assert (NATIVE_READAHEAD, NATIVE_KEEP_BEHIND, NATIVE_SEEK_FORWARD_MAX, NATIVE_READ_TIMEOUT_S) == (4, 8, 24, 30.0)
    assert NATIVE_LOG_PREFIX == "[재생] 네이티브(VideoToolbox):"


# ---------------------------------------------------------------- 색 기준 (QuickTime과 같은 색 — 열 때 형식 설명을 캡처에)

def test_frames_carry_the_captures_color_slot(clip30):
    """깨지는 변경: 손잡이에 색 칸을 싣지 않음 / 프레임마다 새 칸 / 칸이 기준을 부를 때마다 다시 정함."""
    cap = open_capture(clip30)
    try:
        ok, f0 = cap.read()
        ok2, f1 = cap.read()
        assert ok and ok2
        assert f0.native.color is f1.native.color is cap._movie.color
        basis = cap.color_basis()
        assert basis is cap.color_basis() and basis.key == mac_color.DEFAULT_BASIS_KEY
    finally:
        cap.release()


def test_opening_and_reading_never_resolve_the_color_basis(clip30, monkeypatch):
    """설정을 끈 앱의 길(스펙 G4): 열기·읽기·탐색·닫기는 색 기준을 정하지 않음 — 정하는 것은 basis()를 부를 때만."""
    calls = []
    monkeypatch.setattr(mac_colorsync, "basis_from_format_description", lambda fd: calls.append(fd))
    cap = open_capture(clip30)
    try:
        assert len(read_until_false(cap)) == 30
        assert seek_read(cap, 3) == 3
    finally:
        cap.release()
    assert calls == []


def test_color_slot_failure_is_kept_and_raised_each_time(monkeypatch):
    """깨지는 변경: 실패를 쥐지 않아 부를 때마다 다시 시도 / 원인을 잇지 않음 / 실패를 기본 기준으로 삼킴."""
    calls = []

    def broken(fd):
        calls.append(fd)
        raise RuntimeError("확장 없음")

    monkeypatch.setattr(mac_colorsync, "basis_from_format_description", broken)
    slot = mac_native_source.ColorSlot("fd")
    for _ in range(2):
        with pytest.raises(mac_color.ColorConversionError) as error:
            slot.basis()
        assert isinstance(error.value.__cause__, RuntimeError)
    assert calls == ["fd"]


def test_color_slot_resolves_once_across_threads(monkeypatch):
    """두 스레드(그리기·열기 기록)가 처음 함께 불러도 한 번만 정함 (잠금 아래)."""
    calls = []
    entered = threading.Event()
    release = threading.Event()
    basis = mac_color.ColorBasis("k", "이름표", object())

    def slow(fd):
        calls.append(fd)
        entered.set()
        assert release.wait(WAIT_S)
        return basis

    monkeypatch.setattr(mac_colorsync, "basis_from_format_description", slow)
    slot = mac_native_source.ColorSlot("fd")
    got = []
    threads = [threading.Thread(target=lambda: got.append(slot.basis())) for _ in range(2)]
    threads[0].start()
    assert entered.wait(WAIT_S)
    threads[1].start()
    release.set()
    for t in threads:
        t.join(WAIT_S)
    assert calls == ["fd"] and got == [basis, basis] and got[0] is got[1]


def test_frameworks_is_the_shared_import():
    assert mac_native_source.frameworks() is mac_native_source._pyobjc()


# ---------------------------------------------------------------- H.264 (색이 걸린 창의 허용 코덱 — 2026-12-03)

H264_CASES = [dict(count=200, gop=48), dict(count=120, gop=250, fps="24000/1001")]


@pytest.fixture(scope="session")
def h264_clips(tmp_path_factory):
    """번호 H.264(libx264 4:2:0, B 프레임 기본) — 매개마다 하나씩 만들어 둠 (경로를 돌려주는 함수)."""
    made = {}

    def clip(count, gop, fps="24"):
        key = (count, gop, fps)
        if key not in made:
            path = str(tmp_path_factory.mktemp("native_h264") / f"h264_{count}_{gop}.mp4")
            prores_clips.make_numbered_h264(path, count=count, gop=gop, fps=fps)
            made[key] = path
        return made[key]
    return clip


@pytest.mark.parametrize("case", H264_CASES, ids=["200_gop48", "120_gop250_23976"])
def test_h264_native_numbers_match_cv2_sequential(h264_clips, case):
    """H.264(B 프레임·GOP 250·23.976)의 네이티브 번호열 = cv2 번호열 = range(nb_frames) — 주석 JSON의 번호를 cv2 기반 PC와 함께 씀.
    EOF 불변식은 ProRes와 같음(끝에서 (False, None)·pos 그대로·열린 채·죽지 않음).

    깨지는 변경: PTS → 번호가 B 프레임의 디코드 순서를 따르거나 트랙 시작(편집 목록)을 빼지 않으면 번호열이 어긋남."""
    path = h264_clips(**case)
    probe = probe_movie(path)
    assert probe.codec == "h264" and native_ineligible_reason(probe, ("h264",)) is None, probe
    cv2_numbers = [prores_clips.frame_number(f) for f in prores_clips.read_all_frames(path)]
    cap = NativeVTCapture(path, probe)
    try:
        native_numbers = [number_of(f) for f in read_until_false(cap)]
        for _ in range(2):
            assert cap.read() == (False, None) and cap.get(POS) == float(probe.nb_frames)
        assert cap.isOpened() and not cap.is_dead
    finally:
        cap.release()
    assert native_numbers == cv2_numbers == list(range(probe.nb_frames)) and probe.nb_frames == case["count"]


def test_h264_native_seek_numbers_match(h264_clips):
    """먼 탐색(고정 시드 60곳) + 이어진 한 칸 뒤로 20번(링 8장을 넘김) + 한 칸 앞으로 20번 — 모두 그 번호의 그림.

    깨지는 변경: 재시작 시각이 키프레임에 착지한 뒤 목표까지 버리지 않거나 B 프레임 PTS를 디코드 순서로 세면 번호가 어긋남."""
    path = h264_clips(count=200, gop=48)
    cap = open_capture(path)
    rng = random.Random(20261203)
    try:
        targets = [rng.randrange(200) for _ in range(60)]
        for n in targets:
            assert seek_read(cap, n) == n
        for n in range(149, 129, -1):
            assert seek_read(cap, n) == n
        for n in range(131, 151):
            assert seek_read(cap, n) == n
        assert not cap.is_dead
    finally:
        cap.release()


def test_h264_failure_window_names_the_opencv_way(h264_clips, qapp, windows, capsys):
    """H.264 네이티브가 도중에 실패하면(짧은 파일 — EOF 불변식) 창의 끝 줄은 H.264 탈출구(예전 방식(OpenCV)으로 — 색 설정·디코더 메뉴),
    ProRes의 'ffmpeg 파이프로 엶'이 아님. 깨지는 변경: 끝 줄을 코덱과 상관없이 ProRes 글로."""
    path = h264_clips(count=200, gop=48)
    cap = open_capture(path, nb_frames=210)
    try:
        read_until_false(cap)
        assert_dead(cap)
        capsys.readouterr()
        qapp.processEvents()
        assert len(windows) == 1
        assert windows[0].rstrip().endswith("\n" + NATIVE_ESCAPE_HINT_H264), windows[0]
        assert NATIVE_ESCAPE_HINT not in windows[0]
    finally:
        cap.release()


def test_h264_open_line_codec_and_basis(h264_clips, capsys):
    """열기 기록 줄은 지금 네이티브 줄 모양에 코덱 자리만 h264, 캡처의 codec은 probe의 코덱, 태그 없는 H.264의 색 기준은 기본(709)."""
    path = h264_clips(count=200, gop=48)
    cap = open_native_capture(path, probe_movie(path))
    try:
        out = capsys.readouterr().out
        assert re.search(r"^\[재생\] 네이티브\(VideoToolbox\): .+ \(h264 320×180 24fps, 프레임 200, 32BGRA, hw=(yes|no|\?)\)$", out, re.M), out
        assert cap.codec == "h264"
        assert cap.color_basis().key == mac_color.DEFAULT_BASIS_KEY
    finally:
        cap.release()


# ---------------------------------------------------------------- H.264 RGB 배율 (ColorSlot.gain — 2026-12-03 덧붙임)

def _probe_of(**fields):
    base = dict(codec="h264", width=320, height=180, r=Fraction(24), avg=Fraction(24), nb_frames=12, duration_ts=6144,
                time_base=Fraction(1, 12288), video_start=0.0, format_start=0.0, rotation=0, sar_ok=True, pix_fmt="yuv420p",
                color_space="bt709", color_range="tv", color_transfer="bt709", color_primaries="bt709", codec_tag="avc1")
    base.update(fields)
    from yesoncheck.movie_pipe_source import MovieProbe
    return MovieProbe(**base)


@pytest.mark.parametrize("probe", [None, "prores", "pc", "yuv420p10le"])
def test_color_slot_without_h264_probe_is_one_and_imports_nothing(monkeypatch, probe):
    """probe가 없거나(옛 호출처) 대상이 아닌 면(ProRes·풀 범위·10비트)은 배율 1.0 — mac_h264_gain을 불러오지도 않음(재지 않음).

    깨지는 변경: probe 없이도 mac_h264_gain.gain()을 부름 / gain_wanted를 보지 않음."""
    import sys

    import yesoncheck
    probes = {None: None, "prores": _probe_of(codec="prores", pix_fmt="yuv422p10le"), "pc": _probe_of(color_range="pc"),
              "yuv420p10le": _probe_of(pix_fmt="yuv420p10le")}
    monkeypatch.delitem(sys.modules, "yesoncheck.mac_h264_gain", raising=False)
    monkeypatch.delattr(yesoncheck, "mac_h264_gain", raising=False)
    slot = mac_native_source.ColorSlot("fd") if probe is None else mac_native_source.ColorSlot("fd", probe=probes[probe])
    assert slot.gain() == 1.0
    assert "yesoncheck.mac_h264_gain" not in sys.modules


def test_color_slot_h264_asks_the_process_gain(monkeypatch, clip30):
    """비디오 범위 8비트 H.264 면은 프로세스의 배율(mac_h264_gain.gain()) — 칸은 값을 쥐지 않고 부를 때마다 물음(한 번 재는 것은 그 모듈).
    캡처가 연 파일의 probe가 칸까지 감 (_Movie(…, probe=))."""
    from yesoncheck import mac_h264_gain

    monkeypatch.setattr(mac_h264_gain, "gain", lambda: 0.995)
    slot = mac_native_source.ColorSlot("fd", probe=_probe_of())
    assert slot.gain() == 0.995
    monkeypatch.setattr(mac_h264_gain, "gain", lambda: 0.996)
    assert slot.gain() == 0.996
    # 진짜 캡처: ProRes 클립의 칸은 1.0 (probe가 칸까지 왔고 대상이 아님)
    cap = open_capture(clip30)
    try:
        ok, frame = cap.read()
        assert ok and native_surface_of(frame).color.gain() == 1.0
        assert native_surface_of(frame).color._probe is not None
    finally:
        cap.release()


# ---------------------------------------------------------------- 영상 트랙이 늦게 시작하는 파일 (빈 첫 편집 — 2026-12-04)

LATE_START_S = 0.5  # 영상이 0.5초 뒤에 시작 (스파이크가 재현한 파일과 같은 늦음)


@pytest.fixture(scope="session")
def late_clips(tmp_path_factory):
    """영상 트랙이 LATE_START_S초 늦게 시작하는 번호 클립 120장 — 코덱("prores"·"h264")마다 하나 (경로를 돌려주는 함수)."""
    made = {}

    def clip(codec):
        if codec not in made:
            path = str(tmp_path_factory.mktemp("native_late") / f"late_{codec}.mov")
            make = prores_clips.make_late_start if codec == "prores" else prores_clips.make_late_start_h264
            make(path, LATE_START_S)
            made[codec] = path
        return made[codec]
    return clip


@pytest.mark.parametrize("codec", ["prores", "h264"])
def test_late_start_track_reads_every_frame_with_its_drawn_number(late_clips, codec):
    """영상 트랙이 늦게 시작하는 파일(빈 첫 편집)을 처음부터 끝까지 — 죽지 않고 그린 번호 == 손잡이 번호 == n == cv2 번호,
    FRAME_COUNT == 실제 장수, 끝은 (False, None). v2.2.1까지는 둘째 장에서 죽었음('PTS에서 계산한 번호 12가 기대 번호 1와 다릅니다').

    깨지는 변경: 번호의 바탕을 track.timeRange().start(빈 편집의 시작 0)로 둠 / 처음부터 여는 리더가 빈 편집 자리에 내주는 장(PTS 0)을
    받음 — 그 장의 번호가 바탕 앞(음수)이라 열기가 실패하거나 다음 장에서 번호가 어긋나 죽음."""
    path = late_clips(codec)
    probe = probe_movie(path)
    assert probe.codec == codec and probe.video_start == LATE_START_S and probe.format_start == 0.0, probe
    assert native_ineligible_reason(probe, ("h264",)) is None, "네이티브 게이트가 받는 파일이어야 이 시험이 뜻이 있음"
    cv2_numbers = [prores_clips.frame_number(f) for f in prores_clips.read_all_frames(path)]
    cap = NativeVTCapture(path, probe)
    try:
        numbers = [number_of(f) for f in read_until_false(cap)]
        assert not cap.is_dead and cap.isOpened()
        assert cap.read() == (False, None) and cap.get(POS) == float(probe.nb_frames)
        assert cap.get(cv2.CAP_PROP_FRAME_COUNT) == float(len(numbers))
    finally:
        cap.release()
    assert numbers == cv2_numbers == list(range(probe.nb_frames)) and probe.nb_frames == 120


@pytest.mark.parametrize("codec", ["prores", "h264"])
def test_late_start_track_seeks_land_on_their_drawn_numbers(late_clips, codec):
    """늦게 시작하는 파일의 먼 탐색(고정 시드 30곳 — 재시작 시각 time_of도 같은 바탕) + 이어진 ← 12번(링을 넘김) + → 12번 — 모두 그 번호의 그림.

    깨지는 변경: 탐색 시각(time_of)이 번호(index_of)와 다른 바탕 — 재시작이 늦음만큼(12장) 어긋난 자리에 착지해 번호 검사에서 죽음."""
    path = late_clips(codec)
    cap = open_capture(path)
    rng = random.Random(20261204)
    try:
        for n in [rng.randrange(120) for _ in range(30)] + [0, 119]:
            assert seek_read(cap, n) == n
        for n in range(80, 68, -1):
            assert seek_read(cap, n) == n
        for n in range(69, 81):
            assert seek_read(cap, n) == n
        assert not cap.is_dead
    finally:
        cap.release()
