#!/usr/bin/env python3
"""사용법 매뉴얼(Help → 사용법)의 스크린샷 만들기 — 개발 도구 (앱에 들어가지 않음).

사용: ~/coding/p310_tf/bin/python tools/make_manual_screenshots.py [--out yesoncheck/manual_images] [--language ko|en ...] [--shot 이름 ...]

- 진짜 VideoPlayer를 화면 없이(offscreen, 2배 배율) 띄워 정해진 상태를 만들고 widget.grab()으로 찍음. 샷마다·언어마다 자식
  프로세스 하나(앞 샷의 상태가 뒤 샷에 섞이지 않게). 화면이 바뀌면(단추·메뉴·모양) 이 도구를 다시 돌려 그림을 새로 만듦.
- **두 언어**(UI 개편 PR 4): 한국어·English 화면으로 각각 찍어 `<out>/<언어>/<샷>.png` — 화면 언어는 자식의 환경 변수
  YESONCHECK_LANGUAGE로 정함(기계의 OS 언어에 기대지 않음). 위젯은 **이름(속성)으로만** 찾음 — 화면 글자로 찾으면 English에서
  못 찾음. 번호 표지의 자리도 위젯의 자리에서 계산(고정 픽셀 오프셋을 쓰면 영문 글자 폭에서 어긋남).
- **그림에 실제 작품이 들어가지 않게**: HOME·공유 설정·창 기록을 샷마다 임시 폴더로 격리(ci/screenshot_check.py와 같은 환경 —
  북마크·작품 경로·NAS를 읽지 않음)하고, 영상은 tools/manual_media.py가 직접 그린 합성 그림만 씀(저장소가 공개).
- 번호 표지는 위젯 자리에서 계산해 그림 위에 그림 — 번호의 뜻은 yesoncheck/manual_content.py의 그림 설명과 짝(번호를 바꾸면
  그쪽도 함께).
- 메뉴·호버 창·대화 상자처럼 창 밖에 뜨는 것은 따로 찍어 창 그림 위에 얹음(화면 없이는 한 장에 함께 찍히지 않음).
"""
import argparse
import contextlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
from collections import namedtuple

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.abspath(__file__)
sys.path.insert(0, os.path.join(ROOT, "ci"))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import manual_media  # noqa: E402
import screenshot_check as sc  # noqa: E402 — 격리 환경·정착·뒤 스레드 기다림을 그대로 씀

REAL_SCREEN = (1920, 1040)  # 창을 만드는 동안 알려 줄 화면 작업 영역 (real_screen_size)
SCALE = 2  # 2배로 찍음 (레티나에서 또렷하게) — 그림의 논리 크기는 창 크기 그대로
WINDOW = (1360, 880)
BADGE_COLOR = "#ff2d6f"
BADGE_RADIUS = 12
BAND_GAP = 10  # anchor "bo": 위젯 아래 끝과 표지 사이
GUTTER_COLOR = "#232323"  # 어두운 테마의 창 배경 (main_window_styles)
GUTTER = 40
WORK_PREFIX = "yc_manual_"  # 작업 폴더 /tmp/yc_manual_…
MEDIA_LINK = "/tmp/MyShow"  # 창에 보이는 경로(미디어 정보·주석 저장 자리)가 임시 폴더 이름 없이 /tmp/MyShow/… 가 되게 거는 링크
SHOT_TIMEOUT_S = 300
LANGUAGES = ("ko", "en")  # 매뉴얼의 두 언어 (manual_html.IMAGE_LANGUAGES와 같음 — 시험이 지킴)
# 주석 샷에 그려 넣는 글자 주석 — 사용자가 친 글이라 그 언어로 (English 그림에 한글 주석이 보이지 않게)
ANNOTATION_TEXTS = {"ko": "지붕 색 확인", "en": "Check roof color"}

Callout = namedtuple("Callout", "number rect anchor outline", defaults=("l", False))


# ---------------------------------------------------------------- 그림 도구 (자식)


def widget_rect(window, widget):
    from PyQt5.QtCore import QPoint, QRect

    return QRect(widget.mapTo(window, QPoint(0, 0)), widget.size())


def union(window, *widgets):
    rect = widget_rect(window, widgets[0])
    for widget in widgets[1:]:
        rect = rect.united(widget_rect(window, widget))
    return rect


def ancestor(widget, cls):
    parent = widget.parentWidget()
    while parent is not None and not isinstance(parent, cls):
        parent = parent.parentWidget()
    sc.require(parent is not None, f"{cls.__name__} 조상을 찾지 못함: {widget}")
    return parent


def logical_size(image):
    ratio = image.devicePixelRatio()
    return image.width() / ratio, image.height() / ratio


def anchor_point(rect, anchor):
    points = {
        "tl": (rect.left(), rect.top()), "tr": (rect.right(), rect.top()), "t": (rect.center().x(), rect.top()),
        "l": (rect.left(), rect.center().y()), "r": (rect.right(), rect.center().y()),
        "c": (rect.center().x(), rect.center().y()), "bl": (rect.left(), rect.bottom()),
        "b": (rect.center().x(), rect.bottom()), "br": (rect.right(), rect.bottom()),
        "lo": (rect.left() - BADGE_RADIUS - 3, rect.center().y()),  # 왼쪽 바깥
        "ro": (rect.right() + BADGE_RADIUS + 4, rect.center().y()),  # 오른쪽 바깥
        "li": (rect.left() + BADGE_RADIUS + 6, rect.center().y()),  # 왼쪽 안 (가운데 높이)
        "tli": (rect.left() + BADGE_RADIUS + 6, rect.top() + BADGE_RADIUS + 6),  # 왼쪽 위 안
        "bo": (rect.center().x(), rect.bottom() + BADGE_RADIUS + BAND_GAP),  # 아래 바깥 — 아래 띠(band)에, 위젯까지 선
    }
    return points[anchor]


def draw_callouts(image, callouts, gutter=0):
    """번호 표지를 그림. anchor "g"는 왼쪽 여백(gutter) 가운데에 두고 위젯 왼쪽 끝까지 가는 선을 그음."""
    from PyQt5.QtCore import QPointF, QRectF, Qt
    from PyQt5.QtGui import QColor, QFont, QPainter, QPen

    width, height = logical_size(image)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setRenderHint(QPainter.TextAntialiasing)
    font = QFont("Helvetica Neue")
    font.setPixelSize(15)
    font.setBold(True)
    painter.setFont(font)
    for callout in callouts:
        rect = QRectF(callout.rect)
        if callout.outline:
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor(BADGE_COLOR), 2))
            painter.drawRoundedRect(rect.adjusted(-2, -2, 2, 2), 6, 6)
    for callout in callouts:  # 표지는 테두리 위에
        if callout.anchor == "g":
            sc.require(gutter > 0, "anchor 'g'는 여백(gutter)이 있어야 함")
            x, y = gutter / 2, QRectF(callout.rect).center().y()
            painter.setPen(QPen(QColor(BADGE_COLOR), 1.5))
            painter.drawLine(QPointF(x, y), QPointF(callout.rect.left() + 3, y))
        else:
            x, y = anchor_point(QRectF(callout.rect), callout.anchor)
            if callout.anchor == "bo":  # 아래 띠의 표지에서 위젯 아래 끝까지 선
                painter.setPen(QPen(QColor(BADGE_COLOR), 1.5))
                painter.drawLine(QPointF(x, callout.rect.bottom() + 2), QPointF(x, y - BADGE_RADIUS))
        x = min(max(x, BADGE_RADIUS + 2), width - BADGE_RADIUS - 2)
        y = min(max(y, BADGE_RADIUS + 2), height - BADGE_RADIUS - 2)
        painter.setPen(QPen(QColor("white"), 2))
        painter.setBrush(QColor(BADGE_COLOR))
        painter.drawEllipse(QPointF(x, y), BADGE_RADIUS, BADGE_RADIUS)
        painter.setPen(QColor("white"))
        painter.drawText(QRectF(x - BADGE_RADIUS, y - BADGE_RADIUS, 2 * BADGE_RADIUS, 2 * BADGE_RADIUS),
                         Qt.AlignCenter, str(callout.number))
    painter.end()


