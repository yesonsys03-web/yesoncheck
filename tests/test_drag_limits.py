"""드래그 문턱(Task 4 — 빠른 탐색): 빠른 탐색 설정이 켜진 네이티브 캡처는 메인 슬라이더 드래그의 간격·건너뛰기 문턱이 빠른 값
(mac_fast_seek.FAST_DRAG_INTERVAL_MS·FAST_DRAG_SKIP — 스파이크 실측 0ms·1장), 그 밖(cv2·ffmpeg 파이프·이미지 시퀀스·설정 끔)은 예전 30ms·5장.

까닭(내부 records/2026-12-04-fast-seek-spike/findings.md): 진짜 마우스 드래그는 이벤트마다 sliderMoved(미리보기 길 on_slider_moved →
_quick_preview_seek) 다음 valueChanged(정밀 길 on_slider_value_changed → _precise_seek)가 오고, 미리보기 길이 그리면 _ultra_fast_ui_update의
blockSignals 때문에 정밀 길은 돌지 않음. 문턱(30ms·5장)에 걸린 이벤트는 정밀 길로 가서 그 UI 갱신이 4K를 초당 35~40번에 묶음 — 0ms·1장이면
미리보기 길이 모든 이벤트를 그림(test_fast_limits_keep_the_precise_path_idle_during_drag).

누구에게(_drag_limits): mac_fast_seek.active()이고 cap_a가 네이티브 캡처(fast_seek_state를 가짐 — 부품 상태 ready·pending·failed·off 무엇이든),
끄는 동안 B도 읽는 경우(_drag_reads_b — 와이프 축이 켜져 있고 B 화소 ≤ DRAG_B_MAX_PIXELS)에는 cap_b도 네이티브일 때만. OCR 검토 창 분기(×3·×5)·
오버레이 슬라이더(V 모드)·놓을 때의 정밀 이동은 그대로.

가짜 네이티브 캡처(tests/native_fakes)에 fast_seek_state만 붙여 '네이티브'로 만들고, 설정은 환경 변수를 지우고 프로세스 캐시로 켬(conftest가
YESONCHECK_MAC_FAST_SEEK=off로 고정하므로). macOS가 아니면 active()가 늘 거짓이라 그 플랫폼에서는 active를 '설정만 보는' 함수로 바꿔 규칙을 봄.
"""

import sys
from types import SimpleNamespace

import cv2
import pytest
from PyQt5.QtCore import QDateTime, QPoint, Qt
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

from tests.native_fakes import FAKE_FRAME_COUNT, fake_native_player, new_player  # noqa: F401 (픽스처)
from tests.test_drag_flag_release import send_drag_move
from tests.test_work_paths_ui import make_config
from yesoncheck import mac_fast_seek, player_playback
from yesoncheck.movie_pipe_source import FFmpegPipeCapture
from yesoncheck.sequence_source import ImageSequenceCapture

TOTAL = FAKE_FRAME_COUNT
POS = cv2.CAP_PROP_POS_FRAMES
OLD = (30, 5)


def fast_seek_on(monkeypatch):
    """빠른 탐색 설정 켬 — 환경 변수 없이 프로세스 캐시(prefs.json 출처)로 (conftest가 시험 뒤 캐시를 되돌림)."""
    monkeypatch.delenv(mac_fast_seek.MODE_ENV, raising=False)
    mac_fast_seek.set_preferred(True, mac_fast_seek.SOURCE_PREFS)
    if sys.platform != "darwin":
        monkeypatch.setattr(mac_fast_seek, "active", lambda: mac_fast_seek.effective()[0])
    assert mac_fast_seek.active() is True


def as_native(cap, state="ready"):
    """가짜 캡처를 NativeVTCapture처럼 — 플레이어가 네이티브를 가르는 표지 fast_seek_state(부품 상태)."""
    cap.fast_seek_state = lambda: state
    return cap


def fast():
    return (mac_fast_seek.FAST_DRAG_INTERVAL_MS, mac_fast_seek.FAST_DRAG_SKIP)


def test_fast_values_are_the_spike_values():
    """스파이크가 정한 값 — 진짜 드래그 실측 0ms·1장(ProRes 15/15 충족)."""
    assert fast() == (0, 1)


