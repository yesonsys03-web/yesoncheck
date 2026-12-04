"""빠른 탐색 부품의 진짜 AVPlayer(AVPlayerBackend) — 번호 클립의 그린 번호가 정답 (PyObjC가 있는 Mac에서만, 없으면 모듈째 건너뜀).

준비(ReadyToPlay)에는 메인 런 루프가 돌아야 함(앱에서는 Qt 루프가 줌) — 시험은 NSRunLoop를 0.01초씩 돌려 state()가 ready가 될 때까지.
부품은 캡처(NativeVTCapture)의 애셋·_Movie를 같이 씀 — 번호·트랙 시작이 리더와 같은 출처.
"""
import ctypes
import os
import pathlib
import random
import subprocess
import sys
import threading
import time

import pytest

AVFoundation = pytest.importorskip("AVFoundation", reason="PyObjC 없음 — 진짜 AVPlayer 시험은 Mac lock을 설치한 환경에서")
import Foundation  # noqa: E402
import numpy as np  # noqa: E402

from tests import prores_clips  # noqa: E402
from yesoncheck import mac_native_source  # noqa: E402
from yesoncheck.frame_handles import native_surface_of, whole_surface_handle  # noqa: E402
from yesoncheck.mac_seek_fetcher import AVPlayerBackend, SeekFetcher  # noqa: E402
from yesoncheck.movie_pipe_source import probe_movie  # noqa: E402

PROJECT_ROOT = pathlib.Path(__file__).resolve().parents[1]
POS = 1  # cv2.CAP_PROP_POS_FRAMES
LATE_START_S = 0.5
EDIT_LIST_TRIM_S = 1.3  # GOP 12 번호 H.264의 앞 키프레임 뒤 — 패킷은 키프레임부터 들어가고 앞은 편집 목록이 감춤
DISTINCT_SURFACES_PER_OPEN_MAX = 8  # 한 번 열어 10번 이동하는 동안 본 서로 다른 표면 수의 상한 (스파이크 S5: 500번 이동에 2~3개)

_IOSURFACE = ctypes.CDLL("/System/Library/Frameworks/IOSurface.framework/IOSurface")
_IOSURFACE.IOSurfaceGetID.restype = ctypes.c_uint32
_IOSURFACE.IOSurfaceGetID.argtypes = [ctypes.c_void_p]


# ---------------------------------------------------------------- 클립 (session)

@pytest.fixture(scope="session")
def clips(tmp_path_factory):
    """이름 → 경로 (부를 때 한 번 만듦)."""
    folder = tmp_path_factory.mktemp("seek_fetcher")
    makers = {
        "prores200": lambda p: prores_clips.make_numbered_clip(p, count=200, color="bt709"),
        "h264_gop48": lambda p: prores_clips.make_numbered_h264(p, count=200, gop=48),
        "h264_gop250_23976": lambda p: prores_clips.make_numbered_h264(p, count=120, gop=250, fps="24000/1001"),
        "late_prores": lambda p: prores_clips.make_late_start(p, LATE_START_S),
        "late_h264": lambda p: prores_clips.make_late_start_h264(p, LATE_START_S),
        "edit_list": lambda p: prores_clips.make_edit_list(p, EDIT_LIST_TRIM_S),
    }
    made = {}

    def clip(name):
        if name not in made:
            path = str(folder / (name + (".mp4" if name.startswith("h264") or name == "edit_list" else ".mov")))
            makers[name](path)
            made[name] = path
        return made[name]
    return clip


# ---------------------------------------------------------------- 도구

def spin(seconds=0.01):
    Foundation.NSRunLoop.currentRunLoop().runUntilDate_(Foundation.NSDate.dateWithTimeIntervalSinceNow_(seconds))


def open_capture(path):
    return mac_native_source.NativeVTCapture(path, probe_movie(path))


def make_fetcher(cap):
    """캡처의 부품(new_seek_fetcher — 캡처의 애셋·_Movie)을 만들고 런 루프를 돌려 ready까지 (최대 READY_TIMEOUT_S — 넘으면 부품이 스스로 failed)."""
    fetcher = cap.new_seek_fetcher()
    assert isinstance(fetcher, SeekFetcher) and isinstance(fetcher._backend, AVPlayerBackend)
    while fetcher.state() == "pending":
        spin()
    assert fetcher.state() == "ready", fetcher.reason
    return fetcher


