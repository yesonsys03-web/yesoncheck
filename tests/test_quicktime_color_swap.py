"""'QuickTime과 같은 색 (Mac)'을 켜고 끌 때 열린 H.264를 그 자리에서 바꿔 끼움 — 켜면 VideoToolbox 네이티브로, 끄면 cv2로
(VideoPlayer.swap_movie_captures_for_color — set_quicktime_color ④), 그리고 재생 디코더 바꿔 끼우기(switch_decoder)·GL 폴백·색 실패와의 조합
(swap_movie_captures_for_decoder의 후보 규칙: 게이트가 이 창의 색 허용 코덱으로 통과하거나 지금 캡처가 네이티브 H.264).

열기는 진짜 길(_open_movie_capture → _native_or_pipe_capture)을 그대로 타고, 바꿔치기는 둘뿐: ffprobe(movie_pipe_source·player_playback의
probe_movie — 파일 이름으로 codec을 고른 가짜 probe; 시험 영상은 cv2가 쓴 mp4v라 진짜 ffprobe는 h264·prores라고 하지 않음)와 네이티브 열기
(mac_native_source.open_native_capture — probe의 codec을 단 FakeNativeCapture, 진짜 NativeVTCapture.codec처럼). 그래서 H.264 면은
'가짜 probe codec="h264" + 진짜 cv2 캡처', 네이티브로 연 H.264는 'codec="h264"를 단 FakeNativeCapture'.
색 설정은 Mac 전용(mac_color.active()는 darwin에서만 참, set_quicktime_color는 macOS 밖 RuntimeError)이라 모듈째 Mac에서만.
conftest가 고정한 YESONCHECK_MAC_COLOR=off·YESONCHECK_MAC_NATIVE=off는 지워(auto — 설정·디코더 캐시를 따름) 진짜 판단을 쓴다.
"""

import os
import sys
from fractions import Fraction
from types import SimpleNamespace

import cv2
import pytest
from PyQt5.QtCore import QTimer

from tests.conftest import write_test_video
from tests.test_gl_color import GainGL
from tests.test_gl_video_item import gl_contexts, recording_gl, shown  # noqa: F401 — color_item이 쓰는 픽스처
from tests.test_gl_video_item_color import color_item  # noqa: F401 — 가짜 GL로 그리는 스트림 아이템(픽스처)
from tests.native_fakes import (  # noqa: F401 (new_player: 픽스처)
    FAKE_FRAME_COUNT,
    FAKE_HEIGHT,
    FAKE_WIDTH,
    IDLE_TIMER_MS,
    FakeNativeCapture,
    new_player,
    spy_frames,
)
from tests.test_mac_app_events import wait_until
from tests.test_sequence_capture import make_seq
from tests.test_work_paths_ui import make_config
from yesoncheck import (
    gl_video_item, mac_color, mac_colorsync, mac_h264_gain, mac_native_gate, mac_native_source, movie_pipe_source, player_playback, ui_text,
)
from yesoncheck.frame_handles import NativeHandle, native_surface_of, wrap_native
from yesoncheck.gl_video_item import VIDEO_ITEM_ENV
from yesoncheck.mac_native_source import NativeCaptureError
from yesoncheck.movie_pipe_source import SOURCE_MODE_ENV, MovieProbe
from yesoncheck.sequence_source import ImageSequenceCapture
from yesoncheck.video_widget import VIEWPORT_ENV

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="색 설정은 Mac 전용 (mac_color.active()는 darwin에서만 참)")

COLOR_SWAP_LOG = "[재생] 색 전환: "
BASIS_LOG = "[색] 기준: "
BASIS = mac_color.ColorBasis("K709", "CoreMedia709", space=None)


