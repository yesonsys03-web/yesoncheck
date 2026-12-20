"""Settings → '재생 디코더 (Mac)' 하위 메뉴 — 2026-12-08부터 VideoToolbox·ffmpeg를 고르는 두 항목이 없음(사용자 결정: Mac은 늘 VideoToolbox).

- 하위 메뉴는 macOS에서만 만든다(sys.platform == "darwin"): 이름 '재생 디코더 (Mac)' 그대로, 안에는 '빠른 탐색'·'4K H.264 메모리 ▸' 둘(구분선 없음).
  Mac 전용 시험은 Windows CI에서 skip하고, 메뉴가 없음·Settings가 그대로임은 sys.platform을 win32·linux로 바꾼 뒤 만든 창으로 어느 플랫폼에서나 본다.
- 고르기 API(set_playback_decoder·decoder_actions·decoder_action_group)는 없음. 남는 것: 네이티브 그리기 실패 때 이 창만 ffmpeg로 바꾸는 자동 전환
  (_on_stream_paint_failed → _swap_captures_and_settle_latch — 바꿔 끼운 뒤 걸쇠를 풀고, finally로 _sync_decoder_menu)과, _sync_decoder_menu가 남은 두
  항목(빠른 탐색·4K H.264 메모리)을 유효 디코더·언어에 맞추는 일(메뉴를 만들 때·언어를 바꾼 뒤·자동 전환 뒤).
conftest가 YESONCHECK_MAC_NATIVE=off를 고정하므로 자동 전환을 보는 시험은 auto(delenv)하고, HOME은 conftest가 시험마다 빈 폴더로 돌린다.
"""

import os
import sys

import numpy as np
import pytest
from PyQt5.QtGui import QImage, QPainter
from PyQt5.QtWidgets import QMessageBox, QStyleOptionGraphicsItem

from tests.native_fakes import fake_native_player, new_player  # noqa: F401 (픽스처 — new_player는 fake_native_player가 요청함)
from tests.test_work_paths_ui import make_config
from yesoncheck import mac_fast_seek, mac_h264_cache, mac_native_gate, mac_prefs, paths, player_base, screenshot_save, ui_text
from yesoncheck.mac_native_gate import NATIVE_MODE_ENV, SOURCE_GL_FALLBACK, effective_decoder, preferred_decoder

mac_only = pytest.mark.skipif(sys.platform != "darwin", reason="Mac 전용 메뉴")

MENU_TEXT = "재생 디코더 (Mac)"
REMOVED_LABELS = ("VideoToolbox (기본)", "ffmpeg (예전 방식)")  # 2026-12-08에 뺀 두 항목의 한국어 글