def paste(image, overlay, x, y, shadow=True):
    """overlay(따로 찍은 메뉴·호버 창)를 image의 논리 좌표 (x, y)에 얹음."""
    from PyQt5.QtCore import QPointF, QRectF, Qt
    from PyQt5.QtGui import QColor, QPainter

    width, height = logical_size(overlay)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.Antialiasing)
    if shadow:
        painter.setPen(Qt.NoPen)
        for spread, alpha in ((10, 18), (6, 30), (3, 46)):
            painter.setBrush(QColor(0, 0, 0, alpha))
            painter.drawRoundedRect(QRectF(x - spread, y - spread + 4, width + 2 * spread, height + 2 * spread), 8, 8)
    painter.drawImage(QPointF(x, y), overlay)
    painter.end()


def draw_cursor(image, x, y):
    """마우스 화살표 (화면 없이 찍으면 커서가 없어서 그려 넣음)."""
    from PyQt5.QtCore import QPointF
    from PyQt5.QtGui import QColor, QPainter, QPen, QPolygonF

    shape = [(0, 0), (0, 17), (4.5, 13), (7.5, 20), (10, 19), (7, 12), (12.5, 12)]
    painter = QPainter(image)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(QPen(QColor("white"), 1.4))
    painter.setBrush(QColor("black"))
    painter.drawPolygon(QPolygonF([QPointF(x + dx, y + dy) for dx, dy in shape]))
    painter.end()


def crop(image, rect, pad=12):
    from PyQt5.QtCore import QRect

    ratio = image.devicePixelRatio()
    width, height = logical_size(image)
    left, top = max(0, rect.left() - pad), max(0, rect.top() - pad)
    right, bottom = min(width, rect.right() + 1 + pad), min(height, rect.bottom() + 1 + pad)
    cut = image.copy(QRect(int(left * ratio), int(top * ratio), int((right - left) * ratio), int((bottom - top) * ratio)))
    cut.setDevicePixelRatio(ratio)
    return cut, (left, top)


def add_band(image, band):
    """아래에 번호 표지를 둘 빈 띠(창 배경색)를 붙임 — 줄이 좁아 표지를 위젯 위에 얹으면 가리는 그림(재생 줄)."""
    from PyQt5.QtCore import QPointF
    from PyQt5.QtGui import QColor, QImage, QPainter

    ratio = image.devicePixelRatio()
    tall = QImage(image.width(), image.height() + int(band * ratio), QImage.Format_ARGB32_Premultiplied)
    tall.setDevicePixelRatio(ratio)
    tall.fill(QColor(GUTTER_COLOR))
    painter = QPainter(tall)
    painter.drawImage(QPointF(0, 0), image)
    painter.end()
    return tall


def add_gutter(image, gutter):
    """왼쪽에 번호 표지를 둘 빈 여백(창 배경색)을 붙임."""
    from PyQt5.QtCore import QPointF
    from PyQt5.QtGui import QColor, QImage, QPainter

    ratio = image.devicePixelRatio()
    wide = QImage(image.width() + int(gutter * ratio), image.height(), QImage.Format_ARGB32_Premultiplied)
    wide.setDevicePixelRatio(ratio)
    wide.fill(QColor(GUTTER_COLOR))
    painter = QPainter(wide)
    painter.drawImage(QPointF(gutter, 0), image)
    painter.end()
    return wide


@contextlib.contextmanager
def real_screen_size():
    """창을 만드는 동안 화면 작업 영역을 실제 모니터 크기로 알림. 화면 없는 화면은 800×600(2배 배율이면 논리 400×300)이라
    처음 창이 최소 크기로 뜨는데, 가운데 열의 처음 폭은 처음 창에 자리가 있을 때만 단추 쌍이 한 줄에 들어가는 폭으로 넓어짐
    (player_base.apply_startup_geometry) — 그대로 찍으면 사용자가 실제로 보는 것과 다른 배치로 나옴(사이드바의 처음 폭 등)."""
    from PyQt5.QtCore import QRect
    from PyQt5.QtWidgets import QApplication

    original = QApplication.primaryScreen
    screen = original()

    class RealSizedScreen:
        def availableGeometry(self):
            return QRect(0, 0, *REAL_SCREEN)

        def __getattr__(self, name):
            return getattr(screen, name)

    QApplication.primaryScreen = staticmethod(lambda: RealSizedScreen())
    try:
        yield
    finally:
        QApplication.primaryScreen = original



def check_window_language(player, language):
    """이 샷의 언어로 그린 창인지 (Review Focus — English 그림에 한국어 메인 창 글자가 남지 않게). 언어 값만이 아니라 창에 보이는
    글자를 봄 — 언어보다 먼저 만든 창은 언어 값이 맞아도 옛 글자를 그림. 견주는 위젯은 두 언어에서 글이 다른 것만('File'은 같음)."""
    from yesoncheck import ui_text

    sc.require(ui_text.language() == language, f"화면 언어가 {ui_text.language()} (기대 {language})")
    for shown, key in ((player.menu_actions["menu.file.open_a"].text(), "menu.file.open_a"),
                       (player.openFolderButton.text(), "sidebar.open_folder")):
        sc.require(shown == ui_text.text(key), f"창의 글자 {shown!r}가 이 언어({language})의 {key} 글 {ui_text.text(key)!r}이 아님")

class Stage:
    """샷 함수에 건네는 도구: 합성 영상 경로, 창 만들기, 정착한 그림 찍기, 저장."""

    def __init__(self, app, work, out, language):
        self.app = app
        self.work = work
        self.out = out  # <out>/<언어>/
        self.language = language
        self.cleanups = []
        self.saved = []

    def media(self, *parts):
        return os.path.join(MEDIA_LINK, *parts)

    def pump(self, seconds=0.3):
        sc.pump(self.app, seconds)

    def player(self, size=WINDOW):
        from yesoncheck.main_window import VideoPlayer

        from yesoncheck import ui_text

        with real_screen_size():
            player = VideoPlayer()
        player.resize(*size)
        player.show()
        self.cleanups.append(player.close)
        self.pump()
        check_window_language(player, self.language)
        return player

    def open_job(self, player, row=0, frame=18):
        """EP101 폴더를 불러와(영상 7개 + 시퀀스 3개) row번째 영상을 A에 열고 frame번째 장으로."""
        player.load_videos_from_folder(self.media("EP101"))
        player.sidebar.clearSelection()
        item = player.sidebar.item(row)
        player.sidebar.setCurrentItem(item)
        sc.require(player.open_file("A", item.toolTip()), f"영상을 열지 못함: {item.text()}")
        player.seek_to_frame(frame)
        self.pump()

    def grab(self, widget):
        sc.wait_for_background(self.app, "샷을 만든 뒤")
        image, _info = sc.settle(self.app, widget)
        return image

    def save(self, name, image, callouts=(), crop_to=None, pad=12, gutter=0, band=0):
        left = top = 0
        if crop_to is not None:
            image, (left, top) = crop(image, crop_to, pad)
        if gutter:
            image = add_gutter(image, gutter)
            left -= gutter
        if band:
            image = add_band(image, band)
        draw_callouts(image, [c._replace(rect=c.rect.translated(-int(left), -int(top))) for c in callouts], gutter)
        path = os.path.join(self.out, f"{name}.png")
        sc.require(image.save(path, "PNG"), f"PNG를 저장하지 못함: {path}")
        self.saved.append({"name": name, "size": [image.width(), image.height()]})

    def capture_menu(self, trigger):
        """trigger()가 띄우는 QMenu를 진짜로 띄우지 않고 찍음 → (그림, 화면 좌표의 자리)."""
        from PyQt5.QtGui import QCursor
        from PyQt5.QtWidgets import QMenu

        captured = {}
        original = QMenu.exec_

        def fake_exec(menu, *args):
            menu.popup(args[0] if args else QCursor.pos())
            self.pump(0.4)
            captured["image"] = menu.grab().toImage()
            captured["pos"] = menu.pos()
            menu.close()
            return None

        QMenu.exec_ = fake_exec
        try:
            trigger()
        finally:
            QMenu.exec_ = original
        sc.require("image" in captured, "메뉴가 뜨지 않음")
        return captured["image"], captured["pos"]

    def capture_dialog(self, cls, trigger, size=None):
        """trigger()가 exec_()로 띄우는 대화 상자(cls)를 띄우지 않고 찍음 → 그림."""
        captured = {}
        original = cls.exec_

        def fake_exec(dialog, *args):
            if size is not None:
                dialog.resize(*size)
            dialog.show()
            self.pump(0.6)
            captured["image"] = dialog.grab().toImage()
            dialog.close()
            return 0

        cls.exec_ = fake_exec
        try:
            trigger()
        finally:
            cls.exec_ = original
        sc.require("image" in captured, f"{cls.__name__}이 뜨지 않음")
        return captured["image"]


