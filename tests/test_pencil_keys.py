"""펜슬 단축키 — D(한글 자판 ㅇ)로 펜슬 주석 켜고 끄기, ⌘Z/Ctrl+Z로 지금 묶음의 마지막 획 되돌리기, Tools 메뉴의 '펜슬로 주석 (D)'.

D는 `player_menus.KEY_SHORTCUTS`의 한 줄(메뉴 항목 = `toggle_pencil_annotation`), Ctrl+Z는 창의 키 처리 두 곳(`eventFilter`·
`keyPressEvent`)이 `run_key_shortcut`보다 먼저 `handle_pencil_undo_key`로 받음(Mac의 ⌘는 Qt에서 Control). 글자 칸(프레임 번호·
범위 칸)에 포커스가 있으면 Ctrl+Z는 그 칸의 되돌리기.
"""

import pytest
from PyQt5.QtCore import Qt
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

from tests.conftest import write_test_video
from tests.test_main_menus import key_event, open_menu, press
from PyQt5.QtCore import QEvent

from tests.test_pencil_player import draw_with_mouse, send
from tests.test_work_paths_ui import make_config, new_player  # noqa: F401 (new_player: fixture)
from yesoncheck import error_window


@pytest.fixture
def player(new_player, dialogs, tmp_path):  # noqa: F811
    return new_player(make_config(str(tmp_path), {}))


@pytest.fixture
def opened(player, tmp_path, qapp):
    video = write_test_video(str(tmp_path / "clip.mov"), frames=24)
    assert player.open_file("A", video)
    qapp.processEvents()
    return player


@pytest.fixture
def shown_opened(opened, qapp):
    opened.resize(1400, 860)
    opened.show()
    QApplication.setActiveWindow(opened)
    QTest.qWait(250)  # show() 100ms 뒤의 force_focus 타이머를 먼저 보냄
    return opened


def draw(player):
    player.on_pencil_finished([(0.2, 0.2), (0.3, 0.25), (0.4, 0.3)])


def pencils(player):
    return [item for _s, _e, _a, item in player.annotation_store.all_items_sorted() if item.get("type") == "pencil"]


def stroke_count(player):
    (note,) = pencils(player)
    return len(note["strokes"])


def select_tool(player, tool):
    combo = player.annotationToolCombo
    combo.setCurrentIndex(combo.findData(tool))


def pencil_mode(player):
    return player.annotationModeButton.isChecked() and player.annotationToolCombo.currentData() == "pencil"


def ctrl_z(modifiers=Qt.ControlModifier, repeat=False):
    return key_event(Qt.Key_Z, "z", modifiers, repeat)


# ---------------------------------------------------------------- D (ㅇ)

def test_d_turns_pencil_mode_on_then_off(opened):
    press(opened, Qt.Key_D, "d")
    assert opened.annotationModeButton.isChecked() and opened.annotationToolCombo.currentData() == "pencil"
    press(opened, 0, "ㅇ")
    assert not opened.annotationModeButton.isChecked()


def test_d_switches_tool_to_pencil_when_mode_is_on_with_another_tool(opened):
    select_tool(opened, "rect")
    opened.annotationModeButton.setChecked(True)
    press(opened, Qt.Key_D, "d")
    assert pencil_mode(opened)
    assert opened.videoWidget.annotation_tool == "pencil"


def test_d_without_video_shows_the_existing_notice(player, dialogs):
    press(player, Qt.Key_D, "d")
    assert not player.annotationModeButton.isChecked()
    assert [m[:3] for m in dialogs.messages] == [("information", "주석 모드", "먼저 Video A 파일을 열어주세요.")]


