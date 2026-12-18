"""스크린샷 끌기 (PlayerScreenshotMixin의 끌기 길 + screenshot_drag) — 끌기 단추를 누르는 순간 찍고, 단추가 아직 눌려 있으면
PNG 파일 URL·그림·이 앱의 표지를 실은 QDrag를 시작, 끝나면 틀을 다시 보임. 이 앱 창에 놓은 표지 달린 끌기는 받지 않음.

진짜 끌기(QDrag.exec_ — 중첩 이벤트 루프)는 화면 없는 시험에서 돌릴 수 없어 늘 인스턴스 속성 대역(_screenshot_exec_drag)으로,
단추 상태도 대역(_screenshot_button_down). 화면 찍기는 fake_grab. 놓기는 QApplication.sendEvent로 DragEnter → DragMove → Drop.
"""

import os
import pathlib

import pytest
from PIL import Image, JpegImagePlugin
from PyQt5 import sip
from PyQt5.QtCore import QEvent, QEventLoop, QMimeData, QPoint, QPointF, Qt, QTimer, QUrl
from PyQt5.QtGui import QColor, QDragEnterEvent, QDragMoveEvent, QDropEvent, QImage
from PyQt5.QtGui import QDrag
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QToolButton, QWidget

from tests.conftest import write_test_video
from tests.test_screenshot_capture import (  # noqa: F401 (픽스처)
    active_overlay, clipboard_file, copy_and_wait, draw_a_rect, fake_grab, hint_text, make_config, new_player, note_text,
    platform_sys, player, wait_until)
from yesoncheck import mac_screen_access, player_screenshot, screenshot_drag, screenshot_files, screenshot_toolbar, ui_text
from yesoncheck import screenshot_rules as sr
from yesoncheck import windows_shell_drag


@pytest.fixture(autouse=True)
def release_left_button():
    """QTest.mousePress는 Qt의 눌린 단추 상태(QApplication.mouseButtons)를 남김 — 시험마다 놓아 다른 시험에 새지 않게."""
    yield
    if QApplication.mouseButtons() & Qt.LeftButton:
        QTest.mouseRelease(QWidget(), Qt.LeftButton)


def toolbar_button(player, name):
    return active_overlay(player._screenshot_frame).findChild(QToolButton, name)


def settled(player, frame):
    """찍기·끌기가 끝남 — 기다림 없음, 틀이 바쁘지 않음, 끄는 중 아님."""
    return player._screenshot_pending is None and not frame.is_busy and player._screenshot_drag_frame is None


def drag_and_wait(player):
    """끌기 단추를 누르고 찍기·끌기가 끝나기를 기다림."""
    frame = player._screenshot_frame
    QTest.mousePress(toolbar_button(player, "shotDrag"), Qt.LeftButton)
    assert wait_until(lambda: settled(player, frame))


def small_image(w=8, h=6):
    image = QImage(w, h, QImage.Format_RGB32)
    image.fill(QColor(200, 40, 40))
    return image


@pytest.fixture
def tmp_png(tmp_path):
    path = tmp_path / "shot.png"
    assert small_image().save(str(path), "PNG")
    return path


@pytest.fixture
def mac_outside(player, monkeypatch):
    """Mac + 창 밖 영역(화면 찍기 길) + 화면 기록 권한 있음 — 진짜 권한 API는 부르지 않음."""
    monkeypatch.setattr(player_screenshot, "sys", platform_sys("darwin"))
    monkeypatch.setattr(mac_screen_access, "preflight", lambda: True)
    player._screenshot_in_window = lambda spec, rect: False      # 창 밖 대역 — 앱 그림(GL) 길을 안 탐


# --- 끌기 내용 ---

def test_drag_waits_for_capture_then_drags_jpg_image_and_marker(player, monkeypatch):
    drags = []
    player._screenshot_button_down = lambda: True
    player._screenshot_exec_drag = lambda drag: drags.append(drag.mimeData()) or Qt.IgnoreAction
    player._screenshot_grab = fake_grab([], player)
    player.start_screenshot(); draw_a_rect(player._screenshot_frame)
    QTest.mousePress(toolbar_button(player, "shotDrag"), Qt.LeftButton)
    assert drags == []                                      # 누른 차례에는 찍지 않음 — 찍기를 기다림
    assert wait_until(lambda: drags)
    mime = drags[0]
    assert mime.hasImage() and mime.hasFormat(screenshot_files.OWN_DRAG_FORMAT)
    path = mime.urls()[0].toLocalFile()
    assert os.path.basename(path).endswith(".jpg") and os.path.isfile(path)
    with Image.open(path) as written:                       # 끌기 파일도 JPG (Pillow가 JPEG로 엶, 4:4:4)
        assert written.format == "JPEG" and JpegImagePlugin.get_sampling(written) == 0
    assert pathlib.Path(path).parent.parent == pathlib.Path(screenshot_files.folder())   # 이번 찍기의 새 하위 폴더
    assert wait_until(lambda: not player._screenshot_frame.is_busy) and active_overlay(player._screenshot_frame).isVisible()


