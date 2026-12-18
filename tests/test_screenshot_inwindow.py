"""Mac 창 안 스크린샷 — 앱이 직접 그림 (screenshot_inwindow).

GL 읽기(read_viewport)는 offscreen에 GL이 없어 가짜 뷰포트·가짜 GL 함수·가짜 FBO로 차례와 값을 봄 — 진짜 화면 대조는 Mac 눈 확인 몫.
"""

from types import SimpleNamespace

import pytest
from PyQt5.QtGui import QImage

from tests.shot_slot_errors import slot_errors  # noqa: F401 (autouse 픽스처 — Qt 슬롯에서 빠져나간 예외를 실패로)
from yesoncheck import gl_bindings, screenshot_inwindow
from yesoncheck.gl_bindings import GLBindingError


# ------------------------------------------------------------------ 가짜 GL

class FakeContext:
    def __init__(self, addresses):
        self.addresses = addresses   # 이름 → 주소(없으면 0)

    def getProcAddress(self, name):
        return self.addresses.get(name.decode(), 0) or None


def test_bind_readback_names_and_ext_fallback(monkeypatch):
    made = {}

    def cfunc(restype, *argtypes):
        def wrap(address):
            made[address] = (restype, argtypes)
            return SimpleNamespace(address=address)
        return wrap

    monkeypatch.setattr(gl_bindings.ctypes, "CFUNCTYPE", cfunc)
    fns = gl_bindings.bind_readback(FakeContext({"glBindFramebufferEXT": 11, "glBlitFramebuffer": 12, "glGetError": 13}))
    assert (fns.glBindFramebuffer.address, fns.glBlitFramebuffer.address, fns.glGetError.address) == (11, 12, 13)
    with pytest.raises(GLBindingError) as info:
        gl_bindings.bind_readback(FakeContext({"glBlitFramebuffer": 12, "glGetError": 13}))
    assert "glBindFramebuffer" in str(info.value) and "glBindFramebufferEXT" in str(info.value)


class FakeViewport:
    def __init__(self, log, context=True, size=(300, 200), dpr=2.0):
        self.log = log
        self._context = object() if context else None
        self._size = size
        self._dpr = dpr

    def width(self):
        return self._size[0]

    def height(self):
        return self._size[1]

    def devicePixelRatioF(self):
        return self._dpr

    def defaultFramebufferObject(self):
        return 7

    def context(self):
        return self._context

    def makeCurrent(self):
        self.log.append("makeCurrent")

    def doneCurrent(self):
        self.log.append("doneCurrent")


def fake_gl(log, errors=()):
    """bind 대역 — 함수 부름을 log에 적음. errors: glGetError가 차례로 돌려줄 값(다 쓰면 0)."""
    queue = list(errors)

    def glGetError():
        log.append("glGetError")
        return queue.pop(0) if queue else 0

    fns = gl_bindings.GLFunctions({
        "glBindFramebuffer": lambda target, fbo: log.append(("bind", target, fbo)),
        "glBlitFramebuffer": lambda *args: log.append(("blit",) + args),
        "glGetError": glGetError,
    }, 0)
    return lambda context: fns


@pytest.fixture
def fake_fbo(monkeypatch, qapp):
    log = []

    class FakeFBO:
        made = []

        def __init__(self, w, h):
            self.size = (w, h)
            FakeFBO.made.append(self)

        def handle(self):
            return 9

        def toImage(self):
            log.append("toImage")
            image = QImage(self.size[0], self.size[1], QImage.Format_ARGB32_Premultiplied)
            image.fill(0xFF102030)
            return image

    monkeypatch.setattr(screenshot_inwindow, "QOpenGLFramebufferObject", FakeFBO)
    return SimpleNamespace(log=log, cls=FakeFBO)


def test_read_viewport_call_order_and_restores_binding(fake_fbo):
    log = fake_fbo.log
    image = screenshot_inwindow.read_viewport(FakeViewport(log), bind=fake_gl(log))
    assert log == [
        "makeCurrent", "glGetError",
        ("bind", 0x8CA8, 7), ("bind", 0x8CA9, 9),
        ("blit", 0, 0, 600, 400, 0, 0, 600, 400, 0x4000, 0x2600),
        ("bind", 0x8CA8, 7), ("bind", 0x8CA9, 7), "glGetError",
        "toImage", ("bind", 0x8D40, 7), "glGetError", "doneCurrent",
    ]
    assert fake_fbo.cls.made[0].size == (600, 400)
    assert (image.width(), image.height(), image.devicePixelRatio()) == (600, 400, 2.0)
    assert image.format() == QImage.Format_RGB32


