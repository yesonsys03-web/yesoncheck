"""사이드바 목록 아래 개수 줄: 지금 보는 탭의 개수 — Mov `12개`, Seq `시퀀스 3개`, All `15개 — mov 10 · mp4 2 · tga 2 · exr 1`.

글은 sidebar_counts.count_text(Qt 없음)가 만들고, 창은 원본 Mov·Seq 목록에서 셈 (All 목록은 보일 때만 다시 만들어지므로 거기서 세지
않음). 시퀀스 프레임은 tests.test_sequence_capture.make_seq가 만든 작은 TGA.
"""

import time

import pytest

from tests.conftest import write_test_video
from tests.test_sequence_capture import make_seq
from tests.test_sidebar_seq_tab import shot
from tests.test_thumbnails import drop_folder
from tests.test_work_paths_ui import make_config, new_player  # noqa: F401 (new_player: fixture)
from yesoncheck import sidebar_all
from yesoncheck.sidebar_all import _select_rows
from yesoncheck.sidebar_counts import count_line, count_text
from yesoncheck.sidebar_take_colors import count_line_html

# ---------------------------------------------------------------- 글 (Qt 없음)


def test_mov_tab_counts_files():
    assert count_text("mov", ["/a/x.mov", "/a/y.mp4"], []) == "2개"


def test_seq_tab_counts_sequences_not_frames():
    assert count_text("seq", [], [("a", "tga"), ("b", "exr"), ("c", "tga")]) == "시퀀스 3개"


def test_all_tab_breaks_down_by_format_movies_first_then_sequences():
    movies = ["/a/1.mov", "/a/2.mp4", "/a/3.mov", "/a/4.MOV"]
    assert count_text("all", movies, [("s1", "exr"), ("s2", "tga"), ("s3", "tga")]) == "7개 — mov 3 · mp4 1 · tga 2 · exr 1"


def test_formats_with_the_same_count_are_in_name_order():
    assert count_text("all", ["/a/1.mp4", "/a/2.mov"], [("s1", "tga"), ("s2", "exr")]) == "4개 — mov 1 · mp4 1 · exr 1 · tga 1"


def test_sequence_extension_case_is_ignored():
    assert count_text("all", [], [("s1", "TGA"), ("s2", "tga")]) == "2개 — tga 2"


def test_empty_lists():
    assert count_text("mov", [], []) == "0개"
    assert count_text("seq", [], []) == "시퀀스 0개"
    assert count_text("all", [], []) == "0개"


def test_unknown_tab_is_an_error():
    with pytest.raises(ValueError, match="tab"):
        count_text("seqs", [], [])


# ---------------------------------------------------------------- 종류(영문 꼬리)마다, 그 안에 버전·테이크 괄호 (사용자 요청 2026-11-06)
# FL_106 job은 같은 샷의 _TK1.mov 225개와 _TK1_HD.mov 225개, Hazbin은 _OSAN_v02·_TX_v01, KOTH는 _v001. 이름 끝에서: 버전·테이크(TK + 숫자 또는
# v + 숫자)는 끝 또는 영문 꼬리 바로 앞의 하나만, 종류는 버전 바로 앞(또는 끝)의 영문 꼬리 — 없으면 '기본'. 모양은 사용자 결정 '종류 안에 버전 괄호'.

FL = ["/fl/FL_106_A001_TK1.mov", "/fl/FL_106_A002_TK1.mov", "/fl/FL_106_A001_TK1_HD.mov", "/fl/FL_106_A002_TK1_HD.mov"]


def test_kinds_with_versions_in_parentheses():
    assert count_text("mov", FL, []) == "4개 — 기본 2 (TK1 2) · HD 2 (TK1 2)"


def test_several_kinds_base_first_then_by_count():
    assert count_text("mov", FL + ["/fl/FL_106_A001_TK1_LR.mov"], []) == "5개 — 기본 2 (TK1 2) · HD 2 (TK1 2) · LR 1 (TK1 1)"