def test_menu_item_is_checked_only_in_pencil_mode(opened):
    action = opened.menu_actions["menu.tools.pencil"]
    assert action.isCheckable()
    open_menu(opened, "tools")
    assert not action.isChecked()
    action.trigger()  # 메뉴 항목 = D와 같은 일
    assert pencil_mode(opened) and action.isChecked()
    select_tool(opened, "rect")  # 모드는 켜져 있어도 펜슬이 아니면 체크 없음
    open_menu(opened, "tools")
    assert opened.annotationModeButton.isChecked() and not action.isChecked()
    select_tool(opened, "pencil")
    open_menu(opened, "tools")
    assert action.isChecked()
    opened.annotationModeButton.setChecked(False)  # 펜슬이어도 모드가 꺼지면 체크 없음
    open_menu(opened, "tools")
    assert not action.isChecked()


def test_d_from_a_focused_list_goes_through_the_filter(opened):
    assert opened.eventFilter(opened.sidebar, key_event(Qt.Key_D, "d")) is True and opened.annotationModeButton.isChecked()


def test_held_d_does_not_repeat(opened):
    press(opened, Qt.Key_D, "d")
    opened.keyPressEvent(key_event(Qt.Key_D, "d", repeat=True))
    assert pencil_mode(opened)


# ---------------------------------------------------------------- Ctrl+Z (Mac ⌘Z)

def test_ctrl_z_undoes_last_stroke_in_pencil_mode_once(shown_opened):
    """진짜 키 입력(창 포커스) 한 번 = 획 하나 (필터와 keyPressEvent가 두 번 처리하지 않음)."""
    shown_opened.toggle_pencil_annotation()
    draw(shown_opened)
    draw(shown_opened)
    draw(shown_opened)
    QTest.keyClick(shown_opened, Qt.Key_Z, Qt.ControlModifier)
    assert stroke_count(shown_opened) == 2


def test_ctrl_z_from_a_focused_list_undoes_once(opened):
    opened.toggle_pencil_annotation()
    draw(opened)
    draw(opened)
    assert opened.eventFilter(opened.sidebar, ctrl_z()) is True
    assert stroke_count(opened) == 1


def test_ctrl_z_with_nothing_to_undo_is_still_taken(opened):
    opened.toggle_pencil_annotation()
    assert opened.handle_pencil_undo_key(ctrl_z()) is True
    assert pencils(opened) == []


def test_held_ctrl_z_undoes_one_after_another(opened):
    opened.toggle_pencil_annotation()
    for _ in range(3):
        draw(opened)
    opened.keyPressEvent(ctrl_z())
    opened.keyPressEvent(ctrl_z(repeat=True))
    assert stroke_count(opened) == 1


@pytest.mark.parametrize("state", ["mode_off", "rect_tool"])
def test_ctrl_z_does_nothing_outside_pencil_mode(opened, state):
    opened.toggle_pencil_annotation()
    draw(opened)
    draw(opened)
    if state == "mode_off":
        opened.annotationModeButton.setChecked(False)
    else:
        select_tool(opened, "rect")
    before = [dict(item) for item in pencils(opened)]
    assert opened.handle_pencil_undo_key(ctrl_z()) is False
    opened.keyPressEvent(ctrl_z())
    opened.eventFilter(opened.sidebar, ctrl_z())
    assert [dict(item) for item in pencils(opened)] == before


@pytest.mark.parametrize("modifiers", [Qt.ControlModifier | Qt.ShiftModifier, Qt.AltModifier, Qt.MetaModifier,
                                       Qt.NoModifier, Qt.ControlModifier | Qt.AltModifier])
def test_ctrl_shift_z_and_alt_z_are_not_undo(opened, modifiers):
    opened.toggle_pencil_annotation()
    draw(opened)
    draw(opened)
    assert opened.handle_pencil_undo_key(ctrl_z(modifiers)) is False
    opened.keyPressEvent(ctrl_z(modifiers))
    opened.eventFilter(opened.sidebar, ctrl_z(modifiers))
    assert stroke_count(opened) == 2