def fake_probe(codec, pix_fmt=None):
    """게이트(②~⑥·⑦′·⑨)를 통과하는 가짜 probe — codec만 고름 (tests/test_decoder_swap.fake_probe와 같은 값, 단 H.264의 픽셀 형식은 색 허용
    목록의 yuv420p — 게이트 ⑦′, F3). pix_fmt를 주면 그 값."""
    if pix_fmt is None:
        pix_fmt = "yuv420p" if codec == "h264" else "yuv422p10le"
    return MovieProbe(codec=codec, width=FAKE_WIDTH, height=FAKE_HEIGHT, r=Fraction(24), avg=Fraction(24),
                      nb_frames=FAKE_FRAME_COUNT, duration_ts=FAKE_FRAME_COUNT * 512, time_base=Fraction(1, 12288),
                      video_start=0.0, format_start=0.0, rotation=0, sar_ok=True, pix_fmt=pix_fmt, codec_tag="apcn")


class ColorNativeCapture(FakeNativeCapture):
    """네이티브로 연 캡처의 대역 — NativeVTCapture처럼 codec(= probe.codec)과 color_basis(색이 걸린 창의 열 때 기록 '[색] 기준')."""

    def __init__(self, frames, codec):
        super().__init__(frames)
        self.codec = codec

    def color_basis(self):
        return BASIS


def forbid(monkeypatch, owner, name, hits):
    """불리면 hits에 이름을 남기고 AssertionError — 슬롯이 예외를 삼켜도(색 실패 슬롯은 BaseException을 받음) hits로 드러남."""
    def forbidden(*args, **kwargs):
        hits.append(name)
        raise AssertionError(f"{name}이(가) 불리면 안 됩니다")

    monkeypatch.setattr(owner, name, forbidden)


@pytest.fixture
def world(new_player, dialogs, tmp_path, monkeypatch, qapp):  # noqa: F811 (new_player: 픽스처)
    """색 시험용 창을 만드는 함수 → SimpleNamespace(player, probes, natives, sides, reads).

    make(a="h264", b=None, color=False, viewport="gl"): a·b는 열 면의 코덱("h264"·"prores", b=None이면 A만) — 진짜 열기 길로 엶.
    color=True면 창을 만들기 전에 색을 켬(prefs.json에서 읽은 것처럼). b가 있으면 와이프 체크를 켜고 처음으로 다시 탐색(B의 0번까지 읽음).
    재생 중 상태로 둠(타이머 — 저절로 울리지 않음). probes.calls: ffprobe가 받은 경로(열기·바꿔 끼움 모두), natives: 네이티브로 연 (경로, codec),
    sides: 스트림 아이템의 set_sides 기록. probes.pix_fmts: 파일 이름 → probe의 픽셀 형식(없으면 fake_probe 기본). probes.fail: ffprobe가 못 읽을 파일 이름(RuntimeError), native_error: 네이티브 열기가 낼 예외(None이면 엶)."""
    monkeypatch.setenv(VIEWPORT_ENV, "gl")
    monkeypatch.delenv(VIDEO_ITEM_ENV, raising=False)
    monkeypatch.delenv("YESONCHECK_MAC_COLOR", raising=False)
    monkeypatch.delenv(mac_native_gate.NATIVE_MODE_ENV, raising=False)  # auto — 디코더 캐시(기본 videotoolbox)를 따름
    rec = SimpleNamespace(player=None, probes=SimpleNamespace(calls=[], codecs={}, pix_fmts={}, fail=set()), natives=[], sides=[], reads=[],
                          native_error=None)
    side_of = {}  # 파일 이름 → 면

    def probe(path):
        rec.probes.calls.append(path)
        if os.path.basename(path) in rec.probes.fail:
            raise RuntimeError(f"ffprobe가 파일을 읽지 못함 (종료 코드 1): {path}")
        return fake_probe(rec.probes.codecs[os.path.basename(path)], rec.probes.pix_fmts.get(os.path.basename(path)))

    def open_native(path, given):
        rec.natives.append((path, given.codec))
        if rec.native_error is not None:
            raise rec.native_error
        return ColorNativeCapture(spy_frames(FAKE_FRAME_COUNT, rec.reads, side_of[os.path.basename(path)]), given.codec)

    monkeypatch.setattr(movie_pipe_source, "probe_movie", probe)  # 열기 길(probe_for_open)
    monkeypatch.setattr(player_playback, "probe_movie", probe)  # 바꿔 끼움 길
    monkeypatch.setattr(mac_native_source, "open_native_capture", open_native)

    def make(a="h264", b=None, color=False, viewport="gl"):
        monkeypatch.setenv(VIEWPORT_ENV, viewport)
        if color:
            mac_color.set_preferred(True, mac_color.SOURCE_PREFS)
        player = rec.player = new_player(make_config(str(tmp_path), {}))
        widget = player.videoWidget
        if widget.video_item_stream:
            real_sides = widget.video_item.set_sides

            def recording_sides(fa, fb, axis, ratio):
                rec.sides.append(SimpleNamespace(a=fa, b=fb, axis=axis, ratio=ratio))
                return real_sides(fa, fb, axis, ratio)

            monkeypatch.setattr(widget.video_item, "set_sides", recording_sides)
        for side, codec in (("A", a), ("B", b)):
            if codec is None:
                continue
            path = write_test_video(str(tmp_path / f"{codec}_{side.lower()}.mov"), frames=FAKE_FRAME_COUNT, size=(FAKE_WIDTH, FAKE_HEIGHT))
            side_of[os.path.basename(path)] = side
            rec.probes.codecs[os.path.basename(path)] = codec
            assert player.open_file(side, path) is True
        if b is not None:
            player.wipeCheckBox.setChecked(True)
            player.seek_to_frame(1)
        monkeypatch.setattr(player.timer, "start", lambda *args: QTimer.start(player.timer, IDLE_TIMER_MS))
        player.timer.start()
        return rec

    return make


