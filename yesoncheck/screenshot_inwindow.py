# -*- coding: utf-8 -*-
"""(Mac) 앱 창 안 스크린샷을 앱이 직접 그림 — macOS 화면 찍기(QScreen.grabWindow)를 부르지 않아 macOS 물음이 없음.

왜: 창 안 복사도 grabWindow를 거치면 macOS가 권한이 없을 때 '기록하려 함', 있을 때 '시스템 개인 창 선택기 우회'를 주기적으로 물음
(사용자 12-16 "사용자들은 이런 팝업창 뜨지 않는게 좋아"). 창 밖(다른 앱·바탕화면)은 macOS가 권한을 강제하므로 지금 길 그대로.

read_viewport: GL 뷰포트(QOpenGLWidget)가 마지막으로 그린 그림을 다시 그리지 않고 읽음 — 뷰포트의 MSAA FBO를 단일 샘플 FBO로 blit한 뒤
toImage. 읽은 알파는 버림 — 넷째 바이트를 0xFF로 채운 RGB32(RGB는 그대로, premultiplied 풀기 없음): 색 셰이더 없이 그린 4444는
FBO에 알파가 남지만 화면은 뷰포트를 불투명으로 보이므로.

compose_window 차례(12-16 스파이크 — 이 Mac 실화면과 창 안 최대 차 1~2):
  ① 창을 뷰포트 자리만 뺀 영역으로 render ② 그 자리에 read_viewport의 그림 ③ 뷰포트 위에 겹친 위젯(widgets_above)의
  뷰포트 안 부분만 다시 render(DrawChildren만).
두 금지:
  - GL 뷰포트를 render·grab으로 그리게 하지 말 것 — 뷰포트 FBO가 검게 되어 그 뒤 읽기가 검정(스파이크 첫 실행).
    그래서 ①은 뷰포트 자리를 뺀 영역이고, 읽기는 그리기 없이 마지막 그림만.
  - 겹친 위젯을 grab()이나 기본 플래그 render로 그리지 말 것 — 뿌리 위젯으로 팔레트 배경(시트의 배경)을 한 번 더 칠해 반투명
    라벨이 두 겹(배지 빨강 198 대 화면 183, V 모드 틀 11 대 52). DrawChildren만 주면 맞음.
한계: 창 테두리·둥근 모서리(창 밖 장식)는 창 그림에 없음 — 영역은 창 안(client)만이라 해당 없음. 별도 창(Qt.Tool·ToolTip 등 —
스크린샷 틀, 호버 썸네일)은 render에 들어가지 않음: 틀은 찍을 때 숨기고, 호버 창은 화면 찍기에서도 숨긴 뒤 찍음.
"""

from typing import List, Optional

from PyQt5.QtCore import QPoint, QRect
from PyQt5.QtGui import QImage, QOpenGLFramebufferObject, QPainter, QRegion
from PyQt5.QtWidgets import QOpenGLWidget, QWidget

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
    # 다시 해석만 하면 넷째 바이트(FBO 알파)가 메모리에 남고, RGB32를 ARGB 그림에 그리면 Qt가 바이트째 복사해 합친 그림이
    # 반투명·투명이 됨(리뷰 I-1 — 색 셰이더 없이 그린 4444: 설정 끔·색 실패·혼합 와이프). ARGB로 바꾸면 Qt가 넷째 바이트를 0xFF로
    # 채우고 RGB는 그대로 — 그것을 다시 RGB32로 해석해 Qt가 바라는 0xFFRRGGBB로 둠. convertToFormat(RGB32)는 같은 형식이라 아무것도 안 함.
    image = image.convertToFormat(QImage.Format_ARGB32_Premultiplied)
    if not image.reinterpretAsFormat(QImage.Format_RGB32):
        raise GLBindingError(f"불투명으로 바꾼 그림을 RGB32로 쓰지 못했습니다 — 형식 {image.format()}")
    image.setDevicePixelRatio(dpr)
    return image


def _rect_in_window(widget: QWidget, window: QWidget) -> QRect:
    return QRect(widget.mapTo(window, QPoint(0, 0)), widget.size())


def widgets_above(window: QWidget, viewport: QWidget) -> List[QWidget]:
    """뷰포트 위에 그려지는 위젯 — 뷰포트에서 창까지 올라가며 각 조상(과 뷰포트) 뒤에 쌓인 형제 중 보이고 뷰포트와 겹치는 것.
    안쪽 조상의 형제가 먼저(그리는 차례). 별도 창(isWindow — 스크린샷 틀·툴팁 창)은 뺌."""
    area = _rect_in_window(viewport, window)
    found = []
    node = viewport
    while node is not window:
        parent = node.parentWidget()
        if parent is None:
            raise ValueError("뷰포트가 이 창 안에 있지 않습니다")
        siblings = [c for c in parent.children() if isinstance(c, QWidget) and not c.isWindow()]
        for sibling in siblings[siblings.index(node) + 1:]:
            if sibling.isVisible() and _rect_in_window(sibling, window).intersects(area):
                found.append(sibling)
        node = parent
    return found


def compose_window(window: QWidget, gl_viewport: Optional[QWidget], read=read_viewport) -> QImage:
    """창 전체(창 안) 그림 — 크기 창 × 배율, Format_ARGB32_Premultiplied, devicePixelRatio = 창 배율.
    gl_viewport가 None이면 창을 그대로 render(뷰포트도 Qt가 그림 — raster). 차례·금지는 모듈 설명."""
    dpr = window.devicePixelRatioF()
    w, h = sr.pixel_size((0, 0, window.width(), window.height()), dpr)
    image = QImage(w, h, QImage.Format_ARGB32_Premultiplied)
    image.fill(0)
    image.setDevicePixelRatio(dpr)
    painter = QPainter(image)
    try:
        if gl_viewport is None:
            window.render(painter)
        else:
            area = _rect_in_window(gl_viewport, window)
            region = QRegion(window.rect()) - QRegion(area)
            if not region.isEmpty():
                # Qt는 영역 테두리의 왼쪽 위를 targetOffset에 놓음 — 그래서 같은 자리에 그려짐
                window.render(painter, region.boundingRect().topLeft(), region)
            painter.drawImage(area.topLeft(), read(gl_viewport))
            for widget in widgets_above(window, gl_viewport):
                part = widget.rect() & QRect(widget.mapFrom(window, area.topLeft()), area.size())
                widget.render(painter, widget.mapTo(window, part.topLeft()), QRegion(part),
                              QWidget.RenderFlags(QWidget.DrawChildren))
    finally:
        painter.end()
    return image


def window_picture(window: QWidget, viewport: QWidget, rect, read=read_viewport) -> QImage:
    """전역 사각형 rect(창 안)의 그림 — 크기 rect × 배율, devicePixelRatio = 창 배율. 뷰포트가 QOpenGLWidget일 때만 읽음."""
    gl = viewport if isinstance(viewport, QOpenGLWidget) else None
    dpr = window.devicePixelRatioF()
    whole = compose_window(window, gl, read=read)
    image = whole.copy(QRect(*sr.local_pixel_rect(window.geometry().getRect(), rect, dpr)))
    image.setDevicePixelRatio(dpr)
    return image