@pytest.mark.parametrize("state", ["ready", "pending", "failed", "off"])
def test_native_with_setting_on_gets_fast_limits(fake_native_player, monkeypatch, state):
    """설정 켬 + 네이티브 A → 빠른 값 — 부품 상태와 무관(부품 없는 H.264·준비 전·실패한 파일도 0/1이 나빠지지 않음 — 실측)."""
    rig = fake_native_player()
    fast_seek_on(monkeypatch)
    as_native(rig.cap_a, state)
    assert rig.player._drag_limits() == fast()


@pytest.mark.parametrize("how", ["prefs", "env"])
def test_setting_off_keeps_30ms_and_5(fake_native_player, monkeypatch, how):
    """설정 끔(메뉴 — prefs 캐시, 또는 YESONCHECK_MAC_FAST_SEEK=off)이면 네이티브여도 예전 값."""
    rig = fake_native_player()
    as_native(rig.cap_a)
    if how == "prefs":
        monkeypatch.delenv(mac_fast_seek.MODE_ENV, raising=False)
        mac_fast_seek.set_preferred(False, mac_fast_seek.SOURCE_PREFS)
    else:
        monkeypatch.setenv(mac_fast_seek.MODE_ENV, "off")
    assert mac_fast_seek.active() is False
    assert rig.player._drag_limits() == OLD


@pytest.mark.parametrize("kind", ["cv2", "pipe", "sequence"])
def test_other_captures_keep_30ms_and_5(new_player, dialogs, tmp_path, monkeypatch, kind):  # noqa: F811
    """설정이 켜져 있어도 네이티브가 아닌 캡처(cv2·ffmpeg 파이프·이미지 시퀀스)는 예전 값 — 플레이어의 두 값(drag_update_interval·frame_skip_threshold)."""
    player = new_player(make_config(str(tmp_path), {}))
    fast_seek_on(monkeypatch)
    cap = {"cv2": lambda: cv2.VideoCapture(), "pipe": lambda: object.__new__(FFmpegPipeCapture),
           "sequence": lambda: object.__new__(ImageSequenceCapture)}[kind]()
    monkeypatch.setattr(player, "cap_a", cap)
    assert player._drag_limits() == OLD == (player.drag_update_interval, player.frame_skip_threshold)


def test_small_b_not_native_keeps_old_limits(fake_native_player, monkeypatch):
    """와이프 축을 켜 끄는 동안 B도 읽는 경우(작은 B) — B가 네이티브가 아니면(cv2) 예전 값, B도 네이티브면 빠른 값. 축이 꺼져 있으면(B를 안 읽음) B는 상관없음."""
    rig = fake_native_player(ab=True, native="A")
    fast_seek_on(monkeypatch)
    as_native(rig.cap_a)
    player = rig.player
    assert player._drag_limits() == fast()  # 축 꺼짐 — 끄는 동안 B를 읽지 않음

    player.wipeXButton.setChecked(True)
    QApplication.processEvents()
    assert player._drag_reads_b() is True
    assert player._drag_limits() == OLD

    monkeypatch.setattr(player, "cap_b", as_native(SimpleNamespace(get=player.cap_b.get)))
    assert player._drag_limits() == fast()


def test_large_b_does_not_matter(fake_native_player, monkeypatch):
    """큰 B(화소 > DRAG_B_MAX_PIXELS — 4K)는 끄는 동안 읽지 않으므로 네이티브가 아니어도 A만 봄."""
    rig = fake_native_player(ab=True, native="A")
    fast_seek_on(monkeypatch)
    as_native(rig.cap_a)
    rig.player.wipeXButton.setChecked(True)
    QApplication.processEvents()
    monkeypatch.setattr(player_playback, "DRAG_B_MAX_PIXELS", 0)
    assert rig.player._drag_reads_b() is False
    assert rig.player._drag_limits() == fast()


def test_ocr_dialog_path_unchanged(fake_native_player, monkeypatch):
    """OCR 검토 창이 열려 있으면 빠른 캡처여도 예전 길 그대로 — 간격 30ms×3, _minimal_preview_seek의 문턱 5×5."""
    rig = fake_native_player()
    fast_seek_on(monkeypatch)
    as_native(rig.cap_a)
    player, cap = rig.player, rig.cap_a
    player.ocr_review_dialog = SimpleNamespace(isVisible=lambda: True)
    minimal = []
    real_minimal = player._minimal_preview_seek
    monkeypatch.setattr(player, "_minimal_preview_seek", lambda t, n: (minimal.append(t), real_minimal(t, n)))
    monkeypatch.setattr(player, "_quick_preview_seek", lambda t, n: pytest.fail("OCR 창이 열려 있는데 빠른 미리보기 길"))

    player.last_drag_update = QDateTime.currentMSecsSinceEpoch() - 60  # 90ms(30×3) 안 — 걸러짐
    player.on_slider_moved(10)
    assert minimal == []

    player.last_drag_update = 0
    start = int(cap.get(POS))
    player.on_slider_moved(start + 10)  # 10장 < 25(5×5) — 읽지 않음
    assert minimal == [start + 10] and int(cap.get(POS)) == start

    player.last_drag_update = 0
    player.on_slider_moved(start + 30)
    assert int(cap.get(POS)) == start + 31


