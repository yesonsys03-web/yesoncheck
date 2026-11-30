"""ffmpeg 파이프 명령의 디코더 스레드 방식 — Windows만 조각(slice) 스레드 (2026-11-09).

왜: Windows 선택 재생의 '[측정] 열기'에서 '첫 프레임'(ffmpeg가 첫 4K 프레임을 넘겨주기까지)이 평균 0.74초로 전환 시간의 약 70%였음. 기본
(프레임 스레드)은 여러 프레임을 동시에 디코드하느라 첫 장이 늦음 — 이 Mac(Intel 16 논리 코어)에서 4K ProRes 4444 첫 프레임 기본 0.56초 대
`-thread_type slice` 0.17초, 334장 연속은 기본 48~49fps 대 조각 52fps(OS 캐시에 올린 파일, 디코드 + bgr24). 재시작(뒤로 탐색·슬라이더)도
같은 첫 프레임을 기다리므로 함께 빨라짐. Windows 실측(사용자 PC, 4K 10개): 전환 1.10 → 0.61초, 파일마다 가장 긴 간격 75~98ms — 사용자 판정 '안정적'.
픽셀은 스레드 방식과 무관 — cv2와의 바이트 대조 시험(test_pipe_spike·test_movie_pipe_capture)이 지킴.
Mac은 그대로(사용자 요청 '맥 버전은 그대로 유지' — Mac 재생은 대부분 VideoToolbox이고, ffmpeg를 고른 창·HDR·주석 내보내기의 파이프는 예전 명령).
"""

import sys

import pytest

from yesoncheck import movie_pipe_source
from yesoncheck.movie_pipe_source import _pipe_command