def test_drag_mime_and_pixmap(qapp, tmp_png):
    image = QImage(400, 300, QImage.Format_RGB32)
    image.fill(QColor(10, 20, 30))
    mime = screenshot_drag.drag_mime(image, str(tmp_png))
    assert mime.hasImage() and [u.toLocalFile() for u in mime.urls()] == [QUrl.fromLocalFile(str(tmp_png)).toLocalFile()]
    assert bytes(mime.data(screenshot_files.OWN_DRAG_FORMAT)) == b"1"
    assert screenshot_files.is_own_drag(mime.formats())
    thumb = screenshot_drag.drag_pixmap(image)
    assert (thumb.width(), thumb.height()) == (screenshot_drag.DRAG_THUMB_WIDTH, 150) and screenshot_drag.DRAG_THUMB_WIDTH == 200
    small = screenshot_drag.drag_pixmap(small_image(120, 50))
    assert (small.width(), small.height()) == (120, 50)          # 좁은 그림은 키우지 않음


def test_ignore_action_result_is_not_an_error(player, dialogs, capsys):
    player._screenshot_button_down = lambda: True
    player._screenshot_exec_drag = lambda drag: Qt.IgnoreAction
    player._screenshot_grab = fake_grab([], player)
    player.start_screenshot()
    frame = player._screenshot_frame
    drag_and_wait(player)
    assert dialogs.messages == [] and dialogs.criticals == []
    assert hint_text(player) == frame.hint_text()                 # 놓였는지 모름 — 도구 줄 글을 바꾸지 않음
    assert note_text(player) == ""                                # 잠깐 글도 없음
    assert player._screenshot_frame is frame and not frame.is_away and active_overlay(frame).isVisible()
    out = capsys.readouterr().out
    folder = screenshot_files.folder()
    [sub] = os.listdir(folder)
    [name] = os.listdir(os.path.join(folder, sub))
    w, h = sr.pixel_size(frame.rect, frame.spec.dpr)
    assert f"[스크린샷] 끌기: {w}×{h}px — 파일 {name} (결과 0 — 참고용)" in out


def test_early_release_does_not_drag(player, capsys):
    execs = []
    player._screenshot_button_down = lambda: False
    player._screenshot_exec_drag = lambda drag: execs.append(drag) or Qt.CopyAction
    player._screenshot_grab = fake_grab([], player)
    player.start_screenshot()
    frame = player._screenshot_frame
    drag_and_wait(player)
    assert execs == []
    assert note_text(player) == ui_text.text("shot.drag.released")
    assert hint_text(player) == frame.hint_text()
    assert "[스크린샷] 끌지 않음 — 찍기 전에 단추를 놓음" in capsys.readouterr().out
    assert player._screenshot_frame is frame and not frame.is_away and active_overlay(frame).isVisible()
    assert not toolbar_button(player, "shotDrag").isDown()


def test_early_release_note_lasts_drag_note_ms(player, monkeypatch):
    monkeypatch.setattr(screenshot_toolbar, "DRAG_NOTE_MS", 200)
    player._screenshot_button_down = lambda: False
    player._screenshot_grab = fake_grab([], player)
    player.start_screenshot()
    frame = player._screenshot_frame
    drag_and_wait(player)
    assert note_text(player) == ui_text.text("shot.drag.released")
    assert wait_until(lambda: note_text(player) == "")                    # 잠깐 글이 끝나면 숨음
    assert hint_text(player) == frame.hint_text()


# --- 찍는 동안 틀 ---

def test_windows_drag_hides_the_frame_before_capture(player):
    order = []
    player._screenshot_button_down = lambda: True
    player._screenshot_exec_drag = lambda drag: Qt.CopyAction
    player._screenshot_grab = fake_grab(order, player)
    player.start_screenshot()
    frame = player._screenshot_frame
    drag_and_wait(player)
    assert len(order) == 1 and order[0]["overlays_visible"] == [False] * len(frame.overlays)