# ---------------------------------------------------------------- 샷


def sidebar_column(player):
    """사이드바 열 전체 (스플리터의 왼쪽 칸 — 작품 묶음부터 선택 재생 단추까지)."""
    return widget_rect(player, player.mainSplitter.widget(0))


def sidebar_crop(player, pad=6):
    """사이드바만 잘라 낼 자리 — 위는 칸의 위 끝에서(잘라 낼 때의 여백 pad만큼 내려서: 메뉴 막대의 글자 밑줄이 들어오지 않게)."""
    return sidebar_column(player).adjusted(0, pad, 0, 0)


def menu_action(player, title):
    """메뉴 막대에서 제목이 title인 메뉴의 항목 (제목은 두 언어에서 같은 영어 — '&Settings'·'&Help'·글자 표의 menu.*)."""
    found = [action for action in player.menuBar().actions() if action.menu() is not None and action.text() == title]
    sc.require(len(found) == 1, f"메뉴 {title!r}가 하나가 아님: {len(found)}")
    return found[0]


def menu_titles_rect(player):
    """메뉴 줄에서 글자가 있는 부분만 (File … Help)."""
    bar = player.menuBar()
    rect = bar.actionGeometry(bar.actions()[0])
    for action in bar.actions()[1:]:
        rect = rect.united(bar.actionGeometry(action))
    from PyQt5.QtCore import QRect

    return QRect(bar.mapTo(player, rect.topLeft()), rect.size())


def video_point(player, norm_x, norm_y):
    """영상 그림 위의 정규화 좌표 → 창 좌표."""
    from PyQt5.QtCore import QPointF

    view = player.videoWidget
    scene_rect = view.video_item.sceneBoundingRect()
    point = view.mapFromScene(QPointF(scene_rect.left() + norm_x * scene_rect.width(),
                                      scene_rect.top() + norm_y * scene_rect.height()))
    return view.viewport().mapTo(player, point)


def point_rect(point, half=1):
    from PyQt5.QtCore import QRect

    return QRect(point.x() - half, point.y() - half, 2 * half, 2 * half)


def shot_overview(st):
    player = st.player()
    st.open_job(player)
    player.show_tool_panel("annotation")
    st.pump()
    image = st.grab(player)
    st.save("overview", image, [
        Callout(1, menu_titles_rect(player), "ro", False),
        Callout(2, sidebar_column(player), "li", True),  # 위쪽은 메뉴 막대의 글자와 겹침 — 칸 안쪽에
        Callout(3, widget_rect(player, player.videoWidget), "tli", True),
        Callout(4, widget_rect(player, player.toolPanel), "li", True),
        Callout(5, widget_rect(player, player.positionScroll), "tl", True),
        Callout(6, widget_rect(player, player.transportBar), "tl", True),
    ])


def shot_sidebar(st):
    from yesoncheck import work_picker

    work_picker.remember_seen()  # 작품 묶음을 보임 — 작품 목록은 비어 있어 콤보에는 안내 항목만 (실제 작품 이름이 그림에 들어가지 않게)
    player = st.player()
    sc.require(player.workPickerGroup.isVisible(), "작품 묶음이 보이지 않음")
    st.open_job(player)
    image = st.grab(player)
    from PyQt5.QtCore import QRect

    rows = widget_rect(player, player.sidebar)
    st.save("sidebar", image, [
        Callout(1, widget_rect(player, player.workPickerGroup), "g"),
        # 한 줄의 단추 셋은 표지 하나 — 여백(gutter)의 표지는 줄마다 하나라 셋을 따로 달면 겹침
        Callout(2, union(player, player.openFolderButton, player.refreshListButton), "g"),
        Callout(3, union(player, player.listModeButton, player.thumbnailModeButton), "g"),
        Callout(4, union(player, player.sidebar_tabs.tabBar(), player.sidebar_sort_button), "g"),
        Callout(5, QRect(rows.left(), rows.top(), rows.width(), 110), "g"),
        Callout(6, widget_rect(player, player.sidebar_count_label), "g"),
        Callout(7, widget_rect(player, player.playlistButton), "g"),
    ], crop_to=sidebar_crop(player), pad=6, gutter=GUTTER)


def shot_thumbnails(st):
    player = st.player()
    st.open_job(player)
    player.switch_to_thumbnail_mode()
    image = st.grab(player)
    st.save("thumbnails", image, crop_to=sidebar_crop(player), pad=6)


def shot_mov_menu(st):
    pin_harmony_scene()
    player = st.player()
    st.open_job(player)
    player.sidebar.clearSelection()
    player.sidebar.item(1).setSelected(True)  # 하모니 줄은 하나만 골랐을 때 `▸` 줄 (여럿이면 꺼진 '하나만 고르세요')
    image = st.grab(player)
    item_rect = player.sidebar.visualItemRect(player.sidebar.item(1))
    click = item_rect.center()
    click.setX(item_rect.left() + 150)
    from PyQt5.QtGui import QCursor

    QCursor.setPos(player.sidebar.viewport().mapToGlobal(click))
    menu, _pos = st.capture_menu(lambda: player.show_sidebar_context_menu(click))
    at = player.sidebar.viewport().mapTo(player, click)
    paste(image, menu, at.x(), at.y())
    draw_cursor(image, at.x() - 2, at.y() - 2)
    from PyQt5.QtCore import QRect

    width, height = logical_size(menu)
    st.save("mov_menu", image, crop_to=sidebar_crop(player).united(QRect(at.x(), at.y(), int(width) + 14, int(height))), pad=6)


def pin_scene_versions():
    """씬 버전 읽기를 합성 결과로 바꿈 — 진짜 dbu·데이터베이스를 부르지 않음 (버전 이름은 지어낸 것)."""
    from yesoncheck import harmony_scene

    versions = harmony_scene.SceneVersions(
        versions=(harmony_scene.SceneVersion(3, "take_c"), harmony_scene.SceneVersion(2, "take_b"), harmony_scene.SceneVersion(1, "")),
        current=3, commands=((), ()), seconds=0.0)
    harmony_scene.db_root = lambda platform=None, **kwargs: "/synthetic/db"
    harmony_scene.read_scene_versions = lambda dbu, root, ref, runner=None, clock=None: versions