def drawn(frame):
    return prores_clips.frame_number(frame[..., :3])


def surface_id(frame):
    return _IOSURFACE.IOSurfaceGetID(native_surface_of(frame).iosurface)


def reader_frame(cap, n):
    assert cap.set(POS, n)
    ok, frame = cap.read()
    assert ok, f"리더가 {n}번을 주지 못했습니다"
    return frame


# ---------------------------------------------------------------- 번호

@pytest.mark.parametrize("name, count", [("prores200", 200), ("h264_gop48", 200), ("h264_gop250_23976", 120)])
def test_real_numbers_far_and_steps(clips, name, count):
    """먼 이동(고정 시드 60곳) + 이어진 ← 20번 + → 20번 — 부품이 준 프레임의 그린 번호 == 손잡이 번호 == n (ProRes·H.264 B 프레임·GOP 250·23.976).

    깨지는 변경: 탐색 시각이 번호와 다른 바탕 / 표시 시각을 확인하지 않아 앞 이동의 버퍼를 줌 / 손잡이에 받은 순서를 씀."""
    cap = open_capture(clips(name))
    fetcher = make_fetcher(cap)
    try:
        rng = random.Random(20261204)
        middle = count // 2
        targets = [rng.randrange(count) for _ in range(60)] + list(range(middle + 19, middle - 1, -1)) + list(range(middle + 1, middle + 21))
        wrong = [(n, drawn(f), f.native.index) for n in targets for f in [fetcher.fetch(n)] if drawn(f) != n or f.native.index != n]
        assert wrong == []
        assert fetcher.fetch_count == len(targets) - sum(1 for a, b in zip(targets, targets[1:]) if a == b)
    finally:
        fetcher.close()
        cap.release()


@pytest.mark.parametrize("name", ["late_prores", "late_h264", "edit_list"])
def test_real_late_start_and_edit_list_numbers(clips, name):
    """스파이크 S1의 두 갈래 파일.
    영상이 늦게 시작하는 파일(빈 첫 편집 — ProRes·H.264): 부품 번호 == 그린 번호 == 리더 번호 (부품의 탐색 시각도 0번 고침의 바탕 — 첫 비어
    있지 않은 segment의 시작). 편집 목록으로 앞을 자른 파일: 부품의 그림 == 같은 번호의 리더 그림(cv2만 1장 다른 원래 차이 — 네이티브
    게이트 ④가 이 파일을 뺌 — 그래서 단언은 '부품 == 리더').

    깨지는 변경: 부품이 트랙 timeRange의 시작을 바탕으로 seek — 늦음만큼(12장) 앞의 그림을 조용히 줌(스파이크 S1) / 부품과 리더가 다른 바탕."""
    path = clips(name)
    cap = open_capture(path)
    fetcher = make_fetcher(cap)
    late = name != "edit_list"
    try:
        assert cap._movie.starts_late is late
        for n in [0, 1, 2, 60, 119, 30, 29, 28, 100, 5]:  # 119: 늦게 시작하는 클립의 끝 (편집 목록 클립은 nb_frames가 실제보다 많아 끝을 쓰지 않음)
            got = fetcher.fetch(n)
            assert got.native.index == n
            theirs = drawn(reader_frame(cap, n))
            if late:
                assert (drawn(got), theirs) == (n, n)
            else:
                assert drawn(got) == theirs, n
    finally:
        fetcher.close()
        cap.release()


# ---------------------------------------------------------------- 픽셀·손잡이

@pytest.mark.parametrize("name", ["prores200", "h264_gop48"])
def test_real_bytes_equal_reader_frames(clips, name):
    """10곳 — 부품 프레임의 BGR == 같은 번호의 리더 프레임 BGR (최대 차 0: 같은 VideoToolbox 디코드·같은 32BGRA 출력 사전)."""
    cap = open_capture(clips(name))
    fetcher = make_fetcher(cap)
    try:
        for n in random.Random(7).sample(range(200), 10):
            ours = np.asarray(fetcher.fetch(n))[..., :3].astype(np.int16)
            theirs = np.asarray(reader_frame(cap, n))[..., :3].astype(np.int16)
            assert int(np.abs(ours - theirs).max()) == 0, n
    finally:
        fetcher.close()
        cap.release()