# macOS가 아닐 때의 Settings 메뉴 전체(글·툴팁·구분선·체크 가능) — 이 변경 앞(b031a61)에서 기록한 그대로 (Windows·Linux는 글자 하나 안 바뀜).
# OFF_MAC_SETTINGS는 paths.IS_WINDOWS(가져올 때 정함 — Mac·Linux에서 거짓)가 거짓인 창의 것. 진짜 Windows(참)에서는 창이 '슬라이더 썸네일' 다음·
# 언어 메뉴의 구분선 앞에 '공유 설정 폴더 변경...'을 더함(player_base.create_menu_bar의 `if paths.IS_WINDOWS` — b031a61에서도 같은 글·자리) —
# off_mac_settings가 그 값을 따라 넣음. 2026-12-16(Task 8)부터 '슬라이더 썸네일' 바로 다음(공유 설정 항목보다 앞)에 '스크린샷 저장 폴더' 하위 메뉴도 이 기록에
# 들어 있음 — 모든 플랫폼에 만드는 메뉴(player_base.create_menu_bar의 _add_screenshot_folder_menu)라 SCREENSHOT_FOLDER_ENTRY·screenshot_folder_dump로 넣음. 툴팁은 Qt 기본(글에서 '...'를 뗀 것)이라 menu_dump가 빈 글로 바꾸지 않음.
_PREFS_TIP = "이 PC의 설정 파일(prefs.json)에 저장합니다 — 다음에 여는 창부터 적용됩니다"
_LANG_TIP = "환경 변수 YESONCHECK_LANGUAGE=ko 값이 우선합니다 — 지우고 앱을 다시 켜면 이 설정을 씁니다"
_HOVER_TIP = "슬라이더 위에 커서를 올리면 그 프레임의 작은 그림을 보여 줍니다 — 이 창은 바로, 이미 열린 다른 창은 다음에 켤 때부터"
_COMMON_TAIL = [
    ("슬라이더 썸네일", _HOVER_TIP, False, True),
    ("", "", True, False),
    ("언어 (Language)", "", False, False),
    [("한국어", _LANG_TIP, False, True), ("English", _LANG_TIP, False, True)],
]
OFF_MAC_SETTINGS = {
    "win32": [
        ("화면 그리기 (Windows)", "", False, False),
        [("CPU (기본)", _PREFS_TIP, False, True), ("GPU", _PREFS_TIP, False, True), ("", "", True, False), ("", "", False, False)],
        ("축소 필터 (Windows)", "", False, False),
        [("Linear (기본)", "예전 방식 — 가장 빠름. 영상을 반쯤으로 줄여 보면 가는 선이 고르지 않을 수 있습니다", False, True),
         ("고품질 (면적 평균)", "줄여 볼 때 가는 선이 고르게 보입니다 — 프레임마다 CPU로 줄이므로 4K 재생이 느려지면 Linear로 되돌리세요 (이 창에 바로 적용)",
          False, True)],
        *_COMMON_TAIL,
    ],
    "linux": list(_COMMON_TAIL),
}
SHARED_CONFIG_ENTRY = ("공유 설정 폴더 변경...", "공유 설정 폴더 변경", False, False)  # ui_text 'settings.shared_config' (ko), 툴팁은 Qt 기본
# 스크린샷 저장 폴더 하위 메뉴 줄 — ui_text 'settings.shot_folder'(ko), 툴팁은 Qt 기본
SCREENSHOT_FOLDER_ENTRY = ("스크린샷 저장 폴더", "", False, False)


def screenshot_folder_dump():
    """그 하위 메뉴의 안: 꺼진 첫 줄(설정이 없으면 기본 폴더 + ' (기본)' — player_screenshot_folder._sync_screenshot_folder_menu가 쓰는
    screenshot_save.default_folder()와 ui_text 'settings.shot_folder.default'), 구분선, 열기·바꾸기·기본 폴더로 (ui_text 'settings.shot_folder.open'·'.change'·'.reset', ko).
    기본 폴더는 sys.platform을 따르므로 가짜 플랫폼을 건 안에서 부를 것."""
    path_line = ui_text.text("settings.shot_folder.default", path=screenshot_save.default_folder())
    return [(path_line, "", False, False), ("", "", True, False),
            ("저장 폴더 열기", "", False, False), ("저장 폴더 바꾸기…", "", False, False), ("기본 폴더로", "", False, False)]


def off_mac_settings(platform):
    """macOS가 아닌 창의 Settings 기록값 — paths.IS_WINDOWS가 참이면(진짜 Windows, 또는 시험이 바꿔 끼움) '슬라이더 썸네일' 다음에 스크린샷 저장 폴더 하위 메뉴, 그 다음에 공유 설정 항목."""
    expected = list(OFF_MAC_SETTINGS[platform])
    at = expected.index(_COMMON_TAIL[0]) + 1
    expected[at:at] = [SCREENSHOT_FOLDER_ENTRY, screenshot_folder_dump()]
    if paths.IS_WINDOWS:
        expected.insert(at + 2, SHARED_CONFIG_ENTRY)
    return expected


def settings_menu(player):
    [action] = [a for a in player.menuBar().actions() if a.text() == "&Settings"]
    return action.menu()


def decoder_submenu(player):
    [action] = [a for a in settings_menu(player).actions() if a.text() == MENU_TEXT]
    return action.menu()


