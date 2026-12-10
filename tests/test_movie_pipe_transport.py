"""ffmpeg 파이프 캡처의 전송 계층 (yesoncheck/movie_pipe_source.py, Task 3b): ffmpeg 출력을 파이프가 아니라 소켓으로 받아 프레임
한 장을 recv_into(MSG_WAITALL) 한 번 — GIL을 한 번 놓고 한 번 다시 잡음 — 으로 받는다. 파이프(64KB씩 수백 번 read, 호출마다 GIL
재획득)였을 때 GUI 스레드가 파이썬을 실행하는 동안 읽기 스레드가 멈춰 4K 재생이 실시간을 밑돌던 원인(15fps)의 회귀 방지.

- 프레임당 recv 1회 남짓 — 세션의 recv_calls 카운터로 구조 단언 (메모리 경합 아래 드문 조기 반환만 여유 — recv_calls_limit).
- 메인 스레드가 GIL을 쥐고 있어도 읽기 스레드가 한 장을 다 받음 — 메인이 GIL을 내주는 틈(MAX_SLICES번) 안에 4K 두 장 (조각마다 GIL이
  필요한 전송이면 한 장에 수백 번). 시간이 아니라 틈의 수로 보므로 공급자(ffmpeg)의 속도·기계 부하에 기대지 않음 — 모든 플랫폼
  (근거는 test_reader_gets_whole_frames_while_main_thread_holds_gil).
- (Windows만) 메인 스레드가 GIL을 쥔 창의 평균 공급이 제품 하한(10fps) 위 — Windows TCP 32K+32K 버퍼(재 보지 않은 값)의 4K 처리량
  (비율은 출력만; 근거 수치와 Windows만인 까닭은 test_reader_keeps_up_while_main_thread_holds_gil).
- 막힌 recv를 다른 스레드의 release가 깨움 — hang 보호(take(READ_TIMEOUT_S) → stop()의 shutdown+close)의 증명.
- Windows 경로(TCP 리스너: accept·peer 확인·EOF·정리·접속 실패)를 이 플랫폼에서 sys.platform 바꿔치기로 (Windows 실기는 CI).
  peer가 127.0.0.1이 아닌 경우는 한 대의 기계에서 만들 수 없어(리스너가 127.0.0.1에만 묶임) 시험하지 않는다.
"""

import ctypes
import re
import sys
import threading
import time
from fractions import Fraction

import cv2
import pytest

from tests.prores_clips import frame_number, make_numbered_clip
from tests.test_movie_pipe_capture import (  # noqa: F401 (windows: fixture)
    WAIT_S, assert_dead, assert_session_gone, open_capture, read_until_false, stand_in_command, use_tcp, wait_for, windows,
)
from yesoncheck import external_tools, movie_pipe_source
from yesoncheck.movie_pipe_source import (
    FAILURE_HEADLINE, READAHEAD_FRAMES, FFmpegPipeCapture, MovieProbe, PipeCaptureError, probe_movie,
)