OLD_COMMAND_TAIL = ["-i", "/clips/a.mov", "-map", "0:V:0", "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "bgr24", "pipe:1"]


@pytest.fixture(autouse=True)
def _ffmpeg_name(monkeypatch):
    """플랫폼을 바꿔치기하면 ffmpeg 찾기도 그 플랫폼을 봄 — 명령의 모양만 보므로 이름으로 고정."""
    monkeypatch.setattr(movie_pipe_source, "ffmpeg_path", lambda: "ffmpeg")


def _decoder_options(command):
    """-i 앞(입력·디코더 옵션)만."""
    return command[:command.index("-i")]


def test_windows_decoder_uses_slice_threads(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    options = _decoder_options(_pipe_command("/clips/a.mov", "pipe:1"))
    assert options[options.index("-thread_type") + 1] == "slice"


def test_windows_restart_command_uses_slice_threads_too(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    options = _decoder_options(_pipe_command("/clips/a.mov", "pipe:1", seek_seconds=4.5))
    assert options[options.index("-thread_type") + 1] == "slice"
    assert options[options.index("-ss") + 1] == "4.500000"


def test_mac_command_is_unchanged(monkeypatch):
    """Mac(그 밖의 OS도)은 예전 명령 글자 그대로 — 디코더 스레드 옵션 없음."""
    monkeypatch.setattr(sys, "platform", "darwin")
    command = _pipe_command("/clips/a.mov", "pipe:1")
    assert command[1:] == ["-nostdin", "-v", "error", *OLD_COMMAND_TAIL]
    restart = _pipe_command("/clips/a.mov", "pipe:1", seek_seconds=4.5)
    assert restart[1:] == ["-nostdin", "-v", "error", "-ss", "4.500000", *OLD_COMMAND_TAIL]


# ---------------------------------------------------------------- 진단 스위치 YESONCHECK_PIPE_THREAD_TYPE (2026-11-30 — Windows만)

THREAD_ENV = "YESONCHECK_PIPE_THREAD_TYPE"
SOCKET_ENV = "YESONCHECK_PIPE_SOCKET_KB"


def test_conftest_clears_the_diagnostic_switches():
    import os
    assert THREAD_ENV not in os.environ and SOCKET_ENV not in os.environ


@pytest.mark.parametrize("value", [None, "", "slice", "SLICE"])
def test_windows_default_and_slice_keep_slice_threads_before_input(monkeypatch, value):
    monkeypatch.setattr(sys, "platform", "win32")
    if value is not None:
        monkeypatch.setenv(THREAD_ENV, value)
    command = _pipe_command("/clips/a.mov", "pipe:1", seek_seconds=4.5)
    options = _decoder_options(command)
    assert options[options.index("-thread_type") + 1] == "slice"
    assert command.index("-thread_type") < command.index("-i")


@pytest.mark.parametrize("value", ["frame", "Frame"])
def test_windows_frame_leaves_thread_type_out(monkeypatch, value):
    """frame = ffmpeg 기본(프레임 스레드) — 옵션을 넣지 않음, 나머지는 Mac의 예전 명령과 같은 모양."""
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv(THREAD_ENV, value)
    assert "-thread_type" not in _pipe_command("/clips/a.mov", "pipe:1")
    assert _pipe_command("/clips/a.mov", "pipe:1")[1:] == ["-nostdin", "-v", "error", *OLD_COMMAND_TAIL]
    restart = _pipe_command("/clips/a.mov", "pipe:1", seek_seconds=4.5)
    assert restart[1:] == ["-nostdin", "-v", "error", "-ss", "4.500000", *OLD_COMMAND_TAIL]


def test_windows_bad_thread_type_is_a_value_error(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv(THREAD_ENV, "auto")
    with pytest.raises(ValueError, match=r"YESONCHECK_PIPE_THREAD_TYPE.*slice.*frame.*'auto'"):
        _pipe_command("/clips/a.mov", "pipe:1")


@pytest.mark.parametrize("value", ["frame", "slice", "nonsense", "", "4096"])
def test_mac_command_ignores_the_thread_switch(monkeypatch, value):
    """Mac은 환경 변수가 무엇이든(나쁜 값이어도) 예전 명령 글자 그대로."""
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setenv(THREAD_ENV, value)
    monkeypatch.setenv(SOCKET_ENV, value)
    assert _pipe_command("/clips/a.mov", "pipe:1")[1:] == ["-nostdin", "-v", "error", *OLD_COMMAND_TAIL]
    restart = _pipe_command("/clips/a.mov", "pipe:1", seek_seconds=4.5)
    assert restart[1:] == ["-nostdin", "-v", "error", "-ss", "4.500000", *OLD_COMMAND_TAIL]


@pytest.mark.parametrize("value, expected", [(None, "slice"), ("", "slice"), ("FRAME", "frame"), ("slice", "slice")])
def test_pipe_thread_type_values(monkeypatch, value, expected):
    if value is None:
        monkeypatch.delenv(THREAD_ENV, raising=False)
    else:
        monkeypatch.setenv(THREAD_ENV, value)
    assert movie_pipe_source.pipe_thread_type() == expected


# ---------------------------------------------------------------- 진단 스위치 YESONCHECK_PIPE_SOCKET_KB

@pytest.mark.parametrize("value, expected", [(None, 64 * 1024), ("", 64 * 1024), ("64", 64 * 1024), ("16", 16 * 1024),
                                             ("4096", 4096 * 1024), ("65536", 65536 * 1024), (" 128 ", 128 * 1024)])
def test_pipe_socket_bytes_values(monkeypatch, value, expected):
    if value is None:
        monkeypatch.delenv(SOCKET_ENV, raising=False)
    else:
        monkeypatch.setenv(SOCKET_ENV, value)
    assert movie_pipe_source.pipe_socket_bytes() == expected


@pytest.mark.parametrize("value", ["15", "65537", "0", "-64", "64.5", "64KB", "abc"])
def test_pipe_socket_bytes_rejects_bad_values(monkeypatch, value):
    monkeypatch.setenv(SOCKET_ENV, value)
    with pytest.raises(ValueError, match=rf"YESONCHECK_PIPE_SOCKET_KB.*16.*65536.*{value!r}"):
        movie_pipe_source.pipe_socket_bytes()


# ---------------------------------------------------------------- 시작 검증·기록 줄 (app.launch)

def no_window(**kwargs):
    raise AssertionError("나쁜 값인데 창을 만들었습니다")


@pytest.mark.parametrize("env, value", [(THREAD_ENV, "auto"), (SOCKET_ENV, "8")])
def test_launch_rejects_bad_switch_before_the_window(qapp, monkeypatch, env, value):
    """test_frame_cache_budget::test_launch_rejects_bad_frame_cache_mode와 같은 모양 — 나쁜 값은 시작 때 ValueError."""
    import re
    from yesoncheck import app as app_module

    monkeypatch.setattr(app_module, "VideoPlayer", no_window)
    monkeypatch.setenv(env, value)
    with pytest.raises(ValueError, match=re.escape(repr(value))):
        app_module.launch(["yesoncheck"])


class _StopBeforeWindow(Exception):
    pass


def launch_log(monkeypatch, capsys):
    """app.launch를 창 만들기 직전까지 돌려 그 사이의 stdout."""
    from yesoncheck import app as app_module

    def stop(**kwargs):
        raise _StopBeforeWindow

    monkeypatch.setattr(app_module, "VideoPlayer", stop)
    capsys.readouterr()
    with pytest.raises(_StopBeforeWindow):
        app_module.launch(["yesoncheck"])
    return capsys.readouterr().out


def test_launch_logs_non_default_switches(qapp, monkeypatch, capsys):
    monkeypatch.setenv(THREAD_ENV, "frame")
    monkeypatch.setenv(SOCKET_ENV, "4096")
    out = launch_log(monkeypatch, capsys)
    assert out.count("[재생] 파이프 진단 설정:") == 1
    assert "[재생] 파이프 진단 설정: 스레드 frame · 소켓 4096KB" in out


def test_launch_logs_when_only_one_switch_differs(qapp, monkeypatch, capsys):
    monkeypatch.setenv(SOCKET_ENV, "256")
    assert "[재생] 파이프 진단 설정: 스레드 slice · 소켓 256KB" in launch_log(monkeypatch, capsys)


@pytest.mark.parametrize("thread, kb", [(None, None), ("slice", "64"), ("SLICE", "")])
def test_launch_is_quiet_with_defaults(qapp, monkeypatch, capsys, thread, kb):
    for env, value in ((THREAD_ENV, thread), (SOCKET_ENV, kb)):
        if value is None:
            monkeypatch.delenv(env, raising=False)
        else:
            monkeypatch.setenv(env, value)
    assert "파이프 진단 설정" not in launch_log(monkeypatch, capsys)
