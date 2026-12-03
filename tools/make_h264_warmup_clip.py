#!/usr/bin/env python3
"""H.264 디코더 미리 깨우기 클립 만들기 — 개발 도구 (앱에 들어가지 않음; 만든 클립은 저장소에 넣음).

사용: PATH에 ffmpeg·ffprobe를 둔 채(예: vendor/ffmpeg/x86_64) ~/coding/p310_tf/bin/python tools/make_h264_warmup_clip.py

- 합성 그림만(회색 바탕 + 회색 띠 — 저장소가 공개): 320×180·12장·24fps·libx264 High·yuv420p·bt709 태그, 메타데이터·오디오 없음, +faststart.
- 만든 뒤 ffprobe로 읽어 yesoncheck/mac_decoder_warmup의 상수(코덱·크기·장수·속도)와 같은지 확인 — 다르면 SystemExit
  (깨울 때는 ffprobe를 돌리지 않고 그 상수 probe를 씀). 클립을 바꾸면 상수도 함께.
"""
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from yesoncheck import mac_decoder_warmup  # noqa: E402


def make(path):
    width, height = mac_decoder_warmup.CLIP_SIZE
    band_y, band_h = height * 2 // 5, height // 5
    source = (f"color=c=0x808080:s={width}x{height}:r={mac_decoder_warmup.CLIP_FPS},"
              f"drawbox=x=0:y={band_y}:w={width}:h={band_h}:color=0x404040:t=fill,format=yuv420p,"
              # 프레임의 색 속성을 bt709로 — 번들 ffmpeg 9.0.2는 출력 옵션(-color_primaries·-color_trc)만으로는 원색·전달 태그를 쓰지 않았음(실측)
              "setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709:range=tv")
    command = ["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", source,
               "-frames:v", str(mac_decoder_warmup.CLIP_FRAMES), "-an", "-map_metadata", "-1",
               "-fflags", "+bitexact", "-flags:v", "+bitexact",
               "-c:v", "libx264", "-profile:v", "high", "-pix_fmt", "yuv420p",
               "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
               "-movflags", "+faststart", path]
    subprocess.run(command, check=True)


def check(path):
    command = ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", path]
    info = json.loads(subprocess.run(command, check=True, capture_output=True).stdout)
    streams = info["streams"]
    if [s["codec_type"] for s in streams] != ["video"]:
        raise SystemExit(f"영상 트랙 하나만 있어야 합니다: {[s['codec_type'] for s in streams]}")
    video = streams[0]
    width, height = mac_decoder_warmup.CLIP_SIZE
    fps = mac_decoder_warmup.CLIP_FPS
    expected = {"codec_name": "h264", "profile": "High", "pix_fmt": "yuv420p", "width": width, "height": height,
                "nb_frames": str(mac_decoder_warmup.CLIP_FRAMES), "r_frame_rate": f"{fps.numerator}/{fps.denominator}",
                "avg_frame_rate": f"{fps.numerator}/{fps.denominator}", "color_space": "bt709",
                "color_transfer": "bt709", "color_primaries": "bt709"}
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
