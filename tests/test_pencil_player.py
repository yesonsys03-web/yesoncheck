"""펜슬 도구 — 플레이어 쪽(주석 패널): 도구·묶음·밀린 저장·되돌리기.

펜을 떼면 메모리와 벡터 층만 고침(굽기·디스크·목록 다시 만들기·프레임 다시 그리기 없음) — 펜슬 획은 화면에서 늘 층이 그리고, 굽기는 내보내기용.
쉬는 동안(PENCIL_COMMIT_DELAY_MS) 새 획이 없으면 한 번 저장하고 목록을 다시 만듦. 파일이 지금이어야 하는 일(모드 끄기·다른 영상·A 놓기·job 바꾸기·
창 닫기·내보내기)은 먼저 밀린 저장을 함. 묶음 = 주석 하나(획 목록): 프레임·색·굵기·범위가 같은 동안 이어 붙이고, 파일에서 읽은 주석에는 붙이지 않음.
묶음은 id로만 찾음(save가 항목 객체를 바꿀 수 있음).
"""

import json
import os
import time
from types import SimpleNamespace

import numpy as np
import pytest
from PyQt5.QtCore import QEvent, QPointF, Qt
from PyQt5.QtGui import QMouseEvent
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QGraphicsPathItem

from tests.conftest import write_test_video
from tests.native_fakes import (  # noqa: F401 (픽스처 — new_player는 native_fakes의 픽스처가 요청함)
    fake_native_player,
    new_player,
    player_with_fake_native,
)
from tests.test_annotation_overlay import assert_untouched
from tests.test_work_paths_ui import make_config
from tests.test_work_season_job import season_player
from yesoncheck import error_window, pencil_strokes, player_annotations, ui_text
from yesoncheck.annotation_burn import burn_annotations_on_frame
from yesoncheck.frame_annotations import FrameAnnotationStore, annotation_file_path

POINTS = [(0.2, 0.2), (0.3, 0.25), (0.4, 0.3)]
RECT = {"type": "rect", "norm_x1": 0.25, "norm_y1": 0.25, "norm_x2": 0.75, "norm_y2": 0.75,
        "color": "#ff3333", "stroke_width": 4}


@pytest.fixture
def player(new_player, dialogs, tmp_path, qapp):
    player = new_player(make_config(str(tmp_path), {}))
    video = write_test_video(str(tmp_path / "clip.mov"), frames=24)
    assert player.open_file("A", video)
    qapp.processEvents()
    return player


@pytest.fixture
def counters(player, monkeypatch):
    """저장(annotation_store.save)·굽기(player_annotations.burn_annotations_on_frame)·목록 다시 만들기 수 — 진짜로도 부름."""
    count = SimpleNamespace(saves=0, burns=0, list_rebuilds=0)
    real_save = player.annotation_store.save
    real_list = player._update_annotation_list_ui

    def save(*args, **kwargs):
        count.saves += 1
        return real_save(*args, **kwargs)

    def burn(frame, annotations):
        count.burns += 1
        return burn_annotations_on_frame(frame, annotations)

    def rebuild(*args, **kwargs):
        count.list_rebuilds += 1
        return real_list(*args, **kwargs)

    monkeypatch.setattr(player.annotation_store, "save", save)
    monkeypatch.setattr(player_annotations, "burn_annotations_on_frame", burn)
    monkeypatch.setattr(player, "_update_annotation_list_ui", rebuild)
    return count


def draw(player, points=POINTS):
    player.on_pencil_finished(list(points))


def pencils(player):
    return [item for _s, _e, _a, item in player.annotation_store.all_items_sorted() if item.get("type") == "pencil"]


def stroke_count(player):
    (note,) = pencils(player)
    return len(note["strokes"])


def note_gone(player):
    return pencils(player) == []


def wait_commit(player):
    """밀린 저장 타이머가 울려 멈출 때까지 (기한 3초 — PyQt5에는 QTest.qWaitFor가 없음)."""
    deadline = time.monotonic() + 3.0
    while player._pencil_commit_timer.isActive():
        assert time.monotonic() < deadline, "펜슬 밀린 저장이 3초 안에 돌지 않음"
        QTest.qWait(20)


def annotation_file(player, video=None):
    with open(annotation_file_path(video or player.filename_a), encoding="utf-8") as handle:
        return json.load(handle)


def file_pencils(data):
    return [item for items in data["annotations"].values() for item in items if item.get("type") == "pencil"]


def overlay_pencil_count(player):
    layer = player.videoWidget.annotation_overlay
    if not layer.isVisible():
        return 0
    return sum(1 for child in layer.childItems() if isinstance(child, QGraphicsPathItem))


def send(widget, kind, pos, button, buttons):
    QApplication.sendEvent(widget.viewport(), QMouseEvent(kind, QPointF(pos), button, buttons, Qt.NoModifier))


def draw_with_mouse(player, norm_points):
    """영상 위젯의 뷰포트에 진짜 마우스 이벤트(누름 → 움직임 → 놓음)."""
    widget = player.videoWidget
    views = [widget.mapFromScene(widget._normalized_point_to_scene(x, y)) for x, y in norm_points]
    send(widget, QEvent.MouseButtonPress, views[0], Qt.LeftButton, Qt.LeftButton)
    for view in views[1:]:
        send(widget, QEvent.MouseMove, view, Qt.NoButton, Qt.LeftButton)
    send(widget, QEvent.MouseButtonRelease, views[-1], Qt.LeftButton, Qt.NoButton)


@pytest.fixture
def shown(player, qapp):
    player.resize(1200, 800)
    player.show()
    qapp.processEvents()
    return player


def index_of(combo, value):
    index = combo.findData(value)
    assert index >= 0
    return index


# ---------------------------------------------------------------- 도구


def test_pencil_is_first_and_initial_tool(player):
    assert player.annotationToolCombo.itemData(0) == "pencil" and player.annotationToolCombo.currentData() == "pencil"
    assert player.annotationToolCombo.itemText(0) == "펜슬"


