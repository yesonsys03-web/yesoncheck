"""슬라이더 호버 썸네일을 플레이어에 잇는 믹스인 (yesoncheck/player_hover_thumbs.py) — 열기·쉬는 때·놓기·닫기·실패 알림.

실제 VideoPlayer를 offscreen으로 띄워 번호 클립(tests/prores_clips — 프레임 i의 그림이 번호 i를 실음, 320×180이라 띠 그림도 축소 없이
번호가 그대로 읽힘)을 A로 연다. ProRes는 conftest의 기본값(네이티브 off·캐시 ring)이라 ffmpeg 파이프 캡처, mp4는 cv2 캡처로 열린다.

호버는 offscreen 하네스라 QTest.mouseMove 대신 이벤트를 직접 만들어 QApplication.sendEvent로 보낸다 (test_slider_preview와 같은 방법 —
Enter는 QEnterEvent로: 필터가 Enter의 pos()를 읽으므로 맨 QEvent(Enter)는 쓰지 않음). 띠 워커는 두 가지로 본다:
- 진짜 워커(HoverStripBuilder — 진짜 ffmpeg): 모든 시험에서 만든 것을 기록해(real_builders, autouse) 시험이 끝나 창이 닫힌 뒤 스레드가
  끝났고 ffmpeg 프로세스가 남지 않았는지 늘 확인한다.
- 대역(FakeBuilder — fake_builders): 띄운 횟수·paused 값·신호를 시험이 정할 때 (프로세스 없음).
둘 다 hover_strip_builder 모듈의 이름을 바꿔치기한다 (믹스인이 그 모듈에서 이름을 읽음).
"""

import os
import sys
import time

import cv2
import numpy as np
import psutil
import pytest
from PyQt5 import sip
from PyQt5.QtCore import QEvent, QObject, QPoint, QPointF, Qt, pyqtSignal
from PyQt5.QtGui import QEnterEvent, QImage, QMouseEvent
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

from tests.conftest import write_test_video
from tests.prores_clips import frame_number, make_numbered_clip, make_numbered_h264
from tests.process_checks import gone
from tests.test_sequence_capture import make_seq
from tests.test_work_paths_ui import make_config, new_player  # noqa: F401 (new_player: fixture)
from yesoncheck import error_window, external_tools, hover_keyframes, hover_strip, hover_strip_builder, player_hover_thumbs
from yesoncheck.hover_strip import LOG_PREFIX
from yesoncheck.slider_preview import slider_value_at

MENU_TEXT = "슬라이더 썸네일"  # 한국어 화면의 메뉴 글 (글자 표 settings.hover_thumbs — 시험은 한국어로 돎)

CLIP_COUNT = 48
SECOND_COUNT = 24
WAIT_S = 20  # 띠 하나(320×180 48장)를 만드는 데 넉넉히 — 실제는 1초 안쪽


# ---------------------------------------------------------------- 클립 (session: 인코딩 반복 방지)

@pytest.fixture(scope="session")
def numbered_clip(tmp_path_factory):
    path = str(tmp_path_factory.mktemp("hover_a") / "numbered_48.mov")
    make_numbered_clip(path, count=CLIP_COUNT)
    return path


@pytest.fixture(scope="session")
def second_clip(tmp_path_factory):
    path = str(tmp_path_factory.mktemp("hover_b") / "numbered_24.mov")
    make_numbered_clip(path, count=SECOND_COUNT)
    return path


@pytest.fixture(scope="session")
def mp4_clip(tmp_path_factory):
    return write_test_video(str(tmp_path_factory.mktemp("hover_mp4") / "clip.mp4"), frames=24)


@pytest.fixture(scope="session")
def h264_long(tmp_path_factory):
    """번호 H.264 200장, 키프레임 0·12·…·192 (17장) — MAX_THUMBS를 줄이면 간격 > 1이라 거친 띠를 먼저 만듦."""
    path = str(tmp_path_factory.mktemp("hover_h264") / "numbered_gop12.mp4")
    make_numbered_h264(path, count=200, gop=12)
    return path


# ---------------------------------------------------------------- 워커 기록·대역

@pytest.fixture(autouse=True)
def real_builders(monkeypatch):
    """믹스인이 만든 진짜 워커를 전부 기록. autouse라 new_player보다 먼저 만들어져 나중에 정리된다 — 창이 닫힌 뒤 모든 워커의 스레드가
    끝났고(지워졌으면 끝난 뒤 지운 것 — release_worker는 끝난 워커만 지움) ffmpeg 프로세스가 거둬졌는지 단언."""
    made = []

    class RecordingBuilder(hover_strip_builder.HoverStripBuilder):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            made.append(self)

    monkeypatch.setattr(hover_strip_builder, "HoverStripBuilder", RecordingBuilder)
    yield made
    for builder in made:
        assert sip.isdeleted(builder) or not builder.isRunning(), f"창을 닫았는데 띠 워커가 돌고 있습니다: {builder.path}"
        if builder.pid is not None:
            assert gone(builder.pid), f"창을 닫았는데 띠 ffmpeg(pid {builder.pid})가 남았습니다"
        left = [pid for pid in builder.pids if not gone(pid)]  # 거친 띠의 ffprobe·ffmpeg까지
        assert left == [], f"창을 닫았는데 띠 워커의 프로세스가 남았습니다: {left}"


class FakeBuilder(QObject):
    """HoverStripBuilder 대역 — 프로세스·스레드 없음. 믹스인이 넣는 paused 값과 start·stop 호출을 그대로 들고 있음."""

    progress = pyqtSignal(int)
    done = pyqtSignal(int, float)
    failed = pyqtSignal(str)
    coarse_done = pyqtSignal(int, float)

    def __init__(self, path, strip, ffmpeg=None, parent=None):
        super().__init__(parent)
        self.path = path
        self.strip = strip
        self.coarse_strip = None  # 시험이 꽂음 (진짜 워커는 키프레임 거친 띠를 공개하는 속성)
        self.coarse_count = 0
        self.paused = False
        self.started = False
        self.stopped = False

    def start(self):
        self.started = True

    def stop(self):
        self.stopped = True

    def isRunning(self):
        return False


@pytest.fixture
def fake_builders(monkeypatch):
    """믹스인이 띄우는 워커를 대역으로 — 만든 대역 목록. 시험 인자에서 player_with_clip보다 앞에 둘 것 (열기 전에 바꿔치기)."""
    made = []

    def make(*args, **kwargs):
        builder = FakeBuilder(*args, **kwargs)
        made.append(builder)
        return builder

    monkeypatch.setattr(hover_strip_builder, "HoverStripBuilder", make)
    return made


# ---------------------------------------------------------------- 플레이어

@pytest.fixture
def shown_player(new_player, dialogs, tmp_path, qapp):
    """보이는 창 (슬라이더 지오메트리·전역 좌표가 진짜여야 호버 x가 클릭 x와 같은 값이 됨)."""
    player = new_player(make_config(str(tmp_path), {}))
    player.resize(1200, 800)
    player.show()
    QTest.qWaitForWindowExposed(player)
    qapp.processEvents()
    return player