def test_takes_are_counted_apart_and_case_is_ignored():
    assert count_text("mov", ["/a/X_TK1.mov", "/a/X_TK1_hd.mov", "/a/Y_tk2_Hd.mov"], []) == "3개 — 기본 1 (TK1 1) · HD 2 (TK1 1 · TK2 1)"


def test_versions_are_counted_apart():
    assert count_text("mov", ["/a/X_v001.mov", "/a/Y_v002.mov", "/a/Z_v001_HD.mov"], []) == \
        "3개 — 기본 2 (v001 1 · v002 1) · HD 1 (v001 1)"


def test_versions_by_count_then_name():
    assert count_text("mov", ["/a/A_v01.mov", "/a/B_v02.mov", "/a/C_v02.mov"], []) == "3개 — 기본 3 (v02 2 · v01 1)"


def test_kind_before_a_version_hazbin():
    """사용자 요청 'OSRO, OSAN으로 구분되는 것들도 따로' + 'v01, v02도 구분' — 버전 V003처럼 대문자도 같은 버전 꼴로(v003)."""
    names = ["/h/HH0305_010_0090_OSAN_v02.mov", "/h/HH0305_010_0100_OSAN_v01.mov", "/h/HH0305_011_0010_TX_v01.mov",
             "/h/HH0305_012_0010_OSRO_V003.mov"]
    assert count_text("mov", names, []) == "4개 — OSAN 2 (v01 1 · v02 1) · OSRO 1 (v003 1) · TX 1 (v01 1)"


def test_koth_versions_only():
    assert count_text("mov", ["/k/1604_004_v001.mov", "/k/1604_005_v002.mov"], []) == "2개 — 기본 2 (v001 1 · v002 1)"


def test_shot_code_that_looks_like_a_version_is_not_one():
    """FL_106에는 샷 코드가 V005인 샷이 있음 — 끝의 하나(TK1)만 버전으로 봄 (V005_TK1 같은 꼬리를 만들지 않음)."""
    assert count_text("mov", ["/fl/FL_106_V005_TK1.mov", "/fl/FL_106_A001_TK1.mov", "/fl/FL_106_V005_TK1_HD.mov"], []) == \
        "3개 — 기본 2 (TK1 2) · HD 1 (TK1 1)"


def test_files_without_a_version_in_a_kind_are_counted_as_none():
    assert count_text("mov", ["/a/X_A001_TK1.mov", "/a/X_A002.mov"], []) == "2개 — 기본 2 (TK1 1 · 없음 1)"


def test_kind_without_versions_has_no_parentheses():
    assert count_text("mov", ["/a/X_A001_HD.mov", "/a/X_A002_HD.mov"], []) == "2개 — HD 2"


@pytest.mark.parametrize("names", [
    ["/a/clip.mov", "/a/other.mp4"],                 # 밑줄 없음
    ["/a/샷_최종.mov", "/a/샷_초안.mov"],               # 영문이 아닌 꼬리
    ["/a/FL_A001.mov", "/a/FL_A002.mov"],            # 끝이 버전도 영문 꼬리도 아님
])
def test_nothing_to_split_means_just_the_total(names):
    assert count_text("mov", names, []) == "2개"


def test_whole_name_is_not_a_kind():
    """버전을 떼면 이름이 한 토막뿐(OSAN_v01) — 그 토막은 샷 이름이지 종류가 아님."""
    assert count_text("mov", ["/a/OSAN_v01.mov", "/a/TX_v02.mov"], []) == "2개 — 기본 2 (v01 1 · v02 1)"


def test_seq_tab_splits_by_base_name():
    assert count_text("seq", [], [("FL_A001_TK1", "tga"), ("FL_A002_TK1", "tga"), ("FL_A001_TK1_HD", "tga")]) == \
        "시퀀스 3개 — 기본 2 (TK1 2) · HD 1 (TK1 1)"


