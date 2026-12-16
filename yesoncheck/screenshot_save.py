"""스크린샷 저장 폴더와 덮어쓰지 않는 저장.

기본 폴더: Windows는 다운로드, 그 밖(Mac)은 사진 아래 `yesoncheck_screenshot`. 사용자가 고른 폴더는 이 PC의 prefs.json
(hover_strip.prefs_path()와 같은 파일)의 `screenshot_save_dir`에 — 읽기·쓰기는 mac_prefs(잠금·원자적 쓰기)가 맡는다.
저장은 이미 있는 파일을 절대 덮지 않고 `<이름>_2.png` … 로 번호를 붙인다. 실패는 삼키지 않고 예외로 올린다 — PNG는 메모리에서
만들고(Qt 인코더) 파일은 파이썬 I/O로 써서 권한·디스크 가득·읽기 전용 같은 실패가 errno와 파일 이름을 든 OSError(PermissionError 등) 그대로
올라온다(Qt의 QImage.save는 bool만 돌려줘 이유를 잃음). `sys`에서는 sys.platform만 부를 때 읽음(시험이 모듈의 sys를 바꿈).

경로 글: Qt(QStandardPaths·QFileDialog)는 Windows에서도 '/' 경로를 주므로 그대로 os.path.join하면 `C:/…/Downloads\\yesoncheck_screenshot`처럼
구분자가 섞임 — 보이거나 저장하는 폴더는 모두 native_path로 그 OS의 구분자로 맞춤(Mac·Linux는 그대로). 옛 빌드가 '/'로 저장한 값도 받아
읽을 때 맞춤. 경로 규칙은 모듈의 path_module(= os.path)이 맡아 시험이 ntpath로 바꿔 Windows 길을 이 Mac에서 돌림.
"""

import os
import secrets
import subprocess
import sys
import traceback
from typing import Optional, Tuple

from PyQt5.QtCore import QBuffer, QIODevice, QStandardPaths
from PyQt5.QtGui import QImage

from yesoncheck import hover_strip, mac_prefs, user_files

path_module = os.path                   # 경로 글 규칙 (시험이 ntpath로 바꿈)
PREF_KEY = "screenshot_save_dir"
FOLDER_NAME = "yesoncheck_screenshot"
MAX_SAME_NAME = 999
PNG_QUALITY = 75
OPEN_TIMEOUT_S = 10
LOG_PREFIX = "[스크린샷]"                # 기록 줄 머리 — player_screenshot과 같음

SAVE_FAILED = "스크린샷을 저장하지 못했습니다 — {path}"
MISSING_FOLDER = "저장 폴더가 없습니다 — {folder}\nSettings → 스크린샷 저장 폴더에서 다시 고르거나 기본 폴더로 돌리세요."
MAC_DENIED_HINT = ("macOS가 이 폴더에 쓰기를 막았을 수 있습니다 — 시스템 설정 → 개인정보 보호 및 보안 → 파일 및 폴더에서 YesonCheck를 허용하거나, "
                   "Settings → 스크린샷 저장 폴더에서 다른 폴더를 고르세요.")


class SaveFolderError(RuntimeError):
    """저장 폴더를 알아내지 못했거나 저장할 수 없음 (글은 사용자에게 그대로 보임)."""


def standard_location(kind: int) -> str:
    """OS의 표준 폴더 위치 (시험이 바꾸는 유일한 OS 문)."""
    return QStandardPaths.writableLocation(kind)


def native_path(path: str) -> str:
    """경로 글을 그 OS의 구분자로 (Windows: '/' → '\\'·겹친 구분자·끝 구분자 정리, Mac·Linux: 그대로)."""
    return path_module.normpath(path)


def prefs_path() -> str:
    return hover_strip.prefs_path()


def default_folder(platform: Optional[str] = None) -> str:
    """기본 저장 폴더 (만들지는 않음): Windows 다운로드, 그 밖 사진 + yesoncheck_screenshot."""
    platform = sys.platform if platform is None else platform
    windows = platform == "win32"
    base = standard_location(QStandardPaths.DownloadLocation if windows else QStandardPaths.PicturesLocation)
    if not base:
        raise SaveFolderError(f"{'다운로드' if windows else '사진'} 폴더 위치를 OS에서 알아내지 못했습니다")
    return native_path(path_module.join(base, FOLDER_NAME))


def saved_folder() -> Optional[str]:
    """사용자가 고른 폴더 (없으면 None). 값이 이상하면 ValueError, 깨진 설정 파일은 UserFileError 그대로."""
    path = prefs_path()
    prefs = mac_prefs.read_prefs(path)
    value = prefs.get(PREF_KEY)
    if value is None:
        return None
    if not isinstance(value, str) or not value or not path_module.isabs(value):
        raise ValueError(f"{path}의 {PREF_KEY}가 절대 경로 글이 아닙니다: {value!r}")
    return native_path(value)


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
    if not folder or not path_module.isabs(folder):
        raise ValueError(f"절대 경로가 아닙니다: {folder!r}")
    mac_prefs.update_pref(PREF_KEY, native_path(folder), path=prefs_path())