def is_native_h264(cap):
    return isinstance(cap, ColorNativeCapture) and cap.codec == "h264"


def switch_decoder(player, name):
    """이 창의 유효 디코더를 name으로 두고 열린 캡처를 바꿔 끼움 — 2026-12-08 전에는 재생 디코더 메뉴(set_playback_decoder)가 하던 두 걸음,
    지금은 네이티브 그리기 실패의 자동 전환(_on_stream_paint_failed — ffmpeg 쪽)이 하는 것과 같은 길(캐시 → swap_movie_captures_for_decoder).
    바꿔 끼우기가 실패(False)하면 시험이 잘못 차린 것 — 그대로 단언.
    name이 videotoolbox인 호출(ffmpeg → VideoToolbox)은 제품에는 없는 방향 — swap_movie_captures_for_decoder는 방향을 가리지 않으므로 시험이 그 방향도 직접 걸어 봄."""
    source = mac_native_gate.SOURCE_GL_FALLBACK if name == "ffmpeg" else mac_native_gate.SOURCE_DEFAULT
    mac_native_gate.set_preferred_decoder(name, source=source)
    assert player.swap_movie_captures_for_decoder() is True


def test_turning_on_swaps_h264_to_native_at_same_frame(world, capsys):
    """색이 꺼진 창에서 cv2로 연 H.264 A를 18번째(번호 17)에서 메뉴로 켬 → 네이티브 H.264로 바꿔 끼움, 같은 번호·그 프레임, 옛 캡처는 놓음.
    기록: 색 전환 한 줄, '[색] 기준' 정확히 한 줄(바꾼 쪽은 바꿔 끼움이 기록 — ⑤가 다시 적지 않음).

    깨지는 변경: 켤 때 바꿔 끼우지 않으면 cv2 그대로; ⑤에서 바꾼 쪽을 빼지 않으면 기준 줄 둘."""
    rec = world(a="h264")
    player = rec.player
    old = player.cap_a
    assert type(old) is cv2.VideoCapture
    player.seek_to_frame(18)
    assert player.get_current_frame_index() == 17
    capsys.readouterr()

    player.quicktime_color_action.trigger()

    assert is_native_h264(player.cap_a) and not old.isOpened()
    assert player.get_current_frame_index() == 17 and player.frame_a is player.cap_a.frames[17]
    out = capsys.readouterr().out.splitlines()
    assert [line for line in out if line.startswith(COLOR_SWAP_LOG)] == [f"{COLOR_SWAP_LOG}A 캡처 바꿔 끼움 — h264_a.mov (17번)"]
    assert len([line for line in out if line.startswith(BASIS_LOG)]) == 1, out