def test_all_tab_puts_formats_first_and_kinds_on_a_second_line():
    sequences = [("FL_A001_TK1", "tga"), ("FL_A002_TK1", "tga")]
    assert count_text("all", FL + ["/fl/FL_106_A003_TK1.mp4"], sequences) == \
        "7개 — mov 4 · mp4 1 · tga 2\n기본 5 (TK1 5) · HD 2 (TK1 2)"


# ---------------------------------------------------------------- 창


# ---------------------------------------------------------------- 고른 개수 (사용자 요청 2026-12-14 '사이드바 리스트에서 선택한 파일 개수 표시')
# 전체 개수 바로 뒤에 `중 n개 선택` — 고른 것이 없으면 예전 글 그대로. 나눔(종류·버전·포맷)은 목록 전체의 것 그대로.


def test_selected_count_follows_the_total():
    assert count_text("mov", ["/a/x.mov", "/a/y.mp4"], [], selected=1) == "2개 중 1개 선택"


def test_nothing_selected_keeps_the_line_as_before():
    assert count_text("mov", FL, [], selected=0) == count_text("mov", FL, []) == "4개 — 기본 2 (TK1 2) · HD 2 (TK1 2)"


def test_selected_count_comes_before_the_breakdown_of_the_whole_list():
    assert count_text("mov", FL, [], selected=3) == "4개 중 3개 선택 — 기본 2 (TK1 2) · HD 2 (TK1 2)"


def test_selected_sequences():
    assert count_text("seq", [], [("a", "tga"), ("b", "exr"), ("c", "tga")], selected=2) == "시퀀스 3개 중 2개 선택"


def test_selected_on_the_all_tab_keeps_both_lines():
    movies = ["/a/S1_TK1.mov", "/a/S2_TK1.mp4"]
    assert count_text("all", movies, [("S1_TK1", "tga")], selected=2) == "3개 중 2개 선택 — mov 1 · mp4 1 · tga 1\n기본 3 (TK1 3)"


def test_count_line_is_reused_for_any_selection():
    """목록이 그대로면 재료(count_line)를 한 번만 만들고 고른 개수만 바꿔 글로 — 화살표로 넘길 때마다 목록 전체를 다시 세지 않게."""
    line = count_line("mov", FL, [])
    assert line.text() == line.text(0) == count_text("mov", FL, [])
    assert line.text(2) == count_text("mov", FL, [], selected=2) == "4개 중 2개 선택 — 기본 2 (TK1 2) · HD 2 (TK1 2)"
    assert (line.tab, line.total) == ("mov", 4)


def test_selected_count_in_english():
    from yesoncheck import ui_text

    ui_text.set_language("en")
    try:
        assert count_text("mov", FL, [], selected=2) == "2 of 4 items selected — Base 2 (TK1 2) · HD 2 (TK1 2)"
        assert count_text("mov", ["/a/x.mov"], [], selected=1) == "1 of 1 item selected"
        assert count_text("seq", [], [("a", "tga"), ("b", "tga")], selected=1) == "1 of 2 sequences selected"
        assert count_text("seq", [], [("a", "tga")], selected=1) == "1 of 1 sequence selected"
        assert count_text("all", ["/a/x.mov"], [("a", "tga")], selected=2) == "2 of 2 items selected — mov 1 · tga 1"
    finally:
        ui_text.set_language("ko")


def test_take_colours_still_paint_the_line_with_a_selected_count():
    """고른 개수가 붙어도 버전·테이크 토막의 색은 그대로이고 앞머리는 칠하지 않음."""
    plain = count_text("mov", ["/a/A_v01.mov", "/a/B_v02.mov", "/a/C_v02.mov"], [], selected=2)
    assert plain == "3개 중 2개 선택 — 기본 3 (v02 2 · v01 1)"
    html = count_line_html(plain, "dark")
    assert html.startswith("3개 중 2개 선택 — 기본 3 (<span") and "v02 2</span> · v01 1)" in html


