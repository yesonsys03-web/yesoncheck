"""네이티브 캡처(색을 켠 H.264·ProRes)의 드래그 미리보기 캐시 (과제 9 — 2026-12-04, 사용자 보고 '드래그 퍼포먼스가 떨어졌네 · 2.2.1이 훨씬 부드러워').

색 설정을 켜면 H.264도 NativeVTCapture로 열리는데, 그 프레임은 frame_cache에 들어가지 않아(4K ProRes용 설계 — copy() 33MB를 피하려고)
long-GOP H.264에서는 슬라이더를 뒤로 끌 때마다 리더 재시작(키프레임부터 디코드)이었음 — 칸마다 0.23~0.35초, cv2 길(2.2.1)은 캐시에서 약 0.01초.
그래서 캡처의 코덱이 h264인 네이티브 프레임은 frame_cache에 **같은 객체(손잡이째, 복사 없이)**로 넣는다 — 한도는 장수(cache_size)와 함께
바이트(NATIVE_DRAG_CACHE_BYTES — 표면 크기로 셈). ProRes 네이티브 프레임은 예전처럼 넣지 않음(test_native_player_paths.test_frame_cache_skips_native).

가짜 네이티브 캡처(tests/native_fakes)를 꽂은 진짜 VideoPlayer(offscreen)로 보고, 손잡이를 쥔 동안 표면이 다시 쓰이지 않는지는 진짜 AVFoundation
(번호 H.264 클립)으로 본다(PyObjC가 없으면 그 시험만 건너뜀).
"""

import cv2
import pytest

from tests import prores_clips
from tests.native_fakes import (  # noqa: F401 (픽스처 — new_player는 native_fakes의 픽스처가 요청함)
    FAKE_FRAME_COUNT,
    FAKE_HEIGHT,
    FAKE_WIDTH,
    fake_native_player,
    new_player,
    player_with_fake_native,
)
from tests.test_native_player_paths import assert_untouched
from yesoncheck import native_drag_cache
from yesoncheck.frame_handles import BYTES_PER_PIXEL, native_surface_of

TOTAL = FAKE_FRAME_COUNT
POS = cv2.CAP_PROP_POS_FRAMES
FRAME_BYTES = FAKE_WIDTH * FAKE_HEIGHT * BYTES_PER_PIXEL


def as_h264(rig, monkeypatch):
    """가짜 캡처를 색을 켠 H.264 네이티브 캡처처럼 — NativeVTCapture.codec(probe의 코덱 이름)만 다름."""
    monkeypatch.setattr(rig.cap_a, "codec", "h264", raising=False)
    return rig


def drag(player, targets):
    player.is_dragging = True
    for target in targets:
        player._quick_preview_seek(target, TOTAL)
    player.is_dragging = False


def test_h264_native_frames_are_cached_as_the_same_object(player_with_fake_native, monkeypatch):
    """색 켬 H.264: 드래그 미리보기가 읽은 네이티브 프레임을 손잡이째(같은 객체 — 복사 없음) 캐시에 넣고, 되돌아가면 캡처를 읽지 않고 캐시에서.
    파이썬 픽셀 접근 0·cvtColor 0 그대로.

    깨지는 변경: cache_frame의 네이티브 가드가 코덱을 보지 않음(넣지 않음 → 캐시 0, 되돌아갈 때 restart) / frame.copy()로 넣음(다른 객체, reads의 copy)."""
    rig = as_h264(player_with_fake_native, monkeypatch)
    player, cap = rig.player, rig.cap_a

    drag(player, [10, 20, 30, 40])
    assert sorted(player.frame_cache) == [10, 20, 30, 40]
    assert all(player.frame_cache[n] is cap.frames[n] for n in (10, 20, 30, 40))

    reads, restarts = counting_reads(cap, monkeypatch), cap.restart_count
    drag(player, [30, 20, 10])  # 뒤로 — 모두 캐시 적중
    assert player.frame_a is cap.frames[10]
    assert reads == [] and cap.restart_count == restarts, "캐시 적중인데 캡처를 다시 읽음"
    assert cap.get(POS) == 11  # 목표만 그려진 프레임 다음으로 (읽지 않음 — 고침 1차)
    assert rig.sides[-1].a is cap.frames[10]  # 캐시의 네이티브 프레임이 그대로 set_sides로
    assert_untouched(rig)


