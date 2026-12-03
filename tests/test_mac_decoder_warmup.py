"""H.264 디코더 미리 깨우기 (mac_decoder_warmup) — 넣어 둔 합성 클립·상수 probe·실패 규칙, 진짜 VideoToolbox로 한 장 디코드."""
import os
import subprocess
import sys
import threading

import numpy as np
import pytest

from tests import prores_clips
from yesoncheck import mac_decoder_warmup
from yesoncheck.mac_native_gate import COLOR_CODECS, native_ineligible_reason
from yesoncheck.mac_native_source import NativeCaptureError
from yesoncheck.movie_pipe_source import probe_movie


def probe_key(probe):
    return (probe.codec, probe.width, probe.height, probe.nb_frames, probe.r, probe.avg)


def test_clip_is_small_and_matches_the_constant_probe():
    """넣어 둔 클립이 작고, 진짜 ffprobe가 읽은 값이 상수 probe(깨울 때 ffprobe를 돌리지 않음)와 같고, 색이 걸린 창의 H.264 게이트를 통과.

    깨지는 변경: 클립을 다시 만들며 크기·장수·속도가 바뀌었는데 상수를 그대로 두면 NativeVTCapture가 probe와 다른 크기로 실패."""
    path = mac_decoder_warmup.clip_path()
    assert os.path.getsize(path) <= 20_000
    real, constant = probe_movie(path), mac_decoder_warmup.clip_probe()
    assert probe_key(real) == probe_key(constant) == ("h264", 320, 180, 12, 24, 24)
    assert native_ineligible_reason(real, COLOR_CODECS) is None, real
    assert (mac_decoder_warmup.CLIP_SIZE, mac_decoder_warmup.CLIP_FRAMES) == ((320, 180), 12)


def test_clip_path_in_a_frozen_app(monkeypatch, tmp_path):
    """빌드 앱은 sys._MEIPASS/decoder_warmup/h264_warmup.mov (spec이 넣는 자리), 소스는 모듈 옆."""
    source = mac_decoder_warmup.clip_path()
    assert source == os.path.join(os.path.dirname(os.path.abspath(mac_decoder_warmup.__file__)), "decoder_warmup", "h264_warmup.mov")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    assert mac_decoder_warmup.clip_path() == os.path.join(str(tmp_path), "decoder_warmup", "h264_warmup.mov")


def test_module_imports_without_pyobjc():
    """PyObjC를 막은 새 프로세스에서도 import되고 PyObjC 모듈이 불러지지 않음 (Windows 빌드의 모듈 검사가 import함 — PyObjC는 함수 안)."""
    code = ("import sys\n"
            "class Block:\n"
            "    def find_spec(self, name, path=None, target=None):\n"
            "        if name.split('.')[0] in ('objc', 'AVFoundation', 'CoreMedia', 'Quartz', 'Foundation', 'VideoToolbox'):\n"
            "            raise ImportError('막음: ' + name)\n"
            "sys.meta_path.insert(0, Block())\n"
            "from yesoncheck import mac_decoder_warmup\n"
            "print('RESULT', mac_decoder_warmup.CLIP_NAME, sorted(n for n in ('objc', 'AVFoundation') if n in sys.modules))\n")
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert result.stdout.strip().splitlines()[-1] == "RESULT h264_warmup.mov []"


@pytest.mark.parametrize("error", [NativeCaptureError("AVFoundation으로 영상을 열지 못했습니다", "/x/h264_warmup.mov"),
                                   KeyboardInterrupt("끊김")])
def test_failure_is_one_line_plus_traceback_and_does_not_raise(monkeypatch, capsys, error):
    """깨우기는 최적화일 뿐 — 실패는 기록 한 줄(`<종류>: <글>`) + 트레이스백(stderr)만, 예외를 스레드 밖으로 내지 않고 창도 없음."""
    def broken():
        raise error
    monkeypatch.setattr(mac_decoder_warmup, "warm_up", broken)
    assert mac_decoder_warmup.run_in_background() is None
    captured = capsys.readouterr()
    line = mac_decoder_warmup.WARMUP_FAILED_LOG.format(reason=f"{type(error).__name__}: {error}")
    assert captured.err.startswith(line + "\n") and "Traceback" in captured.err
    assert captured.out == ""