@pytest.fixture
def player(new_player, dialogs, tmp_path):  # noqa: F811
    return new_player(make_config(str(tmp_path), {}))


def label_after(player, qapp, widget):
    """탭을 widget으로 바꾸고 미룬 갱신이 돈 뒤의 개수 줄."""
    player.sidebar_tabs.setCurrentWidget(widget)
    qapp.processEvents()
    return player.sidebar_count_label.text()


def test_label_sits_right_under_the_tabs(player):
    layout = player.sidebar_tabs.parentWidget().layout()
    index = layout.indexOf(player.sidebar_tabs)
    assert layout.itemAt(index + 1).widget() is player.sidebar_count_label


def test_label_starts_at_zero(player, qapp):
    qapp.processEvents()
    assert player.sidebar_count_label.text() == "0개"


def test_label_follows_the_visible_tab(player, qapp, tmp_path):
    drop_folder(player, "video", shot(tmp_path))  # tk1.mov + 시퀀스 tk1(tga)·tk2(tga)
    assert label_after(player, qapp, player.sidebar) == "1개"
    assert label_after(player, qapp, player.seq_sidebar) == "시퀀스 2개"
    assert label_after(player, qapp, player.all_sidebar) == "3개 — mov 1 · tga 2"


def test_label_updates_when_the_lists_change(player, qapp, tmp_path):
    folder = shot(tmp_path)
    write_test_video(str(folder / "tk3.mp4"))
    make_seq(str(folder), "tk4", range(1, 4), ext="png")
    drop_folder(player, "video", folder)
    assert label_after(player, qapp, player.all_sidebar) == "5개 — mov 1 · mp4 1 · tga 2 · png 1"

    player.sidebar.takeItem(0)
    qapp.processEvents()
    assert player.sidebar_count_label.text().startswith("4개 — ")

    player.sidebar.clear()  # Mov 목록을 비우면 Seq 목록도 비움 (job을 바꿈·폴더를 불러옴)
    qapp.processEvents()
    assert player.sidebar_count_label.text() == "0개"


def test_counts_come_from_source_lists_even_before_all_list_is_rebuilt(player, qapp, tmp_path):
    """All 목록은 보일 때만(미뤄서) 다시 만들어짐 — 개수는 원본에서 세므로 다시 만들기를 기다리지 않음."""
    player.sidebar_tabs.setCurrentWidget(player.all_sidebar)
    drop_folder(player, "video", shot(tmp_path))
    qapp.processEvents()  # 미룬 개수 갱신(0ms)만 돎 — All 목록 다시 만들기(80ms)는 아직
    assert player.sidebar_count_label.text() == "3개 — mov 1 · tga 2"


def test_a_long_breakdown_does_not_widen_the_sidebar(player, qapp):
    """포맷이 많아 줄이 길어져도 사이드바의 최소 너비가 늘지 않음 (줄을 바꿈) — 창 최소 너비를 묶지 않게."""
    container = player.sidebar_tabs.parentWidget()
    before = container.minimumSizeHint().width()
    suffixes = ["TK1", "TK1_HD", "TK1_LR", "TK1_PROXY"]
    player.sidebar_count_label.setText(count_text("all", [f"/a/S{i}_{suffixes[i % 4]}.{ext}" for i, ext in enumerate(
        ["mov", "mp4", "mkv", "avi", "webm", "m4v", "mts", "m2ts"] * 30)],
        [(f"S{i}_{suffixes[i % 4]}", ext) for i, ext in enumerate(["tga", "png", "jpg", "tif", "exr"] * 30)]))
    qapp.processEvents()
    assert container.minimumSizeHint().width() == before