def test_hint_label_follows_tool(shown):
    hint = shown.annotationPencilHintLabel
    assert hint in shown.annotation_ui_widgets
    assert shown.annotation_ui_widgets.index(hint) == shown.annotation_ui_widgets.index(shown.annotationToolCombo) + 1
    assert hint.text() == ui_text.text("annot.pencil.hint") and hint.wordWrap()
    shown.show_tool_panel("annotation")
    QApplication.processEvents()
    assert hint.isVisible()
    shown.annotationToolCombo.setCurrentIndex(index_of(shown.annotationToolCombo, "rect"))
    assert not hint.isVisible()
    shown.annotationToolCombo.setCurrentIndex(index_of(shown.annotationToolCombo, "pencil"))
    assert hint.isVisible()


@pytest.mark.parametrize("language", ["ko", "en"])
def test_hint_label_does_not_widen_the_panel(shown, language):
    """안내 라벨(긴 한 줄 글)이 보여도 주석 쪽·도구 패널·창의 최소 너비가 그대로 (Ruling 14)."""
    shown.set_ui_language(language)
    shown.show_tool_panel("annotation")
    QApplication.processEvents()
    combo = shown.annotationToolCombo

    def widths():
        for _ in range(5):  # 언어를 바꾼 뒤의 배치는 이벤트 루프 몇 바퀴 뒤에 가라앉음 (CLAUDE.md PR 3 ④)
            QApplication.processEvents()
        return (shown.toolPanel.minimumSizeHint().width(), shown.minimumSizeHint().width())

    with_hint = widths()
    assert shown.annotationPencilHintLabel.isVisible()
    combo.setCurrentIndex(index_of(combo, "rect"))
    assert not shown.annotationPencilHintLabel.isVisible()
    assert widths() == with_hint


def test_toggle_pencil_annotation(player):
    combo = player.annotationToolCombo
    combo.setCurrentIndex(index_of(combo, "rect"))
    player.toggle_pencil_annotation()
    assert combo.currentData() == "pencil" and player.annotationModeButton.isChecked()
    assert player.videoWidget.annotation_tool == "pencil"
    player.toggle_pencil_annotation()
    assert not player.annotationModeButton.isChecked() and combo.currentData() == "pencil"
    combo.setCurrentIndex(index_of(combo, "rect"))
    player.annotationModeButton.setChecked(True)
    player.toggle_pencil_annotation()  # 모드가 켜져 있어도 다른 도구면 펜슬로
    assert combo.currentData() == "pencil" and player.annotationModeButton.isChecked()


def test_toggle_pencil_without_video_shows_the_existing_notice(new_player, dialogs, tmp_path):
    player = new_player(make_config(str(tmp_path), {}))
    player.toggle_pencil_annotation()
    assert not player.annotationModeButton.isChecked()
    assert [m[:2] for m in dialogs.messages] == [("information", "주석 모드")]


# ---------------------------------------------------------------- 펜을 뗄 때: 메모리·층만


def test_stroke_end_does_no_burn_save_or_list_rebuild(shown, counters):
    shown.annotationModeButton.setChecked(True)
    draw_with_mouse(shown, [(0.2, 0.2), (0.3, 0.25), (0.4, 0.3)])
    assert counters.burns == 0 and counters.saves == 0 and counters.list_rebuilds == 0
    assert shown._pencil_commit_timer.isActive()
    assert overlay_pencil_count(shown) == 1
    assert len(pencils(shown)) == 1


def test_stroke_end_does_not_redraw_the_frame(player, monkeypatch):
    calls = []
    monkeypatch.setattr(player.videoWidget, "updateFrame", lambda *a: calls.append(a))
    monkeypatch.setattr(player, "_redraw_frame_with_annotations", lambda *a, **k: calls.append("redraw"))
    draw(player)
    assert calls == []


def test_no_frame_or_no_points_does_nothing(player):
    draw(player, [])
    assert pencils(player) == [] and not player._pencil_commit_timer.isActive()
    player.frame_a = None
    draw(player)
    assert pencils(player) == [] and not player._pencil_commit_timer.isActive()


def test_commit_after_idle_saves_once_and_refreshes_list(player, counters):
    draw(player)
    draw(player)
    wait_commit(player)
    assert counters.saves == 1 and counters.list_rebuilds == 1
    assert len(annotation_file(player)["annotations"]["0"][0]["strokes"]) == 2
    assert player.annotationListWidget.count() == 1


def test_commit_timer_is_single_shot_with_the_delay(player):
    timer = player._pencil_commit_timer
    assert timer.isSingleShot() and timer.interval() == player_annotations.PENCIL_COMMIT_DELAY_MS == 800


def test_storage_not_writable_keeps_stroke_in_memory(player, counters, monkeypatch, dialogs):
    """쓸 수 없는 자리: 획은 메모리에, 쉴 때 다시 시도하지 않음. 밀린 펜슬 획이 저장되지 못했으니 (영상, 까닭)마다 한 번 창으로 알림 —
    패널을 닫은 채(D 키) 쓰면 저장 위치 라벨이 보이지 않으므로 (최종 리뷰 F9 — 전에는 창 없이 라벨만)."""
    monkeypatch.setattr(player_annotations, "is_annotation_storage_writable", lambda path: False)
    draw(player)
    wait_commit(player)
    assert counters.saves == 0 and stroke_count(player) == 1
    assert not player._pencil_commit_timer.isActive()  # 쉴 때 다시 시도하지 않음
    ((kind, title, text),) = dialogs.messages
    assert kind == "critical" and title == "주석 저장 실패"
    assert player_annotations.annotation_storage_dir(player.filename_a) in text and "펜슬 주석은 저장되지 않습니다" in text
    draw(player)
    wait_commit(player)
    assert stroke_count(player) == 2 and len(dialogs.messages) == 1  # 다시 뜨지 않음


def test_storage_not_writable_shape_keeps_the_old_label_only(player, monkeypatch, dialogs):
    """밀린 펜슬 획이 없는 저장(도형)은 지금 그대로 — 라벨만, 창 없음."""
    monkeypatch.setattr(player_annotations, "is_annotation_storage_writable", lambda path: False)
    player.on_annotation_shape_finished(dict(RECT))
    assert dialogs.messages == []
    assert player.annotationStorageLabel.text() == ui_text.text(
        "annot.storage.not_writable", folder=player_annotations.annotation_storage_dir(player.filename_a))