@pytest.mark.parametrize("on", [True, False])
def test_quick_preview_uses_fast_skip(fake_native_player, monkeypatch, on):
    """빠른 캡처는 1장 차이 이동도 set + read(미리보기 길이 그림), 설정 끔이면 5장 안은 건너뜀(예전)."""
    rig = fake_native_player()
    as_native(rig.cap_a)
    if on:
        fast_seek_on(monkeypatch)
    player, cap = rig.player, rig.cap_a
    assert int(cap.get(POS)) == 1  # 첫 프레임(0번)을 읽은 뒤
    player.is_dragging = True
    player._quick_preview_seek(1, TOTAL)
    if on:
        assert player.frame_a is cap.frames[1] and int(cap.get(POS)) == 2
    else:
        assert player.frame_a is cap.frames[0] and int(cap.get(POS)) == 1


def drag_and_count_precise(player, monkeypatch):
    """메인 슬라이더를 진짜 마우스 이벤트로 끌며(누름 → 한 칸씩 MouseMove → 놓음) 끄는 동안·놓을 때의 _precise_seek 호출 수를 셈."""
    calls = []
    real = player._precise_seek
    monkeypatch.setattr(player, "_precise_seek", lambda t, n: (calls.append(t), real(t, n)))
    slider = player.positionScroll
    y = slider.height() // 2
    QTest.mousePress(slider, Qt.LeftButton, Qt.NoModifier, QPoint(int(slider.width() * 0.2), y))
    QApplication.processEvents()
    assert slider.isSliderDown() is True
    calls.clear()  # 누를 때의 이동은 보지 않음
    values = []
    for step in range(30):
        send_drag_move(slider, QPoint(int(slider.width() * (0.25 + step * 0.015)), y))
        values.append(slider.value())
    during = len(calls)
    QTest.mouseRelease(slider, Qt.LeftButton, Qt.NoModifier, QPoint(int(slider.width() * 0.685), y))
    QApplication.processEvents()
    assert len(set(values)) > 20  # 전제: 움직임마다 값이 바뀜
    return during, len(calls) - during


@pytest.mark.parametrize("on", [True, False])
def test_fast_limits_keep_the_precise_path_idle_during_drag(fake_native_player, monkeypatch, on):
    """진짜 QSlider 드래그: 빠른 캡처는 끄는 동안 _precise_seek 0번(미리보기 길이 모든 이벤트를 그림 — 정밀 길은 놓을 때만),
    30ms·5장이면 문턱에 걸린 이벤트가 정밀 길로 감(여러 번). 놓은 뒤 그려진 프레임 = 슬라이더 값의 프레임(두 갈래 모두).

    시계는 고정(끝 검토 B3): 드래그 간격 판단(on_slider_moved의 QDateTime.currentMSecsSinceEpoch)이 늘 같은 값을 보게 해 '이벤트가 30ms 안에
    도착'에 기대지 않음 — 첫 이벤트 뒤의 이벤트는 모두 30ms 문턱 안(끔 갈래), 0ms 문턱은 늘 통과(켬 갈래)."""
    rig = fake_native_player(viewport="raster")
    as_native(rig.cap_a)
    if on:
        fast_seek_on(monkeypatch)
    player = rig.player
    player.resize(1200, 800)
    player.show()
    QTest.qWaitForWindowExposed(player)
    QApplication.processEvents()
    frozen = QDateTime.currentMSecsSinceEpoch()
    monkeypatch.setattr(player_playback, "QDateTime", SimpleNamespace(currentMSecsSinceEpoch=lambda: frozen))
    player.last_drag_update = 0

    during, at_release = drag_and_count_precise(player, monkeypatch)
    if on:
        assert during == 0 and at_release <= 1
    else:
        assert during > 0
    shown = player._hover_main_frame(player.positionScroll.value(), TOTAL - 1)
    assert player.frame_a is rig.cap_a.frames[shown]
    assert int(rig.cap_a.get(POS)) == shown + 1
