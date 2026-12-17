# -*- coding: utf-8 -*-
"""진단 끌기 변형(screenshot_drag.diag_variant_mime) — 변형별 형식, 파일 이름 형식의 바이트, 돌아가는 순서, 소스 실행은 drag_mime 그대로."""

import pytest
from PyQt5.QtGui import QImage

from yesoncheck import screenshot_drag, screenshot_files

IMG = QImage(8, 6, QImage.Format_RGB32)
PATH = "C:\\temp\\a 한글.jpg"
OWN = screenshot_files.OWN_DRAG_FORMAT


@pytest.fixture
def qapp_gui(qapp):
    return qapp


def formats(n):
    mime, label = screenshot_drag.diag_variant_mime(n, IMG, PATH)
    return mime, label, set(mime.formats())


def test_variant_formats(qapp_gui):
    m1, l1, f1 = formats(1)
    assert l1 == "지금 그대로" and m1.hasImage() and m1.hasUrls() and OWN in f1
    m2, l2, f2 = formats(2)
    assert l2 == "그림 없음" and not m2.hasImage() and m2.hasUrls() and OWN in f2
    m3, l3, f3 = formats(3)
    assert l3 == "표지 없음" and m3.hasImage() and m3.hasUrls() and OWN not in f3
    m4, l4, f4 = formats(4)
    assert l4 == "파일 이름만" and not m4.hasImage() and not m4.hasUrls()
    assert f4 == {screenshot_drag.FILENAMEW_FORMAT, OWN}
    m5, l5, f5 = formats(5)
    assert l5 == "그림만" and m5.hasImage() and not m5.hasUrls() and OWN in f5


def test_variant_4_payload_is_utf16_path_with_nul(qapp_gui):
    mime, _ = screenshot_drag.diag_variant_mime(4, IMG, PATH)
    assert bytes(mime.data(screenshot_drag.FILENAMEW_FORMAT)) == (PATH + "\0").encode("utf-16-le")


def test_bad_variant_number_raises(qapp_gui):
    for n in (0, 6):
        with pytest.raises(ValueError):
            screenshot_drag.diag_variant_mime(n, IMG, PATH)


def test_cycle_order(monkeypatch):
    monkeypatch.setattr(screenshot_drag, "_diag_next", [1])
    assert [screenshot_drag.diag_take_next() for _ in range(7)] == [1, 2, 3, 4, 5, 1, 2]


def test_source_run_is_not_diag():
    assert screenshot_drag.diag_active() is False


def test_non_frozen_drag_uses_drag_mime_unchanged(monkeypatch, qapp_gui):
    """소스 실행(frozen 아님)은 진단을 안 거치고 drag_mime을 그대로 씀 — 순서 번호도 안 움직임."""
    monkeypatch.setattr(screenshot_drag, "_diag_next", [1])
    monkeypatch.setattr(screenshot_drag.sys, "platform", "win32")
    assert screenshot_drag.diag_active() is False       # frozen 아님
    mime = screenshot_drag.drag_mime(IMG, PATH)
    assert mime.hasImage() and mime.hasUrls() and OWN in mime.formats()
    assert screenshot_drag._diag_next == [1]