def clear_folder() -> None:
    """고른 폴더를 잊고 기본 폴더로 (그 키만 뺌)."""
    mac_prefs.edit_prefs(lambda prefs: prefs.pop(PREF_KEY, None), path=prefs_path())


def save_png(image: QImage, folder: str, name: str, create: bool) -> str:
    """image를 folder에 PNG로 — 이미 있는 이름은 덮지 않고 `<이름>_2.png` … 로 번호를 붙임 → 쓴 경로.

    PNG는 먼저 메모리에서 만듦(인코더가 실패하면 SaveFolderError — OS 이유가 없는 실패). 폴더가 없으면 create일 때만 만들고, 아니면
    SaveFolderError. 그다음 이름마다 O_EXCL로 차지해 보고(있으면 다음 번호 — 다른 창이 같은 때 저장해도 덮지 않음) 차지한 이름을
    _fill_claimed가 같은 폴더의 임시 파일 + 바꿔 끼우기로 채움. OS 실패(권한·디스크·읽기 전용)는 감싸지 않은 OSError — 쓰기가 막힌
    폴더에서는 차지하기가 먼저 실패하므로 그 PermissionError의 파일 이름은 저장하려던 이름(숨은 임시 파일이 아님)."""
    data = _png_bytes(image, os.path.join(folder, name))
    if not os.path.isdir(folder):
        if not create:
            raise SaveFolderError(MISSING_FOLDER.format(folder=folder))
        os.makedirs(folder, exist_ok=True)
    stem, ext = os.path.splitext(name)
    for candidate in [name] + [f"{stem}_{n}{ext}" for n in range(2, MAX_SAME_NAME + 1)]:
        final = os.path.join(folder, candidate)
        try:
            os.close(os.open(final, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o666))
        except FileExistsError:
            continue
        _fill_claimed(final, data)
        return final
    raise SaveFolderError(f"같은 이름의 파일이 너무 많습니다 ({MAX_SAME_NAME}개) — {os.path.join(folder, name)}")


def _png_bytes(image: QImage, path: str) -> bytes:
    """image를 메모리에서 PNG 바이트로 (품질 PNG_QUALITY). 인코더가 실패하면(빈 그림 등) path를 저장하지 못했다는 SaveFolderError."""
    buffer = QBuffer()
    if not buffer.open(QIODevice.WriteOnly):
        raise SaveFolderError(SAVE_FAILED.format(path=path) + " (PNG를 담을 메모리 버퍼를 열지 못함)")
    try:
        if not image.save(buffer, "PNG", PNG_QUALITY):
            raise SaveFolderError(SAVE_FAILED.format(path=path)
                                  + f" (PNG를 만들지 못함 — Qt PNG 인코더 실패, 그림 {image.width()}×{image.height()})")
    finally:
        buffer.close()
    return bytes(buffer.data())


def _fill_claimed(final: str, data: bytes) -> None:
    """O_EXCL로 차지한 빈 final을 data로 채움: 같은 폴더의 임시 파일에 쓴 뒤 바꿔 끼움(user_files.replace_with_retry — Windows는 백신·색인기가
    막 만든 파일을 잠깐 열어 바꿔 끼우기가 PermissionError면 다시 시도, 그 밖은 바로 올림). 실패하면 임시 파일과 차지한 빈 파일을 지우고
    (지우지 못하면 트레이스백째 기록 — _remove_after_failure) 원래 예외를 그대로 올림 — 정리 실패가 원래 예외를 가리지 않게."""
    folder, candidate = os.path.split(final)
    tmp = os.path.join(folder, f".tmp_{os.getpid()}_{secrets.token_hex(4)}_{candidate}")
    tmp_made = False
    try:
        with open(tmp, "xb") as fh:
            tmp_made = True
            fh.write(data)
        user_files.replace_with_retry(tmp, final, windows=sys.platform == "win32")
    except BaseException:
        if tmp_made:
            _remove_after_failure(tmp, "임시 파일")
        _remove_after_failure(final, "차지한 빈 파일")
        raise


def _remove_after_failure(path: str, what: str) -> None:
    """(except 블록 안에서) 실패한 저장이 남긴 path를 지움. 지우지 못하면 트레이스백째(원래 예외도 그 안에) stderr에 남기고 돌아감 —
    부른 쪽이 원래 예외를 올림."""
    try:
        os.remove(path)
    except Exception:
        print(f"{LOG_PREFIX} 저장에 실패한 뒤 {what}을 지우지 못함: {path}\n{traceback.format_exc()}", file=sys.stderr, flush=True)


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
