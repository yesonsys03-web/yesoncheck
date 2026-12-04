"""플레이어에서 빠른 탐색을 붙인 진짜 네이티브 캡처의 이음매 (끝 검토 B4 — Review Focus 2의 빈 시험 둘, 2026-12-04).

① 반복 재생의 이음매 — 끝에 닿아 handle_video_end → seek_to_frame(1)(부품이 준비돼 있으면 0번은 부품에서) → 다음 틱: 번호가 0, 1, 2…로
   이어지고 캡처가 죽지 않음.
② 캐시 적중(set(목표 + 1)만 — 읽지 않음) → 놓기 → Play: 번호가 목표 + 1부터 연속.

진짜 VideoPlayer(offscreen) + 진짜 NativeVTCapture(번호 ProRes·H.264 클립 — 정답은 그린 번호), 부품은 test_native_fast_seek의 FakeFetcher
(SeekFetcher와 같은 손잡이 — 늘 ready, 프레임은 그 번호의 이상적인 그림)를 new_seek_fetcher에 꽂음: 캡처의 길 고르기·정책(ProRes fetch,
H.264 mixed)은 진짜 코드 그대로이고 AVPlayer 준비(메인 런 루프)만 뺌. 재생 타이머는 저절로 울리지 않게(틱은 시험이 next_frame_playback으로).
"""

import cv2
import pytest

AVFoundation = pytest.importorskip("AVFoundation", reason="PyObjC 없음 — 진짜 네이티브 캡처 시험은 Mac lock을 설치한 환경에서")

from PyQt5.QtCore import QTimer  # noqa: E402

from tests import prores_clips  # noqa: E402
from tests.native_fakes import new_player  # noqa: E402,F401 (픽스처)
from tests.test_native_fast_seek import FakeFetcher  # noqa: E402
from tests.test_work_paths_ui import make_config  # noqa: E402
from yesoncheck import error_window, mac_color, mac_fast_seek, mac_native_gate, mac_native_source  # noqa: E402
from yesoncheck.mac_native_source import NativeVTCapture  # noqa: E402
from yesoncheck.video_widget import VIEWPORT_ENV  # noqa: E402

POS = cv2.CAP_PROP_POS_FRAMES
COUNT = 24
IDLE_TIMER_MS = 3_600_000


@pytest.fixture(scope="module")
def clips(tmp_path_factory):
    root = tmp_path_factory.mktemp("fast_seek_player")
    prores = str(root / "seam.mov")
    prores_clips.make_numbered_clip(prores, count=COUNT, color="bt709")
    h264 = str(root / "seam.mp4")
    prores_clips.make_numbered_h264(h264, count=COUNT, gop=12)
    return {"prores": (prores, "fetch"), "h264": (h264, "mixed")}


@pytest.fixture
def seam_player(new_player, dialogs, tmp_path, monkeypatch, qapp, clips):  # noqa: F811
    """kind("prores"·"h264")를 진짜 네이티브 캡처로 연 플레이어 — 빠른 탐색 켬(가짜 부품, ready), H.264는 색 켬(네이티브로 열리게).
    → (player, cap, fake). 오류 창은 기록해 시험 끝에 없음을 봄."""
    windows = []
    monkeypatch.setattr(error_window, "show_window", lambda text: windows.append(text))
    monkeypatch.delenv(mac_fast_seek.MODE_ENV, raising=False)
    monkeypatch.delenv(mac_native_gate.NATIVE_MODE_ENV, raising=False)
    made = []

    def new_fake(_cap):
        made.append(FakeFetcher())
        return made[-1]
    monkeypatch.setattr(mac_native_source.NativeVTCapture, "new_seek_fetcher", new_fake)

    def make(kind):
        path, policy = clips[kind]
        if kind == "h264":
            monkeypatch.setenv(VIEWPORT_ENV, "gl")
            monkeypatch.delenv(mac_color.COLOR_MODE_ENV, raising=False)
            mac_color.set_preferred(True, mac_color.SOURCE_PREFS)
        player = new_player(make_config(str(tmp_path / "config"), {}))
        assert player.open_file("A", path) is True
        cap = player.cap_a
        assert isinstance(cap, NativeVTCapture)
        for _ in range(5):
            qapp.processEvents()  # 첫 그림 뒤 Qt 차례에 부품을 붙임 (_fast_seek_attach)
        assert len(made) == 1 and cap.fast_seek_state() == "ready" and cap._policy == policy
        monkeypatch.setattr(player.timer, "start", lambda *args: QTimer.start(player.timer, IDLE_TIMER_MS))
        return player, cap, made[0]

    yield make
    assert windows == [] and dialogs.criticals == []


def shown(player):
    """지금 그려진 프레임 A의 그린 번호."""
    return prores_clips.frame_number(player.frame_a[..., :3])


@pytest.mark.parametrize("kind", ["prores", "h264"])
def test_loop_seam_continues_from_zero(seam_player, kind):
    """반복 재생: 끝에서 두 장 앞부터 Play → 틱마다 번호 22, 23, (끝 — handle_video_end → seek_to_frame(1)) 0, 1, 2, 3, 4 — 빈틈·되풀이 없음,
    캡처는 살아 있고 재생도 계속."""
    player, cap, fake = seam_player(kind)
    player.loopEnabled = True
    player.seek_to_frame(COUNT - 2)  # 22번을 그림
    assert shown(player) == COUNT - 3
    player.play_video()
    assert player.timer.isActive()
    numbers = []
    for _ in range(8):
        player.next_frame_playback()
        numbers.append(shown(player))
    assert numbers == [COUNT - 2, COUNT - 1, 0, 1, 2, 3, 4, 5]
    assert cap.isOpened() and not cap.is_dead and player.timer.isActive()
    assert int(cap.get(POS)) == 6
    assert cap.fast_seek_state() == "ready"


@pytest.mark.parametrize("kind", ["prores", "h264"])
def test_cache_hit_release_then_play_is_continuous(seam_player, kind):
    """드래그(미리보기 길이 5·15·20을 읽어 캐시에) → 5로 되돌아감(캐시 적중 — set(6)만, 읽지 않음) → 놓기 → Play: 그림은 5, 틱마다 6, 7, 8, 9."""
    player, cap, fake = seam_player(kind)
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    player.is_dragging = True
    for target in (5, 15, 20):
        player._quick_preview_seek(target, total)
        assert shown(player) == target
    reads = []
    real_read = cap.read
    cap.read = lambda: (reads.append(1), real_read())[1]
    player._quick_preview_seek(5, total)  # 캐시 적중
    assert reads == [] and shown(player) == 5 and int(cap.get(POS)) == 6
    cap.read = real_read

    maximum = player.positionScroll.maximum()
    value = next(v for v in range(maximum + 1) if player._hover_main_frame(v, total - 1) == 5)
    player.positionScroll.blockSignals(True)
    player.positionScroll.setValue(value)
    player.positionScroll.blockSignals(False)
    player.sync_audio_on_release()
    assert shown(player) == 5 and player.get_current_frame_index() == 5

    player.play_video()
    numbers = []
    for _ in range(4):
        player.next_frame_playback()
        numbers.append(shown(player))
    assert numbers == [6, 7, 8, 9]
    assert cap.isOpened() and not cap.is_dead