def test_mac_drag_fades_instead_of_hiding(player, mac_outside):
    seen = []
    inner = fake_grab([], player)

    def grab(spec, rect):
        seen.append([(o.isVisible(), o.windowOpacity()) for o in player._screenshot_frame.overlays])
        return inner(spec, rect)

    player._screenshot_grab = grab
    player._screenshot_button_down = lambda: True
    player._screenshot_exec_drag = lambda drag: Qt.CopyAction
    player.start_screenshot()
    frame = player._screenshot_frame
    drag_and_wait(player)
    assert seen == [[(True, 0.0)] * len(frame.overlays)]         # 숨기지 않고 불투명도 0 — 끌기의 출발 창이 살아 있게
    assert all(o.isVisible() and o.windowOpacity() == 1.0 for o in frame.overlays)


def test_mac_copy_still_hides_the_frame(player, mac_outside):
    """끌기만 흐리게 — 복사는 지금처럼 숨기고 찍음."""
    order = []
    player._screenshot_grab = fake_grab(order, player)
    player.start_screenshot()
    copy_and_wait(player)
    assert order[0]["overlays_visible"] == [False] * len(player._screenshot_frame.overlays)


def test_frame_hides_right_after_the_drag_starts(player, mac_outside):
    seen = {}

    def exec_drag(drag):
        overlays = player._screenshot_frame.overlays
        seen["at_start"] = [o.isVisible() for o in overlays]
        QTest.qWait(10)                                      # 끌기의 중첩 루프 — 0ms 타이머가 돎
        seen["after"] = [o.isVisible() for o in overlays]
        return Qt.CopyAction

    player._screenshot_grab = fake_grab([], player)
    player._screenshot_button_down = lambda: True
    player._screenshot_exec_drag = exec_drag
    player.start_screenshot()
    frame = player._screenshot_frame
    drag_and_wait(player)
    count = len(frame.overlays)
    assert seen == {"at_start": [True] * count, "after": [False] * count}
    assert all(o.isVisible() and o.windowOpacity() == 1.0 for o in frame.overlays)     # exec가 돌아온 뒤 다시 보임


def test_late_hide_timer_does_not_hide_the_shown_frame(player, mac_outside):
    """exec_가 이벤트를 돌리지 않고 돌아오면(끌기가 바로 끝남) 0ms 타이머는 다시 보인 틀을 숨기지 않음."""
    player._screenshot_grab = fake_grab([], player)
    player._screenshot_button_down = lambda: True
    player._screenshot_exec_drag = lambda drag: Qt.IgnoreAction
    fired = []
    hide_for_drag = player._screenshot_hide_for_drag
    player._screenshot_hide_for_drag = lambda: (hide_for_drag(), fired.append(True))     # 인스턴스 속성 — 타이머가 돈 것을 셈
    player.start_screenshot()
    frame = player._screenshot_frame
    drag_and_wait(player)
    assert wait_until(lambda: fired)                        # 늦은 0ms 타이머가 실제로 돈 뒤에
    assert not frame.is_away and all(o.isVisible() for o in frame.overlays)


# --- 클립보드·파일 ---

def test_drag_leaves_the_clipboard_alone(player):
    QApplication.clipboard().setText("before")
    player._screenshot_button_down = lambda: True
    player._screenshot_exec_drag = lambda drag: Qt.CopyAction
    player._screenshot_grab = fake_grab([], player)
    player.start_screenshot()
    drag_and_wait(player)
    assert QApplication.clipboard().text() == "before"
    assert not QApplication.clipboard().mimeData().hasUrls()


def test_drag_after_copy_leaves_the_copied_file_alone(player):
    player._screenshot_button_down = lambda: True
    player._screenshot_exec_drag = lambda drag: Qt.CopyAction
    player._screenshot_grab = fake_grab([], player)
    player.start_screenshot(); copy_and_wait(player)
    copied = clipboard_file(); before = open(copied, "rb").read()
    draw_a_rect(player._screenshot_frame); drag_and_wait(player)
    assert open(copied, "rb").read() == before and clipboard_file() == copied


# --- 끌기 도중 ---