def menu_dump(menu):
    """메뉴의 항목마다 (글, 툴팁 — 글과 같으면(Qt 기본) 빈 글, 구분선, 체크 가능), 하위 메뉴는 그 뒤에 list로."""
    out = []
    for action in menu.actions():
        tip = action.toolTip() if action.toolTip() != action.text().replace("&", "") else ""
        out.append((action.text(), tip, action.isSeparator(), action.isCheckable()))
        if action.menu() is not None:
            out.append(menu_dump(action.menu()))
    return out


def every_action_text(menu):
    texts = []
    for action in menu.actions():
        texts.append(action.text())
        if action.menu() is not None:
            texts.extend(every_action_text(action.menu()))
    return texts


def entries_state(player):
    """남은 두 항목의 (활성, 툴팁) — 빠른 탐색 항목, 4K H.264 메모리 하위 메뉴의 항목.
    하위 메뉴 안의 여섯 항목도 하위 메뉴 줄과 같은 활성인지 여기서 늘 봄 — Mac 메뉴 막대는 하위 메뉴 줄만 끄면 다시 켜지므로 안 항목도 꺼야 함(F2)."""
    h264 = player.h264_cache_menu.menuAction()
    assert [a.isEnabled() for a in player.h264_cache_actions.values()] == [h264.isEnabled()] * len(mac_h264_cache.PERCENTS)
    return ((player.fast_seek_action.isEnabled(), player.fast_seek_action.toolTip()), (h264.isEnabled(), h264.toolTip()))


def write_prefs(text):
    path = mac_prefs.prefs_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    return path


