"""사이드바 목록 아래 개수 줄의 글 (Qt 없음) — 지금 보는 탭의 개수.

  Mov  `12개`                                   나눌 것이 있으면 `450개 — 기본 225 (TK1 225) · HD 225 (TK1 225)`
  Seq  `시퀀스 3개`                              (프레임 수가 아니라 시퀀스 수 — 종류·버전은 시퀀스 이름으로)
  All  `15개 — mov 10 · mp4 2 · tga 2 · exr 1`  나눌 것이 있으면 둘째 줄에 종류(버전) — 괄호가 두 겹이 되지 않게

**고른 개수**(사용자 요청 2026-12-14 '사이드바 리스트에서 선택한 파일 개수 표시'): 그 탭의 목록에서 고른 줄이 있으면 전체 개수 바로 뒤에
`12개 중 3개 선택`·`시퀀스 3개 중 2개 선택`(영문 `3 of 12 items selected`). 고른 것이 없으면 예전 글 그대로이고, 나눔(종류·버전·포맷)은
늘 목록 전체의 것. 목록이 그대로면 재료(`count_line` → `CountLine`)를 쥐고 `text(고른 개수)`만 다시 — 목록 전체를 세는 일(600줄 2.5ms·
5,000줄 15ms, 이 Mac)을 고를 때마다 하지 않게.

All의 포맷은 확장자(소문자) — 영상은 파일 확장자, 시퀀스는 프레임 확장자. 영상 포맷을 먼저, 그다음 시퀀스 포맷이고 각각 많은 순
(같으면 이름 순). 창에서 셀 때는 원본 Mov·Seq 목록에서 셈 (sidebar_all — All 목록은 보일 때만 미뤄서 다시 만들어짐).

**종류마다, 그 안에 버전·테이크 괄호**(사용자 요청 2026-11-06 — FL_106 job이 같은 샷의 `_TK1` 225 + `_TK1_HD` 225인데 450개로만 보였음;
이어서 Hazbin의 `_OSAN_v02`·`_OSRO_v01`, 그리고 TK1·TK2·v001·v002도 따로; 모양은 사용자 결정 '종류 안에 버전 괄호'). 이름(확장자 뺀)을
`_`로 나눠 **끝에서만** 봄(`kind_and_version`):
  - 끝이 버전·테이크(`TK` + 숫자, `v` + 숫자 — 대소문자 무시)면 그것이 버전, 그 바로 앞이 ASCII 영문자뿐이면 종류
  - 끝이 ASCII 영문자뿐이면 그것이 종류, 그 바로 앞이 버전·테이크면 버전
  - 종류·버전은 이름의 첫 토막이 될 수 없음(밑줄 앞의 한 토막은 샷 이름). 끝의 하나만 보므로 FL의 샷 코드 `V005`(`FL_106_V005_TK1`)를
    버전으로 세지 않음
종류가 없는 파일의 묶음은 `기본`. 차례는 `기본` 먼저, 그다음 종류마다 많은 순(같으면 이름 순); 괄호 안의 버전도 많은 순(같으면 이름 순),
종류 안에 버전이 없는 파일이 섞이면 `없음 n`(합이 맞게). 종류도 버전도 하나도 없으면 나누지 않음(밑줄 없는 이름, 영문이 아닌 꼬리,
끝이 `A001` 같은 이름). 버전은 `TK1`·`v01` 꼴로 보임(대문자 V는 v로).
"""

import os
import re
from collections import Counter, defaultdict
from typing import NamedTuple

from yesoncheck import ui_text

# 글은 글자 표(ui_text — Qt 없음)에서: 개수 `count.item(s)`·`count.sequence(s)`, 종류가 없는 묶음 `count.base`('기본'),
# 버전 없는 파일 `count.no_version`('없음'). 영문 줄은 `12 items — Base 9 (TK1 9) · HD 3 (TK1 3)`·`3 sequences`
TABS = ("mov", "seq", "all")
VERSION_TOKEN = re.compile(r"(?i)(tk|v)(\d+)")


def _breakdown(items):
    """[(이름, 개수)] — 많은 순, 같으면 이름 순."""
    return sorted(Counter(items).items(), key=lambda pair: (-pair[1], pair[0]))


def _is_kind(token):
    return token.isascii() and token.isalpha()


def _version_label(token):
    match = VERSION_TOKEN.fullmatch(token)
    if match is None:
        return None
    prefix, digits = match.groups()
    return ("TK" if prefix.lower() == "tk" else "v") + digits


