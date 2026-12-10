"""바쁨 규칙 하나 (Qt 없음) — 슬라이더 썸네일 띠(`player_hover_thumbs`)와 하모니 씬 찾기가 함께 씀.

바쁨 = 재생 중 ∨ 슬라이더 누름 ∨ 재생 위치가 `IDLE_S` 안에 바뀜(←→·휠·클릭). 위치가 바뀐 때(`moved_at`)와 지금(`now`)은 부르는 쪽이
자기 시계로 읽어 넘김 — 시험이 그 모듈의 시계를 바꿔치기하면 그대로 닿게. 0.3초는 전체 프레임 캐시 채움기의 `IDLE_FILL_DELAY_S`와 같음.
"""

IDLE_S = 0.3  # 재생 위치가 이 안에 바뀌었으면 쉬는 때가 아님


def is_busy(*, playing: bool, sliders_down: bool, moved_at: float, now: float, idle_s: float = IDLE_S) -> bool:
    return playing or sliders_down or now - moved_at < idle_s