@pytest.mark.parametrize("codec", ["prores", None], ids=["prores", "codec_missing"])
def test_prores_and_unknown_native_frames_are_cached_too(player_with_fake_native, monkeypatch, codec):
    """ProRes 네이티브(그리고 코덱을 모르는 네이티브 캡처)도 같은 규칙 — 사용자 결정 2026-12-04 'ProRes 도 같이 수정해야지': 지나간 구간을
    다시 끌 때 재디코드 없이. 넣는 것은 같은 객체(복사 0), 파이썬 픽셀 접근 0.

    깨지는 변경: 캐시를 H.264 전용으로 굳힘(코덱을 봄)."""
    rig = player_with_fake_native
    if codec is not None:
        monkeypatch.setattr(rig.cap_a, "codec", codec, raising=False)
    player, cap = rig.player, rig.cap_a
    drag(player, [10, 20, 30])
    assert sorted(player.frame_cache) == [10, 20, 30] and all(player.frame_cache[n] is cap.frames[n] for n in (10, 20, 30))
    reads, restarts = counting_reads(cap, monkeypatch), cap.restart_count
    drag(player, [20, 10])
    assert player.frame_a is cap.frames[10] and reads == [] and cap.restart_count == restarts and cap.get(POS) == 11
    assert_untouched(rig)


def test_native_cache_is_bounded_by_bytes(player_with_fake_native, monkeypatch):
    """한도는 장수(cache_size)와 함께 표면 바이트 — 넘으면 가장 오래 전에 쓴 것부터 빼서 넣은 표면의 합이 한도 안.

    깨지는 변경: 바이트 한도 없음(장수 50까지 — 4K면 1.66GB의 표면을 붙듦)."""
    rig = as_h264(player_with_fake_native, monkeypatch)
    player = rig.player
    monkeypatch.setattr(native_drag_cache, "NATIVE_DRAG_CACHE_BYTES", FRAME_BYTES * 3)

    drag(player, [10, 20, 30, 40, 50])

    assert sorted(player.frame_cache) == [30, 40, 50]
    assert sum(native_surface_of(f).width * native_surface_of(f).height * BYTES_PER_PIXEL for f in player.frame_cache.values()) <= FRAME_BYTES * 3
    assert_untouched(rig)


def test_count_limit_still_applies(player_with_fake_native, monkeypatch):
    """바이트가 넉넉해도 장수 한도(cache_size)는 그대로."""
    rig = as_h264(player_with_fake_native, monkeypatch)
    rig.player.cache_size = 2
    drag(rig.player, [10, 20, 30])
    assert sorted(rig.player.frame_cache) == [20, 30]


def test_byte_budget_value():
    """한도 = 50장(cache_size)과 1GiB 중 작은 쪽 (덧붙임의 판단): 1080p BGRX(8.3MB/장)는 장수 50장(415MB)이 먼저, 4K(33.2MB/장)는 바이트로 32장."""
    hd, uhd = 1920 * 1080 * 4, 3840 * 2160 * 4
    assert native_drag_cache.NATIVE_DRAG_CACHE_BYTES == 1 << 30
    assert native_drag_cache.NATIVE_DRAG_CACHE_BYTES // hd > 50
    assert native_drag_cache.NATIVE_DRAG_CACHE_BYTES // uhd == 32


def test_native_cache_drops_least_recently_used(player_with_fake_native, monkeypatch):
    """네이티브 프레임은 가장 오래 전에 쓴(넣었거나 캐시에서 꺼낸) 것부터 놓음 — 되돌아가 본 프레임은 남음. (cv2 프레임은 예전대로 가장 작은 번호부터.)

    깨지는 변경: 꺼낼 때 순서를 갱신하지 않음(10이 빠짐) / 가장 작은 번호부터(10이 빠짐)."""
    rig = player_with_fake_native
    monkeypatch.setattr(native_drag_cache, "NATIVE_DRAG_CACHE_BYTES", FRAME_BYTES * 3)
    drag(rig.player, [10, 20, 30])
    drag(rig.player, [10])  # 캐시 적중 — 최근에 씀
    drag(rig.player, [40])
    assert sorted(rig.player.frame_cache) == [10, 30, 40]


