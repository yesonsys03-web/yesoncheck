# -*- coding: utf-8 -*-
"""(Mac) 앱 창 안 스크린샷을 앱이 직접 그림 — macOS 화면 찍기(QScreen.grabWindow)를 부르지 않아 macOS 물음이 없음.

왜: 창 안 복사도 grabWindow를 거치면 macOS가 권한이 없을 때 '기록하려 함', 있을 때 '시스템 개인 창 선택기 우회'를 주기적으로 물음
(사용자 12-16 "사용자들은 이런 팝업창 뜨지 않는게 좋아"). 창 밖(다른 앱·바탕화면)은 macOS가 권한을 강제하므로 지금 길 그대로.

read_viewport: GL 뷰포트(QOpenGLWidget)가 마지막으로 그린 그림을 다시 그리지 않고 읽음 — 뷰포트의 MSAA FBO를 단일 샘플 FBO로 blit한 뒤
toImage. 읽은 알파는 버림(RGB32로 다시 해석 — 변환 아님): 4444의 알파가 FBO에 남아도 화면은 뷰포트를 불투명으로 보이므로.
"""

from PyQt5.QtGui import QImage, QOpenGLFramebufferObject

from yesoncheck import gl_bindings
from yesoncheck import screenshot_rules as sr
from yesoncheck.gl_bindings import GLBindingError


def read_viewport(viewport, bind=gl_bindings.bind_readback) -> QImage:
    """GL 뷰포트의 마지막 그림 — 크기는 뷰포트 × 배율(qRound), Format_RGB32, devicePixelRatio = 뷰포트 배율.

    차례: makeCurrent → (남은 GL 오류 확인) → 읽기 = 뷰포트 FBO·쓰기 = 새 FBO → blit → 두 바인딩을 뷰포트 FBO로 되돌림 → 오류 확인 →
    toImage(Qt가 바인딩을 바꿈) → 뷰포트 FBO를 다시 묶음 → 오류 확인 → FBO 지움(컨텍스트가 current일 때) → doneCurrent(실패해도).
    컨텍스트가 없거나 GL 오류면 GLBindingError — 화면 찍기로 넘어가지 않음(부른 쪽이 알림)."""
    dpr = viewport.devicePixelRatioF()
    w, h = sr.pixel_size((0, 0, viewport.width(), viewport.height()), dpr)
    context = viewport.context()
    if context is None:
        raise GLBindingError("GL 뷰포트에 컨텍스트가 없어 그림을 읽지 못했습니다 (창이 아직 그려지지 않음)")
    viewport.makeCurrent()
    try:
        fns = bind(context)
        fns.check_error("스크린샷 읽기 전(남은 오류)")
        source = viewport.defaultFramebufferObject()
        target = QOpenGLFramebufferObject(w, h)
        try:
            fns.glBindFramebuffer(gl_bindings.GL_READ_FRAMEBUFFER, source)
            fns.glBindFramebuffer(gl_bindings.GL_DRAW_FRAMEBUFFER, target.handle())
            fns.glBlitFramebuffer(0, 0, w, h, 0, 0, w, h, gl_bindings.GL_COLOR_BUFFER_BIT, gl_bindings.GL_NEAREST)
            fns.glBindFramebuffer(gl_bindings.GL_READ_FRAMEBUFFER, source)
            fns.glBindFramebuffer(gl_bindings.GL_DRAW_FRAMEBUFFER, source)
            fns.check_error("스크린샷 읽기(blit)")
            image = target.toImage()
            fns.glBindFramebuffer(gl_bindings.GL_FRAMEBUFFER, source)
            fns.check_error("스크린샷 읽기(toImage 뒤)")
        finally:
            del target          # 컨텍스트가 current일 때 GL 자원을 놓음
    finally:
        viewport.doneCurrent()
    if image.isNull() or not image.reinterpretAsFormat(QImage.Format_RGB32):
        raise GLBindingError(f"읽은 그림을 RGB32로 쓰지 못했습니다 — 형식 {image.format()}, 크기 {image.width()}×{image.height()}")
    image.setDevicePixelRatio(dpr)
    return image