def test_warm_up_really_decodes_and_logs_no_open_line(capsys):
    """진짜 VideoToolbox로 클립 한 장 — ms > 0, 사용자 파일의 표지인 열기 기록 줄(`[재생] 네이티브`)은 남기지 않음. 성공 줄은 run_in_background가."""
    pytest.importorskip("AVFoundation", reason="PyObjC 없음 — 진짜 디코드는 Mac lock을 설치한 환경에서")
    assert mac_decoder_warmup.warm_up() > 0
    mac_decoder_warmup.run_in_background()
    captured = capsys.readouterr()
    assert "[재생] 네이티브" not in captured.out
    assert captured.out.startswith("[색] H.264 디코더 미리 깨움: ") and captured.out.rstrip().endswith("ms")
    assert "실패" not in captured.err


def test_warmup_alongside_main_thread_open(tmp_path, capsys):
    """깨우기 스레드와 메인 스레드의 H.264 열기·순차 읽기가 겹쳐도 둘 다 됨 — 번호가 그대로, 깨우기는 5초 안에 끝, 실패 기록 없음
    (파일과 함께 새로 켠 창은 깨우기가 첫 열기와 겹침 — 모듈 설명의 '알고 둘 것')."""
    pytest.importorskip("AVFoundation", reason="PyObjC 없음 — 진짜 디코드는 Mac lock을 설치한 환경에서")
    from yesoncheck.frame_handles import native_surface_of
    from yesoncheck.mac_native_source import open_native_capture

    path = str(tmp_path / "numbered_h264.mp4")
    prores_clips.make_numbered_h264(path, count=48, gop=12)
    probe = probe_movie(path)
    thread = threading.Thread(target=mac_decoder_warmup.run_in_background, name="warmup-test", daemon=True)
    thread.start()
    cap = open_native_capture(path, probe)
    try:
        numbers = []
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            assert prores_clips.frame_number(frame[..., :3]) == native_surface_of(frame).index
            numbers.append(native_surface_of(frame).index)
    finally:
        cap.release()
    thread.join(5)
    assert not thread.is_alive()
    assert numbers == list(range(48))
    assert "실패" not in capsys.readouterr().err


# ---------------------------------------------------------------- H.264 RGB 배율 (2026-12-03 덧붙임 — 클립 면·깨운 뒤 배율 구하기)

def test_background_resolves_gain_after_warming(monkeypatch, capsys):
    """깨우기 성공 줄 뒤 같은 스레드에서 mac_h264_gain.gain()을 한 번 — 첫 줄은 WARMED_LOG(깨운 시간이 배율 재기에 섞이지 않게 먼저)."""
    from yesoncheck import mac_h264_gain

    order = []
    monkeypatch.setattr(mac_decoder_warmup, "warm_up", lambda: order.append("warm") or 12.0)

    def fake_gain():
        order.append("gain")
        print("배율 줄")
        return 0.995

    monkeypatch.setattr(mac_h264_gain, "gain", fake_gain)
    assert mac_decoder_warmup.run_in_background() is None
    assert order == ["warm", "gain"]
    assert capsys.readouterr().out.splitlines() == [mac_decoder_warmup.WARMED_LOG.format(ms=12.0), "배율 줄"]