def test_keypad_modifier_is_ignored(opened):
    opened.toggle_pencil_annotation()
    draw(opened)
    draw(opened)
    assert opened.handle_pencil_undo_key(ctrl_z(Qt.ControlModifier | Qt.KeypadModifier)) is True
    assert stroke_count(opened) == 1


def test_ctrl_other_key_is_not_undo(opened):
    opened.toggle_pencil_annotation()
    draw(opened)
    assert opened.handle_pencil_undo_key(key_event(Qt.Key_Y, "y", Qt.ControlModifier)) is False
    assert stroke_count(opened) == 1


def test_failing_undo_is_reported_and_taken(opened, monkeypatch):
    reports = []
    monkeypatch.setattr(error_window, "report_from_handler", lambda prefix, context: reports.append((prefix, context)))
    opened.toggle_pencil_annotation()

    def failing():
        raise RuntimeError("probe")

    monkeypatch.setattr(opened, "pencil_undo", failing)
    assert opened.handle_pencil_undo_key(ctrl_z()) is True
    assert [prefix for prefix, _context in reports] == ["[펜슬]"]


def test_text_fields_keep_their_own_undo(shown_opened, qapp):
    """범위 칸·프레임 번호 칸에 포커스 → Ctrl+Z는 그 칸의 되돌리기, 획은 그대로."""
    shown_opened.toggle_pencil_annotation()
    shown_opened.show_tool_panel("annotation")
    qapp.processEvents()
    draw(shown_opened)
    draw(shown_opened)
    spin_edit = shown_opened.annotationRangeStartSpin.lineEdit()
    for field in (shown_opened.transportBar.frameField, spin_edit):
        field.setFocus()
        qapp.processEvents()
        assert field.hasFocus(), field
        field.selectAll()
        QTest.keyClicks(field, "7")
        typed = field.text()
        QTest.keyClick(field, Qt.Key_Z, Qt.ControlModifier)
        assert field.text() != typed  # 그 칸의 되돌리기가 돌았음
    assert stroke_count(shown_opened) == 2
    assert pencil_mode(shown_opened)


def test_typing_d_in_an_input_field_is_not_the_shortcut(shown_opened, qapp):
    field = shown_opened.transportBar.frameField
    field.setFocus()
    qapp.processEvents()
    assert field.hasFocus()
    QTest.keyClicks(field, "d")
    assert not shown_opened.annotationModeButton.isChecked()


# ---------------------------------------------------------------- 긋기가 키보드 포커스를 창으로 돌림 (최종 리뷰 F2)

def _focus_target(player, name):
    if name == "range_end":
        return player.annotationRangeEndSpin.lineEdit()
    return {"stroke_width": player.annotationStrokeWidthSpin, "color": player.annotationColorCombo}[name]


@pytest.mark.parametrize("name", ["stroke_width", "color", "range_end", "range_end_with_choice"])
def test_drawing_returns_focus_from_the_panel_so_keys_work(shown_opened, qapp, monkeypatch, name):
    """패널의 칸·콤보에 포커스가 있는 채 진짜 마우스로 획 둘 → 포커스가 창으로 → 진짜 키(포커스 위젯으로 감) Ctrl+Z는 획 하나를 되돌리고 D는 모드를 끔.
    펜을 대는 순간 저장 없음 — 포커스를 잃은 범위 칸의 editingFinished도 (고른 주석을 먼저 풀어) 저장하지 않음."""
    player = shown_opened
    player.toggle_pencil_annotation()
    player.show_tool_panel("annotation")
    qapp.processEvents()
    if name == "range_end_with_choice":
        rect = player.annotation_store.add(0, {"type": "rect", "norm_x1": .3, "norm_y1": .3, "norm_x2": .6, "norm_y2": .6,
                                                "color": "#ff3333", "stroke_width": 4})
        player._update_annotation_list_ui()
        player._select_annotation_in_list(rect["id"])
        assert player._get_selected_annotation()["id"] == rect["id"]
    field = _focus_target(player, "range_end" if name.startswith("range_end") else name)
    field.setFocus()
    qapp.processEvents()
    assert field.hasFocus()
    saves = []
    real_save = player.annotation_store.save
    monkeypatch.setattr(player.annotation_store, "save", lambda *a, **k: saves.append(1) or real_save(*a, **k))
    draw_with_mouse(player, [(0.2, 0.2), (0.3, 0.3)])
    assert saves == []
    draw_with_mouse(player, [(0.5, 0.5), (0.6, 0.6)])
    assert saves == []
    assert QApplication.focusWidget() is player
    QTest.keyClick(QApplication.focusWidget(), Qt.Key_Z, Qt.ControlModifier)
    assert stroke_count(player) == 1
    QTest.keyClick(QApplication.focusWidget(), "d")
    assert not player.annotationModeButton.isChecked()