def test_cv2_frames_keep_the_old_rule(new_player, tmp_path):  # noqa: F811 (new_player: 픽스처)
    """RGB(cv2) 프레임: 예전 그대로 copy()로, 장수 한도에서 가장 작은 번호부터 — 꺼내도 순서를 바꾸지 않음."""
    import numpy as np

    from tests.test_work_paths_ui import make_config

    player = new_player(make_config(str(tmp_path), {}))
    player.cache_size = 3
    frames = {n: np.full((4, 4, 3), n, np.uint8) for n in (10, 20, 30, 5)}
    for n in (10, 20, 30):
        player.cache_frame(n, frames[n])
    assert player.frame_cache[10] is not frames[10] and (player.frame_cache[10] == frames[10]).all()
    assert player.get_cached_frame(10) is not None
    player.cache_frame(5, frames[5])
    assert sorted(player.frame_cache) == [5, 20, 30]


def test_closing_the_window_empties_the_cache(player_with_fake_native):
    """창을 닫으면(_release_resources_on_close) 캐시도 비움."""
    rig = player_with_fake_native
    drag(rig.player, [10, 20])
    rig.player.close()
    assert rig.player.frame_cache == {}


def test_swapping_captures_empties_the_cache(player_with_fake_native):
    """색 켬/끔·디코더 전환의 바꿔 끼우기(_swap_movie_captures) 뒤 캐시에 옛 캡처의 프레임이 남지 않음."""
    rig = player_with_fake_native
    player = rig.player
    drag(player, [10, 20])
    old = player.cap_a
    ok, swapped = player._swap_movie_captures(["A"], "색 전환")
    assert ok and swapped == ["A"] and player.cap_a is not old
    assert all(frame not in old.frames for frame in player.frame_cache.values())


def test_releasing_a_empties_the_cache(player_with_fake_native, monkeypatch):
    """A를 놓으면(_release_side) 캐시도 비움 — 놓은 캡처의 표면을 손잡이로 붙들고 있지 않게.

    깨지는 변경: _release_side가 캐시를 그대로 둠(파일을 닫아도 표면 수백 MB가 남음)."""
    rig = as_h264(player_with_fake_native, monkeypatch)
    drag(rig.player, [10, 20])
    assert rig.player.frame_cache
    rig.player._release_side("A")
    assert rig.player.frame_cache == {}


def test_reading_on_while_holding_many_frames_keeps_numbers():
    """진짜 AVFoundation(번호 H.264, GOP 48): 캐시처럼 손잡이 60장(링·선읽기보다 많이)을 쥔 채 앞·뒤로 읽어도 — 쥔 프레임의 그림 번호가 그대로이고
    (표면이 풀로 돌아가 덮이지 않음) 새로 읽은 번호도 맞음(리더가 멈추지 않음).

    깨지는 변경: 손잡이가 표면을 붙들지 못함(쥔 프레임의 그림이 다른 번호로 바뀜) / 풀이 모자라 리더가 멈춤(NATIVE_READ_TIMEOUT_S 뒤 죽음)."""
    pytest.importorskip("AVFoundation", reason="PyObjC 없음 — 진짜 네이티브 캡처 시험은 Mac lock을 설치한 환경에서")
    import tempfile

    from yesoncheck.mac_native_source import NativeVTCapture
    from yesoncheck.movie_pipe_source import probe_movie

    with tempfile.TemporaryDirectory() as folder:
        path = f"{folder}/h264_200_48.mp4"
        prores_clips.make_numbered_h264(path, count=200, gop=48)
        cap = NativeVTCapture(path, probe_movie(path))
        try:
            assert cap.codec == "h264"
            held = {}
            for n in range(0, 180, 3):  # 60장을 쥠 (드래그처럼 띄엄띄엄 — 앞으로 버리기·재시작이 섞임)
                assert cap.set(POS, n)
                ok, frame = cap.read()
                assert ok, n
                held[n] = frame
            for n in (170, 120, 60, 10):  # 뒤로 — 재시작
                assert cap.set(POS, n)
                ok, frame = cap.read()
                assert ok and native_surface_of(frame).index == n
                assert prores_clips.frame_number(frame[..., :3]) == n
            for n, frame in held.items():
                assert native_surface_of(frame).index == n
                assert prores_clips.frame_number(frame[..., :3]) == n, f"쥔 {n}번 프레임의 표면이 다른 그림으로 덮임"
        finally:
            held = None
            cap.release()


# ---------------------------------------------------------------- 캡처의 링 (뒤로 재시작 미리 채우기) — 코덱별

