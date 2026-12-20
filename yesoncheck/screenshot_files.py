# -*- coding: utf-8 -*-
"""스크린샷을 이름 있는 JPG 파일로 클립보드에 올리기 위한 순수 규칙 — 파일 이름·두는 폴더·옛 파일 지우기 (Qt 없음).

이름은 영상 이름 + 프레임 번호(`EP101_SC001_TK1_f0042.jpg`)라 붙여 넣은 채팅에서 어떤 씬인지 바로 알 수 있다.
폴더는 manual_open이 매뉴얼을 쓰는 사용자 폴더와 같은 뿌리(Mac ~/Library/Caches/YesonCheck, Windows %LOCALAPPDATA%\\YesonCheck).
찍을 때마다 하위 폴더 — 복사 뒤 끈 그림이 클립보드의 파일을 바꾸지 않게.
HOME·환경 변수는 부를 때마다 읽는다.
이 앱이 끈 것인지(is_own_drag): 끌기 내용의 표지(OWN_DRAG_FORMAT)가 있거나, 표지를 실을 수 없는 끌기(Windows 셸 끌기 — 셸이 만든 객체)를
이 앱이 하는 중(own_drag_in_progress)이면 참.
"""

import contextlib
import os
import re
import shutil
import sys
from datetime import datetime, timedelta
from typing import Iterable, Optional

from yesoncheck import sequence_scan

EXTENSION = ".jpg"     # 스크린샷 파일의 확장자 — 한 곳: JPG 작성기(screenshot_encode.EXTENSION)가 이 값을 그대로 씀(이 모듈은 Qt 없음)
CLEANED_EXTENSIONS = (EXTENSION, ".png")   # 지우는 파일 — 지금의 .jpg와 2.6.0이 남긴 .png
KEEP_DAYS = 7          # 이보다 오래된 스크린샷 파일은 지움
MAX_STEM = 120         # 파일 이름의 이름 부분(확장자 앞) 최대 글자 수
OWN_DRAG_FORMAT = "application/x-yesoncheck-screenshot"  # 이 앱이 끈 그림에 붙이는 표지
_BAD_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_own_drag_running = False  # 이 앱이 표지 없는 끌기를 하는 중 (own_drag_in_progress — 프로세스에 하나: OS의 끌기는 한 번에 하나)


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
    """영상이 있으면 `<이름>_f<번호 4자리>.jpg`, 시퀀스는 `<base>_f<번호>.jpg`, 영상이 없으면 `YesonCheck_<날짜_시각>.jpg`."""
    if not video_path:
        return f"YesonCheck_{now:%Y%m%d_%H%M%S}{EXTENSION}"
    base = os.path.basename(str(video_path).replace("\\", "/"))
    stem = base[:-len(".seq")] if sequence_scan.is_sequence_path(video_path) else os.path.splitext(base)[0]
    return f"{_clean(stem)}_f{int(frame_number):04d}{EXTENSION}"


def is_own_drag(formats: Iterable[str]) -> bool:
    """끌어온 데이터 형식에 이 앱의 표지가 있거나 이 앱이 표지 없는 끌기를 하는 중(own_drag_in_progress)이면 True — 이 앱 안에서 시작한
    끌기는 받지 않기 위함."""
    return _own_drag_running or OWN_DRAG_FORMAT in formats


@contextlib.contextmanager
def own_drag_in_progress():
    """이 블록이 도는 동안 is_own_drag가 형식 목록과 상관없이 True — 표지를 실을 수 없는 끌기(Windows 셸 끌기)를 이 앱이 하는 동안 이 앱의
    창이 그 놓기를 받지 않게. 블록이 어떻게 끝나든(예외도) 들어오기 전 값으로 되돌림(겹쳐 써도 안쪽이 바깥 것을 끄지 않음).
    프로세스 전체의 표지인 까닭: OS의 끌기 루프는 모달이라 한 번에 끌기 하나뿐이고, 그동안 다른 앱의 끌기가 이 앱에 올 수 없음."""
    global _own_drag_running
    before = _own_drag_running
    _own_drag_running = True
    try:
        yield
    finally:
        _own_drag_running = before


def capture_folder(now: datetime, base: Optional[str] = None, pid: Optional[int] = None) -> str:
    """찍을 때마다 새 하위 폴더 `<날짜_시각_마이크로초>_<pid>`를 만들어 경로를 돌려줌. 같은 이름이 있으면 FileExistsError."""
    base = folder() if base is None else base
    pid = os.getpid() if pid is None else pid
    path = os.path.join(base, f"{now:%Y%m%d_%H%M%S_%f}_{pid}")
    os.makedirs(path, exist_ok=False)
    return path


def remove_old(dir_path: str, now: datetime, keep_days: int = KEEP_DAYS) -> list:
    """폴더의 *.jpg·*.png(2.6.0이 남긴 옛 파일) 파일과 하위 폴더 중 고친 때가 keep_days일보다 오래된 것을 지움. 지우지 못한 것은 `<경로>: <예외 종류>: <글>` 목록으로."""
    failures = []
    if not os.path.isdir(dir_path):
        return failures
    limit = (now - timedelta(days=keep_days)).timestamp()
    with os.scandir(dir_path) as entries:
        found = list(entries)
    for entry in found:
        try:
            if entry.is_dir(follow_symlinks=False):
                if entry.stat(follow_symlinks=False).st_mtime < limit:
                    shutil.rmtree(entry.path)
            elif entry.name.endswith(CLEANED_EXTENSIONS) and entry.is_file():
                if os.path.getmtime(entry.path) < limit:
                    os.remove(entry.path)
        except OSError as exc:
            failures.append(f"{entry.path}: {type(exc).__name__}: {exc}")
    return failures