# ---------------------------------------------------------------- 묶음


def test_strokes_on_same_frame_style_share_one_note(player):
    draw(player)
    draw(player, [(0.5, 0.5), (0.6, 0.6)])
    draw(player, [(0.1, 0.9)])
    (note,) = pencils(player)
    assert len(note["strokes"]) == 3 and note["id"] == player._pencil_note_id
    assert note["start_frame"] == note["end_frame"] == 0


@pytest.mark.parametrize("change", ["frame", "color", "width", "range", "tool", "mode_off", "select_other", "delete"])
def test_new_note_when_something_changes(player, change):
    player.annotationModeButton.setChecked(True)
    if change in ("select_other", "delete"):
        rect = player.annotation_store.add(0, RECT)
        player._update_annotation_list_ui()
    if change == "delete":
        player._select_annotation_in_list(rect["id"])
    draw(player)
    first = player._pencil_note_id
    assert first is not None
    if change == "frame":
        player.seek_to_frame(6)
        assert player.get_current_frame_index() == 5
    elif change == "color":
        player.annotationColorCombo.setCurrentIndex(1)
    elif change == "width":
        player.annotationStrokeWidthSpin.setValue(player.annotationStrokeWidthSpin.value() + 2)
    elif change == "range":
        player.annotationRangeEndSpin.setValue(5)
    elif change == "tool":
        combo = player.annotationToolCombo
        combo.setCurrentIndex(index_of(combo, "rect"))
        combo.setCurrentIndex(index_of(combo, "pencil"))
    elif change == "mode_off":
        player.annotationModeButton.setChecked(False)
        player.annotationModeButton.setChecked(True)
    elif change == "select_other":
        player._select_annotation_in_list(rect["id"])
    elif change == "delete":
        player.delete_selected_annotation()
        assert player.annotation_store.find_item_by_id(rect["id"]) == (None, None)
    draw(player)
    notes = pencils(player)
    assert len(notes) == 2 and player._pencil_note_id not in (None, first)
    assert {note["id"] for note in notes} == {first, player._pencil_note_id}


def test_max_strokes_starts_new_note(player, monkeypatch):
    monkeypatch.setattr(pencil_strokes, "PENCIL_MAX_STROKES", 3)
    for _ in range(4):
        draw(player)
    notes = sorted(pencils(player), key=lambda note: len(note["strokes"]))
    assert [len(note["strokes"]) for note in notes] == [1, 3]


def test_loaded_notes_are_never_extended(player, dialogs):
    """파일에서 읽은 펜슬 주석이 같은 프레임·색·굵기여도 새 획은 새 주석."""
    video = player.filename_a
    color = player.annotationColorCombo.currentData()
    width = player.annotationStrokeWidthSpin.value()
    other = FrameAnnotationStore()
    other.set_video(video)
    loaded = other.add(0, pencil_strokes.new_pencil_item("1,1 2000,2000", color, width, "loaded-note"),
                       start_frame=0, end_frame=0)
    other.save()
    assert player.open_file("A", video)
    assert [note["id"] for note in pencils(player)] == [loaded["id"]]
    draw(player)
    notes = {note["id"]: len(note["strokes"]) for note in pencils(player)}
    assert notes["loaded-note"] == 1 and len(notes) == 2 and dialogs.errors() == []


def test_range_outside_current_frame_uses_current_frame(player):
    """범위 칸이 F1~F1인데 12번 프레임에서 그으면 그 주석은 11~11 — 떼자마자 사라지지 않음 ('코드에서 확인한 것' B)."""
    player.seek_to_frame(12)
    assert player.get_current_frame_index() == 11
    assert player._get_annotation_range_0based() == (0, 0)
    draw(player)
    (note,) = pencils(player)
    assert note["start_frame"] == note["end_frame"] == 11
    assert [item["id"] for item in player._pencil_items_for_display()] == [note["id"]]


def test_range_containing_current_frame_is_used(player):
    player.annotationRangeEndSpin.setValue(5)
    player.seek_to_frame(3)
    draw(player)
    (note,) = pencils(player)
    assert (note["start_frame"], note["end_frame"]) == (0, 4)


def test_pen_down_while_playing_pauses_and_uses_shown_frame(player):
    player.seek_to_frame(8)
    player.timer.start(600000)  # 재생 중 대역 (tests/test_display_single_draw.py의 ticking과 같음)
    player.videoWidget.annotationPencilStarted.emit()
    assert not player.timer.isActive() and player._pencil_stroke_frame == player.get_current_frame_index() == 7
    draw(player)
    (note,) = pencils(player)
    assert note["start_frame"] == 7


def test_selecting_pencil_tool_clears_edit_target_and_selection(player):
    combo = player.annotationToolCombo
    combo.setCurrentIndex(index_of(combo, "rect"))
    player.annotationModeButton.setChecked(True)
    rect = player.annotation_store.add(0, RECT)
    player._update_annotation_list_ui()
    player._select_annotation_in_list(rect["id"])
    assert player.videoWidget.annotation_edit_target["id"] == rect["id"]
    combo.setCurrentIndex(index_of(combo, "pencil"))
    assert player.annotationListWidget.selectedItems() == []
    assert player.videoWidget.annotation_edit_target is None
    # 현재 항목도 풀림 — 펜슬용으로 바꾼 굵기·범위가 그 사각형을 고치지 않게 (최종 리뷰 F3)
    assert player.annotationListWidget.currentItem() is None
    assert player._get_annotation_range_0based() == (player._annotation_draft_start, player._annotation_draft_end)
    player.annotationStrokeWidthSpin.setValue(9)
    player.annotationRangeEndSpin.setValue(5)
    _, stored = player.annotation_store.find_item_by_id(rect["id"])
    assert stored["stroke_width"] == 4 and (stored["start_frame"], stored["end_frame"]) == (0, 0)
    draw(player)
    player._pencil_commit_now()  # 목록 다시 만들기 — 현재 id를 다시 고르지 않음
    assert player.annotationListWidget.currentItem() is None and player.videoWidget.annotation_edit_target is None
    player.seek_to_frame(2)  # 프레임 한 칸 — 핸들을 다시 겨누지 않음
    assert player.videoWidget.annotation_edit_target is None
    _, stored = player.annotation_store.find_item_by_id(rect["id"])
    assert stored["stroke_width"] == 4 and (stored["start_frame"], stored["end_frame"]) == (0, 0)


