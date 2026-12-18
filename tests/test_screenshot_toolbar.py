"""스크린샷 틀의 도구 줄(MarkToolbar) — 도구·색·굵기·되돌리기·복사·취소 단추와 안내 글.

도구 줄은 틀이 있는 화면의 틀 창의 자식 위젯. 단추는 포커스를 가져가지 않고(키는 늘 틀 창으로), 도구 줄 위의 누름은 틀로 새지 않음.
화면은 offscreen — 마우스는 QTest·QApplication.sendEvent로 위젯에 직접.
"""

import pytest
from PyQt5 import sip
from PyQt5.QtCore import QEvent, QPoint, QRect, Qt
from PyQt5.QtGui import QColor, QFont, QFontMetricsF, QImage, QRegion
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QLabel, QToolButton, QWidget

from tests.shot_slot_errors import slot_errors  # noqa: F401 (autouse 픽스처 — Qt 슬롯에서 빠져나간 예외를 실패로)
from tests.test_screenshot_frame import (A, B, FRAME, PENCIL, alpha, frame_for, key, mod_key, mouse, wait_until)  # noqa: F401
from yesoncheck import screenshot_frame
from yesoncheck import screenshot_marks as sm
from yesoncheck import screenshot_markup
from yesoncheck import screenshot_toolbar as markup
from yesoncheck import ui_text

TOOL_TIPS = {"move": "shot.tool.move", "pencil": "shot.tool.pencil", "rect": "shot.tool.rect",
             "ellipse": "shot.tool.ellipse", "line": "shot.tool.line", "arrow": "shot.tool.arrow",
             "eraser": "shot.tool.eraser"}
COLOR_TIPS = ("annot.color.red", "annot.color.yellow", "annot.color.green", "annot.color.sky", "annot.color.white")
WIDE_TEXT = "200×100"         # 넓은 글꼴 갈래를 맞추는 글 (FRAME의 크기 글)
WIDE_TEXT_WIDTH = 140         # px — 넓은 글꼴 갈래에서 WIDE_TEXT가 재는 폭(크기 글 라벨로 약 156px — 라벨의 좌우 여백 포함): 글꼴 없는 Windows CI
                              # (offscreen)의 라벨 144px보다 조금 넓게, 이 Mac 글꼴은 글 69px·라벨 85px. 어느 플랫폼에서나 이 폭으로 맞춤
                              # (CI run 50003942061 — 이 Mac 글꼴의 폭에 기댄 두 시험이 Windows만 실패; 글자 사이 10px를 늘 더하던 첫 판은
                              # Windows의 넓은 글꼴 위에 겹쳐 라벨 약 214px — 재검토)


@pytest.fixture(params=[False, True], ids=["this-font", "wide-font"])
def fonts(request, qapp):
    """도구 줄 너비 규칙 시험을 이 플랫폼 글꼴과 넓은 글꼴 둘 다로 — 시험이 한 플랫폼 글꼴의 폭에 기대지 않게. 넓은 글꼴은 앱 글꼴의 글자
    사이를 모자란 만큼 벌려 WIDE_TEXT가 WIDE_TEXT_WIDTH가 되게(플랫폼마다 같은 폭 — 그 글꼴이 이미 그만큼 넓으면 그대로). 맞추지 못하면
    시험 전에 실패. 도구 줄을 만들기 전에 정함 (시험의 인자 차례에서 frame_for·bar보다 앞)."""
    if not request.param:
        yield
        return
    original = QApplication.font()
    base = QFontMetricsF(original).horizontalAdvance(WIDE_TEXT)
    font = QFont(original)
    if base < WIDE_TEXT_WIDTH:
        font.setLetterSpacing(QFont.AbsoluteSpacing, (WIDE_TEXT_WIDTH - base) / len(WIDE_TEXT))
    reached = QFontMetricsF(font).horizontalAdvance(WIDE_TEXT)
    assert abs(reached - max(base, WIDE_TEXT_WIDTH)) < 1, (base, reached)
    QApplication.setFont(font)
    yield
    QApplication.setFont(original)


def bars(f):
    """모든 틀 창에 붙은 도구 줄 (하나여야 함)."""
    return [b for o in f.overlays for b in o.findChildren(markup.MarkToolbar)]


def bar_of(f):
    found = bars(f)
    assert len(found) == 1, found
    return found[0]


def button(f, name):
    b = bar_of(f).findChild(QToolButton, name)
    assert b is not None, name
    return b


def local_frame(f):
    gx, gy = f.spec.geometry[:2]
    x, y, w, h = f.rect
    return (x - gx, y - gy, w, h)


def expected_place(f, bar):
    g = f.spec.geometry
    return sm.toolbar_place(local_frame(f), (bar.width(), bar.height()), (g[2], g[3]), screenshot_frame.HINT_GAP)


def shown(frame_for, specs, start, **kwargs):
    f = frame_for(specs, start, **kwargs)
    f.show()
    return f


def overlay_has_focus(f):
    index = f.screens.index(f.spec)
    return wait_until(lambda: QApplication.focusWidget() is f.overlays[index])


