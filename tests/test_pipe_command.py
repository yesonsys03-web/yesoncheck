"""ffmpeg 파이프 명령의 디코더 스레드 방식 — 모든 플랫폼이 ffmpeg 기본(프레임 스레드), 스레드 옵션 없음.

지난 일: 2026-11-09에 Windows만 `-thread_type slice`(조각 스레드)로 바꿨음 — 프레임 스레드는 여러 프레임을 함께 디코드하느라 첫 장이 늦어
선택 재생의 파일 전환이 1.10초였고 조각 스레드로 0.61초가 됐음(사용자 PC, 4K 10개).

되돌린 까닭 (2026-11-30, 사용자 결정 '바꾸고 2.2.1로 배포'): 같은 PC(8코어 16스레드)에서 4K ProRes 4444 31개를 이어서 재생하면 조각 스레드는
22.8·22.9fps, 프레임 스레드는 23.7fps(재생별 중앙 23.8) — 조각·프레임·조각·프레임 차례로 번갈아 잰 값. 62.5ms 넘는 틱 6.8% → 3.0%,
200ms 넘는 멈춤 3번 → 0번. ffmpeg 단독으로도 조각 36.9fps·CPU 9.2코어분 대 프레임 40.2fps·8.4코어분. 재생 중 앱이 프레임을 기다린 시간은 어느
쪽이든 0이라(진단 빌드의 틱 분해) 공급이 모자란 것이 아니라, 조각 스레드가 CPU를 더 쓰고 한꺼번에 깨어나 앱의 그리기 쪽을 밀어낸 것으로 보임.
대가: 첫 프레임 0.23 → 0.55초, 파일 전환 0.88 → 1.09초 — 열기·탐색 재시작이 모두 이 첫 프레임을 기다림. 사용자: 전환보다 고른 재생.

픽셀은 스레드 방식과 무관 — cv2와의 바이트 대조 시험(test_pipe_spike·test_movie_pipe_capture)이 지킴.
"""

import sys

import pytest

from yesoncheck import movie_pipe_source
from yesoncheck.movie_pipe_source import _pipe_command

COMMAND_TAIL = ["-i", "/clips/a.mov", "-map", "0:V:0", "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "bgr24", "pipe:1"]
PLATFORMS = ("win32", "darwin", "linux")


@pytest.fixture(autouse=True)
def _ffmpeg_name(monkeypatch):
    """플랫폼을 바꿔치기하면 ffmpeg 찾기도 그 플랫폼을 봄 — 명령의 모양만 보므로 이름으로 고정."""
    monkeypatch.setattr(movie_pipe_source, "ffmpeg_path", lambda: "ffmpeg")


@pytest.mark.parametrize("platform", PLATFORMS)
def test_every_platform_uses_the_same_command(monkeypatch, platform):
    """처음 열기의 명령 — 플랫폼마다 같은 글자 (Mac은 1.8.0 때의 명령 그대로)."""
    monkeypatch.setattr(sys, "platform", platform)
    assert _pipe_command("/clips/a.mov", "pipe:1")[1:] == ["-nostdin", "-v", "error", *COMMAND_TAIL]


@pytest.mark.parametrize("platform", PLATFORMS)
def test_every_platform_uses_the_same_restart_command(monkeypatch, platform):
    """탐색 재시작(-ss)의 명령도 같음."""
    monkeypatch.setattr(sys, "platform", platform)
    restart = _pipe_command("/clips/a.mov", "pipe:1", seek_seconds=4.5)
    assert restart[1:] == ["-nostdin", "-v", "error", "-ss", "4.500000", *COMMAND_TAIL]


def test_windows_decoder_has_no_thread_option(monkeypatch):
    """Windows에 조각 스레드를 되살리지 않게 — -i 앞(입력·디코더 옵션)에 스레드 옵션이 없음."""
    monkeypatch.setattr(sys, "platform", "win32")
    for command in (_pipe_command("/clips/a.mov", "pipe:1"), _pipe_command("/clips/a.mov", "pipe:1", seek_seconds=4.5)):
        options = command[:command.index("-i")]
        assert "-thread_type" not in options and "-threads" not in options