def test_pen_down_releases_a_list_choice_without_saving(player, counters):
    """펜슬 도구인 채 목록에서 사각형을 고른 뒤 쓰기 시작 → 고르기가 풀리고(핸들·굵기·범위가 그 사각형을 겨누지 않음) 저장은 없음 (F3)."""
    player.annotationModeButton.setChecked(True)
    rect = player.annotation_store.add(0, RECT)
    player._update_annotation_list_ui()
    player._select_annotation_in_list(rect["id"])
    assert player.videoWidget.annotation_edit_target["id"] == rect["id"]
    saves, rebuilds = counters.saves, counters.list_rebuilds
    player.videoWidget.annotationPencilStarted.emit()
    assert counters.saves == saves and counters.list_rebuilds == rebuilds
    assert player.annotationListWidget.currentItem() is None and player.videoWidget.annotation_edit_target is None
    draw(player)
    player.annotationStrokeWidthSpin.setValue(9)
    _, stored = player.annotation_store.find_item_by_id(rect["id"])
    assert stored["stroke_width"] == 4


def test_pen_down_without_choice_keeps_the_note(player, counters):
    """고른 것이 없으면 펜을 대도 묶음은 이어짐(펜을 댈 때마다 주석이 나뉘지 않음), 목록 다시 만들기·저장 없음 (F3)."""
    draw(player)
    note = player._pencil_note_id
    saves, rebuilds = counters.saves, counters.list_rebuilds
    player.videoWidget.annotationPencilStarted.emit()
    draw(player)
    assert player._pencil_note_id == note and stroke_count(player) == 2
    assert counters.saves == saves and counters.list_rebuilds == rebuilds


# ---------------------------------------------------------------- 화면: 펜슬은 굽지 않음


def test_display_burn_skips_pencil_and_pencil_only_frame_is_not_copied(player):
    """펜슬만 있는 프레임: prepare_frame_for_display가 받은 배열 그대로(사본 없음); 도형 + 펜슬: 구운 그림 = 도형만 구운 그림."""
    draw(player)
    frame = player.frame_a
    assert player.current_frame_has_annotations()  # '주석이 있는가'는 그대로 전부
    assert player._burnable_items(0) == []
    assert player.prepare_frame_for_display(frame) is frame
    rect = player.annotation_store.add(0, RECT)
    shown = player.prepare_frame_for_display(frame)
    assert shown is not frame
    assert np.array_equal(shown, burn_annotations_on_frame(frame.copy(), [rect]))
    assert np.array_equal(player.burn_frame_annotations(frame.copy()), shown)


def test_pencil_provider_is_registered_and_cheap(player, monkeypatch):
    assert player._pencil_items_for_display() == []
    calls = []
    monkeypatch.setattr(player.annotation_store, "get_frame", lambda idx: calls.append(idx) or [])
    assert player._pencil_items_for_display() == [] and calls == []  # 펜슬이 없으면 다른 일 없이
    monkeypatch.undo()
    draw(player)
    player.annotation_store.add(0, RECT)
    assert [item["type"] for item in player._pencil_items_for_display()] == ["pencil"]
    player.update_frame()
    assert overlay_pencil_count(player) == 1


def test_list_label_counts_strokes(player):
    player.seek_to_frame(12)
    player.annotationStrokeWidthSpin.setValue(3)
    draw(player)
    draw(player)
    (note,) = pencils(player)
    assert player._annotation_list_label(note) == "[F12 펜슬 3px · 2획]"
    ui_text.set_language("en")
    assert player._annotation_list_label(note) == "[F12 Pencil 3px · 2 strokes]"
    assert player._annotation_kind("pencil") == "pencil"


# ---------------------------------------------------------------- 되돌리기


def test_undo_pops_last_stroke_and_rearms(player, counters):
    draw(player)
    draw(player)
    player._pencil_commit_timer.stop()
    assert player.pencil_undo()
    assert stroke_count(player) == 1 and player._pencil_commit_timer.isActive() and counters.saves == 0
    assert player.pencil_undo() and note_gone(player) and not player.pencil_undo()
    assert overlay_pencil_count(player) == 0


def test_undo_without_note_is_false(player):
    assert not player.pencil_undo()
    draw(player)
    player._pencil_end_note()
    assert not player.pencil_undo() and stroke_count(player) == 1


def test_undo_on_a_frame_where_the_note_is_not_shown_does_nothing(player):
    """0번 프레임에 획 둘 → 10번으로 → 되돌리기는 아무것도 하지 않음(보이지 않는 획을 지우지 않음); 0번으로 돌아오면 되돌려짐 (최종 리뷰 F4)."""
    draw(player)
    draw(player)
    player._pencil_commit_now()
    assert not player._pencil_pending
    player.seek_to_frame(11)
    assert player.get_current_frame_index() == 10
    assert player.pencil_undo() is False
    assert stroke_count(player) == 2 and not player._pencil_pending and not player._pencil_commit_timer.isActive()
    player.seek_to_frame(1)
    assert player.pencil_undo() is True and stroke_count(player) == 1


def test_undo_inside_a_multi_frame_note_range(player):
    player.annotationRangeEndSpin.setValue(5)
    draw(player)
    draw(player)
    player.seek_to_frame(4)
    assert player.get_current_frame_index() == 3
    assert player.pencil_undo() is True and stroke_count(player) == 1
    player.seek_to_frame(7)
    assert player.pencil_undo() is False and stroke_count(player) == 1