def test_drag_ending_in_another_app_shows_the_frame_again(player):
    player._screenshot_grab = fake_grab([], player)
    player._screenshot_button_down = lambda: True

    def exec_drag(drag):
        player._screenshot_frame.app_state = lambda: Qt.ApplicationInactive     # 다른 앱 창에 놓음 — 그 앱이 활성
        return Qt.CopyAction

    player._screenshot_exec_drag = exec_drag
    player.start_screenshot()
    frame = player._screenshot_frame
    drag_and_wait(player)
    assert player._screenshot_frame is frame and not frame.is_away     # 다른 앱에 놓아도 틀은 다시 보임
    assert all(o.isVisible() and o.windowOpacity() == 1.0 for o in frame.overlays)


@pytest.mark.parametrize("closer", ["close", "close_for_update"])
def test_window_close_during_drag_keeps_the_drag_source_alive_until_exec_returns(player, dialogs, closer):
    """끄는 중(QDrag.exec_의 중첩 루프)에 창이 닫힘 — 그 루프가 돌리는 deleteLater가 출발 위젯(끌기 단추)과 QDrag(그 자식)를 끌기 도중에
    지우면 안 됨(결정 E). 대역 exec는 진짜 QEventLoop를 돌림 — QTest.qWait는 DeferredDelete를 따로 비워 진짜 끌기 루프를 흉내 내지 못함.
    close_for_update(다른 창의 업데이트가 닫기를 요청)도 같은 closeEvent 길."""
    player._screenshot_grab = fake_grab([], player)
    player._screenshot_button_down = lambda: True
    seen = {}

    def exec_drag(drag):
        source = drag.source()
        overlays = list(player._screenshot_frame.overlays)
        seen["overlays"] = overlays
        loop = QEventLoop()

        def probe():
            seen["source_alive"] = not sip.isdeleted(source)
            seen["drag_alive"] = not sip.isdeleted(drag)
            seen["overlays_alive"] = not any(sip.isdeleted(o) for o in overlays)
            seen["overlays_hidden"] = not any(o.isVisible() for o in overlays if not sip.isdeleted(o))
            seen["frame"] = player._screenshot_frame
            loop.quit()

        QTimer.singleShot(0, getattr(player, closer))        # closeEvent → _screenshot_close(immediate=True) — 끌기 루프가 돌림
        QTimer.singleShot(50, probe)
        loop.exec_()
        return Qt.IgnoreAction

    player._screenshot_exec_drag = exec_drag
    player.start_screenshot()
    frame = player._screenshot_frame
    QTest.mousePress(toolbar_button(player, "shotDrag"), Qt.LeftButton)
    assert wait_until(lambda: "frame" in seen and player._screenshot_drag_frame is None)
    assert seen["source_alive"] and seen["drag_alive"] and seen["overlays_alive"]     # 끄는 동안 살아 있음
    assert seen["overlays_hidden"] and seen["frame"] is None                         # 그래도 닫힘 — 숨고 잊힘
    assert player._screenshot_frame is None and not frame.is_open
    assert dialogs.criticals == []
    assert wait_until(lambda: all(sip.isdeleted(o) for o in seen["overlays"]))    # exec_가 돌아온 뒤(바깥 루프) 지워짐
    assert sip.isdeleted(frame)


def test_shut_frame_keeps_its_windows_until_close(player):
    """틀의 shut — 닫기의 앞 절반(닫힘·숨김·신호 끊기), 지우기는 뒤의 close가: 미뤄 둔 지우기를 비워도 창이 남음."""
    player.start_screenshot()
    frame = player._screenshot_frame
    overlays = list(frame.overlays)
    frame.shut()
    QApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert not frame.is_open and not any(sip.isdeleted(o) or o.isVisible() for o in overlays)
    assert not sip.isdeleted(frame)
    frame.shut()                                            # 여러 번 불러도 됨
    player._screenshot_frame = None
    frame.close()
    QApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert all(sip.isdeleted(o) for o in overlays) and sip.isdeleted(frame)


def test_drag_failure_puts_the_frame_away_with_traceback(player, dialogs):
    player._screenshot_grab = fake_grab([], player)
    player._screenshot_button_down = lambda: True

    def exec_drag(drag):
        raise RuntimeError("대역 끌기 실패")

    player._screenshot_exec_drag = exec_drag
    player.start_screenshot()
    frame = player._screenshot_frame
    drag_and_wait(player)
    assert len(dialogs.criticals) == 1
    text = dialogs.criticals[0]
    assert "Traceback" in text and "대역 끌기 실패" in text and "스크린샷을 끌지 못했습니다" in text
    assert player._screenshot_frame is frame and frame.is_away and frame.away_reason == "error"
    assert player._screenshot_drag_frame is None


