"""스크린샷 틀 파일 나누기(2026-12-21 — 동작 그대로)의 모양을 지킴.

`ScreenshotFrame`(screenshot_frame)은 역할별 믹스인 다섯(screenshot_frame_holder·_layer·_watch·_input·_paint)을 부모로 붙이고, 여러 파일이
함께 쓰는 상수·모듈 수준 도우미·따로 된 틀 창 `_FrameOverlay`는 잎 모듈 screenshot_frame_common에 있음. 지키는 것: MRO 차례, 믹스인은
QObject가 아님(신호·`__init__`은 ScreenshotFrame에), 같은 이름을 두 곳에 두지 않음(MRO가 가림), 믹스인·잎 모듈은 screenshot_frame을
import하지 않음(순환), 옛 이름(`screenshot_frame.<이름>`)은 그대로 읽힘. 그리고 바꿔 끼우기 도우미(tests/shot_frame_patch.py)의 틀 모듈
목록이 디스크의 파일과 같고, 도우미가 그 이름을 가진 모듈 모두를 바꾸며 서로 다른 객체를 쥔 모듈들은 바꾸지 않고 크게 실패함.
"""

import glob
import os
import subprocess
import sys

import pytest
from PyQt5.QtCore import QObject
from PyQt5.QtWidgets import QInputDialog

from tests.shot_frame_patch import FRAME_MODULES, patch_frame_global
from tests.shot_slot_errors import slot_errors  # noqa: F401 (autouse 픽스처 — Qt 슬롯에서 빠져나간 예외를 실패로)
from yesoncheck import error_window, mac_window_layer, screenshot_toolbar, ui_text
from yesoncheck import screenshot_frame
from yesoncheck import screenshot_frame_common as common
from yesoncheck import screenshot_frame_layer, screenshot_frame_watch
from yesoncheck import screenshot_marks, screenshot_markup, screenshot_rules
from yesoncheck.screenshot_frame import ScreenshotFrame
from yesoncheck.screenshot_frame_holder import FrameHolderMixin
from yesoncheck.screenshot_frame_input import FrameInputMixin
from yesoncheck.screenshot_frame_layer import FrameLayerMixin
from yesoncheck.screenshot_frame_paint import FramePaintMixin
from yesoncheck.screenshot_frame_watch import FrameWatchMixin

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MIXINS = (FrameHolderMixin, FrameLayerMixin, FrameWatchMixin, FrameInputMixin, FramePaintMixin)
LEAF_MODULES = ("screenshot_frame_common", "screenshot_frame_holder", "screenshot_frame_layer", "screenshot_frame_watch",
                "screenshot_frame_input", "screenshot_frame_paint")
CONSTANTS = ("EDGE_DARK", "INSIDE", "HANDLE_SIZE", "HINT_GAP", "LOG_PREFIX", "COPY_KEYS", "COPY_TEXTS", "RESET_KEYS", "RESET_TEXTS",
             "PENCIL_KEYS", "PENCIL_TEXTS", "ERASER_KEYS", "ERASER_TEXTS", "DELETE_KEYS", "TOOL_KEYS", "CUSTOM_PHRASE", "AWAY_REASONS",
             "DRAG_BUTTON", "LAYER_FAILED_TEXT")
HELPERS = ("uses_mac_window_layer", "window_screen", "_modal_open", "_hide_overlay", "_handle_points")
# 나누기 전 모듈 전역이던 것 — 시험·다른 모듈이 `screenshot_frame.<이름>`으로 읽음 (이름 → 그 객체)
MODULE_GLOBALS = {"error_window": error_window, "mac_window_layer": mac_window_layer, "sys": sys, "QInputDialog": QInputDialog,
                  "sr": screenshot_rules, "markup": screenshot_markup, "sm": screenshot_marks, "ui_text": ui_text,
                  "screenshot_toolbar": screenshot_toolbar}


def test_mro_order():
    """틀의 부모 차례 — 믹스인 다섯 다음에 QObject (믹스인의 eventFilter가 QObject의 가상 함수를 가림)."""
    assert ScreenshotFrame.__mro__[1:7] == (FrameHolderMixin, FrameLayerMixin, FrameWatchMixin,
                                            FrameInputMixin, FramePaintMixin, QObject)


def test_mixins_are_not_qobjects():
    """믹스인은 평범한 클래스 — 신호(pyqtSignal)·QObject 생성은 ScreenshotFrame 하나에."""
    for mixin in MIXINS:
        assert not issubclass(mixin, QObject), mixin