def test_drawing_does_not_take_focus_from_a_sidebar_list(shown_opened, qapp):
    """사이드바 목록은 창의 이벤트 필터가 키를 받으므로 그대로 둠(↑↓로 영상 넘기기가 이어지게)."""
    player = shown_opened
    player.toggle_pencil_annotation()
    player.sidebar.setFocus()
    qapp.processEvents()
    assert player.sidebar.hasFocus()
    draw_with_mouse(player, [(0.2, 0.2), (0.3, 0.3)])
    assert player.sidebar.hasFocus()


def test_drawing_does_not_touch_focus_of_another_window(shown_opened, qapp):
    """다른 최상위 창이 활성이면 건드리지 않음."""
    from PyQt5.QtWidgets import QLineEdit
    player = shown_opened
    player.toggle_pencil_annotation()
    other = QLineEdit()
    other.show()
    QApplication.setActiveWindow(other)
    other.setFocus()
    qapp.processEvents()
    try:
        assert QApplication.focusWidget() is other
        draw_with_mouse(player, [(0.2, 0.2), (0.3, 0.3)])
        assert QApplication.focusWidget() is other
    finally:
        other.close()


# ---------------------------------------------------------------- Esc — 메인 창에서 주석 모드 끄기

def esc(modifiers=Qt.NoModifier, repeat=False):
    return key_event(Qt.Key_Escape, "", modifiers, repeat)


def badge_visible(player):
    return player.videoWidget.annotation_mode_label.isVisibleTo(player.videoWidget)


def norm_views(player, points):
    widget = player.videoWidget
    return [widget.mapFromScene(widget._normalized_point_to_scene(x, y)) for x, y in points]


@pytest.mark.parametrize("path", ["window", "list_filter"])
def test_escape_turns_annotation_mode_off(opened, path):
    opened.toggle_pencil_annotation()
    assert opened.annotationModeButton.isChecked() and badge_visible(opened)
    if path == "window":
        opened.keyPressEvent(esc())
    else:
        assert opened.eventFilter(opened.sidebar, esc()) is True
    assert not opened.annotationModeButton.isChecked()
    assert not badge_visible(opened)


def test_escape_without_annotation_mode_is_not_taken(opened):
    assert opened.handle_annotation_escape_key(esc()) is False
    assert not opened.annotationModeButton.isChecked()


def test_escape_while_a_pencil_stroke_is_in_progress_drops_only_the_stroke(opened):
    opened.toggle_pencil_annotation()
    draw_with_mouse(opened, [(0.2, 0.2), (0.3, 0.3)])
    assert stroke_count(opened) == 1
    widget = opened.videoWidget
    views = norm_views(opened, [(0.5, 0.5), (0.6, 0.6), (0.7, 0.6)])
    send(widget, QEvent.MouseButtonPress, views[0], Qt.LeftButton, Qt.LeftButton)
    send(widget, QEvent.MouseMove, views[1], Qt.NoButton, Qt.LeftButton)
    assert widget.pencil_stroke_active
    assert opened.handle_annotation_escape_key(esc()) is True
    assert not widget.pencil_stroke_active
    assert opened.annotationModeButton.isChecked()
    send(widget, QEvent.MouseButtonRelease, views[2], Qt.LeftButton, Qt.NoButton)
    assert stroke_count(opened) == 1