def gap_point(bar):
    """도구 줄의 빈 곳(단추·라벨이 없는 자리) — 단추 사이의 틈."""
    for x in range(bar.width()):
        for y in (bar.height() // 2, 1):
            w = bar.childAt(x, y)
            if w is None:
                return (x, y)
    raise AssertionError("도구 줄에 빈 곳이 없음")


def test_toolbar_is_a_child_of_the_frame_screen_overlay_below_the_frame(frame_for):
    f = shown(frame_for, [A, B], (A, FRAME))
    bar = bar_of(f)
    assert bar.parent() is f.overlays[0] and not bar.isWindow() and bar.isVisible()
    assert (bar.x(), bar.y()) == expected_place(f, bar)
    assert bar.y() > FRAME[1] + FRAME[3]                     # 자리가 있으니 틀 아래
    assert bar.focusPolicy() == Qt.NoFocus


def test_toolbar_follows_the_frame_when_it_moves_and_to_another_screen(frame_for):
    f = shown(frame_for, [A, B], (A, FRAME))
    bar = bar_of(f)
    overlay = f.overlays[0]
    mouse(overlay, QEvent.MouseButtonPress, (150, 150))
    mouse(overlay, QEvent.MouseMove, (250, 200), Qt.NoButton, Qt.LeftButton)
    mouse(overlay, QEvent.MouseButtonRelease, (250, 200))
    assert f.rect == (200, 150, 200, 100)
    assert (bar.x(), bar.y()) == expected_place(f, bar)
    # 다른 화면으로 → 그 화면의 창으로 옮겨 감
    other = f.overlays[1]
    mouse(overlay, QEvent.MouseButtonPress, (250, 200))
    mouse(overlay, QEvent.MouseMove, (1050, 200), Qt.NoButton, Qt.LeftButton)     # 전역 (1050, 200) — 가운데가 B에 듦
    mouse(overlay, QEvent.MouseButtonRelease, (1050, 200))
    assert f.spec == B and f.rect == (1000, 150, 200, 100)
    bar = bar_of(f)
    assert bar.parent() is other and bar.isVisible()
    assert (bar.x(), bar.y()) == expected_place(f, bar)
    # 아래에 자리가 없으면 위로
    key(other, Qt.Key_R, "r")                                  # R — A의 기본 자리로 돌아옴
    assert bar_of(f).parent() is f.overlays[0]


def test_toolbar_goes_above_when_there_is_no_room_below(frame_for):
    f = shown(frame_for, [A], (A, (100, 500, 200, 90)))
    bar = bar_of(f)
    assert (bar.x(), bar.y()) == expected_place(f, bar)
    assert bar.y() + bar.height() <= 500


def test_tool_buttons_choose_tools_and_show_the_current_one(frame_for):
    f = shown(frame_for, [A], (A, FRAME))
    QTest.mouseClick(button(f, "shotTool_pencil"), Qt.LeftButton)
    assert f.style.tool == "pencil"
    checked = [t for t in sm.TOOLS if button(f, f"shotTool_{t}").isChecked()]
    assert checked == ["pencil"]
    key(f.overlays[0], Qt.Key_3, "3")
    assert f.style.tool == "rect"
    assert [t for t in sm.TOOLS if button(f, f"shotTool_{t}").isChecked()] == ["rect"]
    key(f.overlays[0], Qt.Key_D, "d")
    assert button(f, "shotTool_pencil").isChecked() and not button(f, "shotTool_rect").isChecked()


def test_colour_and_width_buttons_change_the_style(frame_for):
    f = shown(frame_for, [A], (A, FRAME))
    assert button(f, "shotColor_0").isChecked() and button(f, "shotWidth_4").isChecked()
    QTest.mouseClick(button(f, "shotColor_3"), Qt.LeftButton)
    QTest.mouseClick(button(f, "shotWidth_8"), Qt.LeftButton)
    assert f.style == sm.Style("move", sm.COLORS[3], 8)
    assert [i for i in range(5) if button(f, f"shotColor_{i}").isChecked()] == [3]
    assert [w for w in sm.WIDTHS if button(f, f"shotWidth_{w}").isChecked()] == [8]
    f.set_color(sm.COLORS[4])                                  # 키·코드로 바뀌어도 따라감
    f.set_width(2)
    assert button(f, "shotColor_4").isChecked() and button(f, "shotWidth_2").isChecked()


def test_set_style_on_the_toolbar_emits_nothing(qapp):
    parent = QWidget()
    try:
        bar = markup.MarkToolbar(parent)
        got = []
        bar.toolChosen.connect(got.append)
        bar.colorChosen.connect(got.append)
        bar.widthChosen.connect(got.append)
        bar.set_style(sm.Style("arrow", sm.COLORS[2], 2))
        assert got == []
        assert bar.findChild(QToolButton, "shotTool_arrow").isChecked()
        assert bar.findChild(QToolButton, "shotColor_2").isChecked()
        assert bar.findChild(QToolButton, "shotWidth_2").isChecked()
    finally:
        sip.delete(parent)


def test_undo_button_is_disabled_without_marks_and_undoes(frame_for):
    f = shown(frame_for, [A], (A, FRAME), style=PENCIL)
    undo = button(f, "shotUndo")
    assert not undo.isEnabled()
    overlay = f.overlays[0]
    mouse(overlay, QEvent.MouseButtonPress, (150, 150))
    mouse(overlay, QEvent.MouseMove, (200, 170), Qt.NoButton, Qt.LeftButton)
    mouse(overlay, QEvent.MouseButtonRelease, (200, 170))
    assert len(f.marks) == 1 and undo.isEnabled()
    QTest.mouseClick(undo, Qt.LeftButton)
    assert f.marks == () and not undo.isEnabled()


def test_copy_and_cancel_buttons(frame_for):
    f = shown(frame_for, [A], (A, FRAME))
    QTest.mouseClick(button(f, "shotCopy"), Qt.LeftButton)
    assert frame_for.copied == [(A, FRAME)] and frame_for.cancelled == []
    g = shown(frame_for, [A], (A, FRAME))
    QTest.mouseClick(button(g, "shotCancel"), Qt.LeftButton)
    assert frame_for.cancelled == ["button"] and len(frame_for.copied) == 1


def test_buttons_do_not_take_focus_and_keys_still_reach_the_frame(frame_for):
    f = shown(frame_for, [A], (A, FRAME))
    assert overlay_has_focus(f)
    bar = bar_of(f)
    for b in bar.findChildren(QToolButton):
        assert b.focusPolicy() == Qt.NoFocus, b.objectName()
    QTest.mouseClick(button(f, "shotTool_rect"), Qt.LeftButton)
    QTest.mouseClick(button(f, "shotColor_1"), Qt.LeftButton)
    QTest.mouseClick(button(f, "shotWidth_2"), Qt.LeftButton)
    assert QApplication.focusWidget() is f.overlays[0]
    focus = QApplication.focusWidget()
    key(focus, Qt.Key_1, "1")                                    # 숫자 키도 틀로
    assert f.style.tool == "move"
    key(focus, Qt.Key_Escape, "")
    assert frame_for.cancelled == ["esc"]


def test_ctrl_z_and_enter_reach_the_frame_after_clicking_the_toolbar(frame_for):
    f = shown(frame_for, [A], (A, FRAME), style=PENCIL)
    assert overlay_has_focus(f)
    overlay = f.overlays[0]
    mouse(overlay, QEvent.MouseButtonPress, (150, 150))
    mouse(overlay, QEvent.MouseMove, (200, 170), Qt.NoButton, Qt.LeftButton)
    mouse(overlay, QEvent.MouseButtonRelease, (200, 170))
    QTest.mouseClick(button(f, "shotWidth_8"), Qt.LeftButton)
    focus = QApplication.focusWidget()
    assert focus is overlay
    mod_key(focus, Qt.Key_Z, "z", Qt.ControlModifier)
    assert f.marks == ()
    key(focus, Qt.Key_Return, "\r")
    assert frame_for.copied == [(A, FRAME)]


def test_clicks_on_the_toolbar_do_not_draw_or_drag_or_cancel(frame_for):
    f = shown(frame_for, [A], (A, FRAME), style=PENCIL)
    bar = bar_of(f)
    gap = gap_point(bar)
    far = (gap[0] + 60, gap[1] + 40)
    mouse(bar, QEvent.MouseButtonPress, gap)
    mouse(bar, QEvent.MouseMove, far, Qt.NoButton, Qt.LeftButton)
    mouse(bar, QEvent.MouseButtonRelease, far)
    mouse(bar, QEvent.MouseButtonDblClick, gap)
    mouse(bar, QEvent.MouseButtonRelease, gap)
    mouse(bar, QEvent.MouseButtonPress, gap, Qt.RightButton)
    mouse(bar, QEvent.MouseButtonRelease, gap, Qt.RightButton)
    label = bar.findChild(QLabel, "shotHint")                 # 안내 글 위도 같음
    mouse(label, QEvent.MouseButtonPress, (2, 2))
    mouse(label, QEvent.MouseMove, (80, 40), Qt.NoButton, Qt.LeftButton)
    mouse(label, QEvent.MouseButtonRelease, (80, 40))
    mouse(label, QEvent.MouseButtonPress, (2, 2), Qt.RightButton)
    mouse(label, QEvent.MouseButtonRelease, (2, 2), Qt.RightButton)
    # 단추를 오른쪽으로 누르고 놓아도 틀로 가지 않음
    undo = button(f, "shotCopy")
    mouse(undo, QEvent.MouseButtonPress, (3, 3), Qt.RightButton)
    mouse(undo, QEvent.MouseButtonRelease, (3, 3), Qt.RightButton)
    assert f.marks == () and f.rect == FRAME
    assert frame_for.cancelled == [] and frame_for.copied == []


def test_toolbar_inside_the_frame_does_not_copy_on_double_click(frame_for):
    """화면 가득한 틀이면 도구 줄이 틀 안 — 옮기기 도구의 틀 안 더블클릭(복사)도 도구 줄 위에서는 안 일어남."""
    f = shown(frame_for, [A], (A, (0, 0, 800, 600)))
    bar = bar_of(f)
    assert bar.y() + bar.height() <= 600 and bar.y() > 0
    gap = gap_point(bar)
    mouse(bar, QEvent.MouseButtonPress, gap)
    mouse(bar, QEvent.MouseButtonRelease, gap)
    mouse(bar, QEvent.MouseButtonDblClick, gap)
    mouse(bar, QEvent.MouseButtonRelease, gap)
    assert frame_for.copied == [] and f.rect == (0, 0, 800, 600)


def test_hint_text_lives_in_the_toolbar_and_no_hint_box_is_painted(fonts, frame_for):
    f = shown(frame_for, [A], (A, FRAME))
    bar = bar_of(f)
    label = bar.findChild(QLabel, "shotHint")
    assert label.text() == f.hint_text() == "200×100"          # 그림 크기만 — 키 안내 글은 없음
    assert "Enter" not in label.text() and "Esc" not in label.text()
    last = bar_rows(bar)[-1]                                    # 도구 줄의 끝 = 마지막 줄의 끝 (크기 글은 마지막 묶음 — 설계 §7.10;
    assert label in last and all(w.geometry().right() < label.x() for w in last if w is not label)  # 그 줄에 혼자면 그 줄 왼쪽)
    # 틀 창 자신이 그린 것만(자식 위젯 빼고) — 옛 안내 상자 자리(틀 아래 왼쪽)는 투명뿐
    overlay = f.overlays[0]
    image = QImage(overlay.size(), QImage.Format_ARGB32_Premultiplied)
    image.fill(Qt.transparent)
    overlay.render(image, QPoint(), QRegion(), QWidget.RenderFlags(QWidget.DrawWindowBackground))
    old_box = [alpha(image, x, y) for x in range(100, 300) for y in range(207, 226)]
    assert set(old_box) == {0}
    # 틀 크기가 바뀌면 라벨 글도 따라감
    mouse(overlay, QEvent.MouseButtonPress, (300, 200))          # 오른쪽 아래 손잡이
    mouse(overlay, QEvent.MouseMove, (340, 240), Qt.NoButton, Qt.LeftButton)
    mouse(overlay, QEvent.MouseButtonRelease, (340, 240))
    assert f.rect == (100, 100, 240, 140)
    assert label.text() == f.hint_text() and label.text().startswith("240×140")


def test_toolbar_is_gone_after_hide_overlays(frame_for):
    f = shown(frame_for, [A, B], (A, FRAME))
    bar = bar_of(f)
    assert bar.isVisible()
    f.hide_overlays()
    assert not bar.isVisible() and not any(o.isVisible() for o in f.overlays)
    f.close(immediate=True)
    assert sip.isdeleted(bar)


def test_tooltips_come_from_the_text_table_in_both_languages(frame_for):
    for language in ("ko", "en"):
        ui_text.set_language(language)
        f = shown(frame_for, [A], (A, FRAME))
        for tool, key_name in TOOL_TIPS.items():
            assert button(f, f"shotTool_{tool}").toolTip() == ui_text.text(key_name)
        for i, key_name in enumerate(COLOR_TIPS):
            assert button(f, f"shotColor_{i}").toolTip() == ui_text.text(key_name)
        for w in sm.WIDTHS:
            assert button(f, f"shotWidth_{w}").toolTip() == ui_text.text("shot.width", width=w)
        assert button(f, "shotUndo").toolTip() == ui_text.text("shot.undo")
        assert button(f, "shotCopy").toolTip() == ui_text.text("shot.copy")
        assert button(f, "shotCancel").toolTip() == ui_text.text("shot.cancel")
        assert button(f, "shotReset").toolTip() == ui_text.text("shot.reset")
        if language == "en":
            assert button(f, "shotTool_pencil").toolTip() == "Pencil (2, D)"
            assert button(f, "shotReset").toolTip() == "Fit to the video (R)"
            assert button(f, "shotUndo").toolTip() == "Undo (Ctrl+Z · ⌘Z on Mac)"     # 오른쪽 클릭은 이제 문구 메뉴 (Task 14)
        else:
            assert button(f, "shotTool_pencil").toolTip() == "펜슬 (2, D)"
            assert button(f, "shotReset").toolTip() == "영상에 맞춤 (R)"
            assert button(f, "shotUndo").toolTip() == "되돌리기 (Ctrl+Z · Mac ⌘Z)"
        f.close(immediate=True)


def test_toolbar_slot_error_is_reported_and_cancels(frame_for):
    frame_for.expect_errors = True
    f = shown(frame_for, [A], (A, FRAME))

    def broken(_tool):
        raise RuntimeError("도구 고르기 실패")

    f.set_tool = broken
    QTest.mouseClick(button(f, "shotTool_rect"), Qt.LeftButton)
    assert len(frame_for.errors.reports) == 1
    assert frame_for.cancelled == ["error"]


def test_toolbar_icons_are_light_fixed_colour(frame_for):
    f = shown(frame_for, [A], (A, FRAME))
    image = button(f, "shotTool_rect").icon().pixmap(18, 18).toImage()
    solid = {QColor.fromRgba(image.pixel(x, y)).name() for x in range(image.width()) for y in range(image.height())
             if QColor.fromRgba(image.pixel(x, y)).alpha() == 255}
    assert solid == {markup.BAR_ICON_COLOR}


def test_reset_button_goes_back_like_r(frame_for):
    """shotReset = R 키: 처음 영역(DEFAULT_RECT)으로, 조정 표시는 지워짐, 끝난 표시는 그대로, 그리던 획은 버림."""
    from tests.test_screenshot_frame import DEFAULT_RECT
    f = shown(frame_for, [A], (A, FRAME), style=PENCIL)
    overlay = f.overlays[0]
    mouse(overlay, QEvent.MouseButtonPress, (150, 150))
    mouse(overlay, QEvent.MouseMove, (200, 170), Qt.NoButton, Qt.LeftButton)
    mouse(overlay, QEvent.MouseButtonRelease, (200, 170))
    finished = f.marks
    assert len(finished) == 1
    mouse(overlay, QEvent.MouseButtonPress, (300, 200))          # 손잡이로 크기 조정
    mouse(overlay, QEvent.MouseMove, (340, 240), Qt.NoButton, Qt.LeftButton)
    mouse(overlay, QEvent.MouseButtonRelease, (340, 240))
    assert f.rect != FRAME
    order = ["shotUndo", "shotReset", "shotCopy"]                 # 되돌리기와 복사 사이
    bar = bar_of(f)
    xs = [bar.findChild(QToolButton, n).x() for n in order]
    assert xs == sorted(xs)
    QTest.mouseClick(button(f, "shotReset"), Qt.LeftButton)
    assert f.rect == DEFAULT_RECT
    assert f.marks == finished and frame_for.cancelled == []
    # 그리던 획은 버림 — request_reset을 그리는 중에 부르면 (단추는 마우스를 쥔 동안 누를 수 없음)
    f.set_tool("pencil")
    mouse(overlay, QEvent.MouseButtonPress, (20, 20))
    mouse(overlay, QEvent.MouseMove, (60, 50), Qt.NoButton, Qt.LeftButton)
    f.request_reset()
    mouse(overlay, QEvent.MouseButtonRelease, (60, 50))
    assert f.marks == finished


BUTTONS_PART_LIMIT = 580      # 라벨을 뺀 몫(아이콘 단추·간격·여백 — 글자가 없어 글꼴과 무관)의 한도. 잰 값은 이 Mac·글꼴 없는 Windows CI
                              # 모두 521px(끌기·저장 단추 둘을 더해 571px, 크기 글이 따로 된 묶음이 되어(여러 줄 접기 — 설계 §7.10) 그 앞 묶음 사이 5px를 더해 576px, 위 4px 여유로 580)
                              # — 단추 하나(이 Mac에서 25px)를 더하면 실패함 (판정 10: 단추가 늘어 도구 줄이
                              # 틀보다 넓어지는 것을 알아챔). 예전 한도 '660 − 가장 넓은 크기 글'은 글꼴 없는 CI에서 라벨이 144px로 넓어 깨졌음


def test_toolbar_buttons_part_stays_narrow_in_both_languages(fonts, frame_for):
    widths = []
    for language in ("ko", "en"):
        ui_text.set_language(language)
        f = shown(frame_for, [A], (A, (0, 100, 800, 100)))      # 화면 폭의 틀 — 한 줄 (좁은 틀은 여러 줄이라 폭을 재는 뜻이 없음)
        bar = bar_of(f)
        label = bar.findChild(QLabel, "shotHint")
        assert len(bar_rows(bar)) == 1
        assert bar.width() - label.width() <= BUTTONS_PART_LIMIT, (language, bar.width(), label.width())
        assert label.width() >= label.fontMetrics().horizontalAdvance(label.text())     # 크기 글(숫자)은 그 글꼴에서 잘리지 않음 — 관계로만
        widths.append(bar.width())
        f.close(immediate=True)
    assert widths[0] == widths[1]                              # 글자가 든 것은 숫자 라벨뿐 — 언어와 무관


def test_toolbar_module_is_its_own_and_markup_has_no_toolbar():
    from PyQt5.QtWidgets import QWidget as _W
    assert issubclass(markup.MarkToolbar, _W)
    assert markup.MarkToolbar.__module__ == "yesoncheck.screenshot_toolbar"
    assert not hasattr(screenshot_markup, "MarkToolbar")


def brightest(widget, area):
    """widget.grab()의 area(QRect) 안에서 가장 밝은 픽셀의 밝기(0~255, 알파를 곱함)."""
    image = widget.grab().toImage().convertToFormat(QImage.Format_ARGB32)
    best = 0
    for x in range(area.left(), area.right() + 1):
        for y in range(area.top(), area.bottom() + 1):
            c = QColor.fromRgba(image.pixel(x, y))
            best = max(best, (c.red() + c.green() + c.blue()) // 3 * c.alpha() // 255)
    return best


def test_disabled_undo_button_looks_dim(frame_for):
    f = shown(frame_for, [A], (A, FRAME), style=PENCIL)
    bar = bar_of(f)
    undo = button(f, "shotUndo")
    off = brightest(bar, undo.geometry())
    overlay = f.overlays[0]
    mouse(overlay, QEvent.MouseButtonPress, (150, 150))
    mouse(overlay, QEvent.MouseMove, (200, 170), Qt.NoButton, Qt.LeftButton)
    mouse(overlay, QEvent.MouseButtonRelease, (200, 170))
    assert undo.isEnabled()
    on = brightest(bar, undo.geometry())
    assert off * 2 < on, (off, on)
    copy_now = brightest(bar, button(f, "shotCopy").geometry())
    assert abs(copy_now - on) <= 16                             # 켜진 다른 단추는 그대로 밝음


def test_pencil_on_the_disabled_undo_button_does_nothing(frame_for):
    """(회귀 방지) 꺼진 단추는 누름을 받지 않아 부모로 넘김 — 도구 줄이 삼켜 틀로 가지 않음."""
    f = shown(frame_for, [A], (A, FRAME), style=PENCIL)
    undo = button(f, "shotUndo")
    assert not undo.isEnabled()
    mouse(undo, QEvent.MouseButtonPress, (5, 5))
    mouse(undo, QEvent.MouseMove, (60, 40), Qt.NoButton, Qt.LeftButton)
    mouse(undo, QEvent.MouseButtonRelease, (60, 40))
    assert f.marks == () and f.rect == FRAME and frame_for.cancelled == [] and frame_for.copied == []


def test_stroke_and_frame_drag_released_over_the_toolbar_end_normally(frame_for):
    """(회귀 방지) 틀 안에서 시작한 획·틀 끌기를 도구 줄 위에서 놓아도 — 누름을 받은 틀 창이 끝까지 받음."""
    f = shown(frame_for, [A], (A, FRAME), style=PENCIL)
    overlay = f.overlays[0]
    bar = bar_of(f)
    over_bar = (bar.x() + 10, bar.y() + bar.height() // 2)        # 틀 창의 지역 좌표로 도구 줄 위
    mouse(overlay, QEvent.MouseButtonPress, (150, 150))
    mouse(overlay, QEvent.MouseMove, over_bar, Qt.NoButton, Qt.LeftButton)
    mouse(overlay, QEvent.MouseButtonRelease, over_bar)
    assert len(f.marks) == 1 and f.marks[0].points[-1] == over_bar
    f.set_tool("move")
    start = (280, 110)                                            # 방금 그린 획의 선이 아닌 틀 안 (선 위면 표시를 옮김)
    mouse(overlay, QEvent.MouseButtonPress, start)
    mouse(overlay, QEvent.MouseMove, over_bar, Qt.NoButton, Qt.LeftButton)
    mouse(overlay, QEvent.MouseButtonRelease, over_bar)
    dx, dy = over_bar[0] - start[0], over_bar[1] - start[1]
    assert f.rect[0] == max(0, FRAME[0] + dx)
    mouse(overlay, QEvent.MouseMove, (5, 5), Qt.NoButton, Qt.NoButton)   # 놓은 뒤 움직임은 끌기가 아님
    assert f.rect[0] == max(0, FRAME[0] + dx)
    assert frame_for.cancelled == [] and len(f.marks) == 1


def test_pencil_on_the_toolbar_inside_a_full_screen_frame_draws_nothing(frame_for):
    """(회귀 방지) 화면을 꽉 채운 틀 — 도구 줄이 틀 안. 펜슬로 도구 줄의 빈 곳·단추를 눌러도 표시가 생기지 않음."""
    f = shown(frame_for, [A], (A, (0, 0, 800, 600)), style=PENCIL)
    bar = bar_of(f)
    assert 0 < bar.y() and bar.y() + bar.height() <= 600
    gap = gap_point(bar)
    mouse(bar, QEvent.MouseButtonPress, gap)
    mouse(bar, QEvent.MouseMove, (gap[0] + 40, gap[1] + 30), Qt.NoButton, Qt.LeftButton)
    mouse(bar, QEvent.MouseButtonRelease, (gap[0] + 40, gap[1] + 30))
    undo = button(f, "shotUndo")
    mouse(undo, QEvent.MouseButtonPress, (5, 5))
    mouse(undo, QEvent.MouseButtonRelease, (5, 5))
    assert f.marks == () and f.rect == (0, 0, 800, 600) and frame_for.cancelled == []


def test_a_press_on_the_toolbar_never_reaches_the_frame(frame_for):
    """도구 줄 위의 누름은 틀 창으로 새지 않음 — 새면 틀이 누름을 이어받아 뒤이은 움직임·놓음이 획·끌기가 됨."""
    for style, point_in in ((PENCIL, (200, 100)), (None, (150, 80))):
        kwargs = {} if style is None else {"style": style}
        f = shown(frame_for, [A], (A, FRAME), **kwargs)
        bar = bar_of(f)
        overlay = f.overlays[f.screens.index(f.spec)]
        for target, point in ((bar, gap_point(bar)), (button(f, "shotUndo"), (3, 3))):
            assert not button(f, "shotUndo").isEnabled()
            mouse(target, QEvent.MouseButtonPress, point)
            far = (point_in[0] + 30, point_in[1] + 20)
            mouse(overlay, QEvent.MouseMove, far, Qt.NoButton, Qt.LeftButton)
            mouse(overlay, QEvent.MouseButtonRelease, far)
            assert f.marks == ()
            assert f.rect == FRAME
        f.close()


# 고른 표시 지우기 (Task 10 B) — 휴지통 단추

def rect_frame(frame_for):
    f = shown(frame_for, [A], (A, FRAME), style=sm.Style("rect", "#ff3333", 4))
    o = f.overlays[0]
    mouse(o, QEvent.MouseButtonPress, (130, 120))
    mouse(o, QEvent.MouseMove, (230, 180), Qt.NoButton, Qt.LeftButton)
    mouse(o, QEvent.MouseButtonRelease, (230, 180))
    return f


def select_first(f):
    o = f.overlays[0]
    mouse(o, QEvent.MouseButtonPress, (180, 120))
    mouse(o, QEvent.MouseButtonRelease, (180, 120))
    assert f.selected_mark == 0


def test_delete_button_follows_selection_and_deletes(frame_for):
    f = rect_frame(frame_for)
    trash = button(f, "shotDelete")
    assert not trash.isEnabled()
    select_first(f)
    assert trash.isEnabled()
    QTest.mouseClick(trash, Qt.LeftButton)
    assert f.marks == () and not trash.isEnabled()
    assert button(f, "shotUndo").isEnabled()               # 표시 0이어도 되돌릴 것이 있으면 켜짐
    QTest.mouseClick(button(f, "shotUndo"), Qt.LeftButton)
    assert len(f.marks) == 1 and not trash.isEnabled()


def test_delete_button_sits_after_undo_and_looks_dim_when_off(frame_for):
    f = rect_frame(frame_for)
    bar = bar_of(f)
    order = ["shotUndo", "shotDelete", "shotReset", "shotCopy", "shotCancel"]
    xs = [bar.findChild(QToolButton, n).x() for n in order]
    assert xs == sorted(xs)
    trash = button(f, "shotDelete")
    off = brightest(bar, trash.geometry())
    select_first(f)
    on = brightest(bar, trash.geometry())
    assert off * 2 < on, (off, on)


def test_delete_button_tooltip_in_both_languages(frame_for):
    for language, text in (("ko", "고른 표시 지우기 (Delete)"), ("en", "Delete the selected mark (Delete)")):
        ui_text.set_language(language)
        f = shown(frame_for, [A], (A, FRAME))
        assert button(f, "shotDelete").toolTip() == ui_text.text("shot.delete") == text
        f.close(immediate=True)


def test_toolbar_has_no_mark_count_setter():
    assert not hasattr(markup.MarkToolbar, "set_mark_count")
    assert hasattr(markup.MarkToolbar, "set_can_undo") and hasattr(markup.MarkToolbar, "set_has_selection")


def test_seventh_tool_button_is_the_eraser(frame_for):
    for language, text in (("ko", "지우개 (7, E)"), ("en", "Eraser (7, E)")):
        ui_text.set_language(language)
        f = shown(frame_for, [A], (A, FRAME))
        bar = bar_of(f)
        tools = sorted((b for b in bar.findChildren(QToolButton) if b.objectName().startswith("shotTool_")),
                       key=lambda b: b.x())
        assert [b.objectName() for b in tools][-1] == "shotTool_eraser" and len(tools) == 7
        assert button(f, "shotTool_eraser").toolTip() == text
        QTest.mouseClick(button(f, "shotTool_eraser"), Qt.LeftButton)
        assert f.style.tool == "eraser"
        f.close(immediate=True)
    assert screenshot_toolbar_icons()["eraser"] == "eraser"


def screenshot_toolbar_icons():
    return markup.TOOL_ICONS


# ---- 끌기·저장 단추, 잠깐 글 (Task 3) ----

@pytest.fixture
def bar(qapp):
    parent = QWidget()
    toolbar = markup.MarkToolbar(parent)
    yield toolbar
    sip.delete(parent)


def test_drag_and_save_buttons_sit_between_reset_and_copy(bar):
    names = [w.objectName() for w in bar.findChildren(QToolButton)]
    assert names[names.index("shotReset") + 1:names.index("shotCopy")] == ["shotDrag", "shotSave"]


def test_drag_emits_on_press_not_click(bar):
    got = []
    bar.dragPressed.connect(lambda: got.append(1))
    QTest.mousePress(bar.findChild(QToolButton, "shotDrag"), Qt.LeftButton)
    assert got == [1]


def test_releasing_the_drag_button_inside_it_asks_for_nothing_more(bar):
    """끌기 단추는 누름(pressed)만 씀 — 단추 안에서 놓여 Qt가 clicked·released를 내도(Windows 셸 끌기 뒤 알리는 놓음이 단추 위일 때)
    도구 줄은 아무 요청도 더 내지 않음."""
    got = []
    for name in ("toolChosen", "colorChosen", "widthChosen", "undoRequested", "deleteRequested", "resetRequested", "dragPressed",
                 "saveRequested", "copyRequested", "cancelRequested"):
        getattr(bar, name).connect(lambda *args, name=name: got.append(name))
    button = bar.findChild(QToolButton, "shotDrag")
    clicked = []
    button.clicked.connect(lambda: clicked.append(1))
    QTest.mouseClick(button, Qt.LeftButton)
    assert clicked == [1] and got == ["dragPressed"] and not button.isDown()


def test_save_button_emits_save_requested(bar):
    got = []
    bar.saveRequested.connect(lambda: got.append(1))
    bar.findChild(QToolButton, "shotSave").click()
    assert got == [1]


def test_drag_and_save_tooltips_and_no_focus(bar):
    assert bar.findChild(QToolButton, "shotDrag").toolTip() == ui_text.text("shot.drag")
    for name in ("shotDrag", "shotSave"):
        assert bar.findChild(QToolButton, name).focusPolicy() == Qt.NoFocus


def test_save_button_and_tooltip_show_the_folder(bar):
    bar.set_save_folder("/x/yesoncheck_screenshot")
    assert bar.findChild(QToolButton, "shotSave").toolTip() == ui_text.text("shot.save", folder="/x/yesoncheck_screenshot")


def test_cancel_button_says_close(bar):
    assert bar.findChild(QToolButton, "shotCancel").toolTip() == ui_text.text("shot.cancel")
    assert ui_text.korean("shot.cancel") == "닫기 (Esc)"


def test_new_texts_exist_in_both_languages():
    for key_name in ("shot.drag", "shot.save", "shot.save.unreadable", "shot.saved", "shot.drag.released"):
        assert ui_text.korean(key_name)
        ui_text.set_language("en")
        try:
            assert ui_text.text(key_name, folder="f", name="n")
        finally:
            ui_text.set_language("ko")


def note_label(bar):
    """잠깐 글 라벨 — 도구 줄의 자식이 아니라 도구 줄과 같은 창(부모)의 자식 (도구 줄의 폭·자리에 끼지 않음)."""
    (label,) = bar.parentWidget().findChildren(QLabel, "shotNote")
    assert label.parent() is bar.parent() and bar.findChild(QLabel, "shotNote") is None
    return label


def test_note_shows_beside_the_bar_and_leaves_the_size_text_and_width_alone(bar):
    changed = []
    bar.noteChanged.connect(lambda: changed.append(1))
    bar.set_hint("1280×720")
    bar.adjustSize()
    width = bar.width()
    note = note_label(bar)
    assert note.isHidden()
    bar.show_note("저장됨: a.png", 30)
    hint = bar.findChild(QLabel, "shotHint")
    assert note.text() == "저장됨: a.png" and not note.isHidden() and changed == [1]
    assert hint.text() == "1280×720"              # 크기 글은 그대로 — 도구 줄 폭이 글에 따라 바뀌지 않음
    bar.adjustSize()
    assert bar.width() == width
    bar.set_hint("1300×720")                      # 잠깐 글이 떠 있는 동안 기본 글이 바뀜
    assert hint.text() == "1300×720" and note.text() == "저장됨: a.png"
    assert wait_until(note.isHidden) and changed == [1, 1]


def test_second_note_restarts_the_timer(bar):
    note = note_label(bar)
    bar.show_note("first", 60)
    QTest.qWait(30)
    bar.show_note("second", 120)
    QTest.qWait(60)                               # 처음 글의 시간(60ms)이 지났음
    assert note.text() == "second" and not note.isHidden()
    assert wait_until(note.isHidden)


def test_note_text_is_plain_text(bar):
    bar.show_note("저장됨: <b>clip</b>.png", 3000)
    assert note_label(bar).textFormat() == Qt.PlainText


def test_clicks_on_the_note_do_not_reach_the_frame(frame_for):
    """잠깐 글 위의 누름·끌기·더블클릭·오른쪽 클릭은 틀로 새지 않음 (도구 줄과 같음 — 틀 창의 자식이라 받지 않으면 틀로 감)."""
    f = shown(frame_for, [A], (A, FRAME), style=PENCIL)
    f.show_note("저장됨: clip_f12.png", 3000)
    (note,) = f.overlays[0].findChildren(QLabel, "shotNote")
    assert note.isVisible()
    mouse(note, QEvent.MouseButtonPress, (2, 2))
    mouse(note, QEvent.MouseMove, (60, 20), Qt.NoButton, Qt.LeftButton)
    mouse(note, QEvent.MouseButtonRelease, (60, 20))
    mouse(note, QEvent.MouseButtonDblClick, (2, 2))
    mouse(note, QEvent.MouseButtonRelease, (2, 2))
    mouse(note, QEvent.MouseButtonPress, (2, 2), Qt.RightButton)
    mouse(note, QEvent.MouseButtonRelease, (2, 2), Qt.RightButton)
    assert f.marks == () and f.rect == FRAME
    assert frame_for.cancelled == [] and frame_for.copied == []


def test_note_follows_the_toolbar_to_another_screen(frame_for):
    f = shown(frame_for, [A, B], (A, FRAME))
    f.show_note("저장됨: clip_f12.png", 3000)
    other = f.overlays[1]
    overlay = f.overlays[0]
    mouse(overlay, QEvent.MouseButtonPress, (150, 150))                           # 틀을 끌어 다른 화면으로
    mouse(overlay, QEvent.MouseMove, (950, 150), Qt.NoButton, Qt.LeftButton)
    mouse(overlay, QEvent.MouseButtonRelease, (950, 150))
    assert f.spec == B
    bar = bar_of(f)
    (note,) = [n for o in f.overlays for n in o.findChildren(QLabel, "shotNote")]
    assert bar.parent() is other and note.parent() is other and note.isVisible()
    assert not note.geometry().intersects(bar.geometry())
    assert QRect(0, 0, B.geometry[2], B.geometry[3]).contains(note.geometry())


def test_release_drag_button_unpresses_it(bar):
    b = bar.findChild(QToolButton, "shotDrag")
    b.setDown(True)
    assert b.isDown()
    bar.release_drag_button()
    assert not b.isDown()


def test_note_constants():
    assert (markup.COPIED_NOTE_MS, markup.SAVED_NOTE_MS, markup.DRAG_NOTE_MS) == (1500, 3000, 1500)


# 도구 줄은 틀 너비에 맞춰 여러 줄 (설계 §7.10 — 사용자 결정 '틀 너비에 맞춰 여러 줄 (권장)') ---------------------------------

def bar_items(bar):
    """도구 줄의 항목 — 단추 22개와 크기 글."""
    return bar.findChildren(QToolButton) + [bar.findChild(QLabel, "shotHint")]


def bar_rows(bar):
    """줄마다 항목 (같은 줄의 항목은 y가 같음)."""
    items = bar_items(bar)
    tops = sorted({w.y() for w in items})
    return [[w for w in items if w.y() == top] for top in tops]


def assert_tidy(bar):
    """항목이 모두 보이고 도구 줄 안에서 서로 겹치지 않음, 줄은 많아야 3, 크기 글은 마지막 줄."""
    items = bar_items(bar)
    assert len(items) == 23 and all(w.isVisible() for w in items)
    inside = QRect(0, 0, bar.width(), bar.height())
    for i, a in enumerate(items):
        assert inside.contains(a.geometry()), (a.objectName(), a.geometry(), inside)
        for b in items[i + 1:]:
            assert not a.geometry().intersects(b.geometry()), (a.objectName(), b.objectName())
    rows = bar_rows(bar)
    assert len(rows) <= sm.TOOLBAR_MAX_ROWS
    assert bar.findChild(QLabel, "shotHint") in rows[-1]
    return len(rows)


def bar_groups(bar):
    """도구 줄의 묶음 — 이름으로 도구·색·굵기·동작·크기 글."""
    buttons = bar.findChildren(QToolButton)
    groups = [[b for b in buttons if b.objectName().startswith(prefix)] for prefix in ("shotTool_", "shotColor_", "shotWidth_")]
    groups.append([b for b in buttons if not b.objectName().startswith(("shotTool_", "shotColor_", "shotWidth_"))])
    groups.append([bar.findChild(QLabel, "shotHint")])
    assert [len(g) for g in groups] == [7, 5, 3, 7, 1]
    return groups


def least_width(bar):
    """이 도구 줄(지금 크기 글)의 최소 너비 — 세 줄에 드는 가장 좁은 너비 (sm.toolbar_min_width — 항목은 각자의 sizeHint) + 좌우 여백.
    크기 글의 폭이 틀 크기 글에 따라 바뀌어 틀마다 셈."""
    sizes = [[(w.sizeHint().width(), w.sizeHint().height()) for w in g] for g in bar_groups(bar)]
    return (sm.toolbar_min_width(sizes, markup.GROUP_GAP, markup.ROW_SPACING, sm.TOOLBAR_MAX_ROWS)
            + 2 * markup.BAR_MARGINS[0])


def one_row_width(bar):
    """이 도구 줄(지금 크기 글)을 한 줄에 놓는 너비 — 항목 sizeHint의 합(묶음 안 ROW_SPACING, 묶음 사이 GROUP_GAP) + 좌우 여백. 틀이 이보다
    좁으면 여러 줄. 그 플랫폼 글꼴의 항목 폭으로 셈 (이 Mac 약 660px, 글꼴 없는 Windows CI 약 720px — 숫자에 기대지 않게)."""
    groups = bar_groups(bar)
    widths = [sum(w.sizeHint().width() for w in g) + markup.ROW_SPACING * (len(g) - 1) for g in groups]
    return sum(widths) + markup.GROUP_GAP * (len(groups) - 1) + 2 * markup.BAR_MARGINS[0]


def test_toolbar_is_one_row_on_a_wide_frame(fonts, frame_for):
    f = shown(frame_for, [B], (B, (850, 100, 900, 100)))
    bar = bar_of(f)
    assert one_row_width(bar) <= 900                    # 한 줄 너비보다 넓은 틀 (아니면 이 시험이 볼 한 줄이 없음)
    assert assert_tidy(bar) == 1 and bar.width() == one_row_width(bar)      # 폭은 필요한 만큼만 (≤ 틀 너비)
    assert bar.x() == 50


@pytest.mark.parametrize("width", [400, 300, 250])
def test_toolbar_wraps_to_a_narrow_frame_and_starts_at_its_left_edge(fonts, frame_for, width):
    """도구 줄 너비 ≤ 틀 너비(최소 너비보다 좁은 틀이면 최소 너비), 왼쪽은 틀의 왼쪽, 단추 크기 그대로 여러 줄."""
    f = shown(frame_for, [A], (A, (100, 100, width, 100)))
    bar = bar_of(f)
    rows = assert_tidy(bar)
    assert bar.x() == 100 and bar.y() == 100 + 100 + screenshot_frame.HINT_GAP
    assert bar.width() <= max(width, least_width(bar))
    assert width < one_row_width(bar) and rows >= 2      # 한 줄 너비보다 좁은 틀이라 여러 줄
    assert all(b.size() == b.sizeHint() for b in bar.findChildren(QToolButton))


@pytest.mark.parametrize("width", [16, 120, 200])
def test_toolbar_on_a_frame_narrower_than_the_least_width_is_the_least_width(fonts, frame_for, width):
    f = shown(frame_for, [A], (A, (100, 100, width, 100)))
    bar = bar_of(f)
    least = least_width(bar)
    assert width < least
    assert bar.width() == least and bar.x() == 100 and assert_tidy(bar) <= sm.TOOLBAR_MAX_ROWS


def test_toolbar_width_around_the_least_width(fonts, frame_for):
    """최소 너비 언저리의 틀 너비마다: 틀이 최소 너비보다 좁으면 도구 줄 = 최소 너비, 아니면 도구 줄 ≤ 틀 너비 (크기 글이 틀마다 달라
    최소 너비도 틀마다 셈). 훑는 너비는 이 글꼴의 최소 너비 언저리 (이 Mac 약 250px, 글꼴 없는 Windows CI 311px)."""
    f = shown(frame_for, [A], (A, (100, 100, 300, 100)))
    around = least_width(bar_of(f))
    f.close(immediate=True)
    seen = set()
    for width in range(around - 50, around + 50, 3):
        f = shown(frame_for, [A], (A, (100, 100, width, 100)))
        bar = bar_of(f)
        least = least_width(bar)
        assert assert_tidy(bar) <= sm.TOOLBAR_MAX_ROWS and bar.x() == 100
        assert bar.width() == least if width < least else bar.width() <= width, (width, least, bar.width())
        seen.add(width < least)
        f.close(immediate=True)
    assert seen == {True, False}        # 두 경우를 다 지남


def test_toolbar_rewraps_when_the_frame_is_resized_and_followed(fonts, frame_for):
    """틀을 좁히면 여러 줄, 따라가기로 넓어지면 다시 한 줄 — 틀 너비는 이 도구 줄의 한 줄 너비(그 글꼴의 항목 폭)에 견줘 고름."""
    f = shown(frame_for, [A], (A, (0, 100, 800, 100)))                         # 화면 폭의 틀
    bar = bar_of(f)
    assert one_row_width(bar) <= 800                                           # 이 화면에서 한 줄이 됨 (아니면 이 시험이 볼 한 줄이 없음)
    assert assert_tidy(bar) == 1
    narrow = one_row_width(bar) // 2                                           # 크기 글이 바뀌어도 한 줄에 들지 않을 만큼 좁게
    overlay = f.overlays[0]
    mouse(overlay, QEvent.MouseButtonPress, (800 - 1, 200))                   # 오른쪽 아래 손잡이 → 틀을 좁힘
    mouse(overlay, QEvent.MouseMove, (narrow, 200), Qt.NoButton, Qt.LeftButton)
    mouse(overlay, QEvent.MouseButtonRelease, (narrow, 200))
    assert f.rect[2] < one_row_width(bar)
    assert assert_tidy(bar) >= 2 and bar.width() <= max(f.rect[2], least_width(bar)) and bar.x() == f.rect[0]
    x, _, w, _ = f.rect
    f.follow_picture((float(x), 0.0, float(x + w), 300.0), (0.0, 0.0, 800.0, 300.0))   # 그림이 가로로 늘어 틀이 화면 폭 전체로
    assert f.rect == (0, 100, 800, 100)
    assert assert_tidy(bar) == 1 and bar.x() == 0


def test_a_new_size_text_moves_no_button(fonts, bar):
    """크기 글이 바뀌어도 단추는 제자리 — 크기 글은 마지막 묶음이라 그 줄 끝에 들든(이 Mac 글꼴) 새 줄로 가든(넓은 글꼴) (틀 너비 400)."""
    bar.fit_width(400)
    before = {b.objectName(): b.geometry() for b in bar.findChildren(QToolButton)}
    bar.set_hint("12345×67890")
    assert {b.objectName(): b.geometry() for b in bar.findChildren(QToolButton)} == before
    assert bar.width() <= 400 and bar.findChild(QLabel, "shotHint").width() >= \
        bar.findChild(QLabel, "shotHint").fontMetrics().horizontalAdvance("12345×67890")


def test_the_note_stays_beside_a_multi_row_toolbar_at_one_row_height(fonts, frame_for):
    """여러 줄 도구 줄 옆의 잠깐 글은 한 줄 도구 줄의 높이(첫 줄 + 위아래 여백) — 같은 줄 옆이면 첫 줄과 한 줄처럼, 아래·위면 예전 크기.
    옆에 들 자리가 있는지는 글꼴에 달림(CI run 50018855016 — 글꼴 없는 Windows의 넓은 글꼴 갈래에서 이 글이 약 410px라 화면 A(폭 800)의
    (100, …) 틀 옆에 안 들어 규칙대로 아래로 감) → 넓은 화면 B의 왼쪽 끝 틀에 두고, 같은 줄 오른쪽에 들어감을 앞 조건으로 확인."""
    from tests.test_screenshot_frame import assert_note_beside_bar_inside_screen
    f = shown(frame_for, [B], (B, (800, 100, 250, 100)))      # 화면 B(폭 1000)의 왼쪽 끝 — 도구 줄(약 250~310px) 오른쪽에 약 700px
    bar = bar_of(f)
    rows = bar_rows(bar)
    assert len(rows) >= 2
    f.show_note("저장됨: clip_f0042.png", 3000)
    assert_note_beside_bar_inside_screen(f, bar, "저장됨: clip_f0042.png")
    note = note_label(bar)
    _, _, screen_w, screen_h = f.spec.geometry
    right = bar.x() + bar.width() + markup.NOTE_GAP
    assert right + note.width() <= screen_w and bar.y() + note.height() <= screen_h, \
        (bar.geometry(), note.size(), f.spec.geometry)          # 앞 조건: 같은 줄 오른쪽에 들어감 (sm.note_place의 첫 갈래)
    assert note.x() == right
    assert note.y() == bar.y() and note.height() == rows[0][0].height() + 2 * markup.BAR_MARGINS[1]