def test_undo_after_commit_edits_saved_note(player):
    """800ms 저장 뒤 되돌리기 → 저장된 묶음에서 획이 빠지고 다시 저장 (Review Focus 5)."""
    draw(player)
    draw(player)
    wait_commit(player)
    assert len(file_pencils(annotation_file(player))[0]["strokes"]) == 2
    assert player.pencil_undo()
    wait_commit(player)
    assert len(file_pencils(annotation_file(player))[0]["strokes"]) == 1


# ---------------------------------------------------------------- 묶음과 저장소의 객체 바꿈


def test_note_survives_object_replacement_by_save(player):
    """묶음이 있는 채 다른 길의 저장이 항목 객체를 바꿔도 다음 획은 같은 id에 붙음 (Review Focus 2).
    (도형을 그리는 진짜 길은 도구를 바꾸고 그 도형을 고르므로 그것만으로 묶음이 끝남 — 여기서는 저장이 객체를 바꾸는 것만 봄.)"""
    draw(player)
    player._pencil_commit_now()  # 파일에 그 묶음 — 이 창이 바꾸지 않은 항목은 다음 저장에서 디스크의 새 객체로 바뀜
    note_id = player._pencil_note_id
    before = player.annotation_store.find_item_by_id(note_id)[1]
    player.annotation_store.add(0, RECT)
    assert player.auto_save_annotations()
    assert player.annotation_store.find_item_by_id(note_id)[1] is not before  # 저장이 항목 객체를 바꿈
    draw(player)
    assert player._pencil_note_id == note_id and stroke_count(player) == 2


def test_note_deleted_by_other_window_starts_new_note(player, dialogs):
    """다른 저장소(다른 창)가 같은 파일에서 그 묶음을 지우고 저장 → 이 창이 저장해 합친 뒤의 획은 새 주석, 오류 창 없음 (Review Focus 2)."""
    draw(player)
    player._pencil_commit_now()
    note_id = player._pencil_note_id
    other = FrameAnnotationStore()
    other.set_video(player.filename_a)
    assert other.load()
    assert other.remove_by_id(note_id)
    other.save()
    assert player.auto_save_annotations()
    assert note_gone(player)
    draw(player)
    (note,) = pencils(player)
    assert note["id"] != note_id and player._pencil_note_id == note["id"]
    assert dialogs.errors() == []


# ---------------------------------------------------------------- 파일이 지금이어야 할 때: 먼저 밀린 저장


def test_pending_stroke_saved_before_open_other_video(player, tmp_path, dialogs):
    """밀린 획 → 다른 영상 A 열기: 옛 영상의 주석 파일에 획, 새 영상의 저장소엔 없음, 오류 창 없음 (Review Focus 5)."""
    old = player.filename_a
    draw(player)
    other = write_test_video(str(tmp_path / "other.mov"), frames=24)
    assert player.open_file("A", other)
    assert len(file_pencils(annotation_file(player, old))) == 1
    assert pencils(player) == [] and not player._pencil_commit_timer.isActive()
    assert player._pencil_note_id is None
    assert dialogs.errors() == []


def test_pending_stroke_saved_before_release_side_a(player):
    old = player.filename_a
    draw(player)
    player._release_side("A")
    assert len(file_pencils(annotation_file(player, old))) == 1
    assert not player._pencil_commit_timer.isActive()


def test_pending_stroke_saved_before_job_switch(new_player, dialogs, work_area, tmp_path):
    """tests/test_work_season_job.py의 season_player 흐름으로 job을 고르기 전에 연 영상의 밀린 획이 그 영상 파일에 저장됨 (Review Focus 5)."""
    player = season_player(new_player, work_area)
    video = write_test_video(os.path.join(work_area.local, "loose", "loose.mov"), frames=24)
    assert player.open_file("A", video)
    draw(player)
    assert player._pencil_commit_timer.isActive()
    player.workComboBox.setCurrentText("BB")
    player.seasonComboBox.setCurrentText("BB_Season1")
    player.jobComboBox.setCurrentText("job_01")
    assert os.path.basename(player.filename_a) == "a.mov"
    assert len(file_pencils(annotation_file(player, video))) == 1
    assert pencils(player) == []
    assert dialogs.errors() == []


def test_pending_stroke_saved_on_window_close(player):
    old = player.filename_a
    draw(player)
    player.close()
    assert len(file_pencils(annotation_file(player, old))) == 1


def test_mode_off_flushes(player, counters):
    player.annotationModeButton.setChecked(True)
    draw(player)
    player.annotationModeButton.setChecked(False)
    assert counters.saves == 1 and not player._pencil_commit_timer.isActive()
    assert len(file_pencils(annotation_file(player))) == 1 and player._pencil_note_id is None


def test_export_flushes_and_passes_a_snapshot(player, monkeypatch, counters, tmp_path):
    """player_annotations.AnnotationExportWorker를 받은 dict를 쥐는 대역으로 바꾸고 _start_annotation_export → 그 뒤 획을 더해도 워커의 dict는 그대로."""
    workers = []

    class Signal:
        def connect(self, slot):
            pass

    class FakeWorker:
        def __init__(self, video, frame_dict, output_path, ffmpeg, **kwargs):
            self.frame_dict = frame_dict
            self.progress = self.status = self.error = self.completed = Signal()
            workers.append(self)

        def start(self):
            pass

        def isRunning(self):
            return False

    monkeypatch.setattr(player_annotations, "AnnotationExportWorker", FakeWorker)
    monkeypatch.setattr(player, "require_ffmpeg", lambda: "ffmpeg")
    draw(player)
    player._start_annotation_export(str(tmp_path / "out.mp4"), total_frames=24)
    try:
        assert counters.saves == 1 and not player._pencil_commit_timer.isActive()
        (worker,) = workers
        assert len(worker.frame_dict[0][0]["strokes"]) == 1
        draw(player)
        assert stroke_count(player) == 2
        assert len(worker.frame_dict[0][0]["strokes"]) == 1
    finally:
        player._close_annotation_export_dialog()