def test_no_name_defined_twice():
    """클래스 사전의 이름(던더 `__…__` 밖 — 메서드·속성·staticmethod·classmethod·평범한 클래스 속성·신호 모두)이 ScreenshotFrame과 믹스인
    다섯 중 한 곳에만 — 두 곳이면 MRO에서 앞선 쪽이 말없이 가림."""
    classes = (ScreenshotFrame,) + MIXINS
    names = {cls: {name for name in vars(cls) if not (name.startswith("__") and name.endswith("__"))} for cls in classes}
    for i, first in enumerate(classes):
        assert names[first], f"{first.__name__}에 이름이 없음"
        for second in classes[i + 1:]:
            assert names[first] & names[second] == set(), (first.__name__, second.__name__)


def test_frame_module_lists_match_the_files_on_disk():
    """yesoncheck/screenshot_frame*.py 파일 = 바꿔 끼우기 도우미의 FRAME_MODULES = 이 파일의 LEAF_MODULES + screenshot_frame — 손으로 적은
    목록이 어긋나면(새 틀 모듈을 더했는데 목록에 없음) 도우미가 그 모듈의 전역을 말없이 빠뜨림."""
    on_disk = {os.path.splitext(os.path.basename(path))[0]
               for path in glob.glob(os.path.join(PROJECT_ROOT, "yesoncheck", "screenshot_frame*.py"))}
    assert {module.__name__.rpartition(".")[2] for module in FRAME_MODULES} == on_disk
    assert len(FRAME_MODULES) == len(on_disk)                       # 같은 모듈이 두 번 들어 있지 않음
    assert set(LEAF_MODULES) | {"screenshot_frame"} == on_disk
    assert len(LEAF_MODULES) + 1 == len(on_disk)


def test_patch_frame_global_patches_every_holder(monkeypatch):
    """그 이름을 모듈 전역으로 가진 틀 모듈 모두(여럿)에서 바꾸고, 없는 이름은 AttributeError(아무 데도 닿지 않은 채 통과하지 않게)."""
    fake = object()
    holders = [module for module in FRAME_MODULES if "error_window" in vars(module)]
    assert len(holders) > 1                                         # 도우미가 있는 까닭 — 여러 모듈이 저마다 읽음
    patch_frame_global(monkeypatch, "error_window", fake)
    for module in holders:
        assert module.error_window is fake, module.__name__
    with pytest.raises(AttributeError, match="no_such_frame_global"):
        patch_frame_global(monkeypatch, "no_such_frame_global", fake)


def test_patch_frame_global_refuses_holders_with_different_objects(monkeypatch):
    """그 이름을 가진 모듈들이 서로 다른 객체를 쥐고 있으면(한 모듈만 따로 바꿔 끼움 등) 바꾸기 전에 크게 실패 — 한 객체로 덮으면 그
    차이가 말없이 사라짐. 실패하면 아무 모듈도 바꾸지 않음."""
    other = object()
    monkeypatch.setattr(screenshot_frame_layer, "error_window", other)
    with pytest.raises(AssertionError, match="screenshot_frame_layer"):
        patch_frame_global(monkeypatch, "error_window", object())
    assert screenshot_frame_layer.error_window is other
    assert screenshot_frame.error_window is error_window and screenshot_frame_watch.error_window is error_window


@pytest.mark.parametrize("module", LEAF_MODULES + ("screenshot_frame",))
def test_each_new_module_imports_first_in_fresh_process(module):
    """새 프로세스에서 그 모듈 하나만 먼저 불러도 됨(순환 import가 없음). 믹스인 다섯과 잎 모듈은 screenshot_frame을 불러오지 않음
    — 불러오면 screenshot_frame이 그 모듈을 부르는 차례에 따라 반쯤 만든 모듈을 읽음(CLAUDE.md 믹스인 규칙)."""
    code = (
        "import sys\n"
        f"import yesoncheck.{module}\n"
        "print('yesoncheck.screenshot_frame' in sys.modules)\n"
    )
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    proc = subprocess.run([sys.executable, "-c", code], cwd=PROJECT_ROOT, env=env, capture_output=True, text=True, encoding="utf-8",
                          timeout=300, check=False)
    assert proc.returncode == 0, f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    loaded = proc.stdout.strip().splitlines()[-1]
    assert loaded == ("True" if module == "screenshot_frame" else "False"), proc.stdout


def test_old_names_still_import_from_screenshot_frame():
    """나누기 전에 screenshot_frame에서 읽던 이름이 그대로 읽히고 같은 객체 — 상수·도우미·_FrameOverlay는 잎 모듈의 것과 `is`로 같음
    (다시 내보내기 — 따로 만든 사본이 아님), 모듈 전역(error_window·sys·QInputDialog …)은 그 모듈·클래스 그 자체."""
    assert screenshot_frame.ScreenshotFrame is ScreenshotFrame
    assert screenshot_frame._FrameOverlay is common._FrameOverlay
    for name in CONSTANTS + HELPERS:
        assert hasattr(screenshot_frame, name), name
        assert getattr(screenshot_frame, name) is getattr(common, name), name
    for name, value in MODULE_GLOBALS.items():
        assert getattr(screenshot_frame, name) is value, name