def read_text(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


@pytest.fixture
def auto(monkeypatch):
    """토글 auto — conftest의 YESONCHECK_MAC_NATIVE=off 고정을 풂 (유효 디코더가 캐시를 따르게 — 자동 전환이 바꿀 수 있게)."""
    monkeypatch.delenv(NATIVE_MODE_ENV, raising=False)


@pytest.fixture
def make_player(new_player, dialogs, tmp_path):  # noqa: F811 (new_player: 픽스처)
    """창 하나를 만드는 함수 — 메뉴는 만들 때의 캐시·환경 변수로 상태를 정하므로 시험이 그 앞을 차린 뒤 부름."""
    return lambda: new_player(make_config(str(tmp_path), {}))


@pytest.fixture
def spies(monkeypatch):
    """플레이어의 swap_movie_captures_for_decoder·스트림 아이템의 reset_failure를 기록하는 대역으로 바꾸는 함수 → 기록 list.
    swap 기록에는 그때의 캐시를 함께 남김 — 새 디코더로 다시 열려면 캐시가 swap보다 먼저여야 함."""
    events = []

    def install(player, swap_result=True):
        def swap():
            events.append(("swap", preferred_decoder()))
            return swap_result

        monkeypatch.setattr(player, "swap_movie_captures_for_decoder", swap)
        if player.videoWidget.video_item_stream:
            monkeypatch.setattr(player.videoWidget.video_item, "reset_failure", lambda: events.append(("reset",)))
        return events

    return install


def paint_on_raster(item):
    """아이템을 raster QImage에 그림 — 중첩 이벤트 루프(창)가 도는 동안의 paint 대역. 스트림 아이템은 GL 엔진이 아니라 실패(_fail)하거나, 걸쇠가 걸려 있으면 아무것도 안 함."""
    target = QImage(16, 16, QImage.Format_ARGB32)
    painter = QPainter(target)
    try:
        item.paint(painter, QStyleOptionGraphicsItem(), None)
    finally:
        painter.end()


def forbid_save(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError(f"설정 파일에 쓰면 안 됩니다: {args}")

    monkeypatch.setattr(mac_prefs, "update_pref", forbidden)


# ---------------------------------------------------------------- 메뉴 모양

@mac_only
def test_menu_is_the_first_settings_item_on_mac(make_player, auto):
    """Settings의 첫 항목이 '재생 디코더 (Mac)'(이름 그대로) — 안에는 '빠른 탐색'·'4K H.264 메모리' 둘뿐(구분선 없음)."""
    player = make_player()
    texts = [a.text() for a in settings_menu(player).actions()]
    assert texts[0] == MENU_TEXT
    every = decoder_submenu(player).actions()
    assert [a.text() for a in every] == ["빠른 탐색", "4K H.264 메모리"]
    assert not any(a.isSeparator() for a in every)


@mac_only
def test_decoder_submenu_has_only_fast_seek_and_h264_memory(make_player, auto):
    """하위 메뉴의 항목은 정확히 fast_seek_action과 h264_cache_menu의 항목 — 구분선·VideoToolbox/ffmpeg를 고르는 체크 항목이 없음
    (Settings 어디에도 그 두 글이 없음). 체크 가능한 항목은 빠른 탐색 하나."""
    player = make_player()
    every = decoder_submenu(player).actions()
    assert every == [player.fast_seek_action, player.h264_cache_menu.menuAction()]
    assert [a for a in every if a.isSeparator()] == []
    assert [a for a in every if a.isCheckable()] == [player.fast_seek_action]
    texts = every_action_text(settings_menu(player))
    for label in REMOVED_LABELS + ("VideoToolbox (default)", "ffmpeg (legacy)"):
        assert label not in texts


def test_player_has_no_decoder_choice_api(make_player):
    """고르기 API가 남아 있지 않음 — 어느 플랫폼에서나: 플레이어의 set_playback_decoder·decoder_actions·decoder_action_group, player_base의
    고르기·저장·재시도 상수, mac_native_gate의 설정 키·옛 출처, 글자 표의 두 항목·그 툴팁 키. 남는 것: 하위 메뉴 이름 키와 자동 전환."""
    player = make_player()
    for name in ("set_playback_decoder", "decoder_actions", "decoder_action_group", "_latched_under_ffmpeg"):
        assert not hasattr(player, name), name
    for name in ("DECODER_ACTION_KEYS", "DECODER_SOURCE_KEYS", "DECODER_SAVE_TITLE", "DECODER_RETRY_LOG"):
        assert not hasattr(player_base, name), name
    for name in ("PREF_KEY", "SOURCE_PREFS", "SOURCE_FALLBACK"):
        assert not hasattr(mac_native_gate, name), name
    for key in ("settings.decoder.videotoolbox", "settings.decoder.ffmpeg", "settings.decoder.tip", "settings.decoder.env_tip.on",
                "settings.decoder.env_tip.off", "settings.decoder.source.fallback", "settings.decoder.source.gl_fallback"):
        assert key not in ui_text.TEXTS, key
    assert player_base.DECODER_MENU_KEY == "settings.decoder" and ui_text.TEXTS["settings.decoder"]["ko"] == MENU_TEXT
    assert callable(player._on_stream_paint_failed) and callable(player._swap_captures_and_settle_latch)
    assert player_base.KEEP_LATCH_LOG and player_base.GL_FALLBACK_LOG


@mac_only
def test_fast_seek_and_h264_items_still_sync_without_decoder_items(make_player, auto, spies, monkeypatch):
    """두 항목이 없어도 _sync_decoder_menu가 남은 두 항목을 맞춤(조기 반환 없음) — 부르는 세 자리 모두:
    ① 메뉴를 만들 때: 빠른 탐색 활성 + TIP, 4K H.264 메모리는 이 창(offscreen raster — 색이 걸리지 않음)이라 비활성 + COLOR_OFF.
    ② 언어를 바꾼 뒤(retranslate_settings_menus): 빠른 탐색의 툴팁이 English(_menu_text가 툴팁 키 없이 적어 두므로 맞춤 함수만 넣음).
    ③ 자동 전환 뒤(_on_stream_paint_failed → _swap_captures_and_settle_latch의 finally): 둘 다 비활성 + '이 창은 ffmpeg 방식으로 재생 중' 툴팁.

    깨지는 변경: _sync_decoder_menu 맨 앞에 '디코더 항목이 없으면 돌아감'을 되돌리면 ①②③ 모두."""
    monkeypatch.delenv(mac_fast_seek.MODE_ENV, raising=False)  # conftest의 YESONCHECK_MAC_FAST_SEEK=off를 풂 (그 환경 변수 툴팁이 아니라 TIP이 보이게)
    player = make_player()
    assert entries_state(player) == ((True, ui_text.text(mac_fast_seek.TIP_KEY)),
                                     (False, ui_text.text(mac_h264_cache.COLOR_OFF_TIP_KEY)))

    player.set_ui_language("en")
    assert player.fast_seek_action.toolTip() == ui_text.TEXTS[mac_fast_seek.TIP_KEY]["en"]
    assert player.h264_cache_menu.menuAction().toolTip() == ui_text.TEXTS[mac_h264_cache.COLOR_OFF_TIP_KEY]["en"]
    player.set_ui_language("ko")

    events = spies(player)
    player._on_stream_paint_failed(True)
    assert events[0] == ("swap", "ffmpeg") and effective_decoder() == ("ffmpeg", SOURCE_GL_FALLBACK)
    assert entries_state(player) == ((False, "이 창은 ffmpeg 방식으로 재생 중이라 쓰이지 않습니다 (VideoToolbox로 재생할 때만)"),
                                     (False, "이 창은 ffmpeg 방식으로 재생 중이라 쓰이지 않습니다"))
    assert entries_state(player) == ((False, ui_text.text(mac_fast_seek.NOT_VT_TIP_KEY)),
                                     (False, ui_text.text(mac_h264_cache.NOT_NATIVE_TIP_KEY)))


@pytest.mark.parametrize("platform", ["win32", "linux"])
def test_no_decoder_menu_off_mac(make_player, monkeypatch, platform):
    """macOS가 아니면 하위 메뉴를 만들지 않음 — 빠른 탐색·4K H.264 메모리도 없음. 맞춤 함수는 할 일이 없음(예외 없이 끝남).
    가짜 플랫폼은 창을 만드는 동안만 — 창을 닫는(픽스처 끝) 길은 진짜 플랫폼으로."""
    with monkeypatch.context() as m:
        m.setattr(sys, "platform", platform)
        player = make_player()
        player._sync_decoder_menu()
    assert MENU_TEXT not in [a.text() for a in settings_menu(player).actions()]
    assert player.fast_seek_action is None and player.h264_cache_menu is None and player.h264_cache_actions == {}


@pytest.mark.parametrize("platform, windows_paths", [("win32", "as_is"), ("win32", "forced"), ("linux", "as_is")])
def test_settings_menu_off_mac_is_unchanged(make_player, monkeypatch, platform, windows_paths):
    """macOS가 아니면 Settings 메뉴 전체(글·툴팁·구분선·체크 가능, 하위 메뉴 포함)가 이 변경 앞에 기록한 것(+ 2026-12-16 스크린샷 저장 폴더 하위 메뉴)과 같음."""
    with monkeypatch.context() as m:
        m.setattr(sys, "platform", platform)
        if windows_paths == "forced":
            m.setattr(paths, "IS_WINDOWS", True)
        player = make_player()
        assert menu_dump(settings_menu(player)) == off_mac_settings(platform)
        assert (player.shared_config_action is not None) == paths.IS_WINDOWS


# ---------------------------------------------------------------- 자동 전환의 헬퍼 (_swap_captures_and_settle_latch)

@mac_only
def test_gl_fallback_with_pixmap_item_swaps_without_reset(fake_native_player, auto, spies, dialogs):
    """픽스맵 아이템(YESONCHECK_VIDEO_ITEM=pixmap — 걸쇠가 없음)이면 걸쇠 풀기 없이 캐시·바꿔 끼움만(바꿔 끼울 때 캐시는 이미 ffmpeg), 메뉴는 맞춤."""
    rig = fake_native_player(video_item="pixmap")
    player = rig.player
    assert not player.videoWidget.video_item_stream
    events = spies(player)
    player._on_stream_paint_failed(True)
    assert events == [("swap", "ffmpeg")]
    assert effective_decoder() == ("ffmpeg", SOURCE_GL_FALLBACK)
    assert not player.fast_seek_action.isEnabled() and dialogs.messages == []


@mac_only
def test_swap_window_does_not_relatch_the_released_item(fake_native_player, auto, dialogs, monkeypatch):
    """GL 그리기 실패로 걸쇠가 걸린 스트림 아이템: 자동 전환이 바꿔 끼우는 동안 창을 띄우고(열기·ffprobe 실패 — 모달의 중첩 이벤트 루프) 그 루프가
    아직 옛(실패하는) 프레임을 그려도 걸쇠가 걸린 채라 다시 실패하지 않음 → 끝에 걸쇠가 풀려 있고 알린 실패는 처음 1번뿐 (Ruling 9 — 걸쇠는 바꿔 끼운 뒤 풂).

    깨지는 변경: reset_failure를 swap 앞에서 부르면 창 안의 paint가 다시 실패해 걸쇠가 다시 걸리고(_failed True) 실패 창이 하나 더 뜸.
    아이템의 실패 콜백은 끄고 처리기를 직접 부름(콜백이 켜져 있으면 첫 실패가 이미 전환함). 바꿔 끼움 대역은 창 뒤에 새 RGB 프레임을 검(진짜
    바꿔 끼움처럼 — 네이티브 프레임이 남은 채 ffmpeg면 걸쇠를 일부러 풀지 않으므로(되풀이 방지, Ruling 11) 그 경우는 이 순서 시험이 아님)."""
    rig = fake_native_player()
    player = rig.player
    item = player.videoWidget.video_item
    item.set_failure_callback(None)
    paint_on_raster(item)  # 옛 프레임을 그리다 실패 → 걸쇠
    player.timer.stop()
    from PyQt5.QtWidgets import QApplication
    QApplication.processEvents()
    assert item._failed and item.failure_count == 1
    dialogs.messages.clear()

    def swap_with_window():
        QMessageBox.critical(player, "재생 디코더를 바꾸지 못함", "가짜 열기 실패")  # 모달 — 그 루프가 아래 paint를 돌림
        paint_on_raster(item)  # 아직 옛 네이티브 프레임
        player.videoWidget.updateFrame(np.zeros((8, 16, 3), np.uint8), None)  # 바꿔 끼운 캡처의 RGB 프레임
        return True

    monkeypatch.setattr(player, "swap_movie_captures_for_decoder", swap_with_window)
    player._on_stream_paint_failed(True)
    QApplication.processEvents()
    assert item._failed is False and item.failure_count == 1
    assert [m[:2] for m in dialogs.messages] == [("critical", "재생 디코더를 바꾸지 못함")]  # 실패 창이 다시 뜨지 않음
    assert effective_decoder() == ("ffmpeg", SOURCE_GL_FALLBACK)


@mac_only
def test_swap_exception_still_syncs_the_menu(make_player, auto, monkeypatch):
    """바꿔 끼우다 예외가 나도(코드·빌드 쪽 — 잡지 않음) 메뉴는 맞춘 뒤 예외를 그대로 올림 — 캐시는 이미 ffmpeg라 남은 두 항목이 비활성 + 그 툴팁."""
    player = make_player()

    def broken_swap():
        raise RuntimeError("가짜 바꿔 끼움 오류")

    monkeypatch.setattr(player, "swap_movie_captures_for_decoder", broken_swap)
    with pytest.raises(RuntimeError, match="가짜 바꿔 끼움 오류"):
        player._on_stream_paint_failed(True)
    assert effective_decoder() == ("ffmpeg", SOURCE_GL_FALLBACK)
    assert entries_state(player) == ((False, ui_text.text(mac_fast_seek.NOT_VT_TIP_KEY)),
                                     (False, ui_text.text(mac_h264_cache.NOT_NATIVE_TIP_KEY)))