def test_read_viewport_gl_error_raises_and_still_done_current(fake_fbo):
    log = fake_fbo.log
    with pytest.raises(GLBindingError) as info:
        screenshot_inwindow.read_viewport(FakeViewport(log), bind=fake_gl(log, errors=(0, 0x0502)))
    assert "0x0502" in str(info.value)
    assert log[-1] == "doneCurrent" and "toImage" not in log


def test_read_viewport_without_context_raises(fake_fbo):
    log = fake_fbo.log
    bound = []
    with pytest.raises(GLBindingError):
        screenshot_inwindow.read_viewport(FakeViewport(log, context=False), bind=lambda c: bound.append(c))
    assert bound == [] and fake_fbo.cls.made == []


def alpha_fbo(fill):
    """가짜 FBO — toImage가 ARGB32_Premultiplied를 fill 값 그대로(알파 포함) 돌려줌."""
    class AlphaFBO:
        def __init__(self, w, h):
            self.size = (w, h)

        def handle(self):
            return 9

        def toImage(self):
            image = QImage(self.size[0], self.size[1], QImage.Format_ARGB32_Premultiplied)
            image.fill(fill)
            return image
    return AlphaFBO


def first_pixel_bytes(image):
    return image.constBits().asstring(4)       # 리틀 엔디언 (B, G, R, A|X)


def test_read_viewport_makes_alpha_bytes_opaque_keeping_rgb(monkeypatch, qapp):
    """FBO 알파가 0이어도(색 셰이더 없이 그린 4444 — 리뷰 I-1) 읽은 그림의 넷째 바이트는 0xFF, RGB 바이트는 그대로.
    pixel()은 RGB32에서 넷째 바이트를 덮어 보이므로 원시 바이트로 봄."""
    monkeypatch.setattr(screenshot_inwindow, "QOpenGLFramebufferObject", alpha_fbo(0x001E140A))
    log = []
    image = screenshot_inwindow.read_viewport(FakeViewport(log), bind=fake_gl(log))
    assert image.format() == QImage.Format_RGB32
    assert first_pixel_bytes(image) == bytes((0x0A, 0x14, 0x1E, 0xFF))   # premultiplied 풀기 없음


# ------------------------------------------------------------------ 창 그림 합치기 (진짜 플레이어, offscreen raster 뷰포트)
#
# 뷰포트를 GL처럼 다룰 때 읽기 대역은 vp.grab() — raster라 grab이 안전하고, 겹친 라벨은 뷰포트의 형제라 들어가지 않음.
# 정답은 player.grab()(Qt 자신의 합성). 뷰포트 배경을 자홍으로 칠해 창 배경과 구별.

import numpy as np
from PyQt5.QtCore import QEvent, QObject, QPoint, QRect
from PyQt5.QtGui import QColor
from PyQt5.QtWidgets import QApplication, QWidget

from tests.test_screenshot_capture import make_config, new_player, player  # noqa: F401,E402 (픽스처)
from yesoncheck import screenshot_rules as sr  # noqa: E402
from yesoncheck import player_screenshot  # noqa: E402


def as_array(image):
    img = image.convertToFormat(QImage.Format_ARGB32)
    w, h = img.width(), img.height()
    bits = img.constBits()
    bits.setsize(img.bytesPerLine() * h)
    rows = np.frombuffer(bits, np.uint8).reshape(h, img.bytesPerLine())
    return rows[:, :w * 4].reshape(h, w, 4).astype(int)


def max_diff(a, b):
    x, y = as_array(a), as_array(b)
    assert x.shape == y.shape
    return int(np.abs(x - y).max())


def grab_read(vp):
    return vp.grab().toImage()


def fail_read(vp):
    raise AssertionError("raster 뷰포트를 읽으면 안 됨")


@pytest.fixture
def vp(player, qapp):
    view = player.videoWidget
    view.setBackgroundBrush(QColor(255, 0, 255))
    qapp.processEvents()
    return view.viewport()


