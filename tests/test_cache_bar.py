"""cache_bar 시험 — 메인 시간 슬라이더 위쪽 가장자리의 얇은 줄(메모리에 올라간 구간, DJV의 캐시 줄). offscreen Qt, 세 플랫폼에서 돈다
(위젯 자체는 플랫폼을 모름 — Mac에서만 만드는 것은 플레이어 쪽 시험 tests/test_h264_cache_player.py).

슬라이더는 앱의 진짜 시트(POSITION_SCROLL_STYLE — 손잡이 폭이 subControlRect에서 −1이 되는 특이한 시트)와 jump_to_click을 그대로 씀:
정렬의 정답은 단순 비율이 아니라 그 슬라이더가 그 값에서 실제로 세우는 손잡이 사각형의 가운데. 그림은 grab()한 픽셀로 봄."""

import pytest
from PyQt5.QtCore import QPoint, Qt
from PyQt5.QtGui import QColor
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QSlider, QStyle, QStyleOptionSlider, QVBoxLayout, QWidget

from yesoncheck import cache_bar
from yesoncheck.cache_bar import BAR_HEIGHT, CacheBar
from yesoncheck.main_window_styles import POSITION_SCROLL_STYLE
from yesoncheck.slider_style import jump_to_click


@pytest.fixture
def slider_window(qapp):
    """(창, 슬라이더) 만들기 — 슬라이더는 레이아웃 안(앱처럼), 범위 0..maximum, 폭 width. 끝나면 닫음."""
    made = []

    def make(maximum=99, width=400):
        window = QWidget()
        layout = QVBoxLayout(window)
        layout.setContentsMargins(0, 0, 0, 0)
        slider = QSlider(Qt.Horizontal)
        slider.setRange(0, maximum)
        slider.setSingleStep(1)
        slider.setPageStep(1)
        slider.setStyleSheet(POSITION_SCROLL_STYLE)
        jump_to_click(slider)
        layout.addWidget(slider)
        window.resize(width, 20)
        window.show()
        QTest.qWaitForWindowExposed(window)
        qapp.processEvents()
        made.append(window)
        return window, slider

    yield make
    for window in made:
        window.close()
        window.deleteLater()
    qapp.processEvents()


def handle_center(slider, value):
    """그 값에서 슬라이더가 세우는 손잡이 사각형의 가운데 x (슬라이더 좌표) — 시험의 정답. 값은 되돌림."""
    old = slider.value()
    slider.blockSignals(True)
    slider.setValue(value)
    opt = QStyleOptionSlider()
    slider.initStyleOption(opt)
    rect = slider.style().subControlRect(QStyle.CC_Slider, opt, QStyle.SC_SliderHandle, slider)
    slider.setValue(old)
    slider.blockSignals(False)
    return rect.center().x()


def bar_color(bar):
    return QColor(cache_bar.DARK_THEME_COLOR if bar.dark else cache_bar.LIGHT_THEME_COLOR)


def painted_runs(bar, y=1):
    """grab()한 줄의 y행에서 줄 색으로 칠해진 x의 이어진 구간 [(첫 x, 끝 x)]."""
    image = bar.grab().toImage()
    assert image.width() == bar.width()
    color = bar_color(bar).rgb()
    runs, start = [], None
    for x in range(image.width()):
        on = image.pixel(x, y) == color
        if on and start is None:
            start = x
        if not on and start is not None:
            runs.append((start, x - 1))
            start = None
    if start is not None:
        runs.append((start, image.width() - 1))
    return runs