def shot_harmony_menu(st):
    """사이드바 항목 우클릭 → 하모니로 씬 열기 ▸ → Harmony 24 Premium ▸ 까지 펼친 모습 (세 메뉴를 차례로 띄워 겹쳐 얹음)."""
    from PyQt5.QtCore import QPoint, QRect
    from PyQt5.QtGui import QCursor
    from PyQt5.QtWidgets import QMenu

    pin_harmony_scene()
    pin_scene_versions()
    player = st.player()
    st.open_job(player)
    player.sidebar.clearSelection()
    player.sidebar.item(1).setSelected(True)
    image = st.grab(player)
    item_rect = player.sidebar.visualItemRect(player.sidebar.item(1))
    click = item_rect.center()
    click.setX(item_rect.left() + 150)
    QCursor.setPos(player.sidebar.viewport().mapToGlobal(click))
    at = player.sidebar.viewport().mapTo(player, click)
    shots = []  # (그림, 플레이어 안의 논리 좌표) — 화면 없는 화면(800×600)이 메뉴를 밀어 올리므로 자리는 앞 메뉴의 항목 자리에서 계산

    def fake_exec(menu, *args):
        menu.popup(args[0] if args else QCursor.pos())
        st.pump(0.4)
        shots.append((menu.grab().toImage(), at))
        harmony = next(a for a in menu.actions() if a.menu() is not None and a.menu().actions() and "(H)" in a.menu().actions()[0].text())
        sub = harmony.menu()
        sub.popup(menu.mapToGlobal(QPoint(menu.width() - 2, menu.actionGeometry(harmony).top())))
        st.pump(0.4)
        sub_at = QPoint(at.x() + menu.width() - 2, at.y() + menu.actionGeometry(harmony).top())
        shots.append((sub.grab().toImage(), sub_at))
        app_action = sub.actions()[0]
        app_menu = app_action.menu()
        app_menu.popup(sub.mapToGlobal(QPoint(sub.width() - 2, sub.actionGeometry(app_action).top())))
        st.pump(0.8)  # 버전 읽기(합성)가 틱으로 들어와 줄이 채워질 때까지
        app_at = QPoint(sub_at.x() + sub.width() - 2, sub_at.y() + sub.actionGeometry(app_action).top())
        shots.append((app_menu.grab().toImage(), app_at))
        for shown in (app_menu, sub, menu):
            shown.close()

    original = QMenu.exec_
    QMenu.exec_ = fake_exec
    try:
        player.show_sidebar_context_menu(click)
    finally:
        QMenu.exec_ = original
    for overlay, pos in shots:
        paste(image, overlay, pos.x(), pos.y())
    draw_cursor(image, at.x() - 2, at.y() - 2)
    rect = QRect(sidebar_crop(player).left(), at.y() - 90, 1, 1)  # 고른 줄 위로 몇 줄만 (사이드바 전체는 필요 없음)
    for overlay, pos in shots:
        width, height = logical_size(overlay)
        rect = rect.united(QRect(pos.x(), pos.y(), int(width) + 14, int(height)))
    rect = rect.united(QRect(rect.left(), at.y() + 40, 1, 1)).united(QRect(rect.left(), rect.top(), 160, 1))
    st.save("harmony_menu", image, crop_to=rect, pad=6)


def shot_menus(st):
    """메뉴 막대의 Playback 메뉴를 펼친 그림 (메뉴마다의 항목은 매뉴얼의 표)."""
    from yesoncheck import ui_text

    menu_shot(st, "menus", ui_text.text("menu.playback"))


def shot_context_menu(st):
    """영상 영역 우클릭 메뉴 — 메뉴 막대의 메뉴 전부가 하위 메뉴로."""
    from PyQt5.QtCore import QPoint, QRect
    from PyQt5.QtGui import QCursor

    pin_harmony_scene()
    player = st.player()
    st.open_job(player)
    image = st.grab(player)
    view = player.videoWidget
    click = QPoint(int(view.viewport().width() * 0.42), int(view.viewport().height() * 0.38))
    QCursor.setPos(view.viewport().mapToGlobal(click))
    menu, _pos = st.capture_menu(lambda: player.show_video_context_menu(click))
    at = view.viewport().mapTo(player, click)
    paste(image, menu, at.x(), at.y())
    draw_cursor(image, at.x() - 2, at.y() - 2)
    width, height = logical_size(menu)
    st.save("context_menu", image, crop_to=QRect(at.x() - 260, at.y() - 120, int(width) + 300, int(height) + 150), pad=0)