COUNT = 120
UHD_WIDTH, UHD_HEIGHT = 3840, 2160
UHD_COUNT = 600  # 단색 4K 입력의 길이 — 창마다 큐를 비우며 읽어도, 틈 시험이 받는 장(큐 비우기 + 두 장 + 큐 한도)보다도 넉넉히, 끝에
# 닿지 않게 (안 읽은 장은 ffmpeg가 만들지 않음)
# GIL 시험(test_reader_gets_whole_frames_while_main_thread_holds_gil): 메인이 GIL을 쥔 채 SLICE_MS씩 잠들고(ctypes.PyDLL — 그동안 다른
# 파이썬 스레드는 한 줄도 못 돎) 조각 사이에만 GIL을 내줌. 그 틈 MAX_SLICES번 안에 읽기 스레드가 HELD_FRAMES장을 다 받아야 함 — 4K bgr24
# 한 장(24.9MB)을 64KB씩 받는 전송이면 한 장에 GIL을 약 380번 다시 잡아야 해서(틈마다 1조각 남짓) 이 틈으로는 둘째 장을 못 끝냄.
SLICE_MS = 50
MAX_SLICES = 200
HELD_FRAMES = 2
# (Windows만) 처리량 시험(test_reader_keeps_up_while_main_thread_holds_gil)의 창:
WINDOW_MS = 50  # 한 창의 길이 — 메인 스레드가 GIL을 쥐거나(busy) 놓고 잠(idle) (4K 재생 틱의 GUI 파이썬 몫 ~22ms보다 넉넉히)
SUPPLY_WARMUP_PAIRS = 3  # 기동(ffmpeg 시작·첫 할당) 동안의 창 쌍 — 재지 않음
SUPPLY_PAIRS = 20  # 재는 창 쌍 (busy 한 번 + idle 한 번)
# busy 창(메인이 GIL을 WINDOW_MS 쥠) 평균 공급의 하한(장/창): 0.5장/50ms = GIL을 쥔 동안 10fps — 근거:
# test_reader_keeps_up_while_main_thread_holds_gil
BUSY_SUPPLY_MIN = 0.5
TCP_OUTPUT = re.compile(r"tcp://127\.0\.0\.1:\d+\?send_buffer_size=" + str(movie_pipe_source.SOCKET_BUFFER_BYTES // 2))


# ---------------------------------------------------------------- 클립 (session: 인코딩 반복 방지)

@pytest.fixture(scope="session")
def prores_clip(tmp_path_factory):
    """4444 120장 24fps 번호 클립 (320×180)."""
    path = str(tmp_path_factory.mktemp("transport_4444") / "numbered_4444.mov")
    make_numbered_clip(path, count=COUNT, fps="24", profile="4", pix_fmt="yuv444p10le")
    return path


# ---------------------------------------------------------------- 도구

def stand_in_probe(count, width=4, height=2):
    """대역 프로세스용 probe (bgr24 width×height, 24fps, count장)."""
    return MovieProbe(codec="prores", width=width, height=height, r=Fraction(24), avg=Fraction(24), nb_frames=count,
                      duration_ts=count * 512, time_base=Fraction(1, 12288), video_start=0.0, format_start=0.0,
                      rotation=0, sar_ok=True)


def in_recv(thread):
    """thread가 지금 _PipeSession._recv_into 안(소켓 recv에서 기다림)인가 — 그 스레드의 스택을 들여다봄."""
    code = movie_pipe_source._PipeSession._recv_into.__code__
    frame = sys._current_frames().get(thread.ident)
    while frame is not None:
        if frame.f_code is code:
            return True
        frame = frame.f_back
    return False


def recv_calls_limit(frames):
    """프레임 frames장을 받는 데 허용하는 recv 호출 수: 한 장에 1번 + release가 받던 장을 끊은 1번 + 드물게 커널이 MSG_WAITALL을
    일찍 돌려주는 몫(2%, 최소 2번 — 장수가 적은 시험(4K 두세 장)에서는 2%가 0이라). 실측: 무부하에서는 늘 1번/장, 메모리 대역을 먹는 프로세스(64MB np.copyto 반복) 6개 아래 10회 중 6회 +1
    (release가 받던 장을 끊은 몫 — 위의 1번), 일찍 돌려준 것은 관측 1회(4개 아래 pytest 1회, 295장에 +2). 조각 읽기로 돌아가는
    회귀는 한 장에 수십~수백 번이라 이 여유로도 갈린다."""
    return frames + 1 + max(2, frames // 50)


def gil_holding_sleep():
    """ms를 받아 그동안 GIL을 쥔 채 잠드는 함수 — ctypes.PyDLL로 부른 C 함수는 GIL을 놓지 않아 그동안 다른 파이썬 스레드는 한 줄도 돌지
    못함(파이썬 루프는 switch interval마다 GIL을 내줄 수 있어 '쥔 동안'이 정확하지 않음). 잠드는 동안 CPU를 쓰지 않아 공급자와 다투지 않음."""
    if sys.platform == "win32":
        sleep = ctypes.PyDLL("kernel32").Sleep
        sleep.argtypes, sleep.restype = [ctypes.c_uint32], None
        return sleep
    usleep = ctypes.PyDLL(None).usleep
    usleep.argtypes, usleep.restype = [ctypes.c_uint32], ctypes.c_int
    return lambda ms: usleep(ms * 1000)


def hold_gil(ms):
    """ms 동안 순수 파이썬 루프 — GIL을 쥔 채 (GUI 스레드가 process_frame·update_frame 같은 파이썬 코드를 도는 모습)."""
    end = time.perf_counter() + ms / 1000
    while time.perf_counter() < end:
        pass


@pytest.fixture
def sessions(monkeypatch):
    """캡처가 띄운 세션을 차례로 기록 (실패한 생성자의 세션까지 — 정리 단언용)."""
    created = []

    class RecordingSession(movie_pipe_source._PipeSession):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            created.append(self)

    monkeypatch.setattr(movie_pipe_source, "_PipeSession", RecordingSession)
    return created


# ---------------------------------------------------------------- 프레임당 recv 1회

def test_one_recv_per_frame(prores_clip):
    """순차로 끝까지 읽으면 세션의 recv_calls(프레임 바이트를 받은 recv 호출 수)가 프레임 수 남짓(recv_calls_limit — 무부하에서는
    정확히 같음) — 64KB 조각 읽기였으면 한 장(172.8KB)에 세 번 넘게. 정상 EOF까지 온 것 자체가 자식에게 넘긴 소켓 끝을 부모가
    닫았다는 증거 (안 닫으면 EOF가 오지 않아 시간 초과)."""
    cap = open_capture(prores_clip)
    try:
        session = cap._session
        assert session.proc.stdout is None  # ffmpeg 출력은 파이프가 아님
        assert [frame_number(f) for f in read_until_false(cap)] == list(range(COUNT))
        assert cap.isOpened()  # 정상 EOF
        assert session.frames_received == COUNT and COUNT <= session.recv_calls <= recv_calls_limit(COUNT)
    finally:
        cap.release()
    assert_session_gone(session)


def color_source_command(path, output, seek_seconds=None):
    """_pipe_command 자리: 진짜 ffmpeg가 진짜 전송(output)으로 4K bgr24를 내되 입력은 lavfi 단색(bgr24 그대로 — 디코드·변환 없음).
    전송만 재려고 디코드 속도(러너마다 다름)를 뺀다. path는 쓰지 않음."""
    return [external_tools.ffmpeg_path(), "-nostdin", "-v", "error", "-f", "lavfi",
            "-i", f"color=c=gray:size={UHD_WIDTH}x{UHD_HEIGHT}:rate=24,format=bgr24", "-frames:v", str(UHD_COUNT),
            "-f", "rawvideo", "-pix_fmt", "bgr24", output]


def drain(cap):
    """큐에 받아 둔 장을 꺼냄 (빈 큐에서 시작하게 — 큐가 차면 읽기 스레드가 멈춰 받지 않음). 꺼내는 동안 더 들어와도 끝나게
    READAHEAD_FRAMES + 2번까지만 — 틈 시험에서는 큐 한도(READAHEAD_FRAMES)가 받을 장(HELD_FRAMES)보다 넉넉하고, 처리량 시험(창마다)에서는
    남은 장이 다음 창의 시작 길이로 빠진다."""
    session = cap._session
    for _ in range(READAHEAD_FRAMES + 2):
        if not session._frames:
            return
        ok, frame = cap.read()
        assert ok and frame.shape == (UHD_HEIGHT, UHD_WIDTH, 3)


def supply_in_windows(cap):
    """창마다 [큐 비움 → 큐 길이 → busy(메인이 GIL을 WINDOW_MS 쥠) 또는 idle(WINDOW_MS 잠 — GIL을 놓음) → 2ms 쉼 → 큐 길이]: 그
    창에 읽기 스레드가 받아 둔 장 = 길이의 차 (창 안에서는 아무도 꺼내지 않음. 2ms 쉼은 두 창 모두 — 창 끝에 다 받고 GIL을 기다리던
    장이 그 창에 들어가게). busy·idle을 번갈아 돌리고(쌍마다 순서를 뒤집어 앞뒤 치우침을 지움) 기동 SUPPLY_WARMUP_PAIRS쌍은 빼고
    SUPPLY_PAIRS쌍을 잰다 → (busy 창별 장 수, idle 창별 장 수). 큐 길이만 보므로 어느 판 모듈에나 그대로 쓸 수 있다."""
    session = cap._session
    busy, idle = [], []
    for pair in range(SUPPLY_WARMUP_PAIRS + SUPPLY_PAIRS):
        for kind in (("busy", "idle") if pair % 2 == 0 else ("idle", "busy")):
            drain(cap)
            before = len(session._frames)
            if kind == "busy":
                hold_gil(WINDOW_MS)
            else:
                time.sleep(WINDOW_MS / 1000)
            time.sleep(0.002)
            if pair >= SUPPLY_WARMUP_PAIRS:
                (busy if kind == "busy" else idle).append(len(session._frames) - before)
    return busy, idle


def test_reader_gets_whole_frames_while_main_thread_holds_gil(monkeypatch, tmp_path):
    """이 전송 교체의 존재 이유: 메인 스레드가 GIL을 쥐고 있어도(4K 재생 틱의 GUI 파이썬 몫) 읽기 스레드는 한 장을 다 받는다 — 한 장의
    바이트는 recv_into(MSG_WAITALL) 하나 안에서(GIL 없이) 들어오고, GIL은 장마다 한 번(받은 뒤)만 필요. 4K bgr24(24.9MB/장)를 디코드 없는
    단색 입력으로 (color_source_command).

    재는 법: 큐를 비운 뒤 메인이 GIL을 쥔 채 SLICE_MS씩 잠듦(gil_holding_sleep — 그동안 다른 파이썬 스레드는 못 돎)을 되풀이하며 조각
    사이에만 GIL을 내줌. 단언: 그 틈 MAX_SLICES번 안에 읽기 스레드가 HELD_FRAMES장을 다 받음(frames_received — 첫 장은 시작 전에 일부를
    받았을 수 있어 둘째 장이 온전히 GIL을 쥔 동안 들어온 장). 깨지는 변경: 조각마다 GIL이 필요한 전송(옛 stdout 파이프처럼 64KB씩 읽기)
    — 틈마다 조각 하나 남짓이라 24.9MB 한 장(약 380조각)을 MAX_SLICES(200)번의 틈으로는 못 끝냄 (이 Mac 실측: 64KB씩 읽는 사본은
    틈 100번에 recv 106~117번·다 받은 장 0, 이 시험은 3번 모두 실패). 프레임당 recv 횟수는 아래 recv 단언과 test_one_recv_per_frame이
    따로 봄.

    시간이 아니라 틈의 수로 보는 까닭(2026-12-09): 예전에는 메인이 GIL을 쥔 50ms 창(파이썬 루프)과 놓은 창을 번갈아 'GIL을 쥔 창의 평균
    공급 ≥ 0.5장(10fps)'을 단언했는데, 그 공급은 공급자(ffmpeg)의 속도에도 묶여 이 Mac 전체 시험에서 기계가 바쁠 때 실패했음 — 그때
    GIL을 놓은 창도 거의 0장(busy 0.05·idle 0.10, busy 0.05·idle 0.15, busy 0.20·idle 0.30장/창)이라 GIL과 무관하게 공급자가 굶은 것.
    틈의 수로 갈리므로 공급자가 느려도 가르는 힘은 그대로(느리면 조각을 더 기다릴 뿐 — 평소 2~6조각, 공급자가 두 장을
    MAX_SLICES × SLICE_MS = 10초 안에만 내면 됨; 위 실패 때의 공급자도 초당 2~6장). 그 처리량 시험은 Windows에서만 남김 —
    test_reader_keeps_up_while_main_thread_holds_gil."""
    monkeypatch.setattr(movie_pipe_source, "_pipe_command", color_source_command)
    sleep_holding_gil = gil_holding_sleep()
    cap = FFmpegPipeCapture(str(tmp_path / "color.mov"), stand_in_probe(UHD_COUNT, UHD_WIDTH, UHD_HEIGHT))
    try:
        session = cap._session
        drain(cap)
        start, slices = session.frames_received, 0
        while session.frames_received - start < HELD_FRAMES and slices < MAX_SLICES:
            sleep_holding_gil(SLICE_MS)  # 이 동안 GIL은 메인이 쥠 — 조각 사이(이 줄로 돌아올 때)에만 읽기 스레드가 GIL을 얻음
            slices += 1
        received = session.frames_received - start
    finally:
        cap.release()
    print(f"GIL을 쥔 채 {SLICE_MS}ms씩 {slices}번(틈 {slices}번) 동안 {received}장을 다 받음")
    assert received >= HELD_FRAMES, (
        f"메인이 GIL을 쥔 채 {SLICE_MS}ms씩 {slices}번 잠드는 동안(GIL을 내준 틈 {slices}번) 읽기 스레드가 4K {received}장만 다 받았습니다 "
        f"(< {HELD_FRAMES}장) — 한 장을 받는 데 GIL이 여러 번 필요한 전송: recv {session.recv_calls}번에 {session.frames_received}장")
    # 4K 한 장(24.9MB)도 MSG_WAITALL로 recv 한 번 남짓 (여유는 recv_calls_limit)
    session.reader.join(WAIT_S)
    assert not session.reader.is_alive()
    assert session.frames_received > 0 and session.recv_calls <= recv_calls_limit(session.frames_received), \
        (session.recv_calls, session.frames_received)


@pytest.mark.skipif(sys.platform != "win32", reason=(
    "Windows만: TCP 32K+32K 버퍼(재 보지 않은 값 — movie_pipe_source.SOCKET_BUFFER_BYTES 주석이 이 시험에 맡김)의 4K 처리량 하한. "
    "Mac에서는 기계가 바쁘면 공급자(ffmpeg)가 굶어 GIL과 무관하게 흔들렸고, GIL 기제는 "
    "test_reader_gets_whole_frames_while_main_thread_holds_gil이 결정적으로 봄"))
def test_reader_keeps_up_while_main_thread_holds_gil(monkeypatch, tmp_path):
    """이 전송 교체의 존재 이유: 메인 스레드가 GIL을 쥐고 있어도(4K 재생 틱의 GUI 파이썬 몫) 읽기 스레드는 프레임을 받는다. 같은
    실행 안에서 메인이 GIL을 쥔 창(busy)과 놓은 창(idle)을 번갈아 공급을 잰다(supply_in_windows). 4K bgr24(24.9MB/장)를 디코드 없는
    단색 입력으로 (color_source_command). 단언: busy 창 평균 ≥ BUSY_SUPPLY_MIN(0.5장/창 = GIL을 쥔 동안 10fps — 제품 하한), 안전망으로
    idle 창에서 한 장이라도 옴. busy/idle 비율은 출력만 한다 (단언하지 않음).

    측정 (2026-10-29, 이 지표 그대로, 창 50ms·20쌍; 지금 코드와 교체 전 파이프 모듈을 한 프로세스에서 번갈아) — busy 창 평균:
    - 지금 코드: Mac x86_64 무부하 2.50~3.05장 (20회 — 절반은 pytest로 이 시험 그대로), 메모리 대역을 먹는 프로세스(64MB np.copyto
      반복) 4개 2.35~2.65 (5회), 6개 1.95~2.00 (5회); Apple Silicon CI 2.45 (창별 2~3장 ≈ 50fps). 가장 낮은 값도 하한 0.5의 3.9배.
    - 교체 전 파이프: 메인이 GIL을 쉬지 않고 쥐면 64KB read마다 switch interval(5ms)을 기다려 공급 0.4fps(= 50ms에 0.02장)지만,
      이 지표에서는 창 사이(큐 비우기·2ms 쉼 — GIL이 풀린 동안)에 거의 다 받아 둔 장이 busy 창에서 끝나 0.05~0.60장/창 (20회,
      중앙 0.40 — 5회는 0.5 이상). 그래서 이 하한만으로는 파이프로 돌아가는 회귀를 늘 가르지 못한다: 프레임당 여러 번 읽는
      전송으로의 회귀는 결정적인 test_one_recv_per_frame(과 아래 recv 단언)이 잡고, 이 시험은 GIL을 쥔 동안의 공급이 제품 하한
      위인지를 본다.
    비율(busy/idle)을 기준으로 쓰지 않는 까닭: 러너 속도에 따라 움직인다 — Mac x86_64 0.74~1.06 (위 30회), Apple Silicon CI 0.44
    (idle 창 4~6장, 대부분 선읽기 큐 한도 6장까지 참 — busy 공급은 충분한데 비율만 낮음). 그 전의 절대 기준 "몇 회 안에 큐가
    참"은 공유 CI 러너(Intel Mac)에서 전송과 무관하게 떨어졌다.
    실제 ProRes 클립은 러너의 디코드 속도가 섞여 단색 입력을 쓴다. read()의 대기 시간은 단언하지 않는다 — 링 복사·GIL 주고받기가
    섞여 전송을 바로 보지 못한다 (1080p ProRes 측정: 파이프 3.6~7.3ms, 소켓 4.4~16.1ms — 거꾸로이기도). 재시도·다수결 같은 완화는
    쓰지 않는다 (실패하면 메시지의 창별 장 수로 가린다; Windows는 TCP 전송도 함께 본다).

    Windows에서만 도는 까닭(2026-12-09): movie_pipe_source.SOCKET_BUFFER_BYTES 주석이 Windows TCP 32K+32K(재 보지 않은 값)의 4K 처리량을
    이 시험에 맡겨 두었고 CI Windows에서는 실패 기록이 없음. 이 Mac 전체 시험에서는 기계가 바쁠 때 GIL을 놓은 창도 거의 0장(공급자가
    굶음)이라 GIL과 무관하게 실패해 다른 플랫폼에서는 건너뜀 — GIL 기제는 test_reader_gets_whole_frames_while_main_thread_holds_gil이 봄."""
    monkeypatch.setattr(movie_pipe_source, "_pipe_command", color_source_command)
    cap = FFmpegPipeCapture(str(tmp_path / "color.mov"), stand_in_probe(UHD_COUNT, UHD_WIDTH, UHD_HEIGHT))
    try:
        session = cap._session
        busy, idle = supply_in_windows(cap)
    finally:
        cap.release()
    detail = f"busy 창별 {busy}, idle 창별 {idle} (창 {WINDOW_MS}ms)"
    busy_mean, idle_mean = sum(busy) / len(busy), sum(idle) / len(idle)
    ratio = f"{busy_mean / idle_mean:.2f}" if idle_mean else "-"
    print(f"busy 창 평균 {busy_mean:.2f}장, idle 창 평균 {idle_mean:.2f}장, 비율 {ratio} (참고 — 단언하지 않음): {detail}")
    assert sum(idle) > 0, f"메인이 GIL을 놓은 창에서도 한 장도 오지 않았습니다 — 공급 자체가 없음: {detail}"
    assert busy_mean >= BUSY_SUPPLY_MIN, (
        f"메인이 GIL을 쥔 창의 공급이 평균 {busy_mean:.2f}장 < {BUSY_SUPPLY_MIN}장 (GIL을 쥔 동안 "
        f"{busy_mean * 1000 / WINDOW_MS:.1f}fps < {BUSY_SUPPLY_MIN * 1000 / WINDOW_MS:g}fps): {detail}")
    # 4K 한 장(24.9MB)도 MSG_WAITALL로 recv 한 번 남짓 (여유는 recv_calls_limit)
    session.reader.join(WAIT_S)
    assert not session.reader.is_alive()
    assert session.frames_received > 0 and session.recv_calls <= recv_calls_limit(session.frames_received), \
        (session.recv_calls, session.frames_received)


# ---------------------------------------------------------------- 막힌 recv 깨우기 (hang 보호)

@pytest.mark.parametrize("transport", ["native", "tcp"])
def test_stop_wakes_blocked_recv(transport, monkeypatch, tmp_path, capsys):
    """recv에서 막힌 읽기 스레드(대역이 한 장만 주고 소켓을 쥔 채 잠듦)와 큐에서 기다리는 read(): 다른 스레드의 release가 1초
    안에 돌아오고, read는 (False, None), 읽기 스레드는 1초 안에 recv를 벗어남. stop()의 kill은 막아 둬서(대역은 살아서 소켓을
    쥔 채) 깨운 것이 프로세스 종료가 아니라 shutdown+close임을 가른다. 이것이 소켓 수준 타임아웃 없이도 멈춘 ffmpeg에 막히지 않는
    근거다 (read의 READ_TIMEOUT_S 실패 → stop → 같은 깨우기)."""
    script = ("out = open_output(sys.argv[1]); out.write(bytes(4 * 2 * 3)); out.flush()\n"
              "import time; time.sleep(60)\n")
    monkeypatch.setattr(movie_pipe_source, "_pipe_command", stand_in_command(script))
    if transport == "tcp":
        use_tcp(monkeypatch)
    cap = FFmpegPipeCapture(str(tmp_path / "stand_in.mov"), stand_in_probe(count=3))
    session = cap._session
    real_kill = session.proc.kill
    session.proc.kill = lambda: None  # stop()의 kill을 막음 — 깨우는 길은 shutdown+close뿐
    try:
        assert cap.read()[0]
        result = {}
        worker = threading.Thread(target=lambda: result.update(read=cap.read()))
        worker.start()
        assert wait_for(lambda: in_recv(session.reader)), "읽기 스레드가 recv에서 기다리는 상태가 되지 않았습니다"
        time.sleep(0.1)  # 일꾼의 read()가 빈 큐에서 기다리게
        assert worker.is_alive()
        started = time.monotonic()
        cap.release()
        assert time.monotonic() - started < 1
        worker.join(1)
        assert not worker.is_alive() and result["read"] == (False, None)
        assert wait_for(lambda: not in_recv(session.reader), timeout=1), "release가 막힌 recv를 1초 안에 깨우지 않았습니다"
        assert session.proc.poll() is None  # 대역은 아직 살아 소켓을 쥐고 있음 — 깨운 것은 shutdown+close
    finally:
        del session.proc.kill
        real_kill()
    assert_session_gone(session)
    assert session.failure is None  # 일부러 끝낸 세션 — 실패 아님
    assert FAILURE_HEADLINE not in capsys.readouterr().err


# ---------------------------------------------------------------- Windows 경로 (TCP 리스너)

def test_tcp_transport_reads_to_eof(prores_clip, monkeypatch, capsys):
    """TCP 경로: 출력 대상 tcp://127.0.0.1:<포트>, 접속 하나 받기(peer 127.0.0.1 확인 통과), 프레임당 recv 1회, 번호 순서 그대로
    정상 EOF, release 뒤 리스너·접속 소켓·프로세스·스레드 정리."""
    probe = probe_movie(prores_clip)
    use_tcp(monkeypatch)
    cap = FFmpegPipeCapture(prores_clip, probe)
    try:
        session = cap._session
        assert TCP_OUTPUT.fullmatch(session.command[-1]), session.command
        assert session.proc.stdout is None
        assert [frame_number(f) for f in read_until_false(cap)] == list(range(COUNT))
        assert cap.isOpened() and COUNT <= session.recv_calls <= recv_calls_limit(COUNT)
    finally:
        cap.release()
    assert_session_gone(session)
    assert FAILURE_HEADLINE not in capsys.readouterr().err


def test_tcp_ffmpeg_exits_without_connecting(tmp_path, monkeypatch, sessions):
    """TCP 경로에서 ffmpeg가 접속도 못 하고 끝남(깨진 파일): 생성자가 CONNECT_TIMEOUT_S를 다 기다리지 않고 PipeCaptureError —
    원인(접속하지 않고 끝남·종료 코드)·명령·stderr 전문. 리스너·프로세스·스레드 정리."""
    broken = tmp_path / "broken.mov"
    broken.write_bytes(b"this is not a movie" * 100)
    use_tcp(monkeypatch)
    started = time.monotonic()
    with pytest.raises(PipeCaptureError) as raised:
        FFmpegPipeCapture(str(broken), stand_in_probe(count=120, width=320, height=180))
    assert time.monotonic() - started < movie_pipe_source.CONNECT_TIMEOUT_S / 2
    error = raised.value
    assert "접속하지 않고 끝났습니다" in str(error) and "종료 코드" in str(error)
    assert TCP_OUTPUT.fullmatch(error.command[-1]) and "Invalid data" in error.stderr
    assert len(sessions) == 1
    assert_session_gone(sessions[0])


def test_tcp_connect_timeout(tmp_path, monkeypatch, sessions):
    """TCP 경로에서 ffmpeg가 CONNECT_TIMEOUT_S 안에 접속하지 않음(대역이 stderr에 글만 쓰고 잠듦): 생성자가 PipeCaptureError —
    원인(시간 초과)·stderr 전문. 잠든 대역은 kill돼 거둬지고 리스너·스레드 정리."""
    monkeypatch.setattr(movie_pipe_source, "CONNECT_TIMEOUT_S", 0.5)
    script = "sys.stderr.write('stand-in never connects\\n'); sys.stderr.flush()\nimport time; time.sleep(60)\n"
    monkeypatch.setattr(movie_pipe_source, "_pipe_command", stand_in_command(script))
    use_tcp(monkeypatch)
    with pytest.raises(PipeCaptureError) as raised:
        FFmpegPipeCapture(str(tmp_path / "stand_in.mov"), stand_in_probe(count=3))
    error = raised.value
    assert "0.5초 안에 출력 소켓" in str(error) and "stand-in never connects" in error.stderr
    assert len(sessions) == 1
    assert_session_gone(sessions[0])


def test_tcp_restart_connect_failure_dies_without_raising(prores_clip, monkeypatch, sessions, qapp, windows, capsys):
    """TCP 경로의 탐색 재시작에서 새 ffmpeg가 접속하지 않고 끝남: read는 예외 없이 (False, None) — 죽은 cv2 캡처 겉모습, 기록
    1회(원인·stderr 전문), 오류 창 1회(Qt 루프). 접속 실패도 다른 도중 실패와 같은 길(§5.5)로 흡수된다."""
    probe = probe_movie(prores_clip)
    use_tcp(monkeypatch)
    cap = FFmpegPipeCapture(prores_clip, probe)
    try:
        assert frame_number(cap.read()[1]) == 0
        script = "sys.stderr.write('restart stand-in gives up\\n'); sys.stderr.flush(); sys.exit(3)\n"
        monkeypatch.setattr(movie_pipe_source, "_pipe_command", stand_in_command(script))
        assert cap.set(cv2.CAP_PROP_POS_FRAMES, 100) is True
        assert cap.read() == (False, None)
        assert_dead(cap)
        log = capsys.readouterr().err
        assert log.count(FAILURE_HEADLINE) == 1, log
        assert "접속하지 않고 끝났습니다" in log and "종료 코드 3" in log and "restart stand-in gives up" in log
        qapp.processEvents()
        assert len(windows) == 1 and prores_clip in windows[0].text
    finally:
        cap.release()
    assert len(sessions) == 2
    for session in sessions:
        assert_session_gone(session)