def test_refresh_button_updates_the_count(player, qapp, tmp_path):
    """새로고침(F5와 같은 길 — 디스크를 다시 읽어 없어진 영상은 빼고 새 영상은 넣음)이 목록을 바꾸면 개수 줄도 따라 바뀜 (사용자 질문)."""
    from tests.test_sidebar_refresh import wait_refreshed

    folder = tmp_path / "job"
    for name in ("S01_TK1.mov", "S02_TK1.mov", "S01_TK1_HD.mov"):
        write_test_video(str(folder / name), frames=2, size=(32, 24))
    player.load_videos_from_folder(str(folder))  # 폴더 불러오기는 영상을 모두 고름 — 그래서 고른 개수도 셋
    assert label_after(player, qapp, player.sidebar) == "3개 중 3개 선택 — 기본 2 (TK1 2) · HD 1 (TK1 1)"

    write_test_video(str(folder / "S02_TK1_HD.mov"), frames=2, size=(32, 24))  # 다른 PC가 넣음
    (folder / "S02_TK1.mov").unlink()  # 다른 PC가 지움 (불러오기가 A에 연 첫 파일 S01_TK1.mov는 아님 — Windows는 열린 파일을 못 지움)
    player._refresh_sidebar_by_user()
    wait_refreshed(player)
    qapp.processEvents()
    # 고른 것: 남은 둘(지워진 영상은 빠지고, 새로 들어온 영상은 고르지 않은 채)
    assert player.sidebar_count_label.text() == "3개 중 2개 선택 — 기본 1 (TK1 1) · HD 2 (TK1 2)"


# ---------------------------------------------------------------- 창: 고른 개수 (사용자 요청 2026-12-14)
# 지금 보는 탭의 목록에서 고른 줄 수 — Mov 탭은 Mov 목록, Seq 탭은 Seq 목록, All 탭은 All 목록의 선택.


def three_movies(player, qapp, tmp_path):
    """영상 셋(S01_TK1 · S01_TK1_HD · S02_TK1)을 Mov 목록에 불러오고, 고른 것을 모두 푼 뒤의 창."""
    folder = tmp_path / "job"
    for name in ("S01_TK1.mov", "S02_TK1.mov", "S01_TK1_HD.mov"):
        write_test_video(str(folder / name), frames=2, size=(32, 24))
    player.load_videos_from_folder(str(folder))
    player.sidebar_tabs.setCurrentWidget(player.sidebar)
    player.sidebar.clearSelection()
    qapp.processEvents()
    assert player.sidebar_count_label.text() == "3개 — 기본 2 (TK1 2) · HD 1 (TK1 1)"
    return player


def select(qapp, widget, rows):
    _select_rows(widget, lambda item: widget.row(item) in rows)
    qapp.processEvents()


def wait_all_list(player, qapp, count, limit_s=10.0):
    """All 목록의 미룬 다시 만들기(80ms 타이머)가 돌아 줄이 count개가 될 때까지 — 정한 시간만큼 자지 않고 조건으로 기다림."""
    deadline = time.monotonic() + limit_s
    while player.all_sidebar.count() != count and time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(0.005)
    assert player.all_sidebar.count() == count
    qapp.processEvents()


def test_label_shows_how_many_are_selected(player, qapp, tmp_path):
    three_movies(player, qapp, tmp_path)
    select(qapp, player.sidebar, {0, 2})
    assert player.sidebar_count_label.text() == "3개 중 2개 선택 — 기본 2 (TK1 2) · HD 1 (TK1 1)"

    select(qapp, player.sidebar, {1})
    assert player.sidebar_count_label.text() == "3개 중 1개 선택 — 기본 2 (TK1 2) · HD 1 (TK1 1)"

    player.sidebar.clearSelection()
    qapp.processEvents()
    assert player.sidebar_count_label.text() == "3개 — 기본 2 (TK1 2) · HD 1 (TK1 1)"