def test_turning_on_h264_carries_the_process_gain_to_the_uniform(world, color_item, monkeypatch):  # noqa: F811 (color_item: 픽스처)
    """한 줄로 잇기: 색이 꺼진 창의 cv2 H.264(yuv420p)를 켬 → 네이티브로 바꿔 끼움 → 그 면의 진짜 ColorSlot(열 때의 probe)이 프로세스 배율
    (mac_h264_gain.gain — 가짜 0.995)을 줌 → 스트림 아이템이 그 값으로 유니폼을 걺(가짜 GL — 창의 아이템은 offscreen이라 그리지 않으므로 같은 면을
    color_item의 아이템에 넣어 그림).

    깨지는 변경: 바꿔 끼운 캡처가 probe를 칸에 넘기지 않으면 gain()이 1.0이라 유니폼이 걸리지 않음; 아이템이 배율을 셰이더에 넘기지 않아도 같음."""
    mac_color.set_preferred(False, mac_color.SOURCE_PREFS)  # color_item이 켜 둔 색 — 이 창은 꺼진 채 열고 메뉴로 켬
    monkeypatch.setattr(mac_h264_gain, "gain", lambda: 0.995)
    monkeypatch.setattr(mac_colorsync, "basis_from_format_description", lambda fd: BASIS)
    opened = mac_native_source.open_native_capture

    def open_with_slot(path, given):  # world의 가짜 캡처에 진짜 칸(열 때의 probe)을 단 손잡이 — NativeVTCapture처럼
        cap = opened(path, given)
        slot = mac_native_source.ColorSlot(object(), given)
        cap.frames = [wrap_native(f.native.keepalive, NativeHandle(f.native.iosurface, f.native.width, f.native.height, f.native.index,
                                                                    f.native.keepalive, color=slot)) for f in cap.frames]
        return cap

    monkeypatch.setattr(mac_native_source, "open_native_capture", open_with_slot)
    rec = world(a="h264")
    player = rec.player
    assert type(player.cap_a) is cv2.VideoCapture
    player.seek_to_frame(5)

    player.quicktime_color_action.trigger()

    assert is_native_h264(player.cap_a)
    frame = rec.sides[-1].a
    assert frame is player.frame_a and frame.native.color.gain() == 0.995
    color_item.gl.__class__ = GainGL
    color_item.item.set_surface(frame)
    calls = color_item.paint()
    assert [args for name, args in calls if name == "glUniform1f"] == [(2, 0.995)]
    assert color_item.item.color_failure_count == 0


def test_turning_off_swaps_native_h264_back_to_cv2(world):
    """색이 켜진 창에서 네이티브로 연 H.264 A를 끔 → cv2.VideoCapture로 바꿔 끼움, 같은 번호.

    깨지는 변경: 색 후보가 want 방향을 무시하면(늘 cv2 H.264만 봄) 네이티브 그대로."""
    rec = world(a="h264", color=True)
    player = rec.player
    old = player.cap_a
    assert is_native_h264(old)
    player.seek_to_frame(18)

    player.quicktime_color_action.trigger()

    assert type(player.cap_a) is cv2.VideoCapture and player.cap_a.isOpened() and not old.isOpened()
    assert player.get_current_frame_index() == 17


def test_toggle_keeps_playing_and_b_offset(world):
    """재생 중·와이프(X축)에서 B가 A보다 3장 뒤(A 23 / B 20): 켜서 둘 다 네이티브로 바꿔도 재생은 이어 가고(타이머 켜짐) A 23 / B 20 그대로 —
    화면(set_sides의 마지막 그림)도 그 쌍, 다음 틱은 B 21 (tests/test_decoder_swap.test_swap_keeps_wipe_b_offset과 같은 단언)."""
    rec = world(a="h264", b="h264")
    player = rec.player
    player.wipeXButton.setChecked(True)
    player.seek_to_frame(24)  # A·B 23
    player.cap_b.set(cv2.CAP_PROP_POS_FRAMES, 20)
    ok, raw_b = player.cap_b.read()
    assert ok
    player.frame_b = player.process_frame(raw_b)
    assert player.get_current_frame_index() == 23 and int(player.cap_b.get(cv2.CAP_PROP_POS_FRAMES)) == 21
    rec.sides.clear()

    player.quicktime_color_action.trigger()

    assert is_native_h264(player.cap_a) and is_native_h264(player.cap_b)
    assert player.timer.isActive()
    assert player.get_current_frame_index() == 23 and int(player.cap_b.get(cv2.CAP_PROP_POS_FRAMES)) == 21
    assert player.frame_b is player.cap_b.frames[20]
    last = rec.sides[-1]
    assert last.a is player.frame_a and last.b is player.frame_b and last.axis == "x"

    player.next_frame_playback()

    assert player.frame_a is player.cap_a.frames[24]
    assert int(player.cap_b.get(cv2.CAP_PROP_POS_FRAMES)) == 22 and player.frame_b is player.cap_b.frames[21]


