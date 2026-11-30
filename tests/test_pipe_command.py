"""ffmpeg 파이프 명령의 디코더 스레드 방식 — 모든 플랫폼이 ffmpeg 기본(프레임 스레드), 스레드 옵션 없음.

지난 일: 2026-11-09에 Windows만 `-thread_type slice`(조각 스레드)로 바꿨음 — 프레임 스레드는 여러 프레임을 함께 디코드하느라 첫 장이 늦어
선택 재생의 파일 전환이 1.10초였고 조각 스레드로 0.61초가 됐음(사용자 PC, 4K 10개).

되돌린 까닭 (2026-11-30, 사용자 결정 '바꾸고 2.2.1로 배포'): 같은 PC(8코어 16스레드)에서 4K ProRes 4444 31개를 이어서 재생한 네 번
(차례대로, 각 한 번): ① 조각 22.80fps(재생별 중앙 22.7, 62.5ms 넘는 틱 6.8%, 200ms 넘게 멈춘 재생 3개) ② 프레임 23.73fps(중앙 23.8, 3.0%,
0개) ③ 조각 + 전송 버퍼 4MB 22.92fps(중앙 23.1, 3.9%, 3개) ④ 프레임 + 전송 버퍼 4MB 21.91fps(중앙 23.8, 3.9%, 5개 — 눈으로도 멈춤이 보임).
같은 파일끼리 ① 대비 fps 차이의 중앙: ② +1.2, ③ 0.0, ④ +0.7. 한계: 스레드 방식만 다른 비교는 ①·② 한 번씩이고, ④의 평균이 낮은 것이
버퍼 탓인지는 가르지 못함(재생별 중앙은 두 프레임 실행이 같음). ffmpeg 단독으로는 조각 36.9fps·CPU 9.2코어분 대 프레임 40.2fps·8.4코어분.
재생 중 앱이 프레임을 기다린 시간은 네 번 모두 0이라(진단 빌드의 틱 분해) 공급이 모자란 것이 아니라, 조각 스레드가 CPU를 더 쓰고 한꺼번에
깨어나 앱의 그리기 쪽을 밀어낸 것으로 보임(추정). 대가: 첫 프레임 0.23 → 0.55초, 파일 전환 0.88 → 1.09초 — 열기·탐색 재시작이 모두 이 첫
프레임을 기다림. 사용자: 전환보다 고른 재생.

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