def test_auto_save_cancels_pending_commit(player, counters):
    """밀린 획이 있는 채 도형을 그리면 저장 1번이고 타이머는 멈춤(두 번 저장하지 않음)."""
    draw(player)
    payload = dict(RECT)
    player.on_annotation_shape_finished(payload)
    assert counters.saves == 1 and not player._pencil_commit_timer.isActive()
    QTest.qWait(player_annotations.PENCIL_COMMIT_DELAY_MS + 100)
    assert counters.saves == 1
    assert len(file_pencils(annotation_file(player))) == 1


def test_video_reset_with_pending_commit_is_reported(player, monkeypatch):
    """(닿으면 안 되는 길) 타이머가 돈 채 on_video_annotations_reset → 크게 알림 (error_window.show_error를 바꿔 끼워 한 번)."""
    shown_errors = []
    monkeypatch.setattr(error_window, "show_error", lambda prefix, text: shown_errors.append((prefix, text)))
    draw(player)
    player.on_video_annotations_reset(player.filename_a)
    assert len(shown_errors) == 1 and shown_errors[0][0] == "[펜슬]"
    assert not player._pencil_commit_timer.isActive() and player._pencil_note_id is None
    player.on_video_annotations_reset(player.filename_a)  # 밀린 것이 없으면 알림 없음
    assert len(shown_errors) == 1


# ---------------------------------------------------------------- 네이티브 프레임 (플레이어가 등록한 공급자)


def test_native_player_registers_pencil_provider(player_with_fake_native):
    """네이티브 A → 층에 도형 + 펜슬(플레이어의 주석 공급자), 획을 더하면 refresh로 층에 붙음."""
    rig = player_with_fake_native
    player, layer = rig.player, rig.player.videoWidget.annotation_overlay
    player.update_frame()
    player.annotation_store.add(player.get_current_frame_index(), RECT)
    draw(player)  # 펜을 뗀 뒤의 refresh_annotation_layer — 네이티브 층은 플레이어의 주석 공급자로 도형 + 펜슬
    kinds = sorted(type(c).__name__ for c in layer.childItems())
    assert layer.isVisible() and kinds == ["QGraphicsPathItem", "QGraphicsRectItem"]
    assert_untouched(rig)


def test_rgb_a_with_native_b_shows_pencils(fake_native_player):
    """섞인 프레임(A = RGB, B = 네이티브) → 층에 펜슬만 (도형은 A에 구움) — 플레이어가 등록한 펜슬 공급자로."""
    rig = fake_native_player(ab=True, native="B", size=(32, 16), count=24)
    player, layer = rig.player, rig.player.videoWidget.annotation_overlay
    player.wipeXButton.setChecked(True)
    frame = player.get_current_frame_index()
    player.annotation_store.add(frame, RECT)
    player.annotation_store.add(frame, pencil_strokes.new_pencil_item("1,1 60000,60000", "#ff3333", 3, "p1"))
    player.update_frame()
    assert layer.isVisible() and [type(c).__name__ for c in layer.childItems()] == ["QGraphicsPathItem"]
    assert_untouched(rig)


# ---------------------------------------------------------------- 긋는 동안에는 저장하지 않음 (Ruling 19)


def test_pen_down_stops_the_idle_save(player, counters):
    draw(player)
    assert player._pencil_commit_timer.isActive()
    player.videoWidget.annotationPencilStarted.emit()  # 다음 획을 긋기 시작
    assert not player._pencil_commit_timer.isActive() and player._pencil_pending
    # '아무것도 울리지 않음'은 고정된 시간을 지나 보는 것밖에 없음 — 이 시험 하나만
    QTest.qWait(player_annotations.PENCIL_COMMIT_DELAY_MS + 200)
    assert counters.saves == 0 and counters.list_rebuilds == 0
    draw(player)
    wait_commit(player)
    assert counters.saves == 1 and stroke_count(player) == 2


def test_stroke_discarded_mid_way_keeps_earlier_strokes_pending(shown, tmp_path):
    shown.annotationModeButton.setChecked(True)
    old = shown.filename_a
    draw(shown)
    widget = shown.videoWidget
    views = [widget.mapFromScene(widget._normalized_point_to_scene(x, y)) for x, y in [(0.5, 0.5), (0.6, 0.6)]]
    send(widget, QEvent.MouseButtonPress, views[0], Qt.LeftButton, Qt.LeftButton)
    send(widget, QEvent.MouseMove, views[1], Qt.NoButton, Qt.LeftButton)
    assert widget.pencil_stroke_active
    combo = shown.annotationToolCombo
    combo.setCurrentIndex(index_of(combo, "rect"))  # 위젯이 긋던 획을 신호 없이 버림
    assert not widget.pencil_stroke_active
    # 긋다 버린 획이 있어도 앞 획의 밀린 저장 타이머는 다시 걸림 (최종 리뷰 F10 — 전에는 멈춘 채 다음 flush까지 밀려 있었음)
    assert shown._pencil_pending and shown._pencil_commit_timer.isActive()
    other = write_test_video(str(tmp_path / "other.mov"), frames=24)
    assert shown.open_file("A", other)
    (note,) = file_pencils(annotation_file(shown, old))
    assert len(note["strokes"]) == 1


def test_stroke_in_progress_is_dropped_when_the_video_changes(shown, tmp_path, dialogs):
    """19번 프레임에서 펜을 댐 → 8장짜리 영상을 엶 → 뗌: 새 영상에 F20 펜슬 주석이 생기지 않음 (최종 리뷰 F6)."""
    shown.annotationModeButton.setChecked(True)
    shown.seek_to_frame(20)
    assert shown.get_current_frame_index() == 19
    widget = shown.videoWidget
    views = [widget.mapFromScene(widget._normalized_point_to_scene(x, y)) for x, y in [(0.5, 0.5), (0.6, 0.6)]]
    send(widget, QEvent.MouseButtonPress, views[0], Qt.LeftButton, Qt.LeftButton)
    send(widget, QEvent.MouseMove, views[1], Qt.NoButton, Qt.LeftButton)
    assert widget.pencil_stroke_active
    short = write_test_video(str(tmp_path / "short.mov"), frames=8)
    assert shown.open_file("A", short)
    assert pencils(shown) == [] and not widget.pencil_stroke_active and shown._pencil_stroke_frame is None
    send(widget, QEvent.MouseButtonRelease, views[1], Qt.LeftButton, Qt.NoButton)
    assert pencils(shown) == []
    assert dialogs.errors() == []