def test_keep_behind_by_codec_and_bytes():
    """링 깊이(= 뒤로 재시작이 미리 채우는 장수): ProRes는 크기와 상관없이 NATIVE_KEEP_BEHIND(8) 그대로, H.264는 표면 바이트 한도
    NATIVE_H264_KEEP_BEHIND_BYTES(512MiB — 덧붙임의 '링은 64장·512MiB 중 작은 쪽까지') 안에서 최대 NATIVE_H264_KEEP_BEHIND_MAX(24)장 —
    1080p 24장(199MB), 4K 16장(531MB), 8장 아래로는 내리지 않음.

    깨지는 변경: 코덱을 보지 않음(ProRes도 24 — 4K 4444 링 800MB) / 바이트 한도 없음(4K H.264 24장 = 796MB)."""
    from yesoncheck.mac_native_source import NATIVE_KEEP_BEHIND, keep_behind_for

    assert NATIVE_KEEP_BEHIND == 8
    for size in ((320, 180), (1920, 1080), (3840, 2160)):
        assert keep_behind_for("prores", *size) == 8
        assert keep_behind_for(None, *size) == 8
    assert keep_behind_for("h264", 320, 180) == 24
    assert keep_behind_for("h264", 1920, 1080) == 24
    assert keep_behind_for("h264", 3840, 2160) == 16
    assert keep_behind_for("h264", 7680, 4320) == 8


def test_h264_backward_drag_restarts_once_per_keep_behind():
    """진짜 AVFoundation(번호 H.264 200장, GOP 48): 11장씩 뒤로 끄는 드래그 — 뒤로 재시작이 목표 24장 앞에서 띄워 그 장들을 링에 두므로
    재시작은 세 칸에 한 번(8장이면 칸마다), 모든 번호가 그림 번호와 같음.

    깨지는 변경: H.264도 링 8장(칸마다 재시작 — 진짜 앱에서 칸당 0.22~0.30초)."""
    pytest.importorskip("AVFoundation", reason="PyObjC 없음 — 진짜 네이티브 캡처 시험은 Mac lock을 설치한 환경에서")
    import tempfile

    from yesoncheck.mac_native_source import NativeVTCapture
    from yesoncheck.movie_pipe_source import probe_movie

    with tempfile.TemporaryDirectory() as folder:
        path = f"{folder}/h264_200_48.mp4"
        prores_clips.make_numbered_h264(path, count=200, gop=48)
        cap = NativeVTCapture(path, probe_movie(path))
        try:
            assert cap.keep_behind == 24
            assert cap.set(POS, 150) and cap.read()[0]
            base = cap.restart_count
            for n in range(139, 0, -11):  # 139 128 117 106 95 84 73 62 51 40 29 18 7
                assert cap.set(POS, n)
                ok, frame = cap.read()
                assert ok
                assert native_surface_of(frame).index == n == prores_clips.frame_number(frame[..., :3])
            assert cap.restart_count - base == 5, f"13칸에 재시작 {cap.restart_count - base}번 (링 24장이면 139·106·73·40·7에서 5번)"
            assert not cap.is_dead
        finally:
            cap.release()


# ---------------------------------------------------------------- 캐시 적중 뒤의 번호 (고침 1차 — 검토 I-1)

def counting_reads(cap, monkeypatch):
    """캡처의 read 호출 수를 세는 목록(읽기는 진짜로)."""
    reads = []
    real_read = cap.read

    def read():
        reads.append(True)
        return real_read()

    monkeypatch.setattr(cap, "read", read)
    return reads


def test_cache_hit_moves_the_numbers_to_the_shown_frame(player_with_fake_native, monkeypatch):
    """네이티브 캐시 적중 뒤 B 키 글자(overlay_label·아이템)·주석 공급자·get_current_frame_index가 그려진 프레임(10번)의 것 — 캡처는 읽지도
    재시작하지도 않고 목표만 옮김(NativeVTCapture.set은 지연이라 디코드 없음).

    깨지는 변경: 적중 길이 캡처 위치를 그대로 둠(검토 I-1 — 그림은 10번인데 'Frame: 31/64'·30번 주석)."""
    rig = player_with_fake_native
    player, cap = rig.player, rig.cap_a
    player.show_overlay = True
    shown = player.annotation_store.add(10, {"type": "rect", "norm_x1": 0.25, "norm_y1": 0.25, "norm_x2": 0.75, "norm_y2": 0.75,
                                             "color": "#ff3333", "stroke_width": 3})
    player.annotation_store.add(30, {"type": "rect", "norm_x1": 0.1, "norm_y1": 0.1, "norm_x2": 0.2, "norm_y2": 0.2,
                                     "color": "#3333ff", "stroke_width": 3})
    drag(player, [10, 20, 30])
    reads, restarts = counting_reads(cap, monkeypatch), cap.restart_count

    player.is_dragging = True
    player._quick_preview_seek(10, TOTAL)  # 캐시 적중

    assert player.frame_a is cap.frames[10] and native_surface_of(player.frame_a).index == 10
    assert player.overlay_label().endswith(f"Frame: 11/{TOTAL}")
    assert player.videoWidget.overlay_text_item.text().endswith(f"Frame: 11/{TOTAL}")
    assert player.get_current_frame_index() == 10
    assert [item["id"] for item in player._annotations_for_native()] == [shown["id"]]
    assert reads == [] and cap.restart_count == restarts, "캐시 적중인데 캡처를 읽음"
    assert_untouched(rig)


