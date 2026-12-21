"""스크린샷 틀의 모듈 전역 바꿔 끼우기 도우미 — 틀 코드가 여러 파일(screenshot_frame·공용 잎 모듈·믹스인 다섯)로 나뉜 뒤(2026-12-21).

나누기 전에는 시험이 `monkeypatch.setattr(screenshot_frame, "<이름>", …)`처럼 한 모듈만 바꿔 끼우면 틀의 모든 코드에 닿았음. 이제
그 이름(error_window·sys·QInputDialog·uses_mac_window_layer·mac_window_layer·window_screen …)을 읽는 코드가 여러 모듈에 있어, 한 모듈만
바꾸면 다른 모듈의 코드에는 말없이 닿지 않음(CLAUDE.md 믹스인 규칙). patch_frame_global은 그 이름을 가진 틀 모듈 **모두**에서 바꿔 끼움 —
나누기 전 한 모듈을 바꾸던 것과 같은 뜻(screenshot_frame의 다시 내보낸 이름도 바꾸므로 `screenshot_frame.<이름>`으로 읽는 바깥 코드
— player_screenshot의 window_screen 등 — 에도 예전처럼 닿음).

쓰는 법: `patch_frame_global(monkeypatch, "error_window", errors)` — 되돌리기는 monkeypatch가 함.
"""

from yesoncheck import screenshot_frame
from yesoncheck import screenshot_frame_common
from yesoncheck import screenshot_frame_holder
from yesoncheck import screenshot_frame_input
from yesoncheck import screenshot_frame_layer
from yesoncheck import screenshot_frame_paint
from yesoncheck import screenshot_frame_watch

FRAME_MODULES = (screenshot_frame, screenshot_frame_common, screenshot_frame_holder, screenshot_frame_layer, screenshot_frame_watch,
                 screenshot_frame_input, screenshot_frame_paint)


def patch_frame_global(monkeypatch, name, value):
    """틀 모듈 중 모듈 전역 name을 가진 모든 모듈에서 name을 value로 바꿔 끼움. 가진 모듈이 하나도 없으면 AttributeError(이름을
    잘못 적은 바꿔 끼우기가 아무 데도 닿지 않은 채 통과하지 않게). 가진 모듈들이 서로 다른 객체를 쥐고 있으면(한 모듈만 따로 바꿔 끼움 등)
    아무것도 바꾸지 않고 AssertionError — 한 객체로 덮으면 그 차이가 말없이 사라지므로(`assert` 문이 아니라 raise: -O에서도 걸림)."""
    holders = [module for module in FRAME_MODULES if name in vars(module)]
    if not holders:
        raise AttributeError(f"스크린샷 틀 모듈 어디에도 모듈 전역 {name!r}이 없습니다 ({', '.join(m.__name__ for m in FRAME_MODULES)})")
    first = vars(holders[0])[name]
    if any(vars(module)[name] is not first for module in holders[1:]):
        bindings = ", ".join(f"{module.__name__}={vars(module)[name]!r}" for module in holders)
        raise AssertionError(f"스크린샷 틀 모듈들이 모듈 전역 {name!r}에 서로 다른 객체를 쥐고 있어 바꿔 끼우지 않습니다: {bindings}")
    for module in holders:
        monkeypatch.setattr(module, name, value)