def test_any_save_consumes_pending(player, counters):
    draw(player)
    assert player._pencil_pending
    assert player.auto_save_annotations()
    assert not player._pencil_pending and not player._pencil_commit_timer.isActive() and counters.saves == 1
    player._pencil_flush()
    assert counters.saves == 1
    assert len(file_pencils(annotation_file(player))) == 1


def test_undo_marks_pending(player, counters):
    draw(player)
    draw(player)
    player._pencil_commit_now()
    assert not player._pencil_pending and counters.saves == 1
    assert player.pencil_undo()
    assert player._pencil_pending
    player._pencil_flush()
    assert counters.saves == 2 and not player._pencil_pending
    assert len(file_pencils(annotation_file(player))[0]["strokes"]) == 1


# ---------------------------------------------------------------- 긋는 중의 우클릭(펜 옆 단추)은 메뉴를 띄우지 않음 (최종 리뷰 F7)


def test_video_context_menu_is_not_shown_while_drawing(shown, monkeypatch):
    """긋는 중에 메뉴가 뜨면 놓음을 메뉴가 가져가 획이 끝나지 않음 — 그동안은 조용히 띄우지 않음, 긋지 않을 때는 지금처럼."""
    popped = []

    class FakeMenu:
        def exec_(self, position):
            popped.append(position)

        def deleteLater(self):
            pass

    monkeypatch.setattr(shown, "build_video_context_menu", lambda: FakeMenu())  # 인스턴스 속성 — 진짜 메뉴를 띄우지 않음
    shown.annotationModeButton.setChecked(True)
    widget = shown.videoWidget
    views = [widget.mapFromScene(widget._normalized_point_to_scene(x, y)) for x, y in [(0.5, 0.5), (0.6, 0.6)]]
    send(widget, QEvent.MouseButtonPress, views[0], Qt.LeftButton, Qt.LeftButton)
    assert widget.pencil_stroke_active
    shown.show_video_context_menu(views[0])
    assert popped == [] and widget.pencil_stroke_active
    send(widget, QEvent.MouseButtonRelease, views[1], Qt.LeftButton, Qt.NoButton)
    assert len(pencils(shown)) == 1
    shown.show_video_context_menu(views[0])
    assert len(popped) == 1


def test_discarded_stroke_rearms_the_idle_save(shown):
    """획 하나 → 둘째 획을 긋다가 도구를 사각형으로 → 타이머가 돌고, 울리면 첫 획이 파일에 (F10)."""
    shown.annotationModeButton.setChecked(True)
    draw(shown)
    widget = shown.videoWidget
    views = [widget.mapFromScene(widget._normalized_point_to_scene(x, y)) for x, y in [(0.5, 0.5), (0.6, 0.6)]]
    send(widget, QEvent.MouseButtonPress, views[0], Qt.LeftButton, Qt.LeftButton)
    assert not shown._pencil_commit_timer.isActive()
    combo = shown.annotationToolCombo
    combo.setCurrentIndex(index_of(combo, "rect"))
    assert shown._pencil_commit_timer.isActive()
    wait_commit(shown)
    assert len(file_pencils(annotation_file(shown))[0]["strokes"]) == 1


def test_empty_finish_rearms_the_idle_save(player):
    """점 없는 끝(영상이 없어진 등)도 앞서 밀린 획의 타이머를 다시 걺 (F10)."""
    draw(player)
    player.videoWidget.annotationPencilStarted.emit()
    assert not player._pencil_commit_timer.isActive()
    draw(player, [])
    assert player._pencil_commit_timer.isActive()
    wait_commit(player)
    assert len(file_pencils(annotation_file(player))) == 1


# ---------------------------------------------------------------- 실패한 저장은 마지막 기회에 한 번 더 (최종 리뷰 F8)


def failing_saves(player, monkeypatch, count):
    """저장소 인스턴스의 save를 앞 count번만 OSError로 (인스턴스 속성), 그 뒤는 진짜 — 부른 수를 돌려줌."""
    calls = []
    real_save = player.annotation_store.save

    def save(*args, **kwargs):
        calls.append(1)
        if len(calls) <= count:
            raise OSError("시험: NAS가 잠깐 끊김")
        return real_save(*args, **kwargs)

    monkeypatch.setattr(player.annotation_store, "save", save)
    return calls


def test_failed_idle_save_is_retried_when_the_video_changes(player, monkeypatch, tmp_path, dialogs):
    """쉴 때의 저장이 한 번 실패 → 표지는 남고 타이머는 멈춤(쉴 때 다시 시도 없음) → 다른 영상을 열면 한 번 더 시도해 옛 파일에 획."""
    old = player.filename_a
    calls = failing_saves(player, monkeypatch, 1)
    draw(player)
    wait_commit(player)
    assert len(calls) == 1 and player._pencil_pending and not player._pencil_commit_timer.isActive()
    assert [title for _kind, title, _text in dialogs.messages] == ["주석 저장 실패"]
    other = write_test_video(str(tmp_path / "other.mov"), frames=24)
    assert player.open_file("A", other)
    assert len(calls) == 2
    assert len(file_pencils(annotation_file(player, old))) == 1
    assert not player._pencil_pending


def test_flush_lowers_the_flag_even_if_the_save_fails(player, monkeypatch, tmp_path, dialogs):
    """실패가 이어져도 마지막 기회(flush) 뒤에는 표지가 내려가 '닿으면 안 되는 길' 오류가 울리지 않음."""
    shown_errors = []
    monkeypatch.setattr(error_window, "show_error", lambda prefix, text: shown_errors.append((prefix, text)))
    calls = failing_saves(player, monkeypatch, 99)
    draw(player)
    wait_commit(player)
    assert player._pencil_pending
    player._pencil_flush()
    assert len(calls) == 2 and not player._pencil_pending
    other = write_test_video(str(tmp_path / "other.mov"), frames=24)
    assert player.open_file("A", other)
    assert shown_errors == []