def kind_and_version(stem):
    """이름(확장자 뺀)의 (종류 또는 None, 버전 또는 None) — 모듈 설명의 규칙 (끝에서만, 첫 토막은 아님)."""
    tokens = stem.split("_")
    if len(tokens) < 2:
        return None, None
    version = _version_label(tokens[-1])
    if version is not None:
        before = tokens[-2] if len(tokens) >= 3 else None
        return (before.upper() if before and _is_kind(before) else None), version
    if _is_kind(tokens[-1]):
        version = _version_label(tokens[-2]) if len(tokens) >= 3 else None
        return tokens[-1].upper(), version
    return None, None


def kind_version_text(stems):
    """`기본 225 (TK1 225) · HD 225 (TK1 225)` — 종류도 버전도 하나도 없으면 ""."""
    parsed = [kind_and_version(stem) for stem in stems]
    if not any(kind or version for kind, version in parsed):
        return ""
    versions = defaultdict(list)
    for kind, version in parsed:
        versions[kind].append(version)
    order = ([None] if None in versions else []) + [kind for kind, _count in _breakdown(k for k, _v in parsed if k)]
    parts = []
    for kind in order:
        members = versions[kind]
        text = f"{kind or ui_text.text('count.base')} {len(members)}"
        if any(members):
            # 차례는 한국어 이름으로 정함('없음'은 같은 수의 버전 뒤) — 화면 글(none)로 정하면 언어마다 차례가 달라짐 (리뷰 M-7)
            no_version = ui_text.korean("count.no_version")
            inner = _breakdown(version or no_version for version in members)
            text += " (" + " · ".join(f"{ui_text.text('count.no_version') if name == no_version else name} {count}"
                                      for name, count in inner) + ")"
        parts.append(text)
    return " · ".join(parts)


def _stem(path):
    return os.path.splitext(os.path.basename(path))[0]


def _head(tab, count, selected):
    """줄의 앞머리: 전체 개수(`12개`·`시퀀스 3개`), 고른 것이 있으면 `12개 중 3개 선택`. 영문의 단·복수는 전체 개수로."""
    unit = "sequence" if tab == "seq" else "item"
    key = f"count.{unit}" + ("" if count == 1 else "s")
    if selected:
        return ui_text.text(key + ".selected", count=count, selected=selected)
    return ui_text.text(key, count=count)


class CountLine(NamedTuple):
    """개수 줄의 재료 — 목록이 그대로인 동안에는 이것을 쥐고 고른 개수만 바꿔 글로(`text`).
    tab·전체 개수 total·나눔 글 detail(전체 개수 뒤에 그대로 붙음 — ` — …`, All은 줄 바꿈 포함; 없으면 "").
    detail에는 만든 때의 언어 글('기본'·'없음')이 들어 있으므로 언어가 바뀌면 다시 만들 것."""
    tab: str
    total: int
    detail: str

    def text(self, selected=0) -> str:
        """개수 줄의 글 — selected: 이 탭에서 고른 개수(0이면 전체 개수만)."""
        return _head(self.tab, self.total, selected) + self.detail


def count_line(tab, movie_paths, sequences) -> CountLine:
    """tab("mov"·"seq"·"all")의 개수 줄 재료. movie_paths: Mov 목록의 영상 경로, sequences: Seq 목록의 시퀀스마다 (이름 base, 프레임 확장자)."""
    if tab == "mov":
        split = kind_version_text([_stem(path) for path in movie_paths])
        return CountLine(tab, len(movie_paths), f" — {split}" if split else "")
    if tab == "seq":
        split = kind_version_text([base for base, _ext in sequences])
        return CountLine(tab, len(sequences), f" — {split}" if split else "")
    if tab != "all":
        raise ValueError(f"tab은 {', '.join(TABS)} 중 하나여야 합니다: {tab!r}")
    total = len(movie_paths) + len(sequences)
    if total == 0:
        return CountLine(tab, 0, "")
    movies = _breakdown(os.path.splitext(path)[1].lstrip(".").lower() for path in movie_paths)
    frames = _breakdown(ext.lower() for _base, ext in sequences)
    detail = " — " + " · ".join(f"{name} {count}" for name, count in movies + frames)
    split = kind_version_text([_stem(path) for path in movie_paths] + [base for base, _ext in sequences])
    return CountLine(tab, total, detail + (f"\n{split}" if split else ""))


def count_text(tab, movie_paths, sequences, selected=0) -> str:
    """tab의 개수 줄 (count_line(…).text(selected)) — 목록이 그대로인 채 고른 개수만 바뀌는 곳은 count_line을 쥐고 쓸 것."""
    return count_line(tab, movie_paths, sequences).text(selected)