def shot_playbar(st):
    from PyQt5.QtCore import QRect

    player = st.player()
    st.open_job(player)
    image = st.grab(player)
    bar = player.transportBar
    slider = widget_rect(player, player.positionScroll)
    row = widget_rect(player, bar)

    def column(rect):  # 위젯의 가로 자리 + 재생 줄의 세로 자리 — 표지가 모두 같은 높이에
        return QRect(rect.left(), row.top(), rect.width(), row.height())

    st.save("playbar", image, [
        Callout(1, column(widget_rect(player, bar.filenameLabel)), "bo"),  # 줄이 좁아 위에 얹으면 단추를 가림 — 아래 띠에
        Callout(2, column(union(player, bar.firstButton, bar.lastButton)), "bo"),
        Callout(3, column(widget_rect(player, bar.loopButton)), "bo"),
        Callout(4, column(union(player, bar.frameField, bar.totalLabel)), "bo"),
        Callout(5, column(widget_rect(player, bar.timeLabel)), "bo"),
        Callout(6, column(widget_rect(player, bar.fpsLabel)), "bo"),
        Callout(7, column(widget_rect(player, bar.toolGroup)), "bo"),
        Callout(8, column(union(player, bar.volumeIcon, bar.volumeSlider)), "bo"),
        Callout(9, QRect(slider.left() + slider.width() // 3, slider.top(), 2, slider.height()), "c"),
    ], crop_to=slider.united(widget_rect(player, bar)), pad=16, band=2 * BADGE_RADIUS + 2 * BAND_GAP)


def shot_hover(st):
    from PyQt5.QtCore import QEvent, QPointF, QRect, Qt
    from PyQt5.QtGui import QMouseEvent
    from PyQt5.QtWidgets import QApplication

    player = st.player()
    st.open_job(player, row=0, frame=6)
    deadline = time.monotonic() + 40
    while True:  # 띠는 쉬는 동안 뒤에서 만들어짐 — 다 찰 때까지
        st.pump(0.2)
        strip, plan = player._hover_strip, player._hover_plan
        if strip is not None and plan is not None and strip.filled_count == plan.count:
            break
        sc.require(time.monotonic() < deadline, "호버 띠가 40초 안에 다 차지 않음")
    image = st.grab(player)
    slider = player.positionScroll
    x = int(slider.width() * 0.62)
    QApplication.sendEvent(slider, QMouseEvent(QEvent.MouseMove, QPointF(x, slider.height() / 2), Qt.NoButton,
                                               Qt.NoButton, Qt.NoModifier))
    st.pump(0.3)
    popup = player._hover_popup
    sc.require(popup.isVisible(), "호버 창이 뜨지 않음")
    shot = popup.grab().toImage()
    popup.hide()
    width, height = logical_size(shot)
    # 화면 없이는 화면 크기(800×600) 안으로 밀려 뜨므로, 진짜 화면에서의 자리(커서 위 가운데, 슬라이더 위 8px)에 얹음
    cursor = slider.mapTo(player, QPointF(x, slider.height() / 2).toPoint())
    left = int(cursor.x() - width / 2)
    top = int(widget_rect(player, slider).top() - 8 - height)
    paste(image, shot, left, top)
    draw_cursor(image, cursor.x(), cursor.y() - 2)
    area = QRect(left - 330, top - 14, int(width) + 660, int(height) + 14 + 8 + slider.height() + 26)
    st.save("hover", image, [
        Callout(1, QRect(left, top, int(width), int(height)), "tr"),
        Callout(2, point_rect(cursor, 6), "lo"),
    ], crop_to=area, pad=10)


def shot_wipe(st):
    player = st.player()
    st.open_job(player, row=0, frame=30)
    sc.require(player.open_file("B", st.media("EP101", "EP101_SC001_TK2.mov")), "B를 열지 못함")
    player.wipeCheckBox.setChecked(True)
    player.wipeXButton.setChecked(True)
    player.seek_to_frame(30)
    sc.require(player.videoWidget.wipe_enabled_x, "와이프가 켜지지 않음")
    image = st.grab(player)
    line = player.videoWidget.wipe_line_x.line()
    view = player.videoWidget
    top = view.viewport().mapTo(player, view.mapFromScene(line.p1()))
    bottom = view.viewport().mapTo(player, view.mapFromScene(line.p2()))
    from PyQt5.QtCore import QPoint

    middle = QPoint(top.x(), (top.y() + bottom.y()) // 2)
    from PyQt5.QtCore import QRect

    bar = player.transportBar
    row = widget_rect(player, bar)

    def column(rect):  # 재생 줄 그림과 같음 — 위에 얹으면 토글의 글자를 가려 아래 띠에 (UI 개편 PR 4 리뷰)
        return QRect(rect.left(), row.top(), rect.width(), row.height())

    st.save("wipe", image, [
        Callout(1, column(widget_rect(player, bar.wipeButton)), "bo"),
        Callout(2, column(union(player, bar.wipeXButton, bar.wipeYButton)), "bo"),
        Callout(3, point_rect(middle), "c"),
        Callout(4, column(widget_rect(player, player.filenameLabel)), "bo"),
    ], band=2 * BADGE_RADIUS + 2 * BAND_GAP)


def shot_wipe_labels(st):
    """와이프 중의 B 키 글자 — 왼쪽 아래 A, 오른쪽 아래 B (와이프 선에 잘리지 않음). B는 사용자가 여는 길(open_b_and_wipe — 와이프·좌우
    나누기까지 켬)로, 글자는 B 키와 같은 토글로 켬."""
    from PyQt5.QtCore import QRect

    player = st.player()
    st.open_job(player, row=0, frame=30)
    sc.require(player.open_b_and_wipe(st.media("EP101", "EP101_SC001_TK2.mov")), "B를 열지 못함")
    sc.require(player.videoWidget.wipe_enabled_x, "와이프가 켜지지 않음")
    player.seek_to_frame(30)  # B를 열면 첫 프레임으로 돌아감 — 다시 그 장으로 (와이프라 B도 같은 장으로 읽음)
    player.toggle_overlay_text()
    st.pump()
    sc.require(player._overlay_b_text(), "와이프 중 B 글자가 없음")
    image = st.grab(player)
    st.save("wipe_labels", image, crop_to=QRect(video_point(player, 0.0, 0.56), video_point(player, 1.0, 1.0)), pad=0)


def shot_sidebar_ab(st):
    """목록 줄에 마우스를 올렸을 때 그 줄 오른쪽 끝의 A·B 단추 — Compare 메뉴로 켠 뒤(처음에는 꺼져 있음). 화면 없이는 진짜 마우스가
    없어 커서 자리를 옮기고 그 자리의 MouseMove를 보냄(tests/test_sidebar_ab_buttons.py의 hover와 같음), 커서는 그려 넣음.
    **차례가 중요**: 화면 없는 Qt는 QCursor.setPos 뒤에 스스로 MouseMove를 하나 만들어 보내는데, 2배 배율(QT_SCALE_FACTOR=2)에서는 그
    자리가 창의 화면 좌표만큼 어긋남(이 창에서 뷰포트 (90, 20) 대신 (140, 70) — 단추가 다섯째 줄에 떴음). 그래서 커서를 먼저 옮기고
    그 이벤트를 흘려보낸 뒤에 맞는 자리의 MouseMove를 보냄 — 그 뒤 목록이 바뀌어 다시 맞출 때(0ms 타이머)는 QCursor.pos를 읽어 맞음."""
    from PyQt5.QtCore import QEvent, QPoint, QPointF, QRect, Qt
    from PyQt5.QtGui import QCursor, QMouseEvent
    from PyQt5.QtWidgets import QApplication

    player = st.player()
    st.open_job(player)
    player.menu_actions["menu.compare.ab_buttons"].trigger()
    sc.require(player.sidebar_ab_buttons_enabled(), "사이드바 A·B 단추가 켜지지 않음")
    rows = player.sidebar
    hovered = 1  # A에 연 TK1(0번 줄) 바로 아래의 TK2 — B로 열 만한 줄
    row = rows.visualItemRect(rows.item(hovered))
    at = QPoint(row.left() + int(row.width() * 0.36), row.center().y())  # 그려 넣는 커서가 이름 끝의 테이크(TK2)를 가리지 않는 자리
    QCursor.setPos(rows.viewport().mapToGlobal(at))
    st.pump()
    QApplication.sendEvent(rows.viewport(), QMouseEvent(QEvent.MouseMove, QPointF(at), Qt.NoButton, Qt.NoButton, Qt.NoModifier))
    image = st.grab(player)
    box = player._sidebar_ab[rows]
    sc.require(box.isVisible(), "A·B 단추가 뜨지 않음")
    under = rows.itemAt(box.geometry().center())
    sc.require(under is not None and rows.row(under) == hovered,
               f"A·B 단추가 마우스를 올린 줄({hovered})에 있지 않음: {None if under is None else rows.row(under)}")
    cursor = rows.viewport().mapTo(player, at)
    draw_cursor(image, cursor.x(), cursor.y() - 2)
    column = sidebar_column(player)
    top = widget_rect(player, player.sidebar_tabs.tabBar()).top()
    last = rows.viewport().mapTo(player, rows.visualItemRect(rows.item(rows.count() - 1)).bottomLeft())
    st.save("sidebar_ab", image, crop_to=QRect(column.left(), top, column.width(), last.y() + 16 - top), pad=6)


def shot_seq_tab(st):
    player = st.player()
    st.open_job(player)
    player.sidebar_tabs.setCurrentIndex(1)
    item = player.seq_sidebar.item(1)
    player.seq_sidebar.setCurrentItem(item)
    player.on_seq_item_clicked(item)
    st.pump()
    player.seek_to_frame(7)
    image = st.grab(player)
    from PyQt5.QtCore import QRect

    rows = widget_rect(player, player.seq_sidebar)
    st.save("seq_tab", image, [  # 1~3은 사이드바 그림처럼 왼쪽 여백에 — 탭 막대 오른쪽은 정렬 단추라 가림 (UI 개편 PR 4 리뷰)
        Callout(1, widget_rect(player, player.sidebar_tabs.tabBar()), "g"),
        Callout(2, QRect(rows.left(), rows.top(), rows.width(), 110), "g"),
        Callout(3, widget_rect(player, player.sidebar_count_label), "g"),
        Callout(4, widget_rect(player, player.filenameLabel), "t"),
    ], gutter=GUTTER)


def shot_all_tab(st):
    player = st.player()
    st.open_job(player)
    player.sidebar_tabs.setCurrentIndex(2)
    st.pump(0.5)
    image = st.grab(player)
    st.save("all_tab", image, crop_to=sidebar_crop(player), pad=6)


def shot_seq_menu(st):
    from PyQt5.QtCore import QRect
    from PyQt5.QtGui import QCursor

    pin_harmony_scene()
    player = st.player()
    st.open_job(player)
    player.sidebar_tabs.setCurrentIndex(1)
    player.seq_sidebar.item(1).setSelected(True)  # 하나만 고름 — 하모니 줄이 `▸`
    image = st.grab(player)
    item_rect = player.seq_sidebar.visualItemRect(player.seq_sidebar.item(1))
    click = item_rect.center()
    click.setX(item_rect.left() + 150)
    QCursor.setPos(player.seq_sidebar.viewport().mapToGlobal(click))
    menu, _pos = st.capture_menu(lambda: player.show_seq_context_menu(click))
    at = player.seq_sidebar.viewport().mapTo(player, click)
    paste(image, menu, at.x(), at.y())
    draw_cursor(image, at.x() - 2, at.y() - 2)
    width, height = logical_size(menu)
    st.save("seq_menu", image, crop_to=sidebar_crop(player).united(QRect(at.x(), at.y(), int(width) + 14, int(height))), pad=6)


ANNOTATION_FRAME = 10  # 주석을 더하면 그 주석의 시작 프레임으로 가므로 처음부터 이 장에 맞춤


def annotation_player(st):
    """도구 패널의 주석 쪽을 열고 주석 넷(펜슬·타원·글자·화살표)을 그린 창. 펜슬을 먼저 쓴 뒤 도구를 화살표로 바꿔 도형을 그림 —
    마지막에 그린 화살표가 골라져 노란 점(핸들)이 보임 (펜슬 도구에서는 기존 주석을 고르지 않으므로 이 차례)."""
    player = st.player()
    st.open_job(player, row=0, frame=ANNOTATION_FRAME)
    player.show_tool_panel("annotation")
    player.annotationModeButton.setChecked(True)
    sc.require(player.annotationModeButton.isChecked(), "주석 모드가 켜지지 않음")
    player.annotationRangeStartSpin.setValue(ANNOTATION_FRAME)
    player.annotationRangeEndSpin.setValue(30)
    # 펜슬 주석 하나: 지어낸 체크 표시와 짧은 물결 — 이어 쓴 두 획이 한 주석으로 묶임 (색은 기본 빨강, 범위는 위 칸 값)
    sc.require(player.annotationToolCombo.currentData() == "pencil", "기본 도구가 펜슬이 아님")
    check = [(0.10 + 0.002 * i, 0.64 + 0.003 * i) for i in range(20)] + [(0.14 + 0.006 * i, 0.70 - 0.0085 * i) for i in range(1, 21)]
    wave = [(0.30 + 0.004 * i, 0.68 + 0.025 * (1 if (i // 4) % 2 == 0 else -1) * ((i % 4) - 1.5) / 1.5) for i in range(32)]
    for points in (check, wave):
        player.on_pencil_started()
        player.on_pencil_finished(points)
    player._pencil_flush()
    combo = player.annotationToolCombo
    combo.setCurrentIndex(combo.findData("arrow"))
    sc.require(combo.currentData() == "arrow", "도구를 화살표로 바꾸지 못함")
    sun_x = 260 + 520 * (ANNOTATION_FRAME - 1) / manual_media.SHOT_FRAMES  # manual_media.scene_hills의 해
    player.on_annotation_shape_finished({
        "type": "ellipse", "norm_x1": (sun_x - 86) / manual_media.WIDTH, "norm_y1": (170 - 86) / manual_media.HEIGHT,
        "norm_x2": (sun_x + 86) / manual_media.WIDTH, "norm_y2": (170 + 86) / manual_media.HEIGHT, "color": "#ff3333"})
    start, end = player._get_annotation_range_0based()
    player.annotation_store.add(player.get_current_frame_index(), {
        "type": "text", "norm_x1": 0.47, "norm_y1": 0.27, "norm_x2": 0.47, "norm_y2": 0.27,
        "text": ANNOTATION_TEXTS[st.language], "color": "#ffcc00", "font_size": player.annotationFontSizeSpin.value(),
    }, start_frame=start, end_frame=end)
    player.on_annotation_shape_finished(
        {"type": "arrow", "norm_x1": 0.585, "norm_y1": 0.37, "norm_x2": 0.685, "norm_y2": 0.475, "color": "#ffcc00"})
    player.auto_save_annotations()
    player.refresh_annotation_ui(redraw=True)
    st.pump()
    sc.require(player.get_current_frame_index() + 1 == ANNOTATION_FRAME, f"프레임이 다름: {player.get_current_frame_index() + 1}")
    sc.require(player.videoWidget.annotation_edit_target is not None, "화살표가 골라져 있지 않음 (노란 점 없음)")
    return player, sun_x


def annotation_scroll(player):
    from PyQt5.QtWidgets import QScrollArea

    return ancestor(player.annotationToolCombo, QScrollArea)


def shot_annotation(st):
    from PyQt5.QtCore import QRect
    from PyQt5.QtWidgets import QLabel

    player, sun_x = annotation_player(st)
    image = st.grab(player)
    inner = widget_rect(player, annotation_scroll(player).viewport())

    def seen(number, *widgets):
        rect = union(player, *widgets).intersected(inner)
        sc.require(rect.height() > 12, f"표지 {number}의 위젯이 칸 안에 보이지 않음")
        return Callout(number, rect, "lo")

    from yesoncheck import ui_text

    badge_text = ui_text.text("badge.annotation")
    badges = [w for w in player.videoWidget.findChildren(QLabel) if w.text() == badge_text and w.isVisible()]
    sc.require(len(badges) == 1, f"{badge_text!r} 배지가 하나가 아님: {len(badges)}")
    mark = video_point(player, 0.585, 0.37)  # 화살표의 시작 점(노란 점이 보이는 주석) 옆
    st.save("annotation", image, [
        seen(1, player.annotationModeButton, player.annotationScreenshotButton),
        seen(2, player.annotationToolCombo, player.annotationColorCombo),
        seen(3, player.annotationFontSizeSpin, player.annotationRangeEndSpin),
        seen(4, player.annotationListWidget),
        Callout(5, QRect(mark.x() - 26, mark.y() + 8, 2, 2), "c"),
        Callout(6, widget_rect(player, badges[0]), "lo"),
    ])


def shot_annotation_export(st):
    player, _sun_x = annotation_player(st)
    scroll = annotation_scroll(player)
    scroll.verticalScrollBar().setValue(scroll.verticalScrollBar().maximum())
    st.pump()
    image = st.grab(player)
    inner = widget_rect(player, scroll.viewport())

    def seen(number, *widgets):
        rect = union(player, *widgets).intersected(inner)
        sc.require(rect.height() > 12, f"표지 {number}의 위젯이 칸 안에 보이지 않음")
        return Callout(number, rect, "g")

    st.save("annotation_export", image, [
        seen(1, player.annotationDeleteButton, player.annotationClearFrameButton),
        seen(2, player.annotationExportDirButton),
        seen(3, player.annotationExportButton),
    ], crop_to=widget_rect(player, player.toolPanel), pad=4, gutter=GUTTER)


def shot_ocr(st):
    from PyQt5.QtCore import QRect

    player = st.player()
    sc.require(player.open_file("A", st.media("ANIMATIC", manual_media.ANIMATIC_NAME)), "애니매틱을 열지 못함")
    player.seek_to_frame(70)
    player.show_tool_panel("ocr")
    x1, y1, x2, y2 = manual_media.slate_box(manual_media.SLATES[2])
    roi = ((x1 - 10) / manual_media.WIDTH, (y1 - 10) / manual_media.HEIGHT,
           (x2 - x1 + 20) / manual_media.WIDTH, (y2 - y1 + 20) / manual_media.HEIGHT)
    player.on_roi_selected(roi)
    st.pump()
    image = st.grab(player)
    corner = video_point(player, roi[0] + roi[2], roi[1])
    st.save("ocr", image, [
        Callout(1, widget_rect(player, player.ocrSelectRoiButton), "lo"),
        Callout(2, union(player, player.ocrClearRoiButton, player.ocrTrackingCheckBox), "lo"),
        Callout(3, widget_rect(player, player.ocrModeComboBox), "lo"),
        Callout(4, union(player, player.ocrAnalyzeButton, player.ocrAnalyzeRangeButton), "lo"),
        Callout(5, union(player, player.ocrReopenResultButton, player.ocrLoadResultButton), "lo"),
        Callout(6, QRect(corner.x(), corner.y(), 2, 2), "c"),
    ])


def shot_review(st):
    import cv2
    from PyQt5 import sip
    from yesoncheck.player_review import OCRReviewDialog

    player = st.player()
    path = st.media("ANIMATIC", manual_media.ANIMATIC_NAME)
    sc.require(player.open_file("A", path), "애니매틱을 열지 못함")
    frames = manual_media.ANIMATIC_SCENE_FRAMES
    segments = []
    for index, slate in enumerate(manual_media.SLATES):
        x1, y1, x2, y2 = manual_media.slate_box(slate)
        ok, encoded = cv2.imencode(".png", manual_media.frame(index, 0.0)[y1 - 8:y2 + 8, x1 - 8:x2 + 8])
        sc.require(ok, "ROI 그림을 만들지 못함")
        start, end = index * frames, (index + 1) * frames - 1
        segments.append({"start_frame": start, "end_frame": end, "start_time": start / manual_media.FPS,
                         "end_time": (end + 1) / manual_media.FPS, "duration": frames / manual_media.FPS,
                         "text": slate, "edited_text": slate, "roi_preview": encoded.tobytes(), "detections": []})
    dialog = OCRReviewDialog(player, segments, fps=manual_media.FPS, total_frames=frames * len(segments), ocr_mode="titmouse")
    dialog.resize(1400, 900)
    dialog.show()

    def delete():
        dialog.close()
        sip.delete(dialog)

    st.cleanups.append(delete)
    st.pump(1.0)
    image = st.grab(dialog)

    def label(text):
        from PyQt5.QtWidgets import QLabel

        found = [w for w in dialog.findChildren(QLabel) if w.text() == text and w.isVisibleTo(dialog)]
        sc.require(len(found) == 1, f"검토 창의 {text!r} 글자가 하나가 아님: {len(found)}")
        fitted = widget_rect(dialog, found[0])
        fitted.setWidth(found[0].fontMetrics().horizontalAdvance(text) + 14)  # 글자 바로 오른쪽에 표지
        return fitted

    from PyQt5.QtWidgets import QTableWidget

    tables = [w for w in dialog.findChildren(QTableWidget) if w.isVisibleTo(dialog)]
    sc.require(len(tables) == 1, f"검토 창의 표가 하나가 아님: {len(tables)}")
    st.save("review", image, [
        Callout(1, label("씬 리스트"), "ro"),
        Callout(2, label("프리뷰 영상"), "ro"),
        Callout(3, label("타임라인"), "ro"),
        Callout(4, widget_rect(dialog, tables[0]), "tl"),
        Callout(5, union(dialog, dialog.mergeButton, dialog.redoButton), "tr"),
        Callout(6, union(dialog, dialog.exportSelectedButton, dialog.exportModeComboBox), "r"),
    ])


def shot_bookmarks(st):
    from yesoncheck import bookmarks
    from yesoncheck.sidebar_bookmarks import BookmarkDialog

    for folder in ("/Volumes/Project/MyShow/EP101/animatic", "/Volumes/Project/MyShow/EP101/scene-01A_S03/frames",
                   "/Volumes/Project/MyShow/EP102/layout", "/Volumes/Project/MyShow/EP102/color"):
        bookmarks.add(bookmarks.default_path(), folder)
    player = st.player()

    def prepare_and_show():
        player.show_bookmarks()

    original_exec = BookmarkDialog.exec_
    captured = {}

    def fake_exec(dialog, *args):
        dialog.resize(640, 320)
        dialog.show()
        dialog.list_widget.setCurrentRow(1)
        st.pump(0.6)
        captured["image"] = dialog.grab().toImage()
        dialog.close()
        return 0

    BookmarkDialog.exec_ = fake_exec
    try:
        prepare_and_show()
    finally:
        BookmarkDialog.exec_ = original_exec
    sc.require("image" in captured, "북마크 창이 뜨지 않음")
    st.save("bookmarks", captured["image"])


def shot_media_info(st):
    from PyQt5.QtWidgets import QMessageBox

    player = st.player()
    st.open_job(player)
    index = player.sidebar.model().index(0, 0)
    image = st.capture_dialog(QMessageBox, lambda: player.show_video_info(index))
    st.save("media_info", image)


def menu_shot(st, name, title, player=None, submenu_with=None):
    """메뉴 막대의 title 메뉴를 펼친 그림 (player — 없으면 새로 띄움; st.player()는 부를 때마다 새 창). submenu_with(QAction)를 주면 그 항목이
    든 하위 메뉴도 펼쳐 그 메뉴 항목 오른쪽에 얹음."""
    from PyQt5.QtCore import QPoint, QRect

    player = player or st.player()
    st.open_job(player)
    image = st.grab(player)
    bar = player.menuBar()
    action = menu_action(player, title)
    title = bar.actionGeometry(action)
    menu = action.menu()
    menu.popup(bar.mapToGlobal(QPoint(title.left(), title.bottom() + 1)))
    st.pump(0.4)
    submenu = None
    if submenu_with is not None:
        found = [a.menu() for a in menu.actions() if a.menu() is not None and submenu_with in a.menu().actions()]
        sc.require(len(found) == 1, f"{submenu_with.text()!r}이 든 하위 메뉴가 하나가 아님: {len(found)}")
        submenu = found[0]
        menu.setActiveAction(submenu.menuAction())  # 펼친 하위 메뉴의 항목처럼 강조
        st.pump(0.2)
    shot = menu.grab().toImage()
    at = bar.mapTo(player, QPoint(title.left(), title.bottom() + 1))
    paste(image, shot, at.x(), at.y())
    width, height = logical_size(shot)
    right, bottom = at.x() + int(width), at.y() + int(height)
    if submenu is not None:
        row = menu.actionGeometry(submenu.menuAction())
        submenu.popup(menu.mapToGlobal(QPoint(row.right(), row.top())))
        st.pump(0.4)
        sub_shot = submenu.grab().toImage()
        submenu.close()
        sub_x, sub_y = at.x() + row.right(), at.y() + row.top()
        paste(image, sub_shot, sub_x, sub_y)
        sub_width, sub_height = logical_size(sub_shot)
        right, bottom = max(right, sub_x + int(sub_width)), max(bottom, sub_y + int(sub_height))
    menu.close()
    st.save(name, image, crop_to=QRect(0, 0, max(right + 40, 520), bottom + 10), pad=14)


def shot_settings_menu(st):
    # offscreen은 raster라 색 항목이 회색·해제로 찍힘 — 진짜 Mac 창(GL)의 기본(켬)처럼 활성·체크로(찍는 그 창에). 재생 디코더 (Mac)를 펼쳐 빠른 탐색까지
    player = st.player()
    player.quicktime_color_action.setEnabled(True)
    player.quicktime_color_action.setChecked(True)
    menu_shot(st, "settings_menu", "&Settings", player=player, submenu_with=player.fast_seek_action)


def shot_help_menu(st):
    menu_shot(st, "help_menu", "&Help")


def shot_update_banner(st):
    from PyQt5.QtCore import QRect

    player = st.player()
    st.open_job(player)
    player.update_banner.show_offer("2.0.0", "1.9.4")
    st.pump()
    image = st.grab(player)
    banner = widget_rect(player, player.update_banner)
    st.save("update_banner", image, crop_to=QRect(0, 0, WINDOW[0], banner.bottom() + 150), pad=0)


def shot_overlay_text(st):
    from PyQt5.QtCore import QRect

    player = st.player()
    st.open_job(player, row=3, frame=24)
    player.show_overlay = True
    player.update_frame()
    image = st.grab(player)
    top_left = video_point(player, 0.0, 0.58)
    bottom_right = video_point(player, 0.78, 1.0)
    st.save("overlay_text", image, crop_to=QRect(top_left, bottom_right), pad=0)


def shot_v_mode(st):
    from PyQt5.QtCore import Qt
    from PyQt5.QtTest import QTest

    player = st.player()
    st.open_job(player, row=4, frame=20)
    QTest.keyClick(player, Qt.Key_V)
    st.pump(0.6)
    sc.require(not player.controls_visible and player.overlayFrame.isVisible(), "V 모드가 되지 않음")
    image = st.grab(player)
    st.save("v_mode", image, [Callout(1, widget_rect(player, player.overlayFrame), "tl", True)])


SHOTS = {
    "overview": shot_overview,
    "sidebar": shot_sidebar,
    "thumbnails": shot_thumbnails,
    "mov_menu": shot_mov_menu,
    "menus": shot_menus,
    "context_menu": shot_context_menu,
    "harmony_menu": shot_harmony_menu,
    "playbar": shot_playbar,
    "hover": shot_hover,
    "wipe": shot_wipe,
    "wipe_labels": shot_wipe_labels,
    "sidebar_ab": shot_sidebar_ab,
    "seq_tab": shot_seq_tab,
    "all_tab": shot_all_tab,
    "seq_menu": shot_seq_menu,
    "annotation": shot_annotation,
    "annotation_export": shot_annotation_export,
    "ocr": shot_ocr,
    "review": shot_review,
    "bookmarks": shot_bookmarks,
    "media_info": shot_media_info,
    "settings_menu": shot_settings_menu,
    "help_menu": shot_help_menu,
    "update_banner": shot_update_banner,
    "overlay_text": shot_overlay_text,
    "v_mode": shot_v_mode,
}


# ---------------------------------------------------------------- 자식·부모


def child_main(args):
    try:
        run_shot(args)
    except BaseException:
        traceback.print_exc()
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(1)


def run_shot(args):
    work = os.path.abspath(args.work)
    sys.path.insert(0, ROOT)
    sc.check_isolated_environment(work, args.child_language)
    sc.require(os.environ.get("QT_SCALE_FACTOR") == str(SCALE), "QT_SCALE_FACTOR가 정해지지 않음")
    sc.require(os.path.realpath(MEDIA_LINK) == os.path.realpath(os.path.join(work, "MyShow")),
               f"{MEDIA_LINK}가 이 샷의 합성 영상 폴더를 가리키지 않음: {os.path.realpath(MEDIA_LINK)}")

    from PyQt5.QtWidgets import QApplication

    app = QApplication(["manual_screenshots"])
    app.setCursorFlashTime(0)
    import yesoncheck

    sc.require(os.path.realpath(yesoncheck.__file__).startswith(os.path.realpath(ROOT) + os.sep),
               f"다른 곳의 yesoncheck를 불러옴: {yesoncheck.__file__}")
    from yesoncheck import app as app_module

    app_module.load_language()  # 앱이 켤 때처럼 화면 언어를 정함 — YESONCHECK_LANGUAGE(부모가 이 샷의 언어로)
    isolate_harmony()
    dialogs = sc.install_dialog_guards()
    stage = Stage(app, work, os.path.join(os.path.abspath(args.out), args.child_language), args.child_language)
    SHOTS[args.child](stage)
    bad = [d for d in dialogs if d["kind"] in ("critical", "warning")]
    sc.require(not bad, f"샷 중에 경고·오류 창이 뜸: {bad}")
    for cleanup in reversed(stage.cleanups):
        cleanup()
    sc.pump(app, 0.2)
    sc.wait_for_background(app, "창을 닫은 뒤")
    print("saved " + json.dumps(stage.saved, ensure_ascii=False), flush=True)
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0)


def isolate_harmony():
    """하모니 줄이 기계마다 달라지지 않게, 또 이 기계의 진짜 하모니 데이터베이스를 읽지 않게 (tests/conftest.py의 막이 이 자식 프로세스에는 없음):
    ci/screenshot_check.py의 장면 자식과 같은 막기(sc.isolate_harmony) — 깔린 하모니는 가짜 `Harmony 24 Premium` 하나(메뉴 그림에 하위
    메뉴가 보이게), 데이터베이스 뿌리는 없는 곳."""
    from yesoncheck import harmony_apps

    fake = harmony_apps.HarmonyApp(label="Harmony 24 Premium", version=(24,), edition="Premium",
                                   path="/Applications/Harmony 24 Premium.app", dbu="/Applications/Harmony 24 Premium.app/dbu")
    sc.isolate_harmony([fake])


def pin_harmony_scene():
    """합성 영상(/tmp/MyShow 아래)을 경로 규칙에 맞는 씬으로 보게 함 — 우클릭 메뉴가 `하모니로 씬 열기 ▸`(하모니 버전 하위 메뉴)로 찍히게
    (진짜 데이터베이스·작품 이름 없음; 합성 영상은 `<job>/scene-<씬>/frames/` 모양이 아니라서)."""
    from yesoncheck import harmony_scene

    original = harmony_scene.scene_from_path

    def scene_from_path(path):
        return harmony_scene.SceneRef("EP101", "SC001") if path.startswith(MEDIA_LINK + "/") else original(path)

    harmony_scene.scene_from_path = scene_from_path


def own_link(path):
    """path가 이 도구가 건 링크인지 — /tmp/yc_manual_… 아래를 가리키는 심볼릭 링크만 (남의 것은 지우지 않음)."""
    return os.path.islink(path) and os.readlink(path).startswith(os.path.join("/tmp", WORK_PREFIX))


def prepare_work(work, media_root):
    config = os.path.join(work, "share", ".yesoncheck")
    for folder in (os.path.join(work, "home"), config, os.path.join(work, "instances")):
        os.makedirs(folder)
    with open(os.path.join(config, "work_paths.json"), "w", encoding="utf-8") as fh:
        fh.write("{}")
    shutil.copytree(media_root, os.path.join(work, "MyShow"))


def main(argv=None):
    parser = argparse.ArgumentParser(description="사용법 매뉴얼 스크린샷 만들기")
    parser.add_argument("--out", default=os.path.join(ROOT, "yesoncheck", "manual_images"))
    parser.add_argument("--shot", action="append", choices=sorted(SHOTS), help="이 샷만 (여러 번 줄 수 있음, 기본: 전부)")
    parser.add_argument("--language", action="append", choices=LANGUAGES, help="이 화면 언어만 (여러 번 줄 수 있음, 기본: 둘 다)")
    parser.add_argument("--child-language", choices=LANGUAGES, help=argparse.SUPPRESS)
    parser.add_argument("--child", choices=sorted(SHOTS), help=argparse.SUPPRESS)
    parser.add_argument("--work", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.child:
        child_main(args)
        return 0

    out = os.path.abspath(args.out)
    languages = args.language or list(LANGUAGES)
    for code in languages:
        os.makedirs(os.path.join(out, code), exist_ok=True)
    names = args.shot or list(SHOTS)
    if sys.platform == "win32":
        raise SystemExit("이 도구는 Mac·Linux에서만 돕니다 (/tmp와 심볼릭 링크를 씀 — 그림은 Mac에서 찍어 저장소에 넣음)")
    if os.path.lexists(MEDIA_LINK) and not own_link(MEDIA_LINK):
        raise SystemExit(f"{MEDIA_LINK}가 이미 있고 이 도구가 건 링크가 아님 — 옮기거나 지운 뒤 다시 돌릴 것")
    base = tempfile.mkdtemp(prefix=WORK_PREFIX, dir="/tmp")
    failed = []
    try:
        media_root = os.path.join(base, "_media")
        started = time.monotonic()
        manual_media.make_media(media_root, sc.ffmpeg_path(ROOT))
        print(f"합성 영상 {time.monotonic() - started:.1f}초", flush=True)
        for code in languages:
            for name in names:
                work = os.path.join(base, f"{code}_{name}")
                prepare_work(work, media_root)
                if own_link(MEDIA_LINK):
                    os.remove(MEDIA_LINK)
                os.symlink(os.path.join(work, "MyShow"), MEDIA_LINK)
                env = sc.child_environment(work, ROOT)
                env["QT_SCALE_FACTOR"] = str(SCALE)
                env["YESONCHECK_LANGUAGE"] = code  # 이 샷의 화면 언어 (child_environment는 ko로 고정해 둠)
                started = time.monotonic()
                proc = subprocess.run([sys.executable, SCRIPT, "--child", name, "--child-language", code, "--work", work, "--out", out],
                                      env=env, capture_output=True, text=True, timeout=SHOT_TIMEOUT_S)
                saved = [line for line in proc.stdout.splitlines() if line.startswith("saved ")]
                if proc.returncode != 0 or not saved:
                    failed.append(f"{code}/{name}")
                    print(f"[실패] {code}/{name} (종료 코드 {proc.returncode})\n{sc.tail(proc.stdout + proc.stderr, 30)}", flush=True)
                    continue
                print(f"{code}/{name}: {saved[-1][6:]} {time.monotonic() - started:.1f}초", flush=True)
    finally:
        if own_link(MEDIA_LINK):
            os.remove(MEDIA_LINK)
        shutil.rmtree(base, ignore_errors=True)
    if failed:
        print(f"실패한 샷: {failed}")
        return 1
    print(f"스크린샷 {len(names)}개 샷 × {len(languages)}개 언어 → {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
