"""Mac 창 안 스크린샷 — 앱이 직접 그림 (screenshot_inwindow).

GL 읽기(read_viewport)는 offscreen에 GL이 없어 가짜 뷰포트·가짜 GL 함수·가짜 FBO로 차례와 값을 봄 — 진짜 화면 대조는 Mac 눈 확인 몫.
"""

from types import SimpleNamespace

import pytest
from PyQt5.QtGui import QImage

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
    def __init__(self, log, context=True):
        self.log = log
        self._context = object() if context else None

    def width(self):
        return 300

    def height(self):
        return 200

    def devicePixelRatioF(self):
        return 2.0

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


def test_read_viewport_discards_alpha_without_converting(monkeypatch, qapp):
    class AlphaFBO:
        def __init__(self, w, h):
            self.size = (w, h)

        def handle(self):
            return 9

        def toImage(self):
            image = QImage(self.size[0], self.size[1], QImage.Format_ARGB32_Premultiplied)
            image.fill(0xFF000000)
            bits = image.bits()
            bits.setsize(image.byteCount())
            bits[0:4] = bytes((10, 20, 30, 0))       # 리틀 엔디언 (B, G, R, A) — 알파 0, premultiplied로는 잘못된 값
            return image

    monkeypatch.setattr(screenshot_inwindow, "QOpenGLFramebufferObject", AlphaFBO)
    log = []
    image = screenshot_inwindow.read_viewport(FakeViewport(log), bind=fake_gl(log))
    assert image.pixel(0, 0) == 0xFF1E140A       # RGB 바이트 그대로, 알파만 불투명 (premultiplied 풀기 없음)