def test_toggle_leaves_prores_and_sequences_alone(world, new_player, tmp_path, monkeypatch):  # noqa: F811
    """네이티브 ProRes(색과 무관하게 네이티브)와 이미지 시퀀스는 켜고 꺼도 그대로 — 열기·탐색 0번, ffprobe 0번."""
    rec = world(a="prores")
    player = rec.player
    old = player.cap_a
    assert isinstance(old, ColorNativeCapture) and old.codec == "prores"
    rec.probes.calls.clear()
    hits = []
    forbid(monkeypatch, player, "_open_movie_capture", hits)
    forbid(monkeypatch, player, "seek_to_frame", hits)

    player.quicktime_color_action.trigger()
    player.quicktime_color_action.trigger()

    assert hits == [] and player.cap_a is old and old.isOpened()
    assert rec.probes.calls == []

    seq_player = new_player(make_config(str(tmp_path / "seq_cfg"), {}))
    assert seq_player.open_file("A", make_seq(str(tmp_path / "shots"), "EX01_tk1", range(1, 7)))
    seq_cap = seq_player.cap_a
    assert isinstance(seq_cap, ImageSequenceCapture)
    forbid(monkeypatch, seq_player, "_open_movie_capture", hits)
    forbid(monkeypatch, seq_player, "seek_to_frame", hits)

    seq_player.quicktime_color_action.trigger()
    seq_player.quicktime_color_action.trigger()

    assert hits == [] and seq_player.cap_a is seq_cap
    assert rec.probes.calls == []


@pytest.mark.parametrize("condition", ["decoder_ffmpeg", "movie_source_cv2", "raster"])
def test_toggle_does_nothing_off_the_conditions(world, monkeypatch, condition):
    """조건(설계 1) 하나라도 아니면 켜도 H.264(cv2)를 바꾸지 않음: 재생 디코더 ffmpeg·YESONCHECK_MOVIE_SOURCE=cv2·GL이 아닌 창(raster — 메뉴가
    비활성이라 함수를 바로 부름) — 캡처 그대로, ffprobe 0번.

    깨지는 변경: 색 바꿔 끼움이 디코더·킬 스위치·창 종류를 보지 않으면 ffprobe가 불리고 열기 금지에 걸림."""
    rec = world(a="h264", viewport="raster" if condition == "raster" else "gl")
    player = rec.player
    old = player.cap_a
    assert type(old) is cv2.VideoCapture
    if condition == "decoder_ffmpeg":
        mac_native_gate.set_preferred_decoder("ffmpeg", source=mac_native_gate.SOURCE_GL_FALLBACK)
    elif condition == "movie_source_cv2":
        monkeypatch.setenv(SOURCE_MODE_ENV, "cv2")
    rec.probes.calls.clear()
    hits = []
    forbid(monkeypatch, player, "_open_movie_capture", hits)

    player.set_quicktime_color(True)

    assert hits == [] and player.cap_a is old and old.isOpened()
    assert rec.probes.calls == []


def test_color_failure_does_not_swap(world, monkeypatch):
    """색 실패(걸쇠 — 이 창만 변환 없이) 뒤에도 네이티브 H.264는 그대로 — 색 실패 길에서는 바꿔 끼우지 않음(장부 Ruling: 네이티브인 채 변환 없이 그림).

    깨지는 변경: _on_color_failed에서 바꿔 끼우면 열기 금지(hits)."""
    rec = world(a="h264", color=True)
    player = rec.player
    old = player.cap_a
    assert is_native_h264(old)
    hits = []
    forbid(monkeypatch, player, "_open_movie_capture", hits)

    player._on_color_failed("X")

    assert hits == [] and player.cap_a is old and old.isOpened()