# ---------------------------------------------------------------- 펜슬 메모 옮기기·크기 바꾸기 (2026-12-15 — 펜슬이 아닌 도구에서)

GRID = pencil_strokes.GRID


def l_note():
    """ㄴ자 선 하나 — 상자 (0.2, 0.2)~(0.6, 0.6), 가운데(0.4, 0.4)는 빈 곳."""
    g = lambda v: int(v * GRID)  # noqa: E731
    return pencil_strokes.new_pencil_item(f"{g(.2)},{g(.2)} {g(.2)},{g(.6)} {g(.6)},{g(.6)}", "#ff3333", 3,
                                          "note-l")


def edit_ready(player, tool="rect"):
    """펜슬 메모 하나를 지금 프레임에 두고 주석 모드 + 그 도구."""
    combo = player.annotationToolCombo
    combo.setCurrentIndex(index_of(combo, tool))
    player.annotationModeButton.setChecked(True)
    item = player.annotation_store.add(player.get_current_frame_index(), l_note())
    player._update_annotation_list_ui()
    player.videoWidget.refresh_annotation_layer()
    return item["id"]


def view_of(player, norm):
    widget = player.videoWidget
    return widget.mapFromScene(widget._normalized_point_to_scene(*norm))


def mouse_drag(player, start, path, between=None):
    """누름(start) → 움직임들(path) → 놓음(path 끝). between(움직임마다 놓기 전에 부름)."""
    widget = player.videoWidget
    send(widget, QEvent.MouseButtonPress, view_of(player, start), Qt.LeftButton, Qt.LeftButton)
    for norm in path:
        send(widget, QEvent.MouseMove, view_of(player, norm), Qt.NoButton, Qt.LeftButton)
        if between is not None:
            between()
    send(widget, QEvent.MouseButtonRelease, view_of(player, path[-1]), Qt.LeftButton, Qt.NoButton)


def note_points(player, note_id):
    _, item = player.annotation_store.find_item_by_id(note_id)
    return [pencil_strokes.parse_stroke(s) for s in item["strokes"]]


def layer_first_points(player):
    layer = player.videoWidget.annotation_overlay
    (root,) = [c for c in layer.childItems() if isinstance(c, QGraphicsPathItem)]
    path = root.path()
    return [(path.elementAt(i).x, path.elementAt(i).y) for i in range(path.elementCount())]


def test_dragging_a_pencil_line_with_rect_tool_moves_the_note(shown, counters, monkeypatch):
    note_id = edit_ready(shown)
    before = note_points(shown, note_id)
    shown.annotation_store.save()  # 디스크에 한 번 — 아래 저장 수는 끄는 동안·놓을 때만
    saves = counters.saves
    redraws = []
    monkeypatch.setattr(shown.videoWidget, "updateFrame", lambda *a: redraws.append(a))
    during = []
    mouse_drag(shown, (0.2, 0.4), [(0.22, 0.41), (0.25, 0.42), (0.3, 0.45)],
               between=lambda: during.append((counters.saves, counters.burns, counters.list_rebuilds)))
    # 끄는 동안(첫 움직임 뒤) 저장·굽기·목록 다시 만들기가 늘지 않음 (누를 때 목록에서 고르는 일은 도형과 같은 길)
    assert during == [during[0]] * len(during) and during[0][:2] == (saves, 0)
    assert counters.saves == saves + 1  # 놓을 때 한 번
    assert redraws == []  # 프레임을 다시 그리지(굽지) 않음 — 층만
    after = note_points(shown, note_id)
    shifts = {(a[0] - b[0], a[1] - b[1]) for pa, pb in zip(after, before) for a, b in zip(pa, pb)}
    assert len(shifts) == 1
    ((dx, dy),) = shifts
    assert abs(dx / GRID - 0.1) < 0.01 and abs(dy / GRID - 0.05) < 0.01
    height, width = shown.frame_a.shape[:2]
    assert layer_first_points(shown) == pytest.approx(pencil_strokes.grid_to_pixels(after[0], width, height))
    stored = file_pencils(annotation_file(shown))
    assert [pencil_strokes.parse_stroke(s) for s in stored[0]["strokes"]] == after


def test_selected_pencil_note_shows_four_handles_and_corner_drag_resizes(shown):
    note_id = edit_ready(shown)
    shown._select_annotation_in_list(note_id)
    assert len(shown.videoWidget.annotation_edit_handle_items) == 4
    corners = sorted(shown.videoWidget._edit_handle_norm_positions(shown.videoWidget.annotation_edit_target))
    assert corners == pytest.approx(sorted([(0.2, 0.2), (0.6, 0.2), (0.2, 0.6), (0.6, 0.6)]), abs=2 / GRID)
    mouse_drag(shown, (0.6, 0.6), [(0.7, 0.75), (0.8, 0.9)])
    _, item = shown.annotation_store.find_item_by_id(note_id)
    assert (item["norm_x1"], item["norm_y1"]) == pytest.approx((0.2, 0.2), abs=2 / GRID)  # 맞은편 고정
    assert (item["norm_x2"], item["norm_y2"]) == pytest.approx((0.8, 0.9), abs=0.01)
    assert item["stroke_width"] == 3 and item["color"] == "#ff3333"


def test_pencil_tool_on_a_note_draws_a_new_stroke(shown):
    note_id = edit_ready(shown, tool="pencil")
    before = note_points(shown, note_id)
    draw_with_mouse(shown, [(0.2, 0.4), (0.3, 0.45), (0.35, 0.5)])
    assert note_points(shown, note_id) == before
    assert len(pencils(shown)) == 2


def test_empty_space_inside_note_box_draws_a_new_rect(shown):
    note_id = edit_ready(shown)
    before = note_points(shown, note_id)
    mouse_drag(shown, (0.35, 0.35), [(0.4, 0.4), (0.45, 0.45)])
    assert note_points(shown, note_id) == before
    rects = [item for _s, _e, _a, item in shown.annotation_store.all_items_sorted() if item.get("type") == "rect"]
    assert len(rects) == 1
