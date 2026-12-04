"""드래그 미리보기(_quick_preview_seek)의 예외는 삼키지 않고 기록(stderr)에 남김 — 화면 동작(그 이벤트를 건너뜀)은 그대로 (끝 검토 Important, 2026-12-04).

예전에는 `except Exception: pass`라 이 길의 새 코드(네이티브 드래그 캐시·캐시 적중의 set(목표 + 1)·끄는 동안 B 읽기·네이티브 아이템 갱신)에
버그가 있어도 사용자는 '끄는데 그림이 안 바뀐다'만 겪고 기록에도 창에도 아무것도 없었음. 창은 띄우지 않음(모든 플랫폼·캡처가 함께 쓰는 길 —
offscreen 시험·CI의 모달이 끝없이 기다릴 수 있음). 드래그 이벤트마다 쏟아지지 않게 드래그 한 번(누름 ~ 놓음)에 첫 예외만 머리 + 트레이스백
전문, 뒤의 것은 세었다가 놓을 때(또는 다음 드래그를 누를 때) `… 같은 드래그에서 n번 더` 한 줄.
"""

from tests.native_fakes import FAKE_FRAME_COUNT, fake_native_player, new_player  # noqa: F401 (픽스처)
from yesoncheck.player_playback import DRAG_PREVIEW_FAILED_LOG

TOTAL = FAKE_FRAME_COUNT


def breaking_read(cap, message="디코드 실패(시험)"):
    """cap.read가 예외를 내게 — 부른 횟수를 셈. 놓기(sync_audio_on_release — 놓을 때의 정밀 이동은 이 고침의 범위 밖이라 예외를 그대로 올림)
    앞에는 heal(cap)으로 되돌림."""
    calls = []
    cap.real_read = cap.read

    def read():
        calls.append(1)
        raise RuntimeError(message)
    cap.read = read
    return calls


def heal(cap):
    cap.read = cap.real_read


def preview(player, target):
    player.is_dragging = True
    player._quick_preview_seek(target, TOTAL)


def test_first_failure_logs_head_and_traceback_once_then_counts(fake_native_player, capsys):
    rig = fake_native_player()
    player = rig.player
    capsys.readouterr()
    calls = breaking_read(rig.cap_a)

    preview(player, 20)  # 예외가 밖으로 나가지 않음
    err = capsys.readouterr().err
    assert f"{DRAG_PREVIEW_FAILED_LOG}: RuntimeError: 디코드 실패(시험)" in err
    assert err.count("Traceback (most recent call last)") == 1
    assert "_quick_preview_seek" in err

    preview(player, 30)
    preview(player, 40)
    assert len(calls) == 3  # 길은 그대로 돎 — 기록만 줄임
    assert capsys.readouterr().err == ""  # 같은 드래그의 두 번째부터는 세기만

    heal(rig.cap_a)
    player.sync_audio_on_release()  # 놓음
    err = capsys.readouterr().err
    assert f"{DRAG_PREVIEW_FAILED_LOG} … 같은 드래그에서 2번 더" in err
    assert "Traceback" not in err

    breaking_read(rig.cap_a)
    preview(player, 50)  # 다음 드래그: 다시 전문
    err = capsys.readouterr().err
    assert err.count(DRAG_PREVIEW_FAILED_LOG) == 1 and err.count("Traceback (most recent call last)") == 1


def test_release_after_single_failure_adds_no_count_line(fake_native_player, capsys):
    rig = fake_native_player()
    player = rig.player
    breaking_read(rig.cap_a)
    preview(player, 20)
    capsys.readouterr()
    heal(rig.cap_a)
    player.sync_audio_on_release()
    assert "번 더" not in capsys.readouterr().err


def test_press_of_next_drag_flushes_the_count(fake_native_player, capsys):
    """놓기가 오지 않았어도 다음 드래그를 누르면(sliderPressed) 앞 드래그의 수를 먼저 적고 새로 셈."""
    rig = fake_native_player()
    player = rig.player
    breaking_read(rig.cap_a)
    preview(player, 20)
    preview(player, 30)
    capsys.readouterr()
    player.positionScroll.sliderPressed.emit()
    assert f"{DRAG_PREVIEW_FAILED_LOG} … 같은 드래그에서 1번 더" in capsys.readouterr().err
    preview(player, 40)
    assert capsys.readouterr().err.count("Traceback (most recent call last)") == 1


def test_failure_in_cache_hit_path_is_logged(fake_native_player, capsys, monkeypatch):
    """캐시 적중 길(_ultra_fast_ui_update)의 예외도 같은 기록."""
    rig = fake_native_player()
    player = rig.player
    preview(player, 20)  # 캐시에 넣음
    assert player.get_cached_frame(20) is not None

    def broken(*_args):
        raise ValueError("그리기 실패(시험)")
    monkeypatch.setattr(player, "_ultra_fast_ui_update", broken)
    capsys.readouterr()
    preview(player, 20)
    err = capsys.readouterr().err
    assert f"{DRAG_PREVIEW_FAILED_LOG}: ValueError: 그리기 실패(시험)" in err and "Traceback" in err


def test_normal_drag_logs_nothing(fake_native_player, capsys):
    rig = fake_native_player()
    player = rig.player
    capsys.readouterr()
    for target in (10, 20, 20, 30):
        preview(player, target)
    player.sync_audio_on_release()
    err = capsys.readouterr().err
    assert DRAG_PREVIEW_FAILED_LOG not in err and "Traceback" not in err