def test_real_frames_are_whole_surface_handles_with_color_slot(clips):
    """부품의 프레임은 리더와 같은 손잡이 — 표면 전체(whole_surface_handle — GL이 그대로 묶음), 번호 n, 색 칸은 그 캡처의 movie.color(같은 객체)."""
    cap = open_capture(clips("prores200"))
    fetcher = make_fetcher(cap)
    try:
        for n in (3, 150, 4):
            got = fetcher.fetch(n)
            handle = whole_surface_handle(got)
            assert handle is not None and handle is got.native
            assert handle.index == n and (handle.width, handle.height) == (320, 180)
            assert handle.color is cap._movie.color
            assert not got.flags.writeable
    finally:
        fetcher.close()
        cap.release()


def test_real_held_frames_stay_valid_after_more_fetches(clips):
    """4장을 쥐고 60번 더 이동해도 쥔 장의 그림은 그대로 — 손잡이(keepalive)가 버퍼를 쥐어 출력이 그 표면을 다시 쓰지 않음."""
    cap = open_capture(clips("prores200"))
    fetcher = make_fetcher(cap)
    try:
        held = {n: fetcher.fetch(n) for n in (10, 90, 170, 45)}
        rng = random.Random(3)
        for _ in range(60):
            fetcher.fetch(rng.randrange(200))
        assert {n: drawn(f) for n, f in held.items()} == {n: n for n in held}
    finally:
        fetcher.close()
        cap.release()


# ---------------------------------------------------------------- 수명

def test_real_open_close_50_no_surface_growth(clips):
    """만들기·준비·10번 이동·닫기를 50번 — 한 번 여는 동안 서로 다른 표면 ≤ DISTINCT_SURFACES_PER_OPEN_MAX(출력이 표면을 돌려 씀 — 버퍼가 새면
    이동마다 새 표면), 끝난 뒤 새로 남은 스레드 없음(부품은 스레드를 만들지 않음 — 폴링)."""
    cap = open_capture(clips("prores200"))
    before = {t.ident for t in threading.enumerate()}
    try:
        rng = random.Random(50)
        for _ in range(50):
            fetcher = make_fetcher(cap)
            surfaces = set()
            for _ in range(10):
                got = fetcher.fetch(rng.randrange(200))
                surfaces.add(surface_id(got))
                del got
            fetcher.close()
            assert len(surfaces) <= DISTINCT_SURFACES_PER_OPEN_MAX, surfaces
        deadline = time.monotonic() + 5
        while {t.ident for t in threading.enumerate()} - before and time.monotonic() < deadline:
            spin()
        left = [t.name for t in threading.enumerate() if t.ident not in before]
        assert left == []
    finally:
        cap.release()


def test_seek_fetcher_entry_prefetches_its_group(clips):
    """새 프로세스: 백엔드를 만든 뒤 묶음 PYOBJC_NAMES["mac_seek_fetcher"]의 이름이 모두 모듈 vars()에 있음 — 진입이 prefetch를 거름
    (첫 이름 찾기가 잠금 아래). 깨지는 변경: 백엔드가 prefetch 없이 frameworks()의 모듈만 씀."""
    path = clips("prores200")
    code = ("import importlib, functools\n"
            "from yesoncheck import mac_pyobjc as p, mac_native_source as m\n"
            "from yesoncheck.mac_seek_fetcher import AVPlayerBackend\n"
            "from yesoncheck.movie_pipe_source import probe_movie\n"
            f"path = {path!r}\n"
            "probe = probe_movie(path)\n"
            "fw = m.frameworks()\n"
            "movie = m._Movie(fw, path, probe.r, probe=probe)\n"
            "backend = AVPlayerBackend(fw, movie, functools.partial(m._wrap_pixel_buffer, fw, movie))\n"
            "print('MISSING', sorted(f'{k}.{n}' for k, ns in p.PYOBJC_NAMES['mac_seek_fetcher'].items() for n in ns\n"
            "                        if n not in vars(importlib.import_module(k))))\n"
            "print('DONE', 'mac_seek_fetcher' in p._PREFETCHED)\n"
            "backend.close()\n")
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")
    result = subprocess.run([sys.executable, "-c", code], cwd=PROJECT_ROOT, env=env, capture_output=True, text=True, encoding="utf-8",
                            timeout=300, check=False)
    assert result.returncode == 0, result.stderr
    assert "MISSING []" in result.stdout and "DONE True" in result.stdout, result.stdout
