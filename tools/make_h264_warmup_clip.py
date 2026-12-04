#!/usr/bin/env python3
"""H.264 디코더 미리 깨우기 클립 만들기 — 개발 도구 (앱에 들어가지 않음; 만든 클립은 저장소에 넣음).

사용: PATH에 ffmpeg·ffprobe를 둔 채(예: vendor/ffmpeg/x86_64) ~/coding/p310_tf/bin/python tools/make_h264_warmup_clip.py

- 합성 그림만(평평한 면 — 저장소가 공개): 320×180·12장·24fps·libx264 yuv420p·bt709 태그, 메타데이터·오디오 없음, +faststart.
  그림은 mac_decoder_warmup.PATCH_VALUES의 32px 면 50개(10열 × 5행, 아래 20줄은 회색 128 바탕) — H.264 RGB 배율 자가 보정
  (mac_h264_gain)이 VideoToolbox의 420v·32BGRA로 면 가운데를 읽음. 넣는 YUV를 rawvideo로 그대로 주고 -qp 1로 거의 무손실,
  8x8dct=0(libx264 기본 8x8dct 켬이면 극단 색 클립에서 VideoToolbox의 색차가 ffmpeg 디코드와 어긋난 일 — 스파이크 h264-bias-spike).
  -profile:v high는 상한일 뿐이라 High 전용 도구(8x8 변환)가 없으면 x264가 Main으로 적음 — 그래서 확인하는 프로파일은 Main.
- 만들기 전 면 값이 RGB 범위 안(정확한 값 [0.5, 254.5] — 잘리지 않음)인지 확인, 만든 뒤 ffprobe로 읽어 yesoncheck/mac_decoder_warmup의
  상수(코덱·크기·장수·속도·time_base·duration_ts)와 같은지 확인 — 다르면 SystemExit (깨울 때는 ffprobe를 돌리지 않고 그 상수 probe를
  씀). 클립을 바꾸면 상수도 함께.
"""
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import numpy as np  # noqa: E402

from yesoncheck import h264_gain, mac_decoder_warmup  # noqa: E402


def frame_yuv():
    """한 장의 yuv420p 바이트 — PATCH_VALUES를 PATCH_GRID에 행 우선으로, 나머지는 (128, 128, 128)."""
    width, height = mac_decoder_warmup.CLIP_SIZE
    size, (cols, rows) = mac_decoder_warmup.PATCH_SIZE, mac_decoder_warmup.PATCH_GRID
    values = mac_decoder_warmup.PATCH_VALUES
    if cols * size > width or rows * size > height or len(values) != cols * rows:
        raise SystemExit(f"면 {len(values)}개·격자 {cols}×{rows}·{size}px가 클립 {width}×{height}에 맞지 않습니다")
    exact = h264_gain.exact_rgb(np.array(values, dtype=np.float64))
    if not ((exact >= 0.5).all() and (exact <= 254.5).all()):
        bad = [values[i] for i in np.where(((exact < 0.5) | (exact > 254.5)).any(1))[0]]
        raise SystemExit(f"RGB 범위 밖으로 잘리는 면: {bad}")
    y = np.full((height, width), 128, np.uint8)
    u = np.full((height // 2, width // 2), 128, np.uint8)
    v = np.full((height // 2, width // 2), 128, np.uint8)
    half = size // 2
    for k, (yy, cb, cr) in enumerate(values):
        r, c = divmod(k, cols)
        y[r * size:(r + 1) * size, c * size:(c + 1) * size] = yy
        u[r * half:(r + 1) * half, c * half:(c + 1) * half] = cb
        v[r * half:(r + 1) * half, c * half:(c + 1) * half] = cr
    return y.tobytes() + u.tobytes() + v.tobytes()


def encode_command(path):
    """표준 입력의 rawvideo(yuv420p) CLIP_FRAMES장 → path. -qp 1·8x8dct=0 (모듈 설명), 태그·-profile:v high·bitexact·faststart는 예전 그대로."""
    width, height = mac_decoder_warmup.CLIP_SIZE
    fps = mac_decoder_warmup.CLIP_FPS
    return ["ffmpeg", "-nostdin", "-v", "error", "-y",
            "-f", "rawvideo", "-pix_fmt", "yuv420p", "-s", f"{width}x{height}", "-framerate", f"{fps.numerator}/{fps.denominator}",
            "-i", "pipe:0",
            # 프레임의 색 속성을 bt709로 — 번들 ffmpeg 9.0.2는 출력 옵션(-color_primaries·-color_trc)만으로는 원색·전달 태그를 쓰지 않았음(실측)
            "-vf", "setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709:range=tv",
            "-frames:v", str(mac_decoder_warmup.CLIP_FRAMES), "-an", "-map_metadata", "-1",
            "-fflags", "+bitexact", "-flags:v", "+bitexact",
            "-c:v", "libx264", "-profile:v", "high", "-pix_fmt", "yuv420p", "-qp", "1", "-x264-params", "8x8dct=0",
            "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
            "-movflags", "+faststart", path]


def make(path):
    subprocess.run(encode_command(path), input=frame_yuv() * mac_decoder_warmup.CLIP_FRAMES, check=True)


def check(path):
    command = ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", path]
    info = json.loads(subprocess.run(command, check=True, capture_output=True).stdout)
    streams = info["streams"]
    if [s["codec_type"] for s in streams] != ["video"]:
        raise SystemExit(f"영상 트랙 하나만 있어야 합니다: {[s['codec_type'] for s in streams]}")
    video = streams[0]
    width, height = mac_decoder_warmup.CLIP_SIZE
    fps = mac_decoder_warmup.CLIP_FPS
    expected = {"codec_name": "h264", "profile": "Main", "pix_fmt": "yuv420p", "width": width, "height": height,
                "nb_frames": str(mac_decoder_warmup.CLIP_FRAMES), "r_frame_rate": f"{fps.numerator}/{fps.denominator}",
                "avg_frame_rate": f"{fps.numerator}/{fps.denominator}", "color_space": "bt709",
                "color_transfer": "bt709", "color_primaries": "bt709",
                "time_base": f"{mac_decoder_warmup.CLIP_TIME_BASE.numerator}/{mac_decoder_warmup.CLIP_TIME_BASE.denominator}",
                "duration_ts": mac_decoder_warmup.CLIP_DURATION_TS}
    got = {key: video.get(key) for key in expected}
    if got != expected:
        raise SystemExit(f"클립이 mac_decoder_warmup의 상수와 다릅니다:\n  기대 {expected}\n  실제 {got}")
    print(f"{path}: {os.path.getsize(path)}바이트, {got}, time_base {video['time_base']}, duration_ts {video['duration_ts']}, "
          f"start {video.get('start_time')}/{info['format'].get('start_time')}")


def main():
    path = mac_decoder_warmup.clip_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    make(path)
    check(path)


if __name__ == "__main__":
    main()