def test_drag_encoder_failure_takes_the_failure_path(player, dialogs, monkeypatch):
    """JPG 인코더 예외는 삼키지 않고 끌기 실패 길로 — 트레이스백 + 오류 창 1회, 틀은 자리 비움(오류)."""
    def boom(image):
        raise OSError("encoder exploded")

    monkeypatch.setattr(player_screenshot.screenshot_encode, "jpeg_bytes", boom)
    drags = []
    player._screenshot_grab = fake_grab([], player)
    player._screenshot_button_down = lambda: True
    player._screenshot_exec_drag = lambda drag: drags.append(drag) or Qt.IgnoreAction
    player.start_screenshot()
    frame = player._screenshot_frame
    drag_and_wait(player)
    assert drags == [] and len(dialogs.criticals) == 1
    text = dialogs.criticals[0]
    assert "Traceback" in text and "encoder exploded" in text and "스크린샷을 끌지 못했습니다" in text
    assert frame.is_away and frame.away_reason == "error"


# --- 단추 상태 ---

class FakeUser32:
    def __init__(self, swapped, states):
        self.swapped = swapped
        self.states = states          # vk → GetAsyncKeyState 값
        self.asked = []

    def GetSystemMetrics(self, index):
        assert index == 23            # SM_SWAPBUTTON
        return 1 if self.swapped else 0

    def GetAsyncKeyState(self, vk):
        self.asked.append(vk)
        return self.states.get(vk, 0)


def test_left_button_down_on_windows_respects_swapped_buttons(monkeypatch):
    fake = FakeUser32(swapped=True, states={2: 0x8000, 1: 0})
    monkeypatch.setattr(screenshot_drag, "_windows_user32", lambda: fake)
    assert screenshot_drag.left_button_down("win32") is True and fake.asked == [2]      # 왼손잡이 — 주 단추는 물리적 오른쪽(VK 2)
    fake = FakeUser32(swapped=False, states={1: 0x8001, 2: 0x8000})
    monkeypatch.setattr(screenshot_drag, "_windows_user32", lambda: fake)
    assert screenshot_drag.left_button_down("win32") is True and fake.asked == [1]
    fake = FakeUser32(swapped=False, states={1: 0x0001})     # 아랫 비트(지난번 뒤 눌린 적 있음)는 세지 않음 — 0x8000만
    monkeypatch.setattr(screenshot_drag, "_windows_user32", lambda: fake)
    assert screenshot_drag.left_button_down("win32") is False


def test_left_button_down_elsewhere_reads_qt(qapp):
    widget = QWidget()
    for platform in ("darwin", "linux"):
        QTest.mousePress(widget, Qt.LeftButton)
        assert screenshot_drag.left_button_down(platform) is True
        QTest.mouseRelease(widget, Qt.LeftButton)
        assert screenshot_drag.left_button_down(platform) is False      # 누른 단추 없음


# --- 이 앱 창에 놓기 ---

def drop_target(player, where):
    """놓는 곳 — "video"(영상 영역), "sidebar"(Mov 목록), "window"(창 본문). 스크롤 영역은 뷰포트에 놓음."""
    widget = {"video": player.videoWidget, "sidebar": player.sidebar, "window": player}[where]
    return widget.viewport() if where in ("video", "sidebar") else widget