def test_release_on_a_cache_hit_keeps_picture_numbers_and_play_together(player_with_fake_native, monkeypatch):
    """캐시에 적중한 자리(마지막으로 읽은 자리에서 5장 허용 오차 안쪽)에서 놓으면 — 그림·번호·주석이 같은 프레임이고 Play가 그다음 프레임부터.

    깨지는 변경: 적중 길이 캡처 위치를 그대로 둠(놓을 때 다시 이동하지 않아 그림 20·번호 25, 재생은 26부터)."""
    rig = player_with_fake_native
    player, cap = rig.player, rig.cap_a
    drag(player, [20, 25])  # 둘 다 읽음(5장 = 건너뜀 문턱) — 캡처는 25 뒤(26)
    assert player.get_current_frame_index() == 25
    player.is_dragging = True
    player._quick_preview_seek(20, TOTAL)  # 캐시 적중 — 마지막으로 읽은 25에서 5장(놓을 때의 허용 오차 안)
    maximum = player.positionScroll.maximum()
    value = next(v for v in range(maximum + 1) if round(v / maximum * (TOTAL - 1)) == 20)
    player.positionScroll.blockSignals(True)
    player.positionScroll.setValue(value)
    player.positionScroll.blockSignals(False)
    player.sync_audio_on_release()

    assert player.frame_a is cap.frames[20]
    assert player.get_current_frame_index() == 20 and player.overlay_label().endswith(f"Frame: 21/{TOTAL}")
    player.next_frame_playback()
    assert player.frame_a is cap.frames[21] and player.get_current_frame_index() == 21
    assert_untouched(rig)


@pytest.mark.parametrize("kind", ["h264", "prores"])
def test_real_capture_continues_after_a_cache_hit(kind):
    """진짜 AVFoundation: 플레이어의 캐시 적중이 하는 일(set(목표 + 1) — 읽지 않음)을 한 뒤 read가 그다음 프레임부터 차례로(그린 번호로) — Play의 연속.

    깨지는 변경: set만 하고 읽지 않은 목표를 캡처가 무시함(캐시 적중 뒤 Play가 옛 자리에서 이어짐)."""
    pytest.importorskip("AVFoundation", reason="PyObjC 없음 — 진짜 네이티브 캡처 시험은 Mac lock을 설치한 환경에서")
    import tempfile

    from yesoncheck.mac_native_source import NativeVTCapture
    from yesoncheck.movie_pipe_source import probe_movie

    with tempfile.TemporaryDirectory() as folder:
        path = f"{folder}/clip.{'mp4' if kind == 'h264' else 'mov'}"
        if kind == "h264":
            prores_clips.make_numbered_h264(path, count=120, gop=48)
        else:
            prores_clips.make_numbered_clip(path, count=60, color="bt709")
        cap = NativeVTCapture(path, probe_movie(path))
        try:
            held = {}
            for n in (10, 20, 30):  # 드래그 — 캐시에 넣은 장들
                assert cap.set(POS, n)
                ok, held[n] = cap.read()
                assert ok
            assert cap.set(POS, 11)  # 캐시 적중(10번) — 목표만
            assert cap.get(POS) == 11
            numbers = []
            for _ in range(5):  # Play
                ok, frame = cap.read()
                assert ok
                numbers.append(prores_clips.frame_number(frame[..., :3]))
            assert numbers == [11, 12, 13, 14, 15]
            assert prores_clips.frame_number(held[10][..., :3]) == 10
        finally:
            held = None
            cap.release()