def test_turning_on_again_after_color_failure_keeps_native_h264(world, monkeypatch):
    """색 실패 뒤 메뉴로 다시 켬(다시 시도) — H.264는 이미 네이티브라 다시 열지 않음(바꿔 끼움은 방향이 바뀌는 쪽만: 켬 → cv2인 H.264, 끔 → 네이티브 H.264).

    깨지는 변경: 색 후보가 want 방향을 무시하면 이미 네이티브인 H.264를 다시 엶(열기 금지)."""
    rec = world(a="h264", color=True)
    player = rec.player
    player._on_color_failed("X")
    old = player.cap_a
    assert is_native_h264(old) and not player.quicktime_color_action.isChecked()
    hits = []
    forbid(monkeypatch, player, "_open_movie_capture", hits)

    player.quicktime_color_action.trigger()

    assert mac_color.active()
    assert hits == [] and player.cap_a is old and old.isOpened()


def test_ten_bit_h264_stays_cv2_through_color_and_decoder_swaps(world, monkeypatch, capsys):
    """10비트 H.264(yuv420p10le — 게이트 ⑦′ 밖)는 색을 켜도, 켠 창에서 재생 디코더를 ffmpeg → VideoToolbox로 바꿔도 cv2 그대로 —
    바꿔 끼우기의 후보 판정(swap_movie_captures_for_color·_for_decoder)이 열기와 같은 게이트를 씀: 네이티브 열기 0번, 캡처 그대로.
    색을 켠 채 다시 열어도 cv2(사유 '⑦′' 한 줄 + '[색] 변환 없음').

    깨지는 변경: 바꿔 끼우기가 코덱만 보면 네이티브 열기가 불림(진짜 VideoToolbox면 '영상을 열 수 없음(네이티브)' 창).
    (videotoolbox 방향은 제품에는 없음 — 바꿔 끼우기의 후보 판정이 그 방향에서도 게이트를 지키는지 봄.)"""
    rec = world(a="h264")
    player = rec.player
    rec.probes.pix_fmts["h264_a.mov"] = "yuv420p10le"
    old = player.cap_a
    assert type(old) is cv2.VideoCapture

    player.quicktime_color_action.trigger()
    assert player._color_native_codecs() == mac_native_gate.COLOR_CODECS
    switch_decoder(player, "ffmpeg")
    switch_decoder(player, "videotoolbox")

    assert rec.natives == [] and player.cap_a is old and old.isOpened()

    capsys.readouterr()
    assert player.open_file("A", player.filename_a) is True
    out = capsys.readouterr().out
    assert type(player.cap_a) is cv2.VideoCapture and rec.natives == []
    assert f"{mac_native_source.NATIVE_LOG_PREFIX} 아님 — ⑦′" in out and "(yuv420p10le)" in out, out
    assert f"{mac_color.LOG_PREFIX} 변환 없음" in out, out


def test_decoder_switch_with_color_on_moves_h264(world):
    """색이 켜진 창: 재생 디코더를 ffmpeg로 → 네이티브 H.264가 cv2로, 다시 VideoToolbox로 → 네이티브 H.264로 — 같은 번호.
    (VideoToolbox로 되돌리는 방향은 제품에는 없음 — 바꿔 끼우기 함수가 방향과 무관하게 같은 번호로 바꿔 끼우는지를 봄.)"""
    rec = world(a="h264", color=True)
    player = rec.player
    assert is_native_h264(player.cap_a)
    player.seek_to_frame(31)

    switch_decoder(player, "ffmpeg")

    assert type(player.cap_a) is cv2.VideoCapture and player.get_current_frame_index() == 30

    switch_decoder(player, "videotoolbox")

    assert is_native_h264(player.cap_a) and player.get_current_frame_index() == 30