def deliver_drag(player, where, mime):
    """Qt가 보내는 순서(DragEnter → DragMove → Drop)로 그 자리에 보냄 (tests/test_sequence_frame_open.py의 deliver_drag와 같은 방식 —
    받아 주는 부모를 찾는 것·드롭을 받은 위젯에 건네는 것은 Qt가 함). 플레이어가 끌기를 받았는지(DragEnter·Drop 중 하나라도 수락)를 돌려줌."""
    target = drop_target(player, where)
    enter = QDragEnterEvent(QPoint(5, 5), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
    QApplication.sendEvent(target, enter)
    move = QDragMoveEvent(QPoint(5, 5), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
    move.setAccepted(enter.isAccepted())        # 실제 창은 DragEnter의 수락 여부를 DragMove에 이어 줌
    QApplication.sendEvent(target, move)
    drop = QDropEvent(QPointF(5, 5), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
    QApplication.sendEvent(target, drop)
    return enter.isAccepted() or drop.isAccepted()


def handler_accepts(player, where, mime):
    """놓기 처리기를 직접 부름(Qt의 대상 고르기 없이 — 처리기 하나하나의 가드) → 수락한 이벤트가 있었는지."""
    events = [QDragEnterEvent(QPoint(5, 5), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier),
              QDragMoveEvent(QPoint(5, 5), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier),
              QDropEvent(QPointF(5, 5), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)]
    events[1].setAccepted(True)                 # 앞 DragEnter가 수락된 것처럼 — 처리기가 거둬야 함
    if where == "video":
        widget = player.videoWidget
        widget.dragEnterEvent(events[0]); widget.dragMoveEvent(events[1]); widget.dropEvent(events[2])
    elif where == "window":
        player.dragEnterEvent(events[0]); player.dropEvent(events[2])
        events = [events[0], events[2]]          # 창 본문에는 dragMoveEvent 처리기가 없음
    else:
        assert player.eventFilter(player.sidebar, events[0]) is True
        assert player.eventFilter(player.sidebar, events[2]) is True
        events = [events[0], events[2]]          # Mov 목록의 eventFilter는 DragEnter·Drop만 받음
    return any(e.isAccepted() for e in events)


def mov_names(player):
    return [player.sidebar.item(i).text() for i in range(player.sidebar.count())]


@pytest.mark.parametrize("where", ["video", "sidebar", "window"])
def test_own_drag_dropped_on_the_player_is_ignored(player, where, monkeypatch, tmp_path, tmp_png):
    opened = []; monkeypatch.setattr(player, "open_file", lambda *a, **k: opened.append(a))
    mime = screenshot_drag.drag_mime(small_image(), str(tmp_png))
    accepted = deliver_drag(player, where, mime)          # DragEnter → DragMove → Drop
    assert accepted is False and opened == []
    # 표지만 봄 — 표지가 있으면 영상 URL이어도 받지 않음 (처리기를 하나씩 직접 불러도: 받았다면 열거나 목록에 넣었을 것)
    marked_movie = screenshot_drag.drag_mime(small_image(), write_test_video(str(tmp_path / "movs" / "a.mov")))
    assert deliver_drag(player, where, marked_movie) is False
    assert handler_accepts(player, where, marked_movie) is False
    assert opened == [] and mov_names(player) == []


@pytest.mark.parametrize("where", ["video", "sidebar", "window"])
def test_other_file_drops_still_open(player, where, monkeypatch, tmp_path, tmp_png, dialogs):
    """표지 없는 같은 내용(그림 + PNG URL)은 지금처럼 받음 — 표지만 봄. 표지 없는 영상 URL은 지금처럼 열림(목록이면 넣음)."""
    opened = []; monkeypatch.setattr(player, "open_file", lambda side, path=None, *a, **k: opened.append((side, path)))
    plain = QMimeData()
    plain.setImageData(small_image())
    plain.setUrls([QUrl.fromLocalFile(str(tmp_png))])
    assert deliver_drag(player, where, plain) is True
    mov = write_test_video(str(tmp_path / "movs" / "a.mov"))
    movie = QMimeData()
    movie.setImageData(small_image())
    movie.setUrls([QUrl.fromLocalFile(mov)])
    assert deliver_drag(player, where, movie) is True
    if where == "sidebar":
        assert mov_names(player) == ["a.mov"] and opened == []
    else:
        assert [side for side, _path in opened] == ["A"] and os.path.basename(opened[0][1]) == "a.mov"


# --- Windows 셸 끌기 (run_drag의 win32 갈래 — 셸 끌기 함수는 대역; 진짜 SHDoDragDrop은 어떤 시험도 부르지 않음) ---

DROP, CANCEL = windows_shell_drag.DRAGDROP_S_DROP, windows_shell_drag.DRAGDROP_S_CANCEL


class FakeDrag:
    """QDrag 대역 — 끌기 내용만 진짜(QMimeData), exec_·deleteLater는 불린 것을 적음."""

    def __init__(self, mime, result=Qt.MoveAction):
        self.mime = mime
        self.result = result
        self.executed = []
        self.deleted = 0

    def mimeData(self):
        return self.mime

    def exec_(self, actions):
        self.executed.append(actions)
        return self.result

    def deleteLater(self):
        self.deleted += 1


def url_mime(*urls):
    mime = QMimeData()
    mime.setUrls(list(urls))
    return mime


def file_mime(path):
    return url_mime(QUrl.fromLocalFile(str(path)))


@pytest.mark.parametrize("hr, effect, action, word", [
    (DROP, 1, Qt.CopyAction, "놓음"),           # 받는 쪽이 복사로 받음
    (DROP, 5, Qt.CopyAction, "놓음"),           # 복사 비트가 다른 효과와 함께 와도 복사
    (DROP, 0, Qt.IgnoreAction, "놓음"),         # 놓았지만 받는 쪽이 아무것도 안 함
    (DROP, 2, Qt.IgnoreAction, "놓음"),         # 복사가 아닌 효과
    (CANCEL, 0, Qt.IgnoreAction, "취소"),
])
def test_run_drag_on_windows_drags_the_file_with_the_shell(qapp, tmp_png, capsys, hr, effect, action, word):
    calls = []
    drag = FakeDrag(screenshot_drag.drag_mime(small_image(), str(tmp_png)))      # 플레이어가 만드는 내용 그대로(그림 + URL + 표지)
    result = screenshot_drag.run_drag(drag, platform="win32", shell_drag=lambda *args: calls.append(args) or (hr, effect))
    assert calls == [(str(tmp_png),)]           # 그 파일의 경로 하나(그 OS의 구분자)뿐 — 창 핸들은 넘기지 않음(셸의 기본 끌기 모양)
    assert result == action
    assert drag.executed == []                  # QDrag는 실행하지 않음
    assert drag.deleted == 1                    # 실행하지 않은 QDrag는 Qt가 지우지 않으므로 여기서 지움
    assert f"[스크린샷] Windows 셸 끌기: {word} 효과 {effect}\n" in capsys.readouterr().out


def test_run_drag_on_windows_counts_as_own_drag_only_while_the_shell_drag_runs(qapp, tmp_png):
    seen = []

    def shell(path):
        seen.append(screenshot_files.is_own_drag([]))      # 셸 객체에는 표지가 없음 — 형식 목록이 비어도 참이어야 함
        return DROP, 1

    assert not screenshot_files.is_own_drag([])
    screenshot_drag.run_drag(FakeDrag(file_mime(tmp_png)), platform="win32", shell_drag=shell)
    assert seen == [True] and not screenshot_files.is_own_drag([])


def test_run_drag_on_windows_lets_a_shell_failure_through_and_clears_own_drag(qapp, tmp_png):
    def broken(path):
        assert screenshot_files.is_own_drag([])
        raise OSError("SHDoDragDrop exploded")

    drag = FakeDrag(file_mime(tmp_png))
    with pytest.raises(OSError, match="SHDoDragDrop exploded"):
        screenshot_drag.run_drag(drag, platform="win32", shell_drag=broken)
    assert not screenshot_files.is_own_drag([])
    assert drag.executed == [] and drag.deleted == 1          # Qt 끌기로 바꾸지 않음


def test_run_drag_on_windows_needs_exactly_one_local_file(qapp, tmp_path):
    calls = []
    local = [QUrl.fromLocalFile(str(tmp_path / name)) for name in ("a.jpg", "b.jpg")]
    for urls in ([], local, [QUrl("https://example.com/shot.jpg")]):         # 없음 · 둘 · 로컬 파일이 아님
        drag = FakeDrag(url_mime(*urls))
        with pytest.raises(ValueError, match="로컬 파일 URL 하나"):
            screenshot_drag.run_drag(drag, platform="win32", shell_drag=lambda *args: calls.append(args) or (DROP, 1))
        assert drag.executed == [] and drag.deleted == 1
    assert calls == [] and not screenshot_files.is_own_drag([])


@pytest.mark.parametrize("platform", ["darwin", "linux"])
def test_run_drag_elsewhere_executes_the_qdrag(qapp, tmp_png, capsys, platform):
    calls = []
    drag = FakeDrag(screenshot_drag.drag_mime(small_image(), str(tmp_png)), result=Qt.MoveAction)
    result = screenshot_drag.run_drag(drag, platform=platform, shell_drag=lambda *args: calls.append(args) or (DROP, 1))
    assert result == Qt.MoveAction and drag.executed == [Qt.CopyAction]      # 예전 그대로 exec_(Qt.CopyAction)의 결과
    assert calls == [] and drag.deleted == 0 and "셸 끌기" not in capsys.readouterr().out


def test_run_drag_reads_the_platform_and_uses_the_shell_module_by_default(qapp, tmp_png, monkeypatch):
    assert screenshot_drag.windows_shell_drag is windows_shell_drag          # 모듈 맨 위 import — 빌드한 Windows 앱에 들어가게
    calls = []
    monkeypatch.setattr(windows_shell_drag, "drag_file", lambda *args: calls.append(args) or (CANCEL, 0))
    monkeypatch.setattr(screenshot_drag, "sys", platform_sys("win32"))
    assert screenshot_drag.run_drag(FakeDrag(file_mime(tmp_png))) == Qt.IgnoreAction
    assert calls == [(str(tmp_png),)]
    monkeypatch.setattr(screenshot_drag, "sys", platform_sys("darwin"))
    drag = FakeDrag(file_mime(tmp_png))
    assert screenshot_drag.run_drag(drag) == Qt.MoveAction and drag.executed == [Qt.CopyAction] and len(calls) == 1


def test_run_drag_on_windows_disposes_of_the_unexecuted_qdrag(qapp, tmp_png):
    source = QWidget()
    drag = QDrag(source)
    drag.setMimeData(screenshot_drag.drag_mime(small_image(), str(tmp_png)))
    drag.setPixmap(screenshot_drag.drag_pixmap(small_image()))
    assert screenshot_drag.run_drag(drag, platform="win32", shell_drag=lambda path: (DROP, 1)) == Qt.CopyAction
    assert not sip.isdeleted(drag)              # 바로 지우지 않음 — 다음 이벤트 차례에(Qt가 실행한 QDrag를 지우는 방식과 같음)
    QApplication.sendPostedEvents(drag, QEvent.DeferredDelete)
    assert sip.isdeleted(drag) and not sip.isdeleted(source)


@pytest.mark.parametrize("where", ["video", "sidebar", "window"])
def test_drops_on_the_player_are_refused_while_own_drag_is_in_progress(player, where, monkeypatch, tmp_path, tmp_png, dialogs):
    """Windows 셸 끌기의 객체에는 이 앱의 표지가 없음 — 끄는 동안은 표지 없는 끌기(그림 + 파일 URL)도 받지 않고, 끝나면 지금처럼 받음."""
    opened = []; monkeypatch.setattr(player, "open_file", lambda side, path=None, *a, **k: opened.append((side, path)))
    plain = QMimeData()
    plain.setImageData(small_image())
    plain.setUrls([QUrl.fromLocalFile(str(tmp_png))])
    movie = file_mime(write_test_video(str(tmp_path / "movs" / "a.mov")))
    assert not screenshot_files.is_own_drag(plain.formats()) and not screenshot_files.is_own_drag(movie.formats())
    with screenshot_files.own_drag_in_progress():
        assert deliver_drag(player, where, plain) is False
        assert deliver_drag(player, where, movie) is False and handler_accepts(player, where, movie) is False
        assert opened == [] and mov_names(player) == []
    assert deliver_drag(player, where, plain) is True
    assert deliver_drag(player, where, movie) is True
    if where == "sidebar":
        assert mov_names(player) == ["a.mov"] and opened == []
    else:
        assert [side for side, _path in opened] == ["A"] and os.path.basename(opened[0][1]) == "a.mov"


def test_windows_shell_drag_through_the_player(player, dialogs, capsys):
    """끌기 단추 → 찍기 → run_drag의 win32 갈래(셸 함수만 대역): 방금 쓴 JPG의 경로를 셸에 넘기고, 끄는 동안 이 앱 창은 그 놓기를 받지
    않으며, 끝나면 기록 두 줄(셸 끌기 결과 + 끌기 줄)과 함께 틀이 돌아옴."""
    seen = []

    def shell(path):
        seen.append((path, os.path.isfile(path), deliver_drag(player, "video", file_mime(path))))     # 셸 객체처럼 표지 없는 내용
        return DROP, 1

    player._screenshot_button_down = lambda: True
    player._screenshot_exec_drag = lambda drag: screenshot_drag.run_drag(drag, platform="win32", shell_drag=shell)
    player._screenshot_grab = fake_grab([], player)
    player.start_screenshot()
    frame = player._screenshot_frame
    drag_and_wait(player)
    [(path, existed, accepted)] = seen
    assert existed and path.endswith(".jpg") and accepted is False
    assert pathlib.Path(path).parent.parent == pathlib.Path(screenshot_files.folder())
    out = capsys.readouterr().out
    assert "[스크린샷] Windows 셸 끌기: 놓음 효과 1\n" in out
    assert f"파일 {os.path.basename(path)} (결과 1 — 참고용)" in out
    assert dialogs.messages == [] and not screenshot_files.is_own_drag([])
    assert player._screenshot_frame is frame and not frame.is_away and active_overlay(frame).isVisible()