def settle(qapp):
    for _ in range(3):
        qapp.processEvents()


def make_state(player, state):
    view = player.videoWidget
    if state == "badge":
        view.enable_annotation_mode(True)
    elif state == "zoom":
        view.zoom_label.setText("Zoom: 150%")
        view.update_zoom_label_position()
        view.zoom_label.show()
    elif state == "vmode":
        player.toggle_controls()


@pytest.mark.parametrize("state", ["plain", "badge", "zoom", "vmode"])
def test_compose_equals_window_grab(player, vp, qapp, state):
    make_state(player, state)
    settle(qapp)
    truth = player.grab().toImage()
    image = screenshot_inwindow.compose_window(player, vp, read=grab_read)
    assert image.format() == QImage.Format_ARGB32_Premultiplied
    assert image.devicePixelRatio() == player.devicePixelRatioF()
    assert max_diff(image, truth) <= 1


def show_overlay_across_viewport_left(player, vp, qapp):
    """오버레이 틀을 띄워 뷰포트 왼쪽 가장자리(사이드바와의 경계)에 반쯤 걸침 — V 모드는 뷰포트가 창 왼쪽 끝이라 걸칠 곳이 없음."""
    frame = player.overlayFrame
    frame.show()
    frame.raise_()
    left = vp.mapTo(player, QPoint(0, 0))
    frame.move(frame.parentWidget().mapFrom(player, QPoint(left.x() - frame.width() // 2, left.y() + 40)))
    settle(qapp)
    inside = QRect(vp.mapTo(player, QPoint(0, 0)), vp.size())
    assert frame.geometry().left() < inside.left() < frame.geometry().right()
    return frame


def test_overlay_straddling_viewport_edge_matches_grab(player, vp, qapp):
    show_overlay_across_viewport_left(player, vp, qapp)
    truth = player.grab().toImage()
    assert max_diff(screenshot_inwindow.compose_window(player, vp, read=grab_read), truth) <= 1


def test_widgets_above_lists_visible_overlays_over_viewport(player, vp, qapp):
    view = player.videoWidget
    assert screenshot_inwindow.widgets_above(player, vp) == []
    view.enable_annotation_mode(True)
    settle(qapp)
    assert screenshot_inwindow.widgets_above(player, vp) == [view.annotation_mode_label]
    player.toggle_controls()
    settle(qapp)
    assert screenshot_inwindow.widgets_above(player, vp) == [view.annotation_mode_label, player.overlayFrame]
    player.start_screenshot()
    settle(qapp)
    assert player._screenshot_frame is not None
    above = screenshot_inwindow.widgets_above(player, vp)
    assert view.zoom_label not in above and not view.zoom_label.isVisible()
    assert all(not w.isWindow() for w in above)
    assert above == [view.annotation_mode_label, player.overlayFrame]


class PaintCounter(QObject):
    def __init__(self):
        super().__init__()
        self.count = 0

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Paint:
            self.count += 1
        return False


def test_compose_never_paints_the_gl_viewport(player, vp, qapp):
    make_state(player, "badge")
    settle(qapp)
    picture = vp.grab().toImage()
    reads = []

    def read(viewport):
        reads.append(viewport)
        return picture

    counter = PaintCounter()
    vp.installEventFilter(counter)
    try:
        screenshot_inwindow.compose_window(player, vp, read=read)
    finally:
        vp.removeEventFilter(counter)
    assert counter.count == 0
    assert reads == [vp]


def test_compose_without_gl_viewport_renders_everything(player, vp, qapp):
    make_state(player, "badge")
    settle(qapp)
    truth = player.grab().toImage()
    assert max_diff(screenshot_inwindow.compose_window(player, None, read=fail_read), truth) <= 1


def across_left_edge(vp):
    """뷰포트 왼쪽 가장자리를 가로지르는 전역 사각형 — 반은 사이드바."""
    g = vp.mapToGlobal(QPoint(0, 0))
    return (g.x() - 40, g.y() + 10, 80, 60)


def test_window_picture_crops_rect_across_viewport_edge(player, vp, qapp, monkeypatch):
    monkeypatch.setattr(screenshot_inwindow, "QOpenGLWidget", QWidget)   # raster 뷰포트를 GL로 다룸 → 읽기 길
    reads = []

    def read(viewport):
        reads.append(viewport)
        return grab_read(viewport)

    rect = across_left_edge(vp)
    truth = player.grab().toImage()
    image = screenshot_inwindow.window_picture(player, vp, rect, read=read)
    assert (image.width(), image.height()) == sr.pixel_size(rect, 1.0)
    assert image.devicePixelRatio() == player.devicePixelRatioF()
    local = sr.local_pixel_rect(player.geometry().getRect(), rect, 1.0)
    assert max_diff(image, truth.copy(QRect(*local))) <= 1
    assert reads == [vp]


def test_window_picture_of_transparent_fbo_is_opaque(player, vp, qapp, monkeypatch):
    """FBO 알파가 0인 뷰포트(설정 끔·색 실패·혼합 와이프의 4444 — 리뷰 I-1)도 창 그림은 화면처럼 불투명하고 색 그대로.
    진짜 read_viewport를 가짜 FBO로 거쳐 합치기까지 봄."""
    monkeypatch.setattr(screenshot_inwindow, "QOpenGLWidget", QWidget)   # raster 뷰포트를 GL로 다룸 → 읽기 길
    monkeypatch.setattr(screenshot_inwindow, "QOpenGLFramebufferObject", alpha_fbo(0x001E140A))

    def read(viewport):
        fake = FakeViewport([], size=(viewport.width(), viewport.height()), dpr=viewport.devicePixelRatioF())
        return screenshot_inwindow.read_viewport(fake, bind=fake_gl([]))

    g = vp.mapToGlobal(QPoint(0, 0))
    image = screenshot_inwindow.window_picture(player, vp, (g.x() + 10, g.y() + 10, 80, 60), read=read)
    assert not player_screenshot._fully_transparent(image)
    pixels = as_array(image)
    assert (pixels[..., 3] == 255).all()
    assert (pixels[..., :3] == (0x0A, 0x14, 0x1E)).all()


def test_window_picture_raster_viewport_skips_readback(player, vp, qapp):
    rect = across_left_edge(vp)
    truth = player.grab().toImage()
    image = screenshot_inwindow.window_picture(player, vp, rect, read=fail_read)
    local = sr.local_pixel_rect(player.geometry().getRect(), rect, 1.0)
    assert max_diff(image, truth.copy(QRect(*local))) <= 1


# ------------------------------------------------------------------ 복사 길 (Mac 창 안 — 틀을 숨기지 않음)

def test_in_window_copy_never_hides_the_frame(player, qapp, monkeypatch):
    """Mac + 창 안: 앱이 그리므로 틀 창을 숨기지 않고 찍기 타이머 0 — 찍는 동안 틀 창은 한 번도 숨지 않고, 끝나면 그대로 열린 채."""
    from PyQt5.QtCore import Qt
    from tests.test_screenshot_capture import active_overlay, platform_sys, press_key, wait_until
    monkeypatch.setattr(player_screenshot, "sys", platform_sys("darwin"))
    player.start_screenshot()
    frame = player._screenshot_frame
    geo = player.geometry()
    frame._rect = (geo.left() + 60, geo.top() + 60, 120, 90)
    assert player._screenshot_in_window(frame.spec, frame.rect)
    hidden = []
    frame.hide_overlays = lambda: hidden.append("hide_overlays")
    frame.fade_overlays = lambda: hidden.append("fade_overlays")
    seen = []

    def render(window, viewport, rect):
        seen.append([o.isVisible() and o.windowOpacity() == 1.0 for o in frame.overlays])
        image = QImage(rect[2], rect[3], QImage.Format_RGB32)
        image.fill(0xFF1E78C8)
        return image

    player._screenshot_render = render
    press_key(active_overlay(frame), Qt.Key_Return)
    assert player._screenshot_timer.isActive() and player._screenshot_timer.interval() == 0
    assert all(o.isVisible() for o in frame.overlays)
    assert wait_until(lambda: player._screenshot_pending is None and not frame.is_busy)
    assert seen == [[True] * len(frame.overlays)] and hidden == []
    assert player._screenshot_frame is frame and not frame.is_away and active_overlay(frame).isVisible()
    image = QApplication.clipboard().image()
    assert (image.width(), image.height()) == (120, 90)