def test_gl_fallback_moves_native_h264_to_cv2(world):
    """색이 켜진 창의 네이티브 그리기 실패 폴백(이 창만 ffmpeg) → 네이티브 H.264도 cv2로 바꿔 끼움."""
    rec = world(a="h264", color=True)
    player = rec.player
    assert is_native_h264(player.cap_a)
    player.seek_to_frame(9)

    player._on_stream_paint_failed(True)

    assert type(player.cap_a) is cv2.VideoCapture and player.get_current_frame_index() == 8


def test_decoder_switch_after_color_failure_moves_native_h264(world):
    """색 실패(이 창은 더 이상 H.264를 네이티브로 열지 않음) 뒤 재생 디코더 ffmpeg → 남은 네이티브 H.264를 cv2로 옮김(장부 Ruling).

    깨지는 변경: 디코더 후보에서 '지금 캡처가 네이티브 H.264'를 빼면(게이트만 보면 — 색 실패 창은 허용 코덱이 없어 h264 음성) 그대로."""
    rec = world(a="h264", color=True)
    player = rec.player
    player._on_color_failed("X")
    assert is_native_h264(player.cap_a)

    switch_decoder(player, "ffmpeg")

    assert type(player.cap_a) is cv2.VideoCapture


def test_mixed_wipe_becomes_both_native(world):
    """A 네이티브 ProRes + B cv2 H.264 와이프에서 켬 → B도 네이티브 H.264, 마지막 그림(set_sides)의 두 면 모두 네이티브 손잡이."""
    rec = world(a="prores", b="h264")
    player = rec.player
    old_a = player.cap_a
    assert type(player.cap_b) is cv2.VideoCapture
    player.wipeXButton.setChecked(True)  # 축이 꺼지면 B를 그리지 않음
    rec.sides.clear()

    player.quicktime_color_action.trigger()

    assert player.cap_a is old_a
    assert player.cap_b.codec == "h264"
    last = rec.sides[-1]
    assert native_surface_of(last.a) is not None and native_surface_of(last.b) is not None


def test_swap_error_does_not_escape_the_menu_slot(world, dialogs, monkeypatch):
    """바꿔 끼우다 예상 못 한 오류(RuntimeError) — 메뉴 슬롯 밖으로 나가지 않고(trigger가 예외 없이 끝남) 오류 창 한 번, 설정은 저장·적용된 채."""
    rec = world(a="h264")
    player = rec.player

    def broken():
        raise RuntimeError("바꿔 끼움 깨짐")

    monkeypatch.setattr(player, "swap_movie_captures_for_color", broken)
    dialogs.criticals.clear()

    player.quicktime_color_action.trigger()

    wait_until(lambda: len(dialogs.criticals) >= 1)
    assert len(dialogs.criticals) == 1 and "바꿔 끼움 깨짐" in dialogs.criticals[0]
    assert mac_color.preferred() == (True, "prefs.json")


def test_decoder_swap_probe_failure_window_text_unchanged(world, dialogs):
    """디코더 전환의 ffprobe 실패 창은 1eb6382의 글 그대로 — 제목 '재생 디코더를 바꾸지 못함', 본문 '재생 디코더를 바꾸려고 영상 A를 …'(트레이스백 앞까지 전문).

    깨지는 변경: 색 전환과 함께 쓰는 ffprobe 처리(_probe_for_swap)가 본문 앞말을 label로 만들면 첫머리가 바뀜."""
    rec = world(a="prores")
    player = rec.player
    rec.probes.fail.add(os.path.basename(player.filename_a))
    dialogs.messages.clear()

    assert player.swap_movie_captures_for_decoder() is False

    [(kind, title, text)] = dialogs.messages
    path = player.filename_a
    assert (kind, title) == ("critical", "재생 디코더를 바꾸지 못함")
    assert text.startswith(f"재생 디코더를 바꾸려고 영상 A를 ffprobe로 확인하다 실패해 지금 캡처 그대로 둡니다 (새 설정은 다음에 열 때부터): {path}\n"
                           f"이유: RuntimeError: ffprobe가 파일을 읽지 못함 (종료 코드 1): {path}\n\nTraceback"), text


