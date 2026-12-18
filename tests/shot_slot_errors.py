"""스크린샷 시험 파일들이 함께 쓰는 지킴이 — Qt 슬롯(타이머·신호)에서 빠져나간 예외를 그 시험의 실패로.

PyQt5는 sys.excepthook이 기본값이 아니면 슬롯에서 빠져나간 예외에 qFatal 대신 그 훅만 부르는데, 이 환경(파이썬 3.10)에서는 pytest가
끌어오는 exceptiongroup이 sys.excepthook을 바꿔 끼워 두어 트레이스백만 찍히고 시험은 통과했음.

다른 시험 파일에서 쓸 때: `from tests.shot_slot_errors import slot_errors  # noqa: F401` — pytest는 픽스처를 시험 모듈의 이름 공간·conftest에서
찾으므로 가져온 파일의 시험에만 걸림(모든 tests/test_screenshot_*.py가 가져옴). 같은 훅을 또 바꿔 끼우는 픽스처를 두지 말 것.
"""

import sys
import traceback

import pytest


@pytest.fixture(autouse=True)
def slot_errors(monkeypatch):
    """이 시험 동안 sys.excepthook을 바꿔 끼워 빠져나간 예외를 적어 두고(앞 훅에도 넘겨 트레이스백은 그대로 찍힘) 끝(정리 단계)에 단언.
    앞 시험이 남긴 타이머가 이 시험 동안 터져 예외가 빠져나가면 이 시험이 실패함 — 트레이스백은 그 타이머를 건 다른 곳을 가리킴."""
    escaped, hook = [], sys.excepthook

    def record(kind, value, tb):
        escaped.append("".join(traceback.format_exception(kind, value, tb)))
        hook(kind, value, tb)

    monkeypatch.setattr(sys, "excepthook", record)
    yield
    assert escaped == [], "Qt 슬롯에서 예외가 빠져나감:\n" + "\n".join(escaped)
