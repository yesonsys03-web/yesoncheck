# -*- coding: utf-8 -*-
"""스크린샷을 이름 있는 PNG 파일로 클립보드에 올리기 위한 순수 규칙 — 파일 이름·두는 폴더·옛 파일 지우기 (Qt 없음).

이름은 영상 이름 + 프레임 번호(`EP101_SC001_TK1_f0042.png`)라 붙여 넣은 채팅에서 어떤 씬인지 바로 알 수 있다.
폴더는 manual_open이 매뉴얼을 쓰는 사용자 폴더와 같은 뿌리(Mac ~/Library/Caches/YesonCheck, Windows %LOCALAPPDATA%\\YesonCheck).
HOME·환경 변수는 부를 때마다 읽는다.
"""

import glob
import os
import re
import sys
from datetime import datetime, timedelta

from yesoncheck import sequence_scan

KEEP_DAYS = 7          # 이보다 오래된 스크린샷 파일은 지움
MAX_STEM = 120         # 파일 이름의 이름 부분(확장자 앞) 최대 글자 수
_BAD_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def folder(platform=None) -> str:
    platform = sys.platform if platform is None else platform
    if platform == "win32":
        return os.path.join(os.environ["LOCALAPPDATA"], "YesonCheck", "screenshots")
    if platform == "darwin":
        return os.path.join(os.path.expanduser("~"), "Library", "Caches", "YesonCheck", "screenshots")
    return os.path.join(os.path.expanduser("~"), ".cache", "YesonCheck", "screenshots")


def _clean(stem: str) -> str:
    return _BAD_CHARS.sub("_", stem)[:MAX_STEM]


def file_name(video_path, frame_number: int, now: datetime) -> str:
    """영상이 있으면 `<이름>_f<번호 4자리>.png`, 시퀀스는 `<base>_f<번호>.png`, 영상이 없으면 `YesonCheck_<날짜_시각>.png`."""
    if not video_path:
        return f"YesonCheck_{now:%Y%m%d_%H%M%S}.png"
    base = os.path.basename(str(video_path).replace("\\", "/"))
    stem = base[:-len(".seq")] if sequence_scan.is_sequence_path(video_path) else os.path.splitext(base)[0]
    return f"{_clean(stem)}_f{int(frame_number):04d}.png"


def remove_old(dir_path: str, now: datetime, keep_days: int = KEEP_DAYS) -> list:
    """폴더의 *.png 중 고친 때가 keep_days일보다 오래된 것을 지움. 지우지 못한 것은 `<경로>: <예외 종류>: <글>` 목록으로."""
    failures = []
    if not os.path.isdir(dir_path):
        return failures
    limit = (now - timedelta(days=keep_days)).timestamp()
    for path in glob.glob(os.path.join(glob.escape(dir_path), "*.png")):
        try:
            if os.path.getmtime(path) < limit:
                os.remove(path)
        except OSError as exc:
            failures.append(f"{path}: {type(exc).__name__}: {exc}")
    return failures