def test_swap_error_after_swapping_does_not_note_twice(world, dialogs, monkeypatch, capsys):
    """④가 A를 바꿔 끼운 뒤 예외를 내면(report_from_handler로 받은 길) ⑤의 열 때 기록을 건너뜀 — '[색] 기준' 줄은 바꿔 끼움이 남긴 한 줄뿐.

    깨지는 변경: 예외 뒤에도 ⑤를 돌면(바꾼 쪽을 모름) 이미 바꾼 A의 기준 줄이 둘."""
    rec = world(a="h264")
    player = rec.player
    real = player.swap_movie_captures_for_color

    def swap_then_break():
        real()
        raise RuntimeError("바꾼 뒤 깨짐")

    monkeypatch.setattr(player, "swap_movie_captures_for_color", swap_then_break)
    dialogs.criticals.clear()
    capsys.readouterr()

    player.quicktime_color_action.trigger()

    wait_until(lambda: len(dialogs.criticals) >= 1)
    assert is_native_h264(player.cap_a)
    assert len([line for line in capsys.readouterr().out.splitlines() if line.startswith(BASIS_LOG)]) == 1


def test_turning_on_probe_failure_keeps_capture_and_says_so(world, dialogs, capsys):
    """켤 때 H.264를 가르는 ffprobe가 실패: 창 'QuickTime 색으로 바꾸지 못함' 한 번, 캡처 그대로, 기록 '[색] 바꿔 끼우지 못한 쪽이 있음 — …' 한 줄."""
    rec = world(a="h264")
    player = rec.player
    old = player.cap_a
    rec.probes.fail.add(os.path.basename(player.filename_a))
    dialogs.messages.clear()
    capsys.readouterr()

    player.quicktime_color_action.trigger()

    assert [title for _, title, _ in dialogs.messages] == ["QuickTime 색으로 바꾸지 못함"]
    assert player.cap_a is old and old.isOpened()
    out = capsys.readouterr().out.splitlines()
    assert out.count("[색] 바꿔 끼우지 못한 쪽이 있음 — 그 쪽은 다음에 열 때부터") == 1, out


def test_turning_on_native_open_failure_is_loud_then_cv2_at_same_frame(world, dialogs):
    """켤 때 H.264를 네이티브로 열지 못함(NativeCaptureError): 창 '영상을 열 수 없음(네이티브)' 한 번(열기 길의 큰 소리 폴백), 결과는 다시 연 cv2·같은 번호."""
    rec = world(a="h264")
    player = rec.player
    old = player.cap_a
    player.seek_to_frame(13)
    rec.native_error = NativeCaptureError("AVAssetReader 시작 실패", player.filename_a)
    dialogs.messages.clear()

    player.quicktime_color_action.trigger()

    assert [title for _, title, _ in dialogs.messages] == ["영상을 열 수 없음(네이티브)"]
    assert type(player.cap_a) is cv2.VideoCapture and player.cap_a.isOpened()
    assert player.cap_a is not old and player.get_current_frame_index() == 12


def test_mixed_wipe_state_clears_after_turning_on(world):
    """와이프 섞임(A 네이티브 ProRes + B cv2 H.264 — 한쪽만 변환할 수 있음) 상태에서 켜면 B도 네이티브라 섞임이 풀리고 메뉴 툴팁에 섞임 줄이 없음.
    offscreen은 paint가 없어, 아이템이 paint에서 하는 일(_note_wipe_mixed(_wipe_mixed(지금 면)))을 바로 부름."""
    rec = world(a="prores", b="h264")
    player = rec.player
    item = player.videoWidget.video_item
    player.wipeXButton.setChecked(True)
    item._note_wipe_mixed(gl_video_item._wipe_mixed(item._sides))
    wait_until(lambda: player._color_wipe_mixed is True)

    player.quicktime_color_action.trigger()
    item._note_wipe_mixed(gl_video_item._wipe_mixed(item._sides))
    wait_until(lambda: player._color_wipe_mixed is False)

    assert player.cap_b.codec == "h264"
    assert player.quicktime_color_action.isChecked()
    assert ui_text.text(mac_color.WIPE_MIXED_TIP_KEY) not in player.quicktime_color_action.toolTip()
