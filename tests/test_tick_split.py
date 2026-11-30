"""재생 한 바퀴의 '틱 분해' 기록 줄 (2026-11-30 — Windows 4K 재생 진단).

`[측정] N장 …` 줄 바로 다음에 같은 Play의 한 줄: 프레임 한 장의 시간이 어디에 쓰였는지 —
`[측정] 틱 분해(장당 ms): 받기 5.4(기다림 0.3) · 변환 2.9 · 그리기 준비 0.4 · 틱의 나머지 1.2 · 화면 그리기 9.8 · 틱 밖 나머지 12.3 · 쉼 9.7 — <파일>`.
기다림(캡처의 supply_wait_s)·화면 그리기(영상 아이템의 paint_seconds)·쉼(이벤트 디스패처)은 잴 수 없으면 항목째 빠짐 — 0으로 지어내지 않음.
"""

import re

import pytest
from PyQt5.QtCore import QAbstractEventDispatcher, QEventLoop, QTimer

from tests.conftest import write_test_video
from tests.prores_clips import make_numbered_clip
from tests.test_pipe_player import open_pipe, pipe_log, player, windows  # noqa: F401 (픽스처)
from tests.test_work_paths_ui import make_config, new_player  # noqa: F401 (new_player: 픽스처)
from yesoncheck.player_playback import tick_split_line

CLIP_COUNT = 24
MEASURE = re.compile(r"^\[측정\] (\d+)장 (\d+\.\d\d)초 ")
SPLIT = re.compile(r"^\[측정\] 틱 분해\(장당 ms\): (.+) — (.+)$")
ITEM = re.compile(r"^(받기|변환|그리기 준비|틱의 나머지|화면 그리기|틱 밖 나머지|쉼) (\d+\.\d)(?:\(기다림 (\d+\.\d)\))?$")


# ---------------------------------------------------------------- 줄 만들기 (순수 함수)

FULL = {"receive": 0.054, "wait": 0.003, "convert": 0.029, "prepare": 0.004, "ticks": 0.099, "paint": 0.098, "sleep": 0.097}


def test_line_has_every_item_in_order():
    line = tick_split_line(10, 0.417, FULL, "a.mov")
    assert line == ("[측정] 틱 분해(장당 ms): 받기 5.4(기다림 0.3) · 변환 2.9 · 그리기 준비 0.4 · 틱의 나머지 1.2 · "
                    "화면 그리기 9.8 · 틱 밖 나머지 12.3 · 쉼 9.7 — a.mov")


def test_missing_wait_drops_the_parentheses():
    line = tick_split_line(10, 0.417, {**FULL, "wait": None}, "a.mov")
    assert "받기 5.4 · 변환 2.9" in line and "기다림" not in line


def test_missing_paint_goes_into_outside_rest():
    line = tick_split_line(10, 0.417, {**FULL, "paint": None}, "a.mov")
    assert "화면 그리기" not in line and "틱 밖 나머지 22.1 · 쉼 9.7" in line


def test_missing_sleep_goes_into_outside_rest():
    line = tick_split_line(10, 0.417, {**FULL, "sleep": None}, "a.mov")
    assert line.endswith("화면 그리기 9.8 · 틱 밖 나머지 22.0 — a.mov")


def test_negative_outside_rest_is_zero():
    line = tick_split_line(10, 0.25, FULL, "a.mov")  # 틱 + 그리기 + 쉼(0.294) > 전체(0.25) — 경계·반올림
    assert "틱 밖 나머지 0.0" in line


def items(line):
    """줄의 항목 → {이름: ms}, 기다림(없으면 None)."""
    body, _name = SPLIT.match(line).groups()
    values, wait = {}, None
    for part in body.split(" · "):
        label, value, waited = ITEM.match(part).groups()
        values[label] = float(value)
        if waited is not None:
            wait = float(waited)
    return values, wait


@pytest.mark.parametrize("parts", [FULL, {**FULL, "paint": None}, {**FULL, "sleep": None, "wait": None},
                                   {"receive": 0.1234, "wait": 0.0, "convert": 0.0567, "prepare": 0.0089, "ticks": 0.3001,
                                    "paint": 0.2222, "sleep": 0.0}])