def test_bar_paints_only_held_ranges(slider_window, qapp):
    """슬라이더 0..99·폭 400, 구간 [(20, 40)] → 20번·39번의 x 사이가 줄 색, 10번·60번의 x는 바탕. 줄은 슬라이더 위쪽 가장자리의
    높이 BAR_HEIGHT(3)px 자식(슬라이더 폭 그대로), 세 줄 모두 칠함. 테마를 바꾸면 색이 바뀜."""
    _window, slider = slider_window()
    bar = CacheBar(slider)
    bar.set_ranges([(20, 40)], 100)
    qapp.processEvents()
    assert bar.parent() is slider and bar.isVisible()
    assert (bar.x(), bar.y(), bar.width(), bar.height()) == (0, 0, slider.width(), BAR_HEIGHT) and BAR_HEIGHT == 3
    image = bar.grab().toImage()
    color = bar_color(bar).rgb()
    x20, x39 = handle_center(slider, 20), handle_center(slider, 39)
    for y in range(BAR_HEIGHT):
        for x in range(x20 + 1, x39):
            assert image.pixel(x, y) == color, (x, y)
        for frame in (10, 60):
            assert image.pixel(handle_center(slider, frame), y) != color, (frame, y)
    assert bar.dark is True
    bar.set_dark(False)
    assert bar.dark is False and cache_bar.LIGHT_THEME_COLOR != cache_bar.DARK_THEME_COLOR
    assert QColor(bar.grab().toImage().pixel((x20 + x39) // 2, 1)) == QColor(cache_bar.LIGHT_THEME_COLOR)


@pytest.mark.parametrize("maximum, width, ranges", [
    (99, 400, [(0, 10), (50, 100)]),
    (99, 400, [(0, 1), (98, 100)]),
    (9, 400, [(0, 3), (6, 10)]),       # 장수가 적고 폭이 넓을 때 — 단순 비율(f / 장수 × 폭)이면 끝에서 수십 px 어긋남
    (239, 1000, [(17, 120), (200, 240)]),
])
def test_bar_edges_match_handle_positions(slider_window, qapp, maximum, width, ranges):
    """구간마다 칠한 왼쪽 끝 x = 첫 번호에서의 손잡이 가운데 ±1px, 오른쪽 끝 x = 마지막 번호(end − 1)에서의 손잡이 가운데 ±1px —
    0번·마지막 번호 포함. 슬라이더 값 = 프레임(최대값 = 장수 − 1 — player_playback이 여는 영상마다 맞추는 값)."""
    _window, slider = slider_window(maximum, width)
    bar = CacheBar(slider)
    bar.set_ranges(ranges, maximum + 1)
    qapp.processEvents()
    runs = painted_runs(bar)
    assert len(runs) == len(ranges), runs
    for (first_x, last_x), (start, end) in zip(runs, ranges):
        assert abs(first_x - handle_center(slider, start)) <= 1, (start, first_x, handle_center(slider, start))
        assert abs(last_x - handle_center(slider, end - 1)) <= 1, (end - 1, last_x, handle_center(slider, end - 1))


def test_bar_maps_frames_through_main_slider_rule_when_maximum_differs(slider_window, qapp):
    """슬라이더 최대값이 장수 − 1이 아니어도 값↔프레임은 메인 슬라이더 규칙(update_position_info의 round(f / (N − 1) × 최대값)) —
    마지막 번호는 오른쪽 끝 손잡이, 가운데 번호는 그 규칙의 값에서의 손잡이."""
    _window, slider = slider_window(100, 400)  # 열기 전 기본 범위 0..100
    bar = CacheBar(slider)
    bar.set_ranges([(0, 24)], 24)
    qapp.processEvents()
    [(first_x, last_x)] = painted_runs(bar)
    assert abs(first_x - handle_center(slider, 0)) <= 1
    assert abs(last_x - handle_center(slider, 100)) <= 1
    bar.set_ranges([(12, 13)], 24)
    qapp.processEvents()
    [(first_x, last_x)] = painted_runs(bar)
    expected = handle_center(slider, round(12 / 23 * 100))
    assert abs(first_x - expected) <= 1 and abs(last_x - expected) <= 1  # 한 장 구간도 보임(적어도 1px)


def test_bar_hidden_without_ranges(slider_window, qapp):
    """빈 목록이거나 count ≤ 0이면 숨김(그리지 않음), 구간이 생기면 다시 보임."""
    _window, slider = slider_window()
    bar = CacheBar(slider)
    assert not bar.isVisible()  # 만든 직후는 아무것도 없음
    bar.set_ranges([(0, 5)], 100)
    assert bar.isVisible()
    bar.set_ranges([], 100)
    assert not bar.isVisible()
    bar.set_ranges([(0, 5)], 100)
    assert bar.isVisible()
    bar.set_ranges([(0, 5)], 0)
    assert not bar.isVisible()


def test_bar_ignores_mouse(slider_window, qapp):
    """줄 위(위쪽 가장자리 y = 1)를 창으로 눌러도 슬라이더가 받음 — 클릭한 자리로 값이 바뀜(jump_to_click). 줄은 포커스도 받지 않음."""
    window, slider = slider_window()
    bar = CacheBar(slider)
    bar.set_ranges([(0, 100)], 100)
    qapp.processEvents()
    slider.setValue(10)
    target = QPoint(handle_center(slider, 80), 1)
    assert window.childAt(slider.mapTo(window, target)) is slider  # Qt의 자리 찾기가 줄을 건너뜀
    QTest.mouseClick(window.windowHandle(), Qt.LeftButton, Qt.NoModifier, slider.mapTo(window, target))
    qapp.processEvents()
    assert abs(slider.value() - 80) <= 1
    assert bar.testAttribute(Qt.WA_TransparentForMouseEvents) and bar.focusPolicy() == Qt.NoFocus


def test_same_ranges_do_not_repaint(slider_window, qapp, monkeypatch):
    """같은 (구간, 장수)면 update를 부르지 않음 — 틱마다 다시 그리지 않게. 바뀌면 한 번."""
    _window, slider = slider_window()
    bar = CacheBar(slider)
    calls = []
    monkeypatch.setattr(bar, "update", lambda *args: calls.append(args))
    bar.set_ranges([(0, 5)], 100)
    assert len(calls) == 1
    bar.set_ranges([(0, 5)], 100)
    bar.set_ranges(((0, 5),), 100)  # 튜플이어도 같은 값
    assert len(calls) == 1
    bar.set_ranges([(0, 6)], 100)
    assert len(calls) == 2
    bar.set_dark(True)  # 이미 어두운 테마
    assert len(calls) == 2
    bar.set_dark(False)
    assert len(calls) == 3


def test_bar_follows_slider_resize(slider_window, qapp):
    """슬라이더 크기가 바뀌면 줄도 같은 폭으로, 칠한 끝은 새 손잡이 자리로."""
    window, slider = slider_window(99, 400)
    bar = CacheBar(slider)
    bar.set_ranges([(0, 100)], 100)
    qapp.processEvents()
    window.resize(700, 20)
    qapp.processEvents()
    assert slider.width() == 700 and bar.width() == 700 and bar.height() == BAR_HEIGHT
    [(first_x, last_x)] = painted_runs(bar)
    assert abs(first_x - handle_center(slider, 0)) <= 1 and abs(last_x - handle_center(slider, 99)) <= 1
    assert last_x > 600


def test_paint_error_is_reported_not_raised(slider_window, qapp, monkeypatch):
    """paintEvent 본문의 예외는 밖으로 내보내지 않음(PyQt5가 프로세스를 끝냄) — report_from_handler로 기록 + 오류 창."""
    from yesoncheck import error_window

    _window, slider = slider_window()
    bar = CacheBar(slider)
    reports = []
    monkeypatch.setattr(error_window, "report_from_handler", lambda prefix, context: reports.append((prefix, context)))
    monkeypatch.setattr(cache_bar, "frame_x", lambda *args: (_ for _ in ()).throw(RuntimeError("깨짐")))
    bar.set_ranges([(0, 5)], 100)
    bar.grab()
    assert reports and reports[0][0] == "[H.264 메모리]"


def test_cache_bar_is_in_source_imports():
    """새 모듈 cache_bar(플레이어가 Mac에서만 함수 안에서 부름)도 소스 import 모음에 — 빌드 앱에 빠지면 대조에서 잡힘."""
    import check_frozen_imports

    assert "yesoncheck.cache_bar" in check_frozen_imports.source_imports()


def test_bar_passes_hover_moves_to_slider(slider_window, qapp):
    """버튼 없이 줄 위(y = 1)를 지나는 마우스 움직임도 슬라이더가 받음 — 호버 썸네일(SliderHoverFilter)이 슬라이더의 MouseMove로 뜨므로.
    (줄이 마우스를 받으면 클릭은 부모로 넘어가도 움직임은 줄에서 멈춰 위쪽 3px에서 호버 창이 따라오지 않음 — 실측.)"""
    from PyQt5.QtCore import QEvent, QObject

    window, slider = slider_window()
    slider.setMouseTracking(True)  # 앱에서는 SliderHoverFilter가 켬
    bar = CacheBar(slider)
    bar.set_ranges([(0, 100)], 100)
    qapp.processEvents()
    moves = []

    class Recorder(QObject):
        def eventFilter(self, obj, event):
            if event.type() == QEvent.MouseMove:
                moves.append((event.pos().x(), event.pos().y()))
            return False

    recorder = Recorder()
    slider.installEventFilter(recorder)
    for x in (100, 120, 140):
        QTest.mouseMove(window.windowHandle(), slider.mapTo(window, QPoint(x, 1)))
        qapp.processEvents()
    slider.removeEventFilter(recorder)
    assert [(120, 1), (140, 1)] == [move for move in moves if move[0] in (120, 140)]