def test_clicking_and_shift_clicking_rows_updates_the_selected_count(player, qapp, tmp_path):
    """진짜 마우스 누름으로 — 한 줄을 누르면 1개, Shift를 누른 채 셋째 줄을 누르면 그 사이까지 3개."""
    from PyQt5.QtCore import Qt as QtKeys
    from PyQt5.QtTest import QTest

    three_movies(player, qapp, tmp_path)
    player.resize(1100, 800)
    player.show()
    qapp.processEvents()
    viewport = player.sidebar.viewport()

    QTest.mouseClick(viewport, QtKeys.LeftButton, QtKeys.NoModifier, player.sidebar.visualItemRect(player.sidebar.item(0)).center())
    qapp.processEvents()
    assert player.sidebar_count_label.text().startswith("3개 중 1개 선택 — ")

    QTest.mouseClick(viewport, QtKeys.LeftButton, QtKeys.ShiftModifier, player.sidebar.visualItemRect(player.sidebar.item(2)).center())
    qapp.processEvents()
    assert player.sidebar_count_label.text().startswith("3개 중 3개 선택 — ")


def test_each_tab_shows_its_own_selection(player, qapp, tmp_path):
    drop_folder(player, "video", shot(tmp_path))  # tk1.mov + 시퀀스 tk1(tga)·tk2(tga)
    player.sidebar_tabs.setCurrentWidget(player.sidebar)
    select(qapp, player.sidebar, {0})
    assert player.sidebar_count_label.text() == "1개 중 1개 선택"

    player.seq_sidebar.clearSelection()
    assert label_after(player, qapp, player.seq_sidebar) == "시퀀스 2개"
    select(qapp, player.seq_sidebar, {1})
    assert player.sidebar_count_label.text() == "시퀀스 2개 중 1개 선택"

    player.sidebar_tabs.setCurrentWidget(player.all_sidebar)
    wait_all_list(player, qapp, 3)
    player.all_sidebar.clearSelection()
    qapp.processEvents()
    assert player.sidebar_count_label.text() == "3개 — mov 1 · tga 2"
    player.all_sidebar.selectAll()
    qapp.processEvents()
    assert player.sidebar_count_label.text() == "3개 중 3개 선택 — mov 1 · tga 2"
    player.select_all_movs()  # 우클릭 'Mov만 모두 선택'
    qapp.processEvents()
    assert player.sidebar_count_label.text() == "3개 중 1개 선택 — mov 1 · tga 2"

    assert label_after(player, qapp, player.sidebar) == "1개 중 1개 선택"  # 다른 탭에서 고른 것과 무관
    assert label_after(player, qapp, player.seq_sidebar) == "시퀀스 2개 중 1개 선택"


def test_selection_change_does_not_recount_the_lists(player, qapp, tmp_path, monkeypatch):
    """고른 것만 바뀌면(화살표로 넘기기·Shift+클릭) 목록 전체를 다시 세지 않음 — 600줄에서 2.5ms·5,000줄에서 15ms(이 Mac)인 일을
    누를 때마다 하지 않게. 목록이 바뀌면 다시 셈."""
    three_movies(player, qapp, tmp_path)
    calls = []
    real = sidebar_all.count_line
    monkeypatch.setattr(sidebar_all, "count_line", lambda *args: calls.append(args[0]) or real(*args))

    select(qapp, player.sidebar, {0})
    select(qapp, player.sidebar, {0, 1})
    select(qapp, player.sidebar, {2})
    assert player.sidebar_count_label.text().startswith("3개 중 1개 선택 — ")
    assert calls == []

    player.sidebar.takeItem(0)
    qapp.processEvents()
    assert calls == ["mov"]


def test_removing_a_selected_row_lowers_both_counts(player, qapp, tmp_path):
    three_movies(player, qapp, tmp_path)
    select(qapp, player.sidebar, {0, 1})
    player.sidebar.takeItem(0)
    qapp.processEvents()
    assert player.sidebar_count_label.text().startswith("2개 중 1개 선택")

    player.sidebar.clear()
    qapp.processEvents()
    assert player.sidebar_count_label.text() == "0개"