@pytest.fixture
def player_with_clip(shown_player, numbered_clip, qapp):
    assert shown_player.open_file("A", numbered_clip) is True
    qapp.processEvents()
    return shown_player


def hover(slider, x):
    """슬라이더 좌표 x로 커서가 들어와 움직임 (버튼 없음)."""
    pos = QPointF(x, slider.height() // 2)
    global_pos = QPointF(slider.mapToGlobal(pos.toPoint()))
    QApplication.sendEvent(slider, QEnterEvent(pos, pos, global_pos))
    QApplication.sendEvent(slider, QMouseEvent(QEvent.MouseMove, pos, global_pos, Qt.NoButton, Qt.NoButton, Qt.NoModifier))
    QApplication.processEvents()


def popup_image(popup):
    """창의 그림 — RGB 배열, 빈 상자면 None."""
    pixmap = popup.image_label.pixmap()
    if pixmap is None or pixmap.isNull():
        return None
    image = pixmap.toImage().convertToFormat(QImage.Format_RGB888)
    height, width, stride = image.height(), image.width(), image.bytesPerLine()
    pointer = image.constBits()
    pointer.setsize(stride * height)
    return np.frombuffer(pointer, np.uint8).reshape(height, stride)[:, :width * 3].reshape(height, width, 3).copy()


def past_start_delay_ms():
    """열린 뒤 워커를 띄울 때(START_DELAY_S)를 넉넉히 지나는 기다림(ms) — '띄우지 않음' 단언이 지연 덕에 그냥 맞는 일이 없게 (상수를 부를 때 읽음)."""
    return int((player_hover_thumbs.START_DELAY_S + 0.3) * 1000)


def wait_until(condition, timeout, what):
    """이벤트를 처리하며 condition()이 참이 될 때까지 (시간 초과면 실패)."""
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError(f"{timeout}초 안에 {what}")
        QTest.qWait(20)


def strip_done(player):
    strip = player._hover_strip
    return (strip is not None and strip.filled_count == player._hover_plan.count and player._hover_builder is not None
            and not player._hover_timer.isActive())


def sample_xs(slider):
    """끝·고르게 흩은 x + 마지막 세 값(최대값 − 2·− 1·최대값)이 처음 나오는 x — 끝 근처는 '최대값 − 1 이상이면 마지막 장' 규칙을 지남."""
    width = slider.width()
    xs = {0, 1, 2, width // 9, width // 4, width // 3, width // 2, 2 * width // 3, 3 * width // 4, width - 2, width - 1}
    for value in (slider.maximum() - 2, slider.maximum() - 1, slider.maximum()):
        xs.add(next(x for x in range(width) if slider_value_at(slider, x) == value))
    return sorted(xs)


# ---------------------------------------------------------------- 번호 = 클릭 착지

@pytest.mark.parametrize("kind", ["prores", "mp4"])
def test_hover_shows_number_matching_current_label(shown_player, numbered_clip, mp4_clip, qapp, kind):
    """여러 x에서 호버한 번호가 같은 x를 클릭했을 때의 'Current:' 번호와 같음 — 메인·오버레이 슬라이더 모두 (각자의 착지 식).
    ProRes(파이프 캡처)와 mp4(cv2 캡처) 둘 다."""
    player = shown_player
    path, count = (numbered_clip, CLIP_COUNT) if kind == "prores" else (mp4_clip, 24)
    assert player.open_file("A", path) is True
    qapp.processEvents()
    popup = player._hover_popup

    for name in ("main", "overlay"):
        if name == "overlay":
            player.show_overlay_controls()
            qapp.processEvents()
        slider = player.positionScroll if name == "main" else player.overlaySlider
        assert slider.isVisible() and slider.maximum() == count - 1
        numbers = []
        for x in sample_xs(slider):
            hover(slider, x)
            assert popup.isVisible(), (name, x)
            number = popup.number_label.text()
            numbers.append(number)
            QTest.mouseClick(slider, Qt.LeftButton, Qt.NoModifier, QPoint(x, slider.height() // 2))
            qapp.processEvents()
            assert not popup.isVisible(), (name, x)  # 누르면 숨김
            player.update_position_info()
            assert player.labelFrameCount.text() == f"Current: {number}", (name, x, numbers)
        assert numbers[0] == "1" and numbers[-1] == str(count), (name, numbers)
        assert len(set(numbers)) >= 8, (name, numbers)  # 한두 값이 아니라 폭에 걸쳐 고르게


# ---------------------------------------------------------------- 쉬면 띠를 만들고 그림을 보임

def test_strip_builds_when_idle_and_popup_shows_image(player_with_clip, numbered_clip, real_builders, capsys):
    """열자마자는 번호 + 빈 상자, 쉬면(START_DELAY_S + 쉬는 때) 띠를 만들고 다 만든 뒤에는 그 프레임의 그림 (간격 1). 띠는 재생 캡처를 쓰지
    않음 — 파이프 세션·위치가 그대로."""
    player = player_with_clip
    slider, popup = player.positionScroll, player._hover_popup
    cap = player.cap_a
    session, position = cap._session, cap.get(cv2.CAP_PROP_POS_FRAMES)

    hover(slider, slider.width() // 2)
    assert popup.isVisible() and popup.number_label.text().isdigit() and popup_image(popup) is None  # 번호 + 빈 상자

    wait_until(lambda: strip_done(player), WAIT_S, "띠를 다 만들지 못했습니다")
    out = capsys.readouterr().out
    assert f"{LOG_PREFIX} 띠 만들기 시작: {CLIP_COUNT}장(간격 1, 전체 {CLIP_COUNT}장) 320×180 — {numbered_clip}" in out
    assert f"{LOG_PREFIX} 띠 완성: {CLIP_COUNT}/{CLIP_COUNT}장 " in out and f"초 — {numbered_clip}" in out
    assert len(real_builders) == 1 and real_builders[0].path == numbered_clip

    for x in sample_xs(slider):
        hover(slider, x)
        image = popup_image(popup)
        assert image is not None and image.shape == (180, 320, 3), x
        assert frame_number(image) == int(popup.number_label.text()) - 1, x
    assert player.cap_a is cap and cap._session is session and cap.get(cv2.CAP_PROP_POS_FRAMES) == position  # 재생 캡처는 그대로


# ---------------------------------------------------------------- 쉬는 때

def test_builder_not_spawned_before_start_delay_and_pauses_while_playing(fake_builders, player_with_clip, numbered_clip):
    """열린 지 START_DELAY_S 전에는 쉬어도 워커를 띄우지 않음 — 1초 이상(열고 곧바로 Play하는 흐름과 겹치지 않게: 그 전에 Play하면 ffmpeg를
    아예 안 띄움, Ruling 14). 벽시계에 기대지 않게: qWait에서 돌아온 때가 아직 열린 지 START_DELAY_S 전이면 그동안의 틱도 모두 그 전이므로
    그때마다 0개를 단언 (느린 기계면 단언 횟수만 줄어듦)."""
    player = player_with_clip
    delay = player_hover_thumbs.START_DELAY_S
    assert delay >= 1.0
    checked = 0
    while time.monotonic() < player._hover_opened_at + delay - 0.06:
        QTest.qWait(50)
        if time.monotonic() >= player._hover_opened_at + delay:
            break
        assert fake_builders == [], f"열린 지 {time.monotonic() - player._hover_opened_at:.2f}초 — START_DELAY_S 전에 띄움"
        checked += 1
    assert checked >= 1

    idle_s = player_hover_thumbs.IDLE_S
    play_started = time.monotonic()
    player.timer.start(60_000)  # 재생 흉내 (틱은 오지 않음 — isActive만 참; 위치도 그대로)
    QTest.qWait(1000)
    assert fake_builders == []  # 재생 중에는 띄우지 않음

    player.timer.stop()
    # 재생 중 틱은 위치를 읽지 않고 그때를 '움직임'으로 적음 — 멈춘 뒤 IDLE_S를 새로 셈 (실제 재생이면 위치가 바뀌어 같은 결과)
    moved_at = player._hover_moved_at
    assert moved_at >= play_started
    wait_until(lambda: len(fake_builders) == 1, 2, "쉬는데 워커를 띄우지 않았습니다")
    assert time.monotonic() - moved_at >= idle_s
    builder = fake_builders[0]
    assert builder.started and builder.path == numbered_clip and builder.strip is player._hover_strip
    QTest.qWait(100)
    assert builder.paused is False

    play_started = time.monotonic()
    player.timer.start(60_000)
    wait_until(lambda: builder.paused is True, 1, "재생 중인데 워커를 멈추지 않았습니다")
    player.timer.stop()
    moved_at = player._hover_moved_at
    assert moved_at >= play_started
    wait_until(lambda: builder.paused is False, 1, "재생을 멈췄는데 워커를 이어 가지 않았습니다")
    assert time.monotonic() - moved_at >= idle_s
    assert len(fake_builders) == 1


def test_tick_while_playing_only_pauses(slow_ffmpeg, shown_player, numbered_clip, real_builders, monkeypatch):
    """재생 중(timer.isActive) 틱은 가장 싼 길 — 재생 캡처의 get·슬라이더를 보지 않고 worker.paused = True만. 워커는 값이 바뀔 때만 psutil을
    부르므로 재생 내내 정지(suspend)는 한 번(50ms마다 SIGSTOP을 다시 보내지 않음). psutil은 부름만 적는 대역 — 진짜 ffmpeg는 정지되지 않고
    읽기만 멈춤 (창이 닫힐 때 kill — real_builders가 확인)."""
    calls = []

    class _Records:
        def __init__(self, pid):
            self.pid = pid

        def suspend(self):
            calls.append(("suspend", self.pid))

        def resume(self):
            calls.append(("resume", self.pid))

    monkeypatch.setattr("yesoncheck.hover_strip_builder.psutil.Process", _Records)
    player = shown_player
    builder = start_and_catch_running(player, numbered_clip)
    cap = player.cap_a
    tick_gets = []
    real_get = cap.get

    def counting_get(prop):
        if sys._getframe(1).f_code.co_name == "_hover_thumbs_tick":  # 틱이 부른 것만 (재생 fps 라벨의 1초 타이머 등도 get을 부름)
            tick_gets.append(prop)
        return real_get(prop)

    monkeypatch.setattr(cap, "get", counting_get)  # 파이프 캡처(파이썬 객체)라 인스턴스에서 바꿔치기
    player.timer.start(60_000)  # 재생 흉내
    QTest.qWait(10 * player_hover_thumbs.TICK_MS)
    assert builder.paused is True and calls == [("suspend", builder.pid)]
    assert tick_gets == []  # 재생 중 틱은 위치를 읽지 않음

    player.timer.stop()
    wait_until(lambda: builder.paused is False, 2, "재생을 멈췄는데 워커를 이어 가지 않았습니다")
    assert calls == [("suspend", builder.pid), ("resume", builder.pid)]
    assert tick_gets and set(tick_gets) == {cv2.CAP_PROP_POS_FRAMES}  # 멈춘 뒤에는 다시 위치를 읽어 쉬는 때를 판정


class TickClock:
    """player_hover_thumbs의 time 자리 — monotonic()은 시험이 now를 옮길 때만 가고(진짜 시계를 읽지 않음) 불린 수를 셈. 쉬는 때 틱
    (_hover_thumbs_tick)은 맨 앞에서 한 번 부르므로 불린 수가 늘면 그만큼 틱이 다 돈 것."""

    def __init__(self, now):
        self.now = now
        self.calls = 0

    def monotonic(self):
        self.calls += 1
        return self.now


def run_ticks(clock, count=2):
    """진짜 틱 타이머(TICK_MS)가 count번 더 돌 때까지 이벤트를 처리함 — '100ms 안에 틱이 돌았기를' 바라지 않고 틱 수로 기다림 (한도는 안전망)."""
    target = clock.calls + count
    wait_until(lambda: clock.calls >= target, 3, f"쉬는 때 틱이 {count}번 돌지 않았습니다")


def test_arrow_stepping_counts_as_busy(fake_builders, player_with_clip, monkeypatch):
    """화살표 연타처럼 프레임이 계속 움직이면 쉬는 때가 아님 — 재생 캡처의 위치 변화가 IDLE_S 안에 있으면 paused, 마지막 움직임에서
    IDLE_S가 지나야 이어 감. 깨지는 변경: 위치 변화를 바쁨으로 보지 않음 / 변화를 본 틱에서만 바쁨(IDLE_S를 기다리지 않음).

    틱은 진짜 Qt 타이머이고 시계만 가짜(TickClock — 화살표 사이 0.1초를 시험이 옮김): 예전에는 seek 뒤 QTest.qWait(100) 안에 틱이 돌았기를
    바랐는데, 느린 러너에서 이벤트 루프가 한 번 멈추면(그 100ms 안에 틱이 못 돎 — 또는 늦게 돌아 진짜 시계로 IDLE_S가 지남) 첫 칸이
    '쉼'으로 보였음(CI 48024033889 Apple Silicon `[False, True, …]`)."""
    player = player_with_clip
    wait_until(lambda: len(fake_builders) == 1, 3, "워커를 띄우지 않았습니다")
    builder = fake_builders[0]
    idle_s = player_hover_thumbs.IDLE_S
    clock = TickClock(time.monotonic())  # 지금부터 틱이 읽는 시각은 시험이 정함 (워커를 띄운 뒤라 IDLE_S 넘게 움직임 없음)
    monkeypatch.setattr(player_hover_thumbs, "time", clock)
    run_ticks(clock)
    assert builder.paused is False

    seen = []
    for frame in range(2, 12):
        player.seek_to_frame(frame)
        last_move = clock.now  # 이 위치를 처음 보는 틱이 '움직인 때'로 적을 시각 (시계는 아래에서 옮길 때까지 그대로)
        run_ticks(clock)
        clock.now += 0.1  # 다음 화살표까지 0.1초 (IDLE_S 안)
        run_ticks(clock)
        seen.append(builder.paused)
    assert seen == [True] * 10

    clock.now = last_move + idle_s - 0.01
    run_ticks(clock)
    assert builder.paused is True, "마지막 움직임에서 IDLE_S가 지나기 전인데 워커를 이어 갔습니다"
    clock.now = last_move + idle_s + 0.01
    run_ticks(clock)
    assert builder.paused is False, "멈춘 뒤 IDLE_S가 지났는데 워커가 쉬지 못합니다"


def test_stale_is_dragging_flag_does_not_block_the_strip(shown_player, numbered_clip, real_builders, capsys):
    """기존 표지 is_dragging이 드래그 뒤 True로 남아도(드래그 미리보기가 값을 blockSignals로 써 둬 놓을 때 valueChanged가 안 옴 — 실기
    보고) 쉬면 띠를 만듦: 쉬는 때는 is_dragging을 보지 않고 isSliderDown·위치 변화로 드래그를 덮는다."""
    player = shown_player
    player.is_dragging = True  # 고장 난 채 남은 표지 흉내 — open_file은 이 표지를 되돌리지 않음
    assert player.open_file("A", numbered_clip) is True
    wait_until(lambda: strip_done(player), WAIT_S, "is_dragging이 남은 채로는 띠를 만들지 못했습니다")
    assert player.is_dragging is True  # 시험 내내 남아 있었음 (기존 표지는 건드리지 않음)
    assert len(real_builders) == 1
    assert f"{LOG_PREFIX} 띠 완성: {CLIP_COUNT}/{CLIP_COUNT}장 " in capsys.readouterr().out


def test_slider_held_down_waits_and_logs_once_then_completes(shown_player, numbered_clip, real_builders, monkeypatch, capsys):
    """메인 슬라이더를 누르고 있는 동안은 쉬는 때가 아님 — 워커를 띄우지 않고, 워커 없이 BUSY_LOG_S보다 오래 바쁘면 진단 기록 한 줄(계획마다
    한 번). 놓으면 이어서 띠를 다 만듦."""
    monkeypatch.setattr(player_hover_thumbs, "BUSY_LOG_S", 0.4)
    player = shown_player
    player.positionScroll.setSliderDown(True)
    assert player.open_file("A", numbered_clip) is True
    QTest.qWait(1500)
    assert real_builders == [] and player._hover_builder is None
    out = capsys.readouterr().out
    assert out.count(f"{LOG_PREFIX} 쉬는 때를 기다리는 중 ") == 1
    line = next(line for line in out.splitlines() if "쉬는 때를 기다리는 중" in line)
    assert "재생 False, 슬라이더 누름 True/False, 위치 변화 " in line and line.endswith(f"초 전 — {numbered_clip}")

    player.positionScroll.setSliderDown(False)
    wait_until(lambda: strip_done(player), WAIT_S, "슬라이더를 놓은 뒤 띠를 다 만들지 못했습니다")
    assert len(real_builders) == 1
    assert "쉬는 때를 기다리는 중" not in capsys.readouterr().out


# ---------------------------------------------------------------- 열기·놓기·닫기

def test_quick_reopen_never_spawns_ffmpeg(fake_builders, player_with_clip, second_clip):
    """열린 지 START_DELAY_S 안에 다른 파일을 A로 — 첫 파일로는 워커를 띄우지 않고, 새 계획은 둘째 파일의 것 (Review Focus 2)."""
    player = player_with_clip
    QTest.qWait(100)
    assert player.open_file("A", second_clip) is True
    assert player._hover_path == second_clip and player._hover_plan.total == SECOND_COUNT
    wait_until(lambda: len(fake_builders) == 1, 3, "둘째 파일의 워커를 띄우지 않았습니다")
    QTest.qWait(200)
    assert [builder.path for builder in fake_builders] == [second_clip]


def test_signals_from_a_replaced_builder_are_ignored(fake_builders, player_with_clip, second_clip, dialogs, capsys):
    """옛 워커가 놓이기 전에 낸 done·failed(GUI 대기열에 남은 것)가 새 파일의 상태를 건드리지 않음 — 보낸 쪽이 지금 워커일 때만 받음."""
    player = player_with_clip
    wait_until(lambda: len(fake_builders) == 1, 3, "워커를 띄우지 않았습니다")
    old = fake_builders[0]
    assert player.open_file("A", second_clip) is True
    assert old.stopped and not sip.isdeleted(old)
    capsys.readouterr()

    old.blockSignals(False)  # release_worker가 막은 것을 풂 — 막기 전에 대기열에 들어간 신호를 흉내 냄
    old.done.emit(CLIP_COUNT, 0.5)
    old.failed.emit("옛 워커의 늦은 실패")
    QApplication.processEvents()

    captured = capsys.readouterr()
    assert "띠 완성" not in captured.out and "띠를 만들지 못했습니다" not in captured.err
    assert dialogs.messages == []
    assert player._hover_timer.isActive() and player._hover_path == second_clip


def test_sequence_and_b_side_do_not_build(player_with_clip, numbered_clip, mp4_clip, tmp_path, qapp):
    player = player_with_clip
    plan = player._hover_plan
    assert player.open_file("B", mp4_clip) is True
    assert player._hover_plan is plan and player._hover_path == numbered_clip  # B는 띠에 손대지 않음

    sequence = make_seq(str(tmp_path / "seq"), "tk1", range(1, 7))
    assert player.open_file("A", sequence) is True
    assert player._hover_plan is None and player._hover_builder is None and not player._hover_timer.isActive()
    hover(player.positionScroll, player.positionScroll.width() // 2)
    assert not player._hover_popup.isVisible()
    QTest.qWait(past_start_delay_ms())
    assert player._hover_builder is None


@pytest.fixture
def slow_ffmpeg(monkeypatch):
    """띠 ffmpeg를 -re(제 속도로 읽기)로 느리게 — 48장 24fps = 2초라 '도는 중'인 진짜 워커를 확실히 잡는다 (build_command를 감쌈)."""
    real_command = hover_strip_builder.build_command
    monkeypatch.setattr(hover_strip_builder, "build_command",
                        lambda *args: (lambda cmd: cmd[:2] + ["-re"] + cmd[2:])(real_command(*args)))


def start_and_catch_running(player, path):
    """path를 A로 열고 진짜 워커가 ffmpeg를 띄워 아직 채우는 중일 때 → 그 워커 (slow_ffmpeg와 함께)."""
    assert player.open_file("A", path) is True
    wait_until(lambda: player._hover_builder is not None and player._hover_builder.pid is not None, 5,
               "워커가 ffmpeg를 띄우지 않았습니다")
    builder = player._hover_builder
    assert builder.isRunning() and psutil.pid_exists(builder.pid)
    assert player._hover_strip.filled_count < player._hover_plan.count  # 아직 도는 중
    return builder


def test_release_and_close_stop_builder(slow_ffmpeg, new_player, shown_player, numbered_clip, real_builders, tmp_path, qapp):
    """워커(진짜 ffmpeg)가 도는 중에 _release_side('A')·창 닫기 → 스레드가 끝나고 프로세스가 거둬짐."""

    builder = start_and_catch_running(shown_player, numbered_clip)
    shown_player._release_side("A")
    assert sip.isdeleted(builder) or not builder.isRunning()
    assert gone(builder.pid)
    assert shown_player._hover_builder is None and shown_player._hover_plan is None
    assert not shown_player._hover_timer.isActive()

    other = new_player(make_config(str(tmp_path / "other"), {}))
    other.show()
    QTest.qWaitForWindowExposed(other)
    builder = start_and_catch_running(other, numbered_clip)
    other.close()
    assert sip.isdeleted(builder) or not builder.isRunning()
    assert gone(builder.pid)
    assert len(real_builders) == 2

    def ffmpeg_children():
        return [p.pid for p in psutil.Process().children(recursive=True) if "ffmpeg" in p.name().lower()]

    wait_until(lambda: ffmpeg_children() == [], 5, f"ffmpeg 프로세스가 남았습니다: {ffmpeg_children()}")


def test_reopening_same_path_restarts_builder(slow_ffmpeg, shown_player, numbered_clip, real_builders):
    """같은 경로를 A로 다시 열면 옛 워커가 멈추고(옛 ffmpeg 없음) 새 계획에서 새 워커가 뜸 (스펙: 같은 경로도 다시 만듦)."""
    player = shown_player
    old = start_and_catch_running(player, numbered_clip)
    old_pid = old.pid
    assert player.open_file("A", numbered_clip) is True
    assert sip.isdeleted(old) or not old.isRunning()
    assert gone(old_pid)
    assert player._hover_builder is None and player._hover_path == numbered_clip  # 새 계획 — 워커는 쉬는 때 다시

    wait_until(lambda: player._hover_builder is not None and player._hover_builder.pid is not None, 5,
               "다시 연 파일의 워커를 띄우지 않았습니다")
    assert player._hover_builder is not old and player._hover_builder.pid != old_pid
    assert [builder.path for builder in real_builders] == [numbered_clip, numbered_clip]


def test_opening_next_file_pauses_old_builder_while_opening(slow_ffmpeg, shown_player, numbered_clip, second_clip, real_builders,
                                                           monkeypatch):
    """도는 워커가 있는데 다음 파일을 열면(↑↓·사이드바) 새 캡처를 여는 동안 옛 ffmpeg는 정지돼 있음 — 열기(NAS에서 ffprobe·파이프 ffmpeg
    시작·첫 디코드)와 옛 띠의 디코드가 다투지 않게. open_file 맨 앞(경로 정리 직후)이 멈추고, 연 뒤의 _hover_thumbs_open → close가 kill.
    여는 순간의 상태는 _open_movie_capture를 감싸 그 안에서 봄 — 증거 둘:
    - **멈춤 표지**(모든 플랫폼): 여는 길에 들어설 때 옛 워커의 paused가 이미 True — 이 시험이 지키는 플레이어의 몫(여는 길 맨 앞에서 멈춤을 검).
    - **프로세스 상태**(POSIX만 — SIGSTOP이 닿을 때까지 한도 1초): psutil이 stopped. Windows의 psutil status()는 파이프 쓰기에서 막힌
      스레드가 있으면 정지돼 있어도 running이라(빌더 시험의 `status` 갈래를 Windows에서 건너뛰는 까닭과 같음) 보지 않음 — 2026-11-12 전에는
      여기서도 봐서 배포 CI의 Windows 작업이 두 번(1.9.0·1.9.1) 이 시험으로 실패했음. 표지가 실제 정지로 이어지는 것은 Windows에서도
      빌더 시험의 `drain` 갈래(test_hover_strip_builder — 파이프를 비워 동작으로)가 봄."""
    player = shown_player
    old = start_and_catch_running(player, numbered_clip)
    pid = old.pid
    seen = []
    real_open = player._open_movie_capture
    posix = sys.platform != "win32"

    def status_of(pid):
        try:
            return psutil.Process(pid).status()
        except psutil.NoSuchProcess:
            return "끝남"

    def recording_open(path):
        requested = old.paused
        status = None
        if posix:
            deadline = time.monotonic() + 1
            status = status_of(pid)
            while status != psutil.STATUS_STOPPED and time.monotonic() < deadline:
                time.sleep(0.005)
                status = status_of(pid)
        seen.append((path, requested, status))
        return real_open(path)

    monkeypatch.setattr(player, "_open_movie_capture", recording_open)
    assert player.open_file("A", second_clip) is True
    assert seen == [(second_clip, True, psutil.STATUS_STOPPED if posix else None)]
    assert sip.isdeleted(old) or not old.isRunning()
    assert gone(pid)  # 연 뒤에는 끝남 (정지된 채 kill) — 끝난 PID가 잠깐 남는 Windows는 사라지기를 기다림 (process_checks)
    assert player._hover_path == second_clip and player._hover_builder is None


def test_failed_open_leaves_old_builder_resumable(fake_builders, player_with_clip, numbered_clip, tmp_path, dialogs):
    """열기 맨 앞의 멈춤은 열지 못했을 때(없는 파일 — 창으로 알리고 False)·B를 열 때도 걸리지만, 옛 띠는 그대로라 다음 쉬는 틱이 되돌림
    (멈춘 채 남지 않음)."""
    player = player_with_clip
    wait_until(lambda: len(fake_builders) == 1, 3, "워커를 띄우지 않았습니다")
    builder = fake_builders[0]
    wait_until(lambda: builder.paused is False, 2, "워커가 쉬지 못합니다")

    assert player.open_file("A", str(tmp_path / "없는 영상.mov")) is False
    assert builder.paused is True and player._hover_builder is builder and player._hover_path == numbered_clip
    wait_until(lambda: builder.paused is False, 2, "열지 못한 뒤 옛 워커를 이어 가지 않았습니다")
    assert dialogs.messages  # 열지 못함 창 (기존 동작)
    assert len(fake_builders) == 1 and not builder.stopped


def test_stale_plan_never_shows_after_a_is_dropped_elsewhere(player_with_clip):
    """_release_side를 거치지 않고 A를 놓는 길(job 불러오기의 cap_a.release·None·filename_a "")이 띠가 끝난 뒤(틱도 멈춤)에 와도 호버에
    옛 파일의 번호·그림이 뜨지 않음 — 조회마다 캡처·파일 이름을 다시 봄. A의 파일 이름이 계획의 것이 아니어도 마찬가지."""
    player = player_with_clip
    slider, popup = player.positionScroll, player._hover_popup
    wait_until(lambda: strip_done(player), WAIT_S, "띠를 다 만들지 못했습니다")
    hover(slider, slider.width() // 2)
    assert popup.isVisible() and popup_image(popup) is not None

    path, player.filename_a = player.filename_a, "/다른/영상.mov"
    hover(slider, slider.width() // 2)
    assert not popup.isVisible()
    player.filename_a = path
    hover(slider, slider.width() // 2)
    assert popup.isVisible()

    player.cap_a.release()  # job 불러오기(player_playback._load_job_list)의 세 줄 그대로
    player.cap_a = None
    player.filename_a = ""
    for target in (player.positionScroll, player.overlaySlider):
        hover(target, target.width() // 2)
        assert not popup.isVisible()


def test_job_switch_without_videos_drops_the_strip(new_player, dialogs, work_area, qapp):
    """실제 job 불러오기 길: 영상이 있는 job에서 띠가 끝난 뒤 영상이 없는 job을 고르면 A가 놓이며 띠도 버림 (계획·워커 없음, 창 없음)."""
    write_test_video(os.path.join(work_area.local, "S1", "job_01", "scene-001", "frames", "a.mov"))
    os.makedirs(os.path.join(work_area.local, "S1", "job_02", "scene-001", "frames"))
    player = new_player(make_config(work_area.local, {"SMOKE": work_area.stored}, work_area.path_map))
    player.resize(1200, 800)
    player.show()
    QTest.qWaitForWindowExposed(player)
    player.workComboBox.setCurrentText("SMOKE")
    player.seasonComboBox.setCurrentText("S1")
    player.jobComboBox.setCurrentText("job_01")
    assert player.cap_a is not None and player._hover_plan is not None  # 첫 영상을 A로 엶
    wait_until(lambda: strip_done(player), WAIT_S, "띠를 다 만들지 못했습니다")
    builder = player._hover_builder

    player.jobComboBox.setCurrentText("job_02")
    assert player.cap_a is None and player.filename_a == ""
    assert player._hover_plan is None and player._hover_strip is None and player._hover_builder is None
    assert sip.isdeleted(builder) or not builder.isRunning()
    hover(player.positionScroll, player.positionScroll.width() // 2)
    assert not player._hover_popup.isVisible()
    assert dialogs.errors() == []


def test_dead_capture_hides_popup_and_stops_tick(player_with_clip):
    """재생 캡처가 닫히면(파이프 도중 실패·release) 틱 한 번에 띠를 버리고 창을 숨기고 틱을 멈춤 (Review Focus 1)."""
    player = player_with_clip
    slider, popup = player.positionScroll, player._hover_popup
    hover(slider, slider.width() // 3)
    assert popup.isVisible()

    player.cap_a.release()
    player._hover_thumbs_tick()
    assert player._hover_plan is None and player._hover_strip is None and not player._hover_timer.isActive()
    assert not popup.isVisible()
    hover(slider, slider.width() // 3)
    assert not popup.isVisible()


# ---------------------------------------------------------------- 만들지 않음·실패

def test_size_cap_skips_with_log(player_with_clip, numbered_clip, monkeypatch, capsys):
    """파일이 MAX_FILE_BYTES보다 크면 띠를 만들지 않음 (기록 한 줄) — 호버는 번호 + 빈 상자 (그 파일 비율의 상자)."""
    player = player_with_clip
    monkeypatch.setattr(hover_strip, "MAX_FILE_BYTES", 1)
    capsys.readouterr()
    assert player.open_file("A", numbered_clip) is True
    reason = hover_strip.skip_reason(numbered_clip)

    QTest.qWait(past_start_delay_ms())
    assert player._hover_builder is None and player._hover_strip is None and not player._hover_timer.isActive()
    slider, popup = player.positionScroll, player._hover_popup
    hover(slider, slider.width() - 1)
    assert popup.isVisible() and popup.number_label.text() == str(CLIP_COUNT) and popup_image(popup) is None
    assert (popup.image_label.width(), popup.image_label.height()) == (320, 180)
    out = capsys.readouterr().out  # 열고 START_DELAY_S 넘게 쉬고 호버한 뒤까지 — 기록 줄은 정확히 한 번
    assert out.count(f"{LOG_PREFIX} 띠를 만들지 않음: {reason} — {numbered_clip}") == 1
    assert "띠 만들기 시작" not in out


def test_unknown_size_or_unreadable_file_skips_with_log(player_with_clip, numbered_clip, tmp_path, capsys):
    """장수·크기를 모르는 캡처(get이 0)와 크기를 읽지 못하는 파일(os.stat OSError)은 띠를 만들지 않음 — 기록(OSError는 트레이스백까지)만
    남기고 열기는 그대로 (예외를 open_file로 올리지 않음). 계획이 없으니 호버에 창 없음."""
    player = player_with_clip
    capsys.readouterr()
    player._hover_thumbs_open(numbered_clip, 0, 320, 180)
    assert player._hover_plan is None and not player._hover_timer.isActive()
    assert f"{LOG_PREFIX} 띠를 만들지 않음: 장수·크기를 알 수 없음 (장수 0, 320×180) — {numbered_clip}" in capsys.readouterr().out

    missing = str(tmp_path / "gone.mov")
    player._hover_thumbs_open(missing, CLIP_COUNT, 320, 180)
    assert player._hover_plan is None and not player._hover_timer.isActive()
    err = capsys.readouterr().err
    assert f"{LOG_PREFIX} 파일 크기를 읽지 못해 띠를 만들지 않음 — {missing}" in err
    assert "Traceback" in err and "FileNotFoundError" in err
    hover(player.positionScroll, player.positionScroll.width() // 2)
    assert not player._hover_popup.isVisible()


def test_builder_failure_logs_and_shows_window_once(fake_builders, player_with_clip, numbered_clip, monkeypatch, dialogs,
                                                     capsys):
    """워커 실패 → 기록(stderr)은 매번, 오류 창은 파일마다 한 번. 틱은 멈춤."""
    player = player_with_clip
    shown = []
    real_show_error = error_window.show_error

    def recording_show_error(prefix, text):
        shown.append((prefix, text))
        real_show_error(prefix, text)

    monkeypatch.setattr(error_window, "show_error", recording_show_error)
    wait_until(lambda: len(fake_builders) == 1, 3, "워커를 띄우지 않았습니다")
    builder = fake_builders[0]

    builder.failed.emit("가짜 실패 1")
    builder.failed.emit("가짜 실패 2")
    QApplication.processEvents()

    message = f"띠를 만들지 못했습니다 — {numbered_clip}\n가짜 실패 1\n\nSettings → {MENU_TEXT}을 끄면 만들지 않습니다"
    assert shown == [(LOG_PREFIX, message)]
    assert dialogs.criticals == [message]  # error_window.show_window → QMessageBox.critical (dialogs가 가로챔)
    err = capsys.readouterr().err
    assert err.count(f"{LOG_PREFIX} 띠를 만들지 못했습니다 — {numbered_clip}") == 2 and "가짜 실패 2" in err
    assert not player._hover_timer.isActive()


def test_failure_window_once_per_file_across_files(fake_builders, player_with_clip, numbered_clip, second_clip, dialogs, capsys):
    """실패하는 두 파일을 오가도(A → B → A) 오류 창은 파일마다 한 번 — 세션 동안 실패한 파일을 모두 기억하므로 A의 두 번째 실패는 기록만
    (기억이 마지막 파일 하나뿐이면 오갈 때마다 창이 다시 뜸)."""
    player = player_with_clip

    def fail_current(text, count):
        wait_until(lambda: len(fake_builders) == count, 3, f"워커 {count}번째를 띄우지 않았습니다")
        fake_builders[-1].failed.emit(text)
        QApplication.processEvents()

    fail_current("A 실패 1", 1)
    assert player.open_file("A", second_clip) is True
    fail_current("B 실패", 2)
    assert player.open_file("A", numbered_clip) is True
    fail_current("A 실패 2", 3)

    assert [text.split("\n", 1)[0] for text in dialogs.criticals] == [
        f"띠를 만들지 못했습니다 — {numbered_clip}", f"띠를 만들지 못했습니다 — {second_clip}",
    ]
    err = capsys.readouterr().err
    assert err.count(f"{LOG_PREFIX} 띠를 만들지 못했습니다 — {numbered_clip}") == 2 and "A 실패 2" in err  # 창 없이도 기록은 매번


def test_missing_ffmpeg_reports_once_and_stops_tick(player_with_clip, numbered_clip, monkeypatch, dialogs, capsys):
    """ffmpeg를 찾지 못해 워커를 만들지 못하면 실패와 같은 길(기록 + 창 1회)이고 틱을 멈춤 — 50ms마다 다시 시도해 창이 쌓이지 않음."""
    player = player_with_clip

    def no_ffmpeg():
        raise external_tools.ToolNotFoundError("시험: ffmpeg 없음")

    monkeypatch.setattr(hover_strip_builder, "ffmpeg_path", no_ffmpeg)
    wait_until(lambda: not player._hover_timer.isActive(), 3, "틱이 멈추지 않았습니다")
    QTest.qWait(300)
    assert player._hover_builder is None
    assert len(dialogs.criticals) == 1 and dialogs.criticals[0].startswith(f"띠를 만들지 못했습니다 — {numbered_clip}\n")
    assert "ToolNotFoundError: 시험: ffmpeg 없음" in dialogs.criticals[0]
    assert capsys.readouterr().err.count(f"{LOG_PREFIX} 띠를 만들지 못했습니다") == 1


@pytest.mark.parametrize("parent_kind", ["this_platform", "win32"])
def test_close_detaches_filters_and_deletes_popup(new_player, numbered_clip, tmp_path, monkeypatch, capsys, parent_kind):
    """창을 닫으면(_release_resources_on_close → _hover_thumbs_destroy) 두 필터를 떼고 커서 위 창을 바로 지움 — 닫힌 슬라이더에 호버·창
    비활성이 와도 lookup이 불리지 않고 예외·창이 없음. win32: popup_parent가 Windows 갈래(desktop screen — Qt가 parent를 비워 parent 없는
    창)여도 지워짐(이 길이 Windows의 유일한 정리). 다시 불러도 되고, 지운 뒤 _hover_thumbs_open은 아무것도 하지 않음."""
    if parent_kind == "win32":
        real_popup_parent = player_hover_thumbs.popup_parent

        def windows_popup_parent(window):
            with pytest.MonkeyPatch.context() as patch:  # popup_parent만 Windows 갈래로 (플레이어의 다른 코드는 이 플랫폼 그대로)
                patch.setattr(sys, "platform", "win32")
                return real_popup_parent(window)

        monkeypatch.setattr(player_hover_thumbs, "popup_parent", windows_popup_parent)
    player = new_player(make_config(str(tmp_path), {}))
    player.resize(1200, 800)
    player.show()
    QTest.qWaitForWindowExposed(player)
    assert player.open_file("A", numbered_clip) is True
    popup, filters = player._hover_popup, list(player._hover_filters)
    assert popup.parent() is (None if parent_kind == "win32" or sys.platform == "win32" else player)
    seen = []
    for hover_filter in filters:
        real_lookup = hover_filter._lookup
        hover_filter._lookup = lambda value, real=real_lookup: seen.append(value) or real(value)
    hover(player.positionScroll, player.positionScroll.width() // 2)
    assert popup.isVisible() and seen  # Enter·MouseMove 각각 한 번
    calls = len(seen)

    player.close()
    assert sip.isdeleted(popup)
    assert player._hover_popup is None and player._hover_filters == [] and player._hover_plan is None
    for slider in (player.positionScroll, player.overlaySlider):
        hover(slider, slider.width() // 3)
    QApplication.sendEvent(player, QEvent(QEvent.WindowDeactivate))
    QApplication.processEvents()
    assert len(seen) == calls  # 떼어진 필터 — lookup이 더 불리지 않음
    player._hover_thumbs_destroy()  # 여러 번 불러도 됨
    player._hover_thumbs_open(numbered_clip, CLIP_COUNT, 320, 180)  # 지운 뒤에는 아무것도
    assert player._hover_plan is None and not player._hover_timer.isActive()
    assert "슬라이더 호버 처리 중 오류" not in capsys.readouterr().err


def test_popup_is_owned_by_the_player(shown_player):
    """커서 위 창의 parent는 popup_parent(플레이어) — Mac·Linux는 플레이어 창(창과 함께 지워짐), Windows는 desktop screen이라 Qt가 parent를
    비움(parent 없는 창 — slider_preview.popup_parent 설명). 어느 쪽이든 따로 뜨는 ToolTip 창."""
    popup = shown_player._hover_popup
    assert popup.parent() is (None if sys.platform == "win32" else shown_player)
    assert popup.isWindow() and popup.windowType() == Qt.ToolTip


def test_disabled_feature_shows_nothing(shown_player, numbered_clip, monkeypatch, qapp):
    """기능을 끄면 계획도 워커도 없고 호버에 창이 뜨지 않음. 예전 'Position' 툴팁도 없음 (창이 그 자리를 대신함 — 꺼도 되살리지 않음)."""
    player = shown_player
    monkeypatch.setattr(hover_strip, "_enabled", hover_strip.enabled())  # 시험 뒤 되돌림
    hover_strip.set_enabled(False)
    assert player.open_file("A", numbered_clip) is True
    QTest.qWait(past_start_delay_ms())
    assert player._hover_plan is None and player._hover_builder is None and not player._hover_timer.isActive()
    for slider in (player.positionScroll, player.overlaySlider):
        hover(slider, slider.width() // 2)
        assert not player._hover_popup.isVisible()
    assert player.positionScroll.toolTip() == ""


def test_single_frame_movie_shows_1(shown_player, tmp_path, capsys):
    """한 장짜리 영상(슬라이더 최대값 1): 모든 x에서 번호 1, 0으로 나누지 않음, 띠는 샘플 0 하나 (Review Focus 4)."""
    player = shown_player
    path = str(tmp_path / "single.mov")
    make_numbered_clip(path, count=1)
    assert player.open_file("A", path) is True
    slider, popup = player.positionScroll, player._hover_popup
    assert slider.maximum() == 1 and player._hover_plan.total == 1

    for x in range(0, slider.width(), 7):
        hover(slider, x)
        assert popup.isVisible() and popup.number_label.text() == "1", x
    wait_until(lambda: strip_done(player), WAIT_S, "한 장짜리 띠를 만들지 못했습니다")
    hover(slider, slider.width() - 1)
    assert popup.number_label.text() == "1" and frame_number(popup_image(popup)) == 0
    assert "슬라이더 호버 처리 중 오류" not in capsys.readouterr().err


# ---------------------------------------------------------------- 키프레임 거친 띠 (스펙 2026-11-11 §3)


def _flat(strip, j, value):
    strip.put(j, bytes([value]) * strip.frame_bytes)


def test_lookup_falls_back_to_coarse_strip(fake_builders, player_with_clip, numbered_clip, qapp):
    """조회(_hover_entry): 정확한 띠의 샘플이 차 있으면 그것, 아니면 지금 워커의 거친 띠에서 가장 가까운 키프레임이 차 있으면 그것, 아니면 빈 상자.
    워커가 없거나 거친 띠가 없으면 빈 상자. 번호는 늘 프레임 + 1. 창(호버)도 같은 그림."""
    player = player_with_clip
    assert player._hover_builder is None  # 열린 직후 (START_DELAY_S 전) — 워커 없음
    assert player._hover_entry(13) == ("14", None)
    wait_until(lambda: len(fake_builders) == 1, 3, "워커를 띄우지 않았습니다")
    builder = fake_builders[0]
    assert player._hover_entry(13) == ("14", None)  # 거친 띠 없음

    coarse = hover_keyframes.KeyframeStrip([0, 12, 24, 36], 320, 180)
    _flat(coarse, 0, 10)
    _flat(coarse, 1, 60)
    builder.coarse_strip = coarse
    number, image = player._hover_entry(13)
    assert number == "14" and image is not None and int(image[0, 0, 0]) == 60  # 가장 가까운 키프레임 12 (행 1)
    assert player._hover_entry(30) == ("31", None)  # 24·36 같은 거리 → 앞쪽 24(행 2) — 아직 안 참
    _flat(coarse, 2, 110)
    assert int(player._hover_entry(30)[1][0, 0, 0]) == 110

    strip = player._hover_strip
    _flat(strip, 13, 200)  # 정확한 샘플이 차면 그것이 먼저
    assert int(player._hover_entry(13)[1][0, 0, 0]) == 200

    _flat(coarse, 3, 160)
    slider, popup = player.positionScroll, player._hover_popup
    for x in sample_xs(slider):
        hover(slider, x)
        frame = int(popup.number_label.text()) - 1
        shown = popup_image(popup)
        if strip.has(frame):
            expected = strip.image(frame)
        else:
            expected = coarse.image(coarse.nearest(frame))
        assert shown is not None and np.array_equal(shown, expected), (x, frame)

    builder.coarse_strip = None  # 워커가 버리면(정확한 띠 완성 등) 다시 빈 상자
    assert player._hover_entry(30) == ("31", None)


def test_coarse_done_logs_one_line_and_ignores_replaced_builder(fake_builders, player_with_clip, numbered_clip, second_clip, capsys):
    """coarse_done → 기록 한 줄 '거친 띠 완성: <채운>/<장수>장 <초>초 — <파일>' (장수는 워커의 coarse_count). 옛 워커가 놓이기 전에 낸 신호는 버림."""
    player = player_with_clip
    wait_until(lambda: len(fake_builders) == 1, 3, "워커를 띄우지 않았습니다")
    builder = fake_builders[0]
    builder.coarse_count = 17
    capsys.readouterr()
    builder.coarse_done.emit(17, 2.5)
    QApplication.processEvents()
    out = capsys.readouterr().out
    assert [line for line in out.splitlines() if "거친 띠" in line] == [f"{LOG_PREFIX} 거친 띠 완성: 17/17장 2.5초 — {numbered_clip}"]
    assert player._hover_timer.isActive()  # 거친 띠는 끝이 아님 — 정확한 띠를 위해 틱은 그대로

    assert player.open_file("A", second_clip) is True
    builder.blockSignals(False)  # release_worker가 막은 것을 풂 — 막기 전에 대기열에 들어간 신호를 흉내 냄
    builder.coarse_done.emit(17, 3.0)
    QApplication.processEvents()
    assert "거친 띠" not in capsys.readouterr().out


@pytest.mark.parametrize("ffprobe", ["works", "missing"])
def test_long_h264_builds_coarse_then_exact_strip(shown_player, h264_long, real_builders, monkeypatch, tmp_path, dialogs, capsys,
                                                  ffprobe):
    """진짜 워커로 긴 H.264(간격 > 1): 기록이 '띠 만들기 시작' → '거친 띠 먼저' → '거친 띠 완성' → '띠 완성' 차례, 다 만든 뒤 거친 띠는 버려져
    호버는 정확한 띠의 그림. ffprobe가 없으면(missing) 기록(stderr) 한 줄 뒤 정확한 띠만 — 어느 쪽도 오류 창 없음."""
    monkeypatch.setattr(hover_strip, "MAX_THUMBS", 50)  # 200장 → 간격 4, 50장
    if ffprobe == "missing":
        monkeypatch.setattr(hover_strip_builder, "ffprobe_path", lambda: str(tmp_path / "no_such_ffprobe"))
    shown = []
    monkeypatch.setattr(error_window, "show_error", lambda *args: shown.append(args))
    player = shown_player
    assert player.open_file("A", h264_long) is True
    plan = player._hover_plan
    assert (plan.total, plan.step, plan.count) == (200, 4, 50)
    wait_until(lambda: strip_done(player), WAIT_S, "띠를 다 만들지 못했습니다")
    builder = player._hover_builder
    assert len(real_builders) == 1 and builder.coarse_strip is None

    captured = capsys.readouterr()
    lines = [line for line in captured.out.splitlines() if line.startswith(LOG_PREFIX)]
    start = f"{LOG_PREFIX} 띠 만들기 시작: 50장(간격 4, 전체 200장) 320×180 — {h264_long}"
    finished = [line for line in lines if line.startswith(f"{LOG_PREFIX} 띠 완성: 50/50장 ")]
    assert start in lines and len(finished) == 1
    if ffprobe == "works":
        first = f"{LOG_PREFIX} 거친 띠 먼저: 키프레임 17장 → 17장(간격 1, 전체 200장) — {h264_long}"
        coarse_done = [line for line in lines if line.startswith(f"{LOG_PREFIX} 거친 띠 완성: 17/17장 ")]
        assert len(coarse_done) == 1 and coarse_done[0].endswith(f"초 — {h264_long}")
        assert lines.index(start) < lines.index(first) < lines.index(coarse_done[0]) < lines.index(finished[0])
        assert len(builder.pids) == 4  # 헤더 ffprobe → 패킷 ffprobe → 거친 ffmpeg → 정확한 ffmpeg
    else:
        assert not any("거친 띠 먼저" in line or "거친 띠 완성" in line for line in lines)
        head = f"{LOG_PREFIX} 거친 띠를 만들지 못했습니다(정확한 띠는 계속) — {h264_long}"
        assert [line for line in captured.err.splitlines() if line.startswith(LOG_PREFIX)] == [head]
        assert "no_such_ffprobe" in captured.err
        command = hover_keyframes.header_command(str(tmp_path / "no_such_ffprobe"), h264_long)
        assert f"명령: {' '.join(command)}" in captured.err  # 어느 OS에서든 실패한 ffprobe 경로가 기록에 (Windows 예외 글에는 없음)
    assert shown == [] and dialogs.messages == []

    slider, popup = player.positionScroll, player._hover_popup
    for x in sample_xs(slider):
        hover(slider, x)
        frame = int(popup.number_label.text()) - 1
        assert frame_number(popup_image(popup)) == plan.source_frame(plan.sample_for(frame)), x
