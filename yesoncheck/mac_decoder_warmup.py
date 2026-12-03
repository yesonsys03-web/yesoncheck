"""(Mac) H.264 디코더 미리 깨우기 — 'QuickTime과 같은 색 (Mac)'이 켜진 창에서 첫 H.264 열기를 빠르게.

왜: 색이 걸린 GL 창은 H.264도 VideoToolbox 네이티브로 여는데(mac_native_gate ⑦′), 프로세스의 첫 AVFoundation·VideoToolbox 준비가
그 첫 열기에 얹혀 창마다 첫 H.264가 +0.2~0.45초 늦었음(스파이크 실측 — 첫 열기 약 285ms). 아주 작은 합성 클립을 한 번 열어 한 장
디코드해 두면 그 비용을 뒤에서 치르고, 그 뒤 첫 열기는 약 120ms(cv2 대비 약 +55ms).

언제: 색이 켜진 채 앱이 켜지면 app.start_color_prebuild가 LUT 미리 만들기 스레드에 run_in_background를 after로 넘김 — LUT를 다 만들고
'끝남'을 알린 **뒤** 같은 스레드에서(첫 그리기의 LUT get은 이것을 기다리지 않음). native_wanted()가 거짓이거나 파이프 모드가 cv2면
넘기지 않음(H.264를 네이티브로 열 일이 없음), 색이 꺼져 있으면 이 모듈은 불러지지도 않음.

실패: 최적화일 뿐 — 기록 한 줄(WARMUP_FAILED_LOG) + 트레이스백(stderr)만, 오류 창 없음, 예외를 스레드 밖으로 내지 않음. 색·재생은 그대로
(사용자 파일의 열기는 따로 열고 못 열면 그쪽이 크게 알림). 깨우기는 LUT 미리 만들기 스레드(color-lut-prebuild)에서 돌아 트레이스백에도
그 스레드 이름으로 보임.

알고 둘 것: 파일과 함께 새로 켠 창은 깨우기가 그 파일의 첫 열기와 겹침(LUT 미리 만들기가 첫 열기 바로 앞에 줄 서 있음) — 그때는 두
열기가 준비 비용을 나눠 받을 뿐 번호·그림은 그대로(tests/test_mac_decoder_warmup.py가 겹쳐 돌려 봄).

클립: decoder_warmup/h264_warmup.mov — tools/make_h264_warmup_clip.py가 만듦(합성 회색 그림, 몇 KB), 빌드는 spec이 Mac 앱에만 넣음.
깨울 때 ffprobe를 돌리지 않고 상수 probe(clip_probe)를 씀 — 클립을 바꾸면 상수도 함께(시험이 진짜 probe와 견줌).
PyObjC는 mac_native_source가 함수 안에서 늦게 부름 — 이 모듈은 어디서나 import됨.
"""
import os
import sys
import time
import traceback
from fractions import Fraction

from yesoncheck.movie_pipe_source import MovieProbe

CLIP_FOLDER = "decoder_warmup"
CLIP_NAME = "h264_warmup.mov"
CLIP_SIZE = (320, 180)
CLIP_FRAMES = 12
CLIP_FPS = Fraction(24)
CLIP_TIME_BASE = Fraction(1, 12288)  # 만든 클립의 ffprobe 값 (12장 × 512 = 0.5초)
CLIP_DURATION_TS = 6144
WARMED_LOG = "[색] H.264 디코더 미리 깨움: {ms:.0f}ms"
WARMUP_FAILED_LOG = "[색] H.264 디코더 미리 깨우기 실패 — 색·재생은 그대로: {reason}"


def clip_path():
    if getattr(sys, "frozen", False):
        return os.path.join(sys._MEIPASS, CLIP_FOLDER, CLIP_NAME)
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), CLIP_FOLDER, CLIP_NAME)


def clip_probe():
    """넣어 둔 클립의 MovieProbe — ffprobe 없이 상수로 (값은 tools/make_h264_warmup_clip.py가 확인한 그대로)."""
    width, height = CLIP_SIZE
    return MovieProbe(codec="h264", width=width, height=height, r=CLIP_FPS, avg=CLIP_FPS, nb_frames=CLIP_FRAMES,
                      duration_ts=CLIP_DURATION_TS, time_base=CLIP_TIME_BASE, video_start=0.0, format_start=0.0, rotation=0,
                      sar_ok=True, pix_fmt="yuv420p", color_space="bt709", color_range="tv", color_transfer="bt709",
                      color_primaries="bt709", codec_tag="avc1")


def warm_up():
    """클립을 NativeVTCapture로 열어(생성자가 첫 프레임까지 디코드) 닫음 → 걸린 ms. open_native_capture는 쓰지 않음 — 그 열기 기록 줄은
    사용자 파일이 네이티브로 열렸다는 표지. 실패는 NativeCaptureError 그대로."""
    from yesoncheck.mac_native_source import NativeVTCapture

    started = time.perf_counter()
    capture = NativeVTCapture(clip_path(), clip_probe())
    try:
        return (time.perf_counter() - started) * 1000.0
    finally:
        capture.release()


def run_in_background():
    """스레드 본문(LUT 미리 만들기 스레드의 after) — 성공은 WARMED_LOG 한 줄, 실패는 WARMUP_FAILED_LOG + 트레이스백(stderr), 내보내지 않음."""
    try:
        ms = warm_up()
    except BaseException as error:  # 최적화일 뿐 — 스레드 밖으로 내보내지 않고 크게 기록만 (모듈 설명)
        sys.stderr.write(WARMUP_FAILED_LOG.format(reason=f"{type(error).__name__}: {error}") + "\n"
                         + "".join(traceback.format_exception(error)))
        sys.stderr.flush()
        return
    print(WARMED_LOG.format(ms=ms), flush=True)