@pytest.mark.parametrize("error", [RuntimeError("배율 버그"), KeyboardInterrupt("끊김")])
def test_background_gain_bug_is_contained(monkeypatch, capsys, error):
    """배율 구하기의 예상 못 한 예외(gain()은 못 구하면 기본값을 주므로 버그뿐)는 GAIN_THREAD_FAILED_LOG + 트레이스백(stderr)만, 스레드 밖으로
    내지 않음 — 깨우기 성공 줄은 그대로."""
    from yesoncheck import mac_h264_gain

    monkeypatch.setattr(mac_decoder_warmup, "warm_up", lambda: 5.0)

    def broken():
        raise error

    monkeypatch.setattr(mac_h264_gain, "gain", broken)
    assert mac_decoder_warmup.run_in_background() is None
    captured = capsys.readouterr()
    assert captured.out == mac_decoder_warmup.WARMED_LOG.format(ms=5.0) + "\n"
    assert captured.err.startswith(mac_decoder_warmup.GAIN_THREAD_FAILED_LOG + "\n")
    assert "Traceback" in captured.err and str(error) in captured.err


def test_clip_patches_match_the_constants():
    """넣어 둔 클립의 첫 프레임을 ffmpeg로 풀어 면 가운데 YCbCr가 PATCH_VALUES와 ±1 — 면 50개(회색 25·유채색 25), 32px, 10×5, 모두 RGB 범위 안.

    깨지는 변경: 상수를 바꾸고 클립을 다시 만들지 않음 / 면 크기·격자가 클립과 어긋남."""
    from yesoncheck import h264_gain

    values = np.array(mac_decoder_warmup.PATCH_VALUES, dtype=np.float64)
    assert mac_decoder_warmup.PATCH_SIZE == 32 and mac_decoder_warmup.PATCH_GRID == (10, 5)
    assert values.shape == (50, 3)
    assert values[:25, 0].tolist() == np.round(np.linspace(30, 220, 25)).tolist() and (values[:25, 1:] == 128).all()
    exact = h264_gain.exact_rgb(values)
    assert (exact >= 0.5).all() and (exact <= 254.5).all()
    width, height = mac_decoder_warmup.CLIP_SIZE
    raw = subprocess.run([prores_clips.ffmpeg_exe(), "-v", "error", "-i", mac_decoder_warmup.clip_path(), "-frames:v", "1",
                          "-f", "rawvideo", "-pix_fmt", "yuv420p", "-"], capture_output=True, check=True).stdout
    assert len(raw) == width * height * 3 // 2
    y = np.frombuffer(raw[:width * height], np.uint8).reshape(height, width)
    u = np.frombuffer(raw[width * height:width * height * 5 // 4], np.uint8).reshape(height // 2, width // 2)
    v = np.frombuffer(raw[width * height * 5 // 4:], np.uint8).reshape(height // 2, width // 2)
    grid, size = mac_decoder_warmup.PATCH_GRID, mac_decoder_warmup.PATCH_SIZE
    my, sy = h264_gain.patch_centers(y, grid, size, 1)
    mu, su = h264_gain.patch_centers(u, grid, size // 2, 1)
    mv, sv = h264_gain.patch_centers(v, grid, size // 2, 1)
    got = np.hstack([my, mu, mv])
    assert np.abs(got - values).max() <= 1, np.abs(got - values).max(0)


def test_clip_encoder_has_no_8x8dct():
    """클립 인코드는 rawvideo 12장을 -qp 1 · 8x8dct=0으로 (libx264 기본 8x8dct 켬이면 극단 색에서 VideoToolbox의 색차가 어긋난 일 — 스파이크),
    넣어 둔 클립의 x264 설정 글에도 8x8dct=0."""
    import importlib.util

    script = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "make_h264_warmup_clip.py")
    spec = importlib.util.spec_from_file_location("make_h264_warmup_clip", script)
    make_h264_warmup_clip = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(make_h264_warmup_clip)
    command = make_h264_warmup_clip.encode_command("/tmp/x.mov")
    joined = " ".join(command)
    assert "-f rawvideo" in joined and "-pix_fmt yuv420p" in joined and "-s 320x180" in joined
    assert command[command.index("-qp") + 1] == "1"
    assert command[command.index("-x264-params") + 1] == "8x8dct=0"
    assert command[-1] == "/tmp/x.mov"
    with open(mac_decoder_warmup.clip_path(), "rb") as f:
        data = f.read()
    assert b"x264" in data and b"8x8dct=0" in data and b"8x8dct=1" not in data