def test_sorting_the_list_keeps_the_selected_count(player, qapp, tmp_path):
    """정렬은 목록 신호를 막은 채 줄을 옮기고 고른 것을 되살림 — 그 뒤에도 개수 줄이 맞음."""
    three_movies(player, qapp, tmp_path)
    select(qapp, player.sidebar, {0, 1})
    player.set_sidebar_sort("kind")
    qapp.processEvents()
    assert len(player.sidebar.selectedItems()) == 2
    assert player.sidebar_count_label.text() == "3개 중 2개 선택 — 기본 2 (TK1 2) · HD 1 (TK1 1)"


def test_selection_made_while_list_signals_are_blocked_is_counted(player, qapp, tmp_path):
    """목록 위젯의 신호를 막고 고른 것을 바꾸는 코드(정렬처럼)가 있어도 개수 줄은 따라감 — 선택 모델의 신호를 받음."""
    three_movies(player, qapp, tmp_path)
    blocked = player.sidebar.blockSignals(True)
    _select_rows(player.sidebar, lambda item: True)
    player.sidebar.blockSignals(blocked)
    qapp.processEvents()
    assert player.sidebar_count_label.text().startswith("3개 중 3개 선택 — ")


def test_tab_switch_never_shows_the_old_tabs_line_with_the_new_tabs_selection(player, qapp, tmp_path):
    """숨은 목록에서 고른 것이 바뀐 바로 뒤에 그 탭으로 바꾸면 — 옛 탭의 재료(영상 1개)에 새 탭의 고른 개수(2)를 붙인 글
    ('1개 중 2개 선택')을 잠깐이라도 넣지 않음 (다시 세기가 밀려 있으면 고른 개수만 고치는 쪽은 쉼)."""
    drop_folder(player, "video", shot(tmp_path))  # tk1.mov + 시퀀스 tk1·tk2
    player.sidebar_tabs.setCurrentWidget(player.sidebar)
    player.sidebar.clearSelection()
    player.seq_sidebar.clearSelection()
    qapp.processEvents()
    assert player.sidebar_count_label.text() == "1개"

    shown = []
    real = player.sidebar_count_label.setText
    player.sidebar_count_label.setText = lambda text: shown.append(text) or real(text)
    try:
        _select_rows(player.seq_sidebar, lambda item: True)  # 고른 개수만 고치는 타이머가 먼저 걸림
        player.sidebar_tabs.setCurrentWidget(player.seq_sidebar)  # 그다음 다시 세기
        qapp.processEvents()
    finally:
        del player.sidebar_count_label.setText
    assert shown and set(shown) == {"시퀀스 2개 중 2개 선택"}


def test_all_list_rebuild_keeps_the_selected_count(player, qapp, tmp_path):
    """All 탭에서 고른 채 원본 목록이 바뀌면 All 목록을 통째로 다시 만듦(고른 것은 이어 줌) — 그 뒤의 개수 줄."""
    folder = shot(tmp_path)
    drop_folder(player, "video", folder)
    player.sidebar_tabs.setCurrentWidget(player.all_sidebar)
    wait_all_list(player, qapp, 3)
    player.all_sidebar.selectAll()
    qapp.processEvents()
    assert player.sidebar_count_label.text() == "3개 중 3개 선택 — mov 1 · tga 2"

    extra = tmp_path / "extra" / "tk9.mp4"
    write_test_video(str(extra), frames=2, size=(32, 24))
    player.add_files_to_sidebar([str(extra)], announce=False)
    wait_all_list(player, qapp, 4)  # 다시 만든 뒤 — 새 줄은 고르지 않은 채, 고른 셋은 그대로
    assert len(player.all_sidebar.selectedItems()) == 3
    assert player.sidebar_count_label.text() == "4개 중 3개 선택 — mov 1 · mp4 1 · tga 2"


