"""idle_rule: 바쁨 규칙 하나 (Qt 없음) — 슬라이더 썸네일 띠와 하모니 씬 찾기가 함께 씀."""
from yesoncheck import idle_rule, player_hover_thumbs


def test_is_busy_rule():
    now = 0.3  # now - 0.3 == 0.0이 정확해 경계가 부동소수 오차에 흔들리지 않음
    quiet = dict(playing=False, sliders_down=False, moved_at=now - 10.0, now=now)
    assert idle_rule.is_busy(**{**quiet, "playing": True}) is True
    assert idle_rule.is_busy(**{**quiet, "sliders_down": True}) is True
    assert idle_rule.is_busy(**{**quiet, "moved_at": now - 0.29}) is True
    assert idle_rule.is_busy(**{**quiet, "moved_at": now - 0.3}) is False  # 경계: IDLE_S가 꼭 지났으면 쉼
    assert idle_rule.is_busy(**quiet) is False
    assert idle_rule.is_busy(**{**quiet, "moved_at": now - 0.5}, idle_s=1.0) is True  # 문턱은 인자로 바꿀 수 있음


def test_hover_module_reexports_the_same_idle_s():
    assert idle_rule.IDLE_S == 0.3
    assert player_hover_thumbs.IDLE_S is idle_rule.IDLE_S