def test_items_add_up_to_the_whole(parts):
    frames, elapsed = 7, 1.0
    values, _wait = items(tick_split_line(frames, elapsed, parts, "a.mov"))
    assert sum(values.values()) == pytest.approx(elapsed / frames * 1000, abs=0.05 * len(values))


# ---------------------------------------------------------------- 진짜 재생 (offscreen VideoPlayer)

@pytest.fixture(scope="session")
def short_prores(tmp_path_factory):
    path = str(tmp_path_factory.mktemp("tick_split") / "tick_split_4444.mov")
    make_numbered_clip(path, count=CLIP_COUNT, fps="24", profile="4", pix_fmt="yuv444p10le")
    return path


def run_event_loop_until(condition, limit_ms=30000):
    """진짜 이벤트 루프(막혀 쉬는 동안 디스패처가 aboutToBlock·awake를 냄)를 condition이 참이 될 때까지."""
    loop = QEventLoop()
    poll = QTimer()
    poll.timeout.connect(lambda: loop.quit() if condition() else None)
    poll.start(5)
    QTimer.singleShot(limit_ms, loop.quit)
    loop.exec_()
    poll.stop()
    assert condition(), "제한 시간 안에 끝나지 않음"


def spin(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec_()


def measure_pair(out):
    """[측정] N장 줄과 틱 분해 줄 — (N장 줄들, 틱 분해 줄들, 틱 분해 줄이 늘 N장 줄 바로 다음인가)."""
    lines = out.splitlines()
    runs = [i for i, line in enumerate(lines) if MEASURE.match(line)]
    splits = [i for i, line in enumerate(lines) if SPLIT.match(line)]
    return [lines[i] for i in runs], [lines[i] for i in splits], [i + 1 for i in runs] == splits


def test_pipe_playback_prints_tick_split_right_after_measurement(player, pipe_log, short_prores, windows, capsys):  # noqa: F811
    """파이프 캡처를 끝까지: 틱 분해 줄이 [측정] 줄 바로 다음에 한 번, 기다림(파이프)·쉼(디스패처) 있음, 화면 그리기 없음(offscreen raster의
    픽스맵 아이템 — paint_seconds 없음), 항목 합 = 초 ÷ 장수 × 1000."""
    open_pipe(player, "A", short_prores, pipe_log)
    capsys.readouterr()
    player.play_video()
    run_event_loop_until(lambda: not player.timer.isActive())
    out = capsys.readouterr().out
    runs, splits, adjacent = measure_pair(out)
    assert len(runs) == 1 and len(splits) == 1 and adjacent, out
    print(splits[0])  # 보고용 — 시험 클립으로 찍힌 실제 줄
    frames, seconds = (float(x) for x in MEASURE.match(runs[0]).groups())
    values, wait = items(splits[0])
    assert list(values) == ["받기", "변환", "그리기 준비", "틱의 나머지", "틱 밖 나머지", "쉼"]
    assert wait is not None and wait <= values["받기"]
    assert values["쉼"] > 0  # 진짜 루프에서 타이머를 기다리며 쉼
    assert sum(values.values()) == pytest.approx(seconds / frames * 1000, abs=0.05 * len(values) + 0.01)
    assert SPLIT.match(splits[0]).group(2) == "tick_split_4444.mov"


def test_paused_playback_prints_neither_line_and_stops_listening(player, pipe_log, short_prores, windows, capsys):  # noqa: F811
    """도중에 멈추면 두 줄 모두 없음 — 그 Play의 기록은 닫히고 디스패처 신호도 끊김(쉬어도 그 기록의 쉼이 늘지 않음)."""
    open_pipe(player, "A", short_prores, pipe_log)
    capsys.readouterr()
    player.play_video()
    run = player._measure_run
    run_event_loop_until(lambda: run.frames >= 3)
    player.pause_video()
    assert player._measure_run is None
    slept = run.sleep
    spin(80)  # 쉬는 루프 — 신호가 남아 있으면 쉼이 늘어남
    assert run.sleep == slept
    runs, splits, _adjacent = measure_pair(capsys.readouterr().out)
    assert runs == [] and splits == []


def test_finished_playback_stops_listening_so_next_play_counts_alone(player, pipe_log, short_prores, windows, capsys):  # noqa: F811
    """끝까지 간 Play의 기록은 줄을 찍은 뒤 신호를 끊음 — 다음 Play(새 기록) 동안 옛 기록의 쉼이 늘지 않음(두 번 세지 않음)."""
    open_pipe(player, "A", short_prores, pipe_log)
    player.play_video()
    first = player._measure_run
    run_event_loop_until(lambda: not player.timer.isActive())
    assert player._measure_run is None
    slept = first.sleep
    player.play_video()
    second = player._measure_run
    assert second is not first
    run_event_loop_until(lambda: second.frames >= 3)
    player.pause_video()
    assert first.sleep == slept and second.sleep > 0


def test_play_again_while_measuring_replaces_and_disconnects(player, pipe_log, short_prores, windows):  # noqa: F811
    """Play 위의 Play(멈춤 없이 기록이 바뀜 — 타이머를 멈춘 다른 길 뒤): 옛 기록은 신호를 끊음."""
    open_pipe(player, "A", short_prores, pipe_log)
    player.play_video()
    first = player._measure_run
    player.timer.stop()  # pause 없이 타이머만 멈춘 길 (영상 열기의 멈춤 등)
    player.play_video()
    assert player._measure_run is not first
    slept = first.sleep
    spin(80)
    assert first.sleep == slept
    player.pause_video()


def test_cv2_capture_has_no_wait(new_player, dialogs, tmp_path, capsys):  # noqa: F811
    """cv2 캡처(supply_wait_s 없음): 받기 뒤 괄호 없음 — 0으로 지어내지 않음."""
    player = new_player(make_config(str(tmp_path), {}))
    assert player.open_file("A", write_test_video(str(tmp_path / "plain.mp4"), frames=12)) is True
    assert not hasattr(player.cap_a, "supply_wait_s")
    capsys.readouterr()
    player.play_video()
    run_event_loop_until(lambda: not player.timer.isActive())
    runs, splits, adjacent = measure_pair(capsys.readouterr().out)
    assert len(splits) == 1 and adjacent
    values, wait = items(splits[0])
    assert wait is None and "기다림" not in splits[0] and "받기" in values


def test_item_with_paint_seconds_reports_screen_drawing(new_player, dialogs, tmp_path, monkeypatch, capsys):  # noqa: F811
    """영상 아이템에 paint_seconds가 있으면(GL 스트림 아이템) 그 Play 동안의 차이가 '화면 그리기'로."""
    player = new_player(make_config(str(tmp_path), {}))
    assert player.open_file("A", write_test_video(str(tmp_path / "plain.mp4"), frames=12)) is True
    item = player.videoWidget.video_item
    item.paint_seconds = 5.0  # 시작 값은 0이 아니어도 됨 — 차이만 씀
    real_update = player.update_frame

    def update_and_paint(*args, **kwargs):
        item.paint_seconds += 0.0002  # 장마다 0.2ms 그렸다고 침
        return real_update(*args, **kwargs)

    monkeypatch.setattr(player, "update_frame", update_and_paint)
    capsys.readouterr()
    player.play_video()
    run_event_loop_until(lambda: not player.timer.isActive())
    _runs, splits, _adjacent = measure_pair(capsys.readouterr().out)
    values, _wait = items(splits[0])
    assert values["화면 그리기"] == pytest.approx(0.2, abs=0.05)
    assert list(values).index("화면 그리기") == list(values).index("틱의 나머지") + 1


def test_without_dispatcher_sleep_is_dropped(new_player, dialogs, tmp_path, monkeypatch, capsys):  # noqa: F811
    """디스패처가 없으면(드문 경우) 쉼 항목을 뺌 — 그 시간은 틱 밖 나머지에."""
    player = new_player(make_config(str(tmp_path), {}))
    assert player.open_file("A", write_test_video(str(tmp_path / "plain.mp4"), frames=8)) is True
    monkeypatch.setattr(QAbstractEventDispatcher, "instance", staticmethod(lambda *args: None))
    capsys.readouterr()
    player.play_video()
    player.timer.start(600000)
    while player.timer.isActive():
        player.next_frame_playback()
    _runs, splits, _adjacent = measure_pair(capsys.readouterr().out)
    assert len(splits) == 1 and "쉼" not in items(splits[0])[0]