def test_all_list_rebuild_recounts_the_selection_without_a_selection_signal(player, qapp, tmp_path):
    """All 목록을 다시 만든 뒤의 고른 개수는 선택 신호에 기대지 않음 — 다시 만들기가 스스로 개수 줄을 맞춤.
    (지금 Qt는 목록을 비울 때 선택 신호를 내지만 그것은 Qt 안의 동작 — 신호가 오지 않는 경우를 만들어 봄: 리뷰)"""
    from yesoncheck.sidebar_items import ALL_KIND_ROLE

    drop_folder(player, "video", shot(tmp_path))  # tk1.mov + 시퀀스 tk1·tk2
    player.sidebar_tabs.setCurrentWidget(player.all_sidebar)
    wait_all_list(player, qapp, 3)
    _select_rows(player.all_sidebar, lambda item: item.data(ALL_KIND_ROLE) == "mov")
    qapp.processEvents()
    assert player.sidebar_count_label.text() == "3개 중 1개 선택 — mov 1 · tga 2"

    player.sidebar.takeItem(0)  # 고른 영상을 원본에서 뺌 — All 목록은 아직 옛 것(다시 만들기는 80ms 뒤)
    qapp.processEvents()
    assert player.sidebar_count_label.text() == "2개 중 1개 선택 — tga 2"
    selection = player.all_sidebar.selectionModel()
    blocked = selection.blockSignals(True)
    try:
        player._all_rebuild_timer.stop()
        player._rebuild_all_list()  # 고른 줄이 없어짐
    finally:
        selection.blockSignals(blocked)
    qapp.processEvents()
    assert player.all_sidebar.selectedItems() == []
    assert player.sidebar_count_label.text() == "2개 — tga 2"


def test_selected_count_follows_the_screen_language(player, qapp, tmp_path):
    from yesoncheck import ui_text

    three_movies(player, qapp, tmp_path)
    select(qapp, player.sidebar, {0, 2})
    ui_text.set_language("en")
    try:
        player.retranslate_ui()
        qapp.processEvents()
        assert player.sidebar_count_label.text() == "2 of 3 items selected — Base 2 (TK1 2) · HD 1 (TK1 1)"
    finally:
        ui_text.set_language("ko")
        player.retranslate_ui()
    qapp.processEvents()
    assert player.sidebar_count_label.text() == "3개 중 2개 선택 — 기본 2 (TK1 2) · HD 1 (TK1 1)"


def test_coloured_line_keeps_the_selected_count(player, qapp, tmp_path):
    """테이크 색이 든 줄(서식 있는 글)에서도 고른 개수가 앞머리에 그대로."""
    from PyQt5.QtCore import Qt as QtFormats

    folder = tmp_path / "takes"
    for name in ("S01_TK1.mov", "S01_TK2.mov"):
        write_test_video(str(folder / name), frames=2, size=(32, 24))
    player.load_videos_from_folder(str(folder))
    player.sidebar_tabs.setCurrentWidget(player.sidebar)
    select(qapp, player.sidebar, {0, 1})
    label = player.sidebar_count_label
    assert label.textFormat() == QtFormats.RichText
    assert label.text().startswith("2개 중 2개 선택 — 기본 2 (TK1 1 · <span") and label.text().endswith("TK2 1</span>)")


def test_english_count_line_keeps_the_korean_order_of_versions():
    """같은 수의 버전·테이크 사이에서 '버전 없음'의 자리가 언어마다 달랐음(이름순 — '없음'은 맨 뒤, 'none'은 TK1과 v01 사이)
    → 두 언어 모두 한국어 차례 (리뷰 M-7)."""
    from yesoncheck import ui_text

    paths = ["/a/S1_HD_TK1.mov", "/a/S2_HD_v01.mov", "/a/S3_HD.mov"]
    assert count_text("mov", paths, []) == "3개 — HD 3 (TK1 1 · v01 1 · 없음 1)"
    ui_text.set_language("en")
    try:
        assert count_text("mov", paths, []) == "3 items — HD 3 (TK1 1 · v01 1 · none 1)"
    finally:
        ui_text.set_language("ko")