def test_escape_during_a_shape_drag_does_nothing(opened):
    opened.toggle_pencil_annotation()
    select_tool(opened, "rect")
    widget = opened.videoWidget
    views = norm_views(opened, [(0.2, 0.2), (0.5, 0.5)])
    send(widget, QEvent.MouseButtonPress, views[0], Qt.LeftButton, Qt.LeftButton)
    send(widget, QEvent.MouseMove, views[1], Qt.NoButton, Qt.LeftButton)
    assert opened.handle_annotation_escape_key(esc()) is True
    assert opened.annotationModeButton.isChecked()
    send(widget, QEvent.MouseButtonRelease, views[1], Qt.LeftButton, Qt.NoButton)
    rects = [item for _s, _e, _a, item in opened.annotation_store.all_items_sorted() if item.get("type") == "rect"]
    assert len(rects) == 1


def test_escape_saves_pending_pencil_strokes_like_the_mode_button(opened):
    opened.toggle_pencil_annotation()
    draw_with_mouse(opened, [(0.2, 0.2), (0.3, 0.3)])
    assert opened._pencil_pending
    opened.keyPressEvent(esc())
    assert not opened._pencil_pending and not opened.annotationModeButton.isChecked()


def test_escape_with_modifiers_or_autorepeat_is_ignored(opened):
    opened.toggle_pencil_annotation()
    for modifiers in (Qt.ControlModifier, Qt.AltModifier, Qt.MetaModifier):
        assert opened.handle_annotation_escape_key(esc(modifiers)) is False
    assert opened.handle_annotation_escape_key(esc(repeat=True)) is True  # 삼킴
    assert opened.annotationModeButton.isChecked()


def test_escape_in_input_fields_does_not_leave_annotation_mode(shown_opened, qapp):
    player = shown_opened
    player.toggle_pencil_annotation()
    player.show_tool_panel("annotation")
    qapp.processEvents()
    for field in (player.transportBar.frameField, player.annotationStrokeWidthSpin):
        field.setFocus()
        qapp.processEvents()
        assert field.hasFocus(), field
        QTest.keyClick(field, Qt.Key_Escape)
        qapp.processEvents()
        assert player.annotationModeButton.isChecked(), field


def test_screenshot_frame_escape_does_not_touch_annotation_mode(shown_opened, qapp):
    """회귀 방지(처음부터 통과할 수 있음): 틀이 떠 있는 동안의 Esc는 틀이 받음."""
    player = shown_opened
    player.toggle_pencil_annotation()
    press(player, Qt.Key_S, "s")
    assert player._screenshot_frame is not None
    player._screenshot_frame.close()
    assert player.annotationModeButton.isChecked()
    player._screenshot_close(immediate=True)


def test_escape_dropping_a_stroke_restarts_the_pending_save_timer(opened):
    """긋던 획을 Esc로 버려도 앞 획의 밀린 저장은 쉴 때 돎 — 펜을 대며 멈춘 타이머를 다시 걺(획이 버려질 때의 기존 규칙과 같게)."""
    opened.toggle_pencil_annotation()
    draw_with_mouse(opened, [(0.2, 0.2), (0.3, 0.3)])
    assert opened._pencil_pending
    widget = opened.videoWidget
    views = norm_views(opened, [(0.5, 0.5), (0.6, 0.6)])
    send(widget, QEvent.MouseButtonPress, views[0], Qt.LeftButton, Qt.LeftButton)
    send(widget, QEvent.MouseMove, views[1], Qt.NoButton, Qt.LeftButton)
    assert not opened._pencil_commit_timer.isActive()        # 펜을 대면 멈춤
    assert opened.handle_annotation_escape_key(esc()) is True
    assert opened._pencil_pending and opened._pencil_commit_timer.isActive()
