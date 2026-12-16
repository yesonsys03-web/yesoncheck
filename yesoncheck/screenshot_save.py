"""스크린샷 저장 폴더와 덮어쓰지 않는 저장.

기본 폴더: Windows는 다운로드, 그 밖(Mac)은 사진 아래 `yesoncheck_screenshot`. 사용자가 고른 폴더는 이 PC의 prefs.json
(hover_strip.prefs_path()와 같은 파일)의 `screenshot_save_dir`에 — 읽기·쓰기는 mac_prefs(잠금·원자적 쓰기)가 맡는다.
저장은 이미 있는 파일을 절대 덮지 않고 `<이름>_2.png` … 로 번호를 붙인다. 실패는 삼키지 않고 예외로 올린다.
"""

import os
import subprocess
import sys
from typing import Optional, Tuple

from PyQt5.QtCore import QStandardPaths
from PyQt5.QtGui import QImage

from yesoncheck import hover_strip, mac_prefs

PREF_KEY = "screenshot_save_dir"
FOLDER_NAME = "yesoncheck_screenshot"
MAX_SAME_NAME = 999
PNG_QUALITY = 75
OPEN_TIMEOUT_S = 10
LOG_PREFIX = "[screenshot_save]"

SAVE_FAILED = "스크린샷을 저장하지 못했습니다 — {path}"
MISSING_FOLDER = "저장 폴더가 없습니다 — {folder}\nSettings → 스크린샷 저장 폴더에서 다시 고르거나 기본 폴더로 돌리세요."
MAC_DENIED_HINT = ("macOS가 이 폴더에 쓰기를 막았을 수 있습니다 — 시스템 설정 → 개인정보 보호 및 보안 → 파일 및 폴더에서 YesonCheck를 허용하거나, "
                   "Settings → 스크린샷 저장 폴더에서 다른 폴더를 고르세요.")


class SaveFolderError(RuntimeError):
    """저장 폴더를 알아내지 못했거나 저장할 수 없음 (글은 사용자에게 그대로 보임)."""


def standard_location(kind: int) -> str:
    """OS의 표준 폴더 위치 (시험이 바꾸는 유일한 OS 문)."""
    return QStandardPaths.writableLocation(kind)


def prefs_path() -> str:
    return hover_strip.prefs_path()


def default_folder(platform: Optional[str] = None) -> str:
    """기본 저장 폴더 (만들지는 않음): Windows 다운로드, 그 밖 사진 + yesoncheck_screenshot."""
    platform = sys.platform if platform is None else platform
    windows = platform == "win32"
    base = standard_location(QStandardPaths.DownloadLocation if windows else QStandardPaths.PicturesLocation)
    if not base:
        raise SaveFolderError(f"{'다운로드' if windows else '사진'} 폴더 위치를 OS에서 알아내지 못했습니다")
    return os.path.join(base, FOLDER_NAME)


def saved_folder() -> Optional[str]:
    """사용자가 고른 폴더 (없으면 None). 값이 이상하면 ValueError, 깨진 설정 파일은 UserFileError 그대로."""
    path = prefs_path()
    prefs = mac_prefs.read_prefs(path)
    value = prefs.get(PREF_KEY)
    if value is None:
        return None
    if not isinstance(value, str) or not value or not os.path.isabs(value):
        raise ValueError(f"{path}의 {PREF_KEY}가 절대 경로 글이 아닙니다: {value!r}")
    return value


def current_folder() -> Tuple[str, bool]:
    """(저장할 폴더, 기본 폴더인가)."""
    chosen = saved_folder()
    if chosen is None:
        return default_folder(), True
    return chosen, False


def set_folder(folder: str) -> None:
    """고른 폴더를 기억. 글이 아니면 TypeError, 빈 글·상대 경로면 ValueError (쓰기 전에)."""
    if not isinstance(folder, str):
        raise TypeError(f"폴더는 글이어야 합니다: {type(folder).__name__}")
    if not folder or not os.path.isabs(folder):
        raise ValueError(f"절대 경로가 아닙니다: {folder!r}")
    mac_prefs.update_pref(PREF_KEY, folder, path=prefs_path())


def clear_folder() -> None:
    """고른 폴더를 잊고 기본 폴더로 (그 키만 뺌)."""
    mac_prefs.edit_prefs(lambda prefs: prefs.pop(PREF_KEY, None), path=prefs_path())


def save_png(image: QImage, folder: str, name: str, create: bool) -> str:
    """image를 folder에 PNG로 — 이미 있는 이름은 덮지 않고 `<이름>_2.png` … 로 번호를 붙임 → 쓴 경로.
    폴더가 없으면 create일 때만 만들고, 아니면 SaveFolderError. 같은 폴더의 임시 파일에 쓴 뒤 O_EXCL로 이름을 차지하고 os.replace.
    실패하면 차지한 빈 파일·임시 파일을 지우고 예외를 그대로 올림."""
    if not os.path.isdir(folder):
        if not create:
            raise SaveFolderError(MISSING_FOLDER.format(folder=folder))
        os.makedirs(folder, exist_ok=True)
    tmp = os.path.join(folder, f".tmp_{os.getpid()}_{name}")
    try:
        if not image.save(tmp, "PNG", PNG_QUALITY):
            raise SaveFolderError(SAVE_FAILED.format(path=tmp))
        stem, ext = os.path.splitext(name)
        for candidate in [name] + [f"{stem}_{n}{ext}" for n in range(2, MAX_SAME_NAME + 1)]:
            final = os.path.join(folder, candidate)
            try:
                os.close(os.open(final, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            except FileExistsError:
                continue
            try:
                os.replace(tmp, final)
            except BaseException:
                os.remove(final)  # 차지만 하고 못 채운 빈 파일
                raise
            return final
        raise SaveFolderError(f"같은 이름의 파일이 너무 많습니다 ({MAX_SAME_NAME}개) — {os.path.join(folder, name)}")
    finally:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError as exc:      # 지우기 실패가 원래 예외를 가리지 않게 — 기록만
            print(f"{LOG_PREFIX} 임시 파일을 지우지 못함: {tmp}: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)


def open_folder(folder: str, platform: Optional[str] = None) -> None:
    """폴더를 Finder/탐색기로 엶. 열지 못하면 예외 (Mac·Linux: 명령과 출력이 든 RuntimeError, Windows: OSError)."""
    platform = sys.platform if platform is None else platform
    if platform == "win32":
        os.startfile(folder)  # noqa: S606 — 우리가 저장하는 폴더
        return
    command = ["/usr/bin/open", folder] if platform == "darwin" else ["xdg-open", folder]
    done = subprocess.run(command, capture_output=True, text=True, timeout=OPEN_TIMEOUT_S)
    if done.returncode != 0:
        raise RuntimeError(f"폴더를 열지 못했습니다 (종료 코드 {done.returncode})\n명령: {command}\n"
                           f"출력: {(done.stdout + done.stderr).strip()}")
